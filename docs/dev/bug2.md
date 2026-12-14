# Ошибка 2 — индекс по grouped_id до добавления колонки

## Симптом

При запуске `python init_db.py` после добавления поддержки альбомов:

```
2026-12-13 01:14:34,020 ERROR Ошибка инициализации БД: column "grouped_id" does not exist
```

## Причина

В `init_db.py` индекс `idx_grouped` был помещён в общий `SCHEMA`, который
выполняется до миграций. На существующей БД `CREATE TABLE IF NOT EXISTS`
не добавляет новую колонку, поэтому создание индекса по `grouped_id`
падало раньше, чем выполнялся `ALTER TABLE ... ADD COLUMN`.

## Исправление

- Индекс `idx_grouped` убран из `SCHEMA`.
- Колонка `grouped_id` и индекс добавляются в `migrate()` в правильном
  порядке: сначала `ALTER TABLE`, затем `CREATE INDEX`.
- Миграция выравнивания существующих альбомов также выполняется в `migrate()`.

## Тесты

- `docker compose exec -T app python init_db.py` — схема и миграции
  применяются без ошибок.
- Проверка `\d channel_messages` — колонка `grouped_id` и индекс
  `idx_grouped` присутствуют.
- `docker compose exec -T app python -m unittest tests.test_loader_progress
  tests.test_mass_edit tests.test_replace_publish_logs` — 21 тест, passed.
