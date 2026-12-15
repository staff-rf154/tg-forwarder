const ROLE_LABELS = {
    main_admin: 'Главный администратор',
    user: 'Пользователь',
};

const LIMIT_TYPE_LABELS = {
    day_of_month: 'День месяца',
    interval_days: 'Интервал дней',
};

const STATUS_LABELS = {
    loaded: 'Загружено',
    edit: 'На редактировании',
    for_sending: 'К отправке',
    sent: 'Отправлено',
    error: 'Ошибка',
};

const ACTION_LABELS = {
    create_user: 'Создание пользователя',
    delete_user: 'Удаление пользователя',
    set_limit: 'Изменение лимита',
    reset_limit: 'Сброс лимита',
    toggle_user: 'Включение или отключение',
    edit_user_db: 'Изменение БД пользователя',
    update_settings: 'Изменение системных настроек',
    update_ssl: 'Обновление SSL-сертификата',
    restart_app: 'Перезапуск приложения',
    migration: 'Миграция данных',
    login_failed: 'Неудачный вход',
};

const DETAIL_LABELS = {
    username: 'Логин',
    role: 'Роль',
    monthly_limit: 'Лимит',
    limit_type: 'Тип периода',
    limit_reset_day: 'День сброса',
    limit_interval_days: 'Интервал, дней',
    is_active: 'Активен',
    ip: 'IP-адрес',
    table: 'Таблица',
    record_id: 'Запись',
    field: 'Поле',
    old_value: 'Было',
    new_value: 'Стало',
    deleted_ids: 'Удалённые записи',
    deleted: 'Удалено записей',
    find: 'Найти',
    replace: 'Заменить',
    end_only: 'Только в конце',
    updated: 'Обновлено',
    changed: 'Изменено',
    size: 'Размер, байт',
    mime: 'Тип файла',
    users: 'Пользователей',
    legacy_db: 'Старая БД',
    source_db: 'Исходная БД',
    tables: 'Таблицы',
    action: 'Операция',
    cert_subject: 'Сертификат',
    fingerprint: 'Отпечаток SHA-256',
    backup: 'Резервная копия',
    source_chat: 'Источник',
    target_channel: 'Получатель',
    count: 'Сообщений',
};

function escapeHtml(value) {
    return String(value == null ? '' : value)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function roleLabel(value) {
    return ROLE_LABELS[value] || value || '—';
}

function limitTypeLabel(value) {
    return LIMIT_TYPE_LABELS[value] || value || '—';
}

function statusLabel(value) {
    return STATUS_LABELS[value] || value || '—';
}

function actionLabel(value) {
    return ACTION_LABELS[value] || value || '—';
}

function formatDateTime(value) {
    if (!value) return '—';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleString('ru-RU', {
        day: '2-digit',
        month: '2-digit',
        year: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
    });
}

function formatDate(value) {
    if (!value) return '—';
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return String(value);
    return date.toLocaleDateString('ru-RU');
}

function formatDetailValue(key, value) {
    if (value === true) return 'да';
    if (value === false) return 'нет';
    if (value == null || value === '') return '—';
    if (key === 'role') return roleLabel(value);
    if (key === 'limit_type') return limitTypeLabel(value);
    if (key === 'field') return { caption: 'Текст', status: 'Статус', media: 'Медиа' }[value] || value;
    if (key === 'action' && value === 'replace_text') return 'Замена текста';
    if (Array.isArray(value)) return value.join(', ');
    if (typeof value === 'object') {
        return Object.entries(value)
            .map(([k, v]) => `${DETAIL_LABELS[k] || k}: ${formatDetailValue(k, v)}`)
            .join('; ');
    }
    return String(value);
}

function renderDetails(details) {
    if (!details || !Object.keys(details).length) {
        return '<span class="muted">—</span>';
    }
    const rows = Object.entries(details)
        .map(([key, value]) => `
            <div class="audit-detail-row">
                <span class="audit-detail-key">${escapeHtml(DETAIL_LABELS[key] || key)}</span>
                <span class="audit-detail-value">${escapeHtml(formatDetailValue(key, value))}</span>
            </div>`)
        .join('');
    return `<div class="audit-details">${rows}</div>`;
}

async function apiRequest(url, options = {}) {
    const response = await fetch(url, { credentials: 'same-origin', ...options });
    if (response.status === 401) {
        window.location.href = '/login';
        throw new Error('Требуется авторизация');
    }
    const contentType = response.headers.get('content-type') || '';
    const data = contentType.includes('application/json')
        ? await response.json()
        : await response.text();
    if (!response.ok) {
        const message = (data && data.error) || 'Ошибка запроса';
        const details = data && data.details ? `: ${data.details}` : '';
        notify(message + details, 'error');
        throw new Error(message);
    }
    return data;
}

function apiGet(url) {
    return apiRequest(url);
}

function apiPost(url, body) {
    if (body instanceof FormData) {
        return apiRequest(url, { method: 'POST', body });
    }
    return apiRequest(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body || {}),
    });
}

function notify(text, type = 'success') {
    const area = document.getElementById('flash-area') || document.body;
    const block = document.createElement('div');
    block.className = `flash flash-${type}`;
    block.textContent = text;
    area.appendChild(block);
    setTimeout(() => block.remove(), 5000);
}

async function refreshBotBanner() {
    const banner = document.getElementById('bot-stopped-banner');
    if (!banner) return;
    try {
        const status = await apiGet('/api/status');
        banner.classList.toggle('hidden', !!status.running);
    } catch (e) {
        // статус недоступен — баннер не трогаем
    }
}

window.refreshBotBanner = refreshBotBanner;
if (document.getElementById('bot-stopped-banner')) {
    refreshBotBanner();
    setInterval(refreshBotBanner, 15000);
}
