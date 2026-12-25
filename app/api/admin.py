"""Администрирование (main_admin): пользователи, лимиты, БД, аудит, настройки."""
import json
import logging
from functools import wraps

from flask import (
    Blueprint,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from .. import audit, database, limits, ssl_utils
from ..config import Config
from ..models import statistics
from ..models.user import (
    User,
    count_users,
    create_user,
    delete_user,
    list_users,
    set_limit,
    toggle_user,
)

log = logging.getLogger("api.admin")

admin_api_bp = Blueprint("admin_api", __name__, url_prefix="/api/admin")
admin_pages_bp = Blueprint("admin_pages", __name__)

_RTRIM_CHARS = " \t\n\r"


def main_admin_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not current_user.is_authenticated:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Требуется авторизация"}), 401
            return redirect(url_for("auth_web.login", next=request.path))
        if getattr(current_user, "role", "user") != "main_admin":
            if request.path.startswith("/api/"):
                return jsonify({"error": "Доступ запрещён"}), 403
            return redirect(url_for("main.index"))
        return func(*args, **kwargs)

    return wrapper


def _payload():
    return request.get_json(silent=True) or request.form.to_dict() or {}


def _error(message: str, status: int = 400):
    return jsonify({"error": message}), status


def _iso(value):
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _target_db(user_id: int):
    return database.fetch_db_name(user_id)


def _user_limits(user_id: int) -> dict:
    try:
        return limits.limit_status(user_id)
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# API: пользователи и лимиты
# ---------------------------------------------------------------------------

@admin_api_bp.route("/users")
@main_admin_required
def users():
    rows = []
    for row in list_users():
        item = dict(row)
        item["created_at"] = _iso(item.get("created_at"))
        item["last_login_at"] = _iso(item.get("last_login_at"))
        item["period_started_at"] = _iso(item.get("period_started_at"))
        item["limit"] = _user_limits(row["id"])
        rows.append(item)
    return jsonify(rows)


@admin_api_bp.route("/users", methods=["POST"])
@main_admin_required
def create():
    data = _payload()
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        return _error("Нужны логин и пароль")
    if User.find_by_username(username):
        return _error("Пользователь уже существует", 409)
    role = data.get("role") or "user"
    try:
        monthly_limit = int(data.get("monthly_limit") or 0)
    except (TypeError, ValueError):
        return _error("Некорректный лимит")
    user_id = create_user(
        username,
        password,
        role=role,
        telegram_contact=data.get("telegram_contact"),
        monthly_limit=monthly_limit,
        limit_type=data.get("limit_type") or "day_of_month",
        limit_reset_day=int(data.get("limit_reset_day") or 1),
        limit_interval_days=int(data.get("limit_interval_days") or 30),
    )
    audit.log_admin_action(
        current_user.id,
        "create_user",
        target_user_id=user_id,
        details={"username": username, "role": role, "monthly_limit": monthly_limit},
    )
    return jsonify({"success": True, "id": user_id}), 201


@admin_api_bp.route("/users/<int:user_id>", methods=["DELETE"])
@main_admin_required
def remove(user_id: int):
    if user_id == current_user.id:
        return _error("Нельзя удалить самого себя")
    target = database.fetch_one_system(
        "SELECT username FROM system_users WHERE id = %s", (user_id,)
    )
    if not target:
        return _error("Пользователь не найден", 404)
    if count_users() <= 1:
        return _error("Нельзя удалить последнего пользователя")
    delete_user(user_id)
    audit.log_admin_action(
        current_user.id,
        "delete_user",
        target_user_id=user_id,
        details={"username": target["username"]},
    )
    return jsonify({"success": True})


@admin_api_bp.route("/users/<int:user_id>/limit", methods=["POST"])
@main_admin_required
def update_limit(user_id: int):
    data = _payload()
    if not database.fetch_one_system(
        "SELECT 1 FROM system_users WHERE id = %s", (user_id,)
    ):
        return _error("Пользователь не найден", 404)
    try:
        monthly_limit = int(data.get("monthly_limit") or 0)
        reset_day = int(data.get("limit_reset_day") or 1)
        interval = int(data.get("limit_interval_days") or 30)
    except (TypeError, ValueError):
        return _error("Некорректные параметры лимита")
    set_limit(
        user_id,
        monthly_limit,
        limit_type=data.get("limit_type") or "day_of_month",
        limit_reset_day=reset_day,
        limit_interval_days=interval,
    )
    audit.log_admin_action(
        current_user.id,
        "set_limit",
        target_user_id=user_id,
        details={
            "monthly_limit": monthly_limit,
            "limit_type": data.get("limit_type") or "day_of_month",
            "limit_reset_day": reset_day,
            "limit_interval_days": interval,
        },
    )
    return jsonify({"success": True, "limit": _user_limits(user_id)})


@admin_api_bp.route("/users/<int:user_id>/reset-limit", methods=["POST"])
@main_admin_required
def reset_limit(user_id: int):
    if not limits.reset_limit_manually(user_id, current_user.id):
        return _error("Пользователь не найден", 404)
    return jsonify({"success": True, "limit": _user_limits(user_id)})


@admin_api_bp.route("/users/<int:user_id>/toggle", methods=["POST"])
@main_admin_required
def toggle(user_id: int):
    data = _payload()
    row = database.fetch_one_system(
        "SELECT is_active FROM system_users WHERE id = %s", (user_id,)
    )
    if not row:
        return _error("Пользователь не найден", 404)
    value = data.get("is_active")
    if value is None:
        value = not row["is_active"]
    active = str(value).strip().lower() in ("1", "true", "yes", "on", "да")
    toggle_user(user_id, active)
    audit.log_admin_action(
        current_user.id,
        "toggle_user",
        target_user_id=user_id,
        details={"is_active": active},
    )
    return jsonify({"success": True, "is_active": active})


@admin_api_bp.route("/users/<int:user_id>/stats")
@main_admin_required
def user_stats(user_id: int):
    if not database.fetch_one_system(
        "SELECT 1 FROM system_users WHERE id = %s", (user_id,)
    ):
        return _error("Пользователь не найден", 404)
    data = database.get_user_full_stats(user_id)
    data["limit"] = _user_limits(user_id)
    data["logins"] = [
        {
            "ip_address": row["ip_address"],
            "user_agent": row["user_agent"],
            "logged_in_at": _iso(row["logged_in_at"]),
        }
        for row in database.fetch_all_system(
            "SELECT ip_address, user_agent, logged_in_at FROM login_history "
            "WHERE user_id = %s ORDER BY id DESC LIMIT 20",
            (user_id,),
        )
    ]
    for key in ("period_started_at", "updated_at"):
        data[key] = _iso(data.get(key))
    return jsonify(data)


# ---------------------------------------------------------------------------
# API: просмотр и правка персональной БД пользователя
# ---------------------------------------------------------------------------

def _with_user_db(user_id: int):
    db_name = _target_db(user_id)
    if not db_name:
        return None
    return db_name


@admin_api_bp.route("/users/<int:user_id>/db")
@main_admin_required
def user_db(user_id: int):
    db_name = _with_user_db(user_id)
    if not db_name:
        return _error("Пользователь не найден", 404)
    page = max(1, int(request.args.get("page", 1) or 1))
    per_page = min(200, max(1, int(request.args.get("per_page", 50) or 50)))
    q = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").strip()
    where = []
    params = []
    if q:
        where.append("caption ILIKE %s")
        params.append(f"%{q}%")
    if status:
        where.append("status = %s")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    with database.use_db(db_name):
        total = database.fetch_val(
            f"SELECT count(*) FROM channel_messages{clause}", params
        )
        rows = database.fetch_all(
            f"""
            SELECT id, message_id, source_chat, caption, status, is_album,
                   album_position, has_media, media_type, scheduled_date, created_at
            FROM channel_messages{clause}
            ORDER BY id DESC LIMIT %s OFFSET %s
            """,
            [*params, per_page, (page - 1) * per_page],
        )
        session = database.fetch_one(
            "SELECT phone, is_active, updated_at FROM telegram_sessions "
            "ORDER BY id DESC LIMIT 1"
        )
    return jsonify(
        {
            "page": page,
            "per_page": per_page,
            "total": int(total or 0),
            "records": [
                {
                    **dict(row),
                    "scheduled_date": _iso(row.get("scheduled_date")),
                    "created_at": _iso(row.get("created_at")),
                }
                for row in rows
            ],
            "session": {
                "phone": (session or {}).get("phone"),
                "is_active": (session or {}).get("is_active"),
                "updated_at": _iso((session or {}).get("updated_at")),
            }
            if session
            else None,
        }
    )


@admin_api_bp.route("/users/<int:user_id>/db/edit", methods=["POST"])
@main_admin_required
def user_db_edit(user_id: int):
    db_name = _with_user_db(user_id)
    if not db_name:
        return _error("Пользователь не найден", 404)
    data = _payload()
    try:
        record_id = int(data.get("record_id"))
    except (TypeError, ValueError):
        return _error("Не указан record_id")
    fields = {}
    if "caption" in data:
        fields["caption"] = data.get("caption")
    if "status" in data:
        if data.get("status") not in ("loaded", "edit", "for_sending", "sent", "error"):
            return _error("Некорректный статус")
        fields["status"] = data.get("status")
    if not fields:
        return _error("Нет полей для изменения")
    with database.use_db(db_name):
        old = database.fetch_one(
            "SELECT caption, status FROM channel_messages WHERE id = %s",
            (record_id,),
        )
        if not old:
            return _error("Запись не найдена", 404)
        assignments = ", ".join(f"{key} = %s" for key in fields)
        database.execute(
            f"UPDATE channel_messages SET {assignments} WHERE id = %s",
            [*fields.values(), record_id],
        )
    for field, new_value in fields.items():
        audit.log_admin_action(
            current_user.id,
            "edit_user_db",
            target_user_id=user_id,
            details={
                "table": "channel_messages",
                "record_id": record_id,
                "field": field,
                "old_value": old.get(field),
                "new_value": new_value,
            },
        )
    return jsonify({"success": True})


@admin_api_bp.route("/users/<int:user_id>/db/delete", methods=["POST"])
@main_admin_required
def user_db_delete(user_id: int):
    db_name = _with_user_db(user_id)
    if not db_name:
        return _error("Пользователь не найден", 404)
    data = _payload()
    ids = data.get("ids") or ([data["id"]] if data.get("id") else [])
    try:
        ids = [int(item) for item in ids]
    except (TypeError, ValueError):
        return _error("Некорректные id")
    if not ids:
        return _error("Не указаны записи")
    with database.use_db(db_name):
        deleted = database.execute(
            "DELETE FROM channel_messages WHERE id = ANY(%s)", (ids,)
        )
    audit.log_admin_action(
        current_user.id,
        "edit_user_db",
        target_user_id=user_id,
        details={"table": "channel_messages", "deleted_ids": ids, "deleted": int(deleted or 0)},
    )
    return jsonify({"success": True, "deleted": int(deleted or 0)})


@admin_api_bp.route("/users/<int:user_id>/db/replace-text", methods=["POST"])
@main_admin_required
def user_db_replace(user_id: int):
    db_name = _with_user_db(user_id)
    if not db_name:
        return _error("Пользователь не найден", 404)
    data = _payload()
    find = str(data.get("find") or "")
    replace = str(data.get("replace") or "")
    end_only = bool(data.get("end_only"))
    if not find:
        return _error("Укажите текст для поиска")
    with database.use_db(db_name):
        if end_only:
            where = (
                "caption IS NOT NULL "
                "AND length(rtrim(caption, %s)) >= length(%s) "
                "AND right(rtrim(caption, %s), length(%s)) = %s"
            )
            params = (_RTRIM_CHARS, find, _RTRIM_CHARS, find, find)
            updated = database.execute(
                f"""
                UPDATE channel_messages
                SET caption = left(rtrim(caption, %s), length(rtrim(caption, %s)) - length(%s)) || %s
                WHERE {where}
                """,
                (_RTRIM_CHARS, _RTRIM_CHARS, find, replace, *params),
            )
        else:
            where = "caption IS NOT NULL AND position(%s in caption) > 0"
            params = (find,)
            updated = database.execute(
                f"UPDATE channel_messages SET caption = replace(caption, %s, %s) WHERE {where}",
                (find, replace, *params),
            )
    audit.log_admin_action(
        current_user.id,
        "edit_user_db",
        target_user_id=user_id,
        details={
            "table": "channel_messages",
            "action": "replace_text",
            "find": find,
            "replace": replace,
            "end_only": end_only,
            "updated": int(updated or 0),
        },
    )
    return jsonify({"success": True, "updated": int(updated or 0)})


@admin_api_bp.route("/users/<int:user_id>/db/add-media", methods=["POST"])
@main_admin_required
def user_db_add_media(user_id: int):
    db_name = _with_user_db(user_id)
    if not db_name:
        return _error("Пользователь не найден", 404)
    try:
        record_id = int(request.form.get("record_id"))
    except (TypeError, ValueError):
        return _error("Не указан record_id")
    upload = request.files.get("file")
    if not upload:
        return _error("Не передан файл")
    data = upload.read()
    if len(data) > Config.MAX_MEDIA_SIZE:
        return _error("Файл превышает допустимый размер")
    mime = upload.mimetype or "application/octet-stream"
    media_type = "photo" if mime.startswith("image/") else (
        "video" if mime.startswith("video/") else "document"
    )
    with database.use_db(db_name):
        updated = database.execute(
            """
            UPDATE channel_messages
            SET media_data = %s, media_mime = %s, media_size = %s,
                media_type = %s, has_media = TRUE
            WHERE id = %s
            """,
            (database.to_bytea(data), mime, len(data), media_type, record_id),
        )
    if not updated:
        return _error("Запись не найдена", 404)
    audit.log_admin_action(
        current_user.id,
        "edit_user_db",
        target_user_id=user_id,
        details={
            "table": "channel_messages",
            "record_id": record_id,
            "field": "media",
            "size": len(data),
            "mime": mime,
        },
    )
    return jsonify({"success": True})


# ---------------------------------------------------------------------------
# API: аудит и системные настройки
# ---------------------------------------------------------------------------

@admin_api_bp.route("/audit")
@main_admin_required
def audit_list():
    filters = {
        "admin_id": request.args.get("admin_id"),
        "target_user_id": request.args.get("target_user_id"),
        "action": request.args.get("action"),
        "date_from": request.args.get("date_from"),
        "date_to": request.args.get("date_to"),
    }
    page = max(1, int(request.args.get("page", 1) or 1))
    per_page = min(500, max(1, int(request.args.get("per_page", 100) or 100)))
    data = audit.query_audit(filters, limit=per_page, offset=(page - 1) * per_page)
    data["page"] = page
    data["per_page"] = per_page
    return jsonify(data)


@admin_api_bp.route("/audit/export")
@main_admin_required
def audit_export():
    fmt = (request.args.get("format") or "csv").lower()
    if fmt not in ("csv", "json"):
        return _error("Поддерживаются форматы csv и json")
    filters = {
        "admin_id": request.args.get("admin_id"),
        "target_user_id": request.args.get("target_user_id"),
        "action": request.args.get("action"),
        "date_from": request.args.get("date_from"),
        "date_to": request.args.get("date_to"),
    }
    payload, mimetype, filename = audit.export_audit(fmt, filters)
    from flask import Response

    return Response(
        payload,
        mimetype=mimetype,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@admin_api_bp.route("/ssl")
@main_admin_required
def ssl_status():
    return jsonify(ssl_utils.status())


@admin_api_bp.route("/ssl", methods=["POST"])
@main_admin_required
def ssl_upload():
    cert = request.files.get("cert")
    key = request.files.get("key")
    if not cert or not key:
        return _error("Нужно выбрать сертификат и закрытый ключ")
    try:
        result = ssl_utils.save_certificate(cert.read(), key.read())
    except ValueError as exc:
        return _error(str(exc))
    except Exception:
        log.exception("Ошибка сохранения SSL-сертификата")
        return _error("Не удалось сохранить сертификат", 500)
    status = ssl_utils.status()
    audit.log_admin_action(
        current_user.id,
        "update_ssl",
        details={
            "cert_subject": status["cert"].get("subject"),
            "fingerprint": status["cert"].get("fingerprint_sha256"),
            "backup": result.get("backup"),
        },
    )
    return jsonify(
        {
            "success": True,
            "restart_required": True,
            "restart_supported": status["restart_supported"],
            "status": status,
        }
    )


@admin_api_bp.route("/ssl/restart", methods=["POST"])
@main_admin_required
def ssl_restart():
    if not ssl_utils.schedule_restart():
        return _error("Автоматический перезапуск доступен только в Docker", 409)
    audit.log_admin_action(current_user.id, "restart_app")
    return jsonify({"success": True, "restarting": True})


@admin_api_bp.route("/settings", methods=["GET", "POST"])
@main_admin_required
def system_settings():
    if request.method == "GET":
        rows = database.fetch_all_system(
            "SELECT key, value, updated_at FROM system_settings ORDER BY key"
        )
        return jsonify(
            {
                row["key"]: row["value"] if row["value"] is not None else ""
                for row in rows
            }
        )
    data = _payload()
    old = {
        row["key"]: row["value"]
        for row in database.fetch_all_system("SELECT key, value FROM system_settings")
    }
    for key, value in data.items():
        database.set_system_setting(key, value)
    audit.log_admin_action(
        current_user.id,
        "update_settings",
        details={"changed": {k: v for k, v in data.items() if old.get(k) != str(v)}},
    )
    return jsonify({"success": True})


# ---------------------------------------------------------------------------
# Страницы UI
# ---------------------------------------------------------------------------

@admin_pages_bp.route("/admin")
@login_required
@main_admin_required
def users_page():
    return render_template("admin/users.html")


@admin_pages_bp.route("/admin/users/<int:user_id>")
@login_required
@main_admin_required
def user_detail_page(user_id: int):
    row = database.fetch_one_system(
        "SELECT id, username, role FROM system_users WHERE id = %s", (user_id,)
    )
    if not row:
        return render_template("error.html", code=404, message="Пользователь не найден"), 404
    return render_template(
        "admin/user_detail.html",
        target_user={"id": row["id"], "username": row["username"], "role": row["role"]},
    )


@admin_pages_bp.route("/admin/users/<int:user_id>/db")
@login_required
@main_admin_required
def user_db_page(user_id: int):
    row = database.fetch_one_system(
        "SELECT id, username FROM system_users WHERE id = %s", (user_id,)
    )
    if not row:
        return render_template("error.html", code=404, message="Пользователь не найден"), 404
    return render_template(
        "admin/user_db.html",
        target_user={"id": row["id"], "username": row["username"]},
    )


@admin_pages_bp.route("/admin/audit")
@login_required
@main_admin_required
def audit_page():
    return redirect(url_for("main.logs_page") + "?tab=audit")


@admin_pages_bp.route("/admin/settings")
@login_required
@main_admin_required
def settings_page():
    return redirect(url_for("main.settings_page") + "#system")
