ТЗ на доработку: Мультипользовательский режим (скорректированная версия)
1. Что изменилось относительно предыдущей версии ТЗ
Предыдущая версия ТЗ писалась «с нуля» под финальное ТЗ v4.0. Но по факту в проекте уже реализован ряд функций, которые в ТЗ на доработку нужно учитывать, а не описывать заново. Ниже — сводка: что уже есть, что нужно доработать, что скорректировать.

1.1. Уже реализовано (не трогаем, учитываем)
Функция	Где в проекте	Влияние на доработку
web_users с полем telegram_contact	app/models/user.py, /users	Используется для отчётов; добавим role, db_name, лимиты
Управление веб-администраторами (CRUD)	/api/users, scripts/manage_users.py	Расширяем ролями и лимитами
Ежедневный отчёт и уведомления о низкой очереди	app/reports.py	Уже per-user через owner_user_id; в мультипользовательском режиме — отчёт по каждому пользователю в его БД
telegram_sessions в PG (BYTEA)	app/telegram_session.py	Уже в БД — переносим в персональную БД
Статусы loaded / edit / for_sending / sent / error	channel_messages.status	Не меняем; в статистике учитываем for_sending
Очередь по scheduled_date + round_robin/random	app/bot/sender.py	Не меняем; работает в рамках персональной БД
Замена текста с предпросмотром	/api/db/replace-text	Не меняем
init_db.py идемпотентен, миграции безопасны	init_db.py	Критично: доработка должна расширить init_db.py, не ломая существующие БД
install.sh с --non-interactive	install.sh	Расширяем вопросами про главного админа
Экспорт/импорт pg_dump	/api/db/export, /api/db/import	Расширяем на системную БД и персональные БД
Логи в logs/ + bot_logs	app/database.py	Добавим аудит в системную БД
Тесты (49 на хосте, 37 в контейнере)	tests/	Доработка должна добавить тесты на изоляцию, лимиты, роли
1.2. Чего в проекте нет (нужно добавить)
Системная БД forwarding_system.

Персональные БД forwarding_user_<id>.

Роли main_admin / user.

Изоляция данных по пользователю.

Месячные лимиты с двумя типами периода и ручным сбросом.

Статистика по пользователям в системной БД.

Аудит действий главных админов.

UI «Администрирование», «Системные настройки», «Аудит».

Правка БД пользователя главным админом.

Экспорт аудита в CSV и JSON.

2. Ключевое архитектурное решение (с учётом текущей реализации)
2.1. Текущее состояние
Сейчас всё в одной БД forwarding_db (таблицы channel_messages, target_channels, bot_settings, telegram_sessions, sent_messages, web_users, error_notifications, daily_stats, bot_logs).

2.2. Целевое состояние
БД	Что хранит
forwarding_system (системная)	system_users, user_statistics, login_history, system_settings, admin_audit_log
forwarding_user_<id> (персональная)	channel_messages, target_channels, bot_settings, telegram_sessions, sent_messages, error_notifications, daily_stats, bot_logs, source_channels
Важно: web_users из текущей схемы заменяется на system_users (с сохранением полей username, password_hash, telegram_contact). Существующие веб-администраторы мигрируют в system_users с ролью user (кроме первого — он становится main_admin).

2.3. Миграция существующей БД (обязательный этап)
Так как проект уже развёрнут, доработка должна включать скрипт миграции:

python
# scripts/migrate_to_multiuser.py
def migrate():
    """
    1. Создать БД forwarding_system и применить схему.
    2. Перенести web_users → system_users:
       - первый по created_at → role='main_admin'
       - остальные → role='user'
       - для каждого сгенерировать db_name = f"forwarding_user_{id}"
    3. Для каждого пользователя создать персональную БД.
    4. Перенести данные из forwarding_db в персональную БД main_admin:
       - channel_messages, target_channels, bot_settings, telegram_sessions,
         sent_messages, error_notifications, daily_stats, bot_logs
    5. Заполнить user_statistics агрегатами.
    6. Переименовать forwarding_db → forwarding_db_legacy (не удалять).
    """
Требования к миграции:

Идемпотентность (повторный запуск не ломает).

Бэкап forwarding_db через pg_dump в forwarding_db/backups/pre_migration_*.sql перед миграцией.

Логирование каждого шага.

Запуск через install.sh (при обновлении) или вручную docker compose exec -T app python scripts/migrate_to_multiuser.py.

3. Системная БД forwarding_system
3.1. Схема
sql
-- Пользователи системы (заменяет web_users)
CREATE TABLE system_users (
    id                  BIGSERIAL PRIMARY KEY,
    username            TEXT UNIQUE NOT NULL,
    password_hash       TEXT NOT NULL,
    telegram_contact    TEXT,                          -- из текущей web_users
    role                TEXT DEFAULT 'user',           -- 'main_admin' | 'user'
    db_name             TEXT UNIQUE NOT NULL,          -- forwarding_user_<id>
    is_active           BOOLEAN DEFAULT TRUE,
    -- Лимит
    monthly_limit       INTEGER DEFAULT 0,             -- 0 = без лимита
    limit_type          TEXT DEFAULT 'day_of_month',   -- 'day_of_month' | 'interval_days'
    limit_reset_day     INTEGER DEFAULT 1,             -- 1..28
    limit_interval_days INTEGER DEFAULT 30,
    -- Служебное
    created_at          TIMESTAMPTZ DEFAULT NOW(),
    last_login_at       TIMESTAMPTZ
);

-- Статистика по пользователям
CREATE TABLE user_statistics (
    user_id             BIGINT PRIMARY KEY REFERENCES system_users(id) ON DELETE CASCADE,
    total_logins        BIGINT DEFAULT 0,
    total_loaded        BIGINT DEFAULT 0,
    total_sent          BIGINT DEFAULT 0,
    total_errors        BIGINT DEFAULT 0,
    monthly_sent        INTEGER DEFAULT 0,
    period_started_at   TIMESTAMPTZ,
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Лог входов
CREATE TABLE login_history (
    id                  BIGSERIAL PRIMARY KEY,
    user_id             BIGINT REFERENCES system_users(id) ON DELETE CASCADE,
    ip_address          TEXT,
    user_agent          TEXT,
    logged_in_at        TIMESTAMPTZ DEFAULT NOW()
);

-- Системные настройки (общие для всех)
CREATE TABLE system_settings (
    key                 TEXT PRIMARY KEY,
    value               TEXT,
    updated_at          TIMESTAMPTZ DEFAULT NOW()
);

-- Аудит действий главных админов
CREATE TABLE admin_audit_log (
    id                  BIGSERIAL PRIMARY KEY,
    admin_id            BIGINT REFERENCES system_users(id),
    action              TEXT,                          -- create_user / set_limit / edit_user_db / delete_user / reset_limit / ...
    target_user_id      BIGINT,
    details             JSONB,
    created_at          TIMESTAMPTZ DEFAULT NOW()
);
Начальные записи:

Первый main_admin создаётся install.sh / init_db.py.

system_settings: telegram_api_id, telegram_api_hash, timezone, max_media_size, default_monthly_limit, default_schedule_times, report_time, low_queue_threshold.

Важно: настройки, которые сейчас в bot_settings персональной БД и общие для всех (api_id, api_hash, timezone, max_media_size), переносятся в system_settings. Персональные (default_schedule_times, report_time, low_queue_threshold, admin_chat_id, owner_user_id) остаются в bot_settings персональной БД.

3.2. Персональная БД forwarding_user_<id>
Схема — как текущая forwarding_db, но без web_users (заменён на system_users). Остальные таблицы — без изменений: channel_messages, target_channels, bot_settings, telegram_sessions, sent_messages, error_notifications, daily_stats, bot_logs, source_channels.

4. Изоляция и роли
Роль	Доступ
main_admin (несколько)	Все пользователи, статистика, лимиты; создание/удаление пользователей (с бэкапом); правка персональных БД; системные настройки; аудит с экспортом (CSV и JSON)
user	Только своя персональная БД; не видит других
Изоляция: имя БД берётся только из system_users по user_id из веб-сессии.

python
# app/database.py — новая функция
def get_user_db(user_id: int, role: str, target_user_id: int | None = None):
    if role != 'main_admin':
        target_user_id = user_id
    db_name = fetch_db_name(target_user_id)  # из system_users
    return get_connection(db_name)
Совместимость: текущие функции get_connection() (без аргументов) используются во многих местах. Нужно ввести обёртку get_current_user_db(), которая определяет пользователя из flask_login.current_user и возвращает соединение с его БД. Все существующие вызовы get_connection() заменить на неё (или сделать get_connection() context-aware).

5. Статистика
Метрика	Источник	Обновление
Входы	login_history + user_statistics.total_logins	При каждом логине
Загружено	user_statistics.total_loaded	При загрузке
Отправлено	total_sent + monthly_sent	При каждой отправке
Ошибки	total_errors	При ошибке
Механизм: после каждой операции — обновление персональной БД и user_statistics.

Совместимость: текущая функция get_db_stats() в app/database.py возвращает статистику из channel_messages. Её нужно расширить: локальная статистика (из персональной БД) + агрегаты из user_statistics (для главного админа).

6. Лимиты
6.1. Параметры
monthly_limit — число сообщений за период (0 = без лимита).

limit_type:

day_of_month — сброс в день limit_reset_day (1..28).

interval_days — сброс каждые limit_interval_days от period_started_at.

Ручной сброс — в любой момент (только main_admin).

6.2. Проверка перед отправкой
python
# app/limits.py — новый модуль
def check_limit_before_send(user_id: int) -> tuple[bool, str | None]:
    """
    1. Lazy reset периода при необходимости.
    2. Если monthly_limit > 0 и monthly_sent >= monthly_limit:
       (False, 'limit_exhausted')
    3. Иначе — (True, None).
    """
При исчерпании:

Отправка блокируется (в sender.py перед отправкой).

Баннер в UI: «Месячный лимит исчерпан (X / Y). Сброс: <дата>».

Уведомление в Telegram пользователю: «Лимит отправки исчерпан. Сброс: <дата>».

Запись в bot_logs персональной БД и admin_audit_log (если сброс ручной).

6.3. Сброс периода
Lazy reset — при каждом обращении к счётчику.

APScheduler — ежедневно в 00:05 (по system_settings.timezone).

Ручной — POST /api/admin/users/<id>/reset-limit.

7. API (дополнения к текущему)
7.1. Администрирование (только main_admin)
Метод	URL	Назначение
GET	/api/admin/users	Список пользователей со статистикой
POST	/api/admin/users	Создать пользователя (роль, лимит — спрашивать вручную)
DELETE	/api/admin/users/<id>	Удалить (с бэкапом БД, бэкапы бессрочно)
POST	/api/admin/users/<id>/limit	Назначить лимит
POST	/api/admin/users/<id>/reset-limit	Ручной сброс
GET	/api/admin/users/<id>/stats	Полная статистика
GET	/api/admin/users/<id>/db	Просмотр БД пользователя
POST	/api/admin/users/<id>/db/edit	Правка БД пользователя
POST	/api/admin/users/<id>/toggle	Вкл/выкл
GET	/api/admin/audit	Аудит с фильтрами
GET	/api/admin/audit/export?format=csv|json	Экспорт аудита (оба формата)
GET/POST	/api/admin/settings	Системные настройки
7.2. Существующие API — без изменений
Все текущие API (/api/status, /api/auth/*, /api/db/*, /api/channels/*, /api/settings, /api/report/send, /api/profile, /api/logs, /api/users) работают в контексте текущего пользователя (его персональной БД). Для main_admin — дополнительно доступны /api/admin/*.

Важно: /api/users (текущий) управляет веб-администраторами. В мультипользовательском режиме он заменяется на /api/admin/users (для main_admin). Для user доступ к /api/users закрыт (403).

8. UI
8.1. Пользователь (user)
Все текущие страницы (/, /settings, /auth, /db-editor, /logs, /users → только «Мой профиль»), но:

Только свои данные.

Нет пунктов «Администрирование», «Системные настройки», «Аудит».

На дашборде — свой лимит: «Отправлено: X / Y», дата сброса.

Баннер при исчерпании.

8.2. Главный админ (main_admin)
Дополнительно (плюс своя персональная БД):

«Администрирование» (/admin):

Таблица пользователей: логин, роль, статус, тип лимита, лимит, отправлено за период, дата сброса, всего отправлено, последний вход, дата создания.

Кнопки: «Создать пользователя», «Редактировать лимит», «Сбросить лимит», «Вкл/Выкл», «Удалить» (с подтверждением и бэкапом).

Клик по пользователю → карточка + «Открыть БД пользователя».

Просмотр и правка БД пользователя (/admin/users/<id>/db):

Все возможности редактора БД текущего пользователя, но для целевого пользователя.

Правка: caption, статус, удаление, добавление медиа, замена текста.

Просмотр сессии Telegram (без выхода/очистки).

Все изменения — в admin_audit_log.

Уведомление пользователю — нет.

«Аудит» (/admin/audit): лог с фильтрами и экспортом в CSV и JSON (обе кнопки).

«Системные настройки» (/admin/settings): api_id, api_hash, timezone, max_media_size, default_monthly_limit, default_schedule_times, report_time, low_queue_threshold.

8.3. Навигация
Пункт	user	main_admin
Главная	✅	✅
Настройки	✅	✅
Авторизация Telegram	✅	✅
Редактор БД	✅	✅
Логи и аудит	✅ (свои)	✅ (все)
Пользователи → Мой профиль	✅	✅
Администрирование	❌	✅
Системные настройки	❌	✅
Аудит	❌	✅
9. Правка БД пользователя главным админом
Доступно: caption, статус, удаление записей, добавление медиа, замена текста (все функции редактора БД).

Недоступно: выход из сессии Telegram пользователя, очистка его данных авторизации, изменение пароля.

Аудит: action='edit_user_db', details: {table, record_id, field, old_value, new_value}.

Уведомление пользователю: нет.

10. Изменения в существующих файлах
Файл	Изменения
app/database.py	get_user_db(), get_current_user_db(), create_user_database(), drop_user_database(), increment_user_stat(), register_login(), get_user_full_stats(), get_system_connection()
app/config.py	SYSTEM_DB, MAIN_ADMIN_USERNAME, MAIN_ADMIN_PASSWORD, DEFAULT_MONTHLY_LIMIT
app/models/user.py	Поля role, db_name, monthly_limit, limit_type, limit_reset_day, limit_interval_days, is_active; связь с system_users
app/bot/sender.py	Перед отправкой — check_limit_before_send(user_id); при исчерпании — баннер + уведомление
app/bot/loader.py	После загрузки — increment_user_stat(user_id, 'total_loaded', n)
app/reports.py	Отчёт — по каждому пользователю в его БД; получатель — system_users.telegram_contact
app/scheduler.py	Задачи каналов — для каждой персональной БД; задача сброса лимитов — ежедневно
app/api/auth_web.py	При логине — register_login(), определение роли, выбор БД
app/api/routes.py	@main_admin_required на /api/admin/*; замена get_connection() на get_current_user_db()
app/api/channels.py, auth.py, bot_control.py	Работа в контексте текущего пользователя
init_db.py	Создание forwarding_system + первого main_admin + его персональной БД; идемпотентность
install.sh	Вопросы про главного админа; вызов migrate_to_multiuser.py при обновлении
scripts/manage_users.py	Работа с system_users вместо web_users
scripts/backup_db.py	Бэкап системной БД + всех персональных БД
scripts/cleanup.py	Без изменений
docker-compose.yml	Без изменений (один PG, volume pg_data)
templates/	Новые: admin/users.html, admin/user_detail.html, admin/user_db.html, admin/audit.html, admin/system_settings.html
tests/	Новые: test_multiuser_isolation.py, test_limits.py, test_roles.py, test_migration.py
10.1. Новые файлы
text
app/
├── limits.py                # check_limit_before_send(), check_and_reset_limit(), reset_limit_manually()
├── audit.py                 # log_admin_action(), export_audit(format)
├── models/
│   └── statistics.py        # работа с user_statistics
└── api/
    └── admin.py             # /api/admin/*

scripts/
└── migrate_to_multiuser.py  # миграция существующей БД

templates/admin/
├── users.html
├── user_detail.html
├── user_db.html
├── audit.html
└── system_settings.html
11. Миграция (обязательный раздел)
11.1. Сценарий
Бэкап: pg_dump forwarding_db > backups/pre_migration_YYYYMMDD_HHMMSS.sql.

Создать forwarding_system и применить схему.

Перенести web_users → system_users:

Первый по created_at → role='main_admin'.

Остальные → role='user'.

Сгенерировать db_name = f"forwarding_user_{id}".

Перенести telegram_contact.

Для каждого пользователя создать персональную БД со схемой.

Перенести данные из forwarding_db в персональную БД первого главного админа:

channel_messages, target_channels, bot_settings, telegram_sessions, sent_messages, error_notifications, daily_stats, bot_logs, source_channels.

Заполнить user_statistics агрегатами из перенесённых данных.

Общие настройки (api_id, api_hash, timezone, max_media_size) перенести в system_settings.

Переименовать forwarding_db → forwarding_db_legacy (не удалять).

Записать в admin_audit_log (action='migration').

11.2. Требования
Идемпотентность (повторный запуск не ломает).

Логирование каждого шага в logs/migration.log.

При ошибке — остановка, forwarding_db не переименовывается.

Запуск: docker compose exec -T app python scripts/migrate_to_multiuser.py.

12. install.sh (дополнения)
Дополнительно спрашивает:

Логин/пароль первого главного админа (MAIN_ADMIN_USERNAME, MAIN_ADMIN_PASSWORD).

DEFAULT_MONTHLY_LIMIT (подсказка в форме; лимит всегда спрашивается вручную).

После создания системной БД:

Создаёт первого main_admin.

Создаёт его персональную БД.

Режим обновления: если forwarding_db уже существует — предлагает запустить migrate_to_multiuser.py.

13. .env.example (дополнения)
env
# Системная БД
SYSTEM_DB=forwarding_system

# Первый главный админ
MAIN_ADMIN_USERNAME=admin
MAIN_ADMIN_PASSWORD=change_me

# Подсказка для формы создания (лимит всё равно спрашивается вручную)
DEFAULT_MONTHLY_LIMIT=0
14. Критерии приёмки (доработка)
Миграция существующей forwarding_db в мультипользовательскую схему проходит без потери данных; forwarding_db сохраняется как forwarding_db_legacy.

При создании пользователя автоматически создаётся персональная БД с полной схемой.

Пользователь видит только свои данные; не видит других.

Несколько главных админов видят список пользователей, статистику, лимиты, настройки.

Создание/удаление пользователей — с бэкапом БД при удалении (бэкапы бессрочно).

Статистика (входы, загружено, отправлено, ошибки) обновляется при каждой операции.

Лимит поддерживает day_of_month и interval_days; при исчерпании — блокировка, баннер в UI, уведомление в Telegram.

Ручной сброс лимита доступен главному админу.

Главный админ может просматривать и править БД пользователя; все правки — в аудите.

Аудит с фильтрами и экспортом в CSV и JSON (обе кнопки).

Лимит при создании пользователя всегда спрашивается вручную (значение по умолчанию — подсказка).

install.sh создаёт первого главного админа и его персональную БД.

Остальные главные админы создаются через UI с ролью main_admin.

Существующие функции (загрузка, отправка, отчёты, редактор БД, замена текста, очередь, FloodWait) работают в контексте текущего пользователя без регрессий.

Тесты: существующие 49 (хост) / 37 (контейнер) проходят; добавлены тесты на изоляцию, лимиты, роли, миграцию.

15. Статус
Все уточняющие вопросы закрыты:

№	Вопрос	Ответ
1	Уведомление пользователю о правке БД	Нет
2	Формат экспорта аудита	CSV и JSON (оба)
3	Остальные main_admin через UI	Да
4	Лимит при создании	Всегда спрашивать вручную
5	Срок хранения бэкапов	Бессрочно
ТЗ на доработку скорректировано с учётом текущей реализации и готово к передаче в разработку.