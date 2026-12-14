# Тесты 004 — массовое удаление фрагмента текста

## 1. Хост

```
python3 -m unittest tests.test_e2e tests.test_loader_progress tests.test_mass_edit
```

- Всего: 21
- passed: 17
- skipped: 4 (тесты, требующие зависимостей приложения)
- failed: 0

## 2. Контейнер

```
docker compose exec -T app python -m unittest tests.test_loader_progress tests.test_mass_edit -v
```

- Всего: 9
- passed: 9
- failed: 0
- Проверено: экранирование метасимволов, наличие эндпоинтов и элементов UI.

## 3. Дымовые проверки API (после логина admin)

- `POST /api/db/mass-remove-text/preview` с
  `"Жизнь в дневниках (https://t.me/+v_5QRTk7XNFlYWUy)"` → `matched: 0`.
- `POST /api/db/mass-remove-text/preview` с `"жизнь в дневниках"`
  (нижний регистр) → `matched: 53`; пример найден, регистр не учитывается.
- `POST /api/db/mass-remove-text` с несуществующим текстом →
  `{"success": true, "updated": 0}` (данные не изменены).
- `POST /api/db/mass-remove-text` с пустым текстом → HTTP 400.

Массовое удаление по реальным данным не применялось (только проверка).

## 4. Сборка

- `docker compose up -d --build app` — контейнер пересобран и запущен.
- Активная загрузка была прервана пересборкой; благодаря флагу
  `source_complete:<source>` повторный запуск догрузит оставшиеся сообщения
  без потери уже сохранённых.
