"""Тесты задания 024: получатель отчёта из профиля, без admin_chat_id."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestReportRecipientProfile(unittest.TestCase):
    def test_settings_has_no_reserve_recipient_field(self):
        html = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
        self.assertNotIn("report-admin-chat", html)
        self.assertNotIn("admin_chat_id", html)
        self.assertNotIn("Резервный получатель", html)
        self.assertIn("Получатель задаётся в профиле", html)

    def test_routes_do_not_save_admin_chat_id(self):
        source = (ROOT / "app" / "api" / "routes.py").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("admin_chat_id", source)
        self.assertIn("recipient_not_set", source)

    def test_reports_use_profile_contact(self):
        source = (ROOT / "app" / "reports.py").read_text(encoding="utf-8")
        block = source[source.index("def get_report_recipient"):]
        block = block[: block.index("\n\nasync def")]
        self.assertIn("get_owner_contact(user_id)", block)
        self.assertIn("Config.ADMIN_CHAT_ID", block)
        self.assertNotIn("admin_chat_id", block)
        self.assertNotIn("database.get_setting", block)

    def test_init_db_has_no_admin_chat_id_default(self):
        source = (ROOT / "init_db.py").read_text(encoding="utf-8")
        self.assertNotIn('"admin_chat_id"', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
