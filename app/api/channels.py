"""Управление целевыми каналами и проверка прав."""
import logging

from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required

from .. import database
from ..scheduler import scheduler_manager
from ..telegram_session import manager

log = logging.getLogger("api.channels")

DISTRIBUTION_MODES = ("round_robin", "random", "scheduled")

channels_bp = Blueprint("channels", __name__, url_prefix="/api")


def _payload():
    return request.get_json(silent=True) or request.form.to_dict() or {}


def _error(message: str, status: int = 400, details: str = None):
    body = {"error": message}
    if details:
        body["details"] = details
    return jsonify(body), status


def _serialize(row) -> dict:
    return {
        "id": row["id"],
        "channel_username": row["channel_username"],
        "is_active": row["is_active"],
        "distribution_mode": row["distribution_mode"],
        "schedule_times": row["schedule_times"],
        "can_post": row["can_post"],
        "created_at": row["created_at"].isoformat() if row.get("created_at") else None,
    }


@channels_bp.route("/channels")
@login_required
def list_channels():
    rows = database.fetch_all("SELECT * FROM target_channels ORDER BY id")
    return jsonify([_serialize(row) for row in rows])


@channels_bp.route("/channels/add", methods=["POST"])
@login_required
def add_channel():
    data = _payload()
    username = (data.get("channel_username") or "").strip()
    if not username:
        return _error("Не указан канал")
    if not username.startswith("@"):
        username = "@" + username

    schedule_times = (data.get("schedule_times") or database.get_setting("default_schedule_times", "09:00")).strip()
    distribution_mode = data.get("distribution_mode") or "round_robin"
    if distribution_mode not in DISTRIBUTION_MODES:
        distribution_mode = "round_robin"

    warning = None
    can_post = False
    is_active = True
    try:
        rights = manager.check_rights(username)
        can_post = bool(rights.get("can_post"))
        if not can_post:
            is_active = False
            warning = "У бота нет прав на публикацию — канал добавлен неактивным"
    except Exception as exc:
        is_active = False
        warning = f"Не удалось проверить права: {exc}"
        log.warning("Проверка прав канала %s: %s", username, exc)

    row = database.fetch_one(
        """
        INSERT INTO target_channels
            (channel_username, is_active, distribution_mode, schedule_times, can_post)
        VALUES (%s, %s, %s, %s, %s)
        ON CONFLICT (channel_username) DO UPDATE
            SET is_active = EXCLUDED.is_active,
                distribution_mode = EXCLUDED.distribution_mode,
                schedule_times = EXCLUDED.schedule_times,
                can_post = EXCLUDED.can_post
        RETURNING *
        """,
        (username, is_active, distribution_mode, schedule_times, can_post),
    )
    scheduler_manager.reload_channel(row["id"])
    database.log_event(
        "INFO",
        f"Добавлен/обновлён канал {username}",
        {"user": current_user.username, "audit": True, "can_post": can_post},
    )
    result = _serialize(row)
    if warning:
        result["warning"] = warning
    return jsonify(result), 201


@channels_bp.route("/channels/<int:channel_id>/update", methods=["POST"])
@login_required
def update_channel(channel_id: int):
    data = _payload()
    row = database.fetch_one("SELECT * FROM target_channels WHERE id = %s", (channel_id,))
    if not row:
        return _error("Канал не найден", 404)

    schedule_times = data.get("schedule_times", row["schedule_times"])
    distribution_mode = data.get("distribution_mode", row["distribution_mode"])
    if distribution_mode not in DISTRIBUTION_MODES:
        distribution_mode = "round_robin"
    is_active = data.get("is_active", row["is_active"])
    if isinstance(is_active, str):
        is_active = is_active.lower() in ("1", "true", "yes", "on", "да")

    updated = database.fetch_one(
        """
        UPDATE target_channels
        SET schedule_times = %s, distribution_mode = %s, is_active = %s
        WHERE id = %s RETURNING *
        """,
        (schedule_times, distribution_mode, bool(is_active), channel_id),
    )
    scheduler_manager.reload_channel(channel_id)
    return jsonify(_serialize(updated))


@channels_bp.route("/channels/<int:channel_id>/toggle", methods=["POST"])
@login_required
def toggle_channel(channel_id: int):
    row = database.fetch_one("SELECT * FROM target_channels WHERE id = %s", (channel_id,))
    if not row:
        return _error("Канал не найден", 404)
    updated = database.fetch_one(
        "UPDATE target_channels SET is_active = NOT is_active WHERE id = %s RETURNING *",
        (channel_id,),
    )
    scheduler_manager.reload_channel(channel_id)
    return jsonify(_serialize(updated))


@channels_bp.route("/channels/<int:channel_id>/delete", methods=["POST", "DELETE"])
@login_required
def delete_channel(channel_id: int):
    database.execute("DELETE FROM target_channels WHERE id = %s", (channel_id,))
    scheduler_manager.remove_channel(channel_id)
    return jsonify({"success": True})
