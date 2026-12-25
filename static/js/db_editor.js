let currentPage = 1;
const perPage = 20;
let selected = new Set();
let editingId = null;
let lastRecords = [];
let currentEditRecord = null;
let editMediaItems = [];
const MAX_ALBUM_MEDIA = 10;
const gallery = { id: null, prev: null, next: null, position: 0, total: 0 };

const fmtBytes = (n) => {
    if (!n) return '0 Б';
    const units = ['Б', 'КБ', 'МБ', 'ГБ'];
    let i = 0, v = n;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return v.toFixed(1) + ' ' + units[i];
};

const mediaTypeLabel = (value) => ({
    photo: 'Фото', video: 'Видео', document: 'Документ', text: 'Текст',
}[value] || value || 'Текст');

const iconFor = (record) => {
    const mime = (record.media_mime || '').toLowerCase();
    if (record.media_type === 'photo') return '/static/images/file-icons/image.svg';
    if (record.media_type === 'video') return '/static/images/file-icons/video.svg';
    if (mime.includes('pdf')) return '/static/images/file-icons/pdf.svg';
    if (mime.includes('word') || mime.includes('document')) return '/static/images/file-icons/doc.svg';
    if (mime.includes('sheet') || mime.includes('excel')) return '/static/images/file-icons/xls.svg';
    if (mime.includes('zip') || mime.includes('archive')) return '/static/images/file-icons/archive.svg';
    if (mime.startsWith('audio/')) return '/static/images/file-icons/audio.svg';
    return '/static/images/file-icons/file.svg';
};

async function loadStats() {
    try {
        const s = await apiGet('/api/db/stats');
        document.getElementById('ds-total').textContent = s.total;
        document.getElementById('ds-loaded').textContent = (s.by_status && s.by_status.loaded) || 0;
        document.getElementById('ds-sent').textContent = (s.by_status && s.by_status.sent) || 0;
        document.getElementById('ds-error').textContent = (s.by_status && s.by_status.error) || 0;
        document.getElementById('ds-edit').textContent = (s.by_status && s.by_status.edit) || 0;
        document.getElementById('ds-for-sending').textContent = (s.by_status && s.by_status.for_sending) || 0;
        document.getElementById('ds-media').textContent = s.media;
        document.getElementById('ds-size').textContent = fmtBytes(s.db_size);
    } catch (e) { console.error(e); }
}

async function loadSources() {
    try {
        const sources = await apiGet('/api/db/sources');
        const select = document.getElementById('filter-source');
        const current = select.value;
        select.innerHTML = '<option value="">Все источники</option>' +
            sources.map(s => `<option value="${s}">${s}</option>`).join('');
        select.value = current;
    } catch (e) { console.error(e); }
}

function filtersQuery() {
    const params = new URLSearchParams();
    const source = document.getElementById('filter-source').value;
    const status = document.getElementById('filter-status').value;
    const media = document.getElementById('filter-media').value;
    if (source) params.set('source', source);
    if (status) params.set('status', status);
    if (media) params.set('media_type', media);
    return params;
}

function findCriteria() {
    return {
        query: document.getElementById('search-input').value.trim(),
        source: document.getElementById('filter-source').value,
        current_status: document.getElementById('filter-status').value,
        media_type: document.getElementById('filter-media').value,
    };
}

function renderRecords(records, total = null) {
    lastRecords = records;
    const tbody = document.getElementById('records-body');
    if (!records.length) {
        tbody.innerHTML = '<tr><td colspan="10" class="muted">Записей нет</td></tr>';
    } else {
        tbody.innerHTML = records.map(r => {
            const thumb = r.has_media
                ? `<img class="thumb" src="/media/${r.id}/thumb" onerror="this.src='${iconFor(r)}'">`
                : '<span class="muted">—</span>';
            const text = escapeHtml((r.caption || '').slice(0, 80));
            const album = r.is_album ? '<span class="badge">Альбом</span> ' : '';
            const checked = selected.has(r.id) ? 'checked' : '';
            return `<tr>
                <td data-label="Выбор"><input type="checkbox" class="row-check" data-id="${r.id}" ${checked} aria-label="Выбрать запись ${r.id}"></td>
                <td data-label="ID">${escapeHtml(r.id)}</td>
                <td data-label="Источник">${escapeHtml(r.source_chat || '—')}</td>
                <td data-label="Дата сообщения">${escapeHtml(formatDateTime(r.message_date))}</td>
                <td data-label="Текст" class="caption-cell">${text || '—'}</td>
                <td data-label="Тип">${album}${escapeHtml(mediaTypeLabel(r.media_type))}</td>
                <td data-label="Превью">${thumb}</td>
                <td data-label="Статус"><span class="badge badge-${escapeHtml(r.status)}">${escapeHtml(statusLabel(r.status))}</span></td>
                <td data-label="Дата отправки">${escapeHtml(formatDate(r.scheduled_date))}</td>
                <td class="actions-cell">
                    <button class="btn btn-small" data-edit="${r.id}">Изменить</button>
                    <button class="btn btn-small btn-danger" data-remove="${r.id}">Удалить</button>
                </td>
            </tr>`;
        }).join('');
    }

    tbody.querySelectorAll('[data-edit]').forEach(btn => {
        btn.onclick = () => openEdit(Number(btn.dataset.edit));
    });
    tbody.querySelectorAll('[data-remove]').forEach(btn => {
        btn.onclick = async () => {
            if (!confirm('Удалить запись?')) return;
            await apiPost('/api/db/delete-records', { ids: [Number(btn.dataset.remove)] });
            loadRecords();
            loadStats();
        };
    });
    tbody.querySelectorAll('.row-check').forEach(cb => {
        cb.onchange = () => {
            const id = Number(cb.dataset.id);
            if (cb.checked) selected.add(id); else selected.delete(id);
        };
    });
    tbody.querySelectorAll('.thumb').forEach(img => {
        img.onclick = () => openMedia(Number(img.closest('tr').querySelector('.row-check').dataset.id));
    });

    if (total !== null) {
        const pages = Math.max(1, Math.ceil(total / perPage));
        document.getElementById('page-info').textContent = `Страница ${currentPage} из ${pages} (всего ${total})`;
    }
}

async function loadRecords() {
    const params = filtersQuery();
    params.set('page', currentPage);
    params.set('per_page', perPage);
    try {
        const data = await apiGet('/api/db/records?' + params.toString());
        renderRecords(data.records, data.total);
    } catch (e) { console.error(e); }
}

async function searchRecords() {
    const query = document.getElementById('search-input').value.trim();
    if (!query) { loadRecords(); return; }
    try {
        const data = await apiPost('/api/db/search', { query });
        renderRecords(data.records);
        document.getElementById('page-info').textContent = `Найдено: ${data.records.length}`;
    } catch (e) { console.error(e); }
}

async function fetchRecord(id) {
    return apiGet('/api/db/record/' + id);
}

function mediaPreviewHtml(item) {
    if (item.media_type === 'photo') {
        return `<img src="/media/${item.id}" alt="Фото">`;
    }
    if (item.media_type === 'video') {
        return `<video controls src="/media/${item.id}"></video>`;
    }
    return `<img class="big-icon" src="${iconFor(item)}" alt="Файл">
        <p>${escapeHtml(item.media_mime || 'файл')} — ${fmtBytes(item.media_size)}</p>
        <a class="btn" href="/media/${item.id}" target="_blank">Скачать</a>`;
}

function renderEditMedia(record) {
    const box = document.getElementById('edit-current-media');
    const removeBtn = document.getElementById('btn-remove-media');
    const items = (record && record.media_items) ? record.media_items : [];
    editMediaItems = items;
    box.classList.remove('album-media-grid');
    if (!items.length) {
        box.classList.add('muted');
        box.innerHTML = 'Медиа нет';
        removeBtn.classList.add('hidden');
        return;
    }
    box.classList.remove('muted');
    const isAlbum = !!(record && record.is_album) || items.length > 1;
    if (!isAlbum) {
        const item = items[0];
        removeBtn.classList.remove('hidden');
        box.innerHTML = mediaPreviewHtml(item);
        const zoom = box.querySelector('img:not(.big-icon), video');
        if (zoom) zoom.onclick = () => openMedia(item.id);
        return;
    }
    removeBtn.classList.add('hidden');
    box.innerHTML = `
        <div class="album-media-head muted">Медиафайлов: ${items.length} из ${MAX_ALBUM_MEDIA}</div>
        <div class="album-media-grid">
            ${items.map((item, index) => `
                <div class="edit-media-item" data-item-id="${item.id}">
                    <div class="edit-media-number muted">${index + 1}</div>
                    <div class="edit-media-preview">${mediaPreviewHtml(item)}</div>
                    <div class="edit-media-info">${escapeHtml(mediaTypeLabel(item.media_type))} · ${fmtBytes(item.media_size)}</div>
                    <div class="btn-row">
                        <label class="btn btn-small">Заменить
                            <input type="file" class="edit-media-replace" data-item-id="${item.id}" hidden>
                        </label>
                        <button class="btn btn-small btn-danger" data-remove-item="${item.id}">Удалить</button>
                    </div>
                </div>
            `).join('')}
        </div>`;
    box.querySelectorAll('[data-remove-item]').forEach(btn => {
        btn.onclick = () => removeMediaItem(Number(btn.dataset.removeItem));
    });
    box.querySelectorAll('.edit-media-preview img, .edit-media-preview video').forEach(el => {
        el.onclick = () => {
            const itemId = Number(el.closest('.edit-media-item').dataset.itemId);
            openMedia(itemId);
        };
    });
}

async function openEdit(id) {
    editingId = id;
    let record = lastRecords.find(r => r.id === id);
    if (id) {
        try { record = await fetchRecord(id); } catch (e) { /* оставляем из списка */ }
    }
    if (record && !record.media_items && record.has_media) {
        record.media_items = [{
            id: record.id, media_type: record.media_type,
            media_mime: record.media_mime, media_size: record.media_size,
            has_media: true,
        }];
    }
    currentEditRecord = record || null;
    const albumMark = record && record.is_album ? ' (альбом)' : '';
    document.getElementById('edit-title').textContent =
        id ? `Запись #${id}${albumMark}` : 'Новая запись';
    document.getElementById('edit-source').value = record ? record.source_chat : '';
    document.getElementById('edit-caption').value = record ? (record.caption || '') : '';
    document.getElementById('edit-status').value = record ? record.status : 'loaded';
    document.getElementById('edit-scheduled-date').value = record ? (record.scheduled_date || '') : '';
    document.getElementById('edit-media-type').value = record ? (record.media_type || '') : '';
    document.getElementById('edit-media').value = '';
    renderEditMedia(record);
    document.getElementById('edit-modal').classList.remove('hidden');
}

function closeEdit() {
    document.getElementById('edit-modal').classList.add('hidden');
    editingId = null;
    currentEditRecord = null;
    editMediaItems = [];
}

async function removeMediaItem(itemId) {
    if (!confirm('Удалить медиафайл?')) return;
    await apiPost('/api/db/remove-media', { id: itemId });
    if (!editingId) return;
    try {
        const record = await fetchRecord(editingId);
        currentEditRecord = record;
        renderEditMedia(record);
    } catch (e) {
        closeEdit();
    }
    notify('Медиа удалено');
    loadRecords();
    loadStats();
}

async function saveRecord() {
    const source = document.getElementById('edit-source').value.trim();
    const caption = document.getElementById('edit-caption').value;
    const status = document.getElementById('edit-status').value;
    const mediaType = document.getElementById('edit-media-type').value || null;
    const scheduledDate = document.getElementById('edit-scheduled-date').value || null;
    const fileInput = document.getElementById('edit-media');
    const newFiles = Array.from(fileInput.files || []);
    const replaceInputs = Array.from(document.querySelectorAll('.edit-media-replace'))
        .filter(input => input.files && input.files.length);
    const existingItems = editMediaItems || [];
    const isAlbum = !!(currentEditRecord && currentEditRecord.is_album);

    if (!editingId && !source) { notify('Укажите источник', 'error'); return; }

    if (newFiles.length) {
        let totalAfter;
        if (!editingId) totalAfter = newFiles.length;
        else if (isAlbum) totalAfter = existingItems.length + newFiles.length;
        else if (existingItems.length) totalAfter = newFiles.length > 1 ? newFiles.length : existingItems.length;
        else totalAfter = newFiles.length;
        if (totalAfter > MAX_ALBUM_MEDIA) {
            notify(`В одной записи можно хранить не более ${MAX_ALBUM_MEDIA} медиафайлов`, 'error');
            return;
        }
    }

    let recordId = editingId;
    if (editingId) {
        await apiPost('/api/db/update-record', {
            id: editingId, caption, status, media_type: mediaType,
            scheduled_date: scheduledDate,
        });
    } else {
        const created = await apiPost('/api/db/save-record', {
            source_chat: source, caption, status, media_type: mediaType,
            scheduled_date: scheduledDate,
        });
        recordId = created.id;
    }

    for (const input of replaceInputs) {
        const form = new FormData();
        form.append('record_id', input.dataset.itemId);
        form.append('file', input.files[0]);
        await apiPost('/api/db/add-media', form);
    }

    let hasMediaAfter = existingItems.length > 0;
    const replaceRootFirst = !!editingId && !isAlbum && existingItems.length > 0 && newFiles.length > 0;
    for (let index = 0; index < newFiles.length; index++) {
        const form = new FormData();
        form.append('record_id', recordId);
        form.append('file', newFiles[index]);
        if (replaceRootFirst && index === 0) {
            if (mediaType) form.append('media_type', mediaType);
            await apiPost('/api/db/add-media', form);
            hasMediaAfter = true;
            continue;
        }
        if (!hasMediaAfter) {
            if (mediaType) form.append('media_type', mediaType);
            await apiPost('/api/db/add-media', form);
            hasMediaAfter = true;
        } else {
            await apiPost('/api/db/add-album-media', form);
        }
    }

    closeEdit();
    notify('Сохранено');
    loadRecords();
    loadStats();
    loadSources();
}

function renderMediaBody(record) {
    const box = document.getElementById('media-preview');
    if (record.media_type === 'photo') {
        box.innerHTML = `<img src="/media/${record.id}" alt="media">`;
    } else if (record.media_type === 'video') {
        box.innerHTML = `<video controls src="/media/${record.id}"></video>`;
    } else {
        box.innerHTML = `<img class="big-icon" src="${iconFor(record)}" alt="file">
            <p>${record.media_mime || 'файл'} — ${fmtBytes(record.media_size)}</p>
            <a class="btn" href="/media/${record.id}" target="_blank">Скачать</a>`;
    }
}

async function showMedia(record) {
    gallery.id = record.id;
    renderMediaBody(record);
    document.getElementById('media-caption').textContent = record.caption || 'Без текста';
    const nav = await apiGet('/api/db/media-neighbors/' + record.id);
    gallery.prev = nav.prev_id;
    gallery.next = nav.next_id;
    gallery.position = nav.position;
    gallery.total = nav.total;
    document.getElementById('media-counter').textContent = `${nav.position} / ${nav.total}`;
    document.getElementById('media-prev').disabled = !nav.prev_id;
    document.getElementById('media-next').disabled = !nav.next_id;
}

async function openMedia(id) {
    try {
        const record = await fetchRecord(id);
        await showMedia(record);
        document.getElementById('media-modal').classList.remove('hidden');
    } catch (e) { console.error(e); }
}

async function navigateMedia(offset) {
    const target = offset < 0 ? gallery.prev : gallery.next;
    if (!target) return;
    try {
        const record = await fetchRecord(target);
        await showMedia(record);
    } catch (e) { console.error(e); }
}

document.getElementById('select-all').onchange = (event) => {
    document.querySelectorAll('.row-check').forEach(cb => {
        cb.checked = event.target.checked;
        const id = Number(cb.dataset.id);
        if (event.target.checked) selected.add(id); else selected.delete(id);
    });
};

document.getElementById('btn-delete-selected').onclick = async () => {
    if (!selected.size) { notify('Ничего не выбрано', 'warning'); return; }
    if (!confirm(`Удалить выбранные записи (${selected.size})?`)) return;
    await apiPost('/api/db/delete-records', { ids: Array.from(selected) });
    selected.clear();
    loadRecords();
    loadStats();
};

async function setStatusSelected(status) {
    if (!selected.size) { notify('Ничего не выбрано', 'warning'); return; }
    const result = await apiPost('/api/db/set-status', {
        status, ids: Array.from(selected),
    });
    notify(`Обновлено записей: ${result.updated}`);
    loadRecords();
    loadStats();
}

async function setStatusFound(status) {
    const criteria = findCriteria();
    if (!criteria.query && !criteria.source && !criteria.current_status && !criteria.media_type) {
        notify('Задайте поиск или фильтры', 'warning');
        return;
    }
    if (!confirm(`Поставить статус «${statusLabel(status)}» найденным записям?`)) return;
    const result = await apiPost('/api/db/set-status', { status, ...criteria });
    notify(`Обновлено записей: ${result.updated}`);
    loadRecords();
    loadStats();
}

document.getElementById('btn-edit-selected').onclick = () => setStatusSelected('edit');
document.getElementById('btn-edit-found').onclick = () => setStatusFound('edit');
document.getElementById('btn-queue-selected').onclick = () => setStatusSelected('for_sending');
document.getElementById('btn-queue-found').onclick = () => setStatusFound('for_sending');

document.getElementById('btn-publish-now').onclick = async () => {
    if (!selected.size) { notify('Ничего не выбрано', 'warning'); return; }
    if (!confirm(`Опубликовать выбранные записи (${selected.size}) во все активные каналы?`)) return;
    const result = await apiPost('/api/db/publish-now', { ids: Array.from(selected) });
    notify(`Опубликовано записей: ${result.published || 0}`);
    const skippedEdit = (result.results || []).filter(item => item.skipped === 'edit').length;
    const skippedQueue = (result.results || []).filter(item => item.skipped === 'not_for_sending').length;
    if (skippedEdit) notify(`Пропущено записей на редактировании: ${skippedEdit}`, 'warning');
    if (skippedQueue) notify(`Пропущено записей не в статусе «К отправке»: ${skippedQueue}`, 'warning');
    loadRecords();
    loadStats();
};

async function scheduleSelected(dateValue) {
    if (!selected.size) { notify('Ничего не выбрано', 'warning'); return; }
    if (!dateValue) { notify('Укажите дату', 'warning'); return; }
    if (!confirm(`Назначить дату ${dateValue} выбранным записям (${selected.size})?`)) return;
    const result = await apiPost('/api/db/schedule', {
        ids: Array.from(selected), scheduled_date: dateValue,
    });
    notify(`Обновлено записей: ${result.updated}`);
    loadRecords();
}

async function scheduleFound(dateValue) {
    const criteria = findCriteria();
    if (!criteria.query && !criteria.source && !criteria.current_status && !criteria.media_type) {
        notify('Задайте поиск или фильтры', 'warning');
        return;
    }
    if (!dateValue) { notify('Укажите дату', 'warning'); return; }
    if (!confirm(`Назначить дату ${dateValue} найденным записям?`)) return;
    const result = await apiPost('/api/db/schedule', {
        scheduled_date: dateValue, ...criteria,
    });
    notify(`Обновлено записей: ${result.updated}`);
    loadRecords();
}

document.getElementById('btn-schedule-selected').onclick = () =>
    scheduleSelected(document.getElementById('schedule-date').value);
document.getElementById('btn-schedule-found').onclick = () =>
    scheduleFound(document.getElementById('schedule-date').value);
document.getElementById('btn-schedule-clear').onclick = async () => {
    if (!selected.size) { notify('Ничего не выбрано', 'warning'); return; }
    if (!confirm(`Снять дату отправки с выбранных записей (${selected.size})?`)) return;
    const result = await apiPost('/api/db/schedule', {
        ids: Array.from(selected), scheduled_date: null,
    });
    notify(`Обновлено записей: ${result.updated}`);
    loadRecords();
};

document.getElementById('btn-clear-db').onclick = async () => {
    const phrase = prompt(
        'Очистка удалит загруженные сообщения, отправки, ошибки, статистику ' +
        'и логи вашего профиля. Настройки и каналы сохранятся. ' +
        'Для подтверждения введите слово ОЧИСТИТЬ:'
    );
    if (phrase === null) return;
    if (phrase.trim().toUpperCase() !== 'ОЧИСТИТЬ') {
        notify('Неверное слово подтверждения', 'error');
        return;
    }
    await apiPost('/api/db/clear', { confirm: phrase.trim() });
    selected.clear();
    currentPage = 1;
    notify('Загруженные данные очищены');
    loadSources();
    loadStats();
    loadRecords();
};

document.getElementById('btn-add').onclick = () => openEdit(null);
document.getElementById('cancel-edit').onclick = closeEdit;
document.getElementById('save-record').onclick = saveRecord;
document.getElementById('btn-remove-media').onclick = async () => {
    if (!editingId) return;
    await removeMediaItem(editingId);
};

document.getElementById('close-media').onclick = () =>
    document.getElementById('media-modal').classList.add('hidden');
document.getElementById('media-prev').onclick = () => navigateMedia(-1);
document.getElementById('media-next').onclick = () => navigateMedia(1);

document.addEventListener('keydown', (event) => {
    const modal = document.getElementById('media-modal');
    if (modal.classList.contains('hidden')) return;
    if (event.key === 'ArrowLeft') { event.preventDefault(); navigateMedia(-1); }
    if (event.key === 'ArrowRight') { event.preventDefault(); navigateMedia(1); }
    if (event.key === 'Escape') modal.classList.add('hidden');
});

document.getElementById('btn-search').onclick = searchRecords;
document.getElementById('search-input').onkeydown = (e) => {
    if (e.key === 'Enter') searchRecords();
};
document.getElementById('btn-reset').onclick = () => {
    document.getElementById('search-input').value = '';
    document.getElementById('filter-source').value = '';
    document.getElementById('filter-status').value = '';
    document.getElementById('filter-media').value = '';
    currentPage = 1;
    loadRecords();
};

document.getElementById('prev-page').onclick = () => {
    if (currentPage > 1) { currentPage--; loadRecords(); }
};
document.getElementById('next-page').onclick = () => { currentPage++; loadRecords(); };

document.getElementById('import-file').onchange = async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    if (!confirm('Импорт заменит текущую БД. Продолжить?')) return;
    const form = new FormData();
    form.append('file', file);
    await apiPost('/api/db/import', form);
    notify('Импорт выполнен');
    loadRecords();
    loadStats();
    event.target.value = '';
};

function replacePayload() {
    return {
        find: document.getElementById('replace-find').value,
        replace: document.getElementById('replace-with').value,
        end_only: document.getElementById('replace-end-only').checked,
    };
}

async function previewReplace() {
    const payload = replacePayload();
    if (!payload.find) { notify('Укажите текст для поиска', 'error'); return null; }
    try {
        const result = await apiPost('/api/db/replace-text/preview', payload);
        const box = document.getElementById('replace-result');
        box.textContent = result.matched
            ? `Найдено сообщений: ${result.matched}`
            : 'Совпадений не найдено';
        if (result.samples && result.samples.length) {
            const sample = result.samples[0];
            box.textContent +=
                `\nПример #${sample.id} (${sample.source_chat})` +
                `\nБыло: ${sample.caption}` +
                `\nСтанет: ${sample.after}`;
        }
        box.style.whiteSpace = 'pre-line';
        return result;
    } catch (e) {
        return null;
    }
}

async function applyReplace() {
    const payload = replacePayload();
    if (!payload.find) { notify('Укажите текст для поиска', 'error'); return; }
    const preview = await previewReplace();
    if (!preview || !preview.matched) {
        notify('Совпадений нет', 'warning');
        return;
    }
    if (!confirm(`Найдено сообщений: ${preview.matched}. Выполнить замену?`)) return;
    const result = await apiPost('/api/db/replace-text', payload);
    notify(`Обновлено записей: ${result.updated}`);
    document.getElementById('replace-result').textContent =
        `Замена выполнена в ${result.updated} сообщениях`;
    loadRecords();
    loadStats();
}

document.getElementById('btn-replace-preview').onclick = previewReplace;
document.getElementById('btn-replace').onclick = applyReplace;
document.getElementById('replace-find').onkeydown = (e) => {
    if (e.key === 'Enter') previewReplace();
};

loadStats();
loadSources();
loadRecords();
