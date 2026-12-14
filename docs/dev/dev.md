Техническое задание на разработку
Telegram Forwarding Bot v4.0
________________________________________
1. Общие сведения
Параметр	Значение
Название проекта	Telegram Forwarding Bot
Версия	4.0
Тип приложения	Веб-приложение (Flask + SocketIO) с интеграцией Telegram API
Язык реализации	Python 3.11+
База данных	PostgreSQL (все данные, включая медиа и сессии Telegram, хранятся в PG)
Язык интерфейса	Русский
Назначение	Автоматическая пересылка сообщений (текст + медиа) из каналов-источников в целевые каналы по индивидуальному расписанию каждого канала, с управлением через веб-интерфейс
Лицензия	MIT
________________________________________
2. Цели и задачи
Цель: создать локальное веб-приложение, которое загружает сообщения из указанных Telegram-каналов, хранит их (включая медиафайлы и сессии Telegram) в PostgreSQL, и автоматически пересылает в целевые каналы по расписанию, настроенному отдельно для каждого канала.
Задачи:
1.	Авторизация в Telegram (телефон + код + 2FA) с хранением сессии в БД, возможностью выхода и очистки данных авторизации.
2.	Загрузка сообщений (текст, фото, видео, документы, альбомы до 10 медиа) из источников.
3.	Хранение сообщений, медиафайлов и сессий в PostgreSQL, лимит 10 МБ на файл.
4.	Генерация превью (Pillow для фото, заглушка для видео, иконки для документов).
5.	Отправка сообщений в целевые каналы по индивидуальному расписанию каждого канала.
6.	Веб-интерфейс с авторизацией: дашборд, настройки, авторизация Telegram, редактор БД, управление администраторами.
7.	REST API для CRUD-операций, экспорт/импорт данных.
8.	Логирование с суточной ротацией (хранение 10 дней).
9.	Уведомления администратору при ошибках, учёт flood-wait.
10.	Docker-контейнеризация (app + postgres) с docker-compose и volume.
11.	Скрипт install.sh для интерактивной установки: вопросы → генерация .env → запуск контейнеров.
________________________________________
3. Функциональные требования
3.1. Авторизация в Telegram (FR-1)
•	Форма ввода номера телефона.
•	Отправка кода подтверждения через Telegram.
•	Обработка 2FA-пароля (если включён).
•	Сессия Telegram хранится в БД (таблица telegram_sessions, поле session_data типа BYTEA — сериализованная строка сессии Telethon).
•	Кнопка «Выход» — выполняет:
o	client.log_out() в Telegram (завершение сессии на стороне Telegram).
o	Удаление записи из telegram_sessions.
o	Очистка связанных данных авторизации (флаги, временные коды).
o	Перенаправление на страницу /auth.
•	Кнопка «Очистить данные авторизации» — удаляет все записи telegram_sessions, сбрасывает состояние авторизации. Используется при смене аккаунта.
•	Проверка статуса авторизации (эндпоинт + индикация в UI): активна ли сессия, какой телефон привязан.
•	Возможность повторной авторизации / смены аккаунта.
Схема таблицы telegram_sessions:
sql
CREATE TABLE telegram_sessions (
    id              BIGSERIAL PRIMARY KEY,
    session_name    TEXT NOT NULL UNIQUE,
    phone           TEXT,
    session_data    BYTEA NOT NULL,        -- сериализованная сессия Telethon
    is_active       BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);
API:
Метод	URL	Назначение
POST	/api/auth/send-code	Отправка кода на телефон
POST	/api/auth/verify-code	Проверка кода
POST	/api/auth/verify-2fa	Проверка 2FA-пароля
GET	/api/auth/status	Статус авторизации
POST	/api/auth/logout	Выход (log_out + удаление сессии)
POST	/api/auth/clear	Очистка всех данных авторизации
3.2. Загрузка сообщений (FR-2)
•	Указание источника (username или ID канала) в настройках.
•	Подключение к Telegram через Telethon (сессия из БД).
•	Получение всей истории сообщений источника (без ограничения по количеству).
•	Поддержка типов: текст, фото, видео, документ, альбом (медиагруппа до 10 файлов).
•	Дедупликация: уникальный индекс (source_chat, message_id) — повторная загрузка пропускается.
•	Медиа в БД: скачивание в media_data BYTEA, лимит 10 МБ на файл. При превышении — сообщение помечается status='error', администратору отправляется уведомление.
•	Превью:
o	Фото — Pillow, уменьшение до 300 px по большей стороне, JPEG quality=85, в thumbnail_data BYTEA.
o	Видео — статичная PNG-заглушка (иконка «play»), в thumbnail_data BYTEA.
o	Документы — иконка по типу файла из static/images/file-icons/ (в БД не хранится).
•	Для альбомов — родительская запись + дочерние (parent_message_id, album_position).
3.3. Отправка сообщений (FR-3)
•	Индивидуальное расписание для каждого целевого канала. Хранится в target_channels.schedule_times (например, "09:00,12:00,18:00,21:00").
•	Планировщик APScheduler (AsyncIOScheduler) регистрирует отдельную cron-задачу для каждого активного канала. job_id = f"channel_{channel_id}".
•	Часовой пояс берётся из .env (TIMEZONE, например Europe/Moscow), используется zoneinfo.
•	При добавлении/изменении/удалении канала — перерегистрация задачи (reload_channel_schedule).
•	Выбор сообщений для отправки: status='loaded', сортировка по message_date.
•	Отправка альбомов: целиком, одним вызовом client.send_file(..., album=True).
•	Flood-wait: при FloodWaitError — пропуск текущей отправки, сообщение помечается status='error', администратору отправляется уведомление, в UI отображается обратный отсчёт «Осталось: N сек» через SocketIO.
•	После успешной отправки — status='sent', запись в sent_messages.
•	Логирование каждой отправки.
3.4. Веб-интерфейс (FR-4)
Авторизация веб-интерфейса:
•	Flask-Login + Flask-Bcrypt.
•	Страница /login, обработчик /logout.
•	Все страницы и API защищены @login_required (кроме /login).
•	Несколько администраторов (web_users), управление через CLI-скрипт scripts/manage_users.py (создание, список, удаление, смена пароля). Начальный администратор создаётся через install.sh / init_db.py (логин/пароль из .env, не хардкодить).
Страница «Главная» (/):
•	Карточки статистики: загружено / отправлено / не отправлено / ошибок.
•	Размер БД (PG), количество медиа-записей.
•	Кнопки «Старт» / «Стоп».
•	Индикатор статуса сессии Telegram (телефон, активность).
•	Блок «Ограничения Telegram»: активные flood-wait с обратным отсчётом.
•	Лента последних отправленных сообщений.
•	Обновление в реальном времени через SocketIO.
Страница «Настройки» (/settings):
•	Поля api_id, api_hash.
•	Управление источниками (добавление/удаление).
•	Управление целевыми каналами:
o	Добавление/удаление.
o	Вкл/выкл (is_active).
o	Индивидуальное расписание (schedule_times).
o	Режим распределения (round_robin / random).
o	Проверка прав при добавлении: бот должен быть админом и иметь право публикации. Если прав нет — канал не добавляется (или добавляется с is_active=0 и предупреждением).
•	Сохранение через POST /api/settings.
Страница «Авторизация Telegram» (/auth):
•	Пошаговый визард: телефон → код → 2FA.
•	Статус текущей сессии (телефон, дата создания).
•	Кнопка «Выход» — log_out + удаление сессии из БД.
•	Кнопка «Очистить данные авторизации» — удаление всех сессий.
Страница «Редактор БД» (/db-editor):
•	Таблица сообщений с пагинацией.
•	Фильтры: источник, статус, тип медиа.
•	Поиск по тексту.
•	Добавление / редактирование / удаление (одиночное и групповое).
•	Предпросмотр медиа: маленькое превью в таблице, клик — модалка с оригиналом.
•	Кликабельные карточки статистики.
•	Кнопки «Экспорт» и «Импорт» (формат — см. FR-8), с подтверждением при импорте.
Страница «Пользователи» (/users) — опционально:
•	Список администраторов, создание, удаление, смена пароля.
•	Доступна только авторизованным администраторам.
3.5. API (FR-5)
Все эндпоинты защищены @login_required, возвращают JSON.
Метод	URL	Назначение
GET	/api/status	Статус бота (запущен/остановлен)
GET	/api/statistics	Общая статистика
GET/POST	/api/settings	Чтение/запись настроек
GET	/api/telegram/limits	Активные flood-wait
GET	/api/auth/status	Статус авторизации Telegram
POST	/api/auth/send-code	Отправка кода
POST	/api/auth/verify-code	Проверка кода
POST	/api/auth/verify-2fa	Проверка 2FA
POST	/api/auth/logout	Выход (log_out + удаление сессии)
POST	/api/auth/clear	Очистка всех данных авторизации
GET	/api/db/sources	Список источников
GET	/api/db/records?page=N&per_page=M	Сообщения с пагинацией
GET	/api/db/record/<id>	Одно сообщение
GET	/api/db/stats	Статистика БД (включая размер)
POST	/api/db/search	Поиск
POST	/api/db/update-record	Обновление
POST	/api/db/save-record	Создание
POST	/api/db/delete-records	Удаление (одиночное/групповое)
POST	/api/db/add-media	Добавление медиа к записи
POST	/api/db/upload-temp-media	Временная загрузка (лимит 10 МБ)
GET	/api/db/export	Экспорт данных
POST	/api/db/import	Импорт данных (с бэкапом перед заменой)
GET	/media/<record_id>	Оригинал медиа из BYTEA
GET	/media/<record_id>/thumb	Превью из BYTEA
GET	/media/<record_id>/info	Метаданные медиа
Обработка ошибок: стандартные HTTP-коды (400/401/403/404/413/500). Формат ошибок — {"error": "...", "details": "..."}.
3.6. База данных (FR-6) — PostgreSQL
Схема:
sql
-- Сообщения (с медиа в BYTEA)
CREATE TABLE channel_messages (
    id                  BIGSERIAL PRIMARY KEY,
    message_id          BIGINT NOT NULL,
    source_chat         TEXT NOT NULL,
    message_date        TIMESTAMPTZ,
    caption             TEXT,
    has_media           BOOLEAN DEFAULT FALSE,
    media_type          TEXT,              -- photo/video/album/text/document
    media_data          BYTEA,             -- ≤ 10 МБ
    media_size          INTEGER,
    media_mime          TEXT,
    thumbnail_data      BYTEA,             -- превью
    thumbnail_mime      TEXT,
    status              TEXT DEFAULT 'loaded',  -- loaded/sent/error
    is_album            BOOLEAN DEFAULT FALSE,
    parent_message_id   BIGINT,
    album_position      INTEGER,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

CREATE UNIQUE INDEX idx_unique_msg ON channel_messages(source_chat, message_id);
CREATE INDEX idx_status ON channel_messages(status);
CREATE INDEX idx_parent ON channel_messages(parent_message_id);
CREATE INDEX idx_date ON channel_messages(message_date);
CREATE INDEX idx_caption_search ON channel_messages USING gin (to_tsvector('russian', coalesce(caption, '')));

-- Целевые каналы (с индивидуальным расписанием)
CREATE TABLE target_channels (
    id                  BIGSERIAL PRIMARY KEY,
    channel_username    TEXT NOT NULL UNIQUE,
    is_active           BOOLEAN DEFAULT TRUE,
    distribution_mode   TEXT DEFAULT 'round_robin',  -- round_robin/random
    schedule_times      TEXT,              -- "09:00,12:00,18:00"
    can_post            BOOLEAN DEFAULT TRUE,  -- результат проверки прав
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Настройки (key-value)
CREATE TABLE bot_settings (
    key                 TEXT PRIMARY KEY,
    value               TEXT,
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Логи
CREATE TABLE bot_logs (
    id                  BIGSERIAL PRIMARY KEY,
    level               TEXT,
    message             TEXT,
    context             JSONB,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Отправленные сообщения
CREATE TABLE sent_messages (
    id                  BIGSERIAL PRIMARY KEY,
    message_record_id   BIGINT NOT NULL REFERENCES channel_messages(id) ON DELETE CASCADE,
    target_channel      TEXT NOT NULL,
    sent_at             TIMESTAMPTZ DEFAULT NOW(),
    status              TEXT DEFAULT 'success',  -- success/error
    error_text          TEXT
);

-- Сессии Telegram (в БД)
CREATE TABLE telegram_sessions (
    id                  BIGSERIAL PRIMARY KEY,
    session_name        TEXT NOT NULL UNIQUE,
    phone               TEXT,
    session_data        BYTEA NOT NULL,    -- сериализованная сессия Telethon
    is_active           BOOLEAN DEFAULT TRUE,
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Веб-пользователи
CREATE TABLE web_users (
    id                  BIGSERIAL PRIMARY KEY,
    username            TEXT UNIQUE NOT NULL,
    password_hash       TEXT NOT NULL,
    role                TEXT DEFAULT 'admin',
    created_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Уведомления об ошибках
CREATE TABLE error_notifications (
    id                  BIGSERIAL PRIMARY KEY,
    message_record_id   BIGINT,
    target_channel      TEXT,
    error_type          TEXT,
    error_text          TEXT,
    notified_at         TIMESTAMPTZ DEFAULT NOW()
);

-- Суточная статистика
CREATE TABLE daily_stats (
    date                DATE PRIMARY KEY,
    loaded              INTEGER DEFAULT 0,
    sent                INTEGER DEFAULT 0,
    errors              INTEGER DEFAULT 0
);
Начальные настройки (init_db.py):
•	distribution_mode: round_robin
•	default_schedule_times: "09:00"
•	session_name: forwarder
Особенности PG:
•	Использовать psycopg2 (или psycopg v3) для синхронных операций и asyncpg для асинхронных (в связке с Telethon/APScheduler).
•	Пул соединений: psycopg2.pool.ThreadedConnectionPool (или asyncpg.Pool).
•	Полнотекстовый поиск — через to_tsvector/to_tsquery (GIN-индекс).
3.7. Логирование (FR-7)
•	Уровни: INFO, WARNING, ERROR, DEBUG.
•	TimedRotatingFileHandler с when='midnight', interval=1, backupCount=10 (хранение 10 дней).
•	Файлы: logs/app.log, logs/bot.log, logs/errors.log.
•	Дублирование критичных событий в bot_logs (PG).
•	Логирование: загрузка, отправка, ошибки Telegram API, flood-wait, действия пользователя, смена статуса бота, импорт/экспорт, авторизация/выход.
3.8. Экспорт/импорт данных (FR-8)
•	GET /api/db/export — выгрузка данных из PG в файл (формат — JSON-дамп таблиц, медиа в base64, или SQL-дамп pg_dump). Формат уточняется на этапе разработки; рекомендуется SQL-дамп через pg_dump (проще и надёжнее для BYTEA).
•	POST /api/db/import — принимает дамп, делает автоматический бэкап текущей БД (pg_dump в backups/), затем восстанавливает. При несовпадении схемы — импорт отклоняется.
•	В UI — кнопки с подтверждением.
3.9. Обслуживание (FR-9)
•	scripts/backup_db.py — датированные pg_dump-копии в backups/, очистка старых (по настройке, по умолчанию — 30 дней). Предупреждение в лог, если БД > 2 ГБ.
•	scripts/cleanup.py — удаление временных файлов, кэша. Логи не трогает (ротация автоматическая).
•	scripts/manage_users.py — CRUD веб-администраторов.
•	init_db.py — создание таблиц, индексов, дефолтных настроек, начального администратора (из .env).
3.10. Установка (install.sh) (FR-10)
Интерактивный bash-скрипт, который:
1.	Проверяет наличие docker и docker compose.
2.	Задаёт вопросы:
o	API_ID, API_HASH (Telegram).
o	ADMIN_CHAT_ID (Telegram ID администратора для уведомлений).
o	TIMEZONE (по умолчанию Europe/Moscow).
o	Данные PostgreSQL: POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB (или генерирует пароль автоматически).
o	Начальный веб-администратор: INIT_ADMIN_USERNAME, INIT_ADMIN_PASSWORD.
o	SECRET_KEY (генерируется автоматически, если не задан).
3.	Генерирует .env (на основе .env.example, подставляет ответы).
4.	Запускает docker compose up -d --build.
5.	Дожидается готовности PG (healthcheck).
6.	Запускает init_db.py внутри контейнера app.
7.	Выводит URL для доступа (http://localhost:8000) и логин/пароль администратора.
Требования к install.sh:
•	Идемпотентность (повторный запуск не ломает существующий .env, спрашивает подтверждение на перезапись).
•	Валидация ввода (непустые значения, корректный TIMEZONE).
•	Цветной вывод, понятные сообщения об ошибках.
•	set -euo pipefail.
________________________________________
4. Нефункциональные требования
Категория	Требование
Производительность	Пагинация; асинхронная работа с Telegram (Telethon); пул соединений PG; потоковая отдача медиа через io.BytesIO; GIN-индекс для поиска
Надёжность	Обработка ошибок Telegram API (FloodWait → пропуск + уведомление); сохранение состояния бота; транзакции PG; healthcheck контейнеров
Безопасность	api_id/api_hash/PG-пароли в .env; .gitignore для .env; хеширование паролей (bcrypt); @login_required на всех маршрутах; рекомендация HTTPS в продакшене; сессии Telegram — в БД, доступ только через приложение
Совместимость	Python 3.11+, Windows/Linux, Docker
Расширяемость	Модульная структура (models/, api/, bot/, scheduler, notifications)
UX	Адаптивный интерфейс, real-time обновления через SocketIO, русский язык
Ограничения	Лимит медиа — 10 МБ на файл (проверка на загрузке и в API); MAX_CONTENT_LENGTH во Flask
________________________________________
5. Структура проекта
text
C:\Script\New\4.0\
│
├── app_flask.py                 # Точка входа (Flask + SocketIO)
├── init_db.py                   # Инициализация БД (PG)
├── requirements.txt
├── run.py                       # Альтернативный запуск
├── install.sh                   # Интерактивная установка
├── Dockerfile
├── docker-compose.yml
├── .dockerignore
├── .env.example
├── .gitignore
│
├── app/
│   ├── __init__.py
│   ├── config.py                # Конфигурация (PG, TIMEZONE, MAX_MEDIA_SIZE, ...)
│   ├── database.py              # Работа с PG, пул соединений, BYTEA-хелперы, backup/restore
│   ├── scheduler.py             # APScheduler, регистрация задач по каналам
│   ├── notifications.py         # notify_admin()
│   ├── telegram_session.py      # Сериализация/десериализация сессии Telethon в BYTEA
│   │
│   ├── models/
│   │   ├── __init__.py
│   │   └── user.py              # Модель веб-пользователя
│   │
│   ├── bot/
│   │   ├── __init__.py
│   │   ├── loader.py            # Загрузка, дедуп, BYTEA-медиа, превью
│   │   └── sender.py            # Отправка, альбомы, flood-wait skip
│   │
│   └── api/
│       ├── __init__.py
│       ├── routes.py            # Основные маршруты + @login_required
│       ├── channels.py          # Управление каналами, проверка прав
│       ├── auth.py              # Авторизация Telegram (вход/выход/очистка)
│       ├── auth_web.py          # Логин/логаут веб-интерфейса
│       └── bot_control.py       # Управление ботом
│
├── templates/
│   ├── index.html
│   ├── settings.html
│   ├── auth.html
│   ├── db_editor.html
│   ├── login.html
│   ├── users.html               # Опционально
│   └── error.html
│
├── static/
│   ├── css/
│   │   ├── style.css
│   │   └── db_editor.css
│   ├── js/
│   │   ├── app.js
│   │   └── db_editor.js
│   └── images/
│       └── file-icons/
│
├── forwarding_db/
│   └── backups/                 # pg_dump-копии
│
├── scripts/
│   ├── create_dirs.py
│   ├── setup_db.py
│   ├── backup_db.py
│   ├── cleanup.py
│   └── manage_users.py
│
└── logs/
    ├── app.log
    ├── bot.log
    └── errors.log
Примечание: файлы сессий Telegram на диске больше не используются — сессии хранятся в PG (telegram_sessions.session_data BYTEA).
________________________________________
6. Зависимости
requirements.txt:
text
Flask==2.3.3
Flask-SocketIO==5.3.4
python-socketio==5.9.0
Flask-Login==0.6.3
Flask-Bcrypt==1.0.1
APScheduler==3.10.4
telethon==1.34.0
aiofiles==23.2.1
Pillow==10.0.0
requests==2.31.0
psycopg2-binary==2.9.9
asyncpg==0.29.0
SQLAlchemy==2.0.23
Flask-SQLAlchemy==3.1.1
Flask-Migrate==4.0.5
python-dotenv==1.0.0
python-telegram-bot исключён — весь Telegram-функционал через Telethon.
ffmpeg не используется — для видео статичная заглушка.
psycopg2-binary — синхронные операции; asyncpg — асинхронные (Telethon/APScheduler). SQLAlchemy + Flask-Migrate — для ORM и миграций.
________________________________________
7. Конфигурация (.env.example)
env
# Telegram
API_ID=12345678
API_HASH=your_api_hash
ADMIN_CHAT_ID=123456789
ADMIN_NOTIFY_ENABLED=true

# PostgreSQL
POSTGRES_HOST=db
POSTGRES_PORT=5432
POSTGRES_USER=forwarder
POSTGRES_PASSWORD=change_me
POSTGRES_DB=forwarding_db

# Приложение
TIMEZONE=Europe/Moscow
SECRET_KEY=change_me_in_production
MAX_MEDIA_SIZE=10485760

# Начальный веб-администратор (для init_db.py)
INIT_ADMIN_USERNAME=admin
INIT_ADMIN_PASSWORD=change_me
________________________________________
8. Docker
Dockerfile:
dockerfile
FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    postgresql-client \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "app_flask.py"]
postgresql-client нужен для pg_dump/pg_restore (бэкапы и экспорт/импорт).
docker-compose.yml:
yaml
services:
  db:
    image: postgres:16-alpine
    env_file: .env
    environment:
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      POSTGRES_DB: ${POSTGRES_DB}
    volumes:
      - pg_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
      interval: 5s
      timeout: 5s
      retries: 10
    restart: unless-stopped

  app:
    build: .
    ports:
      - "8000:8000"
    env_file: .env
    depends_on:
      db:
        condition: service_healthy
    volumes:
      - ./logs:/app/logs
      - ./forwarding_db/backups:/app/forwarding_db/backups
    restart: unless-stopped

volumes:
  pg_data:
docker-compose обеспечивает: автозапуск, сохранение данных PG на volume pg_data, логов и бэкапов — на bind-mount.
________________________________________
9. Скрипт install.sh
Назначение: интерактивная установка «под ключ».
Алгоритм:
1.	set -euo pipefail.
2.	Проверка docker и docker compose (версии).
3.	Если .env существует — спросить, перезаписать ли.
4.	Задать вопросы (с валидацией):
o	API_ID (число), API_HASH (строка).
o	ADMIN_CHAT_ID (число).
o	TIMEZONE (по умолчанию Europe/Moscow).
o	POSTGRES_USER (по умолчанию forwarder), POSTGRES_PASSWORD (сгенерировать или ввести), POSTGRES_DB (по умолчанию forwarding_db).
o	INIT_ADMIN_USERNAME (по умолчанию admin), INIT_ADMIN_PASSWORD (сгенерировать или ввести).
o	SECRET_KEY — сгенерировать автоматически (openssl rand -hex 32).
5.	Сгенерировать .env.
6.	docker compose up -d --build.
7.	Дождаться healthy для db (цикл с docker inspect).
8.	docker compose exec app python init_db.py.
9.	Вывести итог: URL, логин/пароль администратора, команды для логов.
Требования: идемпотентность, цветной вывод, понятные ошибки, --non-interactive (опционально, для CI).
________________________________________
10. Этапы разработки
1.	Каркас: структура проекта, config.py, database.py (PG, пул), init_db.py, запуск Flask, Docker (app + db).
2.	install.sh: интерактивная установка, генерация .env, запуск контейнеров.
3.	Веб-авторизация: login.html, auth_web.py, web_users, manage_users.py.
4.	Авторизация Telegram: auth.html, auth.py, telegram_session.py (сериализация в BYTEA), кнопки «Выход» и «Очистить».
5.	Загрузка: loader.py, дедуп, BYTEA-медиа (лимит 10 МБ), превью, альбомы.
6.	Отправка: sender.py, scheduler.py (per-channel cron), Round Robin/Random, альбомы, flood-wait skip, notify_admin.
7.	Веб-интерфейс: дашборд, настройки, SocketIO, блок flood-wait.
8.	Редактор БД: API CRUD, экспорт/импорт (pg_dump/pg_restore), превью.
9.	Обслуживание: backup_db.py, cleanup.py, логирование (TimedRotatingFileHandler).
10.	Тестирование и документация.
________________________________________
11. Критерии приёмки
•	install.sh задаёт вопросы, создаёт .env, запускает контейнеры, инициализирует БД, выводит URL и учётные данные.
•	Авторизация в Telegram проходит, сессия сохраняется в PG (BYTEA), переиспользуется после перезапуска.
•	Кнопка «Выход» выполняет log_out и удаляет сессию из БД; кнопка «Очистить данные авторизации» удаляет все сессии.
•	Веб-интерфейс защищён логином/паролем; поддерживается несколько администраторов.
•	Загрузка сообщений сохраняет текст и медиа в BYTEA (≤ 10 МБ); альбомы обрабатываются корректно; дубли не создаются.
•	Превью генерируются для фото (Pillow), видео (заглушка), документов (иконка).
•	Отправка работает по индивидуальному расписанию каждого канала, в обоих режимах распределения, альбомы — целиком.
•	При FloodWait — отправка пропускается, администратор уведомлён, в UI отображается обратный отсчёт.
•	При добавлении канала проверяются права бота.
•	Экспорт/импорт (через pg_dump/pg_restore) работают, при импорте создаётся бэкап.
•	Логи ротируются ежедневно, хранятся 10 дней.
•	Docker-контейнеры (app + db) запускаются через docker-compose, данные PG сохраняются на volume.
•	Все эндпоинты API возвращают корректный JSON, ошибки — стандартные HTTP-коды.
________________________________________
12. Безопасность
•	api_id, api_hash, SECRET_KEY, пароли PG — только в .env, не в репозитории.
•	.gitignore:
text
.env
logs/*.log*
forwarding_db/backups/*
__pycache__/
•	Пароли веб-администраторов — bcrypt.
•	Все маршруты (кроме /login) — @login_required.
•	Сессии Telegram — в PG, доступ только через приложение (без файлов на диске).
•	Рекомендация HTTPS в продакшене (reverse-proxy nginx).
•	Ограничение доступа к веб-интерфейсу (локальная сеть / VPN) — на усмотрение администратора.
•	Пароль PG — генерируется случайно в install.sh, если не задан вручную.
________________________________________
13. Ограничения и известные компромиссы
•	Медиа в PG: BYTEA-поля могут раздувать БД. В backup_db.py и UI — предупреждение при превышении 2 ГБ. Рекомендуется периодически архивировать и чистить старые сообщения. TOAST в PG автоматически сжимает крупные BYTEA.
•	Лимит 10 МБ: применяется при загрузке из Telegram и при ручной загрузке через редактор БД. Файлы больше лимита не сохраняются, администратор уведомляется.
•	Превью видео: статичная заглушка (без ffmpeg). При необходимости реальных кадров — отдельная итерация с добавлением ffmpeg в Docker-образ.
•	Отдача BYTEA: через io.BytesIO (файл в памяти). При лимите 10 МБ и админском интерфейсе — приемлемо. При высокой нагрузке — оптимизация через asyncpg + потоковая отдача.
•	Сессия Telegram в BYTEA: сериализуется через StringSession.save() в строку, кодируется в UTF-8, сохраняется в BYTEA. При загрузке — StringSession(session_data.decode('utf-8')). Это надёжнее, чем SQLiteSession, и не требует файлов на диске.
________________________________________
Версия: 4.0 (финальная, PG)
Дата: декабрь 2026
Лицензия: MIT

