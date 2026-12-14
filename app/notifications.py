"""Уведомления администратору в Telegram."""
import logging

from .config import Config
from .telegram_session import manager

log = logging.getLogger("notifications")


async def notify_admin(message: str) -> bool:
    if not Config.ADMIN_NOTIFY_ENABLED or not Config.ADMIN_CHAT_ID:
        return False
    try:
        client = await manager.get_client()
        if not await client.is_user_authorized():
            return False
        await client.send_message(Config.ADMIN_CHAT_ID, message)
        return True
    except Exception as exc:
        log.warning("Не удалось отправить уведомление администратору: %s", exc)
        return False


def notify_admin_sync(message: str) -> bool:
    if not Config.ADMIN_NOTIFY_ENABLED or not Config.ADMIN_CHAT_ID:
        return False
    try:
        return manager.run(notify_admin(message), timeout=30)
    except Exception as exc:
        log.warning("Не удалось отправить уведомление администратору: %s", exc)
        return False
