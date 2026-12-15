"""Отправка сообщений в целевые каналы."""
import io
import logging
from datetime import datetime, timezone

from telethon.errors import FloodWaitError

from .. import database, limits
from ..config import Config
from ..notifications import notify_admin
from ..telegram_session import manager

log = logging.getLogger("bot.sender")

ACTIVE_LIMITS = {}
_socketio = None


def set_socketio(socketio) -> None:
    global _socketio
    _socketio = socketio


def get_active_limits() -> list:
    now = datetime.now(timezone.utc).timestamp()
    for channel_id in list(ACTIVE_LIMITS.keys()):
        info = ACTIVE_LIMITS[channel_id]
        remaining = int(info["until"] - now)
        if remaining <= 0:
            ACTIVE_LIMITS.pop(channel_id, None)
        else:
            info["remaining"] = remaining
    return list(ACTIVE_LIMITS.values())


def _emit(event: str, payload: dict) -> None:
    if _socketio is not None:
        try:
            _socketio.emit(event, payload)
        except Exception:
            log.warning("Не удалось отправить событие SocketIO %s", event)


def is_bot_running() -> bool:
    return str(database.get_setting("bot_running", "false")).lower() == "true"


_MIME_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "application/pdf": ".pdf",
    "application/zip": ".zip",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
}


def _file_name(record) -> str:
    mime = record.get("media_mime") or ""
    ext = _MIME_EXT.get(mime) or _MIME_EXT.get(mime.split(";")[0].strip()) or ".bin"
    return f"media_{record['id']}{ext}"


def _bio(record):
    data = record.get("media_data")
    if not data:
        return None
    stream = io.BytesIO(bytes(data))
    stream.name = _file_name(record)
    return stream


def _album_rows(record) -> list:
    """Возвращает все сообщения альбома, начиная с родительского."""
    if not record["is_album"]:
        return [record]
    if record.get("grouped_id"):
        return database.fetch_all(
            "SELECT * FROM channel_messages "
            "WHERE source_chat = %s AND grouped_id = %s "
            "ORDER BY album_position NULLS FIRST, message_id, id",
            (record["source_chat"], record["grouped_id"]),
        )
    parent_msg = record.get("parent_message_id") or record["message_id"]
    return database.fetch_all(
        "SELECT * FROM channel_messages "
        "WHERE source_chat = %s AND (message_id = %s OR parent_message_id = %s) "
        "ORDER BY album_position NULLS FIRST, message_id, id",
        (record["source_chat"], parent_msg, parent_msg),
    )


async def _send_rows(client, entity, record, rows) -> None:
    """Отправляет запись целиком (одно сообщение или альбом)."""
    if record["is_album"]:
        files = [stream for stream in (_bio(row) for row in rows) if stream is not None]
        caption = next((row["caption"] for row in rows if row["caption"]), "") or ""
        if files:
            if len(files) == 1:
                await client.send_file(entity, files[0], caption=caption)
            else:
                await client.send_file(entity, files, caption=caption, album=True)
        else:
            await client.send_message(entity, caption)
    elif record["media_data"]:
        stream = _bio(record)
        force_document = record["media_type"] == "document"
        await client.send_file(
            entity,
            stream,
            caption=record["caption"] or "",
            force_document=force_document,
        )
    else:
        await client.send_message(entity, record["caption"] or "")


def _pick_record(mode: str):
    base = (
        "SELECT * FROM channel_messages "
        "WHERE status = 'for_sending' "
        "AND (is_album = FALSE OR album_position = 0)"
    )
    due_sql = (
        " AND scheduled_date IS NOT NULL "
        "AND scheduled_date <= (NOW() AT TIME ZONE %s)::date "
        "ORDER BY scheduled_date, message_date NULLS LAST, message_id, id LIMIT 1"
    )

    if mode == "scheduled":
        return database.fetch_one(base + due_sql, (Config.TIMEZONE,))

    due = database.fetch_one(base + due_sql, (Config.TIMEZONE,))
    if due:
        return due

    if mode == "random":
        return database.fetch_one(base + " ORDER BY random() LIMIT 1")

    return database.fetch_one(
        base + " ORDER BY message_date NULLS LAST, message_id, id LIMIT 1"
    )


def _mark_status(ids, status: str, error_text: str = None) -> None:
    if not ids:
        return
    database.execute(
        "UPDATE channel_messages SET status = %s WHERE id = ANY(%s)",
        (status, list(ids)),
    )
    if status == "error":
        for record_id in ids:
            database.execute(
                "INSERT INTO error_notifications (message_record_id, error_type, error_text) "
                "VALUES (%s, %s, %s)",
                (record_id, "send", error_text),
            )


def _record_sent(record_id: int, channel: str, status: str, error_text: str = None) -> None:
    database.execute(
        "INSERT INTO sent_messages (message_record_id, target_channel, status, error_text) "
        "VALUES (%s, %s, %s, %s)",
        (record_id, channel, status, error_text),
    )


def resolve_context(user_id: int = None, db_name: str = None):
    """Определяет пару (user_id, db_name) для фоновой операции."""
    if db_name is None and user_id is not None:
        db_name = database.fetch_db_name(user_id)
    if db_name is None:
        db_name = database.get_current_db()
    if user_id is None:
        user_id = database.fetch_user_id_by_db(db_name)
    return user_id, db_name


async def _notify_limit_exhausted(user_id: int, db_name: str, entity: str = None) -> None:
    """Уведомляет пользователя в Telegram об исчерпании лимита."""
    if user_id is None:
        return
    status = limits.limit_status(user_id)
    reset_at = status.get("next_reset_at") or "—"
    text = (
        "Лимит отправки исчерпан. "
        f"Отправлено {status.get('monthly_sent', 0)} из "
        f"{status.get('monthly_limit', 0)}. Сброс: {reset_at}"
    )
    _emit("limit_exhausted", {"user_id": user_id, "message": text, "status": status})
    row = database.fetch_one_system(
        "SELECT telegram_contact FROM system_users WHERE id = %s", (user_id,)
    )
    contact = (row or {}).get("telegram_contact") if row else None
    if not contact:
        return
    try:
        from ..reports import _normalize_recipient

        recipient = _normalize_recipient(contact)
        client = await manager.get_client(db_name)
        await client.send_message(recipient, text)
    except Exception as exc:
        log.warning("Не удалось уведомить о лимите: %s", exc)


def _check_limit(user_id: int, db_name: str, entity: str = None):
    """Возвращает (разрешено, payload_при_запрете)."""
    if user_id is None:
        return True, None
    allowed, reason = limits.check_limit_before_send(user_id)
    if allowed:
        return True, None
    status = limits.limit_status(user_id)
    database.log_event(
        "WARNING",
        "Отправка заблокирована: исчерпан месячный лимит",
        {"user_id": user_id, "reason": reason, "channel": entity, **status},
    )
    return False, {"sent": False, "reason": reason or "limit_exhausted", "limit": status}


async def send_to_channel(
    channel_id: int, user_id: int = None, db_name: str = None
) -> dict:
    user_id, db_name = resolve_context(user_id, db_name)
    with database.use_db(db_name):
        if not is_bot_running():
            return {"sent": False, "reason": "bot_stopped"}

        channel = database.fetch_one(
            "SELECT * FROM target_channels WHERE id = %s", (channel_id,)
        )
        if not channel or not channel["is_active"]:
            return {"sent": False, "reason": "channel_inactive"}

        entity = channel["channel_username"]

        allowed, blocked = _check_limit(user_id, db_name, entity)
        if not allowed:
            await _notify_limit_exhausted(user_id, db_name, entity)
            return blocked

        mode = channel["distribution_mode"] or "round_robin"
        record = _pick_record(mode)
        if record is None:
            return {"sent": False, "reason": "no_messages"}

        client = await manager.get_client(db_name)

        rows = _album_rows(record)
        ids = [row["id"] for row in rows]

        try:
            await _send_rows(client, entity, record, rows)

            _mark_status(ids, "sent")
            for row in rows:
                _record_sent(row["id"], entity, "success")
            database.touch_daily_stat("sent")
            if user_id is not None:
                database.increment_user_stat(user_id, "total_sent", len(rows))
                database.increment_user_stat(user_id, "monthly_sent", len(rows))
            source = record["source_chat"] or "—"
            database.log_event(
                "INFO",
                f"Отправлено: {source} → {entity}",
                {
                    "record_id": record["id"],
                    "source_chat": record["source_chat"],
                    "target_channel": entity,
                    "album": bool(record["is_album"]),
                    "count": len(rows),
                },
            )
            _emit(
                "message_sent",
                {
                    "channel": entity,
                    "source": record["source_chat"],
                    "record_id": record["id"],
                    "count": len(rows),
                },
            )
            return {"sent": True, "record_id": record["id"], "count": len(rows)}

        except FloodWaitError as exc:
            seconds = int(getattr(exc, "seconds", 0) or 0)
            error_text = f"FloodWait: {seconds} сек."
            _mark_status(ids, "error", error_text)
            for row in rows:
                _record_sent(row["id"], entity, "error", error_text)
            database.touch_daily_stat("errors")
            if user_id is not None:
                database.increment_user_stat(user_id, "total_errors", len(rows))
            ACTIVE_LIMITS[channel_id] = {
                "channel_id": channel_id,
                "channel": entity,
                "until": datetime.now(timezone.utc).timestamp() + seconds,
                "remaining": seconds,
            }
            source = record["source_chat"] or "—"
            database.log_event(
                "WARNING",
                f"Flood-wait: {source} → {entity}",
                {
                    "seconds": seconds,
                    "record_id": record["id"],
                    "source_chat": record["source_chat"],
                    "target_channel": entity,
                    "album": bool(record["is_album"]),
                    "count": len(rows),
                },
            )
            _emit(
                "flood_wait",
                {"channel": entity, "channel_id": channel_id, "seconds": seconds},
            )
            await notify_admin(
                f"Flood-wait {seconds} сек. при отправке в {entity}. "
                f"Сообщение id={record['id']} помечено error."
            )
            return {"sent": False, "reason": "flood_wait", "seconds": seconds}

        except Exception as exc:
            log.exception("Ошибка отправки в %s", entity)
            _mark_status(ids, "error", str(exc))
            for row in rows:
                _record_sent(row["id"], entity, "error", str(exc))
            database.touch_daily_stat("errors")
            if user_id is not None:
                database.increment_user_stat(user_id, "total_errors", len(rows))
            source = record["source_chat"] or "—"
            database.log_event(
                "ERROR",
                f"Ошибка отправки: {source} → {entity}",
                {
                    "error": str(exc),
                    "record_id": record["id"],
                    "source_chat": record["source_chat"],
                    "target_channel": entity,
                    "album": bool(record["is_album"]),
                    "count": len(rows),
                },
            )
            await notify_admin(f"Ошибка отправки в {entity}: {exc}")
            return {"sent": False, "reason": "error", "error": str(exc)}


async def publish_now(
    record_ids: list, user_id: int = None, db_name: str = None
) -> dict:
    """Публикует выбранные записи во все активные каналы немедленно."""
    user_id, db_name = resolve_context(user_id, db_name)
    with database.use_db(db_name):
        return await _publish_now(record_ids, user_id, db_name)


async def _publish_now(record_ids: list, user_id: int, db_name: str) -> dict:
    try:
        ids = [int(item) for item in record_ids]
    except (TypeError, ValueError):
        return {"error": "Некорректные id записей"}
    if not ids:
        return {"error": "Не указаны записи для публикации"}

    allowed, blocked = _check_limit(user_id, db_name)
    if not allowed:
        await _notify_limit_exhausted(user_id, db_name)
        return blocked

    selected = database.fetch_all(
        "SELECT * FROM channel_messages WHERE id = ANY(%s)", (ids,)
    )
    if not selected:
        return {"error": "Записи не найдены"}

    records = {}
    for row in selected:
        if row["is_album"] and row["album_position"] not in (None, 0):
            parent = database.fetch_one(
                "SELECT * FROM channel_messages "
                "WHERE source_chat = %s AND message_id = %s",
                (row["source_chat"], row["parent_message_id"]),
            )
            if parent is None:
                return {"error": f"Не найден родитель альбома для записи {row['id']}"}
            records[parent["id"]] = parent
        else:
            records[row["id"]] = row

    channels = database.fetch_all(
        "SELECT * FROM target_channels WHERE is_active = TRUE ORDER BY id"
    )
    if not channels:
        return {"error": "Нет активных целевых каналов"}

    results = []
    publishable = []
    for record in records.values():
        rows = _album_rows(record)
        if record["status"] != "for_sending":
            results.append(
                {
                    "id": record["id"],
                    "sent": 0,
                    "skipped": "not_for_sending",
                    "channels": [],
                }
            )
            database.log_event(
                "WARNING",
                "Ручная публикация пропущена: статус не for_sending",
                {"record_id": record["id"], "status": record["status"]},
            )
            continue
        if any(row["status"] == "edit" for row in rows):
            results.append(
                {"id": record["id"], "sent": 0, "skipped": "edit", "channels": []}
            )
            database.log_event(
                "WARNING",
                "Ручная публикация пропущена: статус edit",
                {"record_id": record["id"]},
            )
            continue
        publishable.append((record, rows))

    if not publishable:
        return {"success": True, "published": 0, "results": results}

    try:
        client = await manager.get_client(db_name)
    except Exception as exc:
        return {"error": f"Telegram недоступен: {exc}"}

    published = 0
    for record, rows in publishable:
        per_channel = []
        success = 0
        for channel in channels:
            entity = channel["channel_username"]
            try:
                await _send_rows(client, entity, record, rows)
                for row in rows:
                    _record_sent(row["id"], entity, "success")
                if user_id is not None:
                    database.increment_user_stat(user_id, "total_sent", len(rows))
                    database.increment_user_stat(user_id, "monthly_sent", len(rows))
                success += 1
                per_channel.append({"channel": entity, "sent": True})
                source = record["source_chat"] or "—"
                database.log_event(
                    "INFO",
                    f"Опубликовано: {source} → {entity}",
                    {
                        "record_id": record["id"],
                        "source_chat": record["source_chat"],
                        "target_channel": entity,
                        "album": bool(record["is_album"]),
                        "count": len(rows),
                        "manual": True,
                    },
                )
                _emit(
                    "message_sent",
                    {
                        "channel": entity,
                        "source": record["source_chat"],
                        "record_id": record["id"],
                        "count": len(rows),
                    },
                )
            except FloodWaitError as exc:
                seconds = int(getattr(exc, "seconds", 0) or 0)
                error_text = f"FloodWait: {seconds} сек."
                for row in rows:
                    _record_sent(row["id"], entity, "error", error_text)
                if user_id is not None:
                    database.increment_user_stat(user_id, "total_errors", len(rows))
                ACTIVE_LIMITS[channel["id"]] = {
                    "channel_id": channel["id"],
                    "channel": entity,
                    "until": datetime.now(timezone.utc).timestamp() + seconds,
                    "remaining": seconds,
                }
                per_channel.append(
                    {
                        "channel": entity,
                        "sent": False,
                        "reason": "flood_wait",
                        "seconds": seconds,
                    }
                )
                source = record["source_chat"] or "—"
                database.log_event(
                    "WARNING",
                    f"Flood-wait при публикации: {source} → {entity}",
                    {
                        "seconds": seconds,
                        "record_id": record["id"],
                        "source_chat": record["source_chat"],
                        "target_channel": entity,
                        "album": bool(record["is_album"]),
                        "count": len(rows),
                        "manual": True,
                    },
                )
                _emit(
                    "flood_wait",
                    {"channel": entity, "channel_id": channel["id"], "seconds": seconds},
                )
            except Exception as exc:
                log.exception("Ошибка ручной публикации в %s", entity)
                for row in rows:
                    _record_sent(row["id"], entity, "error", str(exc))
                if user_id is not None:
                    database.increment_user_stat(user_id, "total_errors", len(rows))
                per_channel.append(
                    {
                        "channel": entity,
                        "sent": False,
                        "reason": "error",
                        "error": str(exc),
                    }
                )
                source = record["source_chat"] or "—"
                database.log_event(
                    "ERROR",
                    f"Ошибка публикации: {source} → {entity}",
                    {
                        "error": str(exc),
                        "record_id": record["id"],
                        "source_chat": record["source_chat"],
                        "target_channel": entity,
                        "album": bool(record["is_album"]),
                        "count": len(rows),
                        "manual": True,
                    },
                )

        id_list = [row["id"] for row in rows]
        if success:
            _mark_status(id_list, "sent")
            database.touch_daily_stat("sent")
            published += 1
        results.append(
            {
                "id": record["id"],
                "sent": success,
                "total_channels": len(channels),
                "channels": per_channel,
            }
        )

    return {"success": True, "published": published, "results": results}
