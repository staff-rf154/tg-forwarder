"""Тесты задания 030: чистый install.sh без legacy-миграций."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestCleanInstall(unittest.TestCase):
    def test_install_has_no_legacy_migration(self):
        source = (ROOT / "install.sh").read_text(encoding="utf-8")
        for token in (
            "migrate_to_multiuser",
            "MIGRATE_ANSWER",
            "Выполнить миграцию",
            "мультирежим",
            "Системные настройки",
        ):
            self.assertNotIn(token, source)
        self.assertIn("python init_db.py", source)
        self.assertIn("Настройки → HTTPS и сертификат", source)

    def test_legacy_artifacts_removed(self):
        self.assertFalse((ROOT / "scripts" / "migrate_to_multiuser.py").exists())
        self.assertFalse((ROOT / "tests" / "test_migration.py").exists())
        init_db = (ROOT / "init_db.py").read_text(encoding="utf-8")
        self.assertNotIn("LEGACY_SCHEMA", init_db)
        self.assertNotIn("web_users", init_db)
        self.assertNotIn("nosend", init_db)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("migrate_to_multiuser", readme)
        self.assertNotIn("forwarding_db_legacy", readme)
        self.assertNotIn("Миграция старой однопользовательской", readme)
        self.assertNotIn("legacy-базы", readme)

    def test_fresh_bootstrap_steps_present(self):
        source = (ROOT / "install.sh").read_text(encoding="utf-8")
        for token in (
            "docker compose version",
            "docker compose build",
            "docker compose up -d db",
            "PostgreSQL готов",
            "docker compose run --rm --no-deps app python init_db.py",
            "docker compose up -d",
            "Ожидание готовности приложения",
            "--non-interactive",
        ):
            self.assertIn(token, source)
        init_db = (ROOT / "init_db.py").read_text(encoding="utf-8")
        for token in ("def create_schema", "def migrate", "def init_main_admin"):
            self.assertIn(token, init_db)


if __name__ == "__main__":
    unittest.main(verbosity=2)
