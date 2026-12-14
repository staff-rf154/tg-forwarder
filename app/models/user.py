"""Модель пользователя системы (system_users) и персональных БД."""
import logging

from flask_bcrypt import Bcrypt
from flask_login import UserMixin

from .. import database
from ..config import Config

log = logging.getLogger("models.user")

bcrypt = Bcrypt()


def _hash_password(password: str) -> str:
    return bcrypt.generate_password_hash(
        password, rounds=12, prefix=b"2b"
    ).decode("utf-8")


class User(UserMixin):
    def __init__(self, row):
        self.id = row["id"]
        self.username = row["username"]
        self.password_hash = row["password_hash"]
        self.telegram_contact = row.get("telegram_contact") or ""
        self.role = row.get("role") or "user"
        self.db_name = row.get("db_name") or Config.user_db_name(self.id)
        self._is_active = row.get("is_active", True)
        self.monthly_limit = int(row.get("monthly_limit") or 0)
        self.limit_type = row.get("limit_type") or "day_of_month"
        self.limit_reset_day = int(row.get("limit_reset_day") or 1)
        self.limit_interval_days = int(row.get("limit_interval_days") or 30)
        self.last_login_at = row.get("last_login_at")

    @property
    def is_active(self) -> bool:
        return bool(self._is_active)

    @property
    def is_main_admin(self) -> bool:
        return self.role == "main_admin"

    @staticmethod
    def _columns() -> str:
        return (
            "id, username, password_hash, telegram_contact, role, db_name, "
            "is_active, monthly_limit, limit_type, limit_reset_day, "
            "limit_interval_days, last_login_at"
        )

    @staticmethod
    def get(user_id):
        row = database.fetch_one_system(
            f"SELECT {User._columns()} FROM system_users WHERE id = %s",
            (user_id,),
        )
        return User(row) if row else None

    @staticmethod
    def find_by_username(username):
        row = database.fetch_one_system(
            f"SELECT {User._columns()} FROM system_users WHERE username = %s",
            (username,),
        )
        return User(row) if row else None

    def check_password(self, password: str) -> bool:
        try:
            return bcrypt.check_password_hash(self.password_hash, password)
        except (ValueError, TypeError):
            return False


def create_user(
    username: str,
    password: str,
    role: str = "user",
    telegram_contact: str = None,
    monthly_limit: int = None,
    limit_type: str = "day_of_month",
    limit_reset_day: int = 1,
    limit_interval_days: int = 30,
) -> int:
    """Создаёт пользователя, его персональную БД и статистику."""
    from init_db import init_user_settings

    if role not in ("main_admin", "user"):
        role = "user"
    if monthly_limit is None:
        monthly_limit = Config.DEFAULT_MONTHLY_LIMIT
    new_id = int(
        database.fetch_val_system(
            "SELECT nextval(pg_get_serial_sequence('system_users', 'id'))"
        )
    )
    db_name = Config.user_db_name(new_id)
    database.execute_system(
        """
        INSERT INTO system_users
            (id, username, password_hash, telegram_contact, role, db_name,
             monthly_limit, limit_type, limit_reset_day, limit_interval_days)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            new_id,
            username,
            _hash_password(password),
            (telegram_contact or "").strip() or None,
            role,
            db_name,
            int(monthly_limit or 0),
            limit_type if limit_type in ("day_of_month", "interval_days") else "day_of_month",
            max(1, min(28, int(limit_reset_day or 1))),
            max(1, int(limit_interval_days or 30)),
        ),
    )
    database.create_user_database(new_id, db_name)
    init_user_settings(db_name)
    database.ensure_user_statistics(new_id)
    return new_id


def set_contact(user_id: int, contact: str) -> int:
    return database.execute_system(
        "UPDATE system_users SET telegram_contact = %s WHERE id = %s",
        ((contact or "").strip(), user_id),
    )


def set_password(user_id: int, password: str) -> int:
    return database.execute_system(
        "UPDATE system_users SET password_hash = %s WHERE id = %s",
        (_hash_password(password), user_id),
    )


def set_limit(
    user_id: int,
    monthly_limit: int,
    limit_type: str = "day_of_month",
    limit_reset_day: int = 1,
    limit_interval_days: int = 30,
) -> int:
    return database.execute_system(
        """
        UPDATE system_users
        SET monthly_limit = %s, limit_type = %s, limit_reset_day = %s,
            limit_interval_days = %s
        WHERE id = %s
        """,
        (
            max(0, int(monthly_limit or 0)),
            limit_type if limit_type in ("day_of_month", "interval_days") else "day_of_month",
            max(1, min(28, int(limit_reset_day or 1))),
            max(1, int(limit_interval_days or 30)),
            user_id,
        ),
    )


def toggle_user(user_id: int, is_active: bool) -> int:
    return database.execute_system(
        "UPDATE system_users SET is_active = %s WHERE id = %s",
        (bool(is_active), user_id),
    )


def delete_user(user_id: int, backup: bool = True) -> bool:
    """Удаляет пользователя. При backup=True делает бэкап его БД."""
    row = database.fetch_one_system(
        "SELECT db_name FROM system_users WHERE id = %s", (user_id,)
    )
    if not row:
        return False
    db_name = row["db_name"]
    if backup and db_name:
        try:
            database.backup_database(f"user_{user_id}_deleted", db_name=db_name)
        except Exception as exc:
            log.warning("Не удалось создать бэкап БД %s: %s", db_name, exc)
    if db_name:
        database.drop_user_database(db_name)
    database.execute_system("DELETE FROM system_users WHERE id = %s", (user_id,))
    return True


def list_users() -> list:
    return database.fetch_all_system(
        """
        SELECT u.id, u.username, u.role, u.db_name, u.is_active,
               u.telegram_contact, u.monthly_limit, u.limit_type,
               u.limit_reset_day, u.limit_interval_days,
               u.created_at, u.last_login_at,
               COALESCE(s.total_logins, 0)   AS total_logins,
               COALESCE(s.total_loaded, 0)   AS total_loaded,
               COALESCE(s.total_sent, 0)     AS total_sent,
               COALESCE(s.total_errors, 0)   AS total_errors,
               COALESCE(s.monthly_sent, 0)   AS monthly_sent,
               s.period_started_at
        FROM system_users u
        LEFT JOIN user_statistics s ON s.user_id = u.id
        ORDER BY u.id
        """
    )


def count_users() -> int:
    return int(database.fetch_val_system("SELECT count(*) FROM system_users") or 0)
