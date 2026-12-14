"""Тесты месячных лимитов: оба типа периода, сброс, проверка перед отправкой."""
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from app import limits
except Exception:  # зависимости недоступны на хосте
    limits = None


class TestLimitsSource(unittest.TestCase):
    def test_limits_module(self):
        source = (ROOT / "app/limits.py").read_text(encoding="utf-8")
        for name in (
            "def check_limit_before_send(",
            "def check_and_reset_limit(",
            "def reset_limit_manually(",
            "def next_reset_date(",
        ):
            self.assertIn(name, source)
        self.assertIn("limit_exhausted", source)
        self.assertIn("interval_days", source)
        self.assertIn("day_of_month", source)

    def test_sender_checks_limit(self):
        source = (ROOT / "app/bot/sender.py").read_text(encoding="utf-8")
        self.assertIn("check_limit_before_send", source)
        self.assertIn("_notify_limit_exhausted", source)
        self.assertIn("limit_exhausted", source)
        self.assertIn("increment_user_stat", source)

    def test_reset_job_registered(self):
        source = (ROOT / "app/scheduler.py").read_text(encoding="utf-8")
        self.assertIn('id="reset_limits"', source)
        self.assertIn('hour=0, minute=5', source)
        self.assertIn("check_and_reset_limit", source)

    def test_manual_reset_endpoint(self):
        source = (ROOT / "app/api/admin.py").read_text(encoding="utf-8")
        self.assertIn("/users/<int:user_id>/reset-limit", source)
        self.assertIn("reset_limit_manually", source)

    def test_dashboard_limit(self):
        routes = (ROOT / "app/api/routes.py").read_text(encoding="utf-8")
        index = (ROOT / "templates/index.html").read_text(encoding="utf-8")
        base = (ROOT / "templates/base.html").read_text(encoding="utf-8")
        self.assertIn("/api/limit", routes)
        self.assertIn("limit-sent", index)
        self.assertIn("limit-banner", base)


@unittest.skipIf(limits is None, "зависимости приложения недоступны")
class TestLimitLogic(unittest.TestCase):
    def _user(self, **kwargs):
        base = {
            "monthly_limit": 10,
            "limit_type": "day_of_month",
            "limit_reset_day": 1,
            "limit_interval_days": 30,
        }
        base.update(kwargs)
        return base

    def test_needs_reset_interval(self):
        now = datetime.now(timezone.utc)
        stat = {"period_started_at": now - timedelta(days=31)}
        self.assertTrue(
            limits.needs_reset(self._user(limit_type="interval_days"), stat)
        )
        stat = {"period_started_at": now - timedelta(days=1)}
        self.assertFalse(
            limits.needs_reset(self._user(limit_type="interval_days"), stat)
        )

    def test_needs_reset_day_of_month(self):
        now = datetime.now(timezone.utc)
        stat = {"period_started_at": now - timedelta(days=400)}
        self.assertTrue(limits.needs_reset(self._user(), stat))

    def test_no_reset_without_limit(self):
        stat = {"period_started_at": None}
        self.assertFalse(limits.needs_reset(self._user(monthly_limit=0), stat))


if __name__ == "__main__":
    unittest.main()
