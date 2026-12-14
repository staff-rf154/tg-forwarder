"""Резервное копирование БД (pg_dump) с очисткой старых копий."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import database
from app.config import Config

WARN_SIZE = 2 * 1024 * 1024 * 1024


def main() -> int:
    parser = argparse.ArgumentParser(description="Бэкап PostgreSQL")
    parser.add_argument("--days", type=int, default=30, help="Хранить бэкапы N дней")
    args = parser.parse_args()

    targets = [Config.SYSTEM_DB]
    for row in database.list_user_dbs():
        if row["db_name"] and row["db_name"] not in targets:
            targets.append(row["db_name"])

    for target in targets:
        size = database.get_db_size(target)
        if size > WARN_SIZE:
            print(f"ВНИМАНИЕ: размер БД {target} {size} байт превышает 2 ГБ")
        path = database.backup_database("scheduled", db_name=target)
        print(f"Бэкап {target} создан: {path}")

    removed = database.cleanup_old_backups(args.days)
    print(f"Удалено старых бэкапов: {removed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
