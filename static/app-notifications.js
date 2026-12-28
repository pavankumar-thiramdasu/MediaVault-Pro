// ============================================================================
// MediaVault Pro — Notifications, Sequel Alerts & Toasts (app-notifications.js)
// ============================================================================
// [DEV NOTE - React Component Mapping]:
// In React, this file manages the notification states (useState), polling intervals
// (useEffect), and dropdown/modal components for Release Reminders and System Toasts.
// ============================================================================

let appSystemNotifications = [];
let globalReleaseAlerts = [];
let globalCalendarData = {};

async function fetchAppNotificationsAndReminders() {
    if (!usePythonSQLite || !currentUser) return;
    try {
        // 1. Fetch Per-User Perishable System & Sync Activity Center Notifications
        const notifRes = await apiFetch('/api/notifications', { cache: 'no-store' });
        if (notifRes.ok) {
            const notifData = await notifRes.json();
            appSystemNotifications = notifData.notifications || [];
        }

        // 2. Fetch Smart Release Calendar & Sequel/Airing Reminders
        const calRes = await apiFetch('/api/calendar', { cache: 'no-store' });
        if (calRes.ok) {
            const calData = await calRes.json();
            globalCalendarData = calData.calendar || {};
            globalReleaseAlerts = calData.alerts || [];
        }

        updateTopBarBadgeCounts();
    } catch (e) {
        // Silent error handling
    }
}

function updateTopBarBadgeCounts() {
    const badge = document.getElementById('notif-badge-count');
    if (!badge) return;
    const totalCount = appSystemNotifications.length + globalReleaseAlerts.length;
    if (totalCount > 0) {
        badge.innerText = totalCount;
        badge.classList.remove('hidden');
    } else {
        badge.classList.add('hidden');
    }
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
            showToast('Cleared all system notifications', 'info');
        }
    } catch (e) {}
}

async function handleReminderAction(reminderKey, action) {
    try {
        const res = await apiFetch('/api/reminders/action', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ reminder_key: reminderKey, action: action })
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

function openNotificationsModal() {
    const modal = document.getElementById('notifications-modal');
    if (modal) modal.classList.remove('hidden');

    const remindersBox = document.getElementById('modal-reminders-list');
    const systemBox = document.getElementById('modal-system-notifs-list');
    if (!remindersBox || !systemBox) return;

    // 1. Render Release & Season Reminders
    if (globalReleaseAlerts.length === 0) {
        remindersBox.innerHTML = `<p class="text-xs text-slate-500 py-3 text-center italic">No upcoming season alerts or airing reminders right now.</p>`;
    } else {
        remindersBox.innerHTML = globalReleaseAlerts.map(n => {
            const isChecked = n.isChecked;
            const canAdd = n.canAdd && !n.inList;

            return `
                <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800 flex items-center justify-between gap-3.5">
                    <div class="flex items-center gap-3 min-w-0 flex-1">
                        <img src="${escapeHtml(n.thumbnail || 'https://placehold.co/100x150')}" class="w-10 h-14 object-cover rounded border border-slate-800 shrink-0">
                        <div class="min-w-0 flex-1">
                            <div class="flex items-center gap-2 mb-0.5">
                                <span class="px-2 py-0.5 text-[9px] font-bold uppercase rounded ${n.kind === 'sequel' ? 'bg-purple-600/20 text-purple-300 border border-purple-500/40' : 'bg-sky-600/20 text-sky-300 border border-sky-500/40'}">${escapeHtml(n.badge)}</span>
                                <span class="text-[10px] text-slate-400 capitalize">${escapeHtml(n.type)}</span>
                            </div>
                            <h4 class="text-xs font-bold text-white truncate">${escapeHtml(n.title)}</h4>
                            <p class="text-[11px] text-slate-300 mt-0.5">${escapeHtml(n.message)}</p>
                            <div class="flex items-center gap-3 mt-1.5">
                                ${n.anilistUrl ? `<a href="${escapeHtml(n.anilistUrl)}" target="_blank" class="text-[10px] text-indigo-400 hover:underline flex items-center gap-1">View AniList ↗</a>` : ''}
                                ${n.malUrl ? `<a href="${escapeHtml(n.malUrl)}" target="_blank" class="text-[10px] text-blue-400 hover:underline flex items-center gap-1">View MAL ↗</a>` : ''}
                            </div>
                        </div>
                    </div>
                    <div class="flex items-center gap-1.5 shrink-0">
                        ${canAdd ? `
                            <button onclick="importSequelFromNotification(${n.anilistId || 'null'}, '${escapeJsString(n.title)}', '${escapeJsString(n.type)}', '${escapeJsString(n.reminderKey)}')" class="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-xs font-semibold shadow">
                                + Add to List
                            </button>
                        ` : ''}
                        ${!isChecked ? `
                            <button onclick="handleReminderAction('${escapeJsString(n.reminderKey)}', 'checked')" class="px-2.5 py-1.5 bg-slate-900 hover:bg-slate-800 text-emerald-400 border border-slate-800 rounded-lg text-[11px] font-semibold" title="Mark Checked (Removes +Add button)">
                                ✓ Checked
                            </button>
                        ` : `<span class="text-[10px] text-emerald-400 font-bold px-1.5">✓ Checked</span>`}
                        <button onclick="handleReminderAction('${escapeJsString(n.reminderKey)}', 'dismiss')" class="p-1.5 text-slate-500 hover:text-red-400 rounded-lg hover:bg-slate-900" title="Dismiss alert">
                            <i data-lucide="x" class="w-4 h-4"></i>
                        </button>
                    </div>
                </div>
            `;
        }).join('');
    }

    // 2. Render Perishable System & Sync Activity Center Notifications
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
                <button onclick="removeAppNotification('${escapeJsString(n.id)}')" class="p-1.5 text-slate-500 hover:text-red-400 rounded-lg hover:bg-slate-900 shrink-0" title="Delete">
                    <i data-lucide="x" class="w-4 h-4"></i>
                </button>
            </div>
        `).join('');
    }

    lucide.createIcons();
}

function closeNotificationsModal() {
    const modal = document.getElementById('notifications-modal');
    if (modal) modal.classList.add('hidden');
}

async function importSequelFromNotification(anilistId, title, mtype, reminderKey) {
    closeNotificationsModal();
    const item = {
        id: anilistId ? `anilist-${anilistId}` : `item-${Date.now()}`,
        type: mtype || 'anime',
        anilistId: anilistId ? parseInt(anilistId) : null,
        title: title,
        status: mtype === 'manga' ? 'Plan to Read' : 'Plan to Watch',
        progress: 0,
        total: 0,
        is_shared: false
    };
    await saveItemToDB(item);
    if (reminderKey) {
        await handleReminderAction(reminderKey, 'checked');
    }
    await loadItems();
    renderApp();
    showToast(`Added "${title}" to your list!`, 'success');
}