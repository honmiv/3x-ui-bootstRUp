// Application Logs Modal controller (SSH -v, Python server, deploy milestones, scripts)
(() => {
    const modal = document.getElementById('appLogsModal');
    const btnOpen = document.getElementById('btnAppLogs');
    const btnClose = document.getElementById('btnCloseAppLogs');
    const btnDismiss = document.getElementById('btnDismissAppLogsModal');
    const container = document.getElementById('appLogsContainer');
    const metaEl = document.getElementById('appLogsMeta');
    const searchInput = document.getElementById('appLogsSearch');
    const autoRefreshCheckbox = document.getElementById('appLogsAutoRefresh');
    const btnRefresh = document.getElementById('btnRefreshAppLogs');
    const btnCopy = document.getElementById('btnCopyAppLogs');
    const btnClear = document.getElementById('btnClearAppLogs');
    const tabButtons = document.querySelectorAll('#appLogsModal .app-logs-tab');

    if (!modal || !container) return;

    let activeFilter = 'all';
    let searchQuery = '';
    let searchTimer = null;
    let pollTimer = null;
    let currentEntries = [];
    let lastRenderSignature = '';

    const buildQueryUrl = () => {
        const params = new URLSearchParams();
        params.set('limit', '500');
        if (activeFilter === 'errors') {
            params.set('level', 'ERROR');
        } else if (activeFilter !== 'all') {
            params.set('source', activeFilter);
        }
        if (searchQuery) {
            params.set('q', searchQuery);
        }
        return `/api/logs?${params.toString()}`;
    };

    const renderEntries = (entries, logFile, forceBottom = false) => {
        const nextEntries = Array.isArray(entries) ? entries : [];
        const nextSignature = JSON.stringify({ logFile: logFile || '', entries: nextEntries });
        if (!forceBottom && nextSignature === lastRenderSignature) {
            return;
        }
        lastRenderSignature = nextSignature;

        const prevScrollTop = container.scrollTop;
        const wasNearBottom = forceBottom || (container.scrollHeight - container.scrollTop - container.clientHeight < 40);
        currentEntries = nextEntries;
        container.textContent = '';

        if (nextEntries.length === 0) {
            const emptyDiv = document.createElement('div');
            emptyDiv.className = 'app-logs-empty';
            emptyDiv.textContent = 'Записей по текущему фильтру пока нет.';
            container.appendChild(emptyDiv);
        } else {
            const frag = document.createDocumentFragment();
            nextEntries.forEach((entry) => {
                const lvl = (entry.level || 'INFO').toUpperCase();
                const src = (entry.source || 'server').toLowerCase();

                const row = document.createElement('div');
                row.className = `app-log-row row-${lvl.toLowerCase()}`;

                if (entry.ts) {
                    const tsSpan = document.createElement('span');
                    tsSpan.className = 'app-log-ts';
                    tsSpan.textContent = entry.ts;
                    row.appendChild(tsSpan);
                }

                const lvlBadge = document.createElement('span');
                lvlBadge.className = `app-log-badge lvl-${lvl.toLowerCase()}`;
                lvlBadge.textContent = lvl;
                row.appendChild(lvlBadge);

                const srcBadge = document.createElement('span');
                srcBadge.className = `app-log-badge src-${src}`;
                srcBadge.textContent = src;
                row.appendChild(srcBadge);

                const msgSpan = document.createElement('span');
                msgSpan.className = 'app-log-msg';
                msgSpan.textContent = entry.message || '';
                row.appendChild(msgSpan);

                frag.appendChild(row);
            });
            container.appendChild(frag);
        }

        if (metaEl) {
            const filePart = logFile ? ` · ${logFile}` : '';
            metaEl.textContent = `Записей: ${nextEntries.length}${filePart}`;
        }

        if (wasNearBottom) {
            container.scrollTop = container.scrollHeight;
        } else {
            container.scrollTop = prevScrollTop;
        }
    };

    const fetchAppLogs = async (forceBottom = false) => {
        try {
            const res = await fetch(buildQueryUrl(), { cache: 'no-store' });
            if (!res.ok) return;
            const data = await res.json();
            if (data && data.ok) {
                renderEntries(Array.isArray(data.logs) ? data.logs : [], data.log_file || '', forceBottom);
            }
        } catch (err) {
            if (metaEl) {
                metaEl.textContent = 'Не удалось загрузить логи';
            }
        }
    };

    const stopPolling = () => {
        if (pollTimer) {
            clearInterval(pollTimer);
            pollTimer = null;
        }
    };

    const syncPolling = () => {
        stopPolling();
        if (modal.classList.contains('active') && autoRefreshCheckbox && autoRefreshCheckbox.checked) {
            pollTimer = setInterval(() => {
                if (modal.classList.contains('active')) {
                    fetchAppLogs(false);
                } else {
                    stopPolling();
                }
            }, 2000);
        }
    };

    const setActiveFilter = (filterName) => {
        activeFilter = filterName || 'all';
        tabButtons.forEach((btn) => {
            btn.classList.toggle('active', btn.dataset.logFilter === activeFilter);
        });
    };

    const openAppLogsModal = (initialFilter = null) => {
        if (initialFilter) {
            setActiveFilter(initialFilter);
        }
        modal.classList.add('active');
        fetchAppLogs(true);
        syncPolling();
    };

    const closeAppLogsModal = () => {
        modal.classList.remove('active');
        stopPolling();
    };

    if (btnOpen) {
        btnOpen.addEventListener('click', () => openAppLogsModal());
    }
    if (btnClose) {
        btnClose.addEventListener('click', closeAppLogsModal);
    }
    if (btnDismiss) {
        btnDismiss.addEventListener('click', closeAppLogsModal);
    }
    modal.addEventListener('click', (e) => {
        if (e.target === modal) closeAppLogsModal();
    });
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && modal.classList.contains('active')) {
            closeAppLogsModal();
        }
    });

    tabButtons.forEach((btn) => {
        btn.addEventListener('click', () => {
            setActiveFilter(btn.dataset.logFilter || 'all');
            fetchAppLogs(true);
        });
    });

    if (searchInput) {
        searchInput.addEventListener('input', () => {
            clearTimeout(searchTimer);
            searchTimer = setTimeout(() => {
                searchQuery = searchInput.value.trim();
                fetchAppLogs(true);
            }, 200);
        });
    }

    if (autoRefreshCheckbox) {
        autoRefreshCheckbox.addEventListener('change', syncPolling);
    }

    if (btnRefresh) {
        btnRefresh.addEventListener('click', () => fetchAppLogs(true));
    }

    if (btnCopy) {
        btnCopy.addEventListener('click', async () => {
            if (!currentEntries.length) {
                if (window.showToast) window.showToast('Нет логов для копирования', 'info');
                return;
            }
            const formatted = currentEntries
                .map((e) => `${e.ts ? e.ts + ' | ' : ''}${e.level} | ${e.source} | ${e.message}`)
                .join('\n');
            try {
                await navigator.clipboard.writeText(formatted);
                if (window.showToast) window.showToast('Логи скопированы в буфер обмена', 'success');
            } catch (err) {
                if (window.showToast) window.showToast('Не удалось скопировать логи', 'error');
            }
        });
    }

    if (btnClear) {
        btnClear.addEventListener('click', async () => {
            const confirmed = window.showConfirm
                ? await window.showConfirm(
                    'Очистить журнал логов? Записи будут удалены из памяти и файла logs/app.log.',
                    'Очистка логов',
                    { confirmText: 'Очистить', danger: true }
                )
                : true;
            if (!confirmed) return;

            try {
                const res = await fetch('/api/logs/clear', { method: 'POST' });
                const data = await res.json();
                if (data && data.ok) {
                    lastRenderSignature = '';
                    renderEntries([], metaEl ? metaEl.textContent.split(' · ')[1] || '' : '', true);
                    if (window.showToast) window.showToast('Журнал логов очищен', 'success');
                }
            } catch (err) {
                if (window.showToast) window.showToast('Ошибка очистки логов', 'error');
            }
        });
    }

    window.openAppLogsModal = openAppLogsModal;
    window.closeAppLogsModal = closeAppLogsModal;
})();
