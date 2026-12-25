"""Восстановление пароля веб-панели по одноразовому коду в Telegram."""
import hashlib
import hmac
import logging
import os
import secrets

log = logging.getLogger("password_reset")

CODE_LENGTH = 6
CODE_TTL_MINUTES = 10
MAX_CODE_ATTEMPTS = 5
RESEND_COOLDOWN_SECONDS = 60


def generate_code() -> str:
    """Возвращает случайный 6-значный код с ведущими нулями."""
    return f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"


def _secret() -> bytes:
    return os.getenv("SECRET_KEY", "dev-secret-change-me").encode("utf-8")


def hash_code(code: str) -> str:
    return hmac.new(_secret(), str(code).encode("utf-8"), hashlib.sha256).hexdigest()


def codes_match(code: str, code_hash: str) -> bool:
    return hmac.compare_digest(hash_code(code), str(code_hash or ""))


def can_request_code(user_id: int) -> bool:
    from . import database

    row = database.fetch_one_system(
        "SELECT 1 FROM password_resets WHERE user_id = %s "
        "AND created_at > NOW() - (%s * INTERVAL '1 second') LIMIT 1",
        (user_id, RESEND_COOLDOWN_SECONDS),
    )
    return row is None


def invalidate_codes(user_id: int) -> None:
    from . import database

    database.execute_system(
        "UPDATE password_resets SET used_at = NOW() "
        "WHERE user_id = %s AND used_at IS NULL",
        (user_id,),
    )


def create_code(user_id: int) -> str:
    from . import database

    code = generate_code()
    invalidate_codes(user_id)
    database.execute_system(
        "INSERT INTO password_resets (user_id, code_hash, expires_at) "
        "VALUES (%s, %s, NOW() + (%s * INTERVAL '1 minute'))",
        (user_id, hash_code(code), CODE_TTL_MINUTES),
    )
    return code


def _active_reset(user_id: int):
    from . import database

    return database.fetch_one_system(
        "SELECT id, code_hash, attempts FROM password_resets "
        "WHERE user_id = %s AND used_at IS NULL AND expires_at > NOW() "
        "ORDER BY id DESC LIMIT 1",
        (user_id,),
    )


def verify_code(user_id: int, code: str) -> bool:
    from . import database

    row = _active_reset(user_id)
    if row is None:
        return False
    attempts = int(row["attempts"] or 0)
    if attempts >= MAX_CODE_ATTEMPTS:
        database.execute_system(
            "UPDATE password_resets SET used_at = NOW() WHERE id = %s",
            (row["id"],),
        )
        return False
    if codes_match(code, row["code_hash"]):
        invalidate_codes(user_id)
        return True
    attempts += 1
    if attempts >= MAX_CODE_ATTEMPTS:
        database.execute_system(
            "UPDATE password_resets SET attempts = %s, used_at = NOW() WHERE id = %s",
            (attempts, row["id"]),
        )
    else:
        database.execute_system(
            "UPDATE password_resets SET attempts = %s WHERE id = %s",
            (attempts, row["id"]),
        )
    return False


def reset_password(user, code: str, new_password: str) -> bool:
    from .models.user import set_password

    if not verify_code(user.id, code):
        return False
    set_password(user.id, new_password)
    invalidate_codes(user.id)
    return True


async def _send_code_message(db_name: str, recipient, code: str) -> bool:
    from .telegram_session import manager

    client = await manager.get_client(db_name)
    if not await client.is_user_authorized():
        return False
    text = (
        "Telegram Forwarding Bot\n\n"
        f"Код восстановления пароля: {code}\n"
        f"Код действует {CODE_TTL_MINUTES} минут.\n"
        "Если вы не запрашивали восстановление, просто проигнорируйте сообщение."
    )
    await client.send_message(recipient, text)
    return True


def send_code_telegram(user, code: str) -> bool:
    from .reports import _normalize_recipient

    recipient = _normalize_recipient(getattr(user, "telegram_contact", ""))
    if recipient is None:
        return False
    from .telegram_session import manager
    try:
        return bool(
            manager.run(_send_code_message(user.db_name, recipient, code), timeout=30)
        )
    except Exception as exc:
        log.warning(
            "Не удалось отправить код восстановления пользователю %s: %s",
            getattr(user, "id", "?"),
            exc,
        )
        return False
