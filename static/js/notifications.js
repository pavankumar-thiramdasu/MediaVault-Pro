// ============================================================================
// MediaVault Pro v7.1 — Tri-Panel Notifications: Dedicated Unread Chapters,
// Season Reminders, App Activity & Unified Header Bell Badge
// (static/js/notifications.js)
// ============================================================================

let appSystemNotifications = [];
let globalReleaseAlerts = [];
let globalUnreadItems = [];
let globalCalendarData = {};
let notificationEventsBound = false;

// Register the versioned PWA Service Worker (/sw.js)
if ('serviceWorker' in navigator && (window.location.protocol === 'http:' || window.location.protocol === 'https:')) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
    });
}

function computeLocalUnreadItems() {
    if (!Array.isArray(mediaItems)) return [];
    const list = [];
    mediaItems.forEach((it) => {
        const unreadCnt = (typeof getItemUnreadCount === 'function') ? getItemUnreadCount(it) : 0;
        if (unreadCnt > 0) {
            const prog = int(it.progress || 0);
            list.push({
                id: it.id,
                title: it.title || '',
                type: it.type || 'manga',
                status: it.status || '',
                thumbnail: it.thumbnail || '',
                progress: prog,
                latest_released: prog + unreadCnt,
                unread_count: unreadCnt,
                is_hiatus: (typeof isItemOnHiatus === 'function') ? isItemOnHiatus(it) : false,
                release_checked_at: it.release_checked_at || '',
                links: it.links || ''
            });
        }
    });
    list.sort((a, b) =>
        ((b.status === 'Caught Up' ? 1 : 0) - (a.status === 'Caught Up' ? 1 : 0)) ||
        (b.unread_count - a.unread_count) ||
        a.title.localeCompare(b.title)
    );
    return list;
}

function refreshUnreadFromVault() {
    globalUnreadItems = computeLocalUnreadItems();
    refreshSeparateBadgeCounts();
    const modal = document.getElementById('notifications-modal');
    if (modal && !modal.classList.contains('hidden')) {
        renderUnreadNotificationsPanel();
    }
}

function refreshSeparateBadgeCounts() {
    const unreadBadge = document.getElementById('unread-badge-count');
    const remBadge = document.getElementById('reminder-badge-count');
    const sysBadge = document.getElementById('notif-badge-count');
    const headerBellBadge = document.getElementById('header-notif-badge');
    const headerBellBtn = document.getElementById('header-bell-btn');

    const unreadCount = Array.isArray(globalUnreadItems) ? globalUnreadItems.length : 0;
    const remCount = Array.isArray(globalReleaseAlerts) ? globalReleaseAlerts.length : 0;
    const sysCount = Array.isArray(appSystemNotifications) ? appSystemNotifications.length : 0;
    const totalCount = unreadCount + remCount + sysCount;

    if (unreadBadge) {
        unreadBadge.innerText = unreadCount;
        unreadBadge.classList.toggle('hidden', unreadCount === 0);
    }
    if (remBadge) {
        remBadge.innerText = remCount;
        remBadge.classList.toggle('hidden', remCount === 0);
    }
    if (sysBadge) {
        sysBadge.innerText = sysCount;
        sysBadge.classList.toggle('hidden', sysCount === 0);
    }

    if (headerBellBadge) {
        if (totalCount > 0) {
            headerBellBadge.innerText = totalCount > 99 ? '99+' : String(totalCount);
            headerBellBadge.classList.remove('hidden');
        } else {
            headerBellBadge.classList.add('hidden');
        }
    }

    if (headerBellBtn) {
        headerBellBtn.title = `Unread: ${unreadCount} • Reminders: ${remCount} • Activity: ${sysCount}`;
    }

    const tabUnread = document.getElementById('notif-tab-unread');
    const tabRem = document.getElementById('notif-tab-reminders');
    const tabSys = document.getElementById('notif-tab-system');
    if (tabUnread) tabUnread.innerText = unreadCount > 0 ? `🆕 Unread (${unreadCount})` : '🆕 Unread';
    if (tabRem) tabRem.innerText = remCount > 0 ? `🗓️ Reminders (${remCount})` : '🗓️ Reminders';
    if (tabSys) tabSys.innerText = sysCount > 0 ? `⚡ Activity (${sysCount})` : '⚡ Activity';
}

function updateTopBarBadgeCounts() {
    refreshSeparateBadgeCounts();
}

function openNotificationsModalView(tabMode = 'unread') {
    activeNotifTab = tabMode;
    openNotificationsModal();
    switchNotificationsTab(tabMode);
    refreshSeparateBadgeCounts();
}

function switchNotificationsTab(tabMode) {
    activeNotifTab = tabMode;
    const unreadSec = document.getElementById('unread-section-wrapper');
    const remSec = document.getElementById('reminders-section-wrapper');
    const sysSec = document.getElementById('system-notifs-section-wrapper');

    const btnUnread = document.getElementById('notif-tab-unread');
    const btnRem = document.getElementById('notif-tab-reminders');
    const btnSys = document.getElementById('notif-tab-system');
    const btnAll = document.getElementById('notif-tab-all');

    if (unreadSec) unreadSec.classList.toggle('hidden', tabMode !== 'all' && tabMode !== 'unread');
    if (remSec) remSec.classList.toggle('hidden', tabMode !== 'all' && tabMode !== 'reminders');
    if (sysSec) sysSec.classList.toggle('hidden', tabMode !== 'all' && tabMode !== 'system');

    const activeCls = 'px-3 py-1.5 rounded-lg text-xs font-bold bg-indigo-600 !text-white shadow';
    const activeUnreadCls = 'px-3 py-1.5 rounded-lg text-xs font-bold bg-cyan-600 !text-white shadow';
    const inactiveCls = 'px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-900 text-slate-400 hover:text-white border border-slate-800';

    if (btnUnread) btnUnread.className = tabMode === 'unread' ? activeUnreadCls : inactiveCls;
    if (btnRem) btnRem.className = tabMode === 'reminders' ? activeCls : inactiveCls;
    if (btnSys) btnSys.className = tabMode === 'system' ? activeCls : inactiveCls;
    if (btnAll) btnAll.className = tabMode === 'all' ? activeCls : inactiveCls;
}

async function fetchCalendarAndNotifications() {
    await fetchAppNotificationsAndReminders();
    refreshSeparateBadgeCounts();
}

async function fetchAppNotificationsAndReminders() {
    if (!usePythonSQLite || !currentUser) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        refreshUnreadFromVault();
        return;
    }
    try {
        const [notifRes, calRes, unreadRes] = await Promise.all([
            apiFetch('/api/notifications', { cache: 'no-store' }),
            apiFetch('/api/calendar', { cache: 'no-store' }),
            apiFetch('/api/items/unread', { cache: 'no-store' })
        ]);

        if (notifRes.ok) {
            const notifData = await notifRes.json();
            appSystemNotifications = notifData.notifications || [];
        }
        if (calRes.ok) {
            const calData = await calRes.json();
            globalCalendarData = calData.calendar || {};
            globalReleaseAlerts = calData.alerts || [];
        }
        if (unreadRes.ok) {
            const uData = await unreadRes.json();
            globalUnreadItems = uData.items || [];
        } else {
            globalUnreadItems = computeLocalUnreadItems();
        }

        updateTopBarBadgeCounts();
    } catch (e) {
        globalUnreadItems = computeLocalUnreadItems();
        updateTopBarBadgeCounts();
    }
}

async function triggerReleaseCheck(force = false, mediaTypeFilter = null) {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to check for new chapter/episode releases.', 'info');
        return;
    }
    const targetType = mediaTypeFilter || 'all';
    showToast(
        force
            ? 'Force-checking latest chapters & episodes across AniList, MangaBaka, MangaDex & MangaUpdates...'
            : 'Checking for new chapters & aired episodes (24h cached)...',
        'info'
    );
    try {
        const res = await apiFetch('/api/items/check-releases', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ media_type: targetType, force: !!force, max_items: 40 })
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            showToast(data.error || 'Release check failed', 'error');
            return;
        }
        await loadItems();
        globalUnreadItems = data.unread_items || computeLocalUnreadItems();
        refreshSeparateBadgeCounts();
        if (typeof renderApp === 'function') renderApp();
        const modal = document.getElementById('notifications-modal');
        if (modal && !modal.classList.contains('hidden')) {
            renderUnreadNotificationsPanel();
        }
        const hiatusNote = (data.hiatus_detected || 0) > 0 ? `, ${data.hiatus_detected} hiatus detected` : '';
        const cachedNote = (data.skipped_cached || 0) > 0 && (data.checked || 0) === 0 ? ' (all checked within last 24h — use Force Refresh to re-scan)' : '';
        showToast(
            `Checked ${data.checked || 0} title(s): ${globalUnreadItems.length} with unread chapters/episodes${hiatusNote}${cachedNote}.`,
            globalUnreadItems.length > 0 ? 'success' : 'info'
        );
    } catch (e) {
        showToast('Release check request failed', 'error');
    }
}

async function quickCatchUpFromUnread(itemId, targetProgress) {
    if (isReadOnlyVault()) return;
    if (typeof setProgressDirect === 'function') {
        await setProgressDirect(itemId, targetProgress);
        refreshUnreadFromVault();
        renderUnreadNotificationsPanel();
    }
}

function quickIncrementFromUnread(itemId) {
    if (isReadOnlyVault()) return;
    if (typeof adjustProgress === 'function') {
        adjustProgress(itemId, 1);
        setTimeout(() => {
            refreshUnreadFromVault();
            renderUnreadNotificationsPanel();
        }, 120);
    }
}

function renderUnreadNotificationsPanel() {
    const unreadBox = document.getElementById('modal-unread-list');
    if (!unreadBox) return;

    if (!globalUnreadItems || globalUnreadItems.length === 0) {
        unreadBox.innerHTML = `<p class="text-xs text-slate-500 py-3 text-center italic">All caught up! Click <b>🔄 Check New Releases</b> above to scan MangaBaka, MangaDex, MangaUpdates & AniList for new chapters or aired episodes.</p>`;
        return;
    }

    unreadBox.innerHTML = globalUnreadItems.map((u) => {
        const safeThumb = escapeHtml(sanitizeExternalUrl(u.thumbnail, 'https://placehold.co/100x150'));
        const safeIdAttr = escapeHtml(u.id);
        const unit = (u.type === 'manga' || u.type === 'novel') ? 'Ch.' : 'Ep.';
        const fullItem = mediaItems.find((m) => m.id === u.id) || u;
        const siteStrip = (typeof renderCardSiteLinks === 'function') ? renderCardSiteLinks(fullItem) : '';
        const statusCls = u.status === 'Caught Up'
            ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40'
            : 'bg-indigo-500/20 text-indigo-300 border border-indigo-500/40';

        return `
            <div class="bg-slate-950 p-3.5 rounded-xl border border-cyan-500/25 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div class="flex items-center gap-3 min-w-0 flex-1 cursor-pointer" data-notif-action="open-detail" data-item-id="${safeIdAttr}">
                    <img src="${safeThumb}" data-notif-thumb="1" class="w-11 h-16 object-cover rounded border border-slate-800 shrink-0">
                    <div class="min-w-0 flex-1">
                        <div class="flex items-center gap-1.5 mb-0.5 flex-wrap">
                            <span class="mv-unread-pill">+${int(u.unread_count)} New</span>
                            <span class="px-2 py-0.5 text-[9px] font-bold uppercase rounded ${statusCls}">${escapeHtml(u.status)}</span>
                            ${u.is_hiatus ? `<span class="mv-status-pill mv-status-hiatus">⏸️ HIATUS</span>` : ''}
                        </div>
                        <h4 class="text-xs font-bold text-white truncate">${escapeHtml(u.title)}</h4>
                        <p class="text-[11px] text-slate-300 mt-0.5">
                            Your progress: <b>${unit} ${int(u.progress)}</b> → Latest released: <b class="text-cyan-300">${unit} ${int(u.latest_released)}</b>
                        </p>
                    </div>
                </div>
                <div class="flex items-center justify-end gap-1.5 shrink-0 flex-wrap">
                    ${siteStrip}
                    ${!isReadOnlyVault() ? `
                        <button type="button" data-notif-action="unread-increment" data-item-id="${safeIdAttr}" class="px-2.5 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-[11px] font-bold shadow" title="Increment progress by +1">+1</button>
                        <button type="button" data-notif-action="unread-catchup" data-item-id="${safeIdAttr}" data-target-progress="${int(u.latest_released)}" class="px-2.5 py-1.5 bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/40 rounded-lg text-[11px] font-semibold" title="Set progress to latest released (${int(u.latest_released)})">✓ Catch Up</button>
                    ` : ''}
                </div>
            </div>
        `;
    }).join('');

    unreadBox.querySelectorAll('img[data-notif-thumb]').forEach(img => {
        img.addEventListener('error', () => { img.src = 'https://placehold.co/100x150'; }, { once: true });
    });
}

async function pushPersistentNotification(title, message, badge = 'SYNC', thumbnail = '') {
    if (!usePythonSQLite) return;
    try {
        const res = await apiFetch('/api/notifications', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'add', title, message, badge, thumbnail })
        });
        if (res.ok) {
            const data = await res.json();
            appSystemNotifications = data.notifications || [];
            updateTopBarBadgeCounts();
        }
    } catch (e) {}
}

async function removeAppNotification(notifId) {
    try {
        const res = await apiFetch('/api/notifications', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'delete', id: notifId })
        });
        if (res.ok) {
            const data = await res.json();
            appSystemNotifications = data.notifications || [];
            openNotificationsModal();
            updateTopBarBadgeCounts();
        }
    } catch (e) {}
}

async function clearAllAppNotifications() {
    try {
        const res = await apiFetch('/api/notifications', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'clear' })
        });
        if (res.ok) {
            appSystemNotifications = [];
            openNotificationsModal();
            updateTopBarBadgeCounts();
            showToast('Cleared all system activity notifications', 'info');
        }
    } catch (e) {}
}

async function handleReminderAction(reminderKey, action) {
    try {
        const normalizedAction = action === 'dismiss' ? 'dismissed' : action;
        const res = await apiFetch('/api/reminders/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ reminder_key: reminderKey, action: normalizedAction })
        });
        if (res.ok) {
            const data = await res.json();
            globalCalendarData = data.calendar || {};
            globalReleaseAlerts = data.alerts || [];
            openNotificationsModal();
            updateTopBarBadgeCounts();
        }
    } catch (e) {}
}

async function snoozeItemFromReminder(itemId, reminderKey) {
    const item = mediaItems.find(i => i.id === itemId);
    if (!item) return;
    item.is_archived = true;
    await saveItemToDB(item);
    if (reminderKey) await handleReminderAction(reminderKey, 'dismissed');
    await loadItems();
    if (typeof renderApp === 'function') renderApp();
    showToast(`💤 Snoozed "${item.title}" (Moved to Snoozed tab)`, 'info');
}

async function moveStalledItemToOnHold(itemId, reminderKey) {
    const item = mediaItems.find(i => i.id === itemId);
    if (!item) return;
    item.status = 'On Hold';
    await saveItemToDB(item);
    if (reminderKey) await handleReminderAction(reminderKey, 'dismissed');
    await loadItems();
    if (typeof renderApp === 'function') renderApp();
    showToast(`⏸️ Moved "${item.title}" to On Hold`, 'info');
}

function openNotificationsModal() {
    const modal = document.getElementById('notifications-modal');
    if (modal) modal.classList.remove('hidden');

    renderUnreadNotificationsPanel();

    const remindersBox = document.getElementById('modal-reminders-list');
    const systemBox = document.getElementById('modal-system-notifs-list');
    if (!remindersBox || !systemBox) return;

    if (globalReleaseAlerts.length === 0) {
        remindersBox.innerHTML = `<p class="text-xs text-slate-500 py-3 text-center italic">No upcoming season alerts, airing reminders, or stalled nudges right now.</p>`;
    } else {
        remindersBox.innerHTML = globalReleaseAlerts.map(n => {
            const isChecked = !!n.isChecked;
            const canAdd = n.canAdd && !n.inList;
            const isStalled = n.kind === 'stalled';
            const badgeStyle = n.kind === 'sequel'
                ? 'bg-purple-600/20 text-purple-300 border border-purple-500/40'
                : (isStalled ? 'bg-amber-600/20 text-amber-300 border border-amber-500/40' : 'bg-sky-600/20 text-sky-300 border border-sky-500/40');

            const safeThumb = escapeHtml(sanitizeExternalUrl(n.thumbnail, 'https://placehold.co/100x150'));
            const safeAniUrl = sanitizeExternalUrl(n.anilistUrl, '');
            const safeMalUrl = sanitizeExternalUrl(n.malUrl, '');
            const safeItemId = escapeHtml(n.itemId || '');
            const safeRemKey = escapeHtml(n.reminderKey || '');

            return `
                <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3.5">
                    <div class="flex items-center gap-3 min-w-0 flex-1">
                        <img src="${safeThumb}" data-notif-thumb="1" class="w-11 h-16 object-cover rounded border border-slate-800 shrink-0">
                        <div class="min-w-0 flex-1">
                            <div class="flex items-center gap-2 mb-0.5 flex-wrap">
                                <span class="px-2 py-0.5 text-[9px] font-bold uppercase rounded ${badgeStyle}">${escapeHtml(n.badge)}</span>
                                <span class="text-[10px] text-slate-400 capitalize">${escapeHtml(n.type)}</span>
                            </div>
                            <h4 class="text-xs font-bold text-white truncate">${escapeHtml(n.title)}</h4>
                            <p class="text-[11px] text-slate-300 mt-0.5">${escapeHtml(n.message)}</p>
                            <div class="flex items-center gap-3 mt-1.5">
                                ${safeAniUrl ? `<a href="${escapeHtml(safeAniUrl)}" target="_blank" rel="noopener noreferrer" class="text-[10px] text-indigo-400 hover:underline font-medium flex items-center gap-1">View on AniList ↗</a>` : ''}
                                ${safeMalUrl ? `<a href="${escapeHtml(safeMalUrl)}" target="_blank" rel="noopener noreferrer" class="text-[10px] text-blue-400 hover:underline font-medium flex items-center gap-1">View on MAL ↗</a>` : ''}
                            </div>
                        </div>
                    </div>
                    <div class="flex items-center justify-end gap-1.5 shrink-0 flex-wrap">
                        ${isStalled ? `
                            <button type="button" data-notif-action="reminder-snooze" data-item-id="${safeItemId}" data-reminder-key="${safeRemKey}" class="px-2.5 py-1.5 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border border-amber-500/40 rounded-lg text-[11px] font-semibold">
                                💤 Snooze
                            </button>
                            <button type="button" data-notif-action="reminder-onhold" data-item-id="${safeItemId}" data-reminder-key="${safeRemKey}" class="px-2.5 py-1.5 bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-800 rounded-lg text-[11px] font-semibold">
                                ⏸️ On Hold
                            </button>
                        ` : ''}
                        ${canAdd ? `
                            <button type="button" data-notif-action="reminder-import-sequel" data-anilist-id="${parseInt(n.anilistId, 10) || ''}" data-mal-id="${parseInt(n.malId, 10) || ''}" data-title="${escapeHtml(n.title || '')}" data-media-type="${escapeHtml(n.type || '')}" data-reminder-key="${safeRemKey}" class="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-xs font-semibold shadow">
                                + Add to List
                            </button>
                        ` : ''}
                        ${!isChecked && !isStalled ? `
                            <button type="button" data-notif-action="reminder-action" data-reminder-key="${safeRemKey}" data-reminder-op="checked" class="px-2.5 py-1.5 bg-slate-900 hover:bg-slate-800 text-emerald-400 border border-slate-800 rounded-lg text-[11px] font-semibold" title="Mark Checked">
                                ✓ Checked
                            </button>
                        ` : (!isStalled ? `<span class="text-[10px] text-emerald-400 font-bold px-1.5">✓ Checked</span>` : '')}
                        <button type="button" data-notif-action="reminder-action" data-reminder-key="${safeRemKey}" data-reminder-op="dismissed" class="p-1.5 text-slate-500 hover:text-red-400 rounded-lg hover:bg-slate-900" title="Close / Dismiss reminder">
                            <i data-lucide="x" class="w-4 h-4"></i>
                        </button>
                    </div>
                </div>
            `;
        }).join('');

        remindersBox.querySelectorAll('img[data-notif-thumb]').forEach(img => {
            img.addEventListener('error', () => { img.src = 'https://placehold.co/100x150'; }, { once: true });
        });
    }

    if (appSystemNotifications.length === 0) {
        systemBox.innerHTML = `<p class="text-xs text-slate-500 py-3 text-center italic">No recent sync events or system notifications.</p>`;
    } else {
        systemBox.innerHTML = appSystemNotifications.map(n => `
            <div class="bg-slate-950 p-3 rounded-xl border border-slate-800 flex items-center justify-between gap-3">
                <div class="min-w-0 flex-1">
                    <div class="flex items-center gap-2 mb-0.5">
                        <span class="px-2 py-0.5 text-[9px] font-bold uppercase rounded bg-indigo-600/20 text-indigo-300 border border-indigo-500/40">${escapeHtml(n.badge || 'SYNC')}</span>
                        <span class="text-[10px] text-slate-500">${escapeHtml(n.timestamp || '')}</span>
                    </div>
                    <h4 class="text-xs font-bold text-white truncate">${escapeHtml(n.title)}</h4>
                    <p class="text-[11px] text-slate-300 mt-0.5">${escapeHtml(n.message)}</p>
                </div>
                <button type="button" data-notif-action="remove-app-notif" data-notif-id="${escapeHtml(n.id || '')}" class="p-1.5 text-slate-500 hover:text-red-400 rounded-lg hover:bg-slate-900 shrink-0" title="Delete notification">
                    <i data-lucide="x" class="w-4 h-4"></i>
                </button>
            </div>
        `).join('');
    }

    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function closeNotificationsModal() {
    closeModalById('notifications-modal');
}

async function importSequelFromNotification(anilistId, malId, title, mtype, reminderKey) {
    const rawType = (mtype || 'anime').toLowerCase();
    const resolvedType = rawType === 'kdrama' ? 'tv' : rawType;
    const item = {
        id: anilistId ? `anilist-${anilistId}` : (malId ? `mal-${resolvedType}-${malId}` : `item-${Date.now()}`),
        type: resolvedType,
        anilistId: anilistId ? parseInt(anilistId, 10) : null,
        malId: malId ? parseInt(malId, 10) : null,
        title: title,
        status: ['manga', 'novel'].includes(resolvedType) ? 'Plan to Read' : 'Plan to Watch',
        progress: 0,
        total: 0,
        score: 0,
        notes: '',
        genres: rawType === 'kdrama' ? ['K-Drama'] : [],
        is_shared: false
    };
    await saveItemToDB(item);
    if (reminderKey) {
        await handleReminderAction(reminderKey, 'checked');
    }
    await loadItems();
    if (typeof renderApp === 'function') renderApp();
    await fetchAppNotificationsAndReminders();
    openNotificationsModal();
    showToast(`Added "${title}" to your list!`, 'success');
}

// --- DELEGATED EVENT ROUTER FOR NOTIFICATIONS MODAL ---
function bindNotificationModalEvents() {
    if (notificationEventsBound) return;
    notificationEventsBound = true;

    document.addEventListener('click', (e) => {
        const el = e.target.closest('[data-notif-action]');
        if (!el) return;
        const action = el.getAttribute('data-notif-action');

        switch (action) {
            case 'open-detail': {
                const itemId = el.getAttribute('data-item-id');
                closeNotificationsModal();
                if (itemId && typeof openDetailModal === 'function') openDetailModal(itemId);
                break;
            }
            case 'unread-increment': {
                const itemId = el.getAttribute('data-item-id');
                if (itemId) quickIncrementFromUnread(itemId);
                break;
            }
            case 'unread-catchup': {
                const itemId = el.getAttribute('data-item-id');
                const targetProg = parseInt(el.getAttribute('data-target-progress'), 10);
                if (itemId && !Number.isNaN(targetProg)) quickCatchUpFromUnread(itemId, targetProg);
                break;
            }
            case 'reminder-snooze': {
                const itemId = el.getAttribute('data-item-id');
                const remKey = el.getAttribute('data-reminder-key') || '';
                if (itemId) snoozeItemFromReminder(itemId, remKey);
                break;
            }
            case 'reminder-onhold': {
                const itemId = el.getAttribute('data-item-id');
                const remKey = el.getAttribute('data-reminder-key') || '';
                if (itemId) moveStalledItemToOnHold(itemId, remKey);
                break;
            }
            case 'reminder-import-sequel': {
                const aniId = parseInt(el.getAttribute('data-anilist-id'), 10) || null;
                const malId = parseInt(el.getAttribute('data-mal-id'), 10) || null;
                const title = el.getAttribute('data-title') || '';
                const mtype = el.getAttribute('data-media-type') || 'anime';
                const remKey = el.getAttribute('data-reminder-key') || '';
                if (title) importSequelFromNotification(aniId, malId, title, mtype, remKey);
                break;
            }
            case 'reminder-action': {
                const remKey = el.getAttribute('data-reminder-key');
                const op = el.getAttribute('data-reminder-op');
                if (remKey && op) handleReminderAction(remKey, op);
                break;
            }
            case 'remove-app-notif': {
                const nid = el.getAttribute('data-notif-id');
                if (nid) removeAppNotification(nid);
                break;
            }
            default:
                break;
        }
    });
}

bindNotificationModalEvents();