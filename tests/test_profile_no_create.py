"""Тесты задания 027: создание пользователя убрано из профиля."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestProfileNoCreate(unittest.TestCase):
    def test_profile_has_no_create_user_form(self):
        html = (ROOT / "templates" / "users.html").read_text(encoding="utf-8")
        for token in (
            "Добавить пользователя",
            'id="new-username"',
            'id="new-password"',
            'id="create-user"',
            "apiPost('/api/users'",
            "Пользователь создан",
        ):
            self.assertNotIn(token, html)
        self.assertIn('id="profile-contact"', html)
        self.assertIn('id="save-profile"', html)
        self.assertIn('id="users-table"', html)

    def test_admin_page_still_has_create_user(self):
        html = (ROOT / "templates" / "admin" / "users.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("Создать пользователя", html)
        self.assertIn('id="create-user"', html)
        self.assertIn('id="new-username"', html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
