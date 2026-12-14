"""Тесты точного поиска и замены текста в редакторе БД."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from app.api import routes
except Exception:  # зависимости приложения недоступны на хосте
    routes = None


class TestReplaceSource(unittest.TestCase):
    def test_routes_registered(self):
        source = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
        self.assertIn('/api/db/replace-text/preview', source)
        self.assertIn('/api/db/replace-text"', source)
        self.assertIn("SET caption = replace(caption, %s, %s)", source)
        self.assertIn("right(rtrim(caption, %s), length(%s)) = %s", source)
        self.assertIn("_replace_after", source)

    def test_ui_elements(self):
        template = (ROOT / "templates" / "db_editor.html").read_text(encoding="utf-8")
        script = (ROOT / "static" / "js" / "db_editor.js").read_text(encoding="utf-8")
        for element in ("replace-find", "replace-with", "replace-end-only",
                        "btn-replace-preview", "btn-replace"):
            self.assertIn(element, template)
            self.assertIn(element, script)


@unittest.skipIf(routes is None, "зависимости приложения недоступны")
class TestReplaceLogic(unittest.TestCase):
    def test_escapes_meta_characters(self):
        self.assertEqual(
            routes._pg_regex_escape("a.b(c)+d[e]"),
            r"a\.b\(c\)\+d\[e\]",
        )

    def test_end_only_preserves_case_and_spaces(self):
        caption = "Текст\nЖизнь в дневниках  \n"
        self.assertEqual(
            routes._replace_after(
                caption, "Жизнь в дневниках", "#ЖизньВдневниках", True
            ),
            "Текст\n#ЖизньВдневниках",
        )

    def test_end_only_not_matched_in_middle(self):
        caption = "Жизнь в дневниках и ещё текст"
        self.assertEqual(
            routes._replace_after(
                caption, "Жизнь в дневниках", "#ЖизньВдневниках", True
            ),
            caption,
        )

    def test_anywhere_is_case_sensitive(self):
        caption = "Жизнь в дневниках и жизнь в дневниках"
        self.assertEqual(
            routes._replace_after(
                caption, "Жизнь в дневниках", "#ЖизньВдневниках", False
            ),
            "#ЖизньВдневниках и жизнь в дневниках",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
