"""Ежедневный отчёт бота: статистика и отправка администратору."""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

log = logging.getLogger("reports")

LOW_QUEUE_THRESHOLD = 100

_TRUE_VALUES = ("1", "true", "yes", "on", "да")


def _enabled(value) -> bool:
    return str(value).strip().lower() in _TRUE_VALUES


def format_report(stats: dict, generated_at: datetime) -> str:
    """Формирует текст отчёта в заданном формате."""
    return (
        "ЕЖЕДНЕВНЫЙ ОТЧЕТ БОТА\n"
        "\n"
        "СТАТИСТИКА ЗА ДЕНЬ:\n"
        f"Отправлено сегодня: {int(stats.get('sent_today', 0))}\n"
        f"Фото: {int(stats.get('photos_today', 0))}\n"
        f"Видео: {int(stats.get('videos_today', 0))}\n"
        f"Альбомов: {int(stats.get('albums_today', 0))}\n"
        "\n"
        "ОБЩАЯ СТАТИСТИКА:\n"
        f"Загружено в БД: {int(stats.get('total_loaded', 0))}\n"
        f"Отправлено всего: {int(stats.get('total_sent', 0))}\n"
        f"Осталось готовых: {int(stats.get('ready', 0))}\n"
        "\n"
        f"Отчет сгенерирован: {generated_at:%Y-%m-%d %H:%M:%S}"
    )


def collect_stats() -> dict:
    """Собирает показатели отчёта с учётом часового пояса приложения."""
    from . import database
    from .config import Config

    tz = Config.TIMEZONE
    today = "(NOW() AT TIME ZONE %s)::date"

    def scalar(sql: str, params=()) -> int:
        row = database.fetch_one(sql, params)
        return int(row["c"]) if row else 0

    sent_today = scalar(
        "SELECT count(*) AS c FROM sent_messages "
        "WHERE status = 'success' "
        f"AND (COALESCE(sent_at, NOW()) AT TIME ZONE %s)::date = {today}",
        (tz, tz),
    )
    photos_today = scalar(
        "SELECT count(*) AS c FROM channel_messages "
        "WHERE media_type = 'photo' AND has_media = TRUE "
        "AND media_data IS NOT NULL "
        f"AND (created_at AT TIME ZONE %s)::date = {today}",
        (tz, tz),
    )
    videos_today = scalar(
        "SELECT count(*) AS c FROM channel_messages "
        "WHERE media_type = 'video' AND has_media = TRUE "
        "AND media_data IS NOT NULL "
        f"AND (created_at AT TIME ZONE %s)::date = {today}",
        (tz, tz),
    )
    albums_today = scalar(
        "SELECT count(*) AS c FROM channel_messages "
        "WHERE is_album = TRUE AND COALESCE(album_position, 0) = 0 "
        f"AND (created_at AT TIME ZONE %s)::date = {today}",
        (tz, tz),
    )
    total_loaded = scalar("SELECT count(*) AS c FROM channel_messages")
    total_sent = scalar(
        "SELECT count(*) AS c FROM sent_messages WHERE status = 'success'"
    )
    ready = count_ready()
    return {
        "sent_today": sent_today,
        "photos_today": photos_today,
        "videos_today": videos_today,
        "albums_today": albums_today,
        "total_loaded": total_loaded,
        "total_sent": total_sent,
        "ready": ready,
    }


def count_ready() -> int:
    """Количество сообщений, готовых к отправке (for_sending)."""
    from . import database

    row = database.fetch_one(
        "SELECT count(*) AS c FROM channel_messages "
        "WHERE status = 'for_sending' AND (is_album = FALSE OR album_position = 0)"
    )
    return int(row["c"]) if row else 0


def format_low_queue(count: int, generated_at: datetime) -> str:
    return (
        "ВНИМАНИЕ: МАЛО СООБЩЕНИЙ ДЛЯ ОТПРАВКИ\n"
        "\n"
        f"Осталось в очереди for_sending: {int(count)}\n"
        f"Порог уведомления: {LOW_QUEUE_THRESHOLD}\n"
        "Пополните очередь в редакторе БД.\n"
        "\n"
        f"Сообщение сформировано: {generated_at:%Y-%m-%d %H:%M:%S}"
    )


def build_report() -> str:
    """Собирает статистику и возвращает готовый текст отчёта."""
    from .config import Config

    generated_at = datetime.now(ZoneInfo(Config.TIMEZONE))
    return format_report(collect_stats(), generated_at)


def _normalize_recipient(raw):
    raw = str(raw).strip() if raw is not None else ""
    if raw in ("", "0"):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return raw if raw.startswith("@") else f"@{raw}"


def get_owner_contact(user_id: int = None):
    """Контакт пользователя из system_users."""
    from . import database

    if user_id is None:
        user_id = database.fetch_user_id_by_db(database.get_current_db())
    if user_id is None:
        return None
    row = database.fetch_one_system(
        "SELECT telegram_contact FROM system_users WHERE id = %s", (user_id,)
    )
    if row and (row["telegram_contact"] or "").strip():
        return _normalize_recipient(row["telegram_contact"])
    return None


def get_report_recipient(user_id: int = None):
    """Получатель: контакт пользователя, затем admin_chat_id, затем .env."""
    from . import database
    from .config import Config

    recipient = get_owner_contact(user_id)
    if recipient is not None:
        return recipient
    recipient = _normalize_recipient(database.get_setting("admin_chat_id", ""))
    if recipient is not None:
        return recipient
    return _normalize_recipient(Config.ADMIN_CHAT_ID)


async def send_report(scheduled: bool = False, user_id: int = None, db_name: str = None) -> dict:
    """Формирует и отправляет отчёт пользователя в его персональной БД."""
    from . import database

    if db_name is None and user_id is not None:
        db_name = database.fetch_db_name(user_id)
    if db_name is None:
        db_name = database.get_current_db()
    with database.use_db(db_name):
        return await _send_report(scheduled)


async def send_reports_all(scheduled: bool = True) -> list:
    """Ежедневный отчёт по каждому активному пользователю."""
    from . import database

    results = []
    for row in database.list_user_dbs(active_only=True):
        try:
            result = await send_report(
                scheduled=scheduled, user_id=row["id"], db_name=row["db_name"]
            )
            results.append({"user_id": row["id"], **result})
        except Exception as exc:
            log.warning("Отчёт пользователя %s не отправлен: %s", row["id"], exc)
            results.append({"user_id": row["id"], "sent": False, "error": str(exc)})
    return results


async def _send_report(scheduled: bool = False) -> dict:
    """Формирует и отправляет отчёт администратору."""
    from . import database
    from .telegram_session import manager

    if scheduled and not _enabled(database.get_setting("report_enabled", "true")):
        return {"sent": False, "reason": "report_disabled"}

    recipient = get_report_recipient()
    if recipient is None:
        database.log_event(
            "WARNING",
            "Ежедневный отчёт не отправлен: не задан получатель",
            {"scheduled": scheduled},
        )
        return {"sent": False, "reason": "admin_chat_id_not_set"}

    report = build_report()
    try:
        client = await manager.get_client(database.get_current_db())
        if not await client.is_user_authorized():
            return {"sent": False, "reason": "not_authorized", "report": report}
        await client.send_message(recipient, report)
    except Exception as exc:
        log.warning("Не удалось отправить ежедневный отчёт: %s", exc)
        database.log_event(
            "ERROR",
            "Ошибка отправки ежедневного отчёта",
            {"error": str(exc), "recipient": str(recipient), "scheduled": scheduled},
        )
        return {"sent": False, "reason": "error", "error": str(exc), "report": report}

    database.log_event(
        "INFO",
        "Ежедневный отчёт отправлен",
        {"recipient": str(recipient), "scheduled": scheduled},
    )
    return {"sent": True, "recipient": str(recipient), "report": report}


async def send_low_queue_alert(user_id: int = None, db_name: str = None) -> dict:
    """Уведомляет владельца, если готовых к отправке сообщений меньше порога."""
    from . import database

    if db_name is None and user_id is not None:
        db_name = database.fetch_db_name(user_id)
    if db_name is None:
        db_name = database.get_current_db()
    with database.use_db(db_name):
        return await _send_low_queue_alert()


async def send_low_queue_alerts_all() -> list:
    """Уведомление о низкой очереди по каждому активному пользователю."""
    from . import database

    results = []
    for row in database.list_user_dbs(active_only=True):
        try:
            result = await send_low_queue_alert(
                user_id=row["id"], db_name=row["db_name"]
            )
            results.append({"user_id": row["id"], **result})
        except Exception as exc:
            log.warning("Уведомление пользователя %s не отправлено: %s", row["id"], exc)
            results.append({"user_id": row["id"], "sent": False, "error": str(exc)})
    return results


async def _send_low_queue_alert() -> dict:
    from . import database
    from .config import Config
    from .telegram_session import manager

    count = count_ready()
    try:
        fallback = database.get_system_setting("low_queue_threshold", LOW_QUEUE_THRESHOLD)
        threshold = int(
            database.get_setting("low_queue_threshold", fallback) or fallback
        )
    except (TypeError, ValueError):
        threshold = LOW_QUEUE_THRESHOLD
    if count >= threshold:
        return {"sent": False, "reason": "enough", "count": count}

    recipient = get_report_recipient()
    if recipient is None:
        database.log_event(
            "WARNING",
            "Уведомление о низкой очереди не отправлено: не задан получатель",
            {"count": count},
        )
        return {"sent": False, "reason": "admin_chat_id_not_set", "count": count}

    text = format_low_queue(
        count, datetime.now(ZoneInfo(Config.TIMEZONE))
    )
    try:
        client = await manager.get_client(database.get_current_db())
        if not await client.is_user_authorized():
            return {"sent": False, "reason": "not_authorized", "count": count}
        await client.send_message(recipient, text)
    except Exception as exc:
        log.warning("Не удалось отправить уведомление о низкой очереди: %s", exc)
        database.log_event(
            "ERROR",
            "Ошибка уведомления о низкой очереди",
            {"error": str(exc), "recipient": str(recipient), "count": count},
        )
        return {"sent": False, "reason": "error", "count": count, "error": str(exc)}

    database.log_event(
        "INFO",
        "Уведомление о низкой очереди отправлено",
        {"recipient": str(recipient), "count": count},
    )
    return {"sent": True, "recipient": str(recipient), "count": count}
