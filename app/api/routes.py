"""Основные страницы и REST API (БД, медиа, настройки, пользователи)."""
import io
import logging
import os
import time
import uuid
from datetime import date

from flask import (
    Blueprint,
    after_this_request,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename

from .. import database
from ..bot import loader
from ..config import Config
from ..reports import DEFAULT_REPORT_TEMPLATE
from ..models.user import (
    User,
    count_users,
    create_user,
    delete_user,
    list_users,
    set_contact,
    set_password,
)
from ..scheduler import parse_schedule_times, scheduler_manager
from ..telegram_session import manager

log = logging.getLogger("api.routes")

main_bp = Blueprint("main", __name__)

_ALLOWED_STATUSES = {"loaded", "sent", "error", "edit", "for_sending"}
# Альбом хранится несколькими записями; для списков и статистики берём
# только корневую запись альбома (album_position = 0), чтобы не дублировать.
_ROOT_RECORD_SQL = "(is_album = FALSE OR album_position = 0)"


def _payload():
    return request.get_json(silent=True) or request.form.to_dict() or {}


def _error(message: str, status: int = 400, details: str = None):
    body = {"error": message}
    if details:
        body["details"] = details
    return jsonify(body), status


def _iso(value):
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _audit(message: str, context: dict = None, level: str = "INFO") -> None:
    """Пишет действие пользователя в журнал аудита (bot_logs)."""
    payload = {"user": current_user.username, "audit": True}
    if context:
        payload.update(context)
    database.log_event(level, message, payload)


def _is_main_admin() -> bool:
    return getattr(current_user, "role", "user") == "main_admin"


_PG_REGEX_SPECIAL = set("\\^$.*+?()[]{}|")


def _pg_regex_escape(text: str) -> str:
    """Экранирует метасимволы регулярного выражения PostgreSQL."""
    return "".join("\\" + char if char in _PG_REGEX_SPECIAL else char for char in text)


def _record(row) -> dict:
    return {
        "id": row["id"],
        "message_id": row["message_id"],
        "source_chat": row["source_chat"],
        "message_date": _iso(row["message_date"]),
        "caption": row["caption"],
        "has_media": row["has_media"],
        "media_type": row["media_type"],
        "media_size": row["media_size"],
        "media_mime": row["media_mime"],
        "status": row["status"],
        "is_album": row["is_album"],
        "parent_message_id": row["parent_message_id"],
        "album_position": row["album_position"],
        "grouped_id": row.get("grouped_id"),
        "scheduled_date": _iso(row.get("scheduled_date")),
        "created_at": _iso(row["created_at"]),
    }


_MAX_ALBUM_MEDIA = 10
_ALBUM_MEMBER_COLUMNS = (
    "id, message_id, message_date, album_position, has_media, media_type, "
    "media_mime, media_size, (thumbnail_data IS NOT NULL) AS has_thumbnail, "
    "caption, status, scheduled_date, source_chat, grouped_id, "
    "parent_message_id, is_album"
)


def _album_members(record, columns: str = None):
    """Возвращает строки альбома (или саму запись), упорядоченные по позиции."""
    if not record.get("is_album"):
        return [record]
    cols = columns or _ALBUM_MEMBER_COLUMNS
    if record.get("grouped_id") is not None:
        return database.fetch_all(
            f"SELECT {cols} FROM channel_messages "
            "WHERE source_chat = %s AND grouped_id = %s "
            "ORDER BY album_position NULLS FIRST, message_id, id",
            (record["source_chat"], record["grouped_id"]),
        )
    parent_msg = record.get("parent_message_id") or record["message_id"]
    return database.fetch_all(
        f"SELECT {cols} FROM channel_messages "
        "WHERE source_chat = %s AND (message_id = %s OR parent_message_id = %s) "
        "ORDER BY album_position NULLS FIRST, message_id, id",
        (record["source_chat"], parent_msg, parent_msg),
    )


def _media_item(row) -> dict:
    has_thumb = row.get("has_thumbnail")
    if has_thumb is None:
        has_thumb = bool(row.get("thumbnail_data"))
    return {
        "id": row["id"],
        "album_position": row.get("album_position"),
        "has_media": bool(row.get("has_media")),
        "media_type": row.get("media_type"),
        "media_mime": row.get("media_mime"),
        "media_size": row.get("media_size"),
        "has_thumbnail": bool(has_thumb),
    }


def _record_details(row) -> dict:
    data = _record(row)
    members = _album_members(row) if row.get("is_album") else [row]
    items = [_media_item(member) for member in members if member.get("has_media")]
    data["media_items"] = items[:_MAX_ALBUM_MEDIA]
    data["album_total"] = len(items)
    return data


def _next_album_message_id(source_chat: str) -> int:
    row = database.fetch_one(
        "SELECT LEAST(COALESCE(min(message_id), 0), 0) - 1 AS next_id "
        "FROM channel_messages WHERE source_chat = %s",
        (source_chat,),
    )
    return int(row["next_id"]) if row else -1


def _read_media_upload():
    """Читает файл/temp_token из запроса и возвращает параметры медиа."""
    data = None
    mimetype = "application/octet-stream"
    media_type = request.form.get("media_type")
    if "file" in request.files:
        upload = request.files["file"]
        if not upload or not upload.filename:
            raise ValueError("Файл не передан")
        data = upload.read()
        mimetype = upload.mimetype or mimetype
        media_type = _media_type_from(upload, media_type)
    else:
        token = request.form.get("temp_token") or _payload().get("temp_token")
        if not token:
            raise ValueError("Не передан файл или temp_token")
        path = Config.TEMP_DIR / secure_filename(token)
        if not path.exists():
            raise ValueError("Временный файл не найден")
        data = path.read_bytes()
        media_type = media_type or "document"

    if len(data) > Config.MAX_MEDIA_SIZE:
        raise ValueError("Файл превышает лимит 10 МБ")

    thumb = None
    thumb_mime = None
    if media_type == "photo":
        thumb, thumb_mime = loader._photo_thumbnail(data)
    elif media_type == "video":
        thumb, thumb_mime = loader._video_thumbnail()
    return {
        "data": data,
        "mimetype": mimetype,
        "media_type": media_type,
        "thumb": thumb,
        "thumb_mime": thumb_mime,
    }


def _update_env(updates: dict) -> None:
    env_path = Config.BASE_DIR / ".env"
    lines = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    seen = set()
    output = []
    for line in lines:
        if "=" in line and not line.strip().startswith("#"):
            key = line.split("=", 1)[0].strip()
            if key in updates:
                output.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        output.append(line)
    for key, value in updates.items():
        if key not in seen:
            output.append(f"{key}={value}")
    env_path.write_text("\n".join(output) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Страницы
# ---------------------------------------------------------------------------

@main_bp.route("/")
@login_required
def index():
    return render_template("index.html")


@main_bp.route("/settings")
@login_required
def settings_page():
    return render_template("settings.html")


@main_bp.route("/auth")
@login_required
def auth_page():
    return redirect(url_for("main.settings_page") + "#auth")


@main_bp.route("/db-editor")
@login_required
def db_editor_page():
    return render_template("db_editor.html")


@main_bp.route("/users")
@login_required
def users_page():
    return render_template("users.html")


@main_bp.route("/logs")
@login_required
def logs_page():
    return render_template("logs.html")


# ---------------------------------------------------------------------------
# Статистика и настройки
# ---------------------------------------------------------------------------

@main_bp.route("/api/statistics")
@login_required
def statistics():
    grouped = {
        row["status"]: int(row["c"])
        for row in database.fetch_all(
            "SELECT status, count(*) AS c FROM channel_messages "
            f"WHERE {_ROOT_RECORD_SQL} GROUP BY status"
        )
    }
    total_media = database.media_count()
    running = str(database.get_setting("bot_running", "false")).lower() == "true"
    return jsonify(
        {
            "loaded": grouped.get("loaded", 0),
            "sent": grouped.get("sent", 0),
            "error": grouped.get("error", 0),
            "edit": grouped.get("edit", 0),
            "for_sending": grouped.get("for_sending", 0),
            "by_status": grouped,
            "total": sum(grouped.values()),
            "media": total_media,
            "db_size": database.get_db_size(),
            "running": running,
        }
    )


@main_bp.route("/api/limit")
@login_required
def limit_info():
    from .. import limits

    return jsonify(limits.limit_status(current_user.id))


@main_bp.route("/api/settings", methods=["GET", "POST"])
@login_required
def settings_api():
    if request.method == "GET":
        values = {
            row["key"]: row["value"]
            for row in database.fetch_all("SELECT key, value FROM bot_settings")
        }
        channels = database.fetch_all("SELECT * FROM target_channels ORDER BY id")
        return jsonify(
            {
                "settings": values,
                "default_report_template": DEFAULT_REPORT_TEMPLATE,
                "sources": database.get_sources(),
                "api_id": database.get_system_setting("telegram_api_id", Config.API_ID),
                "api_hash_set": bool(
                    database.get_system_setting("telegram_api_hash", Config.API_HASH)
                ),
                "channels": [
                    {
                        "id": row["id"],
                        "channel_username": row["channel_username"],
                        "is_active": row["is_active"],
                        "distribution_mode": row["distribution_mode"],
                        "schedule_times": row["schedule_times"],
                        "can_post": row["can_post"],
                    }
                    for row in channels
                ],
            }
        )

    data = _payload()
    env_updates = {}
    if (data.get("api_id") or data.get("api_hash")) and not _is_main_admin():
        return _error("Изменение API-параметров доступно только главному админу", 403)
    if data.get("api_id"):
        env_updates["API_ID"] = str(data["api_id"]).strip()
        Config.API_ID = int(env_updates["API_ID"])
        database.set_system_setting("telegram_api_id", env_updates["API_ID"])
    if data.get("api_hash"):
        env_updates["API_HASH"] = str(data["api_hash"]).strip()
        Config.API_HASH = env_updates["API_HASH"]
        database.set_system_setting("telegram_api_hash", env_updates["API_HASH"])
    if env_updates:
        _update_env(env_updates)

    for key in ("distribution_mode", "default_schedule_times", "session_name"):
        if key in data:
            database.set_setting(key, data[key])

    if "report_time" in data:
        report_time = str(data["report_time"]).strip() or "23:59"
        if not parse_schedule_times(report_time):
            return _error("Некорректное время отчёта", 400, "Укажите время в формате ЧЧ:ММ")
        database.set_setting("report_time", report_time)
    if "report_enabled" in data:
        database.set_setting(
            "report_enabled",
            "true" if str(data["report_enabled"]).strip().lower()
            in ("1", "true", "yes", "on", "да") else "false",
        )
    if "report_template" in data:
        template = data["report_template"]
        template = "" if template is None else str(template)
        if len(template) > 4096:
            return _error(
                "Текст отчёта слишком длинный", 400, "Максимум 4096 символов"
            )
        database.set_setting("report_template", template)

    if "sources" in data:
        sources = data["sources"]
        if isinstance(sources, str):
            sources = [item.strip() for item in sources.split(",") if item.strip()]
        database.set_sources(list(sources or []))

    scheduler_manager.reload_report()
    database.log_event("INFO", "Настройки обновлены", {"user": current_user.username})
    return jsonify({"success": True})


@main_bp.route("/api/report/send", methods=["POST"])
@login_required
def report_send():
    from ..reports import send_report

    try:
        result = manager.run(
            send_report(
                scheduled=False,
                user_id=current_user.id,
                db_name=current_user.db_name,
            ),
            timeout=90,
        )
    except Exception as exc:
        database.log_event(
            "ERROR",
            "Ошибка отправки ежедневного отчёта",
            {"error": str(exc), "user": current_user.username},
        )
        return _error("Не удалось отправить отчёт", 500, str(exc))

    if not result.get("sent"):
        reasons = {
            "recipient_not_set": "Не задан получатель отчёта в профиле",
            "not_authorized": "Telegram не авторизован",
            "report_disabled": "Ежедневный отчёт отключён",
        }
        message = reasons.get(result.get("reason"), "Отчёт не отправлен")
        return _error(message, 400, result.get("error") or result.get("reason"))

    _audit("Отправлен ежедневный отчёт", {"recipient": result.get("recipient")})
    return jsonify(result)


@main_bp.route("/api/telegram/limits")
@login_required
def telegram_limits():
    from ..bot.sender import get_active_limits

    return jsonify(get_active_limits())


# ---------------------------------------------------------------------------
# Редактор БД
# ---------------------------------------------------------------------------

@main_bp.route("/api/db/sources")
@login_required
def db_sources():
    rows = database.fetch_all(
        "SELECT DISTINCT source_chat FROM channel_messages ORDER BY source_chat"
    )
    return jsonify([row["source_chat"] for row in rows])


@main_bp.route("/api/db/stats")
@login_required
def db_stats():
    grouped = {
        row["status"]: int(row["c"])
        for row in database.fetch_all(
            "SELECT status, count(*) AS c FROM channel_messages "
            f"WHERE {_ROOT_RECORD_SQL} GROUP BY status"
        )
    }
    return jsonify(
        {
            "total": sum(grouped.values()),
            "by_status": grouped,
            "media": database.media_count(),
            "db_size": database.get_db_size(),
        }
    )


def _record_filters():
    where = [_ROOT_RECORD_SQL]
    params = []
    source = request.args.get("source")
    status = request.args.get("status")
    media_type = request.args.get("media_type")
    if source:
        where.append("source_chat = %s")
        params.append(source)
    if status:
        where.append("status = %s")
        params.append(status)
    if media_type:
        where.append("media_type = %s")
        params.append(media_type)
    clause = " WHERE " + " AND ".join(where)
    return clause, params


@main_bp.route("/api/db/records")
@login_required
def db_records():
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(100, max(1, int(request.args.get("per_page", 20))))
    except (TypeError, ValueError):
        return _error("Некорректные параметры пагинации")

    clause, params = _record_filters()
    total = database.fetch_val(f"SELECT count(*) FROM channel_messages{clause}", params)
    rows = database.fetch_all(
        f"SELECT * FROM channel_messages{clause} ORDER BY id DESC LIMIT %s OFFSET %s",
        [*params, per_page, (page - 1) * per_page],
    )
    return jsonify(
        {
            "page": page,
            "per_page": per_page,
            "total": int(total or 0),
            "records": [_record(row) for row in rows],
        }
    )


@main_bp.route("/api/db/record/<int:record_id>")
@login_required
def db_record(record_id: int):
    row = database.fetch_one("SELECT * FROM channel_messages WHERE id = %s", (record_id,))
    if not row:
        return _error("Запись не найдена", 404)
    return jsonify(_record_details(row))


@main_bp.route("/api/db/search", methods=["POST"])
@login_required
def db_search():
    data = _payload()
    query = (data.get("query") or data.get("q") or "").strip()
    if not query:
        return jsonify({"records": []})
    rows = database.fetch_all(
        f"""
        SELECT * FROM channel_messages
        WHERE {_ROOT_RECORD_SQL}
          AND to_tsvector('russian', coalesce(caption, '')) @@ plainto_tsquery('russian', %s)
        ORDER BY id DESC LIMIT 200
        """,
        (query,),
    )
    return jsonify({"records": [_record(row) for row in rows]})


@main_bp.route("/api/db/save-record", methods=["POST"])
@login_required
def db_save_record():
    data = _payload()
    source_chat = (data.get("source_chat") or "").strip()
    if not source_chat:
        return _error("Не указан источник")
    message_id = data.get("message_id")
    if not message_id:
        message_id = -int(time.time() * 1000)
    status = data.get("status") or "loaded"
    if status not in _ALLOWED_STATUSES:
        return _error("Недопустимый статус")
    scheduled = None
    if data.get("scheduled_date"):
        try:
            scheduled = date.fromisoformat(str(data["scheduled_date"]).strip())
        except (TypeError, ValueError):
            return _error("Некорректная дата отправки")
    try:
        record_id = database.insert_returning_id(
            """
            INSERT INTO channel_messages
                (message_id, source_chat, caption, media_type, status, scheduled_date)
            VALUES (%s, %s, %s, %s, %s, %s) RETURNING id
            """,
            (
                int(message_id),
                source_chat,
                data.get("caption") or "",
                data.get("media_type"),
                status,
                scheduled,
            ),
        )
    except Exception as exc:
        return _error("Не удалось создать запись", 400, str(exc))
    _audit("Создана запись БД", {"id": record_id, "source_chat": source_chat})
    return jsonify({"success": True, "id": record_id}), 201


def _record_update_fields(data: dict):
    fields = []
    params = []
    for key in ("caption", "status", "media_type"):
        if key in data:
            if key == "status" and data[key] not in _ALLOWED_STATUSES:
                raise ValueError("Недопустимый статус")
            fields.append(f"{key} = %s")
            params.append(data[key])
    if "scheduled_date" in data:
        raw = data["scheduled_date"]
        if raw in (None, ""):
            fields.append("scheduled_date = NULL")
        else:
            try:
                scheduled = date.fromisoformat(str(raw).strip())
            except (TypeError, ValueError):
                raise ValueError("Некорректная дата отправки")
            fields.append("scheduled_date = %s")
            params.append(scheduled)
    return fields, params


@main_bp.route("/api/db/update-record", methods=["POST"])
@login_required
def db_update_record():
    data = _payload()
    record_id = data.get("id")
    if not record_id:
        return _error("Не указан id записи")
    row = database.fetch_one(
        "SELECT * FROM channel_messages WHERE id = %s", (record_id,)
    )
    if not row:
        return _error("Запись не найдена", 404)
    try:
        fields, params = _record_update_fields(data)
    except ValueError as exc:
        return _error(str(exc))
    if not fields:
        return _error("Нет полей для обновления")
    database.execute(
        f"UPDATE channel_messages SET {', '.join(fields)} WHERE id = %s",
        [*params, record_id],
    )
    if row["is_album"]:
        shared_data = {
            key: data[key]
            for key in ("status", "scheduled_date")
            if key in data
        }
        if shared_data:
            sync_fields, sync_params = _record_update_fields(shared_data)
            album_ids = _expand_album_ids([record_id])
            database.execute(
                f"UPDATE channel_messages SET {', '.join(sync_fields)} "
                f"WHERE id = ANY(%s)",
                [*sync_params, album_ids],
            )
    _audit(
        "Изменена запись БД",
        {
            "id": record_id,
            "fields": [
                key
                for key in ("caption", "status", "media_type", "scheduled_date")
                if key in data
            ],
        },
    )
    return jsonify({"success": True})


def _expand_album_ids(ids: list) -> list:
    """Дополняет выбранные записи всеми элементами их альбомов."""
    expanded = {int(item) for item in ids}
    rows = database.fetch_all(
        "SELECT id, source_chat, message_id, parent_message_id, grouped_id, is_album "
        "FROM channel_messages WHERE id = ANY(%s)",
        (list(expanded),),
    )
    for row in rows:
        if not row["is_album"]:
            continue
        if row.get("grouped_id") is not None:
            members = database.fetch_all(
                "SELECT id FROM channel_messages "
                "WHERE source_chat = %s AND grouped_id = %s",
                (row["source_chat"], row["grouped_id"]),
            )
        else:
            parent_msg = row["parent_message_id"] or row["message_id"]
            members = database.fetch_all(
                "SELECT id FROM channel_messages "
                "WHERE source_chat = %s AND (message_id = %s OR parent_message_id = %s)",
                (row["source_chat"], parent_msg, parent_msg),
            )
        expanded.update(int(member["id"]) for member in members)
    return list(expanded)


def _delete_with_album_children(ids: list) -> int:
    """Удаляет выбранные записи вместе со всеми элементами альбомов."""
    delete_ids = _expand_album_ids(ids)
    database.execute(
        "DELETE FROM channel_messages WHERE id = ANY(%s)", (delete_ids,)
    )
    return len(delete_ids)


@main_bp.route("/api/db/delete-records", methods=["POST"])
@login_required
def db_delete_records():
    data = _payload()
    ids = data.get("ids") or ([data["id"]] if data.get("id") else [])
    if not ids:
        return _error("Не указаны записи для удаления")
    try:
        ids = [int(item) for item in ids]
    except (TypeError, ValueError):
        return _error("Некорректные id записей")
    deleted = _delete_with_album_children(ids)
    _audit("Удалены записи БД", {"ids": ids, "deleted": deleted})
    return jsonify({"success": True, "deleted": deleted})


_RTRIM_CHARS = " \t\n\r"




@main_bp.route("/api/db/set-status", methods=["POST"])
@login_required
def db_set_status():
    data = _payload()
    status = (data.get("status") or "").strip()
    if status not in _ALLOWED_STATUSES:
        return _error("Недопустимый статус")

    where = []
    params = []
    ids = data.get("ids") or []
    if ids:
        try:
            ids = _expand_album_ids([int(item) for item in ids])
        except (TypeError, ValueError):
            return _error("Некорректные id записей")
        where.append("id = ANY(%s)")
        params.append(ids)
    else:
        query = (data.get("query") or "").strip()
        source = (data.get("source") or "").strip()
        current_status = (data.get("current_status") or "").strip()
        media_type = (data.get("media_type") or "").strip()
        if query:
            where.append(
                "to_tsvector('russian', coalesce(caption, '')) "
                "@@ plainto_tsquery('russian', %s)"
            )
            params.append(query)
        if source:
            where.append("source_chat = %s")
            params.append(source)
        if current_status:
            where.append("status = %s")
            params.append(current_status)
        if media_type:
            where.append("media_type = %s")
            params.append(media_type)
        if not where:
            return _error("Укажите записи или условия выборки")

    updated = database.execute(
        f"UPDATE channel_messages SET status = %s WHERE {' AND '.join(where)}",
        [status, *params],
    )
    _audit(
        "Массовая смена статуса",
        {
            "status": status,
            "updated": int(updated or 0),
            "ids": bool(ids),
            "query": (data.get("query") or "").strip() or None,
        },
    )
    return jsonify({"success": True, "updated": int(updated or 0)})


@main_bp.route("/api/db/schedule", methods=["POST"])
@login_required
def db_schedule():
    data = _payload()
    raw = data.get("scheduled_date")
    if raw in (None, ""):
        scheduled = None
    else:
        try:
            scheduled = date.fromisoformat(str(raw).strip())
        except (TypeError, ValueError):
            return _error("Некорректная дата", 400, "Формат: ГГГГ-ММ-ДД")

    where = []
    params = []
    ids = data.get("ids") or []
    if ids:
        try:
            ids = _expand_album_ids([int(item) for item in ids])
        except (TypeError, ValueError):
            return _error("Некорректные id записей")
        where.append("id = ANY(%s)")
        params.append(ids)
    else:
        query = (data.get("query") or "").strip()
        source = (data.get("source") or "").strip()
        current_status = (data.get("current_status") or "").strip()
        media_type = (data.get("media_type") or "").strip()
        if query:
            where.append(
                "to_tsvector('russian', coalesce(caption, '')) "
                "@@ plainto_tsquery('russian', %s)"
            )
            params.append(query)
        if source:
            where.append("source_chat = %s")
            params.append(source)
        if current_status:
            where.append("status = %s")
            params.append(current_status)
        if media_type:
            where.append("media_type = %s")
            params.append(media_type)
        if not where:
            return _error("Укажите записи или условия выборки")

    updated = database.execute(
        f"UPDATE channel_messages SET scheduled_date = %s "
        f"WHERE {' AND '.join(where)}",
        [scheduled, *params],
    )
    _audit(
        "Назначена дата отправки",
        {
            "scheduled_date": str(scheduled) if scheduled else None,
            "updated": int(updated or 0),
            "ids": bool(ids),
            "query": (data.get("query") or "").strip() or None,
        },
    )
    return jsonify({"success": True, "updated": int(updated or 0)})


@main_bp.route("/api/db/media-neighbors/<int:record_id>")
@login_required
def db_media_neighbors(record_id: int):
    current = database.fetch_one(
        "SELECT id FROM channel_messages WHERE id = %s AND has_media = TRUE",
        (record_id,),
    )
    if not current:
        return _error("Медиа не найдено", 404)
    prev_id = database.fetch_val(
        "SELECT id FROM channel_messages WHERE has_media = TRUE AND id < %s "
        "ORDER BY id DESC LIMIT 1",
        (record_id,),
    )
    next_id = database.fetch_val(
        "SELECT id FROM channel_messages WHERE has_media = TRUE AND id > %s "
        "ORDER BY id ASC LIMIT 1",
        (record_id,),
    )
    total = database.fetch_val(
        "SELECT count(*) FROM channel_messages WHERE has_media = TRUE"
    )
    position = database.fetch_val(
        "SELECT count(*) FROM channel_messages WHERE has_media = TRUE AND id <= %s",
        (record_id,),
    )
    return jsonify(
        {
            "id": record_id,
            "prev_id": prev_id,
            "next_id": next_id,
            "position": int(position or 0),
            "total": int(total or 0),
        }
    )


@main_bp.route("/api/db/remove-media", methods=["POST"])
@login_required
def db_remove_media():
    record_id = _payload().get("id")
    if not record_id:
        return _error("Не указан id записи")
    row = database.fetch_one(
        "SELECT * FROM channel_messages WHERE id = %s", (record_id,)
    )
    if not row:
        return _error("Запись не найдена", 404)

    if row.get("is_album"):
        root = _album_root(row)
        members = _album_members(root)
        if len(members) <= 1:
            database.execute(
                """
                UPDATE channel_messages
                SET has_media = FALSE, media_type = NULL, media_data = NULL,
                    media_size = NULL, media_mime = NULL, thumbnail_data = NULL,
                    thumbnail_mime = NULL, is_album = FALSE,
                    album_position = NULL, parent_message_id = NULL,
                    grouped_id = NULL
                WHERE id = %s
                """,
                (root["id"],),
            )
        else:
            if int(row["id"]) != int(root["id"]):
                database.execute(
                    "DELETE FROM channel_messages WHERE id = %s", (row["id"],)
                )
            else:
                candidates = [
                    member for member in members
                    if int(member["id"]) != int(root["id"])
                ]
                next_member = next(
                    (member for member in candidates if member.get("has_media")),
                    candidates[0],
                )
                next_full = database.fetch_one(
                    "SELECT has_media, media_type, media_data, media_size, "
                    "media_mime, thumbnail_data, thumbnail_mime, caption "
                    "FROM channel_messages WHERE id = %s",
                    (next_member["id"],),
                )
                database.execute(
                    """
                    UPDATE channel_messages
                    SET has_media = %s, media_type = %s, media_data = %s,
                        media_size = %s, media_mime = %s,
                        thumbnail_data = %s, thumbnail_mime = %s,
                        caption = COALESCE(NULLIF(caption, ''), %s)
                    WHERE id = %s
                    """,
                    (
                        next_full["has_media"],
                        next_full["media_type"],
                        database.to_bytea(next_full["media_data"]),
                        next_full["media_size"],
                        next_full["media_mime"],
                        database.to_bytea(next_full["thumbnail_data"]),
                        next_full["thumbnail_mime"],
                        next_full["caption"] or "",
                        root["id"],
                    ),
                )
                database.execute(
                    "DELETE FROM channel_messages WHERE id = %s",
                    (next_member["id"],),
                )
            _renumber_album(root["id"])
    else:
        database.execute(
            """
            UPDATE channel_messages
            SET has_media = FALSE, media_type = NULL, media_data = NULL,
                media_size = NULL, media_mime = NULL, thumbnail_data = NULL,
                thumbnail_mime = NULL
            WHERE id = %s
            """,
            (record_id,),
        )
    _audit("Удалено медиа записи", {"id": record_id})
    return jsonify({"success": True})


def _replace_values(data: dict):
    find = data.get("find")
    if find is None or find == "":
        return None, None, None
    replace = data.get("replace")
    if replace is None:
        replace = ""
    return str(find), str(replace), bool(data.get("end_only"))


def _replace_where(find: str, end_only: bool):
    if end_only:
        return (
            "caption IS NOT NULL "
            "AND length(rtrim(caption, %s)) >= length(%s) "
            "AND right(rtrim(caption, %s), length(%s)) = %s",
            (_RTRIM_CHARS, find, _RTRIM_CHARS, find, find),
        )
    return (
        "caption IS NOT NULL AND position(%s in caption) > 0",
        (find,),
    )


def _replace_after(caption: str, find: str, replace: str, end_only: bool) -> str:
    caption = caption or ""
    if not end_only:
        return caption.replace(find, replace)
    trimmed = caption.rstrip(_RTRIM_CHARS)
    if trimmed.endswith(find):
        return trimmed[: len(trimmed) - len(find)] + replace
    return caption


@main_bp.route("/api/db/replace-text/preview", methods=["POST"])
@login_required
def db_replace_text_preview():
    find, replace, end_only = _replace_values(_payload())
    if find is None:
        return _error("Укажите текст для поиска")
    where, params = _replace_where(find, end_only)
    matched = database.fetch_val(
        f"SELECT count(*) FROM channel_messages WHERE {where}", params
    )
    rows = database.fetch_all(
        f"""
        SELECT id, source_chat, caption FROM channel_messages
        WHERE {where}
        ORDER BY id DESC LIMIT 5
        """,
        params,
    )
    return jsonify(
        {
            "matched": int(matched or 0),
            "end_only": end_only,
            "samples": [
                {
                    "id": row["id"],
                    "source_chat": row["source_chat"],
                    "caption": (row["caption"] or "")[:300],
                    "after": _replace_after(row["caption"], find, replace, end_only)[:300],
                }
                for row in rows
            ],
        }
    )


@main_bp.route("/api/db/replace-text", methods=["POST"])
@login_required
def db_replace_text():
    find, replace, end_only = _replace_values(_payload())
    if find is None:
        return _error("Укажите текст для поиска")
    where, params = _replace_where(find, end_only)
    if end_only:
        updated = database.execute(
            f"""
            UPDATE channel_messages
            SET caption = left(rtrim(caption, %s), length(rtrim(caption, %s)) - length(%s)) || %s
            WHERE {where}
            """,
            (_RTRIM_CHARS, _RTRIM_CHARS, find, replace, *params),
        )
    else:
        updated = database.execute(
            f"""
            UPDATE channel_messages
            SET caption = replace(caption, %s, %s)
            WHERE {where}
            """,
            (find, replace, *params),
        )
    _audit(
        "Замена текста в сообщениях",
        {
            "find": find,
            "replace": replace,
            "end_only": end_only,
            "updated": int(updated or 0),
        },
    )
    return jsonify({"success": True, "updated": int(updated or 0)})


@main_bp.route("/api/db/publish-now", methods=["POST"])
@login_required
def db_publish_now():
    data = _payload()
    ids = data.get("ids") or ([data["id"]] if data.get("id") else [])
    if not ids:
        return _error("Не указаны записи для публикации")
    try:
        ids = [int(item) for item in ids]
    except (TypeError, ValueError):
        return _error("Некорректные id записей")

    from ..bot import sender

    try:
        result = manager.run(
            sender.publish_now(
                ids, user_id=current_user.id, db_name=current_user.db_name
            ),
            timeout=300,
        )
    except Exception as exc:
        log.exception("Ошибка ручной публикации")
        return _error("Не удалось выполнить публикацию", 500, str(exc))
    if result.get("error"):
        return _error(result["error"])
    _audit(
        "Ручная публикация сообщений",
        {
            "ids": ids,
            "published": result.get("published"),
            "results": result.get("results"),
        },
    )
    return jsonify(result)


@main_bp.route("/api/db/clear", methods=["POST"])
@login_required
def db_clear():
    """Очищает загруженные данные текущего пользователя, не трогая настройки."""
    confirm = (_payload().get("confirm") or "").strip().upper()
    if confirm not in ("ОЧИСТИТЬ", "OCHISTIT"):
        return _error("Для подтверждения введите слово ОЧИСТИТЬ")

    try:
        database.backup_database("pre_clear")
    except Exception as exc:
        log.warning("Не удалось создать бэкап перед очисткой БД: %s", exc)

    tables = (
        "channel_messages",
        "sent_messages",
        "error_notifications",
        "daily_stats",
        "bot_logs",
    )
    database.execute(
        f"TRUNCATE TABLE {', '.join(tables)} RESTART IDENTITY CASCADE"
    )

    _audit(
        "Очищены загруженные данные пользователя",
        {"tables": list(tables), "db": current_user.db_name},
    )
    return jsonify({"success": True, "cleared": list(tables)})


@main_bp.route("/api/db/upload-temp-media", methods=["POST"])
@login_required
def db_upload_temp_media():
    if "file" not in request.files:
        return _error("Файл не передан")
    upload = request.files["file"]
    data = upload.read()
    if len(data) > Config.MAX_MEDIA_SIZE:
        return _error("Файл превышает лимит 10 МБ", 413)
    Config.TEMP_DIR.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    name = f"{token}_{secure_filename(upload.filename or 'media')}"
    (Config.TEMP_DIR / name).write_bytes(data)
    return jsonify({"token": name, "size": len(data)})


def _media_type_from(upload, explicit=None):
    if explicit:
        return explicit
    mime = (upload.mimetype or "").lower()
    if mime.startswith("image/"):
        return "photo"
    if mime.startswith("video/"):
        return "video"
    return "document"


@main_bp.route("/api/db/add-media", methods=["POST"])
@login_required
def db_add_media():
    record_id = request.form.get("record_id") or _payload().get("record_id")
    if not record_id:
        return _error("Не указан id записи")
    if not database.fetch_one(
        "SELECT 1 FROM channel_messages WHERE id = %s", (record_id,)
    ):
        return _error("Запись не найдена", 404)
    try:
        media = _read_media_upload()
    except ValueError as exc:
        message = str(exc)
        return _error(message, 413 if "10 МБ" in message else 400)

    database.execute(
        """
        UPDATE channel_messages
        SET has_media = TRUE, media_type = %s, media_data = %s, media_size = %s,
            media_mime = %s, thumbnail_data = %s, thumbnail_mime = %s
        WHERE id = %s
        """,
        (
            media["media_type"],
            database.to_bytea(media["data"]),
            len(media["data"]),
            media["mimetype"],
            database.to_bytea(media["thumb"]),
            media["thumb_mime"],
            record_id,
        ),
    )
    _audit(
        "Обновлено медиа записи",
        {"id": record_id, "media_type": media["media_type"]},
    )
    return jsonify({"success": True, "size": len(media["data"])})


def _album_root(record):
    if not record.get("is_album"):
        return record
    members = _album_members(record)
    for member in members:
        if int(member.get("album_position") or 0) == 0:
            return member
    return members[0] if members else record


def _renumber_album(root_id: int) -> None:
    root = database.fetch_one(
        "SELECT id, message_id, source_chat, is_album, grouped_id "
        "FROM channel_messages WHERE id = %s",
        (root_id,),
    )
    if not root:
        return
    members = _album_members(root, "id, album_position, message_id, parent_message_id")
    if not members:
        return
    for pos, member in enumerate(members):
        database.execute(
            "UPDATE channel_messages "
            "SET album_position = %s, parent_message_id = %s, is_album = TRUE "
            "WHERE id = %s",
            (pos, None if pos == 0 else root["message_id"], member["id"]),
        )
    if len(members) == 1:
        database.execute(
            "UPDATE channel_messages SET is_album = FALSE, album_position = NULL, "
            "parent_message_id = NULL, grouped_id = NULL WHERE id = %s",
            (root["id"],),
        )


@main_bp.route("/api/db/add-album-media", methods=["POST"])
@login_required
def db_add_album_media():
    record_id = request.form.get("record_id") or _payload().get("record_id")
    if not record_id:
        return _error("Не указан id записи")
    row = database.fetch_one(
        "SELECT * FROM channel_messages WHERE id = %s", (record_id,)
    )
    if not row:
        return _error("Запись не найдена", 404)
    try:
        media = _read_media_upload()
    except ValueError as exc:
        message = str(exc)
        return _error(message, 413 if "10 МБ" in message else 400)

    root = _album_root(row)
    members = _album_members(root)
    media_count = sum(1 for member in members if member.get("has_media"))
    if media_count >= _MAX_ALBUM_MEDIA:
        return _error(
            f"В одной записи можно хранить не более {_MAX_ALBUM_MEDIA} медиафайлов",
            400,
        )

    if not root.get("is_album") and not root.get("has_media"):
        database.execute(
            """
            UPDATE channel_messages
            SET has_media = TRUE, media_type = %s, media_data = %s,
                media_size = %s, media_mime = %s, thumbnail_data = %s,
                thumbnail_mime = %s
            WHERE id = %s
            """,
            (
                media["media_type"],
                database.to_bytea(media["data"]),
                len(media["data"]),
                media["mimetype"],
                database.to_bytea(media["thumb"]),
                media["thumb_mime"],
                root["id"],
            ),
        )
        _audit(
            "Добавлено медиа записи",
            {"id": root["id"], "media_type": media["media_type"]},
        )
        return jsonify({"success": True, "id": root["id"], "size": len(media["data"])})

    if not root.get("is_album"):
        database.execute(
            "UPDATE channel_messages SET is_album = TRUE, album_position = 0, "
            "parent_message_id = NULL WHERE id = %s",
            (root["id"],),
        )
    else:
        database.execute(
            "UPDATE channel_messages SET album_position = 0, parent_message_id = NULL "
            "WHERE id = %s",
            (root["id"],),
        )

    next_pos = max(
        (int(member.get("album_position") or 0) for member in members),
        default=0,
    ) + 1
    new_message_id = _next_album_message_id(root["source_chat"])
    item_id = database.insert_returning_id(
        """
        INSERT INTO channel_messages
            (message_id, source_chat, message_date, caption, has_media,
             media_type, media_data, media_size, media_mime, thumbnail_data,
             thumbnail_mime, status, is_album, parent_message_id,
             album_position, grouped_id, scheduled_date)
        VALUES
            (%s, %s, %s, %s, TRUE, %s, %s, %s, %s, %s, %s, %s, TRUE, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            new_message_id,
            root["source_chat"],
            root.get("message_date"),
            "",
            media["media_type"],
            database.to_bytea(media["data"]),
            len(media["data"]),
            media["mimetype"],
            database.to_bytea(media["thumb"]),
            media["thumb_mime"],
            root.get("status") or "loaded",
            root["message_id"],
            next_pos,
            root.get("grouped_id"),
            root.get("scheduled_date"),
        ),
    )
    _audit(
        "Добавлен файл альбома",
        {
            "root_id": root["id"],
            "id": item_id,
            "media_type": media["media_type"],
            "size": len(media["data"]),
        },
    )
    return jsonify({"success": True, "id": item_id, "size": len(media["data"])})


# ---------------------------------------------------------------------------
# Медиа
# ---------------------------------------------------------------------------

@main_bp.route("/media/<int:record_id>")
@login_required
def media_original(record_id: int):
    row = database.fetch_one(
        "SELECT media_data, media_mime FROM channel_messages WHERE id = %s",
        (record_id,),
    )
    if not row or not row["media_data"]:
        return _error("Медиа не найдено", 404)
    return send_file(
        io.BytesIO(bytes(row["media_data"])),
        mimetype=row["media_mime"] or "application/octet-stream",
        download_name=f"record_{record_id}",
    )


@main_bp.route("/media/<int:record_id>/thumb")
@login_required
def media_thumb(record_id: int):
    row = database.fetch_one(
        "SELECT thumbnail_data, thumbnail_mime FROM channel_messages WHERE id = %s",
        (record_id,),
    )
    if not row or not row["thumbnail_data"]:
        return _error("Превью не найдено", 404)
    return send_file(
        io.BytesIO(bytes(row["thumbnail_data"])),
        mimetype=row["thumbnail_mime"] or "image/jpeg",
        download_name=f"thumb_{record_id}",
    )


@main_bp.route("/media/<int:record_id>/info")
@login_required
def media_info(record_id: int):
    row = database.fetch_one(
        "SELECT id, media_type, media_size, media_mime, has_media FROM channel_messages WHERE id = %s",
        (record_id,),
    )
    if not row:
        return _error("Запись не найдена", 404)
    return jsonify(
        {
            "id": row["id"],
            "media_type": row["media_type"],
            "media_size": row["media_size"],
            "media_mime": row["media_mime"],
            "has_media": row["has_media"],
        }
    )


# ---------------------------------------------------------------------------
# Экспорт/импорт
# ---------------------------------------------------------------------------

@main_bp.route("/api/db/export")
@login_required
def db_export():
    try:
        path = database.backup_database("export")
    except Exception as exc:
        return _error("Не удалось создать экспорт", 500, str(exc))

    @after_this_request
    def _cleanup(response):
        try:
            os.unlink(path)
        except OSError:
            pass
        return response

    _audit("Выполнен экспорт БД")
    return send_file(path, as_attachment=True, download_name=path.name)


@main_bp.route("/api/db/import", methods=["POST"])
@login_required
def db_import():
    if "file" not in request.files:
        return _error("Дамп не передан")
    upload = request.files["file"]
    Config.TEMP_DIR.mkdir(parents=True, exist_ok=True)
    temp_path = Config.TEMP_DIR / f"import_{uuid.uuid4().hex}.dump"
    upload.save(temp_path)
    try:
        database.backup_database("pre_import")
        database.restore_database(temp_path)
        database.close_pool()
    except Exception as exc:
        return _error("Не удалось выполнить импорт", 500, str(exc))
    finally:
        try:
            temp_path.unlink()
        except OSError:
            pass
    _audit("Выполнен импорт БД", level="WARNING")
    return jsonify({"success": True})


# ---------------------------------------------------------------------------
# Логи и аудит
# ---------------------------------------------------------------------------

def _pagination(default_per_page: int = 50):
    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(200, max(1, int(request.args.get("per_page", default_per_page))))
    except (TypeError, ValueError):
        page, per_page = 1, default_per_page
    return page, per_page


def _log_filters():
    where = []
    params = []
    level = (request.args.get("level") or "").strip().upper()
    query = (request.args.get("q") or "").strip()
    date_from = (request.args.get("date_from") or "").strip()
    date_to = (request.args.get("date_to") or "").strip()
    if level:
        where.append("level = %s")
        params.append(level)
    if query:
        where.append("(message ILIKE %s OR context::text ILIKE %s)")
        params.extend([f"%{query}%", f"%{query}%"])
    if date_from:
        where.append("created_at >= %s::timestamptz")
        params.append(date_from)
    if date_to:
        where.append("created_at <= %s::timestamptz")
        params.append(date_to)
    if request.args.get("audit") in ("1", "true", "yes"):
        where.append("(context ? 'user' OR context ? 'audit')")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    return clause, params


@main_bp.route("/api/logs")
@login_required
def logs_list():
    page, per_page = _pagination()
    clause, params = _log_filters()
    try:
        total = database.fetch_val(
            f"SELECT count(*) FROM bot_logs{clause}", params
        )
        rows = database.fetch_all(
            f"SELECT * FROM bot_logs{clause} ORDER BY id DESC LIMIT %s OFFSET %s",
            [*params, per_page, (page - 1) * per_page],
        )
    except Exception as exc:
        return _error("Не удалось прочитать журнал", 400, str(exc))
    return jsonify(
        {
            "page": page,
            "per_page": per_page,
            "total": int(total or 0),
            "records": [
                {
                    "id": row["id"],
                    "level": row["level"],
                    "message": row["message"],
                    "context": row["context"],
                    "created_at": _iso(row["created_at"]),
                }
                for row in rows
            ],
        }
    )


@main_bp.route("/api/logs/sent")
@login_required
def logs_sent():
    page, per_page = _pagination()
    where = []
    params = []
    channel = (request.args.get("channel") or "").strip()
    status = (request.args.get("status") or "").strip()
    query = (request.args.get("q") or "").strip()
    if channel:
        where.append("s.target_channel = %s")
        params.append(channel)
    if status:
        where.append("s.status = %s")
        params.append(status)
    if query:
        where.append("m.caption ILIKE %s")
        params.append(f"%{query}%")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = database.fetch_val(
        f"SELECT count(*) FROM sent_messages s LEFT JOIN channel_messages m "
        f"ON m.id = s.message_record_id{clause}",
        params,
    )
    rows = database.fetch_all(
        f"""
        SELECT s.id, s.message_record_id, s.target_channel, s.sent_at,
               s.status, s.error_text, m.caption, m.source_chat
        FROM sent_messages s
        LEFT JOIN channel_messages m ON m.id = s.message_record_id
        {clause}
        ORDER BY s.id DESC LIMIT %s OFFSET %s
        """,
        [*params, per_page, (page - 1) * per_page],
    )
    return jsonify(
        {
            "page": page,
            "per_page": per_page,
            "total": int(total or 0),
            "records": [
                {
                    "id": row["id"],
                    "message_record_id": row["message_record_id"],
                    "target_channel": row["target_channel"],
                    "sent_at": _iso(row["sent_at"]),
                    "status": row["status"],
                    "error_text": row["error_text"],
                    "caption": (row["caption"] or "")[:300],
                    "source_chat": row["source_chat"],
                }
                for row in rows
            ],
        }
    )


@main_bp.route("/api/logs/errors")
@login_required
def logs_errors():
    page, per_page = _pagination()
    where = []
    params = []
    query = (request.args.get("q") or "").strip()
    if query:
        where.append("(e.error_text ILIKE %s OR m.caption ILIKE %s)")
        params.extend([f"%{query}%", f"%{query}%"])
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = database.fetch_val(
        f"SELECT count(*) FROM error_notifications e "
        f"LEFT JOIN channel_messages m ON m.id = e.message_record_id{clause}",
        params,
    )
    rows = database.fetch_all(
        f"""
        SELECT e.id, e.message_record_id, e.target_channel, e.error_type,
               e.error_text, e.notified_at, m.caption, m.source_chat
        FROM error_notifications e
        LEFT JOIN channel_messages m ON m.id = e.message_record_id
        {clause}
        ORDER BY e.id DESC LIMIT %s OFFSET %s
        """,
        [*params, per_page, (page - 1) * per_page],
    )
    return jsonify(
        {
            "page": page,
            "per_page": per_page,
            "total": int(total or 0),
            "records": [
                {
                    "id": row["id"],
                    "message_record_id": row["message_record_id"],
                    "target_channel": row["target_channel"],
                    "error_type": row["error_type"],
                    "error_text": row["error_text"],
                    "notified_at": _iso(row["notified_at"]),
                    "caption": (row["caption"] or "")[:300],
                    "source_chat": row["source_chat"],
                }
                for row in rows
            ],
        }
    )


# ---------------------------------------------------------------------------
# Пользователи
# ---------------------------------------------------------------------------

@main_bp.route("/api/profile")
@login_required
def profile_get():
    return jsonify(
        {
            "id": current_user.id,
            "username": current_user.username,
            "telegram_contact": current_user.telegram_contact or "",
        }
    )


@main_bp.route("/api/profile", methods=["POST"])
@login_required
def profile_update():
    contact = str(_payload().get("telegram_contact") or "").strip()
    set_contact(current_user.id, contact)
    database.set_setting("owner_user_id", current_user.id)
    _audit("Обновлён профиль", {"telegram_contact": contact})
    return jsonify({"success": True, "telegram_contact": contact})


@main_bp.route("/api/users")
@login_required
def users_list():
    if not _is_main_admin():
        return _error("Доступ запрещён", 403)
    return jsonify(
        [
            {
                "id": row["id"],
                "username": row["username"],
                "role": row["role"],
                "telegram_contact": row.get("telegram_contact") or "",
                "created_at": _iso(row["created_at"]),
            }
            for row in list_users()
        ]
    )


@main_bp.route("/api/users", methods=["POST"])
@login_required
def users_create():
    if not _is_main_admin():
        return _error("Доступ запрещён", 403)
    data = _payload()
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    if not username or not password:
        return _error("Нужны логин и пароль")
    if User.find_by_username(username):
        return _error("Пользователь уже существует", 409)
    user_id = create_user(username, password, data.get("role") or "user")
    _audit(f"Создан пользователь {username}")
    return jsonify({"success": True, "id": user_id}), 201


@main_bp.route("/api/users/<int:user_id>/password", methods=["POST"])
@login_required
def users_password(user_id: int):
    if not _is_main_admin():
        return _error("Доступ запрещён", 403)
    password = _payload().get("password") or ""
    if not password:
        return _error("Не указан пароль")
    set_password(user_id, password)
    _audit("Сменён пароль пользователя", {"target_user_id": user_id})
    return jsonify({"success": True})


@main_bp.route("/api/users/<int:user_id>/delete", methods=["POST", "DELETE"])
@login_required
def users_delete(user_id: int):
    if not _is_main_admin():
        return _error("Доступ запрещён", 403)
    if count_users() <= 1:
        return _error("Нельзя удалить последнего пользователя")
    if user_id == current_user.id:
        return _error("Нельзя удалить самого себя")
    delete_user(user_id)
    _audit("Удалён пользователь", {"target_user_id": user_id})
    return jsonify({"success": True})


# ---------------------------------------------------------------------------
# Обработчики ошибок
# ---------------------------------------------------------------------------

@main_bp.app_errorhandler(404)
def not_found(error):
    if request.path.startswith("/api/") or request.path.startswith("/media/"):
        return jsonify({"error": "Не найдено", "details": str(error)}), 404
    return render_template("error.html", code=404, message="Страница не найдена"), 404


@main_bp.app_errorhandler(413)
def too_large(error):
    return jsonify({"error": "Файл слишком большой", "details": str(error)}), 413


@main_bp.app_errorhandler(500)
def server_error(error):
    log.exception("Внутренняя ошибка сервера")
    if request.path.startswith("/api/") or request.path.startswith("/media/"):
        return jsonify({"error": "Внутренняя ошибка сервера", "details": str(error)}), 500
    return render_template("error.html", code=500, message="Внутренняя ошибка сервера"), 500
