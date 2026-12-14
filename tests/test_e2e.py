"""E2E/дымовые тесты без внешних зависимостей (stdlib unittest).

Проверяют синтаксис всех модулей, наличие обязательных символов и
чистую логику разбора расписания. Полные интеграционные тесты требуют
PostgreSQL и установленных зависимостей (см. docs/dev/001_tests_*).
"""
import ast
import pathlib
import py_compile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestProjectStructure(unittest.TestCase):
    def test_all_python_files_compile(self):
        files = [p for p in ROOT.rglob("*.py") if "__pycache__" not in p.parts]
        self.assertTrue(files)
        for path in files:
            py_compile.compile(str(path), doraise=True)

    def test_required_files_exist(self):
        required = [
            "app_flask.py", "init_db.py", "requirements.txt", "install.sh",
            "Dockerfile", "docker-compose.yml", ".env.example", ".gitignore",
            "app/config.py", "app/database.py", "app/scheduler.py",
            "app/notifications.py", "app/telegram_session.py",
            "app/bot/loader.py", "app/bot/sender.py",
            "app/api/routes.py", "app/api/auth.py", "app/api/auth_web.py",
            "app/api/channels.py", "app/api/bot_control.py",
            "scripts/manage_users.py", "scripts/backup_db.py", "scripts/cleanup.py",
        ]
        for rel in required:
            self.assertTrue((ROOT / rel).exists(), f"Отсутствует {rel}")

    def test_schema_contains_tables(self):
        source = (ROOT / "init_db.py").read_text(encoding="utf-8")
        for table in (
            "channel_messages", "target_channels", "bot_settings", "bot_logs",
            "sent_messages", "telegram_sessions", "web_users",
            "error_notifications", "daily_stats",
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table}", source)

    def test_env_example_keys(self):
        source = (ROOT / ".env.example").read_text(encoding="utf-8")
        for key in ("API_ID", "API_HASH", "POSTGRES_PASSWORD", "SECRET_KEY", "TIMEZONE"):
            self.assertIn(key, source)


class TestSymbols(unittest.TestCase):
    def _module_ast(self, rel):
        source = (ROOT / rel).read_text(encoding="utf-8")
        return ast.parse(source)

    def _names(self, tree):
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
        return names

    def test_loader_symbols(self):
        names = self._names(self._module_ast("app/bot/loader.py"))
        self.assertIn("load_source", names)
        self.assertIn("load_all", names)

    def test_sender_symbols(self):
        names = self._names(self._module_ast("app/bot/sender.py"))
        self.assertIn("send_to_channel", names)
        self.assertIn("get_active_limits", names)

    def test_telegram_manager_symbols(self):
        names = self._names(self._module_ast("app/telegram_session.py"))
        for name in ("_send_code", "_verify_code", "_verify_2fa", "_logout", "_clear"):
            self.assertIn(name, names)

    def test_scheduler_symbols(self):
        names = self._names(self._module_ast("app/scheduler.py"))
        self.assertIn("parse_schedule_times", names)
        self.assertIn("reload_channel", names)


class TestScheduleParser(unittest.TestCase):
    def _load_parser(self):
        source = (ROOT / "app/scheduler.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        func = next(
            node for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == "parse_schedule_times"
        )
        module = ast.Module(body=[func], type_ignores=[])
        ast.fix_missing_locations(module)

        class DummyLog:
            def warning(self, *args, **kwargs):
                pass

        namespace = {"log": DummyLog()}
        exec(compile(module, "scheduler_parser", "exec"), namespace)
        return namespace["parse_schedule_times"]

    def test_parse_valid(self):
        parse = self._load_parser()
        self.assertEqual(parse("09:00,12:00,18:00"), [(9, 0), (12, 0), (18, 0)])

    def test_parse_empty(self):
        parse = self._load_parser()
        self.assertEqual(parse(""), [])
        self.assertEqual(parse(None), [])

    def test_parse_invalid(self):
        parse = self._load_parser()
        self.assertEqual(parse("25:00,abc,12:99"), [])

    def test_parse_spaces(self):
        parse = self._load_parser()
        self.assertEqual(parse(" 09:00 , 21:30 "), [(9, 0), (21, 30)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
