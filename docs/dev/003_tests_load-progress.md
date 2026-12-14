# Тесты 003 — загрузка сообщений с прогрессом

## 1. Статические/юнит-тесты на хосте

```
python3 -m unittest tests.test_e2e tests.test_loader_progress -v
```

- Всего: 17
- passed: 15
- skipped: 2 (тесты прогресса требуют зависимостей приложения)
- failed: 0
- Время: 0.036s

## 2. Тесты прогресса в контейнере

```
docker compose exec -T app python -m unittest tests.test_loader_progress -v
```

- Всего: 5
- passed: 5
- failed: 0
- Проверено: `BATCH_SIZE = 100`, пакетная загрузка с `offset_id`,
  инкрементальная загрузка через `min_id`, жизненный цикл прогресса,
  `percent` при известном/неизвестном `total`.

## 3. Полный набор в контейнере

```
docker compose exec -T app python -m unittest tests.test_e2e tests.test_loader_progress -v
```

- passed: 16
- failed: 1 — `test_required_files_exist`: `.gitignore` отсутствует в образе,
  т.к. исключён `.dockerignore` (существовавшая особенность, не связана
  с задачей 003). На хосте этот тест проходит.

## 4. Дымовые проверки

- `curl http://localhost:8001/` → HTTP 302 (редирект на логин).
- `curl http://localhost:8001/api/load/status` → HTTP 401 без авторизации.
- После входа `admin/admin` и нажатия «Загрузить сообщения»:
  `GET /api/load/status` вернул `running=true`, `source=@Historyasfackts`,
  `total=1268`, `loaded=100`, `percent=7.9`; записи в БД появились.
- `docker compose up -d --build app` — контейнер пересобран и запущен.
