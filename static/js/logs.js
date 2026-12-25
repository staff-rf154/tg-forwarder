const logState = { tab: 'logs', page: 1, per_page: 50, total: 0 };

const esc = (value) => String(value == null ? '' : value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');

const fmtDate = (value) => {
    if (!value) return '';
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString('ru-RU');
};

const LEVEL_LABELS = { INFO: 'Информация', WARNING: 'Предупреждение', ERROR: 'Ошибка' };
const levelLabel = (value) => LEVEL_LABELS[value] || value || '—';

const contextText = (context) => {
    if (!context) return '';
    try {
        return JSON.stringify(context, null, 0);
    } catch (e) {
        return String(context);
    }
};

function filterParams() {
    const params = new URLSearchParams();
    params.set('page', logState.page);
    params.set('per_page', logState.per_page);
    const level = document.getElementById('log-level').value;
    const query = document.getElementById('log-query').value.trim();
    const dateFrom = document.getElementById('log-date-from').value;
    const dateTo = document.getElementById('log-date-to').value;
    if (level) params.set('level', level);
    if (query) params.set('q', query);
    if (dateFrom) params.set('date_from', dateFrom);
    if (dateTo) params.set('date_to', dateTo);
    return params;
}

function setHeaders(columns) {
    document.getElementById('logs-head').innerHTML =
        '<tr>' + columns.map(c => `<th>${c}</th>`).join('') + '</tr>';
}

function renderRows(columns, rows, build) {
    const tbody = document.getElementById('logs-body');
    if (!rows.length) {
        tbody.innerHTML = `<tr><td colspan="${columns.length}" class="muted">Записей нет</td></tr>`;
        return;
    }
    tbody.innerHTML = rows.map(row => '<tr>' + build(row)
        .map((cell, index) => `<td data-label="${esc(columns[index] || '')}">${cell}</td>`)
        .join('') + '</tr>').join('');
}

function renderPagination() {
    const pages = Math.max(1, Math.ceil(logState.total / logState.per_page));
    document.getElementById('log-page-info').textContent =
        `Страница ${logState.page} из ${pages} (всего ${logState.total})`;
}

async function loadLogs() {
    const data = await apiGet('/api/logs?' + filterParams().toString());
    logState.total = data.total;
    const columns = ['Время', 'Уровень', 'Событие', 'Контекст'];
    setHeaders(columns);
    renderRows(columns, data.records, row => [
        esc(fmtDate(row.created_at)),
        `<span class="badge badge-${(row.level || '').toLowerCase()}">${esc(levelLabel(row.level))}</span>`,
        esc(row.message),
        `<span class="log-context">${esc(contextText(row.context))}</span>`,
    ]);
    renderPagination();
}

function hasAdminAudit() {
    return !!document.getElementById('audit-filters');
}

function auditFilterParams() {
    const params = new URLSearchParams();
    params.set('page', logState.page);
    params.set('per_page', logState.per_page);
    const values = {
        action: document.getElementById('f-action')?.value || '',
        admin_id: document.getElementById('f-admin')?.value.trim() || '',
        target_user_id: document.getElementById('f-target')?.value.trim() || '',
        date_from: document.getElementById('f-from')?.value || '',
        date_to: document.getElementById('f-to')?.value || '',
    };
    Object.entries(values).forEach(([key, value]) => {
        if (value) params.set(key, value);
    });
    return params;
}

function updateAuditExport() {
    const csv = document.getElementById('btn-csv');
    const json = document.getElementById('btn-json');
    if (!csv || !json) return;
    const params = auditFilterParams();
    params.delete('page');
    params.delete('per_page');
    params.set('format', 'csv');
    csv.href = `/api/admin/audit/export?${params.toString()}`;
    params.set('format', 'json');
    json.href = `/api/admin/audit/export?${params.toString()}`;
}

async function loadAdminAudit() {
    const data = await apiGet('/api/admin/audit?' + auditFilterParams().toString());
    logState.total = data.total || 0;
    const columns = ['ID', 'Время', 'Администратор', 'Действие', 'Пользователь', 'Детали'];
    setHeaders(columns);
    renderRows(columns, data.records || [], row => {
        const admin = row.admin_username
            ? row.admin_username
            : (row.admin_id ? `ID ${row.admin_id}` : '—');
        const target = row.target_username
            ? row.target_username
            : (row.target_user_id ? `ID ${row.target_user_id}` : '—');
        return [
            esc(row.id),
            esc(fmtDate(row.created_at)),
            esc(admin),
            esc(typeof actionLabel === 'function' ? actionLabel(row.action) : (row.action || '—')),
            esc(target),
            renderDetails(row.details),
        ];
    });
    renderPagination();
    updateAuditExport();
}

async function loadAudit() {
    if (hasAdminAudit()) return await loadAdminAudit();
    const params = filterParams();
    params.set('audit', '1');
    const data = await apiGet('/api/logs?' + params.toString());
    logState.total = data.total;
    const columns = ['Время', 'Пользователь', 'Действие', 'Детали'];
    setHeaders(columns);
    renderRows(columns, data.records, row => {
        const ctx = row.context || {};
        const details = { ...ctx };
        delete details.user;
        delete details.audit;
        return [
            esc(fmtDate(row.created_at)),
            esc(ctx.user || '—'),
            esc(row.message),
            `<span class="log-context">${esc(contextText(details))}</span>`,
        ];
    });
    renderPagination();
}

async function loadSent() {
    const params = filterParams();
    const query = document.getElementById('log-query').value.trim();
    if (query) params.set('q', query); else params.delete('q');
    const data = await apiGet('/api/logs/sent?' + params.toString());
    logState.total = data.total;
    const columns = ['Время', 'Запись', 'Источник', 'Получатель', 'Статус', 'Ошибка', 'Текст'];
    setHeaders(columns);
    renderRows(columns, data.records, row => [
        esc(fmtDate(row.sent_at)),
        esc(row.message_record_id),
        esc(row.source_chat || '—'),
        esc(row.target_channel || '—'),
        `<span class="badge badge-${row.status === 'success' ? 'sent' : 'error'}">${row.status === 'success' ? 'Успешно' : 'Ошибка'}</span>`,
        esc(row.error_text),
        esc(row.caption),
    ]);
    renderPagination();
}

async function loadErrors() {
    const params = filterParams();
    const query = document.getElementById('log-query').value.trim();
    if (query) params.set('q', query); else params.delete('q');
    const data = await apiGet('/api/logs/errors?' + params.toString());
    logState.total = data.total;
    const columns = ['Время', 'Запись', 'Источник', 'Получатель', 'Тип', 'Ошибка', 'Текст'];
    setHeaders(columns);
    renderRows(columns, data.records, row => [
        esc(fmtDate(row.notified_at)),
        esc(row.message_record_id),
        esc(row.source_chat || '—'),
        esc(row.target_channel || '—'),
        esc(row.error_type),
        esc(row.error_text),
        esc(row.caption),
    ]);
    renderPagination();
}

async function loadTab() {
    try {
        if (logState.tab === 'sent') return await loadSent();
        if (logState.tab === 'errors') return await loadErrors();
        if (logState.tab === 'audit') return await loadAudit();
        return await loadLogs();
    } catch (e) {
        console.error(e);
    }
}

function setTab(tab) {
    logState.tab = tab;
    logState.page = 1;
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.classList.toggle('tab-active', btn.dataset.tab === tab);
    });
    const auditFilters = document.getElementById('audit-filters');
    const logFilters = document.getElementById('log-filters');
    if (auditFilters) {
        const showAudit = tab === 'audit';
        auditFilters.classList.toggle('hidden', !showAudit);
        if (logFilters) logFilters.classList.toggle('hidden', showAudit);
    }
    loadTab();
}

document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.onclick = () => setTab(btn.dataset.tab);
});

document.getElementById('btn-log-apply').onclick = () => {
    logState.page = 1;
    loadTab();
};
const auditApply = document.getElementById('btn-filter');
if (auditApply) {
    auditApply.onclick = () => {
        logState.page = 1;
        loadTab();
    };
}
document.getElementById('btn-log-reset').onclick = () => {
    if (hasAdminAudit() && logState.tab === 'audit') {
        ['f-action', 'f-admin', 'f-target', 'f-from', 'f-to'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.value = '';
        });
    } else {
        document.getElementById('log-level').value = '';
        document.getElementById('log-query').value = '';
        document.getElementById('log-date-from').value = '';
        document.getElementById('log-date-to').value = '';
    }
    logState.page = 1;
    loadTab();
};
document.getElementById('log-prev').onclick = () => {
    if (logState.page > 1) { logState.page--; loadTab(); }
};
document.getElementById('log-next').onclick = () => {
    const pages = Math.max(1, Math.ceil(logState.total / logState.per_page));
    if (logState.page < pages) { logState.page++; loadTab(); }
};
document.getElementById('log-query').onkeydown = (e) => {
    if (e.key === 'Enter') { logState.page = 1; loadTab(); }
};

const initialTab = new URLSearchParams(window.location.search).get('tab');
if (initialTab && document.querySelector(`.tab-btn[data-tab="${initialTab}"]`)) {
    setTab(initialTab);
} else {
    loadTab();
}
