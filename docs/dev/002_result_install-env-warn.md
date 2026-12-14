# Результат 002 — install.sh: ANSI-мусор в .env

## Что сделано

1. `install.sh`: `warn()` теперь пишет в stderr (`>&2`), служебные
   сообщения больше не попадают в значения `.env`.
2. `.env`: восстановлен валидный файл, `ADMIN_CHAT_ID=0`
   (уведомления отключены), удалены ANSI-строки.
3. Добавлен настраиваемый порт приложения `APP_PORT`:
   - `docker-compose.yml` — `${APP_PORT:-8000}:8000`;
   - `install.sh` — запрос `APP_PORT`, запись в `.env`, URL в итоговом выводе;
   - `.env.example` — ключ `APP_PORT=8000`;
   - `.env` проекта — `APP_PORT=8001` (порт 8000 занят `portainer`).
4. Повторно выполнен `./install.sh --non-interactive`, стек поднят.

## Изменённые файлы

- `install.sh`
- `docker-compose.yml`
- `.env` (локальный, не в git)
- `.env.example`
- `docs/dev/002_task_install-env-warn.md`
- `docs/dev/002_plan_install-env-warn.md`
- `docs/dev/002_tests_install-env-warn.md`
- `docs/dev/002_result_install-env-warn.md`
- `docs/dev/readme.md`

## Отклонения от плана

- Добавлена параметризация порта (`APP_PORT`), т.к. 8000 занят `portainer`.
- Порт по умолчанию выбран 8001.

## Ссылки

- Тесты: `docs/dev/002_tests_install-env-warn.md`
- Функционал: `docs/dev/readme.md`

## Статус

выполнено
