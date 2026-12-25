"""Инициализация БД мультипользовательского режима.

- системная БД (Config.SYSTEM_DB): пользователи, статистика, аудит, настройки;
- персональные БД (Config.user_db_name(user_id)): данные бота пользователя.
Идемпотентно: повторный запуск не ломает существующие БД.
"""
import logging
import sys

from app import database
from app.config import Config

log = logging.getLogger("init_db")


# ---------------------------------------------------------------------------
# Схема персональной БД пользователя (без web_users)
# ---------------------------------------------------------------------------

USER_SCHEMA = """
CREATE TABLE IF NOT EXISTS channel_messages (
    id                  BIGSERIAL PRIMARY KEY,
    message_id          BIGINT NOT NULL,
    source_chat         TEXT NOT NULL,
    message_date        TIMESTAMPTZ,
    caption             TEXT,
    has_media           BOOLEAN DEFAULT FALSE,
    media_type          TEXT,
    media_data          BYTEA,
    media_size          INTEGER,
    media_mime          TEXT,
    thumbnail_data      BYTEA,
    thumbnail_mime      TEXT,
    status              TEXT DEFAULT 'loaded',
    is_album            BOOLEAN DEFAULT FALSE,
    parent_message_id   BIGINT,
    album_position      INTEGER,
    grouped_id          BIGINT,
    scheduled_date      DATE,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_unique_msg ON channel_messages(source_chat, message_id);
CREATE INDEX IF NOT EXISTS idx_status ON channel_messages(status);
CREATE INDEX IF NOT EXISTS idx_parent ON channel_messages(parent_message_id);
CREATE INDEX IF NOT EXISTS idx_date ON channel_messages(message_date);
CREATE INDEX IF NOT EXISTS idx_caption_search
    ON channel_messages USING gin (to_tsvector('russian', coalesce(caption, '')));
CREATE INDEX IF NOT EXISTS idx_grouped
    ON channel_messages(source_chat, grouped_id);
CREATE INDEX IF NOT EXISTS idx_ready_schedule
    ON channel_messages(status, scheduled_date, id);

CREATE TABLE IF NOT EXISTS target_channels (
    id                  BIGSERIAL PRIMARY KEY,
    channel_username    TEXT NOT NULL UNIQUE,
    is_active           BOOLEAN DEFAULT TRUE,
    distribution_mode   TEXT DEFAULT 'round_robin',
    schedule_times      TEXT,
    can_post            BOOLEAN DEFAULT TRUE,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS source_channels (
    id                  BIGSERIAL PRIMARY KEY,
    channel_username    TEXT NOT NULL UNIQUE,
    is_active           BOOLEAN DEFAULT TRUE,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bot_settings (
    key                 TEXT PRIMARY KEY,
    value               TEXT,
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bot_logs (
    id                  BIGSERIAL PRIMARY KEY,
    level               TEXT,
    message             TEXT,
    context             JSONB,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_bot_logs_created ON bot_logs(created_at DESC);

CREATE TABLE IF NOT EXISTS sent_messages (
    id                  BIGSERIAL PRIMARY KEY,
    message_record_id   BIGINT NOT NULL REFERENCES channel_messages(id) ON DELETE CASCADE,
    target_channel      TEXT NOT NULL,
    sent_at             TIMESTAMPTZ DEFAULT NOW(),
    status              TEXT DEFAULT 'success',
    error_text          TEXT
);

CREATE INDEX IF NOT EXISTS idx_sent_messages_sent_at ON sent_messages(sent_at DESC);

CREATE TABLE IF NOT EXISTS telegram_sessions (
    id                  BIGSERIAL PRIMARY KEY,
    session_name        TEXT NOT NULL UNIQUE,
    phone               TEXT,
    session_data        BYTEA NOT NULL,
    is_active           BOOLEAN DEFAULT TRUE,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS error_notifications (
    id                  BIGSERIAL PRIMARY KEY,
    message_record_id   BIGINT,
    target_channel      TEXT,
    error_type          TEXT,
    error_text          TEXT,
    notified_at         TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_error_notifications_notified_at
    ON error_notifications(notified_at DESC);

CREATE TABLE IF NOT EXISTS daily_stats (
    date                DATE PRIMARY KEY,
    loaded              INTEGER DEFAULT 0,
    sent                INTEGER DEFAULT 0,
    errors              INTEGER DEFAULT 0
);
"""


# ---------------------------------------------------------------------------
# Схема системной БД
# ---------------------------------------------------------------------------

SYSTEM_SCHEMA = """
CREATE TABLE IF NOT EXISTS system_users (
    id                  BIGSERIAL PRIMARY KEY,
    username            TEXT UNIQUE NOT NULL,
    password_hash       TEXT NOT NULL,
    telegram_contact    TEXT,
    role                TEXT DEFAULT 'user',
    db_name             TEXT UNIQUE NOT NULL,
    is_active           BOOLEAN DEFAULT TRUE,
    monthly_limit       INTEGER DEFAULT 0,
    limit_type          TEXT DEFAULT 'day_of_month',
    limit_reset_day     INTEGER DEFAULT 1,
    limit_interval_days INTEGER DEFAULT 30,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    last_login_at       TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS user_statistics (
    user_id             BIGINT PRIMARY KEY REFERENCES system_users(id) ON DELETE CASCADE,
    total_logins        BIGINT DEFAULT 0,
    total_loaded        BIGINT DEFAULT 0,
    total_sent          BIGINT DEFAULT 0,
    total_errors        BIGINT DEFAULT 0,
    monthly_sent        INTEGER DEFAULT 0,
    period_started_at   TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS login_history (
    id                  BIGSERIAL PRIMARY KEY,
    user_id             BIGINT REFERENCES system_users(id) ON DELETE CASCADE,
    ip_address          TEXT,
    user_agent          TEXT,
    logged_in_at        TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS system_settings (
    key                 TEXT PRIMARY KEY,
    value               TEXT,
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS admin_audit_log (
    id                  BIGSERIAL PRIMARY KEY,
    admin_id            BIGINT REFERENCES system_users(id),
    action              TEXT,
    target_user_id      BIGINT,
    details             JSONB,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS password_resets (
    id                  BIGSERIAL PRIMARY KEY,
    user_id             BIGINT NOT NULL REFERENCES system_users(id) ON DELETE CASCADE,
    code_hash           TEXT NOT NULL,
    expires_at          TIMESTAMPTZ NOT NULL,
    attempts            INTEGER DEFAULT 0,
    used_at             TIMESTAMPTZ,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_login_history_user
    ON login_history(user_id, logged_in_at DESC);
CREATE INDEX IF NOT EXISTS idx_admin_audit_created
    ON admin_audit_log(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_password_resets_user
    ON password_resets(user_id, created_at DESC);
"""

# Старая схема (совместимость со старыми БД, созданными до мультирежима)
LEGACY_SCHEMA = USER_SCHEMA + """
CREATE TABLE IF NOT EXISTS web_users (
    id                  BIGSERIAL PRIMARY KEY,
    username            TEXT UNIQUE NOT NULL,
    password_hash       TEXT NOT NULL,
    role                TEXT DEFAULT 'admin',
    telegram_contact    TEXT,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);
"""


# ---------------------------------------------------------------------------
# Настройки по умолчанию
# ---------------------------------------------------------------------------

USER_DEFAULT_SETTINGS = {
    "distribution_mode": "round_robin",
    "default_schedule_times": "09:00",
    "session_name": Config.DEFAULT_SESSION_NAME,
    "sources": "[]",
    "bot_running": "false",
    "rr_index": "0",
    "report_time": "23:59",
    "report_enabled": "true",
    "report_template": "",
    "low_queue_threshold": "100",
    "owner_user_id": "",
}

SYSTEM_DEFAULT_SETTINGS = {
    "telegram_api_id": str(Config.API_ID) if Config.API_ID else "",
    "telegram_api_hash": Config.API_HASH or "",
    "timezone": Config.TIMEZONE,
    "max_media_size": str(Config.MAX_MEDIA_SIZE),
    "default_monthly_limit": str(Config.DEFAULT_MONTHLY_LIMIT),
    "default_schedule_times": "09:00",
    "report_time": "23:59",
    "low_queue_threshold": "100",
}


def _apply_schema(db_name: str, schema: str) -> None:
    with database.get_conn(db_name) as conn:
        with conn.cursor() as cur:
            cur.execute(schema)


def create_system_schema() -> None:
    database.create_database(Config.SYSTEM_DB)
    _apply_schema(Config.SYSTEM_DB, SYSTEM_SCHEMA)
    log.info("Схема системной БД %s создана/проверена", Config.SYSTEM_DB)


def create_user_schema(db_name: str) -> None:
    database.create_database(db_name)
    _apply_schema(db_name, USER_SCHEMA)
    log.info("Схема персональной БД %s создана/проверена", db_name)


def create_schema() -> None:
    """Создаёт системную схему и схемы всех известных персональных БД."""
    create_system_schema()
    try:
        rows = database.fetch_all_system("SELECT db_name FROM system_users")
    except Exception:
        rows = []
    for row in rows:
        if row.get("db_name"):
            create_user_schema(row["db_name"])


# ---------------------------------------------------------------------------
# Миграции (идемпотентные)
# ---------------------------------------------------------------------------

def migrate_user_db(db_name: str) -> None:
    """Безопасные миграции данных в персональной БД."""
    statements = [
        "UPDATE channel_messages SET status = 'edit' WHERE status = 'nosend'",
        "ALTER TABLE channel_messages ADD COLUMN IF NOT EXISTS grouped_id BIGINT",
        "ALTER TABLE channel_messages ADD COLUMN IF NOT EXISTS scheduled_date DATE",
        "CREATE INDEX IF NOT EXISTS idx_grouped "
        "ON channel_messages(source_chat, grouped_id)",
        "CREATE INDEX IF NOT EXISTS idx_ready_schedule "
        "ON channel_messages(status, scheduled_date, id)",
        "CREATE INDEX IF NOT EXISTS idx_album_order "
        "ON channel_messages(source_chat, grouped_id, album_position)",
        """
        WITH ranked AS (
            SELECT id,
                   source_chat,
                   grouped_id,
                   row_number() OVER (
                       PARTITION BY source_chat, grouped_id ORDER BY message_id, id
                   ) - 1 AS pos,
                   first_value(message_id) OVER (
                       PARTITION BY source_chat, grouped_id ORDER BY message_id, id
                   ) AS parent_msg
            FROM channel_messages
            WHERE is_album = TRUE AND grouped_id IS NOT NULL
        )
        UPDATE channel_messages cm
        SET album_position = ranked.pos,
            parent_message_id = CASE
                WHEN ranked.pos = 0 THEN NULL ELSE ranked.parent_msg
            END,
            is_album = TRUE
        FROM ranked
        WHERE cm.id = ranked.id
        """,
        """
        WITH album_groups AS (
            SELECT id,
                   source_chat,
                   COALESCE(parent_message_id, message_id) AS group_key,
                   message_id
            FROM channel_messages
            WHERE is_album = TRUE
        ),
        ranked AS (
            SELECT id,
                   source_chat,
                   group_key,
                   row_number() OVER (
                       PARTITION BY source_chat, group_key ORDER BY message_id, id
                   ) - 1 AS pos,
                   first_value(message_id) OVER (
                       PARTITION BY source_chat, group_key ORDER BY message_id, id
                   ) AS parent_msg
            FROM album_groups
        )
        UPDATE channel_messages cm
        SET album_position = ranked.pos,
            parent_message_id = CASE
                WHEN ranked.pos = 0 THEN NULL ELSE ranked.parent_msg
            END
        FROM ranked
        WHERE cm.id = ranked.id
        """,
    ]
    for statement in statements:
        try:
            database.execute(statement, db_name=db_name)
        except Exception as exc:
            log.warning("Миграция пропущена в %s: %s (%s)", db_name, statement, exc)


def migrate_system_db() -> None:
    statements = [
        "ALTER TABLE system_users ADD COLUMN IF NOT EXISTS telegram_contact TEXT",
        "ALTER TABLE system_users ADD COLUMN IF NOT EXISTS role TEXT DEFAULT 'user'",
        "ALTER TABLE system_users ADD COLUMN IF NOT EXISTS is_active BOOLEAN DEFAULT TRUE",
        "ALTER TABLE system_users ADD COLUMN IF NOT EXISTS monthly_limit INTEGER DEFAULT 0",
        "ALTER TABLE system_users ADD COLUMN IF NOT EXISTS limit_type TEXT DEFAULT 'day_of_month'",
        "ALTER TABLE system_users ADD COLUMN IF NOT EXISTS limit_reset_day INTEGER DEFAULT 1",
        "ALTER TABLE system_users ADD COLUMN IF NOT EXISTS limit_interval_days INTEGER DEFAULT 30",
        "ALTER TABLE system_users ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ",
    ]
    for statement in statements:
        try:
            database.execute(statement, db_name=Config.SYSTEM_DB)
        except Exception as exc:
            log.warning("Системная миграция пропущена: %s (%s)", statement, exc)


def migrate() -> None:
    migrate_system_db()
    try:
        rows = database.fetch_all_system("SELECT db_name FROM system_users")
    except Exception:
        rows = []
    for row in rows:
        if row.get("db_name"):
            migrate_user_db(row["db_name"])
    log.info("Миграции применены")


# ---------------------------------------------------------------------------
# Настройки и первый главный администратор
# ---------------------------------------------------------------------------

def init_settings() -> None:
    for key, value in SYSTEM_DEFAULT_SETTINGS.items():
        if database.fetch_one_system(
            "SELECT 1 FROM system_settings WHERE key = %s", (key,)
        ) is None:
            database.set_system_setting(key, value)
    log.info("Системные настройки инициализированы")


def init_user_settings(db_name: str) -> None:
    """Заполняет bot_settings персональной БД значениями по умолчанию."""
    for key, value in USER_DEFAULT_SETTINGS.items():
        with database.use_db(db_name):
            if database.fetch_one(
                "SELECT 1 FROM bot_settings WHERE key = %s", (key,)
            ) is None:
                database.set_setting(key, value)


def init_main_admin() -> None:
    from app.models.user import create_user

    if database.fetch_one_system("SELECT 1 FROM system_users LIMIT 1"):
        log.info("Пользователи уже существуют, создание пропущено")
        return
    if not Config.MAIN_ADMIN_PASSWORD:
        log.warning(
            "MAIN_ADMIN_PASSWORD не задан, начальный главный администратор не создан"
        )
        return
    create_user(
        Config.MAIN_ADMIN_USERNAME,
        Config.MAIN_ADMIN_PASSWORD,
        role="main_admin",
        monthly_limit=Config.DEFAULT_MONTHLY_LIMIT,
    )
    log.info(
        "Создан первый главный администратор: %s", Config.MAIN_ADMIN_USERNAME
    )


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        create_schema()
        migrate()
        init_settings()
        init_main_admin()
    except Exception as exc:
        log.error("Ошибка инициализации БД: %s", exc)
        return 1
    log.info("Инициализация БД завершена")
    return 0


if __name__ == "__main__":
    sys.exit(main())
