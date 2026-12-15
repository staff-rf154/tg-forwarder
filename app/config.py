"""Конфигурация приложения. Значения читаются из .env."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return str(value).strip().lower() in ("1", "true", "yes", "on", "да")


class Config:
    BASE_DIR = BASE_DIR

    SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret-change-me")

    API_ID = int(os.getenv("API_ID", "0") or 0)
    API_HASH = os.getenv("API_HASH", "") or ""
    ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "0") or 0)
    ADMIN_NOTIFY_ENABLED = env_bool("ADMIN_NOTIFY_ENABLED", True)

    TIMEZONE = os.getenv("TIMEZONE", "Europe/Moscow")

    POSTGRES_HOST = os.getenv("POSTGRES_HOST", "db")
    POSTGRES_PORT = int(os.getenv("POSTGRES_PORT", "5432") or 5432)
    POSTGRES_USER = os.getenv("POSTGRES_USER", "forwarder")
    POSTGRES_PASSWORD = os.getenv("POSTGRES_PASSWORD", "")
    POSTGRES_DB = os.getenv("POSTGRES_DB", "forwarding_db")

    # Мультипользовательский режим
    SYSTEM_DB = os.getenv("SYSTEM_DB", "forwarding_system")
    USER_DB_PREFIX = os.getenv("USER_DB_PREFIX", "forwarding_user_")
    MAIN_ADMIN_USERNAME = os.getenv(
        "MAIN_ADMIN_USERNAME", os.getenv("INIT_ADMIN_USERNAME", "admin")
    )
    MAIN_ADMIN_PASSWORD = os.getenv(
        "MAIN_ADMIN_PASSWORD", os.getenv("INIT_ADMIN_PASSWORD", "change_me")
    )
    DEFAULT_MONTHLY_LIMIT = int(os.getenv("DEFAULT_MONTHLY_LIMIT", "0") or 0)

    MAX_MEDIA_SIZE = int(os.getenv("MAX_MEDIA_SIZE", "10485760") or 10485760)

    # HTTPS (только защищённый доступ)
    HTTPS_ENABLED = env_bool("HTTPS_ENABLED", True)
    HTTPS_PORT = int(os.getenv("HTTPS_PORT", "8443") or 8443)
    BIND_PORT = int(os.getenv("BIND_PORT", "8000") or 8000)
    SSL_DIR = BASE_DIR / "ssl"
    SSL_CERT_FILE = os.getenv("SSL_CERT_FILE", "ssl/server.crt")
    SSL_KEY_FILE = os.getenv("SSL_KEY_FILE", "ssl/server.key")
    SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", HTTPS_ENABLED)
    REMEMBER_COOKIE_SECURE = env_bool("REMEMBER_COOKIE_SECURE", HTTPS_ENABLED)
    PREFERRED_URL_SCHEME = "https" if HTTPS_ENABLED else "http"

    INIT_ADMIN_USERNAME = os.getenv("INIT_ADMIN_USERNAME", "admin")
    INIT_ADMIN_PASSWORD = os.getenv("INIT_ADMIN_PASSWORD", "change_me")

    LOGS_DIR = BASE_DIR / "logs"
    BACKUPS_DIR = BASE_DIR / "forwarding_db" / "backups"
    TEMP_DIR = BASE_DIR / "uploads_tmp"
    ICONS_DIR = BASE_DIR / "static" / "images" / "file-icons"

    DEFAULT_SESSION_NAME = os.getenv("SESSION_NAME", "forwarder")

    @classmethod
    def db_kwargs(cls, dbname: str = None) -> dict:
        return {
            "host": cls.POSTGRES_HOST,
            "port": cls.POSTGRES_PORT,
            "user": cls.POSTGRES_USER,
            "password": cls.POSTGRES_PASSWORD,
            "dbname": dbname or cls.SYSTEM_DB,
        }

    @classmethod
    def user_db_name(cls, user_id: int) -> str:
        return f"{cls.USER_DB_PREFIX}{user_id}"

    @classmethod
    def _resolve_path(cls, value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else cls.BASE_DIR / path

    @classmethod
    def ssl_cert_path(cls) -> Path:
        return cls._resolve_path(cls.SSL_CERT_FILE)

    @classmethod
    def ssl_key_path(cls) -> Path:
        return cls._resolve_path(cls.SSL_KEY_FILE)
