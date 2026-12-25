"""Тесты ролей main_admin/user и доступа к админ-разделам."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestRolesModel(unittest.TestCase):
    def test_user_model_fields(self):
        source = (ROOT / "app/models/user.py").read_text(encoding="utf-8")
        self.assertIn("system_users", source)
        for field in (
            "role", "db_name", "monthly_limit", "limit_type",
            "limit_reset_day", "limit_interval_days", "is_active",
        ):
            self.assertIn(field, source)
        self.assertIn("def is_main_admin", source)

    def test_system_schema_tables(self):
        source = (ROOT / "init_db.py").read_text(encoding="utf-8")
        for table in (
            "system_users", "user_statistics", "login_history",
            "system_settings", "admin_audit_log",
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table}", source)

    def test_admin_blueprints_registered(self):
        source = (ROOT / "app/api/__init__.py").read_text(encoding="utf-8")
        self.assertIn("admin_api_bp", source)
        self.assertIn("admin_pages_bp", source)


class TestRolesUi(unittest.TestCase):
    def test_nav_by_role(self):
        source = (ROOT / "templates/base.html").read_text(encoding="utf-8")
        self.assertIn("current_user.role == 'main_admin'", source)
        self.assertIn("Администрирование", source)
        self.assertNotIn("Системные настройки", source)
        self.assertNotIn("Журнал действий", source)
        self.assertNotIn("admin_pages.audit_page", source)

    def test_admin_templates_exist(self):
        for name in (
            "users.html", "user_detail.html", "user_db.html",
        ):
            self.assertTrue((ROOT / "templates/admin" / name).exists(), name)
        self.assertFalse(
            (ROOT / "templates/admin" / "system_settings.html").exists()
        )
        self.assertFalse(
            (ROOT / "templates/admin" / "audit.html").exists()
        )

    def test_login_records_history(self):
        source = (ROOT / "app/api/auth_web.py").read_text(encoding="utf-8")
        self.assertIn("register_login", source)

    def test_audit_export_formats(self):
        source = (ROOT / "app/audit.py").read_text(encoding="utf-8")
        self.assertIn("def export_audit", source)
        self.assertIn("text/csv", source)
        self.assertIn("application/json", source)


if __name__ == "__main__":
    unittest.main()
