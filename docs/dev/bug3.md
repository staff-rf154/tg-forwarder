# bug3 — ошибки при внедрении мультипользовательского режима (задание 010)

## Ошибка 1. `CREATE DATABASE cannot run inside a transaction block`

- Где: `app/database.py`, `create_database()` / `drop_database()`.
- Причина: использовался `with psycopg2.connect(...) as conn` и
  `conn.autocommit = True` внутри контекстного менеджера, из-за чего
  `CREATE DATABASE` попадал в транзакцию.
- Исправление: `_admin_connection()` создаёт соединение и сразу включает
  `autocommit`, соединение закрывается в `finally` без `with`.
- Проверка: миграция создала `forwarding_system`,
  `forwarding_user_1`, `forwarding_user_2`.

## Ошибка 2. `AttributeError: property 'is_active' of 'User' object has no setter`

- Где: `app/models/user.py`, конструктор `User`.
- Причина: `flask_login.UserMixin` объявляет `is_active` как property,
  а модель пыталась присвоить его в `__init__`.
- Исправление: значение хранится в `self._is_active`, добавлено
  собственное свойство `is_active`.
- Проверка: `POST /login` возвращает 302, сессия создаётся,
  `/api/admin/users` отвечает 200.

## Ошибка 3. `can't adapt type 'dict'` при переносе `bot_logs`

- Где: `scripts/migrate_to_multiuser.py`, копирование таблиц.
- Причина: поле `bot_logs.context` имеет тип `JSONB`, psycopg2 возвращает
  `dict`, который нельзя передать без адаптера.
- Исправление: значения `dict`/`list` оборачиваются в `psycopg2.extras.Json`.
- Проверка: перенесено 70 строк `bot_logs`, миграция завершилась успешно.

## Ошибка 4. `module 'app.database' has no attribute 'log_admin_action'`

- Где: `scripts/migrate_to_multiuser.py`.
- Причина: аудит находится в `app/audit.py`, а не в `app/database.py`.
- Исправление: используется `app.audit.log_admin_action`.
- Проверка: в `admin_audit_log` появилась запись `action='migration'`.

## Тесты

- `python -m unittest discover -s tests` — 75 тестов, все проходят.
- Ручная проверка: вход `admin`, создание/вход/удаление `testuser`,
  403 на `/api/admin/*` и `/api/users` для роли `user`,
  экспорт аудита CSV/JSON, смена и ручной сброс лимита.
