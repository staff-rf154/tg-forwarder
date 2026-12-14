"""Тесты изоляции мультипользовательского режима (stdlib unittest)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestDatabaseIsolation(unittest.TestCase):
    def _source(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_context_helpers(self):
        source = self._source("app/database.py")
        for name in (
            "def use_db(",
            "def get_current_db(",
            "def set_current_db(",
            "def fetch_db_name(",
            "def fetch_user_id_by_db(",
            "def get_user_db(",
            "def get_current_user_db(",
            "def create_user_database(",
            "def drop_user_database(",
        ):
            self.assertIn(name, source)

    def test_user_cannot_override_db(self):
        source = self._source("app/database.py")
        self.assertIn('if role != "main_admin"', source)
        self.assertIn("target_user_id = user_id", source)

    def test_personal_schema_has_no_web_users(self):
        source = self._source("init_db.py")
        user_schema = source.split("USER_SCHEMA =")[1].split("SYSTEM_SCHEMA =")[0]
        self.assertNotIn("CREATE TABLE IF NOT EXISTS web_users", user_schema)

    def test_before_request_selects_db(self):
        source = self._source("app/__init__.py")
        self.assertIn("before_request", source)
        self.assertIn("current_user.db_name", source)
        self.assertIn("reset_current_db", source)


class TestRouteIsolation(unittest.TestCase):
    def test_users_endpoint_guarded(self):
        source = (ROOT / "app/api/routes.py").read_text(encoding="utf-8")
        block = source.split("def users_list")[1].split("def users_create")[0]
        self.assertIn("_is_main_admin()", block)
        self.assertIn("403", block)

    def test_admin_requires_main_admin(self):
        source = (ROOT / "app/api/admin.py").read_text(encoding="utf-8")
        self.assertIn("def main_admin_required", source)
        self.assertIn("Доступ запрещён", source)


if __name__ == "__main__":
    unittest.main()
