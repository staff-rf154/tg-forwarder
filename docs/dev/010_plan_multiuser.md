# План 010 — Мультипользовательский режим (доработка)

- Дата: 2026-12-13
- Задание: `docs/dev/010_task_multiuser.md`
- Источник требований: `docs/dev/dev1.md`

## Цель

Перевести приложение из одной БД `forwarding_db` в мультипользовательский
режим: системная БД `forwarding_system` + персональная БД на каждого
пользователя, роли `main_admin`/`user`, изоляция данных, лимиты, статистика,
аудит, админ-UI и идемпотентная миграция существующей БД без потери данных.
Существующий функционал должен продолжить работать в контексте текущего
пользователя без регрессий.

## Ключевое архитектурное решение

Чтобы не переписывать ~113 вызовов `database.fetch_*/execute` во всех
модулях, слой БД делается **context-aware** (раздел 4 ТЗ прямо допускает
такой вариант):

- В `app/database.py` вводится контекст текущей БД (thread-local +
  context-manager) и пул соединений **на каждую БД** (`dict` под локом).
- `fetch_all/fetch_one/fetch_val/execute/insert_returning_id/get_conn`
  работают с БД из контекста. Для системных запросов — отдельные
  `*_system`-хелперы, не зависящие от контекста.
- Flask: `before_request` выставляет БД текущего пользователя
  (`current_user.db_name`), `teardown_request` сбрасывает контекст.
  До логина (страница входа) контекст = `forwarding_system`.
- Фоновые задачи (scheduler/sender/loader/reports) выполняются внутри
  `with database.use_db(db_name):` для конкретного пользователя.
- Telegram-клиент кэшируется по пользователю (у каждого своя сессия в его БД).

Это минимизирует изменения в маршрутах и сохраняет совместимость.

## Этапы и чек-лист

### 0. Подготовка (до кода)
- [x] Снять полный `pg_dump` живой `forwarding_db` (вне процедуры миграции,
      как страховка).
- [x] Зафиксировать текущее состояние: 1 `web_user`, 6663 `for_sending`,
      4 `edit`, 1 telegram-сессия, 1 канал.
- [x] Подтвердить у пользователя выполнение (см. статус в task-файле).

### 1. Конфигурация и слой БД
- [x] `app/config.py`: `SYSTEM_DB`, `MAIN_ADMIN_USERNAME`,
      `MAIN_ADMIN_PASSWORD`, `DEFAULT_MONTHLY_LIMIT`; `db_kwargs(dbname=None)`.
- [x] `app/database.py`:
  - [x] пулы по БД (`_pools: dict[str, ThreadedConnectionPool]`),
    `get_pool(db_name=None)`, `close_pool(db_name=None)`.
  - [x] контекст: `set_current_db/get_current_db/reset_current_db`,
        context-manager `use_db(db_name)`.
  - [x] `get_user_db(user_id, role, target_user_id=None)`,
        `get_current_user_db()`, `fetch_db_name(user_id)`.
  - [x] системные хелперы: `get_system_connection()`,
        `fetch_all_system/fetch_one_system/execute_system/...`.
  - [x] `create_user_database(user_id)` (схема персональной БД),
        `drop_user_database(user_id)`.
  - [x] `increment_user_stat`, `register_login`, `get_user_full_stats`,
        `get_db_stats` (локальная + агрегаты для `main_admin`).
  - [x] адаптировать `backup_database`/`restore_database` под произвольную БД.
- [x] `app/__init__.py`: `before_request`/`teardown_request` для контекста БД;
      для неавторизованных — системная БД.

### 2. Системная схема, модели, статистика, лимиты, аудит
- [x] `init_db.py`: схема `forwarding_system` (`system_users`,
      `user_statistics`, `login_history`, `system_settings`,
      `admin_audit_log`); идемпотентность; дефолтные `system_settings`.
- [x] `app/models/user.py`: перейти на `system_users` (через системный пул),
      добавить `role, db_name, is_active, monthly_limit, limit_type,
      limit_reset_day, limit_interval_days`; `check_password`,
      `find_by_username`, `get`; CRUD `create_user`, `delete_user`,
      `list_users`, `set_password`, `set_contact`, `set_limit`, `toggle_user`.
- [x] `app/models/statistics.py`: работа с `user_statistics`
      (`increment`, `get`, `reset_period`, `register_login`).
- [x] `app/limits.py`: `next_reset_date`, `check_and_reset_limit`,
      `check_limit_before_send`, `reset_limit_manually`.
- [x] `app/audit.py`: `log_admin_action`, `export_audit(format)` (CSV/JSON).

### 3. Авторизация и изоляция
- [x] `app/api/auth_web.py`: вход по `system_users`, вызов `register_login()`,
      определение роли и БД; `next_url`.
- [x] `app/api/routes.py`: `/api/users` только для `main_admin` (иначе 403),
      управление переносится в `/api/admin/users`; профиль — `system_users`.
- [x] Гарантия изоляции: имя БД берётся только из `system_users` по
      `current_user.id`; `user` не может передать чужой `user_id`.

### 4. Бот, планировщик, отчёты (per-user)
- [x] `app/telegram_session.py`: кэш клиентов по пользователю, загрузка/
      сохранение сессии в текущей БД пользователя.
- [x] `app/bot/sender.py`: `send_to_channel(user_id, channel_id)`;
      `check_limit_before_send` до отправки; при исчерпании — баннер-событие
      SocketIO + уведомление в Telegram + запись в `bot_logs`;
      `increment_user_stat` при отправке/ошибке.
- [x] `app/bot/loader.py`: загрузка в контексте пользователя;
      `increment_user_stat(user_id,'total_loaded', n)`.
- [x] `app/reports.py`: отчёт по персональной БД; получатель —
      `system_users.telegram_contact`; low-queue per-user.
- [x] `app/scheduler.py`: задачи каналов **по каждому пользователю**
      (`channel_<uid>_<cid>`), ежедневный сброс лимитов (00:05),
      ежедневный отчёт per-user, low-queue per-user; перерегистрация.

### 5. Админ-API и UI
- [x] `app/api/admin.py` (+ регистрация в `app/api/__init__.py`),
      декоратор `main_admin_required`:
      `GET/POST /api/admin/users`, `DELETE /api/admin/users/<id>`,
      `POST /api/admin/users/<id>/limit`, `POST .../reset-limit`,
      `GET .../stats`, `GET .../db`, `POST .../db/edit`, `POST .../toggle`,
      `GET /api/admin/audit`, `GET /api/admin/audit/export?format=csv|json`,
      `GET/POST /api/admin/settings`.
- [x] Удаление пользователя — с бэкапом его БД (бэкапы бессрочно).
- [x] `templates/base.html`: меню по роли (Администрирование / Системные
      настройки / Аудит только для `main_admin`).
- [x] Шаблоны: `templates/admin/users.html`, `user_detail.html`,
      `user_db.html`, `audit.html`, `system_settings.html`.
- [x] Дашборд `user`: «Отправлено X / Y», дата сброса, баннер при исчерпании.
- [x] `user_db` / правка БД пользователя: caption, статус, удаление,
      добавление медиа, замена текста; просмотр сессии без выхода/очистки;
      все изменения — в `admin_audit_log`; уведомление пользователю — нет.

### 6. Установка, скрипты, миграция
- [x] `scripts/migrate_to_multiuser.py`: бэкап, создание `forwarding_system`,
      перенос `web_users → system_users` (первый — `main_admin`), создание
      персональных БД, перенос данных в БД главного админа, заполнение
      статистики, перенос общих настроек в `system_settings`,
      `forwarding_db → forwarding_db_legacy`, запись в `admin_audit_log`;
      идемпотентность, лог в `logs/migration.log`, остановка при ошибке.
- [x] `scripts/manage_users.py`: работа с `system_users`.
- [x] `scripts/backup_db.py`: системная БД + все персональные БД.
- [x] `install.sh`: вопросы `MAIN_ADMIN_USERNAME/PASSWORD`,
      `DEFAULT_MONTHLY_LIMIT`, `SYSTEM_DB`; создание первого `main_admin`
      и его БД; в режиме обновления — предложение запустить миграцию.
- [x] `.env.example`: `SYSTEM_DB`, `MAIN_ADMIN_USERNAME`,
      `MAIN_ADMIN_PASSWORD`, `DEFAULT_MONTHLY_LIMIT`.

### 7. Тесты, проверка, фиксация
- [x] Новые тесты: `tests/test_multiuser_isolation.py`, `test_limits.py`,
      `test_roles.py`, `test_migration.py`.
- [x] Прогон существующих тестов (49 на хосте / 37 в контейнере) —
      без регрессий.
- [x] `py_compile` всех модулей.
- [x] `docs/dev/010_tests_multiuser.md`, обновление `docs/dev/readme.md`,
      `docs/dev/010_result_multiuser.md`.

## Критерии готовности

- Все пункты раздела 14 ТЗ `docs/dev/dev1.md` выполнены.
- Миграция сохраняет данные, `forwarding_db` остаётся как `_legacy`.
- Изоляция БД, роли, лимиты (оба типа + ручной сброс), статистика и аудит
  работают; экспорт аудита в CSV и JSON.
- Существующий функционал без регрессий, тесты проходят.
- Зафиксированы tests/readme/result.

## Риски и порядок выполнения

- В окружении живая БД с 6663 сообщениями и Telegram-сессией; миграция
  меняет имена БД — обязателен бэкап и подтверждение пользователя.
- Изменение слоя БД затрагивает все модули — выполнять по этапам с
  промежуточной проверкой `py_compile` и тестов после каждого этапа.
- Telegram-клиент на пользователя: аккуратно с блокировками asyncio-потока.
