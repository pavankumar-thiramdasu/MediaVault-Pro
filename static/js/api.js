// ============================================================================
// MediaVault Pro v7.1 — Global State, CSRF API Client, Offline Sync & Storage
// (static/js/api.js)
// ============================================================================

let isSidebarExpanded = false;

const READING_STATUSES = ['Reading', 'Caught Up', 'Completed', 'On Hold', 'Dropped', 'Plan to Read', 'To Review'];
const WATCH_STATUSES = ['Watching', 'Caught Up', 'Completed', 'On Hold', 'Dropped', 'Plan to Watch', 'To Review'];
const ALL_LIBRARY_TYPES = ['anime', 'manga', 'novel', 'movie', 'tv'];
const PROGRESS_UNIT_LABELS = {
    episodes: 'eps',
    chapters: 'ch',
    volumes: 'vols',
    pages: 'pgs',
    minutes: 'mins',
    percent: '%'
};

const ALL_MODAL_IDS = [
    'detail-modal',
    'edit-modal',
    'api-modal',
    'data-modal',
    'stats-modal',
    'calendar-modal',
    'notifications-modal',
    'users-modal',
    'anilist-modal',
    'network-modal',
    'tools-drawer-modal'
];

// Shared Application State
let currentType = 'anime';
let currentViewMode = 'grid';
let currentGroupBy = 'status';
let currentSortBy = 'default';
let currentStatusFilter = 'ALL';
let currentTagFilter = 'ALL';
let currentFormatFilter = 'ALL';
let hideHiatusMode = false;
let selectedGenres = new Set();
let genreMatchMode = 'ALL';
let searchQuery = '';
let searchDebounceTimer = null;
const progressSaveTimers = {};
const autoSyncTimers = {};
let mediaItems = [];
let db = null;
let usePythonSQLite = false;
let activeDetailItem = null;
let activeNotifTab = 'all';

let isGuestMode = false;
let isBulkSelectMode = false;
let selectedBulkIds = new Set();

let currentUser = null;
let currentVaultOwner = 'me';
let sharedUsersCache = [];
let userSettingsCache = {};
let serverOAuthConfigCache = {};
let pendingImportItems = [];

// Offline Retention & Tailscale Auto-Sync State
const STATUS_PROBE_TIMEOUT_MS = 4000;
const ITEMS_FETCH_TIMEOUT_MS = 6500;
const RECONNECT_POLL_INTERVAL_MS = 25000;

let isOfflineMode = false;
let offlineLastSyncedAt = 0;
let offlinePendingCount = 0;
let offlineSyncInProgress = false;
let reconnectPollTimer = null;
let offlineListenersBound = false;

function int(v) {
    return parseInt(v, 10) || 0;
}

function getStatusesForType(type) {
    return (type === 'manga' || type === 'novel') ? READING_STATUSES : WATCH_STATUSES;
}

function getShortUnitLabel(item) {
    const u = (item.progress_unit || '').toLowerCase();
    if (PROGRESS_UNIT_LABELS[u]) return PROGRESS_UNIT_LABELS[u];
    return (item.type === 'manga' || item.type === 'novel') ? 'ch' : 'eps';
}

function isItemOnHiatus(item) {
    if (!item) return false;
    const mh = int(item.manual_hiatus || 0);
    if (mh > 0) return true;
    if (mh < 0) return false;
    if (typeof item.is_hiatus === 'boolean') return item.is_hiatus;
    return String(item.release_status || '').trim().toUpperCase() === 'HIATUS';
}

function getItemUnreadCount(item) {
    if (!item || item.is_trashed || item.is_archived) return 0;
    if (['Completed', 'Dropped'].includes(item.status)) return 0;
    const prog = Math.max(0, int(item.progress || 0));
    let latest = Math.max(0, int(item.latest_released || 0));
    const nextAir = int(item.next_airing_ep || 0);
    if (item.type === 'anime' && nextAir > 1) {
        latest = Math.max(latest, nextAir - 1);
    }
    return latest > prog ? (latest - prog) : 0;
}

function closeModalById(modalId) {
    const el = document.getElementById(modalId);
    if (!el) return;
    el.classList.add('hidden');
    if (modalId === 'detail-modal') {
        activeDetailItem = null;
    }
    if (modalId === 'tools-drawer-modal') {
        const toolsBtn = document.getElementById('sidebar-tools-btn');
        if (toolsBtn) toolsBtn.setAttribute('aria-expanded', 'false');
    }
}

// --- SERVICE WORKER REGISTRATION & OFFLINE STATUS BANNER ---
async function registerOfflineServiceWorker() {
    if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return;
    try {
        const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/' });
        if (reg && reg.waiting) {
            reg.waiting.postMessage({ type: 'SKIP_WAITING' });
        }
    } catch (_) {}
}

function updateOfflineStatusBanner() {
    const badge = document.getElementById('db-mode-badge');
    if (badge) {
        if (isOfflineMode) {
            badge.innerText = offlinePendingCount > 0
                ? `Offline (${offlinePendingCount} pending)`
                : 'Offline Cache v7.1';
            badge.className = 'px-2 py-0.5 text-[10px] font-bold uppercase rounded-full bg-amber-500/20 text-amber-300 border border-amber-500/30';
        } else if (usePythonSQLite) {
            badge.innerText = 'FastAPI SQLite v7.1';
            badge.className = 'px-2 py-0.5 text-[10px] font-bold uppercase rounded-full bg-emerald-500/20 text-emerald-400 border border-emerald-500/30';
        } else {
            badge.innerText = 'IndexedDB Mode';
            badge.className = 'px-2 py-0.5 text-[10px] font-bold uppercase rounded-full bg-slate-800 text-slate-300 border border-slate-700';
        }
    }

    const banner = document.getElementById('offline-status-banner');
    const textEl = document.getElementById('offline-status-text');
    const syncBtn = document.getElementById('offline-sync-now-btn');
    if (!banner || !textEl) return;

    if (!isOfflineMode && offlinePendingCount === 0 && !offlineSyncInProgress) {
        banner.classList.add('hidden');
        return;
    }

    const syncedLabel = (window.MVOffline && offlineLastSyncedAt)
        ? window.MVOffline.formatLastSynced(offlineLastSyncedAt)
        : 'recently';

    if (offlineSyncInProgress) {
        textEl.innerText = `Syncing ${offlinePendingCount || ''} offline update(s) with SQLite...`;
        if (syncBtn) syncBtn.disabled = true;
    } else if (isOfflineMode) {
        const pendingPart = offlinePendingCount > 0
            ? ` • ${offlinePendingCount} pending change${offlinePendingCount === 1 ? '' : 's'}`
            : '';
        textEl.innerText = `Offline • Last synced ${syncedLabel}${pendingPart}`;
        if (syncBtn) {
            syncBtn.disabled = false;
            syncBtn.innerText = 'Retry Sync';
        }
    } else if (offlinePendingCount > 0) {
        textEl.innerText = `${offlinePendingCount} offline update${offlinePendingCount === 1 ? '' : 's'} waiting to sync`;
        if (syncBtn) {
            syncBtn.disabled = false;
            syncBtn.innerText = 'Sync Now';
        }
    }

    banner.classList.remove('hidden');
}

function startReconnectPolling() {
    if (reconnectPollTimer) return;
    reconnectPollTimer = setInterval(() => {
        if (!isOfflineMode && offlinePendingCount === 0) {
            stopReconnectPolling();
            return;
        }
        if (document.visibilityState === 'visible') {
            updateOfflineStatusBanner();
            if (navigator.onLine !== false) {
                attemptReconnectSync(false);
            }
        }
    }, RECONNECT_POLL_INTERVAL_MS);
}

function stopReconnectPolling() {
    if (reconnectPollTimer) {
        clearInterval(reconnectPollTimer);
        reconnectPollTimer = null;
    }
}

function bindOfflineLifecycleListeners() {
    if (offlineListenersBound) return;
    offlineListenersBound = true;

    window.addEventListener('online', () => {
        if (isOfflineMode || offlinePendingCount > 0) {
            attemptReconnectSync(false);
        }
    });

    window.addEventListener('offline', () => {
        if (usePythonSQLite && currentUser && !isOfflineMode) {
            enterOfflineModeFromActiveSession(false);
        }
    });

    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible' && (isOfflineMode || offlinePendingCount > 0)) {
            updateOfflineStatusBanner();
            if (navigator.onLine !== false) {
                attemptReconnectSync(false);
            }
        }
    });
}

function enterOfflineModeFromActiveSession(notifyUser = true) {
    isOfflineMode = true;
    currentVaultOwner = 'me';
    if (typeof updateUserUIHeader === 'function') updateUserUIHeader();
    updateOfflineStatusBanner();
    startReconnectPolling();
    if (notifyUser) {
        showToast('Server unreachable — switched to Offline Mode (changes will queue for Tailscale sync)', 'info');
    }
}

// --- MODULAR HTML PARTIAL LOADER ---
async function loadHtmlPartials() {
    const container = document.getElementById('modals-root');
    if (!container || document.getElementById('users-modal')) return;
    const partials = ['/static/modals-account.html?v=7.1', '/static/modals-vault.html?v=7.1'];
    for (const url of partials) {
        try {
            const res = await fetch(url);
            if (res.ok) {
                const html = await res.text();
                container.insertAdjacentHTML('beforeend', html);
            }
        } catch (e) {}
    }
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

// --- SIDEBAR CONTROLS ---
function toggleSidebar() {
    isSidebarExpanded = !isSidebarExpanded;
    applySidebarState();
}

function closeSidebarOnMobile() {
    if (window.innerWidth < 768 && isSidebarExpanded) {
        isSidebarExpanded = false;
        applySidebarState();
    }
}

// function applySidebarState() {
//     const sidebar = document.getElementById('app-sidebar');
//     const backdrop = document.getElementById('sidebar-backdrop');
//     const labels = document.querySelectorAll('.sidebar-label');
//     const tooltips = document.querySelectorAll('.sidebar-tooltip');
//     const buttons = document.querySelectorAll('.sidebar-btn, .type-nav-btn');
//     const footerActions = document.getElementById('sidebar-footer-actions');
//     if (footerActions) {
//         footerActions.classList.toggle('mv-sidebar-footer-stacked', !isSidebarExpanded);
//     }

//     if (!sidebar) return;

//     if (isSidebarExpanded) {
//         sidebar.classList.remove('-translate-x-full', 'md:w-16');
//         sidebar.classList.add('translate-x-0', 'w-64', 'md:w-64');
//         if (backdrop) backdrop.classList.remove('hidden');

//         labels.forEach(el => el.classList.remove('hidden'));
//         tooltips.forEach(el => el.classList.add('!hidden'));
//         buttons.forEach(btn => {
//             btn.classList.remove('justify-center', 'md:justify-center');
//             btn.classList.add('justify-start', 'px-3');
//         });
//     } else {
//         sidebar.classList.add('-translate-x-full', 'md:w-16');
//         sidebar.classList.remove('translate-x-0', 'md:w-64');
//         if (backdrop) backdrop.classList.add('hidden');

//         labels.forEach(el => el.classList.add('hidden'));
//         tooltips.forEach(el => el.classList.remove('!hidden'));
//         buttons.forEach(btn => {
//             btn.classList.add('justify-center', 'md:justify-center');
//             btn.classList.remove('justify-start', 'px-3');
//         });
//     }
// }

// function applySidebarState() {
//     const sidebar = document.getElementById('app-sidebar');
//     const backdrop = document.getElementById('sidebar-backdrop');
//     const labels = document.querySelectorAll('.sidebar-label');
//     const tooltips = document.querySelectorAll('.sidebar-tooltip');
//     const footerActions = document.getElementById('sidebar-footer-actions');

//     if (!sidebar) return;

//     sidebar.classList.toggle('mv-sidebar-expanded', isSidebarExpanded);
//     if (footerActions) {
//         footerActions.classList.toggle('mv-sidebar-footer-stacked', !isSidebarExpanded);
//     }

//     if (isSidebarExpanded) {
//         if (backdrop) backdrop.classList.remove('hidden');
//         labels.forEach(el => el.classList.remove('hidden'));
//         tooltips.forEach(el => el.classList.add('!hidden'));
//     } else {
//         if (backdrop) backdrop.classList.add('hidden');
//         labels.forEach(el => el.classList.add('hidden'));
//         tooltips.forEach(el => el.classList.remove('!hidden'));
//     }
// }

function applySidebarState() {
    const sidebar = document.getElementById('app-sidebar');
    const backdrop = document.getElementById('sidebar-backdrop');
    const labels = document.querySelectorAll('#app-sidebar .sidebar-label');
    const tooltips = document.querySelectorAll('#app-sidebar .sidebar-tooltip');
    const footerActions = document.getElementById('sidebar-footer-actions');

    if (!sidebar) return;

    // Let CSS handle smooth fade/slide transitions instead of display:none snapping
    labels.forEach(el => el.classList.remove('hidden'));

    sidebar.classList.toggle('mv-sidebar-expanded', isSidebarExpanded);
    if (footerActions) {
        footerActions.classList.toggle('mv-sidebar-footer-stacked', !isSidebarExpanded);
    }

    if (isSidebarExpanded) {
        if (backdrop) backdrop.classList.remove('hidden');
        tooltips.forEach(el => el.classList.add('!hidden'));
    } else {
        if (backdrop) backdrop.classList.add('hidden');
        tooltips.forEach(el => el.classList.remove('!hidden'));
    }
}

// --- CSRF-PROTECTED API FETCH CLIENT (WITH OPTIONAL TIMEOUT) ---
function getSessionToken() {
    return '';
}

function setSessionToken(token) {
    // No-op in HttpOnly cookie architecture
}

async function apiFetch(url, options = {}) {
    const { timeoutMs = 0, ...fetchOpts } = options || {};

    if (url === '/api/reminders/action' && fetchOpts.body) {
        try {
            const parsed = JSON.parse(fetchOpts.body);
            if (parsed.action === 'dismiss') {
                parsed.action = 'dismissed';
                fetchOpts.body = JSON.stringify(parsed);
            }
        } catch (e) {}
    }

    const headers = {
        'X-Requested-With': 'MediaVault',
        ...(currentUser && currentUser.csrf_token ? { 'X-CSRF-Token': currentUser.csrf_token } : {}),
        ...(fetchOpts.headers || {})
    };

    if (timeoutMs > 0 && typeof AbortController !== 'undefined') {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), timeoutMs);
        try {
            return await fetch(url, {
                ...fetchOpts,
                headers,
                credentials: 'same-origin',
                signal: controller.signal
            });
        } finally {
            clearTimeout(timer);
        }
    }

    return fetch(url, { ...fetchOpts, headers, credentials: 'same-origin' });
}

function isReadOnlyVault() {
    return usePythonSQLite && !isOfflineMode && currentVaultOwner !== 'me' && currentUser && currentVaultOwner !== currentUser.id;
}

// --- DARK / LIGHT THEME WITH SMOOTH CROSS-FADE & ICON SPIN ---
function initTheme() {
    const savedTheme = localStorage.getItem('mediavault_theme') || 'dark';
    if (savedTheme === 'light') document.documentElement.classList.remove('dark');
    else document.documentElement.classList.add('dark');
    updateThemeIcon(false);
}

function toggleTheme() {
    const root = document.documentElement;
    root.classList.add('mv-theme-transitioning');
    const isDark = root.classList.toggle('dark');
    localStorage.setItem('mediavault_theme', isDark ? 'dark' : 'light');
    updateThemeIcon(true);
    setTimeout(() => root.classList.remove('mv-theme-transitioning'), 340);
    showToast(`Switched to ${isDark ? 'Dark' : 'Light'} Mode`, 'info');
}

function updateThemeIcon(animate = false) {
    const icon = document.getElementById('theme-icon');
    if (!icon) return;
    const isDark = document.documentElement.classList.contains('dark');
    icon.setAttribute('data-lucide', isDark ? 'sun' : 'moon');
    if (typeof lucide !== 'undefined') lucide.createIcons();
    if (animate) {
        const freshIcon = document.getElementById('theme-icon');
        if (freshIcon) {
            freshIcon.classList.remove('mv-theme-spin');
            void freshIcon.offsetWidth;
            freshIcon.classList.add('mv-theme-spin');
        }
    }
}

function toggleGuestMode() {
    isGuestMode = !isGuestMode;
    const pill = document.getElementById('guest-mode-state-pill');
    if (pill) {
        pill.innerText = isGuestMode ? 'ON' : 'OFF';
        pill.className = isGuestMode
            ? 'px-1.5 py-0.5 rounded bg-emerald-600 !text-white text-[10px] font-bold'
            : 'text-[10px] text-slate-500';
    }
    if (typeof closeMoreMenu === 'function') closeMoreMenu();
    if (typeof renderApp === 'function') renderApp();
    showToast(isGuestMode ? '👁️ Guest Mode ON (Personal notes & scores hidden)' : '👁️ Guest Mode OFF', 'info');
}

// --- HTML, JS & URL SANITIZERS ---
function escapeHtml(str) {
    if (!str) return '';

    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}
function escapeJsString(str) {
    if (!str) return '';
    return String(str)
        .replace(/\\/g, '\\\\')
        .replace(/'/g, "\\'")
        .replace(/"/g, '\\"')
        .replace(/\r/g, '\\r')
        .replace(/\n/g, '\\n');
}

function sanitizeExternalUrl(rawUrl, fallback = '') {
    if (!rawUrl || typeof rawUrl !== 'string') return fallback;
    const trimmed = rawUrl.trim();
    if (!trimmed) return fallback;
    if (trimmed.startsWith('/') && !trimmed.startsWith('//')) return trimmed;
    try {
        const parsed = new URL(trimmed, window.location.origin);
        if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
            return fallback;
        }
        if (window.location.protocol === 'https:' && parsed.protocol === 'http:') {
            if (parsed.hostname !== 'localhost' && parsed.hostname !== '127.0.0.1') {
                parsed.protocol = 'https:';
            }
        }
        if (
            parsed.hostname.toLowerCase() === 'uploads.mangadex.org' &&
            parsed.pathname.startsWith('/covers/')
        ) {
            parsed.protocol = 'https:';
            return `/cover-proxy?url=${encodeURIComponent(parsed.href)}`;
        }
        return parsed.href;
    } catch (e) {
        return fallback;
    }
}

function formatNotesWithSpoilers(rawText) {
    if (!rawText) return '';
    const safe = escapeHtml(rawText);
    return safe.replace(
        /\|\|(.+?)\|\|/g,
        `<span data-spoiler-toggle="true" class="blur-sm bg-slate-800 px-1.5 py-0.5 rounded cursor-pointer select-none transition-all" title="Click to reveal spoiler">$1</span>`
    );
}

// --- TOAST NOTIFICATIONS & 1-CLICK UNDO ---
function showToast(message, type = 'info', undoOption = null) {
    const container = document.getElementById('toast-container');
    if (!container) return;
    const toast = document.createElement('div');
    const bg = type === 'success'
        ? 'bg-emerald-600 border-emerald-400/50'
        : (type === 'error' ? 'bg-red-600 border-red-400/50' : 'bg-indigo-600 border-indigo-400/50');
    toast.className = `px-4 py-3 rounded-xl shadow-2xl border text-xs font-semibold !text-white transition-all transform translate-y-2 opacity-0 flex items-center justify-between gap-3 pointer-events-auto ${bg}`;

    const msgSpan = document.createElement('span');
    msgSpan.textContent = String(message || '');
    toast.appendChild(msgSpan);

    if (undoOption) {
        const undoBtn = document.createElement('button');
        undoBtn.type = 'button';
        undoBtn.className = 'px-2.5 py-1 bg-black/30 hover:bg-black/50 !text-white rounded-lg text-[11px] font-bold uppercase tracking-wider shrink-0 border border-white/25 transition-all';
        undoBtn.innerText = '↩ Undo';
        undoBtn.onclick = async () => {
            toast.remove();
            if (typeof undoOption === 'function') {
                await undoOption();
            } else if (typeof undoOption === 'string') {
                await triggerUndoSnapshot(undoOption);
            }
        };
        toast.appendChild(undoBtn);
    }

    container.appendChild(toast);
    requestAnimationFrame(() => toast.classList.remove('translate-y-2', 'opacity-0'));
    const duration = undoOption ? 6500 : 4000;
    setTimeout(() => {
        if (toast.parentNode) {
            toast.classList.add('opacity-0', 'translate-y-2');
            setTimeout(() => toast.remove(), 300);
        }
    }, duration);
}

async function triggerUndoSnapshot(snapshotId = null) {
    if (!usePythonSQLite || isOfflineMode || isReadOnlyVault()) return;
    try {
        const res = await apiFetch('/api/undo/restore', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ snapshot_id: snapshotId })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            if (typeof renderApp === 'function') renderApp();
            showToast(data.message || 'Rolled back change!', 'success');
        } else {
            showToast(data.message || 'Nothing to undo', 'error');
        }
    } catch (e) {
        showToast('Failed to restore undo snapshot', 'error');
    }
}

function copyToClipboard(text) {
    if (!text) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(() => {
            showToast('Copied to clipboard!', 'success');
        }).catch(() => {
            fallbackCopyToClipboard(text);
        });
        return;
    }
    fallbackCopyToClipboard(text);
}

function fallbackCopyToClipboard(text) {
    const el = document.createElement('textarea');
    el.value = text;
    document.body.appendChild(el);
    el.select();
    document.execCommand('copy');
    document.body.removeChild(el);
    showToast('Copied to clipboard!', 'success');
}

// --- HYBRID STORAGE ENGINE (SQLite Backend + Persistent IndexedDB Snapshot) ---
function initDB() {
    if (window.MVOffline && typeof window.MVOffline.open === 'function') {
        window.MVOffline.open().catch(() => {});
    }
    return new Promise((resolve, reject) => {
        const req = indexedDB.open('MediaVaultProDB_v6', 1);
        req.onupgradeneeded = (e) => {
            const dbInstance = e.target.result;
            if (!dbInstance.objectStoreNames.contains('media')) {
                dbInstance.createObjectStore('media', { keyPath: 'id' });
            }
        };
        req.onsuccess = (e) => { db = e.target.result; resolve(db); };
        req.onerror = (e) => reject(e);
    });
}

async function handleRealAuthExpired() {
    const prevUserId = currentUser ? currentUser.id : null;
    let pendingForUser = 0;

    if (window.MVOffline) {
        if (prevUserId) {
            pendingForUser = await window.MVOffline.getPendingCount(prevUserId);
        }
        if (pendingForUser > 0) {
            await window.MVOffline.clearVaultSnapshotOnly();
        } else {
            await window.MVOffline.clearAllOfflineData();
        }
    }

    isOfflineMode = false;
    offlineLastSyncedAt = 0;
    offlinePendingCount = pendingForUser;
    stopReconnectPolling();

    currentUser = null;
    userSettingsCache = {};
    sharedUsersCache = [];
    mediaItems = [];
    if (typeof renderApp === 'function') renderApp();
    updateOfflineStatusBanner();

    const msg = pendingForUser > 0
        ? `Session expired — sign in to sync ${pendingForUser} pending offline chapter update(s).`
        : '';
    if (typeof showLockOverlay === 'function') showLockOverlay(msg, false);
}

function resolveOfflineProgressMerge(freshItem, entry) {
    const serverProg = Math.max(0, int(freshItem.progress));
    const baseProg = Math.max(0, int(entry.baseProgress));
    const targetProg = Math.max(0, int(entry.targetProgress));
    const delta = (typeof entry.delta === 'number') ? entry.delta : (targetProg - baseProg);

    if (serverProg === baseProg) {
        return { progress: targetProg, conflict: false };
    }

    if (delta < 0 || entry.mode === 'direct') {
        const serverUpdatedMs = Date.parse(freshItem.updated_at || '') || 0;
        const localUpdatedMs = Number(entry.updatedAt || 0);
        if (localUpdatedMs >= serverUpdatedMs) {
            return { progress: targetProg, conflict: true, kept: 'local' };
        }
        return { progress: serverProg, conflict: true, kept: 'server' };
    }

    return { progress: Math.max(serverProg, targetProg), conflict: false };
}

async function flushOfflineProgressQueue(showFeedback = true) {
    if (!window.MVOffline || !currentUser || !usePythonSQLite || isOfflineMode) {
        return { synced: 0, skipped: true };
    }
    if (offlineSyncInProgress) {
        return { synced: 0, busy: true };
    }

    const pending = await window.MVOffline.getPendingQueue(currentUser.id);
    offlinePendingCount = pending.length;
    if (pending.length === 0) {
        updateOfflineStatusBanner();
        return { synced: 0 };
    }

    offlineSyncInProgress = true;
    updateOfflineStatusBanner();

    try {
        const res = await apiFetch(
            `/api/items?owner_id=${encodeURIComponent(currentUser.id)}&include_archived=true&include_trashed=true`,
            { cache: 'no-store', timeoutMs: ITEMS_FETCH_TIMEOUT_MS }
        );
        if (res.status === 401) {
            offlineSyncInProgress = false;
            await handleRealAuthExpired();
            return { synced: 0, authExpired: true };
        }
        if (!res.ok) {
            offlineSyncInProgress = false;
            updateOfflineStatusBanner();
            return { synced: 0, failed: true };
        }

        const serverItems = (await res.json()) || [];
        const serverMap = new Map(serverItems.map((it) => [String(it.id), it]));

        const mergedBatch = [];
        const syncedIds = [];
        let conflictCount = 0;

        pending.forEach((entry) => {
            const fresh = serverMap.get(String(entry.id));
            if (!fresh) {
                syncedIds.push(entry.id);
                return;
            }

            const serverProg = Math.max(0, int(fresh.progress));
            const mergeRes = resolveOfflineProgressMerge(fresh, entry);
            if (mergeRes.conflict) conflictCount += 1;
            const mergedProg = mergeRes.progress;

            const mergedConsumed = String(entry.lastConsumedAt || '') > String(fresh.last_consumed_at || '')
                ? entry.lastConsumedAt
                : (fresh.last_consumed_at || entry.lastConsumedAt || '');

            if (mergedProg !== serverProg || mergedConsumed !== (fresh.last_consumed_at || '')) {
                mergedBatch.push({
                    ...fresh,
                    progress: mergedProg,
                    last_consumed_at: mergedConsumed
                });
            }
            syncedIds.push(entry.id);
        });

        if (mergedBatch.length > 0) {
            const saveRes = await apiFetch('/api/items', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(mergedBatch),
                timeoutMs: ITEMS_FETCH_TIMEOUT_MS
            });
            if (saveRes.status === 401) {
                offlineSyncInProgress = false;
                await handleRealAuthExpired();
                return { synced: 0, authExpired: true };
            }
            if (!saveRes.ok) {
                offlineSyncInProgress = false;
                updateOfflineStatusBanner();
                return { synced: 0, failed: true };
            }
        }

        await window.MVOffline.removePendingEntries(syncedIds);
        offlinePendingCount = await window.MVOffline.getPendingCount(currentUser.id);

        const mergedById = new Map(mergedBatch.map((it) => [String(it.id), it]));
        const finalItems = serverItems.map((it) => mergedById.get(String(it.id)) || it);

        if (currentVaultOwner === 'me' || currentVaultOwner === currentUser.id) {
            mediaItems = finalItems;
        }
        offlineLastSyncedAt = Date.now();
        await window.MVOffline.saveVaultSnapshot(currentUser, finalItems, offlineLastSyncedAt);

        offlineSyncInProgress = false;
        updateOfflineStatusBanner();

        if (typeof updateCounts === 'function') updateCounts();
        if (typeof updateSharedCounterLabel === 'function') updateSharedCounterLabel();
        if (typeof refreshUnreadFromVault === 'function') refreshUnreadFromVault();
        if (typeof loadUserCollections === 'function') loadUserCollections();
        if (typeof renderApp === 'function') renderApp();

        if (showFeedback && (mergedBatch.length > 0 || conflictCount > 0)) {
            const conflictNote = conflictCount > 0
                ? ` (${conflictCount} timestamp-resolved edit${conflictCount === 1 ? '' : 's'})`
                : '';
            showToast(
                `Synced ${mergedBatch.length} offline chapter update${mergedBatch.length === 1 ? '' : 's'} to SQLite${conflictNote}!`,
                'success'
            );
        }
        return { synced: mergedBatch.length, conflicts: conflictCount };
    } catch (_) {
        offlineSyncInProgress = false;
        enterOfflineModeFromActiveSession(false);
        return { synced: 0, offline: true };
    }
}

async function checkPythonBackend() {
    bindOfflineLifecycleListeners();

    try {
        localStorage.removeItem('mediavault_session_token');
    } catch (e) {}

    try {
        const res = await apiFetch('/api/status', {
            cache: 'no-store',
            timeoutMs: STATUS_PROBE_TIMEOUT_MS
        });
        if (res.ok) {
            const data = await res.json();
            usePythonSQLite = true;
            isOfflineMode = false;
            stopReconnectPolling();

            if (data.setup_required) {
                if (window.MVOffline) await window.MVOffline.clearAllOfflineData();
                updateOfflineStatusBanner();
                if (typeof showLockOverlay === 'function') showLockOverlay('', true);
                return true;
            }
            if (!data.authenticated) {
                await handleRealAuthExpired();
                return true;
            }

            currentUser = data.user;
            userSettingsCache = data.settings || {};
            sharedUsersCache = data.shared_users || [];
            serverOAuthConfigCache = data.server_oauth_config || {};
            if (typeof appSystemNotifications !== 'undefined') {
                appSystemNotifications = data.notifications || [];
            }

            if (window.MVOffline) {
                window.MVOffline.requestPersistentStorage();
                const allQueued = await window.MVOffline.getPendingQueue();
                const foreignIds = allQueued
                    .filter((q) => q.userId && q.userId !== String(currentUser.id))
                    .map((q) => q.id);
                if (foreignIds.length > 0) {
                    await window.MVOffline.removePendingEntries(foreignIds);
                }
                offlinePendingCount = await window.MVOffline.getPendingCount(currentUser.id);
            }

            if (typeof hideLockOverlay === 'function') hideLockOverlay();
            if (typeof updateUserUIHeader === 'function') updateUserUIHeader();

            if (offlinePendingCount > 0) {
                await flushOfflineProgressQueue(true);
            }

            updateOfflineStatusBanner();
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            return true;
        }
    } catch (e) {
        if (window.MVOffline) {
            const snap = await window.MVOffline.getVaultSnapshot();
            if (snap && snap.session && snap.session.user && snap.session.user.id) {
                usePythonSQLite = true;
                isOfflineMode = true;
                currentUser = snap.session.user;
                currentVaultOwner = 'me';
                sharedUsersCache = [];
                offlineLastSyncedAt = (snap.syncInfo && snap.syncInfo.lastSyncedAt) || snap.session.lastSyncedAt || 0;
                offlinePendingCount = await window.MVOffline.getPendingCount(currentUser.id);

                if (typeof hideLockOverlay === 'function') hideLockOverlay();
                if (typeof updateUserUIHeader === 'function') updateUserUIHeader();
                updateOfflineStatusBanner();
                startReconnectPolling();
                return true;
            }
        }
        usePythonSQLite = false;
    }

    updateOfflineStatusBanner();
    return false;
}

async function attemptReconnectSync(manual = false) {
    if (offlineSyncInProgress) return false;
    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
        if (manual) showToast('Device is offline — turn on Wi-Fi/Mobile Data & Tailscale to sync.', 'info');
        return false;
    }

    try {
        const res = await apiFetch('/api/status', {
            cache: 'no-store',
            timeoutMs: STATUS_PROBE_TIMEOUT_MS
        });
        if (!res.ok) {
            if (manual) showToast('Server is still unreachable.', 'info');
            return false;
        }

        const data = await res.json();
        if (data.setup_required) {
            if (window.MVOffline) await window.MVOffline.clearAllOfflineData();
            if (typeof showLockOverlay === 'function') showLockOverlay('', true);
            return false;
        }
        if (!data.authenticated) {
            await handleRealAuthExpired();
            return false;
        }

        const wasOffline = isOfflineMode;
        usePythonSQLite = true;
        isOfflineMode = false;
        stopReconnectPolling();

        currentUser = data.user;
        userSettingsCache = data.settings || {};
        sharedUsersCache = data.shared_users || [];
        serverOAuthConfigCache = data.server_oauth_config || {};
        if (typeof appSystemNotifications !== 'undefined') {
            appSystemNotifications = data.notifications || [];
        }

        if (typeof updateUserUIHeader === 'function') updateUserUIHeader();

        const flushRes = await flushOfflineProgressQueue(true);
        if (!flushRes.synced) {
            await loadItems();
            if (typeof renderApp === 'function') renderApp();
            if (wasOffline || manual) {
                showToast('Reconnected to MediaVault SQLite!', 'success');
            }
        }

        updateOfflineStatusBanner();
        if (typeof refreshOAuthStatusBadges === 'function') refreshOAuthStatusBadges();
        if (typeof fetchCalendarAndNotifications === 'function') {
            fetchCalendarAndNotifications().catch(() => {});
        }
        return true;
    } catch (_) {
        if (manual) {
            showToast('Tailscale / PC server still unreachable — staying in Offline Mode.', 'info');
        }
        return false;
    }
}

async function getAllItemsFromDB() {
    if (usePythonSQLite) {
        if (!currentUser) return [];

        if (isOfflineMode && window.MVOffline) {
            const snap = await window.MVOffline.getVaultSnapshot();
            return (snap && Array.isArray(snap.items)) ? snap.items : [];
        }

        const ownerParam = currentVaultOwner === 'me' ? currentUser.id : currentVaultOwner;
        try {
            const res = await apiFetch(
                `/api/items?owner_id=${encodeURIComponent(ownerParam)}&include_archived=true&include_trashed=true`,
                { cache: 'no-store', timeoutMs: ITEMS_FETCH_TIMEOUT_MS }
            );
            if (res.status === 401) {
                await handleRealAuthExpired();
                return [];
            }
            if (res.ok) {
                const items = (await res.json()) || [];
                if (window.MVOffline && (currentVaultOwner === 'me' || ownerParam === currentUser.id)) {
                    offlineLastSyncedAt = Date.now();
                    await window.MVOffline.saveVaultSnapshot(currentUser, items, offlineLastSyncedAt);
                    updateOfflineStatusBanner();
                }
                return items;
            }
            return [];
        } catch (_) {
            if (window.MVOffline && (currentVaultOwner === 'me' || ownerParam === currentUser.id)) {
                const snap = await window.MVOffline.getVaultSnapshot();
                if (snap && Array.isArray(snap.items)) {
                    offlineLastSyncedAt = (snap.syncInfo && snap.syncInfo.lastSyncedAt) || offlineLastSyncedAt;
                    enterOfflineModeFromActiveSession(false);
                    return snap.items;
                }
            }
            return [];
        }
    }

    return new Promise((resolve) => {
        if (!db) return resolve([]);
        const req = db.transaction('media', 'readonly').objectStore('media').getAll();
        req.onsuccess = () => resolve(req.result || []);
        req.onerror = () => resolve([]);
    });
}

async function saveProgressWithOfflineFallback(item, prevProgress, mode = 'delta') {
    if (isReadOnlyVault() || !item) return { ok: false };

    if (usePythonSQLite && isOfflineMode) {
        if (window.MVOffline && currentUser) {
            await window.MVOffline.enqueueProgressChange(currentUser.id, item, prevProgress, item.progress, { mode });
            offlinePendingCount = await window.MVOffline.getPendingCount(currentUser.id);
            updateOfflineStatusBanner();
            startReconnectPolling();
        }
        return { ok: true, offline: true };
    }

    if (usePythonSQLite) {
        try {
            const res = await apiFetch('/api/items', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(item),
                timeoutMs: ITEMS_FETCH_TIMEOUT_MS
            });
            if (res.status === 401) {
                if (window.MVOffline && currentUser) {
                    await window.MVOffline.enqueueProgressChange(currentUser.id, item, prevProgress, item.progress, { mode });
                }
                await handleRealAuthExpired();
                return { ok: false, authExpired: true };
            }
            if (res.ok) {
                if (window.MVOffline) {
                    await window.MVOffline.upsertSnapshotItem(item);
                    offlineLastSyncedAt = Date.now();
                    updateOfflineStatusBanner();
                }
                return { ok: true, offline: false };
            }
            return { ok: false };
        } catch (_) {
            if (window.MVOffline && currentUser) {
                await window.MVOffline.enqueueProgressChange(currentUser.id, item, prevProgress, item.progress, { mode });
                offlinePendingCount = await window.MVOffline.getPendingCount(currentUser.id);
            }
            enterOfflineModeFromActiveSession(false);
            return { ok: true, offline: true };
        }
    }

    await saveItemToDB(item);
    return { ok: true, offline: false };
}

async function saveItemToDB(item) {
    if (isReadOnlyVault()) return item;
    if (usePythonSQLite) {
        if (isOfflineMode) {
            showToast('Offline Mode — only +/- chapter updates queue offline. Reconnect Tailscale for full edits.', 'info');
            return item;
        }
        try {
            const res = await apiFetch('/api/items', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(item),
                timeoutMs: ITEMS_FETCH_TIMEOUT_MS
            });
            if (res.status === 401) {
                await handleRealAuthExpired();
                return item;
            }
            if (res.ok && window.MVOffline) {
                await window.MVOffline.upsertSnapshotItem(item);
                offlineLastSyncedAt = Date.now();
            }
        } catch (_) {
            enterOfflineModeFromActiveSession(true);
        }
        return item;
    }
    return new Promise((resolve) => {
        if (!db) return resolve(item);
        const req = db.transaction('media', 'readwrite').objectStore('media').put(item);
        req.onsuccess = () => resolve(item);
    });
}

async function saveItemsBatchToDB(itemsList) {
    if (!itemsList || itemsList.length === 0 || isReadOnlyVault()) return;
    if (usePythonSQLite) {
        if (isOfflineMode) {
            showToast('Offline Mode — reconnect Tailscale to save batch changes.', 'info');
            return;
        }
        await apiFetch('/api/items', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(itemsList)
        });
        return;
    }
    return new Promise((resolve) => {
        if (!db) return resolve();
        const tx = db.transaction('media', 'readwrite');
        const store = tx.objectStore('media');
        itemsList.forEach(i => store.put(i));
        tx.oncomplete = () => resolve();
    });
}

async function deleteItemFromDB(id, permanent = false) {
    if (isReadOnlyVault()) return null;
    if (usePythonSQLite) {
        if (isOfflineMode) {
            showToast('Offline Mode — reconnect Tailscale to delete items.', 'info');
            return null;
        }
        const res = await apiFetch(
            `/api/items/${encodeURIComponent(id)}?permanent=${permanent ? 'true' : 'false'}`,
            { method: 'DELETE', timeoutMs: ITEMS_FETCH_TIMEOUT_MS }
        );
        if (res.status === 401) {
            await handleRealAuthExpired();
            return null;
        }
        if (res.ok) {
            const d = await res.json();
            if (permanent && window.MVOffline) {
                await window.MVOffline.removeSnapshotItem(id);
            }
            return d.snapshot_id || null;
        }
        return null;
    }
    return new Promise((resolve) => {
        if (!db) return resolve(null);
        const req = db.transaction('media', 'readwrite').objectStore('media').delete(id);
        req.onsuccess = () => resolve(null);
    });
}


async function loadItems() {
    mediaItems = await getAllItemsFromDB();
    if (typeof updateCounts === 'function') updateCounts();
    if (typeof updateSharedCounterLabel === 'function') updateSharedCounterLabel();
    if (typeof refreshUnreadFromVault === 'function') refreshUnreadFromVault();
    if (typeof loadUserCollections === 'function') loadUserCollections();
}

async function syncToSQLite() {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    if (isOfflineMode || offlinePendingCount > 0) {
        await attemptReconnectSync(true);
        return;
    }
    await loadItems();
    if (typeof renderApp === 'function') renderApp();
    showToast('Refreshed Vault from SQLite DB!', 'success');
}