"""Тесты задания 025: системные настройки перенесены в настройки."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestSystemSettingsInSettings(unittest.TestCase):
    def test_nav_has_no_system_settings_item(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertNotIn("admin_pages.settings_page", base)
        self.assertNotIn("Системные настройки", base)

    def test_settings_has_admin_only_system_blocks(self):
        html = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
        self.assertIn("{% if current_user.role == 'main_admin' %}", html)
        for token in (
            'id="system"',
            'id="ssl"',
            "Системные настройки",
            "HTTPS и сертификат",
            'id="s-telegram_api_id"',
            'id="s-telegram_api_hash"',
            'id="s-timezone"',
            'id="s-max_media_size"',
            'id="s-default_monthly_limit"',
            'id="s-default_schedule_times"',
            'id="s-report_time"',
            'id="s-low_queue_threshold"',
            'id="save-system-settings"',
            "/api/admin/settings",
            'id="ssl-form"',
            'id="ssl-cert"',
            'id="ssl-key"',
            'id="ssl-restart"',
            "/api/admin/ssl",
            "/api/admin/ssl/restart",
            "async function loadSystemSettings()",
            "async function loadSsl()",
            "loadSystemSettings();",
            "loadSsl();",
        ):
            self.assertIn(token, html)

    def test_admin_route_redirects_to_settings(self):
        source = (ROOT / "app" / "api" / "admin.py").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            'redirect(url_for("main.settings_page") + "#system")', source
        )
        self.assertFalse(
            (ROOT / "templates" / "admin" / "system_settings.html").exists()
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
