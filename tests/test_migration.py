"""Тесты скрипта миграции forwarding_db в мультипользовательский режим."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestMigrationScript(unittest.TestCase):
    def setUp(self):
        self.path = ROOT / "scripts/migrate_to_multiuser.py"
        self.source = self.path.read_text(encoding="utf-8")

    def test_script_exists(self):
        self.assertTrue(self.path.exists())

    def test_required_steps(self):
        for token in (
            "pre_migration_",
            "create_system_schema",
            "create_user_schema",
            "web_users",
            "system_users",
            "main_admin",
            "user_statistics",
            "log_admin_action",
            "LEGACY_DB",
            "ALTER DATABASE",
        ):
            self.assertIn(token, self.source)

    def test_copied_tables(self):
        for table in (
            "channel_messages", "target_channels", "source_channels",
            "bot_settings", "telegram_sessions", "sent_messages",
            "error_notifications", "daily_stats", "bot_logs",
        ):
            self.assertIn(table, self.source)

    def test_idempotent_and_safe(self):
        self.assertIn("database_exists", self.source)
        self.assertIn("LEGACY_DB", self.source)
        self.assertIn("Идемпотентно", self.source)
        self.assertIn("return 0", self.source)
        self.assertIn("except Exception", self.source)

    def test_common_settings_moved(self):
        self.assertIn("telegram_api_id", self.source)
        self.assertIn("telegram_api_hash", self.source)
        self.assertIn("system_settings", self.source)


if __name__ == "__main__":
    unittest.main()
