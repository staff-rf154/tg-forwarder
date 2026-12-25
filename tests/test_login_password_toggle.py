"""Тесты поля пароля на странице входа (задание 019)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestLoginPasswordField(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "templates/login.html").read_text(encoding="utf-8")
        self.css = (ROOT / "static/css/style.css").read_text(encoding="utf-8")

    def test_password_field_hidden_by_default(self):
        self.assertIn('type="password" name="password"', self.html)

    def test_autocomplete_disabled(self):
        self.assertIn('autocomplete="off"', self.html)
        self.assertIn('autocomplete="new-password"', self.html)

    def test_toggle_button_and_script_present(self):
        self.assertIn('id="password-toggle"', self.html)
        self.assertIn('type="button"', self.html)
        self.assertIn('input.type = show ? \'text\' : \'password\'', self.html)
        self.assertIn('Показать', self.html)
        self.assertIn('Скрыть', self.html)

    def test_toggle_styles_present(self):
        self.assertIn(".password-field", self.css)
        self.assertIn(".password-toggle", self.css)


if __name__ == "__main__":
    unittest.main()
