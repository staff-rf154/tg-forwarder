"""Тесты задания 028: стандартный шаблон отчёта в поле редактирования."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestReportTemplateDefaultUi(unittest.TestCase):
    def test_api_returns_default_template(self):
        source = (ROOT / "app" / "api" / "routes.py").read_text(
            encoding="utf-8"
        )
        self.assertIn("from ..reports import DEFAULT_REPORT_TEMPLATE", source)
        self.assertIn('"default_report_template": DEFAULT_REPORT_TEMPLATE', source)

    def test_settings_ui_prefills_standard_template(self):
        html = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
        self.assertIn('id="report-template"', html)
        self.assertIn("data.default_report_template", html)
        self.assertIn("data.settings.report_template", html)
        self.assertIn("reportTemplate.trim()", html)
        self.assertNotIn("Оставьте пустым для стандартного формата", html)
        self.assertIn("В поле показан стандартный шаблон", html)

    def test_default_template_contains_current_report_lines(self):
        source = (ROOT / "app" / "reports.py").read_text(encoding="utf-8")
        self.assertIn("ЕЖЕДНЕВНЫЙ ОТЧЕТ БОТА", source)
        for variable in (
            "{{sent_today}}", "{{photos_today}}", "{{videos_today}}",
            "{{albums_today}}", "{{total_loaded}}", "{{total_sent}}",
            "{{ready}}", "{{generated_at}}",
        ):
            self.assertIn(variable, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
