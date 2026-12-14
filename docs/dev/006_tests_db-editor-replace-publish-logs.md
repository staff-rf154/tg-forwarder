# Тесты 006 — доработки редактора БД, публикация, логи и аудит

## 1. Хост

```
python3 -m unittest tests.test_e2e tests.test_loader_progress tests.test_mass_edit tests.test_replace_publish_logs
```

- Всего: 33
- passed: 27
- skipped: 6 (тесты, требующие зависимостей приложения)
- failed: 0
- Время: ~0.05 с

## 2. Контейнер

После `docker compose build app` и `docker compose up -d app`:

```
docker compose exec -T app python -m unittest \
  tests.test_loader_progress tests.test_mass_edit tests.test_replace_publish_logs -v
```

- Всего: 21
- passed: 21
- failed: 0
- Проверено: эндпоинты замены, статусы без `nosend`, публикация,
  очистка, логи/аудит, элементы UI, альбомы и `grouped_id`.

Полный набор с `test_e2e` в контейнере даёт 1 падение
`test_required_files_exist`: в образ не копируется `.gitignore`
(исключён `.dockerignore`). Это проверка состава репозитория, не функционала;
на хосте тест проходит.

## 3. Миграции и альбомы

```
docker compose exec -T app python init_db.py
```

- Схема создана/проверена.
- Миграции данных применены.
- Добавлена колонка `channel_messages.grouped_id BIGINT` и индекс
  `idx_grouped(source_chat, grouped_id)`.
- Существующие альбомы выровнены по возрастанию `message_id`.
- Контроль: 75 родительских записей (`album_position=0`), 194 дочерних,
  без `album_position IS NULL`.

Проверка выборки альбома:

```
parent 2114; rows 2; positions [0, 1]; children linked True
```

## 4. Дымовые проверки API (Flask test_client, логин admin)

- `GET /api/statistics` → 200, `total=6651`, `media=6570`,
  `by_status={loaded: 6651}`, `running=true`.
- `GET /api/db/stats` → 200.
- `POST /api/db/replace-text/preview` с
  `find="Жизнь в дневниках"`, `replace="#ЖизньВдневниках"`,
  `end_only=true` → 200, `matched=4123`.
- То же с `find="жизнь в дневниках"` → 200, `matched=0`
  (регистр учитывается).
- `GET /api/logs?per_page=3` → 200, записи аудита входа.
- `GET /api/logs/sent?per_page=3` → 200.
- `GET /api/logs/errors?per_page=3` → 200.
- `GET /logs` → 200, `GET /db-editor` → 200.
- `POST /api/db/set-status` со `status="nosend"` → 400
  «Недопустимый статус» (тип удалён).
- `POST /api/db/publish-now` с несуществующим id → 400
  «Записи не найдены».
- `POST /api/db/clear` с неверным словом → 400, данные не тронуты.

## 5. Замена данных

По решению пользователя массовая замена 4123 сообщений **не применялась**.
Функция и предпросмотр проверены, данные не изменялись.

## 6. Сборка

- `docker compose build app` — образ собран.
- `docker compose up -d app` — контейнер пересоздан и запущен.
