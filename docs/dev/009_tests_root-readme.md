# Тесты 009 — подробный корневой README

Дата: 2026-12-13 16:28 +07.

## Проверки

```bash
cd /opt/compose/tg-forwarder
python3 - <<'PY'
from pathlib import Path
readme = Path('README.md')
text = readme.read_text(encoding='utf-8')
assert readme.exists() and len(text) > 8000
assert text.count('```') % 2 == 0
for section in (
    '## Возможности', '## Быстрый старт', '## Переменные окружения',
    '## Первый запуск', '## Рабочий процесс', '## Отчёты и уведомления',
    '## Веб-интерфейс', '## API', '## Структура проекта', '## База данных',
    '## Эксплуатация', '## Тесты', '## Безопасность', '## Ограничения',
    '## Диагностика', '## Документация',
):
    assert section in text, section
paths = [
    'app/config.py', 'app/database.py', 'app/reports.py', 'app/scheduler.py',
    'app/telegram_session.py', 'app/notifications.py', 'app/api/auth.py',
    'app/api/auth_web.py', 'app/api/bot_control.py', 'app/api/channels.py',
    'app/api/routes.py', 'app/bot/loader.py', 'app/bot/sender.py',
    'app/models/user.py', 'init_db.py', 'app_flask.py', 'docker-compose.yml',
    'Dockerfile', 'install.sh', 'requirements.txt', 'docs/dev/dev.md',
    'docs/dev/readme.md', 'tests/test_e2e.py', 'tests/test_loader_progress.py',
    'tests/test_mass_edit.py', 'tests/test_replace_publish_logs.py',
    'tests/test_daily_report.py', 'tests/test_queue_schedule.py',
    'scripts/backup_db.py', 'scripts/cleanup.py', 'scripts/create_dirs.py',
    'scripts/manage_users.py', 'scripts/setup_db.py',
]
missing = [p for p in paths if not Path(p).exists()]
assert not missing, missing
assert 'change_me' not in text and 'your_api_hash' not in text and 'dev-secret' not in text
print('README: разделы, структура, пути и блоки кода — OK')
PY

docker compose config --quiet
```

## Результат

- Проверка README: passed.
- Проверка путей и разделов: passed.
- Проверка отсутствия тестовых секретов: passed.
- `docker compose config --quiet`: passed.
- Ошибок: 0.
- Пропущено: 0.

Примечание: это документационное задание; прикладные unittest-тесты
не запускались, код приложения не изменялся.
