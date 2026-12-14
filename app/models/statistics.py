"""Работа с user_statistics (системная БД)."""
from .. import database

_FIELDS = {
    "total_logins",
    "total_loaded",
    "total_sent",
    "total_errors",
    "monthly_sent",
}


def get(user_id: int) -> dict:
    row = database.fetch_one_system(
        "SELECT * FROM user_statistics WHERE user_id = %s", (user_id,)
    )
    if not row:
        return {
            "user_id": user_id,
            "total_logins": 0,
            "total_loaded": 0,
            "total_sent": 0,
            "total_errors": 0,
            "monthly_sent": 0,
            "period_started_at": None,
            "updated_at": None,
        }
    return dict(row)


def increment(user_id: int, field: str, amount: int = 1) -> None:
    if field not in _FIELDS:
        return
    database.increment_user_stat(user_id, field, amount)


def register_login(user_id: int, ip_address: str = None, user_agent: str = None) -> None:
    database.register_login(user_id, ip_address, user_agent)


def reset_period(user_id: int) -> None:
    database.ensure_user_statistics(user_id)
    database.execute_system(
        """
        UPDATE user_statistics
        SET monthly_sent = 0, period_started_at = NOW(), updated_at = NOW()
        WHERE user_id = %s
        """,
        (user_id,),
    )


def set_period_started(user_id: int, value=None) -> None:
    database.ensure_user_statistics(user_id)
    database.execute_system(
        """
        UPDATE user_statistics
        SET period_started_at = COALESCE(%s, NOW()), updated_at = NOW()
        WHERE user_id = %s
        """,
        (value, user_id),
    )
