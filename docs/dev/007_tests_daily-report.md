# Тесты 007 — ежедневный отчёт бота

## Хост

Команда:

```
python3 -m unittest tests.test_e2e tests.test_loader_progress \
  tests.test_mass_edit tests.test_replace_publish_logs tests.test_daily_report
```

Результат: `Ran 41 tests`, `OK (skipped=8)`, 0 failed, 0.054 с.

Пропуски — проверки, требующие зависимостей приложения/БД на хосте.

## Контейнер

Команда:

```
docker compose exec -T app python -m unittest tests.test_loader_progress \
  tests.test_mass_edit tests.test_replace_publish_logs tests.test_daily_report
```

Результат: `Ran 29 tests`, `OK`, 0 failed, 0.004 с.

## Проверки

- `init_db.py` создаёт настройки `admin_chat_id`, `report_time=23:59`,
  `report_enabled=true`.
- `build_report()` в контейнере сформировал отчёт:

```
ЕЖЕДНЕВНЫЙ ОТЧЕТ БОТА

СТАТИСТИКА ЗА ДЕНЬ:
Отправлено сегодня: 1
Фото: 2523
Видео: 3
Альбомов: 4

ОБЩАЯ СТАТИСТИКА:
Загружено в БД: 6651
Отправлено всего: 2
Осталось готовых: 6456

Отчет сгенерирован: 2026-12-13 08:28:02
```

- При старте приложения в журнале: `Зарегистрирован ежедневный отчёт: 23:59`.
- `GET /api/settings` возвращает новые ключи.
- Смена времени на `22:15` перерегистрировала задачу
  (`next_run_time=2026-12-13T22:15:00+07:00`); выключение отчёта удалило
  задачу `daily_report`, включение вернуло `23:59`.
- `POST /api/settings` с `report_time=25:99` → HTTP 400.
- `POST /api/report/send` без получателя → HTTP 400,
  `details=admin_chat_id_not_set`.
- На главной есть кнопка `btn-send-report`, в настройках — поля
  `report-admin-chat`, `report-time`, `report-enabled`.
- Отправка проверена с подменой Telethon-клиента: `sent=True`,
  получатель `123456789`, текст начинается с `ЕЖЕДНЕВНЫЙ ОТЧЕТ БОТА`.
  Реальная отправка не выполнялась.
