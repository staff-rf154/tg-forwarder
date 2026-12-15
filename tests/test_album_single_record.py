"""Тесты отображения альбома одной записью."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestAlbumSingleRecord(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.routes = (ROOT / "app" / "api" / "routes.py").read_text(
            encoding="utf-8"
        )
        cls.database = (ROOT / "app" / "database.py").read_text(encoding="utf-8")

    def test_root_record_condition(self):
        self.assertIn(
            '_ROOT_RECORD_SQL = "(is_album = FALSE OR album_position = 0)"',
            self.routes,
        )

    def test_statistics_counts_root_only(self):
        block = self.routes.split("def statistics")[1].split(
            '@main_bp.route("/api/limit"'
        )[0]
        self.assertIn("_ROOT_RECORD_SQL", block)

    def test_db_stats_counts_root_only(self):
        block = self.routes.split("def db_stats")[1].split("def _record_filters")[0]
        self.assertIn("_ROOT_RECORD_SQL", block)

    def test_records_and_search_use_root_only(self):
        records = self.routes.split("def _record_filters")[1].split(
            '@main_bp.route("/api/db/records"'
        )[0]
        self.assertIn("_ROOT_RECORD_SQL", records)
        search = self.routes.split("def db_search")[1].split(
            "def db_save_record"
        )[0]
        self.assertIn("_ROOT_RECORD_SQL", search)

    def test_user_stats_counts_root_only(self):
        block = self.database.split("def get_db_stats")[1].split(
            "def ensure_user_statistics"
        )[0]
        self.assertIn("album_position = 0", block)


if __name__ == "__main__":
    unittest.main()
