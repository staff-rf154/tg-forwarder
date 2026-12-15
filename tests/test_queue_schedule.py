"""Тесты очереди for_sending, дат отправки и уведомлений владельцу."""
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from app.reports import (
        LOW_QUEUE_THRESHOLD,
        _normalize_recipient,
        format_low_queue,
    )
except Exception:  # зависимости приложения недоступны на хосте
    LOW_QUEUE_THRESHOLD = None
    format_low_queue = None
    _normalize_recipient = None


class TestQueueSource(unittest.TestCase):
    def test_schema_columns(self):
        schema = (ROOT / "init_db.py").read_text(encoding="utf-8")
        self.assertIn("scheduled_date      DATE", schema)
        self.assertIn("telegram_contact    TEXT", schema)
        self.assertIn("idx_ready_schedule", schema)
        self.assertIn('"owner_user_id"', schema)

    def test_sender_uses_for_sending_and_dates(self):
        source = (ROOT / "app" / "bot" / "sender.py").read_text(encoding="utf-8")
        self.assertIn("status = 'for_sending'", source)
        self.assertIn("scheduled_date <= (NOW() AT TIME ZONE %s)::date", source)
        self.assertIn("ORDER BY scheduled_date, message_date", source)
        self.assertIn('mode == "scheduled"', source)
        self.assertIn("ORDER BY random()", source)
        self.assertIn("ORDER BY message_date NULLS LAST, message_id, id", source)
        self.assertNotIn("rr_index", source)
        self.assertIn('skipped": "not_for_sending"', source)
        self.assertNotIn("status = 'loaded' AND (is_album", source)

    def test_routes_status_schedule_profile(self):
        source = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
        self.assertIn('"for_sending"', source)
        self.assertIn('/api/db/schedule', source)
        self.assertIn('/api/profile', source)
        self.assertIn("owner_user_id", source)
        self.assertIn("scheduled_date = NULL", source)
        self.assertIn('"for_sending": grouped.get("for_sending", 0)', source)

    def test_low_queue_and_owner_recipient(self):
        scheduler = (ROOT / "app" / "scheduler.py").read_text(encoding="utf-8")
        reports = (ROOT / "app" / "reports.py").read_text(encoding="utf-8")
        self.assertIn('id="low_queue_alert"', scheduler)
        self.assertIn('hour="*/3"', scheduler)
        self.assertIn("LOW_QUEUE_THRESHOLD = 100", reports)
        self.assertIn("def count_ready", reports)
        self.assertIn("status = 'for_sending'", reports)
        self.assertIn("def get_owner_contact", reports)
        self.assertIn("def send_low_queue_alert", reports)

    def test_ui_queue_and_profile(self):
        editor = (ROOT / "templates" / "db_editor.html").read_text(encoding="utf-8")
        script = (ROOT / "static" / "js" / "db_editor.js").read_text(encoding="utf-8")
        users = (ROOT / "templates" / "users.html").read_text(encoding="utf-8")
        index = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        for element in ("btn-queue-selected", "btn-queue-found", "schedule-date",
                        "btn-schedule-selected", "btn-schedule-found",
                        "btn-schedule-clear", "edit-scheduled-date"):
            self.assertIn(element, editor)
        for element in ("for_sending", "scheduled_date", "btn-schedule-selected",
                        "btn-queue-selected", "not_for_sending"):
            self.assertIn(element, script)
        self.assertIn("profile-contact", users)
        self.assertIn("/api/profile", users)
        self.assertIn("stat-for-sending", index)


@unittest.skipIf(format_low_queue is None, "зависимости приложения недоступны")
class TestLowQueueFormat(unittest.TestCase):
    def test_format(self):
        expected = (
            "ВНИМАНИЕ: МАЛО СООБЩЕНИЙ ДЛЯ ОТПРАВКИ\n"
            "\n"
            "Осталось в очереди for_sending: 55\n"
            "Порог уведомления: 100\n"
            "Пополните очередь в редакторе БД.\n"
            "\n"
            "Сообщение сформировано: 2026-12-13 09:00:00"
        )
        self.assertEqual(
            format_low_queue(55, datetime(2026, 12, 13, 9, 0, 0)),
            expected,
        )

    def test_threshold(self):
        self.assertEqual(LOW_QUEUE_THRESHOLD, 100)

    def test_normalize_recipient(self):
        self.assertEqual(_normalize_recipient("123"), 123)
        self.assertEqual(_normalize_recipient("@admin"), "@admin")
        self.assertEqual(_normalize_recipient("admin"), "@admin")
        self.assertIsNone(_normalize_recipient(""))
        self.assertIsNone(_normalize_recipient("0"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
