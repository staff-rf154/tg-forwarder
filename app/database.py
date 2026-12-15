"""Работа с PostgreSQL: пулы соединений по БД, контекст пользователя, запросы.

Мультипользовательский режим:
- системная БД (Config.SYSTEM_DB) хранит пользователей, статистику, аудит;
- у каждого пользователя своя БД (Config.user_db_name(user_id)).
Текущая БД задаётся контекстом (thread-local) через use_db()/set_current_db().
Все обычные хелперы работают с текущей БД, системные — явно с системной.
"""
import json
import logging
import os
import subprocess
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

import psycopg2
from psycopg2 import Binary, extras, sql
from psycopg2.pool import ThreadedConnectionPool

from .config import Config

log = logging.getLogger("app.database")

_pools: dict = {}
_pools_lock = threading.RLock()
_current_db: ContextVar = ContextVar("current_db", default=None)

STAT_FIELDS = (
    "total_logins",
    "total_loaded",
    "total_sent",
    "total_errors",
    "monthly_sent",
)


# ---------------------------------------------------------------------------
# Контекст текущей БД
# ---------------------------------------------------------------------------

def get_current_db() -> str:
    return _current_db.get() or Config.SYSTEM_DB


def set_current_db(db_name: str) -> None:
    _current_db.set(db_name)


def reset_current_db() -> None:
    _current_db.set(None)


@contextmanager
def use_db(db_name: str):
    token = _current_db.set(db_name)
    try:
        yield db_name
    finally:
        _current_db.reset(token)


# ---------------------------------------------------------------------------
# Пулы соединений (по одной БД)
# ---------------------------------------------------------------------------

def get_pool(db_name: str = None) -> ThreadedConnectionPool:
    db_name = db_name or get_current_db()
    pool = _pools.get(db_name)
    if pool is not None:
        return pool
    with _pools_lock:
        pool = _pools.get(db_name)
        if pool is None:
            pool = ThreadedConnectionPool(1, 20, **Config.db_kwargs(db_name))
            _pools[db_name] = pool
    return pool


def close_pool(db_name: str = None) -> None:
    with _pools_lock:
        if db_name is None:
            for pool in _pools.values():
                pool.closeall()
            _pools.clear()
            return
        pool = _pools.pop(db_name, None)
        if pool is not None:
            pool.closeall()


@contextmanager
def get_conn(db_name: str = None):
    pool = get_pool(db_name)
    conn = pool.getconn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        pool.putconn(conn)


# ---------------------------------------------------------------------------
# Хелперы запросов (текущая БД)
# ---------------------------------------------------------------------------

def fetch_all(query: str, params=None, db_name: str = None) -> list:
    with get_conn(db_name) as conn:
        with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
            cur.execute(query, params)
            return list(cur.fetchall())


def fetch_one(query: str, params=None, db_name: str = None):
    with get_conn(db_name) as conn:
        with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
            cur.execute(query, params)
            return cur.fetchone()


def execute(query: str, params=None, db_name: str = None) -> int:
    with get_conn(db_name) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.rowcount


def fetch_val(query: str, params=None, db_name: str = None):
    row = fetch_one(query, params, db_name)
    if not row:
        return None
    return next(iter(row.values()))


def insert_returning_id(query: str, params=None, db_name: str = None):
    with get_conn(db_name) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            row = cur.fetchone()
            return row[0] if row else None


# ---------------------------------------------------------------------------
# Системная БД: явные обёртки (не зависят от контекста)
# ---------------------------------------------------------------------------

def fetch_all_system(query: str, params=None) -> list:
    return fetch_all(query, params, Config.SYSTEM_DB)


def fetch_one_system(query: str, params=None):
    return fetch_one(query, params, Config.SYSTEM_DB)


def fetch_val_system(query: str, params=None):
    return fetch_val(query, params, Config.SYSTEM_DB)


def execute_system(query: str, params=None) -> int:
    return execute(query, params, Config.SYSTEM_DB)


def insert_returning_id_system(query: str, params=None):
    return insert_returning_id(query, params, Config.SYSTEM_DB)


def get_system_connection():
    """Контекстный менеджер соединения с системной БД."""
    return get_conn(Config.SYSTEM_DB)


# ---------------------------------------------------------------------------
# Пользователи и их БД
# ---------------------------------------------------------------------------

def fetch_db_name(user_id: int):
    row = fetch_one_system(
        "SELECT db_name FROM system_users WHERE id = %s", (user_id,)
    )
    return row["db_name"] if row else None


def fetch_user_id_by_db(db_name: str):
    if not db_name:
        return None
    row = fetch_one_system(
        "SELECT id FROM system_users WHERE db_name = %s", (db_name,)
    )
    return row["id"] if row else None


def list_user_dbs(active_only: bool = False) -> list:
    """Список БД всех пользователей (для планировщика и бэкапа)."""
    query = "SELECT id, db_name FROM system_users WHERE db_name IS NOT NULL"
    if active_only:
        query += " AND is_active = TRUE"
    query += " ORDER BY id"
    return fetch_all_system(query)


def get_user_db(user_id: int, role: str, target_user_id: int = None):
    """Возвращает имя персональной БД для операции.

    Обычный пользователь всегда работает со своей БД, главный админ может
    указать целевого пользователя.
    """
    if role != "main_admin" or target_user_id is None:
        target_user_id = user_id
    return fetch_db_name(int(target_user_id))


def get_current_user_db() -> str:
    """Имя БД текущего авторизованного пользователя (или системной)."""
    try:
        from flask_login import current_user

        if getattr(current_user, "is_authenticated", False):
            return getattr(current_user, "db_name", None) or Config.SYSTEM_DB
    except Exception:  # вне запроса/контекста Flask
        pass
    return Config.SYSTEM_DB


def _admin_connection(db_name: str = "postgres"):
    conn = psycopg2.connect(**Config.db_kwargs(db_name))
    conn.autocommit = True
    return conn


def database_exists(db_name: str) -> bool:
    conn = _admin_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
            return cur.fetchone() is not None
    finally:
        conn.close()


def create_database(db_name: str) -> bool:
    """Создаёт БД, если её нет. True — создана, False — уже была."""
    conn = _admin_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
            if cur.fetchone() is not None:
                return False
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))
    finally:
        conn.close()
    return True


def drop_database(db_name: str) -> None:
    """Закрывает пул и удаляет БД вместе с активными соединениями."""
    close_pool(db_name)
    conn = _admin_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = %s AND pid <> pg_backend_pid()",
                (db_name,),
            )
            cur.execute(
                sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name))
            )
    finally:
        conn.close()


def create_user_database(user_id: int, db_name: str = None) -> str:
    """Создаёт персональную БД пользователя с полной схемой."""
    from init_db import USER_SCHEMA

    db_name = db_name or Config.user_db_name(user_id)
    create_database(db_name)
    with get_conn(db_name) as conn:
        with conn.cursor() as cur:
            cur.execute(USER_SCHEMA)
    return db_name


def drop_user_database(db_name: str) -> None:
    drop_database(db_name)


# ---------------------------------------------------------------------------
# Настройки (текущая БД, таблица bot_settings)
# ---------------------------------------------------------------------------

def get_setting(key: str, default=None):
    row = fetch_one("SELECT value FROM bot_settings WHERE key = %s", (key,))
    if row is None or row["value"] is None:
        return default
    return row["value"]


def set_setting(key: str, value) -> None:
    if value is None:
        value = ""
    execute(
        """
        INSERT INTO bot_settings (key, value, updated_at)
        VALUES (%s, %s, NOW())
        ON CONFLICT (key)
        DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
        """,
        (key, str(value)),
    )


# ---------------------------------------------------------------------------
# Системные настройки (системная БД, таблица system_settings)
# ---------------------------------------------------------------------------

def get_system_setting(key: str, default=None):
    try:
        row = fetch_one_system(
            "SELECT value FROM system_settings WHERE key = %s", (key,)
        )
    except Exception:
        return default
    if row is None or row["value"] is None:
        return default
    return row["value"]


def set_system_setting(key: str, value) -> None:
    if value is None:
        value = ""
    execute_system(
        """
        INSERT INTO system_settings (key, value, updated_at)
        VALUES (%s, %s, NOW())
        ON CONFLICT (key)
        DO UPDATE SET value = EXCLUDED.value, updated_at = NOW()
        """,
        (key, str(value)),
    )


def get_sources() -> list:
    raw = get_setting("sources", "[]")
    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return data
    except (ValueError, TypeError):
        pass
    return [item.strip() for item in str(raw).split(",") if item.strip()]


def set_sources(sources: list) -> None:
    set_setting("sources", json.dumps(sources, ensure_ascii=False))


# ---------------------------------------------------------------------------
# Логи приложения в БД
# ---------------------------------------------------------------------------

def log_event(level: str, message: str, context=None, db_name: str = None) -> None:
    try:
        execute(
            "INSERT INTO bot_logs (level, message, context) VALUES (%s, %s, %s)",
            (
                level,
                message,
                json.dumps(context, ensure_ascii=False, default=str)
                if context is not None
                else None,
            ),
            db_name=db_name,
        )
    except psycopg2.errors.UndefinedTable:
        # В системной БД таблицы bot_logs нет — пишем событие только в файл.
        log.info("%s: %s", level, message)
    except Exception:  # логирование не должно ронять основной поток
        log.exception("Не удалось записать событие в bot_logs")


# ---------------------------------------------------------------------------
# Байты и статистика
# ---------------------------------------------------------------------------

def to_bytea(value):
    if value is None:
        return None
    if isinstance(value, memoryview):
        value = value.tobytes()
    return Binary(value)


def get_db_size(db_name: str = None) -> int:
    try:
        return int(
            fetch_val(
                "SELECT pg_database_size(current_database())", db_name=db_name
            )
            or 0
        )
    except Exception:
        return 0


def media_count() -> int:
    try:
        return int(
            fetch_val(
                "SELECT count(*) FROM channel_messages WHERE media_data IS NOT NULL"
            )
            or 0
        )
    except Exception:
        return 0


def touch_daily_stat(column: str, amount: int = 1) -> None:
    if column not in ("loaded", "sent", "errors"):
        return
    query = sql.SQL(
        """
        INSERT INTO daily_stats (date, {col}) VALUES (CURRENT_DATE, %s)
        ON CONFLICT (date) DO UPDATE SET {col} = daily_stats.{col} + EXCLUDED.{col}
        """
    ).format(col=sql.Identifier(column))
    execute(query, (amount,))


def get_db_stats(db_name: str = None) -> dict:
    """Локальная статистика персональной БД (по статусам и медиа)."""
    grouped = {
        row["status"]: int(row["c"])
        for row in fetch_all(
            "SELECT status, count(*) AS c FROM channel_messages "
            "WHERE (is_album = FALSE OR album_position = 0) GROUP BY status",
            db_name=db_name,
        )
    }
    media = 0
    try:
        media = int(
            fetch_val(
                "SELECT count(*) FROM channel_messages WHERE media_data IS NOT NULL",
                db_name=db_name,
            )
            or 0
        )
    except Exception:
        media = 0
    return {
        "by_status": grouped,
        "total": sum(grouped.values()),
        "media": media,
        "db_size": get_db_size(db_name),
    }


# ---------------------------------------------------------------------------
# Статистика пользователей (системная БД)
# ---------------------------------------------------------------------------

def ensure_user_statistics(user_id: int) -> None:
    execute_system(
        "INSERT INTO user_statistics (user_id) VALUES (%s) ON CONFLICT (user_id) DO NOTHING",
        (user_id,),
    )


def increment_user_stat(user_id: int, field: str, amount: int = 1) -> None:
    if field not in STAT_FIELDS:
        return
    ensure_user_statistics(user_id)
    query = sql.SQL(
        """
        UPDATE user_statistics
        SET {col} = COALESCE({col}, 0) + %s, updated_at = NOW()
        WHERE user_id = %s
        """
    ).format(col=sql.Identifier(field))
    execute_system(query, (int(amount), user_id))


def register_login(user_id: int, ip_address: str = None, user_agent: str = None) -> None:
    execute_system(
        "INSERT INTO login_history (user_id, ip_address, user_agent) VALUES (%s, %s, %s)",
        (user_id, ip_address, user_agent),
    )
    execute_system(
        "UPDATE system_users SET last_login_at = NOW() WHERE id = %s", (user_id,)
    )
    increment_user_stat(user_id, "total_logins", 1)


def get_user_full_stats(user_id: int) -> dict:
    row = fetch_one_system(
        "SELECT * FROM user_statistics WHERE user_id = %s", (user_id,)
    )
    stats = {
        "user_id": user_id,
        "total_logins": 0,
        "total_loaded": 0,
        "total_sent": 0,
        "total_errors": 0,
        "monthly_sent": 0,
        "period_started_at": None,
        "updated_at": None,
    }
    if row:
        stats.update(dict(row))
    db_name = fetch_db_name(user_id)
    stats["local"] = get_db_stats(db_name) if db_name else {}
    stats["db_name"] = db_name
    return stats


# ---------------------------------------------------------------------------
# Бэкап и восстановление (pg_dump / pg_restore)
# ---------------------------------------------------------------------------

def _pg_env() -> dict:
    env = os.environ.copy()
    env["PGPASSWORD"] = Config.POSTGRES_PASSWORD
    return env


def _pg_base_args(db_name: str = None) -> list:
    return [
        "-h", Config.POSTGRES_HOST,
        "-p", str(Config.POSTGRES_PORT),
        "-U", Config.POSTGRES_USER,
        "-d", db_name or get_current_db(),
    ]


def backup_database(label: str = "manual", db_name: str = None) -> Path:
    Config.BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = db_name or get_current_db()
    path = Config.BACKUPS_DIR / f"backup_{stamp}_{label}_{target}.dump"
    cmd = ["pg_dump", *_pg_base_args(target), "-Fc", "-f", str(path)]
    result = subprocess.run(cmd, env=_pg_env(), capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"pg_dump завершился с ошибкой: {result.stderr.strip()}")
    log.info("Создан бэкап БД %s: %s", target, path)
    return path


def restore_database(path, db_name: str = None) -> None:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Файл дампа не найден: {path}")
    cmd = [
        "pg_restore",
        "--clean",
        "--if-exists",
        "--no-owner",
        *_pg_base_args(db_name),
        str(path),
    ]
    result = subprocess.run(cmd, env=_pg_env(), capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"pg_restore завершился с ошибкой: {result.stderr.strip()}")
    log.info("БД восстановлена из %s", path)


def cleanup_old_backups(days: int = 30) -> int:
    if not Config.BACKUPS_DIR.exists():
        return 0
    threshold = datetime.now().timestamp() - days * 86400
    removed = 0
    for path in Config.BACKUPS_DIR.glob("backup_*.dump"):
        try:
            if path.stat().st_mtime < threshold:
                path.unlink()
                removed += 1
        except OSError:
            log.warning("Не удалось удалить старый бэкап %s", path)
    return removed
