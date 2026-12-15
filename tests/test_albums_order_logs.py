"""Тесты альбомов, порядка отправки и журнала источник→получатель (014)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestAlbumStorage(unittest.TestCase):
    def test_loader_keeps_single_album_caption(self):
        source = (ROOT / "app/bot/loader.py").read_text(encoding="utf-8")
        block = source.split("def _normalize_albums", 1)[1].split("\nasync def", 1)[0]
        self.assertNotIn("caption", block)
        self.assertIn("album_position", block)
        self.assertIn("parent_message_id", block)

    def test_sender_loads_album_by_grouped_id(self):
        source = (ROOT / "app/bot/sender.py").read_text(encoding="utf-8")
        self.assertIn('record.get("grouped_id")', source)
        self.assertIn("WHERE source_chat = %s AND grouped_id = %s", source)
        self.assertIn("ORDER BY album_position NULLS FIRST, message_id, id", source)
        self.assertIn('parent_msg = record.get("parent_message_id") or record["message_id"]', source)
        self.assertIn("(message_id = %s OR parent_message_id = %s)", source)

    def test_album_caption_sent_once(self):
        source = (ROOT / "app/bot/sender.py").read_text(encoding="utf-8")
        self.assertIn('caption = next((row["caption"] for row in rows if row["caption"]), "")', source)
        self.assertIn("album=True", source)


class TestAlbumMembership(unittest.TestCase):
    def test_album_operations_expand_all_members(self):
        source = (ROOT / "app/api/routes.py").read_text(encoding="utf-8")
        self.assertIn("def _expand_album_ids", source)
        self.assertIn("grouped_id = %s", source)
        self.assertEqual(source.count("_expand_album_ids("), 5)
        self.assertIn("WHERE id = ANY(%s)", source)

    def test_edit_syncs_status_and_date_without_caption(self):
        source = (ROOT / "app/api/routes.py").read_text(encoding="utf-8")
        block = source.split("def db_update_record", 1)[1].split("\ndef ", 1)[0]
        shared = block.split("shared_data = {", 1)[1].split("}", 1)[0]
        self.assertIn('"status"', shared)
        self.assertIn('"scheduled_date"', shared)
        self.assertNotIn("caption", shared)
        self.assertIn("_expand_album_ids([record_id])", block)

    def test_album_badge_in_editor(self):
        source = (ROOT / "static/js/db_editor.js").read_text(encoding="utf-8")
        self.assertIn("Альбом", source)
        self.assertIn("albumMark", source)


class TestSendOrder(unittest.TestCase):
    def test_sequential_order_by_message(self):
        source = (ROOT / "app/bot/sender.py").read_text(encoding="utf-8")
        self.assertIn('mode == "scheduled"', source)
        self.assertIn("ORDER BY message_date NULLS LAST, message_id, id", source)
        self.assertIn("ORDER BY scheduled_date, message_date NULLS LAST, message_id, id", source)
        self.assertNotIn("rr_index", source)

    def test_scheduled_only_mode(self):
        channels = (ROOT / "app/api/channels.py").read_text(encoding="utf-8")
        settings = (ROOT / "templates/settings.html").read_text(encoding="utf-8")
        self.assertIn('"scheduled"', channels)
        self.assertIn('value="scheduled"', settings)
        self.assertIn("Только запланированные", settings)
        self.assertIn("от первой к последней", settings)

    def test_manual_publish_uses_album_rows(self):
        source = (ROOT / "app/bot/sender.py").read_text(encoding="utf-8")
        self.assertIn("rows = _album_rows(record)", source)
        self.assertIn('row["status"] == "edit"', source)


class TestSendJournal(unittest.TestCase):
    def test_sender_logs_source_and_target(self):
        source = (ROOT / "app/bot/sender.py").read_text(encoding="utf-8")
        self.assertIn('f"Отправлено: {source} → {entity}"', source)
        self.assertIn('f"Опубликовано: {source} → {entity}"', source)
        self.assertIn('f"Ошибка отправки: {source} → {entity}"', source)
        self.assertIn('"source_chat": record["source_chat"]', source)
        self.assertIn('"target_channel": entity', source)
        self.assertIn('"album": bool(record["is_album"])', source)
        self.assertIn('"count": len(rows)', source)

    def test_sent_log_ui_shows_source_and_recipient(self):
        source = (ROOT / "static/js/logs.js").read_text(encoding="utf-8")
        self.assertIn("'Источник'", source)
        self.assertIn("'Получатель'", source)
        self.assertIn("row.source_chat", source)
        self.assertIn("row.target_channel", source)

    def test_api_returns_source_for_sent(self):
        source = (ROOT / "app/api/routes.py").read_text(encoding="utf-8")
        self.assertIn('"source_chat": row["source_chat"]', source)


if __name__ == "__main__":
    unittest.main()
