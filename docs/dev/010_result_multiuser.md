# Результат задания 010 — мультипользовательский режим

- Дата: 2026-12-14
- Задание: `docs/dev/010_task_multiuser.md`
- План: `docs/dev/010_plan_multiuser.md`
- Тесты: `docs/dev/010_tests_multiuser.md`
- Статус: **выполнено**

## Что сделано

### Слой БД и модели
- Контекст текущей БД переведён на `contextvars` (безопасно для asyncio-задач),
  пулы соединений на каждую БД, системные хелперы, `use_db`, `fetch_db_name`,
  `fetch_user_id_by_db`, `list_user_dbs`, `create_user_database`,
  `drop_user_database`, статистика пользователей.
- `app/models/user.py` — `system_users`, роли, лимиты, CRUD, удаление с бэкапом;
  исправлен конфликт `is_active` с `UserMixin`.
- Вход/выход логируются в персональный `bot_logs`, неудачные попытки —
  в `admin_audit_log` (`login_failed`).
- `app/models/statistics.py`, `app/limits.py`, `app/audit.py`.

### Системная и персональные БД
- `init_db.py` создаёт `forwarding_system` и персональные БД, дефолтные
  настройки, первого `main_admin`, идемпотентные миграции.
- Персональная схема без `web_users`; общие настройки — в `system_settings`.

### Роли и изоляция
- `main_admin_required`, `/api/admin/*`; `/api/users` для `user` — 403.
- `before_request` выбирает БД по `current_user.db_name`; пользователь
  не может указать чужую БД.

### Бот, планировщик, отчёты
- `sender.py`: проверка лимита перед отправкой, статистика, баннер
  SocketIO, уведомление в Telegram, per-user контекст, ручная публикация.
- `loader.py`: per-user загрузка и статистика.
- `telegram_session.py`: клиент и сессия на каждого пользователя,
  `db_name` передаётся явно.
- `scheduler.py`: задачи каналов и отчётов по каждому пользователю,
  сброс лимитов ежедневно в 00:05.
- `reports.py`: отчёт и low-queue по каждому пользователю, получатель из
  `system_users.telegram_contact`.

### API и UI
- `app/api/admin.py`: пользователи, лимиты, ручной сброс, статистика,
  просмотр/правка БД пользователя (caption, статус, удаление, медиа,
  замена текста), сессия только для просмотра, аудит с фильтрами и
  экспортом CSV/JSON, системные настройки.
- Шаблоны `templates/admin/*`, меню по роли, карточка лимита и баннер
  на дашборде, профиль без админ-блока для `user`.

### Установка, скрипты, миграция
- `scripts/migrate_to_multiuser.py`: бэкап, создание системной БД,
  перенос `web_users → system_users`, персональные БД, перенос таблиц,
  статистика, общие настройки, аудит, переименование в `_legacy`;
  идемпотентность, лог `logs/migration.log`.
- `scripts/backup_db.py` — системная БД + все персональные.
- `scripts/manage_users.py` — роли `user`/`main_admin`.
- `install.sh`, `.env.example` — `SYSTEM_DB`, `MAIN_ADMIN_*`,
  `DEFAULT_MONTHLY_LIMIT`, вопрос о миграции.

### Тесты и документация
- Новые тесты: изоляция, лимиты, роли, миграция. Всего 75, все проходят.
- `docs/dev/readme.md` обновлён, ошибки — в `docs/dev/bug3.md`.

## Изменённые и новые файлы

Изменены: `app/__init__.py`, `app/config.py`, `app/database.py`,
`app/limits.py`, `app/audit.py`, `app/reports.py`, `app/scheduler.py`,
`app/telegram_session.py`, `app/models/user.py`,
`app/models/statistics.py`, `app/bot/sender.py`, `app/bot/loader.py`,
`app/api/__init__.py`, `app/api/routes.py`, `app/api/auth_web.py`,
`app/api/bot_control.py`, `init_db.py`, `install.sh`, `.env.example`,
`scripts/backup_db.py`, `scripts/manage_users.py`,
`templates/base.html`, `templates/index.html`, `templates/users.html`,
`tests/test_daily_report.py`.

Новые: `app/api/admin.py`, `templates/admin/users.html`,
`templates/admin/user_detail.html`, `templates/admin/user_db.html`,
`templates/admin/audit.html`, `templates/admin/system_settings.html`,
`scripts/migrate_to_multiuser.py`, `tests/test_multiuser_isolation.py`,
`tests/test_limits.py`, `tests/test_roles.py`, `tests/test_migration.py`,
`docs/dev/bug3.md`, `docs/dev/010_tests_multiuser.md`,
`docs/dev/010_result_multiuser.md`.

## Миграция живой БД

- Бэкапы: `forwarding_db/backups/manual_pre_multiuser_*.sql` и
  `pre_migration_*.sql`.
- Созданы `forwarding_system`, `forwarding_user_1` (admin, main_admin),
  `forwarding_user_2` (user).
- Перенесено: `channel_messages` 6664, `target_channels` 1,
  `bot_settings` 12, `telegram_sessions` 1, `sent_messages` 5,
  `daily_stats` 1, `bot_logs` 70.
- `forwarding_db` сохранена как `forwarding_db_legacy`.
- Контейнер пересобран и запущен на новом коде (порт 8001).

## Отклонения от плана

- Экспорт/импорт системной БД через веб-API отдельно не добавлялся:
  системная и все персональные БД покрыты `scripts/backup_db.py`,
  существующие `/api/db/export` и `/api/db/import` работают в контексте
  текущего пользователя.
- В правке БД главным админом добавление медиа реализовано упрощённо
  (без генерации миниатюр), остальные операции редактора сохранены.
- Правило `AGENTS.md` про `*.e2e-spec.ts` относится к NestJS; тесты
  размещены в `tests/` (как в предыдущих заданиях).
