"""Тесты ежедневного отчёта: формат, настройки, расписание и кнопка."""
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from app.reports import _enabled, format_report
except Exception:  # зависимости приложения недоступны на хосте
    format_report = None
    _enabled = None


class TestReportSource(unittest.TestCase):
    def test_report_format(self):
        source = (ROOT / "app" / "reports.py").read_text(encoding="utf-8")
        for token in (
            "ЕЖЕДНЕВНЫЙ ОТЧЕТ БОТА",
            "СТАТИСТИКА ЗА ДЕНЬ:",
            "Отправлено сегодня:",
            "Фото:",
            "Видео:",
            "Альбомов:",
            "ОБЩАЯ СТАТИСТИКА:",
            "Загружено в БД:",
            "Отправлено всего:",
            "Осталось готовых:",
            "Отчет сгенерирован:",
        ):
            self.assertIn(token, source)

    def test_report_counts_timezone_and_media(self):
        source = (ROOT / "app" / "reports.py").read_text(encoding="utf-8")
        self.assertIn("AT TIME ZONE %s", source)
        self.assertIn("media_type = 'photo'", source)
        self.assertIn("media_type = 'video'", source)
        self.assertIn("is_album = TRUE", source)
        self.assertIn("status = 'success'", source)

    def test_settings_defaults(self):
        source = (ROOT / "init_db.py").read_text(encoding="utf-8")
        self.assertNotIn('"admin_chat_id"', source)
        self.assertIn('"report_time": "23:59"', source)
        self.assertIn('"report_enabled": "true"', source)

    def test_settings_api_and_route(self):
        source = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
        self.assertIn('/api/report/send', source)
        for key in ("report_time", "report_enabled"):
            self.assertIn(f'"{key}"', source)
        self.assertNotIn('"admin_chat_id"', source)
        self.assertIn("scheduler_manager.reload_report()", source)

    def test_scheduler_daily_job(self):
        source = (ROOT / "app" / "scheduler.py").read_text(encoding="utf-8")
        self.assertIn("job_id = f\"report_{user_id}\"", source)
        self.assertIn("def reload_report", source)
        self.assertIn("CronTrigger", source)

    def test_ui_button_and_fields(self):
        index = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        settings = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
        self.assertIn("btn-send-report", index)
        self.assertIn("/api/report/send", index)
        self.assertNotIn("report-admin-chat", settings)
        for element in ("report-time", "report-enabled"):
            self.assertIn(element, settings)


@unittest.skipIf(format_report is None, "зависимости приложения недоступны")
class TestReportFormat(unittest.TestCase):
    def test_exact_format(self):
        stats = {
            "sent_today": 0,
            "photos_today": 938,
            "videos_today": 3,
            "albums_today": 41,
            "total_loaded": 978,
            "total_sent": 0,
            "ready": 55,
        }
        expected = (
            "ЕЖЕДНЕВНЫЙ ОТЧЕТ БОТА\n"
            "\n"
            "СТАТИСТИКА ЗА ДЕНЬ:\n"
            "Отправлено сегодня: 0\n"
            "Фото: 938\n"
            "Видео: 3\n"
            "Альбомов: 41\n"
            "\n"
            "ОБЩАЯ СТАТИСТИКА:\n"
            "Загружено в БД: 978\n"
            "Отправлено всего: 0\n"
            "Осталось готовых: 55\n"
            "\n"
            "Отчет сгенерирован: 2026-12-12 14:22:58"
        )
        self.assertEqual(
            format_report(stats, datetime(2026, 12, 12, 14, 22, 58)),
            expected,
        )

    def test_enabled_values(self):
        for value in ("true", "1", "yes", "on", "да", True):
            self.assertTrue(_enabled(value))
        for value in ("false", "0", "no", "", None):
            self.assertFalse(_enabled(value))


if __name__ == "__main__":
    unittest.main(verbosity=2)
