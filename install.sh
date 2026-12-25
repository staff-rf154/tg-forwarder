#!/usr/bin/env bash
set -euo pipefail

# Интерактивная установка Telegram Forwarding Bot (только HTTPS)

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
            echo "Переменные: HTTPS_PORT, SSL_MODE=selfsigned|files,"
            echo "SSL_HOSTNAME, SSL_CERT_PATH, SSL_KEY_PATH"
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

ask_port() {
    local prompt="$1" default="$2" value
    while true; do
        value=$(ask_int "$prompt" "$default")
        if (( value >= 1 && value <= 65535 )); then
            echo "$value"
            return
        fi
        warn "Порт должен быть от 1 до 65535"
        [[ "$NON_INTERACTIVE" -eq 1 ]] && exit 1
    done
}

set_env_key() {
    local key="$1" value="$2"
    if grep -q "^${key}=" "$ENV_FILE"; then
        sed -i "s|^${key}=.*|${key}=${value}|" "$ENV_FILE"
    else
        echo "${key}=${value}" >> "$ENV_FILE"
    fi
}

ssl_pair_valid() {
    local cert="$1" key="$2"
    python3 - "$cert" "$key" <<'PY' >/dev/null 2>&1
import ssl
import sys

context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(sys.argv[1], sys.argv[2])
PY
}

default_ssl_name() {
    local ip
    ip=$(hostname -I 2>/dev/null | awk '{print $1}')
    if [[ -n "$ip" ]]; then
        echo "$ip"
        return
    fi
    hostname -f 2>/dev/null || hostname
}

add_san_name() {
    local value="$1" san="$2"
    [[ -z "$value" ]] && { echo "$san"; return; }
    if [[ "$value" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
        echo "${san},IP:${value}"
    else
        echo "${san},DNS:${value}"
    fi
}

generate_self_signed() {
    local name="$1"
    local san="DNS:localhost,IP:127.0.0.1"
    san=$(add_san_name "$name" "$san")
    san=$(add_san_name "$(hostname -f 2>/dev/null || true)" "$san")
    san=$(add_san_name "$(hostname -I 2>/dev/null | awk '{print $1}')" "$san")

    need openssl
    mkdir -p "$SSL_DIR"
    local cnf="$SSL_DIR/openssl.cnf"
    cat > "$cnf" <<CNF
[req]
distinguished_name = dn
x509_extensions = v3_req
prompt = no
[dn]
CN = $name
[v3_req]
subjectAltName = $san
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
CNF
    openssl req -x509 -nodes -newkey rsa:2048 -sha256 -days 825 \
        -keyout "$SSL_DIR/server.key" -out "$SSL_DIR/server.crt" \
        -config "$cnf"
    rm -f "$cnf"
    SSL_SELF_SIGNED=1
    ok "Самоподписанный сертификат создан: CN=$name"
}

backup_ssl() {
    local stamp
    stamp=$(date +%Y%m%d_%H%M%S)
    if [[ -f "$SSL_DIR/server.crt" || -f "$SSL_DIR/server.key" ]]; then
        mkdir -p "$SSL_DIR/backups/$stamp"
        chmod 700 "$SSL_DIR/backups" "$SSL_DIR/backups/$stamp"
        [[ -f "$SSL_DIR/server.crt" ]] && cp -p "$SSL_DIR/server.crt" "$SSL_DIR/backups/$stamp/"
        [[ -f "$SSL_DIR/server.key" ]] && cp -p "$SSL_DIR/server.key" "$SSL_DIR/backups/$stamp/"
    fi
}

install_cert_files() {
    local src_cert="$1" src_key="$2"
    [[ -r "$src_cert" ]] || { err "Не читается сертификат: $src_cert"; exit 1; }
    [[ -r "$src_key" ]] || { err "Не читается ключ: $src_key"; exit 1; }

    mkdir -p "$SSL_DIR"
    local tmp_cert="$SSL_DIR/.install.crt"
    local tmp_key="$SSL_DIR/.install.key"
    install -m 644 "$src_cert" "$tmp_cert"
    install -m 600 "$src_key" "$tmp_key"
    if ! ssl_pair_valid "$tmp_cert" "$tmp_key"; then
        rm -f "$tmp_cert" "$tmp_key"
        err "Сертификат и ключ не подходят друг другу"
        exit 1
    fi
    backup_ssl
    mv "$tmp_cert" "$SSL_DIR/server.crt"
    mv "$tmp_key" "$SSL_DIR/server.key"
    SSL_SELF_SIGNED=0
    ok "Указанный сертификат установлен"
}

configure_https() {
    HTTPS_PORT=$(ask_port "Порт HTTPS" "${HTTPS_PORT:-8443}")
    SSL_DIR="ssl"
    mkdir -p "$SSL_DIR"
    chmod 700 "$SSL_DIR"

    local need_cert=1
    if [[ -s "$SSL_DIR/server.crt" && -s "$SSL_DIR/server.key" ]] \
        && ssl_pair_valid "$SSL_DIR/server.crt" "$SSL_DIR/server.key"; then
        info "Найден действующий сертификат: $SSL_DIR/server.crt"
        need_cert=0
        if [[ "$NON_INTERACTIVE" -eq 0 ]]; then
            read -r -p "Заменить сертификат? [y/N]: " replace_answer
            case "$replace_answer" in
                y|Y|yes|YES) need_cert=1 ;;
            esac
        fi
    fi

    if [[ "$need_cert" -eq 1 ]]; then
        if [[ "$NON_INTERACTIVE" -eq 1 ]]; then
            SSL_MODE="${SSL_MODE:-selfsigned}"
        else
            local mode_answer
            read -r -p "Сертификат: [1] самоподписанный, [2] указать файлы [1]: " mode_answer
            case "${mode_answer:-1}" in
                2) SSL_MODE="files" ;;
                *) SSL_MODE="selfsigned" ;;
            esac
        fi
        case "$SSL_MODE" in
            files)
                local cert_path key_path
                cert_path=$(ask_required "Путь к сертификату (PEM)" "${SSL_CERT_PATH:-}")
                key_path=$(ask_required "Путь к закрытому ключу (PEM)" "${SSL_KEY_PATH:-}")
                install_cert_files "$cert_path" "$key_path"
                ;;
            selfsigned)
                local ssl_name
                ssl_name=$(ask "Домен или IP для сертификата" \
                    "${SSL_HOSTNAME:-$(default_ssl_name)}")
                backup_ssl
                generate_self_signed "$ssl_name"
                ;;
            *)
                err "Неизвестный SSL_MODE: $SSL_MODE (ожидается selfsigned или files)"
                exit 1
                ;;
        esac
    fi

    chmod 700 "$SSL_DIR"
    chmod 600 "$SSL_DIR/server.key"
    chmod 644 "$SSL_DIR/server.crt"
    set_env_key "HTTPS_ENABLED" "true"
    set_env_key "HTTPS_PORT" "$HTTPS_PORT"
    set_env_key "SSL_CERT_FILE" "ssl/server.crt"
    set_env_key "SSL_KEY_FILE" "ssl/server.key"
}

info "Проверка окружения"
need docker
need python3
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

    cat > "$ENV_FILE" <<ENVEOF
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

# Приложение (доступ только по HTTPS)
HTTPS_ENABLED=true
HTTPS_PORT=${HTTPS_PORT:-8443}
SSL_CERT_FILE=ssl/server.crt
SSL_KEY_FILE=ssl/server.key
TIMEZONE=$TIMEZONE
SECRET_KEY=$SECRET_KEY
MAX_MEDIA_SIZE=10485760

# Мультипользовательский режим
SYSTEM_DB=$SYSTEM_DB
MAIN_ADMIN_USERNAME=$MAIN_ADMIN_USERNAME
MAIN_ADMIN_PASSWORD=$MAIN_ADMIN_PASSWORD
DEFAULT_MONTHLY_LIMIT=$DEFAULT_MONTHLY_LIMIT
ENVEOF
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

info "Настройка HTTPS"
SSL_SELF_SIGNED=0
configure_https
chmod 600 "$ENV_FILE"

info "Сборка образов"
docker compose build

info "Запуск PostgreSQL"
docker compose up -d db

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

info "Инициализация БД"
docker compose run --rm --no-deps app python init_db.py

info "Запуск приложения"
docker compose up -d

info "Ожидание готовности приложения"
app_ready=0
for _ in $(seq 1 30); do
    if python3 - "$HTTPS_PORT" <<'PY' >/dev/null 2>&1
import ssl
import sys
import urllib.request

context = ssl._create_unverified_context()
with urllib.request.urlopen(
    f"https://127.0.0.1:{sys.argv[1]}/login", context=context, timeout=3
) as response:
    sys.exit(0 if response.status == 200 else 1)
PY
    then
        app_ready=1
        break
    fi
    sleep 1
done
if [[ "$app_ready" -eq 1 ]]; then
    ok "Приложение готово"
else
    warn "Приложение ещё запускается, проверьте: docker compose logs app"
fi

echo
ok "Установка завершена"
echo -e "  URL:        ${GREEN}https://localhost:${HTTPS_PORT}${NC}"
echo -e "  Логин:      ${GREEN}${MAIN_ADMIN_USERNAME}${NC}"
if [[ -n "${MAIN_ADMIN_PASSWORD:-}" ]]; then
    echo -e "  Пароль:     ${GREEN}${MAIN_ADMIN_PASSWORD}${NC}"
fi
if [[ "$SSL_SELF_SIGNED" -eq 1 ]]; then
    warn "Используется самоподписанный сертификат: браузер покажет предупреждение."
    warn "Заменить сертификат можно в разделе «Настройки → HTTPS и сертификат» под главным админом."
fi
echo
echo "Команды:"
echo "  Логи приложения: docker compose logs -f app"
echo "  Логи БД:         docker compose logs -f db"
echo "  Остановка:       docker compose down"
