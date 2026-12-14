# Задание 002 — install.sh: ANSI-мусор в .env

## Исходная формулировка

При запуске `./install.sh` и вводе `ADMIN_CHAT_ID` (в том числе нечислового
`@iaa154`) установка падает на этапе `docker compose`:

```
failed to read /opt/compose/tg-forwarder/.env: line 5: unexpected character "\x1b" in variable name "\x1b[1;33m[WARN]\x1b[0m Введите число"
```

## Сжатая формулировка

Функции `ask_int` / `ask_required` возвращают значение через подстановку
`$(...)`, а `warn()` пишет в stdout. Поэтому предупреждение `[WARN] Введите
число` попадает в значение `ADMIN_CHAT_ID` вместе с ANSI-кодами и ломает `.env`.

Требуется: увести `warn()` в stderr, восстановить корректный `.env`
(`ADMIN_CHAT_ID=0`, уведомления отключены) и перезапустить установку.
