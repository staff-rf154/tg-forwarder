"""Тесты очистки только загруженных данных пользователя."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestClearUserData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
        cls.block = source.split("def db_clear")[1].split(
            '@main_bp.route("/api/db/upload-temp-media"'
        )[0]

    def test_clears_only_loaded_data(self):
        for table in (
            "channel_messages",
            "sent_messages",
            "error_notifications",
            "daily_stats",
            "bot_logs",
        ):
            self.assertIn(f'"{table}"', self.block)

    def test_keeps_settings_and_channels(self):
        for table in (
            "bot_settings",
            "source_channels",
            "target_channels",
            "telegram_sessions",
        ):
            self.assertNotIn(f'"{table}"', self.block)

    def test_no_settings_reinit_or_scheduler_reset(self):
        self.assertNotIn("init_settings", self.block)
        self.assertNotIn("remove_channel", self.block)

    def test_backup_and_confirmation_kept(self):
        self.assertIn("pre_clear", self.block)
        self.assertIn("ОЧИСТИТЬ", self.block)

    def test_ui_prompt_keeps_settings(self):
        script = (ROOT / "static" / "js" / "db_editor.js").read_text(
            encoding="utf-8"
        )
        self.assertIn("Настройки и каналы сохранятся", script)


if __name__ == "__main__":
    unittest.main()
