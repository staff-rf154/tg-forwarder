# Результат 004 — массовое удаление фрагмента текста

## Что сделано

1. `app/api/routes.py`:
   - `POST /api/db/mass-remove-text/preview` — количество совпадений и до
     5 примеров, поиск литеральной подстроки без учёта регистра;
   - `POST /api/db/mass-remove-text` — вырезание фрагмента через
     `regexp_replace(caption, pattern, '', 'gi')` с экранированием
     метасимволов (`_pg_regex_escape`), журналирование в `bot_logs`.
2. `templates/db_editor.html` + `static/js/db_editor.js`:
   - блок «Массовое редактирование текста»;
   - кнопка «Проверить» — количество совпадений и пример;
   - кнопка «Удалить фрагмент» — подтверждение с числом найденных записей,
     затем обновление таблицы и статистики.
3. `app/bot/loader.py` — исправлено прерывание первой загрузки
   (`docs/dev/bug1.md`): флаг `source_complete:<source>` в `bot_settings`,
   догрузка недостающих сообщений после перезапуска, прогресс с учётом
   уже сохранённых.
4. `tests/test_mass_edit.py`, документация `docs/dev/004_*`, `readme.md`.

## Изменённые файлы

- `app/api/routes.py`
- `app/bot/loader.py`
- `templates/db_editor.html`
- `static/js/db_editor.js`
- `tests/test_mass_edit.py`
- `docs/dev/004_task_mass-remove-text.md`
- `docs/dev/004_plan_mass-remove-text.md`
- `docs/dev/004_tests_mass-remove-text.md`
- `docs/dev/004_result_mass-remove-text.md`
- `docs/dev/bug1.md`
- `docs/dev/readme.md`

## Отклонения от плана

- Пример пользователя с полной ссылкой не найден в БД (`matched: 0`),
  но фрагмент `"жизнь в дневниках"` найден в 53 сообщениях — регистр
  не учитывается. Реальные данные не изменялись.
- Пересборка прервала активную загрузку; исправление bug1 обеспечивает
  корректное продолжение при следующем запуске.

## Ссылки

- Тесты: `docs/dev/004_tests_mass-remove-text.md`
- Ошибка: `docs/dev/bug1.md`
- Функционал: `docs/dev/readme.md`

## Статус

выполнено
