# Тесты 002 — install.sh: ANSI-мусор в .env

## Команда

```
python3 -m unittest tests.test_e2e -v
```

## Результат

- Всего: 12
- passed: 12
- failed: 0
- skipped: 0
- Время: 0.031s

## Дополнительная проверка

- `grep -nP '\x1b' .env` — ANSI-последовательности не найдены.
- `./install.sh --non-interactive` — сборка и запуск успешны, `init_db.py`
  выполнен, администратор `admin` создан.
- `curl http://localhost:8001/` — HTTP 302 (редирект на логин).
- `docker compose ps` — `db` healthy, `app` up на `8001->8000`.
