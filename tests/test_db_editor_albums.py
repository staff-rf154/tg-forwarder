"""Тесты задания 029: редактирование альбомов в редакторе БД."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestAlbumEditorApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.routes = (ROOT / "app" / "api" / "routes.py").read_text(
            encoding="utf-8"
        )

    def test_album_media_limit_and_helpers(self):
        for token in (
            "_MAX_ALBUM_MEDIA = 10",
            "def _album_members",
            "def _media_item",
            "def _record_details",
            "def _next_album_message_id",
            "def _album_root",
            "def _renumber_album",
        ):
            self.assertIn(token, self.routes)

    def test_record_returns_media_items(self):
        self.assertIn('data["media_items"]', self.routes)
        self.assertIn('data["album_total"]', self.routes)
        block = self.routes.split("def db_record(")[1].split("\n@main_bp", 1)[0]
        self.assertIn("_record_details(row)", block)

    def test_add_album_media_endpoint(self):
        self.assertIn('/api/db/add-album-media', self.routes)
        block = self.routes.split("def db_add_album_media")[1].split(
            "\n@main_bp", 1
        )[0]
        self.assertIn("_MAX_ALBUM_MEDIA", block)
        self.assertIn("INSERT INTO channel_messages", block)
        self.assertIn("album_position", block)
        self.assertIn("grouped_id", block)

    def test_remove_album_item_keeps_root_and_renumbers(self):
        block = self.routes.split("def db_remove_media")[1].split(
            "\ndef _replace_values", 1
        )[0]
        self.assertIn("_album_members", block)
        self.assertIn("_renumber_album", block)
        self.assertIn("DELETE FROM channel_messages", block)
        self.assertIn("caption = COALESCE(NULLIF(caption, ''), %s)", block)


class TestAlbumEditorUi(unittest.TestCase):
    def test_template_has_multiple_upload_and_preview(self):
        html = (ROOT / "templates" / "db_editor.html").read_text(encoding="utf-8")
        self.assertIn('id="edit-media" multiple', html)
        self.assertIn('id="edit-current-media"', html)
        self.assertIn('id="btn-remove-media"', html)
        self.assertIn("до 10 файлов", html)

    def test_script_renders_album_items_and_limits(self):
        script = (ROOT / "static" / "js" / "db_editor.js").read_text(
            encoding="utf-8"
        )
        for token in (
            "MAX_ALBUM_MEDIA = 10",
            "record.media_items",
            "/api/db/add-album-media",
            "album-media-grid",
            "edit-media-replace",
            "data-remove-item",
            "removeMediaItem",
            "replaceRootFirst",
            "В одной записи можно хранить не более",
        ):
            self.assertIn(token, script)

    def test_styles_for_album_grid(self):
        css = (ROOT / "static" / "css" / "db_editor.css").read_text(
            encoding="utf-8"
        )
        self.assertIn(".album-media-grid", css)
        self.assertIn(".edit-media-item", css)


class TestAlbumMigration(unittest.TestCase):
    def test_migration_preserves_and_normalizes_albums(self):
        source = (ROOT / "init_db.py").read_text(encoding="utf-8")
        self.assertIn("idx_album_order", source)
        user_schema = source.split("USER_SCHEMA = ", 1)[1].split('"""', 2)[1]
        self.assertIn("idx_album_order", user_schema)
        self.assertIn("PARTITION BY source_chat, grouped_id", source)
        self.assertIn("WHERE is_album = TRUE AND grouped_id IS NOT NULL", source)
        self.assertIn("album_position = ranked.pos", source)
        self.assertNotIn("DELETE FROM channel_messages", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
