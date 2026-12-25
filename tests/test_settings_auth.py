"""Тесты задания 023: авторизация Telegram перенесена в настройки."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestAuthInSettings(unittest.TestCase):
    def test_nav_has_no_separate_auth_item(self):
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        self.assertNotIn("main.auth_page", base)
        self.assertNotIn(">Авторизация</a>", base)

    def test_settings_contains_auth_blocks_and_scripts(self):
        html = (ROOT / "templates" / "settings.html").read_text(encoding="utf-8")
        for token in (
            'id="auth"',
            'id="auth-status"',
            'id="auth-phone"',
            'id="auth-user"',
            'id="step-phone"',
            'id="step-code"',
            'id="step-2fa"',
            'id="phone"',
            'id="code"',
            'id="password-2fa"',
            'id="btn-send-code"',
            'id="btn-verify-code"',
            'id="btn-verify-2fa"',
            'id="btn-logout"',
            'id="btn-clear"',
            "/api/auth/status",
            "/api/auth/send-code",
            "/api/auth/verify-code",
            "/api/auth/verify-2fa",
            "/api/auth/logout",
            "/api/auth/clear",
            "async function loadAuth()",
            "loadAuth();",
        ):
            self.assertIn(token, html)

    def test_index_links_to_settings_auth(self):
        index = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn("main.settings_page') }}#auth", index)
        self.assertNotIn("main.auth_page", index)

    def test_auth_route_redirects_to_settings(self):
        routes = (ROOT / "app" / "api" / "routes.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('redirect(url_for("main.settings_page") + "#auth")', routes)
        self.assertFalse((ROOT / "templates" / "auth.html").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
