"""Тесты задания 021: шаблон ежедневного отчёта и статистика медиа."""
import importlib.util
import re
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_reports():
    spec = importlib.util.spec_from_file_location(
        "reports_under_test", ROOT / "app" / "reports.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


reports = _load_reports()


class TestReportTemplateFormat(unittest.TestCase):
    stats = {
        "sent_today": 8,
        "photos_today": 3,
        "videos_today": 2,
        "albums_today": 1,
        "total_loaded": 6675,
        "total_sent": 56,
        "ready": 838,
    }

    def test_default_format_when_template_empty(self):
        expected = (
            "ЕЖЕДНЕВНЫЙ ОТЧЕТ БОТА\n"
            "\n"
            "СТАТИСТИКА ЗА ДЕНЬ:\n"
            "Отправлено сегодня: 8\n"
            "Фото: 3\n"
            "Видео: 2\n"
            "Альбомов: 1\n"
            "\n"
            "ОБЩАЯ СТАТИСТИКА:\n"
            "Загружено в БД: 6675\n"
            "Отправлено всего: 56\n"
            "Осталось готовых: 838\n"
            "\n"
            "Отчет сгенерирован: 2026-12-24 23:59:00"
        )
        at = datetime(2026, 12, 24, 23, 59, 0)
        for template in (None, "", "   \n  "):
            self.assertEqual(
                reports.format_report(self.stats, at, template), expected
            )

    def test_custom_template_replaces_all_variables(self):
        template = (
            "Отчёт от {{generated_at}}\n"
            "Сегодня: {{sent_today}} / фото {{photos_today}} / "
            "видео {{videos_today}} / альбомы {{albums_today}}\n"
            "БД: {{total_loaded}}, всего {{total_sent}}, готово {{ready}}\n"
            "Неизвестная: {{unknown_var}}"
        )
        result = reports.format_report(
            self.stats, datetime(2026, 12, 24, 23, 59, 0), template
        )
        self.assertEqual(
            result,
            "Отчёт от 2026-12-24 23:59:00\n"
            "Сегодня: 8 / фото 3 / видео 2 / альбомы 1\n"
            "БД: 6675, всего 56, готово 838\n"
            "Неизвестная: {{unknown_var}}",
        )

    def test_placeholder_whitespace_and_missing_stats(self):
        result = reports.format_report(
            {"sent_today": 5},
            datetime(2026, 12, 24, 1, 2, 3),
            "{{ sent_today }}|{{ready}}|{{ generated_at }}",
        )
        self.assertEqual(result, "5|0|2026-12-24 01:02:03")


class TestReportSourceChanges(unittest.TestCase):
    def test_media_stats_count_sent_today(self):
        source = (ROOT / "app" / "reports.py").read_text(encoding="utf-8")
        self.assertIn("FROM sent_messages s", source)
        self.assertIn("JOIN channel_messages cm", source)
        self.assertIn("cm.media_type = 'photo'", source)
        self.assertIn("cm.media_type = 'video'", source)
        self.assertIn("cm.is_album = TRUE", source)
        self.assertIn("s.status = 'success'", source)
        self.assertNotIn("media_data IS NOT NULL", source)
        self.assertIn('database.get_setting("report_template"', source)

    def test_default_settings_route_and_limit(self):
        init_db = (ROOT / "init_db.py").read_text(encoding="utf-8")
        self.assertIn('"report_template": ""', init_db)
        routes = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
        self.assertIn('"report_template"', routes)
        self.assertIn('set_setting("report_template"', routes)
        self.assertIn("4096", routes)

    def test_settings_ui_template_and_variable_hints(self):
        html = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="report-template"', html)
        self.assertIn("report_template:", html)
        self.assertIn("data.settings.report_template", html)
        hints = {
            "{{sent_today}}": "отправлено сегодня",
            "{{photos_today}}": "фото сегодня",
            "{{videos_today}}": "видео сегодня",
            "{{albums_today}}": "альбомов сегодня",
            "{{total_loaded}}": "загружено в БД всего",
            "{{total_sent}}": "отправлено всего",
            "{{ready}}": "осталось готовых к отправке",
            "{{generated_at}}": "дата и время генерации отчёта",
        }
        for variable, description in hints.items():
            self.assertIn(variable, html)
            self.assertIn(description, html)

    def test_settings_variable_hints_escaped_from_jinja(self):
        html = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
        match = re.search(r"\{% raw %\}(.*?)\{% endraw %\}", html, re.S)
        self.assertIsNotNone(match, "Список переменных должен быть в {% raw %}")
        raw_block = match.group(1)
        for variable in (
            "{{sent_today}}", "{{photos_today}}", "{{videos_today}}",
            "{{albums_today}}", "{{total_loaded}}", "{{total_sent}}",
            "{{ready}}", "{{generated_at}}",
        ):
            self.assertIn(f"<code>{variable}</code>", raw_block)


if __name__ == "__main__":
    unittest.main(verbosity=2)
