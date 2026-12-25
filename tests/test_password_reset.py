"""Тесты задания 022: восстановление пароля по коду в Telegram."""
import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_password_reset():
    spec = importlib.util.spec_from_file_location(
        "password_reset_under_test", ROOT / "app" / "password_reset.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


password_reset = _load_password_reset()


class TestPasswordResetLogic(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(password_reset.CODE_LENGTH, 6)
        self.assertEqual(password_reset.CODE_TTL_MINUTES, 10)
        self.assertEqual(password_reset.MAX_CODE_ATTEMPTS, 5)
        self.assertEqual(password_reset.RESEND_COOLDOWN_SECONDS, 60)

    def test_generate_code_format_and_randomness(self):
        codes = [password_reset.generate_code() for _ in range(200)]
        for code in codes:
            self.assertRegex(code, r"^\d{6}$")
        self.assertGreater(len(set(codes)), 100)

    def test_hash_and_compare(self):
        code = "123456"
        first = password_reset.hash_code(code)
        second = password_reset.hash_code(code)
        self.assertEqual(first, second)
        self.assertNotEqual(first, password_reset.hash_code("654321"))
        self.assertTrue(password_reset.codes_match(code, first))
        self.assertFalse(password_reset.codes_match("000000", first))
        self.assertFalse(password_reset.codes_match(code, None))


class TestPasswordResetSource(unittest.TestCase):
    def test_schema_password_resets_table(self):
        source = (ROOT / "init_db.py").read_text(encoding="utf-8")
        self.assertIn("CREATE TABLE IF NOT EXISTS password_resets", source)
        for token in (
            "user_id", "code_hash", "expires_at", "attempts", "used_at",
            "idx_password_resets_user",
        ):
            self.assertIn(token, source)

    def test_module_security_and_telegram_sending(self):
        source = (ROOT / "app" / "password_reset.py").read_text(encoding="utf-8")
        for token in (
            "secrets.randbelow",
            "hmac.compare_digest",
            "MAX_CODE_ATTEMPTS = 5",
            "CODE_TTL_MINUTES = 10",
            "RESEND_COOLDOWN_SECONDS = 60",
            "can_request_code",
            "invalidate_codes",
            "create_code",
            "verify_code",
            "reset_password",
            "set_password",
            "is_user_authorized",
            "send_message",
            "_normalize_recipient",
            'f"Код действует {CODE_TTL_MINUTES} минут.\\n"',
        ):
            self.assertIn(token, source)

    def test_auth_web_routes_and_audit(self):
        source = (ROOT / "app" / "api" / "auth_web.py").read_text(
            encoding="utf-8"
        )
        for token in (
            '"/forgot-password"',
            '"/reset-password"',
            "RESET_REQUEST_MESSAGE",
            "обратитесь к администратору",
            "password_reset.can_request_code",
            "password_reset.create_code",
            "password_reset.send_code_telegram",
            "password_reset.invalidate_codes",
            "password_reset.reset_password",
            '"password_reset"',
            "Неверный или истёкший код",
            "Пароли не совпадают",
        ):
            self.assertIn(token, source)

    def test_login_link_and_reset_template(self):
        login = (ROOT / "templates" / "login.html").read_text(encoding="utf-8")
        self.assertIn("Забыли пароль?", login)
        self.assertIn("auth_web.forgot_password", login)
        template = (ROOT / "templates" / "password_reset.html").read_text(
            encoding="utf-8"
        )
        for token in (
            "auth_web.forgot_password",
            "auth_web.reset_password",
            "auth_web.login",
            'name="username"',
            'name="code"',
            'name="password"',
            'name="password_confirm"',
            'maxlength="6"',
            "обратитесь",
            "администратору",
        ):
            self.assertIn(token, template)
        self.assertIsNotNone(re.search(r"step == 'request'", template))


if __name__ == "__main__":
    unittest.main(verbosity=2)
