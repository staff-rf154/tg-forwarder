"""Месячные лимиты отправки: lazy reset, проверка, ручной сброс."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import database
from .config import Config
from .models import statistics


def _tz() -> ZoneInfo:
    name = database.get_system_setting("timezone", Config.TIMEZONE) or Config.TIMEZONE
    try:
        return ZoneInfo(name)
    except Exception:
        return ZoneInfo(Config.TIMEZONE)


def _now() -> datetime:
    return datetime.now(_tz())


def get_user(user_id: int):
    return database.fetch_one_system(
        """
        SELECT id, username, monthly_limit, limit_type, limit_reset_day,
               limit_interval_days
        FROM system_users WHERE id = %s
        """,
        (user_id,),
    )


def _period_start_date(user) -> datetime:
    """Начало текущего периода для типа day_of_month (в часовом поясе)."""
    now = _now()
    day = max(1, min(28, int(user.get("limit_reset_day") or 1)))
    if now.day >= day:
        start = now.date().replace(day=day)
    else:
        prev = now.date().replace(day=1) - timedelta(days=1)
        start = prev.replace(day=day)
    return datetime.combine(start, datetime.min.time(), tzinfo=now.tzinfo)


def next_reset_date(user_id: int):
    user = get_user(user_id)
    if not user:
        return None
    now = _now()
    if user["limit_type"] == "interval_days":
        stat = statistics.get(user_id)
        started = stat.get("period_started_at") or now
        return started + timedelta(days=int(user.get("limit_interval_days") or 30))
    day = max(1, min(28, int(user.get("limit_reset_day") or 1)))
    if now.day < day:
        return datetime.combine(
            now.date().replace(day=day), datetime.min.time(), tzinfo=now.tzinfo
        )
    first_next = (now.date().replace(day=1) + timedelta(days=32)).replace(day=1)
    return datetime.combine(
        first_next.replace(day=day), datetime.min.time(), tzinfo=now.tzinfo
    )


def needs_reset(user, stat) -> bool:
    if int(user.get("monthly_limit") or 0) <= 0:
        return False
    started = stat.get("period_started_at")
    if started is None:
        return True
    if user["limit_type"] == "interval_days":
        interval = int(user.get("limit_interval_days") or 30)
        return _now() - started >= timedelta(days=interval)
    return started < _period_start_date(user)


def check_and_reset_limit(user_id: int) -> bool:
    """Lazy reset периода при необходимости. True — период сброшен."""
    user = get_user(user_id)
    if not user:
        return False
    stat = statistics.get(user_id)
    if needs_reset(user, stat):
        statistics.reset_period(user_id)
        database.log_event(
            "INFO",
            "Автоматический сброс месячного лимита",
            {"user_id": user_id, "limit_type": user["limit_type"]},
            db_name=database.fetch_db_name(user_id),
        )
        return True
    return False


def check_limit_before_send(user_id: int):
    """Перед отправкой: (разрешено, причина).

    Причина при запрете: 'limit_exhausted' или 'user_not_found'.
    """
    user = get_user(user_id)
    if not user:
        return False, "user_not_found"
    check_and_reset_limit(user_id)
    stat = statistics.get(user_id)
    limit = int(user.get("monthly_limit") or 0)
    if limit > 0 and int(stat.get("monthly_sent") or 0) >= limit:
        return False, "limit_exhausted"
    return True, None


def reset_limit_manually(user_id: int, admin_id: int = None) -> bool:
    user = get_user(user_id)
    if not user:
        return False
    statistics.reset_period(user_id)
    try:
        from .audit import log_admin_action

        log_admin_action(
            admin_id,
            "reset_limit",
            target_user_id=user_id,
            details={"username": user["username"]},
        )
    except Exception:
        pass
    return True


def limit_status(user_id: int) -> dict:
    """Снимок лимита для дашборда."""
    user = get_user(user_id)
    if not user:
        return {}
    check_and_reset_limit(user_id)
    stat = statistics.get(user_id)
    limit = int(user.get("monthly_limit") or 0)
    sent = int(stat.get("monthly_sent") or 0)
    exhausted = limit > 0 and sent >= limit
    reset_at = next_reset_date(user_id)
    return {
        "monthly_limit": limit,
        "monthly_sent": sent,
        "unlimited": limit <= 0,
        "exhausted": exhausted,
        "limit_type": user["limit_type"],
        "limit_reset_day": int(user.get("limit_reset_day") or 1),
        "limit_interval_days": int(user.get("limit_interval_days") or 30),
        "next_reset_at": reset_at.isoformat() if reset_at else None,
    }
