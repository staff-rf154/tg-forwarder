# Тесты задания 010 — мультипользовательский режим

- Дата: 2026-12-14
- Команда (в контейнере, зависимости приложения):
  `docker compose run --rm --no-deps -v /opt/compose/tg-forwarder:/src -w /src app python -m unittest discover -s tests`
- Итог: **75 passed, 0 failed, 0 skipped**, время ~0.1 с.

## Прогон до миграции

```
Ran 75 tests in 0.093s
OK
```

## Состав тестов

Существующие (49): `test_e2e.py`, `test_daily_report.py`,
`test_loader_progress.py`, `test_mass_edit.py`, `test_queue_schedule.py`,
`test_replace_publish_logs.py`.

Новые (26):
- `tests/test_multiuser_isolation.py` — контекст БД, изоляция роли
  `user`, отсутствие `web_users` в персональной схеме, guard `/api/users`.
- `tests/test_limits.py` — `day_of_month`/`interval_days`, lazy reset,
  проверка перед отправкой, задача сброса 00:05, `/api/limit`,
  ручной сброс, баннер и карточка лимита.
- `tests/test_roles.py` — поля `system_users`, системные таблицы,
  регистрация админ-блюпринтов, меню по роли, шаблоны `admin/*`,
  запись входов и форматы экспорта аудита.
- `tests/test_migration.py` — наличие скрипта, бэкап, перенос
  пользователей и таблиц, общие настройки, идемпотентность,
  переименование в `_legacy`.

Обновлён `test_daily_report.py`: задача отчёта стала per-user
(`job_id = f"report_{user_id}"`).

## Миграция (фактический прогон)

```
docker compose stop app
docker compose run --rm app python scripts/migrate_to_multiuser.py
```

Результат:
- бэкап `forwarding_db/backups/pre_migration_*.sql` создан;
- созданы `forwarding_system`, `forwarding_user_1`, `forwarding_user_2`;
- перенесены `admin` (main_admin) и `user` (user);
- `channel_messages` — 6664 строки, `target_channels` — 1,
  `bot_settings` — 12, `telegram_sessions` — 1, `sent_messages` — 5,
  `daily_stats` — 1, `bot_logs` — 70;
- `forwarding_db` переименована в `forwarding_db_legacy`;
- в `admin_audit_log` запись `migration`.

## Дымовые проверки через HTTP (порт 8001)

- `POST /login` (admin) — 302, сессия создана.
- `GET /api/admin/users` — 200, статистика по пользователям.
- `GET /api/limit` — 200, лимит и дата сброса.
- `GET /api/admin/audit` — 200, запись миграции.
- `GET/POST /api/admin/settings` — 200.
- Создан `testuser` (роль `user`), вход — 302.
- `user`: `/api/admin/users` — 403, `/api/users` — 403, `/api/limit` — 200,
  `/admin` — 302 (редирект).
- `POST /api/admin/users/3/limit`, `.../reset-limit` — 200.
- `GET /api/admin/audit/export?format=csv|json` — 200, корректные типы.
- `DELETE /api/admin/users/3` — 200, БД удалена с бэкапом.
- Неудачный вход — 200 без 500, событие `login_failed` в аудите;
  вход/выход пишутся в `bot_logs` персональной БД.
