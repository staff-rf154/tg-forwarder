# Тесты 008 — очередь отправки по датам и уведомления владельцу

## Хост

```
python3 -m unittest tests.test_e2e tests.test_loader_progress \
  tests.test_mass_edit tests.test_replace_publish_logs \
  tests.test_daily_report tests.test_queue_schedule
```

Результат: `Ran 49 tests`, `OK (skipped=11)`, 0 failed.

## Контейнер

```
docker compose exec -T app python -m unittest tests.test_loader_progress \
  tests.test_mass_edit tests.test_replace_publish_logs \
  tests.test_daily_report tests.test_queue_schedule
```

Результат: `Ran 37 tests`, `OK`, 0 failed.

## Проверки

- Миграции: в `channel_messages` есть `scheduled_date`, в `web_users` —
  `telegram_contact`; индекс `idx_ready_schedule` создан.
- `init_db.py` добавил настройку `owner_user_id`.
- При старте планировщика зарегистрированы задачи:
  - `low_queue_alert` — каждые 3 часа;
  - `daily_report` — 23:59.
- Выбор записи:
  - просроченная дата отправляется раньше сегодняшней;
  - после отправки просроченной выбирается запись на сегодня;
  - при отсутствии дат выбирается неназначенная случайная запись;
  - при отсутствии `for_sending` возвращается `None`.
- `publish_now` для записи `loaded` вернул `skipped=not_for_sending`,
  реальная отправка не выполнялась.
- Массовое API:
  - `POST /api/db/schedule` назначило дату (`updated=1`);
  - `POST /api/db/set-status` перевело запись в `for_sending` (`updated=1`);
  - `POST /api/db/schedule` с пустой датой сняло дату.
- Профиль:
  - `POST /api/profile` сохранил контакт и `owner_user_id`;
  - получатель отчёта стал `123456789`;
  - `send_low_queue_alert()` с подменой Telethon-клиента отправил
    уведомление на `123456789`, текст начинается с
    «ВНИМАНИЕ: МАЛО СООБЩЕНИЙ ДЛЯ ОТПРАВКИ».
- После тестов временные записи удалены, контакт и `owner_user_id`
  восстановлены.
