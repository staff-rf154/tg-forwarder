"""Загрузка сообщений из каналов-источников в PostgreSQL."""
import io
import logging
import threading

from PIL import Image, ImageDraw

from .. import database
from ..config import Config
from ..notifications import notify_admin
from ..telegram_session import manager

log = logging.getLogger("bot.loader")

PHOTO_MAX_SIDE = 300
JPEG_QUALITY = 85
BATCH_SIZE = 100

_load_lock = threading.Lock()
_progress = {
    "running": False,
    "state": "idle",
    "source": None,
    "loaded": 0,
    "errors": 0,
    "total": None,
    "percent": None,
    "message": "",
}


def get_progress() -> dict:
    """Возвращает снимок состояния загрузки."""
    with _load_lock:
        return dict(_progress)


def try_start_load() -> bool:
    """Помечает загрузку запущенной. False — если уже идёт другая."""
    with _load_lock:
        if _progress["running"]:
            return False
        _progress.update(
            {
                "running": True,
                "state": "started",
                "source": None,
                "loaded": 0,
                "errors": 0,
                "total": None,
                "percent": None,
                "message": "Загрузка запущена",
            }
        )
        return True


def finish_load(socketio=None, error=None, loaded=None, errors=None) -> None:
    """Завершает загрузку и публикует итоговое состояние."""
    with _load_lock:
        if loaded is not None:
            _progress["loaded"] = loaded
            _progress["total"] = None
            _progress["percent"] = None
        if errors is not None:
            _progress["errors"] = errors
        _progress["running"] = False
        if error:
            _progress["state"] = "error"
            _progress["message"] = f"Ошибка загрузки: {error}"
        else:
            _progress["state"] = "finished"
            _progress["message"] = "Загрузка завершена"
            if _progress.get("total"):
                _progress["loaded"] = _progress.get("total")
                _progress["percent"] = 100.0
        payload = dict(_progress)
    _emit(socketio, payload)


def _emit(socketio, payload: dict) -> None:
    if socketio is None:
        return
    try:
        socketio.emit("loader_progress", payload)
    except Exception:
        log.exception("Не удалось отправить событие loader_progress")


def _publish(socketio, **fields) -> None:
    with _load_lock:
        _progress.update(fields)
        total = _progress.get("total")
        loaded = _progress.get("loaded") or 0
        if total:
            _progress["percent"] = round(min(100.0, loaded * 100.0 / total), 1)
        else:
            _progress["percent"] = None
        payload = dict(_progress)
    _emit(socketio, payload)


def _photo_thumbnail(data: bytes):
    try:
        image = Image.open(io.BytesIO(data))
        image = image.convert("RGB")
        image.thumbnail((PHOTO_MAX_SIDE, PHOTO_MAX_SIDE))
        out = io.BytesIO()
        image.save(out, format="JPEG", quality=JPEG_QUALITY)
        return out.getvalue(), "image/jpeg"
    except Exception as exc:
        log.warning("Не удалось создать превью фото: %s", exc)
        return None, None


def _video_thumbnail():
    try:
        image = Image.new("RGB", (300, 200), (28, 28, 28))
        draw = ImageDraw.Draw(image)
        draw.polygon([(120, 60), (120, 140), (190, 100)], fill=(230, 230, 230))
        out = io.BytesIO()
        image.save(out, format="PNG")
        return out.getvalue(), "image/png"
    except Exception as exc:
        log.warning("Не удалось создать заглушку видео: %s", exc)
        return None, None


def _media_type(message):
    if getattr(message, "photo", None):
        return "photo"
    if getattr(message, "video", None) or getattr(message, "gif", None):
        return "video"
    if getattr(message, "document", None) or getattr(message, "audio", None) or getattr(message, "voice", None):
        return "document"
    return None


def _insert_record(record: dict) -> int:
    return database.insert_returning_id(
        """
        INSERT INTO channel_messages
            (message_id, source_chat, message_date, caption, has_media, media_type,
             media_data, media_size, media_mime, thumbnail_data, thumbnail_mime,
             status, is_album, parent_message_id, album_position, grouped_id)
        VALUES
            (%s, %s, %s, %s, %s, %s,
             %s, %s, %s, %s, %s,
             %s, %s, %s, %s, %s)
        RETURNING id
        """,
        (
            record["message_id"],
            record["source_chat"],
            record["message_date"],
            record["caption"],
            record["has_media"],
            record["media_type"],
            database.to_bytea(record["media_data"]),
            record["media_size"],
            record["media_mime"],
            database.to_bytea(record["thumbnail_data"]),
            record["thumbnail_mime"],
            record["status"],
            record["is_album"],
            record["parent_message_id"],
            record["album_position"],
            record["grouped_id"],
        ),
    )


def _existing_ids(source_chat: str) -> set:
    rows = database.fetch_all(
        "SELECT message_id FROM channel_messages WHERE source_chat = %s",
        (source_chat,),
    )
    return {row["message_id"] for row in rows}


async def _process_message(client, source_chat, message, existing, album_state, counters):
    if message.id in existing:
        return False

    caption = message.message or ""
    media_type = _media_type(message)
    has_media = media_type is not None
    media_data = None
    media_size = None
    media_mime = None
    thumb_data = None
    thumb_mime = None
    status = "loaded"
    grouped_id = getattr(message, "grouped_id", None)
    is_album = bool(grouped_id)
    parent_message_id = None
    album_position = None

    if is_album:
        group = album_state.get(message.grouped_id)
        if group is None:
            album_state[message.grouped_id] = {"parent": message.id, "pos": 0}
            album_position = 0
        else:
            parent_message_id = group["parent"]
            group["pos"] += 1
            album_position = group["pos"]

    if has_media:
        file_info = getattr(message, "file", None)
        declared_size = getattr(file_info, "size", None)
        media_mime = getattr(file_info, "mime_type", None)
        if declared_size and declared_size > Config.MAX_MEDIA_SIZE:
            status = "error"
            counters["errors"] += 1
            await notify_admin(
                f"Медиа превышает лимит 10 МБ: {source_chat}, message_id={message.id}, "
                f"размер={declared_size} байт. Сообщение помечено error."
            )
        else:
            try:
                data = await client.download_media(message, file=bytes)
                if data:
                    if len(data) > Config.MAX_MEDIA_SIZE:
                        status = "error"
                        counters["errors"] += 1
                        await notify_admin(
                            f"Медиа превышает лимит 10 МБ: {source_chat}, "
                            f"message_id={message.id}. Сообщение помечено error."
                        )
                    else:
                        media_data = data
                        media_size = len(data)
                        if media_type == "photo":
                            thumb_data, thumb_mime = _photo_thumbnail(data)
                        elif media_type == "video":
                            thumb_data, thumb_mime = _video_thumbnail()
            except Exception as exc:
                status = "error"
                counters["errors"] += 1
                log.exception("Ошибка скачивания медиа %s/%s", source_chat, message.id)
                await notify_admin(
                    f"Ошибка скачивания медиа {source_chat}, message_id={message.id}: {exc}"
                )

    _insert_record(
        {
            "message_id": message.id,
            "source_chat": source_chat,
            "message_date": message.date,
            "caption": caption,
            "has_media": has_media,
            "media_type": media_type,
            "media_data": media_data,
            "media_size": media_size,
            "media_mime": media_mime,
            "thumbnail_data": thumb_data,
            "thumbnail_mime": thumb_mime,
            "status": status,
            "is_album": is_album,
            "parent_message_id": parent_message_id,
            "album_position": album_position,
            "grouped_id": grouped_id,
        }
    )
    existing.add(message.id)
    counters["loaded"] += 1
    database.touch_daily_stat("loaded")
    return True


async def _total_messages(client, entity):
    """Пытается узнать общее число сообщений источника."""
    try:
        probe = await client.get_messages(entity, limit=0)
        total = getattr(probe, "total", None)
        if total is None and isinstance(probe, (list, tuple)):
            total = len(probe) or None
        return int(total) if total else None
    except Exception as exc:
        log.warning("Не удалось определить общее число сообщений: %s", exc)
        return None


def _source_complete_key(source_chat: str) -> str:
    return f"source_complete:{source_chat}"


def _is_source_complete(source_chat: str) -> bool:
    value = database.get_setting(_source_complete_key(source_chat), "false")
    return str(value).lower() == "true"


def _mark_source_complete(source_chat: str) -> None:
    database.set_setting(_source_complete_key(source_chat), "true")


def _normalize_albums(source_chat: str, grouped_ids) -> None:
    """Выравнивает порядок альбома по message_id, даже если он разбит на пачки."""
    grouped_ids = [item for item in grouped_ids if item]
    if not grouped_ids:
        return
    database.execute(
        """
        WITH ranked AS (
            SELECT id,
                   row_number() OVER (
                       PARTITION BY grouped_id ORDER BY message_id, id
                   ) - 1 AS pos,
                   first_value(message_id) OVER (
                       PARTITION BY grouped_id ORDER BY message_id, id
                   ) AS parent_msg
            FROM channel_messages
            WHERE source_chat = %s AND grouped_id = ANY(%s)
        )
        UPDATE channel_messages cm
        SET album_position = ranked.pos,
            parent_message_id = CASE
                WHEN ranked.pos = 0 THEN NULL ELSE ranked.parent_msg
            END,
            is_album = TRUE
        FROM ranked
        WHERE cm.id = ranked.id
        """,
        (source_chat, grouped_ids),
    )


async def load_source(source: str, socketio=None) -> dict:
    client = await manager.get_client()
    entity = await client.get_entity(source)
    source_chat = source

    existing = _existing_ids(source_chat)
    total = await _total_messages(client, entity)
    complete = _is_source_complete(source_chat) and bool(existing)
    if not complete and total is not None and len(existing) >= total:
        _mark_source_complete(source_chat)
        complete = True

    album_state = {}
    counters = {"loaded": 0, "errors": 0}

    if not complete:
        progress_loaded = min(len(existing), total) if total else len(existing)
        _publish(
            socketio,
            state="loading",
            source=source_chat,
            loaded=progress_loaded,
            errors=0,
            total=total,
            message=f"Загрузка источника {source_chat}",
        )
        offset_id = 0
        while True:
            batch = await client.get_messages(entity, limit=BATCH_SIZE, offset_id=offset_id)
            if not batch:
                break
            for message in batch:
                inserted = await _process_message(
                    client, source_chat, message, existing, album_state, counters
                )
                if inserted:
                    progress_loaded += 1
                    if progress_loaded % 10 == 0:
                        _publish(
                            socketio,
                            state="loading",
                            source=source_chat,
                            loaded=progress_loaded,
                            errors=counters["errors"],
                            total=total,
                            message=f"Загрузка источника {source_chat}",
                        )
            offset_id = batch[-1].id
            _normalize_albums(source_chat, album_state.keys())
            _publish(
                socketio,
                state="loading",
                source=source_chat,
                loaded=progress_loaded,
                errors=counters["errors"],
                total=total,
                message=f"Загрузка источника {source_chat}",
            )
            if len(batch) < BATCH_SIZE:
                break
        _normalize_albums(source_chat, album_state.keys())
        _mark_source_complete(source_chat)
    else:
        max_existing = max(existing)
        _publish(
            socketio,
            state="loading",
            source=source_chat,
            loaded=0,
            errors=0,
            total=None,
            message=f"Загрузка новых сообщений источника {source_chat}",
        )
        async for message in client.iter_messages(entity, min_id=max_existing, limit=None):
            inserted = await _process_message(
                client, source_chat, message, existing, album_state, counters
            )
            if inserted and counters["loaded"] % 20 == 0:
                _normalize_albums(source_chat, album_state.keys())
                _publish(
                    socketio,
                    state="loading",
                    source=source_chat,
                    loaded=counters["loaded"],
                    errors=counters["errors"],
                    total=None,
                    message=f"Загрузка новых сообщений источника {source_chat}",
                )
        _normalize_albums(source_chat, album_state.keys())

    if counters["errors"]:
        database.touch_daily_stat("errors", counters["errors"])

    _publish(
        socketio,
        state="loading",
        source=source_chat,
        loaded=counters["loaded"],
        errors=counters["errors"],
        total=None,
        message=f"Источник {source_chat} обработан",
    )
    return {
        "source": source_chat,
        "loaded": counters["loaded"],
        "errors": counters["errors"],
        "total": total,
        "mode": "incremental" if complete else "full",
    }


async def load_all(socketio=None, user_id: int = None, db_name: str = None) -> list:
    if db_name is None and user_id is not None:
        db_name = database.fetch_db_name(user_id)
    if db_name is None:
        db_name = database.get_current_db()
    if user_id is None:
        user_id = database.fetch_user_id_by_db(db_name)
    with database.use_db(db_name):
        results = []
        for source in database.get_sources():
            try:
                results.append(await load_source(source, socketio=socketio))
            except Exception as exc:
                log.exception("Ошибка загрузки источника %s", source)
                database.log_event("ERROR", f"Ошибка загрузки источника {source}", {"error": str(exc)})
                await notify_admin(f"Ошибка загрузки источника {source}: {exc}")
                results.append({"source": source, "loaded": 0, "errors": 1, "error": str(exc)})
        loaded = sum(int(item.get("loaded", 0)) for item in results)
        errors = sum(int(item.get("errors", 0)) for item in results)
        if user_id is not None:
            if loaded:
                database.increment_user_stat(user_id, "total_loaded", loaded)
            if errors:
                database.increment_user_stat(user_id, "total_errors", errors)
        return results
