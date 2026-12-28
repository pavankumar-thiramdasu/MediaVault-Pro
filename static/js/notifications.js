// ============================================================================
// MediaVault Pro v6.2 — Dual Notifications, Season Alerts & Stalled Nudges (static/js/notifications.js)
// ============================================================================

let appSystemNotifications = [];
let globalReleaseAlerts = [];
let globalCalendarData = {};

// Register the versioned PWA Service Worker (/sw.js)
if ('serviceWorker' in navigator && (window.location.protocol === 'http:' || window.location.protocol === 'https:')) {
    window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').catch(() => {});
    });
}

function refreshSeparateBadgeCounts() {
    const remBadge = document.getElementById('reminder-badge-count');
    const sysBadge = document.getElementById('notif-badge-count');
    const remCount = Array.isArray(globalReleaseAlerts) ? globalReleaseAlerts.length : 0;
    const sysCount = Array.isArray(appSystemNotifications) ? appSystemNotifications.length : 0;

    if (remBadge) {
        if (remCount > 0) {
            remBadge.innerText = remCount;
            remBadge.classList.remove('hidden');
        } else {
            remBadge.classList.add('hidden');
        }
    }
    if (sysBadge) {
        if (sysCount > 0) {
            sysBadge.innerText = sysCount;
            sysBadge.classList.remove('hidden');
        } else {
            sysBadge.classList.add('hidden');
        }
    }
}

function updateTopBarBadgeCounts() {
    refreshSeparateBadgeCounts();
}

function openNotificationsModalView(tabMode = 'all') {
    activeNotifTab = tabMode;
    openNotificationsModal();
    switchNotificationsTab(tabMode);
    refreshSeparateBadgeCounts();
}

function switchNotificationsTab(tabMode) {
    activeNotifTab = tabMode;
    const remSec = document.getElementById('reminders-section-wrapper');
    const sysSec = document.getElementById('system-notifs-section-wrapper');
    const btnAll = document.getElementById('notif-tab-all');
    const btnRem = document.getElementById('notif-tab-reminders');
    const btnSys = document.getElementById('notif-tab-system');

    if (remSec && sysSec) {
        remSec.classList.toggle('hidden', tabMode === 'system');
        sysSec.classList.toggle('hidden', tabMode === 'reminders');
    }

    const activeCls = 'px-3 py-1.5 rounded-lg text-xs font-bold bg-indigo-600 !text-white shadow';
    const inactiveCls = 'px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-900 text-slate-400 hover:text-white border border-slate-800';
    if (btnAll) btnAll.className = tabMode === 'all' ? activeCls : inactiveCls;
    if (btnRem) btnRem.className = tabMode === 'reminders' ? activeCls : inactiveCls;
    if (btnSys) btnSys.className = tabMode === 'system' ? activeCls : inactiveCls;
}

async function fetchCalendarAndNotifications() {
    await fetchAppNotificationsAndReminders();
    refreshSeparateBadgeCounts();
}

async function fetchAppNotificationsAndReminders() {
    if (!usePythonSQLite || !currentUser) return;
    try {
        const notifRes = await apiFetch('/api/notifications', { cache: 'no-store' });
        if (notifRes.ok) {
            const notifData = await notifRes.json();
            appSystemNotifications = notifData.notifications || [];
        }

        const calRes = await apiFetch('/api/calendar', { cache: 'no-store' });
        if (calRes.ok) {
            const calData = await calRes.json();
            globalCalendarData = calData.calendar || {};
            globalReleaseAlerts = calData.alerts || [];
        }

        updateTopBarBadgeCounts();
    } catch (e) {}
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
                            <button type="button" onclick="snoozeItemFromReminder('${escapeJsString(n.itemId)}', '${escapeJsString(n.reminderKey)}')" class="px-2.5 py-1.5 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border border-amber-500/40 rounded-lg text-[11px] font-semibold">
                                💤 Snooze
                            </button>
                            <button type="button" onclick="moveStalledItemToOnHold('${escapeJsString(n.itemId)}', '${escapeJsString(n.reminderKey)}')" class="px-2.5 py-1.5 bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-800 rounded-lg text-[11px] font-semibold">
                                ⏸️ On Hold
                            </button>
                        ` : ''}
                        ${canAdd ? `
                            <button type="button" onclick="importSequelFromNotification(${parseInt(n.anilistId, 10) || 'null'}, ${parseInt(n.malId, 10) || 'null'}, '${escapeJsString(n.title)}', '${escapeJsString(n.type)}', '${escapeJsString(n.reminderKey)}')" class="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-xs font-semibold shadow">
                                + Add to List
                            </button>
                        ` : ''}
                        ${!isChecked && !isStalled ? `
                            <button type="button" onclick="handleReminderAction('${escapeJsString(n.reminderKey)}', 'checked')" class="px-2.5 py-1.5 bg-slate-900 hover:bg-slate-800 text-emerald-400 border border-slate-800 rounded-lg text-[11px] font-semibold" title="Mark Checked">
                                ✓ Checked
                            </button>
                        ` : (!isStalled ? `<span class="text-[10px] text-emerald-400 font-bold px-1.5">✓ Checked</span>` : '')}
                        <button type="button" onclick="handleReminderAction('${escapeJsString(n.reminderKey)}', 'dismissed')" class="p-1.5 text-slate-500 hover:text-red-400 rounded-lg hover:bg-slate-900" title="Close / Dismiss reminder">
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
                <button type="button" onclick="removeAppNotification('${escapeJsString(n.id)}')" class="p-1.5 text-slate-500 hover:text-red-400 rounded-lg hover:bg-slate-900 shrink-0" title="Delete notification">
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