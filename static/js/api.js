// ============================================================================
// MediaVault Pro v6.2 — Global State, CSRF API Client, Sanitizers & Storage (static/js/api.js)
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
    'network-modal'
];

// Shared Application State
let currentType = 'anime';
let currentViewMode = 'grid';
let currentGroupBy = 'status';
let currentSortBy = 'default';
let currentStatusFilter = 'ALL';
let currentTagFilter = 'ALL';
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

function closeModalById(modalId) {
    const el = document.getElementById(modalId);
    if (!el) return;
    el.classList.add('hidden');
    if (modalId === 'detail-modal') {
        activeDetailItem = null;
    }
}

// --- MODULAR HTML PARTIAL LOADER ---
async function loadHtmlPartials() {
    const container = document.getElementById('modals-root');
    if (!container || document.getElementById('users-modal')) return;
    const partials = ['/static/modals-account.html?v=6.2', '/static/modals-vault.html?v=6.2'];
    for (const url of partials) {
        try {
            const res = await fetch(url, { cache: 'no-cache' });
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

function applySidebarState() {
    const sidebar = document.getElementById('app-sidebar');
    const backdrop = document.getElementById('sidebar-backdrop');
    const labels = document.querySelectorAll('.sidebar-label');
    const tooltips = document.querySelectorAll('.sidebar-tooltip');
    const buttons = document.querySelectorAll('.sidebar-btn, .type-nav-btn');

    if (!sidebar) return;

    if (isSidebarExpanded) {
        sidebar.classList.remove('-translate-x-full', 'md:w-16');
        sidebar.classList.add('translate-x-0', 'w-64', 'md:w-64');
        if (backdrop) backdrop.classList.remove('hidden');

        labels.forEach(el => el.classList.remove('hidden'));
        tooltips.forEach(el => el.classList.add('!hidden'));
        buttons.forEach(btn => {
            btn.classList.remove('justify-center', 'md:justify-center');
            btn.classList.add('justify-start', 'px-3');
        });
    } else {
        sidebar.classList.add('-translate-x-full', 'md:w-16');
        sidebar.classList.remove('translate-x-0', 'md:w-64');
        if (backdrop) backdrop.classList.add('hidden');

        labels.forEach(el => el.classList.add('hidden'));
        tooltips.forEach(el => el.classList.remove('!hidden'));
        buttons.forEach(btn => {
            btn.classList.add('justify-center', 'md:justify-center');
            btn.classList.remove('justify-start', 'px-3');
        });
    }
}

// --- CSRF-PROTECTED API FETCH CLIENT ---
function getSessionToken() {
    return '';
}

function setSessionToken(token) {
    // No-op in HttpOnly cookie architecture
}

async function apiFetch(url, options = {}) {
    if (url === '/api/reminders/action' && options.body) {
        try {
            const parsed = JSON.parse(options.body);
            if (parsed.action === 'dismiss') {
                parsed.action = 'dismissed';
                options.body = JSON.stringify(parsed);
            }
        } catch (e) {}
    }
    const headers = {
        'X-Requested-With': 'MediaVault',
        ...(currentUser && currentUser.csrf_token ? { 'X-CSRF-Token': currentUser.csrf_token } : {}),
        ...(options.headers || {})
    };
    return fetch(url, { ...options, headers, credentials: 'same-origin' });
}

function isReadOnlyVault() {
    return usePythonSQLite && currentVaultOwner !== 'me' && currentUser && currentVaultOwner !== currentUser.id;
}

// --- DARK / LIGHT THEME & GUEST PRESENTATION MODE ---
function initTheme() {
    const savedTheme = localStorage.getItem('mediavault_theme') || 'dark';
    if (savedTheme === 'light') document.documentElement.classList.remove('dark');
    else document.documentElement.classList.add('dark');
    updateThemeIcon();
}

function toggleTheme() {
    const isDark = document.documentElement.classList.toggle('dark');
    localStorage.setItem('mediavault_theme', isDark ? 'dark' : 'light');
    updateThemeIcon();
    showToast(`Switched to ${isDark ? 'Dark' : 'Light'} Mode`, 'info');
}

function updateThemeIcon() {
    const icon = document.getElementById('theme-icon');
    if (!icon) return;
    const isDark = document.documentElement.classList.contains('dark');
    icon.setAttribute('data-lucide', isDark ? 'sun' : 'moon');
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function toggleGuestMode() {
    isGuestMode = !isGuestMode;
    const btn = document.getElementById('guest-mode-btn');
    if (btn) {
        btn.className = isGuestMode
            ? 'px-2.5 py-2 bg-emerald-600 !text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow'
            : 'px-2.5 py-2 bg-slate-950 hover:bg-slate-800 border border-slate-800 rounded-xl text-slate-300 text-xs font-semibold flex items-center gap-1.5';
    }
    if (typeof renderApp === 'function') renderApp();
    showToast(isGuestMode ? '👁️ Guest Mode ON (Personal notes & scores hidden)' : '👁️ Guest Mode OFF', 'info');
}

// --- HTML, JS & URL SANITIZERS ---
// function escapeHtml(str) {
//     if (!str) return '';
//     return String(str)
//         .replace(/&/g, '&')
//         .replace(/</g, '<')
//         .replace(/>/g, '>')
//         .replace(/"/g, '"')
//         .replace(/'/g, ''');
// }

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
    if (!usePythonSQLite || isReadOnlyVault()) return;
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

// --- HYBRID STORAGE ENGINE (SQLite Backend + IndexedDB Offline Fallback) ---
function initDB() {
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

async function checkPythonBackend() {
    const badge = document.getElementById('db-mode-badge');
    try {
        localStorage.removeItem('mediavault_session_token');
    } catch (e) {}

    try {
        const res = await apiFetch('/api/status', { cache: 'no-store' });
        if (res.ok) {
            const data = await res.json();
            usePythonSQLite = true;
            if (badge) badge.innerText = 'FastAPI SQLite v6.2';

            if (data.setup_required) {
                if (typeof showLockOverlay === 'function') showLockOverlay('', true);
                return true;
            }
            if (!data.authenticated) {
                if (typeof showLockOverlay === 'function') showLockOverlay();
                return true;
            }
            currentUser = data.user;
            userSettingsCache = data.settings || {};
            sharedUsersCache = data.shared_users || [];
            serverOAuthConfigCache = data.server_oauth_config || {};
            if (typeof appSystemNotifications !== 'undefined') {
                appSystemNotifications = data.notifications || [];
            }
            if (typeof hideLockOverlay === 'function') hideLockOverlay();
            if (typeof updateUserUIHeader === 'function') updateUserUIHeader();
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            return true;
        }
    } catch (e) {
        usePythonSQLite = false;
    }
    if (badge) badge.innerText = 'IndexedDB Mode';
    return false;
}

async function getAllItemsFromDB() {
    if (usePythonSQLite) {
        if (!currentUser) return [];
        const ownerParam = currentVaultOwner === 'me' ? currentUser.id : currentVaultOwner;
        const res = await apiFetch(
            `/api/items?owner_id=${encodeURIComponent(ownerParam)}&include_archived=true&include_trashed=true`,
            { cache: 'no-store' }
        );
        if (res.status === 401) {
            if (typeof showLockOverlay === 'function') showLockOverlay();
            return [];
        }
        return res.ok ? (await res.json() || []) : [];
    }
    return new Promise((resolve) => {
        if (!db) return resolve([]);
        const req = db.transaction('media', 'readonly').objectStore('media').getAll();
        req.onsuccess = () => resolve(req.result || []);
        req.onerror = () => resolve([]);
    });
}

async function saveItemToDB(item) {
    if (isReadOnlyVault()) return item;
    if (usePythonSQLite) {
        await apiFetch('/api/items', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(item)
        });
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
        const res = await apiFetch(
            `/api/items/${encodeURIComponent(id)}?permanent=${permanent ? 'true' : 'false'}`,
            { method: 'DELETE' }
        );
        if (res.ok) {
            const d = await res.json();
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
}

async function syncToSQLite() {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    await loadItems();
    if (typeof renderApp === 'function') renderApp();
    showToast('Refreshed Vault from SQLite DB!', 'success');
}