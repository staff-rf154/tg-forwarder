# План 003 — загрузка сообщений с прогрессом

## Цель

Инкрементальная загрузка сообщений и видимый прогресс-бар.

## Шаги

1. `app/bot/loader.py`:
   - пакетная загрузка первого запуска (`get_messages` по 100, `offset_id`)
     с определением общего количества;
   - инкрементальная загрузка (`iter_messages(min_id=MAX(message_id))`);
   - глобальное состояние загрузки, `get_progress`, `try_start_load`,
     `finish_load`; события Socket.IO с полями `running/state/loaded/total/percent`.
2. `app/api/bot_control.py`: `GET /api/load/status`, защита от параллельного
   запуска в `POST /api/load`.
3. `templates/index.html`, `static/css/style.css`, `static/js/app.js`:
   прогресс-бар, обновление через Socket.IO и поллинг статуса.
4. Тесты `tests/test_loader_progress.py`.
5. Документация `docs/dev/003_tests_*`, `003_result_*`, `readme.md`.

## Критерии готовности

- Повторный запуск не дублирует и не перекачивает старые сообщения.
- Первая загрузка источника идёт пакетами по 100 с отображением прогресса.
- Параллельный повторный запуск блокируется (HTTP 409).
- Существующие тесты проходят.
