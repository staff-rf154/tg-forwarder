"""Создание рабочих каталогов."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Config


def main() -> int:
    for path in (Config.LOGS_DIR, Config.BACKUPS_DIR, Config.TEMP_DIR, Config.ICONS_DIR):
        path.mkdir(parents=True, exist_ok=True)
        print(f"OK: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
