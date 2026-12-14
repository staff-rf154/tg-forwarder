"""Подготовка БД (обёртка над init_db)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import init_db


if __name__ == "__main__":
    sys.exit(init_db.main())
