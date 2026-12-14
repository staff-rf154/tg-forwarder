"""Тесты статуса edit, ручной публикации, очистки и логов."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestDbEditorSource(unittest.TestCase):
    def test_allowed_statuses(self):
        source = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
        self.assertIn('_ALLOWED_STATUSES = {"loaded", "sent", "error", "edit", "for_sending"}', source)
        self.assertNotIn('"nosend"', source)

    def test_publish_and_clear_routes(self):
        source = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
        self.assertIn('/api/db/publish-now', source)
        self.assertIn('/api/db/clear', source)
        self.assertIn("TRUNCATE TABLE", source)
        self.assertIn("ОЧИСТИТЬ", source)

    def test_logs_routes(self):
        source = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
        for route in ('/api/logs"', '/api/logs/sent', '/api/logs/errors'):
            self.assertIn(route, source)
        self.assertIn('def logs_page', source)

    def test_sender_publish_and_edit_guard(self):
        source = (ROOT / "app" / "bot" / "sender.py").read_text(encoding="utf-8")
        self.assertIn("async def publish_now", source)
        self.assertIn('row["status"] == "edit"', source)
        self.assertIn("status = 'for_sending'", source)


class TestTemplatesAndScripts(unittest.TestCase):
    def test_db_editor_ui(self):
        template = (ROOT / "templates" / "db_editor.html").read_text(encoding="utf-8")
        script = (ROOT / "static" / "js" / "db_editor.js").read_text(encoding="utf-8")
        for element in (
            "btn-edit-selected", "btn-edit-found", "btn-publish-now",
            "btn-clear-db", "edit-current-media", "btn-remove-media",
            "media-caption", "media-prev", "media-next", "media-counter",
        ):
            self.assertIn(element, template)
        for element in (
            "navigateMedia", "publish-now", "clear", "renderEditMedia",
            "media-neighbors", "showMedia",
        ):
            self.assertIn(element, script)

    def test_index_stats_and_banner(self):
        index = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
        app_js = (ROOT / "static" / "js" / "app.js").read_text(encoding="utf-8")
        self.assertIn("stat-edit", index)
        self.assertIn("stat-total", index)
        self.assertIn("bot-stopped-banner", base)
        self.assertIn("refreshBotBanner", app_js)

    def test_logs_page(self):
        template = (ROOT / "templates" / "logs.html").read_text(encoding="utf-8")
        script = (ROOT / "static" / "js" / "logs.js").read_text(encoding="utf-8")
        for element in ("log-level", "log-query", "tab-btn", "logs-body"):
            self.assertIn(element, template)
        for endpoint in ("/api/logs?", "/api/logs/sent", "/api/logs/errors"):
            self.assertIn(endpoint, script)


class TestAlbums(unittest.TestCase):
    def test_loader_handles_albums(self):
        source = (ROOT / "app" / "bot" / "loader.py").read_text(encoding="utf-8")
        for token in ("grouped_id", "parent_message_id", "album_position"):
            self.assertIn(token, source)

    def test_sender_album_uses_album_flag(self):
        source = (ROOT / "app" / "bot" / "sender.py").read_text(encoding="utf-8")
        self.assertIn("album=True", source)
        self.assertIn("_album_rows", source)

    def test_schema_and_normalization(self):
        schema = (ROOT / "init_db.py").read_text(encoding="utf-8")
        loader = (ROOT / "app" / "bot" / "loader.py").read_text(encoding="utf-8")
        self.assertIn("grouped_id", schema)
        self.assertIn("_normalize_albums", loader)


if __name__ == "__main__":
    unittest.main(verbosity=2)
