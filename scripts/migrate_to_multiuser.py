"""Миграция однопользовательской forwarding_db в мультипользовательский режим.

Идемпотентно: повторный запуск не ломает данные. При ошибке forwarding_db
не переименовывается. Лог пишется в logs/migration.log.
"""
import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg2
from psycopg2.extras import Json, RealDictCursor

from app import audit, database
from app.config import Config

SOURCE_DB = Config.POSTGRES_DB
LEGACY_DB = f"{SOURCE_DB}_legacy"
SYSTEM_DB = Config.SYSTEM_DB
BATCH = 500

TABLES = [
    "channel_messages",
    "target_channels",
    "source_channels",
    "bot_settings",
    "telegram_sessions",
    "sent_messages",
    "error_notifications",
    "daily_stats",
    "bot_logs",
]

# Общие настройки: ключ в bot_settings -> ключ в system_settings
COMMON_SETTINGS = {
    "api_id": "telegram_api_id",
    "api_hash": "telegram_api_hash",
    "timezone": "timezone",
    "max_media_size": "max_media_size",
}

log = logging.getLogger("migration")


def setup_logging() -> None:
    Config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(Config.LOGS_DIR / "migration.log", encoding="utf-8")
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    )
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    log.addHandler(logging.StreamHandler())


def _connect(dbname: str):
    return psycopg2.connect(**Config.db_kwargs(dbname))


def _table_exists(conn, table: str) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (f"public.{table}",))
        return cur.fetchone()[0] is not None


def _columns(conn, table: str) -> list:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'public' AND table_name = %s "
            "ORDER BY ordinal_position",
            (table,),
        )
        return [row[0] for row in cur.fetchall()]


def backup_source() -> Path:
    Config.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = Config.BACKUPS_DIR / f"pre_migration_{stamp}.sql"
    env = {"PGPASSWORD": Config.POSTGRES_PASSWORD, **__import__("os").environ}
    cmd = [
        "pg_dump",
        "-h", Config.POSTGRES_HOST,
        "-p", str(Config.POSTGRES_PORT),
        "-U", Config.POSTGRES_USER,
        "-d", SOURCE_DB,
        "-f", str(path),
    ]
    result = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"pg_dump: {result.stderr.strip()}")
    log.info("Бэкап создан: %s", path)
    return path


def migrate_users(source_conn) -> list:
    """Переносит web_users/system_users в system_users. Возвращает список."""
    if _table_exists(source_conn, "web_users"):
        with source_conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT id, username, password_hash, telegram_contact, created_at "
                "FROM web_users ORDER BY created_at, id"
            )
            legacy_users = [dict(row) for row in cur.fetchall()]
        log.info("Найдено web_users: %s", len(legacy_users))
    else:
        legacy_users = []
        log.info("Таблица web_users отсутствует (повторный запуск)")

    existing = {
        row["username"]: row
        for row in database.fetch_all_system(
            "SELECT id, username, role, db_name FROM system_users"
        )
    }

    result = []
    for index, user in enumerate(legacy_users):
        if user["username"] in existing:
            result.append(existing[user["username"]])
            log.info("Пользователь %s уже перенесён", user["username"])
            continue
        new_id = int(
            database.fetch_val_system(
                "SELECT nextval(pg_get_serial_sequence('system_users', 'id'))"
            )
        )
        db_name = Config.user_db_name(new_id)
        role = "main_admin" if index == 0 else "user"
        database.execute_system(
            """
            INSERT INTO system_users
                (id, username, password_hash, telegram_contact, role, db_name,
                 created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                new_id,
                user["username"],
                user["password_hash"],
                user.get("telegram_contact"),
                role,
                db_name,
                user.get("created_at"),
            ),
        )
        database.ensure_user_statistics(new_id)
        result.append({"id": new_id, "username": user["username"], "role": role, "db_name": db_name})
        log.info("Перенесён пользователь %s -> id=%s, role=%s", user["username"], new_id, role)

    if not result:
        rows = database.fetch_all_system("SELECT id, username, role, db_name FROM system_users")
        result = [dict(row) for row in rows]

    for row in result:
        from init_db import create_user_schema

        create_user_schema(row["db_name"])
    return result


def _copy_table(source_conn, target_db: str, table: str) -> int:
    src_columns = _columns(source_conn, table)
    if not src_columns:
        return 0
    with _connect(target_db) as target:
        dst_columns = _columns(target, table)
        if not dst_columns:
            log.warning("В целевой БД нет таблицы %s", table)
            return 0
        columns = [c for c in src_columns if c in dst_columns]
        if not columns:
            return 0
        already = 0
        with target.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM {table}")
            already = int(cur.fetchone()[0])
        if already > 0:
            log.info("Таблица %s уже содержит %s строк, пропуск", table, already)
            return 0

        col_list = ", ".join(columns)
        placeholders = ", ".join(["%s"] * len(columns))
        insert_sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})"

        cursor_name = f"mig_{table}"
        copied = 0
        with source_conn.cursor(name=cursor_name, cursor_factory=RealDictCursor) as src:
            src.itersize = BATCH
            src.execute(f"SELECT {col_list} FROM {table}")
            batch = []
            for row in src:
                values = []
                for col in columns:
                    value = row[col]
                    if isinstance(value, (dict, list)):
                        value = Json(value)
                    values.append(value)
                batch.append(tuple(values))
                if len(batch) >= BATCH:
                    with target.cursor() as cur:
                        cur.executemany(insert_sql, batch)
                    copied += len(batch)
                    batch = []
            if batch:
                with target.cursor() as cur:
                    cur.executemany(insert_sql, batch)
                copied += len(batch)
        target.commit()

        if "id" in columns:
            with target.cursor() as cur:
                cur.execute(
                    "SELECT pg_get_serial_sequence(%s, 'id')", (table,)
                )
                seq = cur.fetchone()[0]
                if seq:
                    cur.execute(
                        f"SELECT setval(%s, COALESCE((SELECT max(id) FROM {table}), 1), "
                        f"(SELECT max(id) IS NOT NULL FROM {table}))",
                        (seq,),
                    )
            target.commit()
        log.info("Таблица %s перенесена: %s строк", table, copied)
        return copied


def copy_data(source_conn, main_admin: dict) -> None:
    target_db = main_admin["db_name"]
    for table in TABLES:
        if not _table_exists(source_conn, table):
            continue
        try:
            _copy_table(source_conn, target_db, table)
        except Exception as exc:
            log.error("Ошибка переноса таблицы %s: %s", table, exc)
            raise


def copy_common_settings(source_conn) -> None:
    if not _table_exists(source_conn, "bot_settings"):
        return
    with source_conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT key, value FROM bot_settings")
        values = {row["key"]: row["value"] for row in cur.fetchall()}
    for source_key, target_key in COMMON_SETTINGS.items():
        value = values.get(source_key)
        if value not in (None, ""):
            database.set_system_setting(target_key, value)
            log.info("Настройка %s -> system_settings.%s", source_key, target_key)


def fill_statistics(users: list) -> None:
    for user in users:
        db_name = user["db_name"]
        stats = {"total_loaded": 0, "total_sent": 0, "total_errors": 0}
        try:
            with database.use_db(db_name):
                stats["total_loaded"] = int(
                    database.fetch_val("SELECT count(*) FROM channel_messages") or 0
                )
                stats["total_sent"] = int(
                    database.fetch_val(
                        "SELECT count(*) FROM sent_messages WHERE status = 'success'"
                    )
                    or 0
                )
                stats["total_errors"] = int(
                    database.fetch_val(
                        "SELECT count(*) FROM error_notifications"
                    ) or 0
                )
        except Exception as exc:
            log.warning("Не удалось собрать статистику %s: %s", db_name, exc)
        database.ensure_user_statistics(user["id"])
        database.execute_system(
            """
            UPDATE user_statistics
            SET total_loaded = %s, total_sent = %s, total_errors = %s,
                monthly_sent = %s, period_started_at = COALESCE(period_started_at, NOW()),
                updated_at = NOW()
            WHERE user_id = %s
            """,
            (
                stats["total_loaded"],
                stats["total_sent"],
                stats["total_errors"],
                stats["total_sent"],
                user["id"],
            ),
        )
        log.info("Статистика пользователя %s заполнена: %s", user["id"], stats)


def rename_source() -> None:
    database.close_pool(SOURCE_DB)
    database.close_pool(LEGACY_DB)
    conn = psycopg2.connect(**Config.db_kwargs("postgres"))
    try:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (SOURCE_DB,),
            )
            cur.execute(
                f'ALTER DATABASE "{SOURCE_DB}" RENAME TO "{LEGACY_DB}"'
            )
    finally:
        conn.close()
    log.info("БД %s переименована в %s", SOURCE_DB, LEGACY_DB)


def run() -> int:
    setup_logging()
    if not database.database_exists(SOURCE_DB):
        if database.database_exists(LEGACY_DB):
            log.info("Миграция уже выполнена: %s существует", LEGACY_DB)
            return 0
        log.info("Исходная БД %s не найдена, мигрировать нечего", SOURCE_DB)
        return 0

    source_conn = _connect(SOURCE_DB)
    try:
        backup_source()

        from init_db import create_system_schema, init_settings

        create_system_schema()
        init_settings()

        users = migrate_users(source_conn)
        if not users:
            log.warning("Нет пользователей для миграции")
            return 0

        main_admin = next(
            (u for u in users if u.get("role") == "main_admin"), users[0]
        )
        copy_data(source_conn, main_admin)
        copy_common_settings(source_conn)
        fill_statistics(users)

        from init_db import init_user_settings

        for user in users:
            init_user_settings(user["db_name"])

        audit.log_admin_action(
            main_admin["id"],
            "migration",
            details={
                "source_db": SOURCE_DB,
                "legacy_db": LEGACY_DB,
                "users": len(users),
                "tables": TABLES,
            },
        )
        rename_source()
        log.info("Миграция завершена успешно")
        return 0
    except Exception as exc:
        log.exception("Миграция остановлена: %s", exc)
        return 1
    finally:
        source_conn.close()


if __name__ == "__main__":
    sys.exit(run())
