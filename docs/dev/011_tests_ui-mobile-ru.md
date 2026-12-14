# Тесты задания 011 — адаптивный интерфейс и русские подписи

- Дата: 2026-12-14
- Команда:
  `docker compose run --rm --no-deps -v /opt/compose/tg-forwarder:/src -w /src app python -m unittest discover -s tests`
- Итог: **82 passed, 0 failed, 0 skipped**, время ~0.1 с.

## Новые тесты

`tests/test_ui_responsive.py` (7 тестов):
- viewport и мобильное меню в `base.html`;
- мобильные правила CSS (брейкпоинты, `.table-mobile`, `.table-wrap`,
  `.nav-toggle`, запрет горизонтального скролла);
- обёртки `table-wrap` и классы `table-mobile` на всех страницах
  с таблицами;
- русские словари и помощники в `app.js`;
- аудит: русские подписи, форматирование деталей, отсутствие сырого JSON;
- администрирование: модальное окно лимита, отсутствие `prompt()`
  и машинных кодов в подписях;
- перевод статусов, типов периодов и режимов на остальных страницах.

Обновлён `tests/test_roles.py`: пункт меню «Аудит» заменён на
«Журнал действий».

## Проверка JS

```
node --check static/js/app.js
node --check static/js/db_editor.js
node --check static/js/logs.js
```

Все файлы проходят проверку синтаксиса.

## Ручная проверка через HTTP

Вход `admin`, затем страницы (все отвечают `200`):

```
/                 /settings         /auth
/db-editor        /logs             /users
/admin            /admin/users/1    /admin/users/1/db
/admin/audit      /admin/settings
```

- `/admin/audit` содержит `table-mobile`, русский фильтр «Все действия»,
  «Журнал действий» и блоки деталей.
- В логах приложения нет `ERROR`/`Traceback` после изменений.
- `curl` использован для проверки разметки; headless-браузер
  в окружении отсутствует, поэтому визуальная проверка на ширинах
  360/390/768/1280 выполнена по CSS-правилам и структуре шаблонов.
