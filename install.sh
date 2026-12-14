#!/usr/bin/env bash
set -euo pipefail

# Интерактивная установка Telegram Forwarding Bot v4.0

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

info() { echo -e "${BLUE}[INFO]${NC} $*"; }
ok() { echo -e "${GREEN}[OK]${NC} $*"; }
warn() { echo -e "${YELLOW}[WARN]${NC} $*" >&2; }
err() { echo -e "${RED}[ERROR]${NC} $*" >&2; }

NON_INTERACTIVE=0
for arg in "$@"; do
    case "$arg" in
        --non-interactive) NON_INTERACTIVE=1 ;;
        -h|--help)
            echo "Использование: $0 [--non-interactive]"
            exit 0
            ;;
    esac
done

need() {
    if ! command -v "$1" >/dev/null 2>&1; then
        err "Не найдена команда: $1"
        exit 1
    fi
}

gen_secret() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 32
    else
        head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n'
    fi
}

gen_password() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -base64 24 | tr -d '\n' | tr '/+=' 'abc'
    else
        head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n'
    fi
}

ask() {
    local prompt="$1" default="$2" value
    if [[ "$NON_INTERACTIVE" -eq 1 ]]; then
        echo "$default"
        return
    fi
    read -r -p "$prompt [$default]: " value
    echo "${value:-$default}"
}

ask_required() {
    local prompt="$1" default="${2:-}" value
    while true; do
        if [[ "$NON_INTERACTIVE" -eq 1 ]]; then
            value="$default"
        else
            read -r -p "$prompt: " value
            value="${value:-$default}"
        fi
        if [[ -n "$value" ]]; then
            echo "$value"
            return
        fi
        warn "Значение не может быть пустым"
        [[ "$NON_INTERACTIVE" -eq 1 ]] && exit 1
    done
}

ask_int() {
    local prompt="$1" default="$2" value
    while true; do
        if [[ "$NON_INTERACTIVE" -eq 1 ]]; then
            value="$default"
        else
            read -r -p "$prompt [$default]: " value
            value="${value:-$default}"
        fi
        if [[ "$value" =~ ^[0-9]+$ ]]; then
            echo "$value"
            return
        fi
        warn "Введите число"
        [[ "$NON_INTERACTIVE" -eq 1 ]] && exit 1
    done
}

info "Проверка окружения"
need docker
if ! docker compose version >/dev/null 2>&1; then
    err "Не найден docker compose (v2)"
    exit 1
fi
ok "docker и docker compose доступны"

cd "$(dirname "$0")"

ENV_FILE=".env"
if [[ -f "$ENV_FILE" ]]; then
    if [[ "$NON_INTERACTIVE" -eq 1 ]]; then
        warn ".env уже существует, перезапись отключена в non-interactive режиме"
        OVERWRITE=0
    else
        read -r -p ".env уже существует. Перезаписать? [y/N]: " answer
        case "$answer" in
            y|Y|yes|YES) OVERWRITE=1 ;;
            *) OVERWRITE=0 ;;
        esac
    fi
else
    OVERWRITE=1
fi

if [[ "$OVERWRITE" -eq 1 ]]; then
    info "Введите параметры установки"

    API_ID=$(ask_int "API_ID (Telegram)" "${API_ID:-}")
    API_HASH=$(ask_required "API_HASH" "${API_HASH:-}")
    ADMIN_CHAT_ID=$(ask_int "ADMIN_CHAT_ID" "${ADMIN_CHAT_ID:-0}")
    APP_PORT=$(ask_int "Порт приложения (APP_PORT)" "${APP_PORT:-8000}")
    TIMEZONE=$(ask "TIMEZONE" "${TIMEZONE:-Europe/Moscow}")
    if ! python3 -c "from zoneinfo import ZoneInfo; ZoneInfo('$TIMEZONE')" >/dev/null 2>&1; then
        err "Некорректный часовой пояс: $TIMEZONE"
        exit 1
    fi

    POSTGRES_USER=$(ask "POSTGRES_USER" "${POSTGRES_USER:-forwarder}")
    POSTGRES_PASSWORD=$(ask "POSTGRES_PASSWORD (пусто — сгенерировать)" "${POSTGRES_PASSWORD:-}")
    if [[ -z "$POSTGRES_PASSWORD" ]]; then
        POSTGRES_PASSWORD=$(gen_password)
        info "Пароль PostgreSQL сгенерирован"
    fi
    POSTGRES_DB=$(ask "POSTGRES_DB" "${POSTGRES_DB:-forwarding_db}")

    SYSTEM_DB=$(ask "SYSTEM_DB (системная БД)" "${SYSTEM_DB:-forwarding_system}")
    MAIN_ADMIN_USERNAME=$(ask "MAIN_ADMIN_USERNAME (первый главный админ)" "${MAIN_ADMIN_USERNAME:-${INIT_ADMIN_USERNAME:-admin}}")
    MAIN_ADMIN_PASSWORD=$(ask "MAIN_ADMIN_PASSWORD (пусто — сгенерировать)" "${MAIN_ADMIN_PASSWORD:-${INIT_ADMIN_PASSWORD:-}}")
    if [[ -z "$MAIN_ADMIN_PASSWORD" ]]; then
        MAIN_ADMIN_PASSWORD=$(gen_password)
        info "Пароль главного администратора сгенерирован"
    fi
    DEFAULT_MONTHLY_LIMIT=$(ask_int "DEFAULT_MONTHLY_LIMIT (подсказка, 0 — без лимита)" "${DEFAULT_MONTHLY_LIMIT:-0}")

    SECRET_KEY=$(gen_secret)

    cat > "$ENV_FILE" <<EOF
# Telegram
API_ID=$API_ID
API_HASH=$API_HASH
ADMIN_CHAT_ID=$ADMIN_CHAT_ID
ADMIN_NOTIFY_ENABLED=true

# PostgreSQL
POSTGRES_HOST=db
POSTGRES_PORT=5432
POSTGRES_USER=$POSTGRES_USER
POSTGRES_PASSWORD=$POSTGRES_PASSWORD
POSTGRES_DB=$POSTGRES_DB

# Приложение
APP_PORT=$APP_PORT
TIMEZONE=$TIMEZONE
SECRET_KEY=$SECRET_KEY
MAX_MEDIA_SIZE=10485760

# Мультипользовательский режим
SYSTEM_DB=$SYSTEM_DB
MAIN_ADMIN_USERNAME=$MAIN_ADMIN_USERNAME
MAIN_ADMIN_PASSWORD=$MAIN_ADMIN_PASSWORD
DEFAULT_MONTHLY_LIMIT=$DEFAULT_MONTHLY_LIMIT
EOF
    chmod 600 "$ENV_FILE"
    ok "Файл .env создан"
else
    info "Используется существующий .env"
    # shellcheck disable=SC1091
    set -a
    source "$ENV_FILE"
    set +a
    MAIN_ADMIN_USERNAME="${MAIN_ADMIN_USERNAME:-${INIT_ADMIN_USERNAME:-admin}}"
    MAIN_ADMIN_PASSWORD="${MAIN_ADMIN_PASSWORD:-${INIT_ADMIN_PASSWORD:-}}"
    SYSTEM_DB="${SYSTEM_DB:-forwarding_system}"
    DEFAULT_MONTHLY_LIMIT="${DEFAULT_MONTHLY_LIMIT:-0}"
fi

info "Сборка и запуск контейнеров"
docker compose up -d --build

info "Ожидание готовности PostgreSQL"
DB_CONTAINER=$(docker compose ps -q db)
for _ in $(seq 1 60); do
    status=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}starting{{end}}' "$DB_CONTAINER" 2>/dev/null || echo "unknown")
    if [[ "$status" == "healthy" ]]; then
        ok "PostgreSQL готов"
        break
    fi
    sleep 2
done
if [[ "${status:-}" != "healthy" ]]; then
    err "PostgreSQL не стал healthy за отведённое время"
    docker compose logs db
    exit 1
fi

if [[ "$NON_INTERACTIVE" -eq 0 ]]; then
    read -r -p "Выполнить миграцию существующей forwarding_db в мультирежим (если есть)? [y/N]: " MIGRATE_ANSWER
else
    MIGRATE_ANSWER="n"
fi
case "$MIGRATE_ANSWER" in
    y|Y|yes|YES)
        info "Запуск миграции в мультипользовательский режим"
        docker compose exec -T app python scripts/migrate_to_multiuser.py
        ;;
    *)
        info "Инициализация БД"
        docker compose exec -T app python init_db.py
        ;;
esac

echo
ok "Установка завершена"
echo -e "  URL:        ${GREEN}http://localhost:${APP_PORT:-8000}${NC}"
echo -e "  Логин:      ${GREEN}${MAIN_ADMIN_USERNAME}${NC}"
if [[ -n "${MAIN_ADMIN_PASSWORD:-}" ]]; then
    echo -e "  Пароль:     ${GREEN}${MAIN_ADMIN_PASSWORD}${NC}"
fi
echo
echo "Команды:"
echo "  Логи приложения: docker compose logs -f app"
echo "  Логи БД:         docker compose logs -f db"
echo "  Остановка:       docker compose down"
