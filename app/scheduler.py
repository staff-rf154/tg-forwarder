"""Планировщик APScheduler: задачи каналов и отчётов для каждого пользователя."""
import logging
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.combining import OrTrigger
from apscheduler.triggers.cron import CronTrigger

from . import database
from .bot import sender
from .config import Config

log = logging.getLogger("scheduler")


def parse_schedule_times(value: str) -> list:
    """Разбирает строку "09:00,12:00,18:00" в список пар (час, минута)."""
    result = []
    if not value:
        return result
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            hour_str, minute_str = part.split(":", 1)
            hour = int(hour_str)
            minute = int(minute_str)
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                result.append((hour, minute))
        except (ValueError, TypeError):
            log.warning("Некорректное время в расписании: %s", part)
    return result


class SchedulerManager:
    def __init__(self):
        self._manager = None
        self._scheduler = None
        self._tz = None

    def start(self, telegram_manager):
        self._manager = telegram_manager
        self._tz = ZoneInfo(Config.TIMEZONE)

        async def _start():
            self._scheduler = AsyncIOScheduler(timezone=self._tz)
            self._scheduler.start()
            self._scheduler.add_job(
                _low_queue_job,
                trigger=CronTrigger(hour="*/3", minute=0, timezone=self._tz),
                id="low_queue_alert",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=300,
            )
            self._scheduler.add_job(
                _reset_limits_job,
                trigger=CronTrigger(hour=0, minute=5, timezone=self._tz),
                id="reset_limits",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=300,
            )
            log.info(
                "Зарегистрированы задачи: низкая очередь (каждые 3 часа), "
                "сброс лимитов (00:05)"
            )

        async def _low_queue_job():
            from .reports import send_low_queue_alerts_all

            await send_low_queue_alerts_all()

        async def _reset_limits_job():
            from . import limits

            for row in database.list_user_dbs(active_only=True):
                try:
                    limits.check_and_reset_limit(row["id"])
                except Exception as exc:
                    log.warning("Сброс лимита пользователя %s: %s", row["id"], exc)

        telegram_manager.run(_start())

    def _in_loop(self, func):
        async def _wrapper():
            return func()

        return self._manager.run(_wrapper(), timeout=30)

    def _make_trigger(self, times):
        triggers = [
            CronTrigger(hour=hour, minute=minute, timezone=self._tz)
            for hour, minute in times
        ]
        if not triggers:
            return None
        if len(triggers) == 1:
            return triggers[0]
        return OrTrigger(triggers)

    def _register_channel(self, user_id, db_name, channel):
        job_id = f"channel_{user_id}_{channel['id']}"
        existing = self._scheduler.get_job(job_id)
        if existing:
            self._scheduler.remove_job(job_id)

        if not channel["is_active"]:
            return False
        with database.use_db(db_name):
            default_times = database.get_setting("default_schedule_times", "09:00")
        times = parse_schedule_times(channel["schedule_times"] or default_times)
        trigger = self._make_trigger(times)
        if trigger is None:
            return False

        channel_id = channel["id"]

        async def _job():
            await sender.send_to_channel(
                channel_id, user_id=user_id, db_name=db_name
            )

        self._scheduler.add_job(
            _job,
            trigger=trigger,
            id=job_id,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )
        log.info(
            "Расписание %s зарегистрировано: %s",
            job_id,
            channel["schedule_times"] or default_times,
        )
        return True

    def _register_report(self, user_id, db_name):
        job_id = f"report_{user_id}"
        if self._scheduler is None:
            return False
        if self._scheduler.get_job(job_id):
            self._scheduler.remove_job(job_id)

        with database.use_db(db_name):
            enabled = str(database.get_setting("report_enabled", "true")).strip().lower()
            report_time = database.get_setting("report_time", "23:59") or "23:59"
        if enabled not in ("1", "true", "yes", "on", "да"):
            return False

        times = parse_schedule_times(report_time)
        if not times:
            times = [(23, 59)]
        hour, minute = times[0]

        async def _job():
            from .reports import send_report

            await send_report(
                scheduled=True, user_id=user_id, db_name=db_name
            )

        self._scheduler.add_job(
            _job,
            trigger=CronTrigger(hour=hour, minute=minute, timezone=self._tz),
            id=job_id,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )
        log.info(
            "Ежедневный отчёт пользователя %s: %02d:%02d", user_id, hour, minute
        )
        return True

    def _resolve_user(self, user_id: int = None, db_name: str = None):
        if db_name is None and user_id is not None:
            db_name = database.fetch_db_name(user_id)
        if db_name is None:
            db_name = database.get_current_db()
        if user_id is None:
            user_id = database.fetch_user_id_by_db(db_name)
        return user_id, db_name

    def reload_channel(self, channel_id: int, user_id: int = None, db_name: str = None) -> None:
        user_id, db_name = self._resolve_user(user_id, db_name)

        def _do():
            if user_id is None:
                return False
            channel = database.fetch_one(
                "SELECT * FROM target_channels WHERE id = %s",
                (channel_id,),
                db_name=db_name,
            )
            if channel:
                return self._register_channel(user_id, db_name, channel)
            self._remove_channel_job(user_id, channel_id)
            return False

        try:
            self._in_loop(_do)
        except Exception as exc:
            log.warning("Не удалось перерегистрировать канал %s: %s", channel_id, exc)

    def _remove_channel_job(self, user_id, channel_id):
        job_id = f"channel_{user_id}_{channel_id}"
        if self._scheduler and self._scheduler.get_job(job_id):
            self._scheduler.remove_job(job_id)

    def remove_channel(self, channel_id: int, user_id: int = None, db_name: str = None) -> None:
        user_id, db_name = self._resolve_user(user_id, db_name)

        def _do():
            if user_id is not None:
                self._remove_channel_job(user_id, channel_id)

        try:
            self._in_loop(_do)
        except Exception as exc:
            log.warning("Не удалось удалить расписание канала %s: %s", channel_id, exc)

    def reload_all(self) -> None:
        def _do():
            count = 0
            for row in database.list_user_dbs(active_only=True):
                user_id = row["id"]
                db_name = row["db_name"]
                with database.use_db(db_name):
                    channels = database.fetch_all(
                        "SELECT * FROM target_channels WHERE is_active = TRUE"
                    )
                for channel in channels:
                    try:
                        self._register_channel(user_id, db_name, channel)
                        count += 1
                    except Exception as exc:
                        log.warning(
                            "Ошибка расписания канала %s пользователя %s: %s",
                            channel["id"],
                            user_id,
                            exc,
                        )
                try:
                    self._register_report(user_id, db_name)
                except Exception as exc:
                    log.warning("Ошибка отчёта пользователя %s: %s", user_id, exc)
            return count

        try:
            self._in_loop(_do)
        except Exception as exc:
            log.warning("Не удалось загрузить расписания: %s", exc)

    def reload_report(self) -> None:
        def _do():
            for row in database.list_user_dbs(active_only=True):
                try:
                    self._register_report(row["id"], row["db_name"])
                except Exception as exc:
                    log.warning("Ошибка отчёта пользователя %s: %s", row["id"], exc)

        try:
            self._in_loop(_do)
        except Exception as exc:
            log.warning("Не удалось зарегистрировать ежедневный отчёт: %s", exc)

    def list_jobs(self) -> list:
        def _do():
            return [
                {
                    "id": job.id,
                    "next_run_time": job.next_run_time.isoformat() if job.next_run_time else None,
                }
                for job in self._scheduler.get_jobs()
            ]

        try:
            return self._in_loop(_do)
        except Exception:
            return []


scheduler_manager = SchedulerManager()
