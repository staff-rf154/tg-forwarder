# Результат 003 — загрузка сообщений с прогрессом

## Что сделано

1. `app/bot/loader.py`:
   - добавлено глобальное состояние загрузки и функции `get_progress`,
     `try_start_load`, `finish_load`;
   - первая загрузка источника (нет записей в БД) — определение общего
     количества и пакетная загрузка по `BATCH_SIZE = 100` через
     `get_messages(..., offset_id=...)` до конца;
   - повторная загрузка — только новые сообщения через
     `iter_messages(min_id=MAX(message_id))`;
   - событие Socket.IO `loader_progress` содержит `running`, `state`,
     `source`, `loaded`, `errors`, `total`, `percent`, `message`.
2. `app/api/bot_control.py`:
   - `GET /api/load/status` — текущее состояние;
   - `POST /api/load` — блокировка параллельного запуска (HTTP 409),
     в ответе начальный статус;
   - `_run_load` передаёт агрегированные `loaded/errors` в `finish_load`.
3. `templates/index.html` + `static/css/style.css`:
   - прогресс-бар с текстом источника, счётчиком `загружено / всего (%)`
     и индикатором для неизвестного общего количества;
   - обновление по Socket.IO и поллинг `/api/load/status` каждые 2 сек;
   - итог показывается 8 сек, затем скрывается; повторный клик во время
     загрузки сопровождается предупреждением (409).
4. `tests/test_loader_progress.py` — новые тесты.
5. Документация `docs/dev/003_*`, `docs/dev/readme.md`.

## Изменённые файлы

- `app/bot/loader.py`
- `app/api/bot_control.py`
- `templates/index.html`
- `static/css/style.css`
- `tests/test_loader_progress.py`
- `docs/dev/003_task_load-progress.md`
- `docs/dev/003_plan_load-progress.md`
- `docs/dev/003_tests_load-progress.md`
- `docs/dev/003_result_load-progress.md`
- `docs/dev/readme.md`

## Отклонения от плана

- Для инкрементальной загрузки общее количество новых сообщений заранее
  неизвестно → прогресс-бар показывается в неопределённом режиме.
- В контейнере один ранее существовавший тест падает из-за исключённого
  `.dockerignore` файла `.gitignore` (не связано с задачей).
- В ходе проверки запущена реальная загрузка источника `@Historyasfackts`:
  прогресс `100 / 1268 (7.9%)`. Дополнительное сглаживание прогресса
  (обновление каждые 10 сообщений) уже в исходниках и применяется после
  следующего перезапуска контейнера, чтобы не прерывать активную загрузку.

## Ссылки

- Тесты: `docs/dev/003_tests_load-progress.md`
- Функционал: `docs/dev/readme.md`

## Статус

выполнено
