"""Тесты состояния и логики инкрементальной загрузки."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from app.bot import loader
except Exception:  # зависимости не установлены на хосте
    loader = None


class TestLoaderSource(unittest.TestCase):
    def test_batch_size_is_100(self):
        source = (ROOT / "app" / "bot" / "loader.py").read_text(encoding="utf-8")
        self.assertIn("BATCH_SIZE = 100", source)

    def test_uses_min_id_for_incremental(self):
        source = (ROOT / "app" / "bot" / "loader.py").read_text(encoding="utf-8")
        self.assertIn("min_id=max_existing", source)

    def test_uses_batches_and_offset(self):
        source = (ROOT / "app" / "bot" / "loader.py").read_text(encoding="utf-8")
        self.assertIn("limit=BATCH_SIZE", source)
        self.assertIn("batch[-1].id", source)


@unittest.skipIf(loader is None, "зависимости приложения недоступны")
class TestLoaderProgress(unittest.TestCase):
    def tearDown(self):
        loader.finish_load()

    def test_progress_lifecycle(self):
        self.assertTrue(loader.try_start_load())
        self.assertTrue(loader.get_progress()["running"])
        self.assertFalse(loader.try_start_load())

        loader._publish(None, loaded=50, total=200)
        progress = loader.get_progress()
        self.assertEqual(progress["percent"], 25.0)

        loader.finish_load(loaded=50, errors=2)
        progress = loader.get_progress()
        self.assertFalse(progress["running"])
        self.assertEqual(progress["state"], "finished")
        self.assertEqual(progress["loaded"], 50)
        self.assertEqual(progress["errors"], 2)

    def test_indeterminate_when_total_unknown(self):
        loader.try_start_load()
        loader._publish(None, loaded=7, total=None)
        self.assertIsNone(loader.get_progress()["percent"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
