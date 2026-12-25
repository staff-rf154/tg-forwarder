"""Тесты адаптивного интерфейса и русских подписей (задание 011)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestResponsiveLayout(unittest.TestCase):
    def test_base_has_viewport_and_mobile_nav(self):
        source = (ROOT / "templates/base.html").read_text(encoding="utf-8")
        self.assertIn('name="viewport"', source)
        self.assertIn('id="nav-toggle"', source)
        self.assertIn('id="main-nav"', source)
        self.assertIn("aria-expanded", source)

    def test_css_has_mobile_rules(self):
        source = (ROOT / "static/css/style.css").read_text(encoding="utf-8")
        for marker in (
            "@media (max-width: 900px)",
            "@media (max-width: 760px)",
            ".table-mobile",
            ".table-wrap",
            ".nav-toggle",
            "overflow-x: hidden",
        ):
            self.assertIn(marker, source)

    def test_tables_wrapped_for_scroll(self):
        for name in (
            "admin/users.html", "admin/user_db.html",
            "admin/user_detail.html", "logs.html", "settings.html",
            "users.html", "db_editor.html",
        ):
            source = (ROOT / "templates" / name).read_text(encoding="utf-8")
            self.assertIn("table-wrap", source, name)
            self.assertIn("table-mobile", source, name)


class TestRussianLabels(unittest.TestCase):
    def test_helpers_defined(self):
        source = (ROOT / "static/js/app.js").read_text(encoding="utf-8")
        for marker in (
            "ROLE_LABELS", "LIMIT_TYPE_LABELS", "STATUS_LABELS",
            "ACTION_LABELS", "escapeHtml", "formatDateTime", "renderDetails",
            "Главный администратор", "Интервал дней", "Неудачный вход",
        ):
            self.assertIn(marker, source)

    def test_audit_page_is_russian_and_formats_details(self):
        template = (ROOT / "templates/logs.html").read_text(encoding="utf-8")
        script = (ROOT / "static/js/logs.js").read_text(encoding="utf-8")
        app_js = (ROOT / "static/js/app.js").read_text(encoding="utf-8")
        self.assertIn("Все действия", template)
        self.assertIn("Журнал действий", template)
        self.assertIn("renderDetails", script)
        self.assertIn("formatDateTime", app_js)
        self.assertIn("/api/admin/audit", script)
        self.assertNotIn("JSON.stringify(r.details", script)

    def test_admin_users_uses_modal_not_prompts(self):
        source = (ROOT / "templates/admin/users.html").read_text(encoding="utf-8")
        self.assertIn("limit-modal", source)
        self.assertIn("roleLabel", source)
        self.assertIn("limitTypeLabel", source)
        self.assertNotIn("prompt(", source)
        self.assertNotIn(">main_admin<", source)
        self.assertNotIn(">day_of_month<", source)

    def test_other_pages_translated(self):
        for name in ("admin/user_db.html", "admin/user_detail.html",
                     "db_editor.html", "settings.html", "users.html"):
            source = (ROOT / "templates" / name).read_text(encoding="utf-8")
            self.assertNotIn(">loaded<", source, name)
            self.assertNotIn(">for_sending<", source, name)
            self.assertNotIn(">round_robin<", source, name)


if __name__ == "__main__":
    unittest.main()
