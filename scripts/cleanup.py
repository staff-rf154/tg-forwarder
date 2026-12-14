"""Очистка временных файлов и кэша (логи не трогает)."""
import argparse
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Config


def main() -> int:
    parser = argparse.ArgumentParser(description="Очистка временных файлов")
    parser.add_argument("--hours", type=int, default=24, help="Удалять файлы старше N часов")
    args = parser.parse_args()

    threshold = time.time() - args.hours * 3600
    removed = 0
    if Config.TEMP_DIR.exists():
        for path in Config.TEMP_DIR.iterdir():
            try:
                if path.is_file() and path.stat().st_mtime < threshold:
                    path.unlink()
                    removed += 1
                elif path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                    removed += 1
            except OSError:
                pass

    for cache in Config.BASE_DIR.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
        removed += 1

    print(f"Удалено объектов: {removed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
