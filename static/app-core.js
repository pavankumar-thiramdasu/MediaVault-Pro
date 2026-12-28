// ============================================================================
// MediaVault Pro v6.1 — Core UI, Cookie Sessions, CSRF & First-Run Setup (app-core.js)
// ============================================================================
// [DEV NOTE - Security & Privacy Upgrades in v6.1]:
// - Session tokens are never stored in localStorage (HttpOnly cookie sessions).
// - All API requests automatically attach the X-CSRF-Token header against CSRF.
// - External api.qrserver.com fallback removed; QR codes render 100% locally.
// - Built-in sanitizeExternalUrl() blocks javascript:/data: URIs across all views.
// - Declarative event delegation binds index.html controls without inline JS.
// ============================================================================

let isSidebarExpanded = false;

// --- MODULAR HTML PARTIAL LOADER (SPLITS INDEX.HTML INTO 3 CLEAN FILES) ---
async function loadHtmlPartials() {
    const container = document.getElementById('modals-root');
    if (!container || document.getElementById('users-modal')) return;
    const partials = ['/static/modals-account.html', '/static/modals-vault.html'];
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

function getStatusesForType(type) {
    return (type === 'manga' || type === 'novel') ? READING_STATUSES : WATCH_STATUSES;
}

function getShortUnitLabel(item) {
    const u = (item.progress_unit || '').toLowerCase();
    if (PROGRESS_UNIT_LABELS[u]) return PROGRESS_UNIT_LABELS[u];
    return (item.type === 'manga' || item.type === 'novel') ? 'ch' : 'eps';
}

// Application State
let currentType = 'anime';
let currentViewMode = 'grid';
let currentGroupBy = 'status'; // 'status' | 'season' | 'franchise' | 'genre' | 'none'
let currentSortBy = 'default'; // 'default' | 'season_desc' | 'season_asc' | 'score_desc' | 'progress_desc' | 'updated_desc' | 'title_asc'
let currentStatusFilter = 'ALL'; // Also supports '__ARCHIVED__' and '__TRASH__'
let currentTagFilter = 'ALL';
let selectedGenres = new Set();
let genreMatchMode = 'ALL'; // 'ALL' (AND) or 'ANY' (OR)
let searchQuery = '';
let searchDebounceTimer = null;
const progressSaveTimers = {};
const autoSyncTimers = {};
let mediaItems = [];
let db = null;
let usePythonSQLite = false;
let activeDetailItem = null;
let activeNotifTab = 'all';

// Guest / Presentation Mode & Multi-Select Bulk State
let isGuestMode = false;
let isBulkSelectMode = false;
let selectedBulkIds = new Set();

// Multi-User & Auth State
let currentUser = null;
let currentVaultOwner = 'me';
let sharedUsersCache = [];
let userSettingsCache = {};
let serverOAuthConfigCache = {};

function getSessionToken() {
    // Transitional helper; cookie 'mv_session' is sent automatically by the browser.
    return '';
}

function setSessionToken(token) {
    // No-op in v6.1 HttpOnly cookie architecture.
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

// --- DARK / LIGHT THEME & GUEST PRESENTATION MODE (👁️) ---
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
    renderApp();
    showToast(isGuestMode ? '👁️ Guest Mode ON (Personal notes & scores hidden)' : '👁️ Guest Mode OFF', 'info');
}

// --- HTML, JS & URL SANITIZATION HELPERS ---
function escapeHtml(str) {
    if (!str) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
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
        if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
            return parsed.href;
        }
    } catch (e) {}
    return fallback;
}

function formatNotesWithSpoilers(rawText) {
    if (!rawText) return '';
    const safe = escapeHtml(rawText);
    return safe.replace(
        /\|\|(.+?)\|\|/g,
        `<span data-spoiler-toggle="true" class="blur-sm bg-slate-800 px-1.5 py-0.5 rounded cursor-pointer select-none transition-all" title="Click to reveal spoiler">$1</span>`
    );
}

// --- ALWAYS-VISIBLE TOASTS WITH INTERACTIVE "UNDO" BUTTON ---
function showToast(message, type = 'info', undoOption = null) {
    const container = document.getElementById('toast-container');
    if (container) {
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
            renderApp();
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

// --- SEPARATE TOP-BAR NOTIFICATION BADGES & TAB SWITCHER ---
function refreshSeparateBadgeCounts() {
    const remBadge = document.getElementById('reminder-badge-count');
    const sysBadge = document.getElementById('notif-badge-count');
    const remCount = (typeof globalReleaseAlerts !== 'undefined' && Array.isArray(globalReleaseAlerts)) ? globalReleaseAlerts.length : 0;
    const sysCount = (typeof appSystemNotifications !== 'undefined' && Array.isArray(appSystemNotifications)) ? appSystemNotifications.length : 0;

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

function openNotificationsModalView(tabMode = 'all') {
    activeNotifTab = tabMode;
    if (typeof openNotificationsModal === 'function') {
        openNotificationsModal();
    }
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
    if (typeof fetchAppNotificationsAndReminders === 'function') {
        await fetchAppNotificationsAndReminders();
        refreshSeparateBadgeCounts();
    }
}

// --- MULTI-USER AUTHENTICATION, LOCKING & FIRST-RUN SETUP ---
function showLockOverlay(errorText = '', isFirstRunSetup = false) {
    const overlay = document.getElementById('auth-lock-overlay');
    const loginForm = document.getElementById('login-form');
    const setupForm = document.getElementById('first-run-setup-form');
    const titleEl = document.getElementById('auth-overlay-title');
    const subEl = document.getElementById('auth-overlay-subtitle');

    if (isFirstRunSetup) {
        if (titleEl) titleEl.innerText = 'Welcome to MediaVault';
        if (subEl) subEl.innerText = 'Create your initial administrator account (min 9 characters)';
        if (loginForm) loginForm.classList.add('hidden');
        if (setupForm) setupForm.classList.remove('hidden');
    } else {
        if (titleEl) titleEl.innerText = 'MediaVault Locked';
        if (subEl) subEl.innerText = 'Sign in to unlock your personal vault & 1-Click OAuth sync';
        if (setupForm) setupForm.classList.add('hidden');
        if (loginForm) loginForm.classList.remove('hidden');
    }

    const errEl = document.getElementById(isFirstRunSetup ? 'setup-error-msg' : 'login-error-msg');
    if (errEl) {
        if (errorText) {
            errEl.innerText = errorText;
            errEl.classList.remove('hidden');
        } else {
            errEl.classList.add('hidden');
        }
    }
    if (overlay) overlay.classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function hideLockOverlay() {
    const overlay = document.getElementById('auth-lock-overlay');
    if (overlay) overlay.classList.add('hidden');
}

async function handleLoginSubmit(e) {
    e.preventDefault();
    const username = document.getElementById('login-username').value.trim();
    const password = document.getElementById('login-password').value;
    const errEl = document.getElementById('login-error-msg');
    errEl.classList.add('hidden');

    try {
        const res = await apiFetch('/api/auth/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username, password })
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            errEl.innerText = data.error || 'Login failed';
            errEl.classList.remove('hidden');
            return;
        }
        currentUser = data.user;
        userSettingsCache = data.settings || {};
        sharedUsersCache = data.shared_users || [];
        serverOAuthConfigCache = data.server_oauth_config || {};
        if (typeof appSystemNotifications !== 'undefined') {
            appSystemNotifications = data.notifications || [];
        }
        currentVaultOwner = 'me';
        document.getElementById('login-password').value = '';
        hideLockOverlay();
        updateUserUIHeader();
        await loadItems();
        renderApp();
        if (typeof refreshOAuthStatusBadges === 'function') refreshOAuthStatusBadges();
        await fetchCalendarAndNotifications();
        showToast(`Unlocked ${currentUser.username}'s Vault!`, 'success');
    } catch (err) {
        errEl.innerText = 'Network error connecting to server';
        errEl.classList.remove('hidden');
    }
}

async function handleFirstRunSetupSubmit(e) {
    e.preventDefault();
    const username = document.getElementById('setup-username').value.trim();
    const password = document.getElementById('setup-password').value;
    const confirmPw = document.getElementById('setup-password-confirm').value;
    const errEl = document.getElementById('setup-error-msg');
    errEl.classList.add('hidden');

    if (password !== confirmPw) {
        errEl.innerText = 'Passwords do not match.';
        errEl.classList.remove('hidden');
        return;
    }
    if (password.length < 9) {
        errEl.innerText = 'Password must be at least 9 characters long.';
        errEl.classList.remove('hidden');
        return;
    }

    try {
        const res = await apiFetch('/api/auth/setup', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username, password })
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            errEl.innerText = data.error || 'Setup failed';
            errEl.classList.remove('hidden');
            return;
        }
        currentUser = data.user;
        userSettingsCache = data.settings || {};
        sharedUsersCache = data.shared_users || [];
        serverOAuthConfigCache = data.server_oauth_config || {};
        currentVaultOwner = 'me';
        hideLockOverlay();
        updateUserUIHeader();
        await loadItems();
        renderApp();
        showToast(`🎉 Initial Administrator Account Created! Welcome, ${currentUser.username}.`, 'success');
    } catch (err) {
        errEl.innerText = 'Network error connecting to server';
        errEl.classList.remove('hidden');
    }
}

async function lockVaultSession() {
    if (usePythonSQLite) {
        try { await apiFetch('/api/auth/logout', { method: 'POST' }); } catch (e) {}
    }
    currentUser = null;
    userSettingsCache = {};
    mediaItems = [];
    if (typeof appSystemNotifications !== 'undefined') appSystemNotifications = [];
    if (typeof globalReleaseAlerts !== 'undefined') globalReleaseAlerts = [];
    refreshSeparateBadgeCounts();
    closeUsersModal();
    closeSidebarOnMobile();
    renderApp();
    showLockOverlay();
    showToast('Signed out of vault', 'info');
}

async function logoutAllDevices() {
    if (!confirm('Sign out of all active sessions across every browser and device?')) return;
    try {
        const res = await apiFetch('/api/auth/logout-all', { method: 'POST' });
        if (res.ok) {
            currentUser = null;
            mediaItems = [];
            closeUsersModal();
            renderApp();
            showLockOverlay();
            showToast('Signed out of all devices successfully.', 'success');
        }
    } catch (e) {
        showToast('Failed to revoke sessions', 'error');
    }
}

function updateUserUIHeader() {
    const isAdmin = currentUser && currentUser.role === 'admin';
    const sub = document.getElementById('sidebar-user-subtitle');
    if (sub && currentUser) {
        sub.innerText = isAdmin ? `${currentUser.username} (Admin)` : `${currentUser.username}'s Vault`;
    }

    const usersBtnLabel = document.getElementById('sidebar-users-btn-label');
    const usersBtnTooltip = document.getElementById('sidebar-users-btn-tooltip');
    const usersModalHeading = document.getElementById('users-modal-heading');
    const labelText = isAdmin ? 'Account, Sharing & Admin' : 'Account & List Sharing';
    if (usersBtnLabel) usersBtnLabel.innerText = labelText;
    if (usersBtnTooltip) usersBtnTooltip.innerText = labelText;
    if (usersModalHeading) usersModalHeading.innerText = labelText;

    const sel = document.getElementById('vault-owner-select');
    if (sel && currentUser) {
        const prevVal = currentVaultOwner;
        sel.innerHTML = `<option value="me">My Vault (${escapeHtml(currentUser.username)})</option>` +
            sharedUsersCache.map(u => `<option value="${escapeHtml(u.id)}">Shared: ${escapeHtml(u.username)} (${u.item_count || 0} shared)</option>`).join('');
        sel.value = (prevVal === 'me' || sharedUsersCache.some(u => u.id === prevVal)) ? prevVal : 'me';
    }
    const banner = document.getElementById('shared-vault-banner');
    const bannerTxt = document.getElementById('shared-vault-banner-text');
    if (banner) {
        if (isReadOnlyVault()) {
            const ownerObj = sharedUsersCache.find(u => u.id === currentVaultOwner);
            bannerTxt.innerText = `Viewing ${ownerObj ? ownerObj.username : 'User'}'s Shared List (Read-Only)`;
            banner.classList.remove('hidden');
        } else {
            banner.classList.add('hidden');
        }
    }
}

async function switchVaultOwner(ownerId) {
    currentVaultOwner = ownerId || 'me';
    updateUserUIHeader();
    await loadItems();
    renderApp();
}

// --- WEEKLY RELEASE CALENDAR MODAL ---
function openCalendarModal() {
    const box = document.getElementById('calendar-days-container');
    const modal = document.getElementById('calendar-modal');
    if (modal) modal.classList.remove('hidden');
    if (!box) return;

    const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Upcoming / TBA"];
    box.innerHTML = days.map(d => {
        const list = (typeof globalCalendarData !== 'undefined' && globalCalendarData[d]) ? globalCalendarData[d] : [];
        return `
            <div class="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-3">
                <div class="flex items-center justify-between border-b border-slate-800 pb-2">
                    <h4 class="text-xs font-bold uppercase tracking-wider text-indigo-400">${escapeHtml(d)}</h4>
                    <span class="px-2 py-0.5 text-[10px] bg-slate-900 text-slate-400 rounded-full">${list.length}</span>
                </div>
                <div class="space-y-2">
                    ${list.length === 0 ? `<p class="text-[11px] text-slate-500 italic">No releases scheduled</p>` : list.map(i => {
                        const safeCalThumb = escapeHtml(sanitizeExternalUrl(i.thumbnail, 'https://placehold.co/100x150'));
                        return `
                        <div data-calendar-item-id="${escapeHtml(i.id)}" onclick="closeCalendarModal(); openDetailModal('${escapeJsString(i.id)}')" class="bg-slate-900 hover:border-indigo-500 border border-slate-800 p-2.5 rounded-lg flex items-center gap-2.5 cursor-pointer transition-all">
                            <img src="${safeCalThumb}" class="w-9 h-12 object-cover rounded shrink-0">
                            <div class="min-w-0 flex-1">
                                <p class="text-xs font-bold text-white truncate">${escapeHtml(i.title)}</p>
                                <p class="text-[10px] text-slate-400">Ep ${i.nextEp} • ${escapeHtml(i.status)}</p>
                            </div>
                        </div>
                    `}).join('')}
                </div>
            </div>
        `;
    }).join('');
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function closeCalendarModal() {
    const modal = document.getElementById('calendar-modal');
    if (modal) modal.classList.add('hidden');
}

// --- PICK FOR ME / SPIN THE WHEEL ---
function spinTheWheel() {
    const eligible = mediaItems.filter(i => i.type === currentType && !i.is_archived && !i.is_trashed && ['Plan to Watch', 'Plan to Read', 'Watching', 'Reading', 'To Review'].includes(i.status));
    if (eligible.length === 0) {
        showToast('No unwatched/unread items found in this category!', 'error');
        return;
    }
    const pick = eligible[Math.floor(Math.random() * eligible.length)];
    openDetailModal(pick.id);
    showToast(`🎲 Picked for you: "${pick.title}"!`, 'success');
}

// --- CAPTURE INBOX ("TO REVIEW") QUICK ADD ---
async function quickCaptureToInbox() {
    if (isReadOnlyVault()) return;
    const rawTitle = prompt('📥 Quick Capture to Inbox ("To Review"):\nEnter Title to save for later:');
    if (!rawTitle || !rawTitle.trim()) return;
    const rawNote = prompt('Optional: Where did this recommendation come from? (e.g. Friend, YouTube, URL, Note):') || '';
    const item = {
        id: `inbox-${Date.now()}`,
        type: currentType,
        title: rawTitle.trim(),
        status: 'To Review',
        progress: 0,
        total: 0,
        score: 0,
        notes: rawNote.trim(),
        source_credit: rawNote.trim(),
        is_shared: false
    };
    await saveItemToDB(item);
    await loadItems();
    renderStatusTabs();
    renderApp();
    showToast(`📥 Captured "${item.title}" to your "To Review" Inbox!`, 'success');
}

// --- SELECTIVE LIST SHARING & LIBRARY CONSISTENCY CHECKER ---
function updateSharedCounterLabel() {
    const counterEl = document.getElementById('shared-items-counter');
    if (!counterEl) return;
    const activeList = mediaItems.filter(i => !i.is_trashed);
    if (isReadOnlyVault()) {
        counterEl.innerText = `${activeList.length} shared`;
        return;
    }
    const sharedCount = activeList.filter(i => i.is_shared).length;
    counterEl.innerText = `${sharedCount} / ${activeList.length}`;
}

async function toggleItemShare(id) {
    if (isReadOnlyVault()) return;
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    item.is_shared = !item.is_shared;

    if (usePythonSQLite) {
        await apiFetch('/api/items/share', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mode: 'single', item_id: id, is_shared: item.is_shared })
        });
    } else {
        await saveItemToDB(item);
    }
    updateSharedCounterLabel();
    renderApp();
    if (activeDetailItem && activeDetailItem.id === id) refreshDetailShareBadge(item);
    showToast(item.is_shared ? `"${item.title}" added to Shared List` : `"${item.title}" set to Private`, 'info');
}

async function bulkShareItems(mode, statusFilter = null) {
    if (isReadOnlyVault()) {
        showToast('Switch back to My Vault first!', 'error');
        return;
    }
    try {
        const res = await apiFetch('/api/items/share', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ mode, status: statusFilter })
        });
        if (res.ok) {
            await loadItems();
            renderApp();
            await refreshUsersModalData();
            showToast('Updated shared titles!', 'success');
        }
    } catch (e) {
        showToast('Failed to update shared items', 'error');
    }
}

async function runVaultDeduplication() {
    if (isReadOnlyVault()) return;
    try {
        const res = await apiFetch('/api/vault/consistency', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ auto_repair: true })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            renderApp();
            await fetchCalendarAndNotifications();
            const msg = `Consistency Check: ${data.merged_duplicates || 0} duplicates merged, ${data.repaired_types || 0} types fixed, ${data.fixed_progress || 0} progress fixed.`;
            showToast(msg, 'success', data.snapshot_id || null);
        }
    } catch (e) {
        showToast('Consistency check failed', 'error');
    }
}

// --- ATOMIC MULTI-SELECT BULK EDIT MODE ---
function toggleBulkSelectMode() {
    if (isReadOnlyVault()) return;
    isBulkSelectMode = !isBulkSelectMode;
    selectedBulkIds.clear();
    updateBulkActionBar();
    renderApp();
}

function toggleBulkItemSelection(id) {
    if (selectedBulkIds.has(id)) selectedBulkIds.delete(id);
    else selectedBulkIds.add(id);
    updateBulkActionBar();
    renderApp();
}

function selectAllFilteredForBulk() {
    getFilteredAndSortedItems().forEach(i => selectedBulkIds.add(i.id));
    updateBulkActionBar();
    renderApp();
}

function updateBulkActionBar() {
    const bar = document.getElementById('bulk-action-bar');
    const cnt = document.getElementById('bulk-selected-count');
    const toggleBtn = document.getElementById('bulk-mode-toggle-btn');
    if (toggleBtn) {
        toggleBtn.className = isBulkSelectMode
            ? 'px-2.5 py-2 bg-amber-600 !text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow'
            : 'px-2.5 py-2 bg-slate-950 hover:bg-slate-800 border border-slate-800 rounded-xl text-slate-300 text-xs font-semibold flex items-center gap-1.5';
    }
    if (!bar) return;
    if (isBulkSelectMode) {
        bar.classList.remove('hidden');
        if (cnt) cnt.innerText = `${selectedBulkIds.size} selected`;
    } else {
        bar.classList.add('hidden');
    }
}

async function executeBulkAction(updatesObj, label = 'Bulk update') {
    if (selectedBulkIds.size === 0) {
        showToast('Select at least 1 card first!', 'error');
        return;
    }
    const ids = Array.from(selectedBulkIds);
    try {
        const res = await apiFetch('/api/items/bulk', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ item_ids: ids, updates: updatesObj })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            selectedBulkIds.clear();
            isBulkSelectMode = false;
            updateBulkActionBar();
            await loadItems();
            renderApp();
            showToast(`${label} applied to ${data.updated_count} item(s)!`, 'success', data.snapshot_id || null);
        }
    } catch (e) {
        showToast('Bulk update failed', 'error');
    }
}

// --- ACCOUNT, SHARING, VERIFIED BACKUPS & ADMIN MODAL ---
async function openUsersModal() {
    if (!usePythonSQLite) {
        showToast('Run python app.py to use Multi-User & List Sharing!', 'error');
        return;
    }
    const m = document.getElementById('users-modal');
    if (m) m.classList.remove('hidden');
    await refreshUsersModalData();
}

function closeUsersModal() {
    const m = document.getElementById('users-modal');
    if (m) m.classList.add('hidden');
}

async function clearAdminErrorLogs() {
    const res = await apiFetch('/api/admin/error-logs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'clear' })
    });
    if (res.ok) {
        await refreshUsersModalData();
        showToast('Cleared redacted error logs!', 'success');
    }
}

async function restoreAdminBackupSnapshot(filename) {
    if (!confirm(`Restore database snapshot "${filename}"?\n(A pre-restore safety backup of your current vault will be saved automatically first.)`)) return;
    const res = await apiFetch('/api/admin/restore-backup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        renderApp();
        await refreshUsersModalData();
        showToast(data.message, 'success');
    } else {
        showToast(data.message || 'Restore failed', 'error');
    }
}

async function downloadAdminBackupSnapshot(filename, decryptForDownload = false) {
    try {
        let query = `/api/admin/download-backup?file=${encodeURIComponent(filename)}`;
        let outName = filename;
        if (decryptForDownload) {
            if (!confirm(`Download a DECRYPTED plaintext SQLite (.db) copy of "${filename}"?\n\nClick Cancel to keep backups encrypted at rest.`)) {
                return;
            }
            query += '&decrypt=true&confirm_plaintext=true';
            if (outName.endsWith('.enc')) {
                outName = outName.slice(0, -4);
            }
        }
        const res = await apiFetch(query);
        if (!res.ok) {
            let errMsg = 'Failed to download backup file';
            try {
                const errData = await res.json();
                if (errData && errData.error) errMsg = errData.error;
            } catch (_) {}
            showToast(errMsg, 'error');
            return;
        }
        const blob = await res.blob();
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = outName;
        a.click();
        showToast(`Downloaded ${outName}`, 'success');
    } catch (e) {
        showToast('Download error', 'error');
    }
}

async function refreshUsersModalData() {
    try {
        const res = await apiFetch('/api/users', { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        currentUser = data.me;
        sharedUsersCache = data.shared_users || [];
        updateUserUIHeader();
        updateSharedCounterLabel();

        const isAdmin = currentUser.role === 'admin';
        document.getElementById('profile-username-label').innerText = isAdmin
            ? `${currentUser.username} (ADMIN)`
            : currentUser.username;
        document.getElementById('share-my-list-checkbox').checked = !!currentUser.share_list;
        const unameInput = document.getElementById('self-new-username');
        if (unameInput) unameInput.value = currentUser.username;

        const sharedBox = document.getElementById('shared-users-list');
        if (sharedUsersCache.length === 0) {
            sharedBox.innerHTML = `<p class="text-xs text-slate-500 col-span-2">No other users have enabled vault sharing right now.</p>`;
        } else {
            sharedBox.innerHTML = sharedUsersCache.map(u => `
                <div class="bg-slate-900 p-3 rounded-xl border border-slate-800 flex items-center justify-between gap-2">
                    <div>
                        <p class="text-xs font-bold text-white">${escapeHtml(u.username)}</p>
                        <p class="text-[11px] text-slate-400">${u.item_count || 0} shared title(s)</p>
                    </div>
                    <button type="button" onclick="closeUsersModal(); switchVaultOwner('${escapeJsString(u.id)}');" class="px-3 py-1.5 bg-purple-600 hover:bg-purple-500 !text-white rounded-lg text-xs font-semibold">
                        View Shared List
                    </button>
                </div>
            `).join('');
        }

        const adminSec = document.getElementById('admin-management-section');
        const adminList = document.getElementById('admin-users-list');
        const secLogsBox = document.getElementById('admin-security-logs-list');
        const errLogsBox = document.getElementById('admin-error-logs-list');
        const backupsBox = document.getElementById('admin-verified-backups-list');

        if (isAdmin && data.all_users) {
            adminSec.classList.remove('hidden');
            adminList.innerHTML = data.all_users.map(u => {
                const isSelf = u.id === currentUser.id;
                const lockBadge = u.is_locked
                    ? `<span class="px-2 py-0.5 text-[10px] font-bold uppercase bg-red-500/20 text-red-400 border border-red-500/30 rounded">Locked</span>`
                    : `<span class="px-2 py-0.5 text-[10px] font-bold uppercase bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 rounded">Active</span>`;
                return `
                    <div class="bg-slate-900 p-3 rounded-xl border border-slate-800 flex flex-wrap items-center justify-between gap-2">
                        <div class="flex items-center gap-2.5">
                            ${lockBadge}
                            <div>
                                <p class="text-xs font-bold text-white">${escapeHtml(u.username)} <span class="text-[10px] text-indigo-400 uppercase ml-1">(${escapeHtml(u.role)})</span></p>
                                <p class="text-[10px] text-slate-400">${u.item_count || 0} total (${u.shared_item_count || 0} shared) • ${u.share_list ? 'Sharing Enabled' : 'Private'}</p>
                            </div>
                        </div>
                        <div class="flex flex-wrap items-center gap-1.5">
                            <button type="button" onclick="adminResetUserPassword('${escapeJsString(u.id)}', '${escapeJsString(u.username)}')" class="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg text-[11px] font-medium">Reset Password</button>
                            ${!isSelf ? `
                                <button type="button" onclick="adminToggleUserLock('${escapeJsString(u.id)}', ${!u.is_locked})" class="px-2.5 py-1 ${u.is_locked ? 'bg-emerald-600/20 text-emerald-300' : 'bg-amber-500/20 text-amber-300'} rounded-lg text-[11px] font-semibold">
                                    ${u.is_locked ? 'Unlock' : 'Lock'}
                                </button>
                                <button type="button" onclick="adminDeleteUser('${escapeJsString(u.id)}', '${escapeJsString(u.username)}')" class="px-2.5 py-1 bg-red-500/20 text-red-300 rounded-lg text-[11px] font-semibold">Delete</button>
                            ` : `<span class="text-[10px] text-slate-500 px-2">Current Admin</span>`}
                        </div>
                    </div>
                `;
            }).join('');

            if (backupsBox && data.verified_backups) {
                backupsBox.innerHTML = data.verified_backups.slice(0, 8).map(b => `
                    <div class="bg-slate-900 px-3 py-2 rounded-lg border border-slate-800 text-[11px] flex flex-wrap items-center justify-between gap-2">
                        <div>
                            <span class="font-mono font-bold text-slate-200">${escapeHtml(b.filename)}</span>
                            <span class="ml-2 px-1.5 py-0.2 rounded text-[9px] font-bold ${b.verified ? 'bg-emerald-500/20 text-emerald-400' : 'bg-red-500/20 text-red-400'}">${b.verified ? '✓ PRAGMA OK' : 'INVALID'}</span>
                            <span class="text-slate-500 text-[10px] ml-2">${b.size_kb} KB • ${escapeHtml(b.created_at)}</span>
                        </div>
                        <div class="flex items-center gap-1.5">
                            <button type="button" onclick="downloadAdminBackupSnapshot('${escapeJsString(b.filename)}', false)" class="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-indigo-300 rounded text-[10px] font-semibold">Download .enc</button>
                            ${b.encrypted ? `<button type="button" onclick="downloadAdminBackupSnapshot('${escapeJsString(b.filename)}', true)" class="px-2 py-1 bg-slate-900 hover:bg-slate-800 text-slate-400 border border-slate-700 rounded text-[10px] font-medium" title="Requires explicit confirmation">Decrypt .db</button>` : ''}
                            ${b.verified ? `<button type="button" onclick="restoreAdminBackupSnapshot('${escapeJsString(b.filename)}')" class="px-2 py-1 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border border-amber-500/30 rounded text-[10px] font-semibold">Restore</button>` : ''}
                        </div>
                    </div>
                `).join('') || '<p class="text-xs text-slate-500">No backup snapshots yet.</p>';
            }

            if (secLogsBox && data.security?.logs) {
                secLogsBox.innerHTML = data.security.logs.slice(0, 10).map(l => `
                    <div class="bg-slate-900 px-3 py-2 rounded-lg border border-slate-800 text-[11px] flex items-center justify-between gap-2 font-mono">
                        <div>
                            <span class="text-indigo-400 font-bold">${escapeHtml(l.action)}</span>
                            <span class="text-slate-400 ml-2">(${escapeHtml(l.username || 'System')})</span>
                            <span class="text-slate-500 text-[10px] ml-2">${escapeHtml(l.details || '')}</span>
                        </div>
                        <span class="text-slate-500 text-[10px]">${escapeHtml(l.timestamp.replace('T', ' ').substring(0, 19))}</span>
                    </div>
                `).join('') || '<p class="text-xs text-slate-500">No security logs recorded yet.</p>';
            }

            if (errLogsBox) {
                const errLogs = data.error_logs || [];
                errLogsBox.innerHTML = errLogs.slice(0, 15).map(e => `
                    <div class="bg-slate-900 px-3 py-2 rounded-lg border border-red-900/30 text-[11px] space-y-1 font-mono">
                        <div class="flex items-center justify-between gap-2">
                            <span class="text-rose-400 font-bold">[${escapeHtml(e.source)}] ${escapeHtml(e.message)}</span>
                            <span class="text-slate-500 text-[10px] shrink-0">${escapeHtml((e.timestamp || '').replace('T', ' ').substring(0, 19))}</span>
                        </div>
                        ${e.details ? `<p class="text-[10px] text-slate-400 break-all">${escapeHtml(e.details)}</p>` : ''}
                    </div>
                `).join('') || '<p class="text-xs text-emerald-400/80">✓ Zero application or sync errors logged.</p>';
            }
        } else {
            adminSec.classList.add('hidden');
        }
        if (typeof lucide !== 'undefined') lucide.createIcons();
    } catch (e) {}
}

async function updateMyUserPreferences() {
    const shareList = document.getElementById('share-my-list-checkbox').checked;
    const res = await apiFetch('/api/users/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ share_list: shareList })
    });
    if (res.ok) {
        if (currentUser) currentUser.share_list = shareList;
        showToast(shareList ? 'Sharing enabled!' : 'Vault is now private.', 'success');
    }
}

async function changeOwnUsername() {
    const newUname = document.getElementById('self-new-username').value.trim();
    if (!newUname || newUname.length < 2) {
        showToast('Username must be at least 2 characters', 'error');
        return;
    }
    const res = await apiFetch('/api/users/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ new_username: newUname })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        if (data.user) currentUser = data.user;
        updateUserUIHeader();
        await refreshUsersModalData();
        showToast(`Username updated to "${currentUser.username}"!`, 'success');
    } else {
        showToast(data.error || 'Could not update username', 'error');
    }
}

async function changeOwnPassword() {
    const newPw = document.getElementById('self-new-password').value;
    if (!newPw || newPw.length < 9) {
        showToast('Password must be at least 9 characters long.', 'error');
        return;
    }
    const res = await apiFetch('/api/users/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ new_password: newPw })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        document.getElementById('self-new-password').value = '';
        const noticeBanner = document.getElementById('legacy-password-warning-banner');
        if (noticeBanner) noticeBanner.classList.add('hidden');
        showToast('Password updated securely with Argon2id!', 'success');
    } else {
        showToast(data.error || 'Could not update password', 'error');
    }
}

async function adminCreateUser(e) {
    e.preventDefault();
    const username = document.getElementById('admin-new-username').value.trim();
    const password = document.getElementById('admin-new-password').value;
    const role = document.getElementById('admin-new-role').value;
    if (password.length < 9) {
        showToast('Password must be at least 9 characters long.', 'error');
        return;
    }
    const res = await apiFetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'create', username, password, role })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        document.getElementById('admin-new-username').value = '';
        document.getElementById('admin-new-password').value = '';
        showToast(`Created user "${username}"!`, 'success');
        await refreshUsersModalData();
    } else {
        showToast(data.error || 'Failed to create user', 'error');
    }
}

async function adminToggleUserLock(userId, lockState) {
    const res = await apiFetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'toggle_lock', user_id: userId, is_locked: lockState })
    });
    if (res.ok) await refreshUsersModalData();
}

async function adminResetUserPassword(userId, username) {
    const newPw = prompt(`Enter new Password for '${username}' (min 9 chars):`);
    if (!newPw) return;
    if (newPw.length < 9) {
        showToast('Password must be at least 9 characters long.', 'error');
        return;
    }
    const res = await apiFetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'reset_password', user_id: userId, new_password: newPw })
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) {
        showToast(`Password reset for '${username}'! All their active sessions were revoked.`, 'success');
        await refreshUsersModalData();
    } else {
        showToast(data.error || 'Reset failed', 'error');
    }
}

async function adminDeleteUser(userId, username) {
    if (!confirm(`Delete user '${username}' and all of their vault items permanently?`)) return;
    const res = await apiFetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'delete', user_id: userId })
    });
    if (res.ok) await refreshUsersModalData();
}

async function copySharedItemToMyVault(item) {
    if (!item) return;
    const res = await apiFetch('/api/items/clone', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: [{ ...item, is_shared: false }] })
    });
    if (res.ok) showToast(`Copied "${item.title}" to your Vault!`, 'success');
}

async function copyAllSharedToMyVault() {
    if (!isReadOnlyVault() || mediaItems.length === 0) return;
    const res = await apiFetch('/api/items/clone', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: mediaItems })
    });
    if (res.ok) showToast(`Copied ${mediaItems.length} shared items into your Vault!`, 'success');
}

function copyByIdToMyVault(id) {
    const item = mediaItems.find(i => i.id === id);
    if (item) copySharedItemToMyVault(item);
}

// --- HYBRID STORAGE ENGINE (SQLite + IndexedDB Fallback) ---
function initDB() {
    return new Promise((resolve, reject) => {
        const req = indexedDB.open('MediaVaultProDB_v6', 1);
        req.onupgradeneeded = (e) => {
            const dbInstance = e.target.result;
            if (!dbInstance.objectStoreNames.contains('media')) dbInstance.createObjectStore('media', { keyPath: 'id' });
        };
        req.onsuccess = (e) => { db = e.target.result; resolve(db); };
        req.onerror = (e) => reject(e);
    });
}

async function checkPythonBackend() {
    const badge = document.getElementById('db-mode-badge');
    // Remove obsolete localStorage session token on migration without using it as auth fallback
    try {
        localStorage.removeItem('mediavault_session_token');
    } catch (e) {}

    try {
        const res = await apiFetch('/api/status', { cache: 'no-store' });
        if (res.ok) {
            const data = await res.json();
            usePythonSQLite = true;
            if (badge) badge.innerText = 'SQLite v6.1';

            // Check if first-run setup is required (0 users in database)
            if (data.setup_required) {
                showLockOverlay('', true);
                return true;
            }

            if (!data.authenticated) {
                showLockOverlay();
                return true;
            }
            currentUser = data.user;
            userSettingsCache = data.settings || {};
            sharedUsersCache = data.shared_users || [];
            serverOAuthConfigCache = data.server_oauth_config || {};
            if (typeof appSystemNotifications !== 'undefined') {
                appSystemNotifications = data.notifications || [];
            }
            hideLockOverlay();
            updateUserUIHeader();
            await fetchCalendarAndNotifications();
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
        const res = await apiFetch(`/api/items?owner_id=${encodeURIComponent(ownerParam)}&include_archived=true&include_trashed=true`, { cache: 'no-store' });
        if (res.status === 401) { showLockOverlay(); return []; }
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
        const res = await apiFetch(`/api/items/${encodeURIComponent(id)}?permanent=${permanent ? 'true' : 'false'}`, { method: 'DELETE' });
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
    updateCounts();
    updateSharedCounterLabel();
}

async function syncToSQLite() {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    await loadItems();
    renderApp();
    showToast('Refreshed Vault from SQLite DB!', 'success');
}

// --- 5-CATEGORY LIBRARY SWITCHER, STATUS TABS (WITH INBOX/SNOOZE/TRASH) & FILTERS ---
function switchType(type) {
    currentType = type;
    currentStatusFilter = 'ALL';
    currentTagFilter = 'ALL';
    selectedGenres.clear();
    const activeColors = {
        anime: 'bg-indigo-600 !text-white shadow-md',
        manga: 'bg-purple-600 !text-white shadow-md',
        novel: 'bg-cyan-600 !text-white shadow-md',
        movie: 'bg-rose-600 !text-white shadow-md',
        tv: 'bg-amber-600 !text-white shadow-md',
    };
    const alignClasses = isSidebarExpanded ? 'justify-start px-3' : 'justify-center md:justify-center px-2.5';

    ALL_LIBRARY_TYPES.forEach(t => {
        const btn = document.getElementById(`tab-btn-${t}`);
        if (!btn) return;
        if (t === type) {
            btn.className = `type-nav-btn w-full flex items-center ${alignClasses} gap-3 py-2.5 rounded-xl text-xs font-semibold ${activeColors[t]} transition-all relative group`;
        } else {
            btn.className = `type-nav-btn w-full flex items-center ${alignClasses} gap-3 py-2.5 rounded-xl text-xs font-medium text-slate-400 hover:bg-slate-800 hover:text-white transition-all relative group`;
        }
    });
    renderStatusTabs();
    renderTagFilterPills();
    renderGenreFilterBar();
    renderApp();
}

function renderStatusTabs() {
    const container = document.getElementById('status-tabs-container');
    if (!container) return;
    const typeItems = mediaItems.filter(i => i.type === currentType);
    const archivedCnt = typeItems.filter(i => i.is_archived && !i.is_trashed).length;
    const trashedCnt = typeItems.filter(i => i.is_trashed).length;
    const inboxCnt = typeItems.filter(i => !i.is_archived && !i.is_trashed && i.status === 'To Review').length;

    const statuses = ['ALL', ...getStatusesForType(currentType)];
    let html = statuses.map(s => {
        const isActive = currentStatusFilter === s;
        const activeClass = isActive
            ? 'bg-indigo-600 !text-white font-bold shadow'
            : 'bg-slate-900 text-slate-400 hover:text-white border border-slate-800';
        const label = s === 'ALL' ? 'All Active' : (s === 'To Review' ? `📥 Inbox (${inboxCnt})` : s);
        return `<button type="button" data-status-filter="${escapeHtml(s)}" onclick="setStatusFilter('${escapeJsString(s)}')" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap ${activeClass}">${escapeHtml(label)}</button>`;
    }).join('');

    if (archivedCnt > 0 || currentStatusFilter === '__ARCHIVED__') {
        const isArch = currentStatusFilter === '__ARCHIVED__';
        html += `<button type="button" data-status-filter="__ARCHIVED__" onclick="setStatusFilter('__ARCHIVED__')" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap ${isArch ? 'bg-amber-600 !text-white font-bold shadow' : 'bg-slate-900 text-amber-400/80 border border-slate-800 hover:text-amber-300'}">💤 Snoozed (${archivedCnt})</button>`;
    }
    if (trashedCnt > 0 || currentStatusFilter === '__TRASH__') {
        const isTr = currentStatusFilter === '__TRASH__';
        html += `<button type="button" data-status-filter="__TRASH__" onclick="setStatusFilter('__TRASH__')" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap ${isTr ? 'bg-rose-600 !text-white font-bold shadow' : 'bg-slate-900 text-rose-400/80 border border-slate-800 hover:text-rose-300'}">🗑️ Trash (${trashedCnt})</button>`;
    }
    container.innerHTML = html;
}

function isItemUpNextOrBehind(item) {
    const prog = int(item.progress || 0);
    const tot = int(item.total || 0);
    const nextEp = int(item.next_airing_ep || 0);
    if (!['Watching', 'Reading', 'Caught Up'].includes(item.status)) return false;
    if (nextEp > 1 && prog < (nextEp - 1)) return true;
    if (tot > 0 && prog > 0 && prog < tot && item.status !== 'Caught Up') return true;
    return false;
}

function isItemSuperhero(item) {
    const blob = `${item.title || ''} ${item.altTitles || ''} ${(item.genres || []).join(' ')} ${(item.custom_tags || []).join(' ')} ${item.description || ''}`.toLowerCase();
    return ['superhero', 'marvel', 'dc comics', 'avengers', 'spider-man', 'batman', 'superman', 'justice league', 'x-men', 'deadpool', 'daredevil', 'iron man', 'wolverine', 'guardians of the galaxy', 'invincible', 'the boys'].some(kw => blob.includes(kw));
}

function renderTagFilterPills() {
    const container = document.getElementById('tag-filters-container');
    if (!container) return;
    const baseTags = ['ALL', '▶️ Up Next', '🔥 Airing', '⏳ Almost Done', '🔒 Sync-Locked', '🦸 Superhero', '🍿 Binge', '⭐ Favorite'];
    const extraTags = new Set();
    mediaItems.filter(i => i.type === currentType && !i.is_trashed).forEach(i => {
        (i.custom_tags || []).forEach(t => {
            if (t && !['Binge', 'Favorite', 'Superhero'].includes(t)) extraTags.add(`🏷️ ${t}`);
        });
    });
    const allPills = [...baseTags, ...Array.from(extraTags)];
    container.innerHTML = allPills.map(tag => {
        const isActive = currentTagFilter === tag;
        const cls = isActive ? 'bg-purple-600 !text-white font-bold' : 'bg-slate-900 text-slate-400 border border-slate-800 hover:text-white';
        return `<button type="button" data-tag-filter="${escapeHtml(tag)}" onclick="setTagFilter('${escapeJsString(tag)}')" class="px-2.5 py-1 rounded-lg text-[11px] whitespace-nowrap ${cls}">${escapeHtml(tag)}</button>`;
    }).join('');
}

function getItemGenresAndThemes(item) {
    const set = new Set((item.genres || []).map(g => g.trim()).filter(Boolean));
    (item.custom_tags || []).forEach(t => { if (t) set.add(t.trim()); });
    const textBlob = `${item.title || ''} ${item.altTitles || ''} ${item.description || ''}`.toLowerCase();
    if (textBlob.includes('isekai') || textBlob.includes('another world') || textBlob.includes('reincarnat')) {
        set.add('Isekai');
    }
    if (isItemSuperhero(item)) {
        set.add('Superhero');
    }
    return Array.from(set);
}

function renderGenreFilterBar() {
    const container = document.getElementById('genre-pills-container');
    const summaryEl = document.getElementById('selected-genres-summary');
    const clearBtn = document.getElementById('clear-genres-btn');
    const modeBtn = document.getElementById('genre-match-mode-btn');
    if (!container) return;

    const genreCounts = {};
    mediaItems.filter(i => i.type === currentType && !i.is_trashed && !i.is_archived).forEach(item => {
        getItemGenresAndThemes(item).forEach(g => {
            genreCounts[g] = (genreCounts[g] || 0) + 1;
        });
    });

    const sortedGenres = Object.keys(genreCounts).sort((a, b) => a.localeCompare(b));

    if (summaryEl) {
        if (selectedGenres.size === 0) {
            summaryEl.innerText = 'All Genres (Click multiple genres below to filter)';
            summaryEl.className = 'text-[11px] text-slate-400 font-medium';
        } else {
            const joiner = genreMatchMode === 'ALL' ? ' + ' : ' OR ';
            summaryEl.innerText = Array.from(selectedGenres).join(joiner);
            summaryEl.className = 'text-[11px] text-emerald-400 font-bold';
        }
    }
    if (clearBtn) clearBtn.classList.toggle('hidden', selectedGenres.size === 0);
    if (modeBtn) {
        modeBtn.innerText = genreMatchMode === 'ALL' ? 'Mode: Match ALL (AND)' : 'Mode: Match ANY (OR)';
        modeBtn.className = genreMatchMode === 'ALL'
            ? 'px-2.5 py-1 bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-300 border border-indigo-500/40 rounded-lg text-[10px] font-semibold transition-all'
            : 'px-2.5 py-1 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border border-amber-500/40 rounded-lg text-[10px] font-semibold transition-all';
    }

    if (sortedGenres.length === 0) {
        container.innerHTML = `<span class="text-[11px] text-slate-500 italic">No genres available in this category yet.</span>`;
        return;
    }

    container.innerHTML = sortedGenres.map(g => {
        const isSelected = selectedGenres.has(g);
        const cnt = genreCounts[g];
        const cls = isSelected
            ? 'bg-emerald-600 !text-white font-bold border border-emerald-400 shadow-sm'
            : 'bg-slate-950 text-slate-300 hover:text-white hover:border-slate-700 border border-slate-800';
        return `
            <button type="button" data-genre-filter="${escapeHtml(g)}" onclick="toggleGenreSelection('${escapeJsString(g)}')" class="px-2.5 py-1 rounded-lg text-[11px] whitespace-nowrap flex items-center gap-1 transition-all ${cls}">
                ${isSelected ? '<span>✓</span>' : ''}
                <span>${escapeHtml(g)}</span>
                <span class="text-[9px] opacity-75">(${cnt})</span>
            </button>
        `;
    }).join('');
}

function toggleGenreSelection(genre) {
    if (selectedGenres.has(genre)) selectedGenres.delete(genre);
    else selectedGenres.add(genre);
    renderGenreFilterBar();
    renderApp();
}

function clearGenreFilters() {
    selectedGenres.clear();
    renderGenreFilterBar();
    renderApp();
}

function toggleGenreMatchMode() {
    genreMatchMode = genreMatchMode === 'ALL' ? 'ANY' : 'ALL';
    renderGenreFilterBar();
    renderApp();
}

function setStatusFilter(s) { currentStatusFilter = s; renderStatusTabs(); renderApp(); }
function setTagFilter(t) { currentTagFilter = t; renderTagFilterPills(); renderApp(); }
function changeGroupBy(val) { currentGroupBy = val; renderApp(); }
function changeSortBy(val) { currentSortBy = val; renderApp(); }
function setViewMode(mode) { currentViewMode = mode; renderApp(); }

function handleSearch(val) {
    clearTimeout(searchDebounceTimer);
    const clearBtn = document.getElementById('search-clear-btn');
    if (clearBtn) clearBtn.classList.toggle('hidden', !val);
    searchDebounceTimer = setTimeout(() => { searchQuery = val.trim().toLowerCase(); renderApp(); }, 150);
}

function clearSearchInput() {
    const sIn = document.getElementById('search-input');
    if (sIn) {
        sIn.value = '';
        handleSearch('');
    }
}

function updateCounts() {
    ALL_LIBRARY_TYPES.forEach(t => {
        const el = document.getElementById(`badge-${t}-count`);
        if (el) el.innerText = mediaItems.filter(i => i.type === t && !i.is_trashed && !i.is_archived).length;
    });
    renderStatusTabs();
    renderGenreFilterBar();
    renderTagFilterPills();
}

function int(v) { return parseInt(v) || 0; }

// --- SEASONAL SORT WEIGHT HELPER (WINTER -> SPRING -> SUMMER -> FALL) ---
function getSeasonSortScore(item) {
    const yr = int(item.season_year || 0);
    if (!yr) return 0;
    const sMap = { WINTER: 1, SPRING: 2, SUMMER: 3, FALL: 4 };
    const sWeight = sMap[(item.release_season || '').toUpperCase()] || 0;
    return (yr * 10) + sWeight;
}

function formatSeasonBadge(item) {
    const yr = int(item.season_year || 0);
    const s = (item.release_season || '').toUpperCase();
    if (s && yr) return `${s[0] + s.slice(1).toLowerCase()} ${yr}`;
    if (yr) return `${yr}`;
    return '';
}

function getFilteredAndSortedItems() {
    const filtered = mediaItems.filter(i => {
        if (i.type !== currentType) return false;

        if (currentStatusFilter === '__TRASH__') {
            if (!i.is_trashed) return false;
        } else if (currentStatusFilter === '__ARCHIVED__') {
            if (i.is_trashed || !i.is_archived) return false;
        } else {
            if (i.is_trashed || i.is_archived) return false;
            if (currentStatusFilter !== 'ALL' && i.status !== currentStatusFilter) return false;
        }

        if (currentTagFilter !== 'ALL') {
            const tags = i.custom_tags || [];
            const prog = int(i.progress || 0);
            const tot = int(i.total || 0);
            if (currentTagFilter === '▶️ Up Next' && !isItemUpNextOrBehind(i)) return false;
            else if (currentTagFilter === '🔥 Airing' && i.release_status !== 'RELEASING') return false;
            else if (currentTagFilter === '⏳ Almost Done' && !(tot > 0 && prog >= tot - 2 && prog < tot)) return false;
            else if (currentTagFilter === '🔒 Sync-Locked' && !(i.sync_locked || i.local_only)) return false;
            else if (currentTagFilter === '🦸 Superhero' && !isItemSuperhero(i)) return false;
            else if (currentTagFilter === '🍿 Binge' && !tags.includes('Binge')) return false;
            else if (currentTagFilter === '⭐ Favorite' && !tags.includes('Favorite')) return false;
            else if (currentTagFilter.startsWith('🏷️ ')) {
                const rawTag = currentTagFilter.replace('🏷️ ', '');
                if (!tags.includes(rawTag)) return false;
            }
        }

        if (selectedGenres.size > 0) {
            const itemGenresLower = getItemGenresAndThemes(i).map(g => g.toLowerCase());
            const selArr = Array.from(selectedGenres).map(g => g.toLowerCase());
            if (genreMatchMode === 'ALL') {
                if (!selArr.every(sg => itemGenresLower.includes(sg))) return false;
            } else {
                if (!selArr.some(sg => itemGenresLower.includes(sg))) return false;
            }
        }

        if (searchQuery) {
            const matchTitle = i.title?.toLowerCase().includes(searchQuery);
            const matchAlt = i.altTitles?.toLowerCase().includes(searchQuery);
            const matchNotes = i.notes?.toLowerCase().includes(searchQuery);
            const matchAdapt = i.adaptation_note?.toLowerCase().includes(searchQuery);
            const matchGenre = getItemGenresAndThemes(i).some(g => g.toLowerCase().includes(searchQuery));
            if (!matchTitle && !matchAlt && !matchNotes && !matchAdapt && !matchGenre) return false;
        }
        return true;
    });

    if (currentSortBy === 'season_desc') {
        filtered.sort((a, b) => getSeasonSortScore(b) - getSeasonSortScore(a) || (a.title || '').localeCompare(b.title || ''));
    } else if (currentSortBy === 'season_asc') {
        filtered.sort((a, b) => (getSeasonSortScore(a) || 999999) - (getSeasonSortScore(b) || 999999) || (a.title || '').localeCompare(b.title || ''));
    } else if (currentSortBy === 'score_desc') {
        filtered.sort((a, b) => int(b.score) - int(a.score) || (a.title || '').localeCompare(b.title || ''));
    } else if (currentSortBy === 'progress_desc') {
        filtered.sort((a, b) => int(b.progress) - int(a.progress));
    } else if (currentSortBy === 'updated_desc') {
        filtered.sort((a, b) => String(b.last_consumed_at || b.updated_at || '').localeCompare(String(a.last_consumed_at || a.updated_at || '')));
    } else if (currentSortBy === 'title_asc') {
        filtered.sort((a, b) => (a.title || '').localeCompare(b.title || ''));
    }

    return filtered;
}

function getFilteredItems() {
    return getFilteredAndSortedItems();
}

function extractFranchiseName(title) {
    if (!title) return 'Other';
    let base = String(title)
        .replace(/\s*[:\-–—]\s*(Season|Part|Cour|Arc|Chapter|Movie|OVA|Special|The Final|Final Season|2nd|3rd|4th|5th).*$/i, '')
        .replace(/\s+\b(Season\s*\d+|Part\s*\d+|\d+(?:st|nd|rd|th)\s+Season|II|III|IV)\b.*$/i, '')
        .replace(/\s*\((?:TV|OVA|Movie|\d{4})\)\s*$/i, '')
        .trim();
    return base || title;
}

function renderApp() {
    const container = document.getElementById('content-container');
    if (!container) return;
    const items = getFilteredAndSortedItems();
    if (items.length === 0) {
        container.innerHTML = `<div class="text-center py-20 text-slate-500">No items found matching your current filters.</div>`;
        return;
    }
    container.innerHTML = '';

    if (currentStatusFilter === '__TRASH__') {
        renderGroupBlock(container, '🗑️ Soft-Deleted Trash (Recoverable)', items);
    } else if (currentStatusFilter === '__ARCHIVED__') {
        renderGroupBlock(container, '💤 Snoozed / Archived Titles', items);
    } else if (currentGroupBy === 'none') {
        renderGroupBlock(container, 'All', items);
    } else if (currentGroupBy === 'status') {
        getStatusesForType(currentType).forEach(st => {
            const grp = items.filter(i => i.status === st);
            if (grp.length > 0) renderGroupBlock(container, st, grp);
        });
    } else if (currentGroupBy === 'season') {
        const sGroups = new Map();
        const sortedBySeason = [...items].sort((a, b) => getSeasonSortScore(b) - getSeasonSortScore(a));
        sortedBySeason.forEach(i => {
            const lbl = formatSeasonBadge(i) || 'Unknown Season / TBA';
            if (!sGroups.has(lbl)) sGroups.set(lbl, []);
            sGroups.get(lbl).push(i);
        });
        sGroups.forEach((grp, lbl) => renderGroupBlock(container, `🗓️ ${lbl}`, grp));
    } else if (currentGroupBy === 'franchise') {
        const fMap = {};
        items.forEach(i => {
            const fName = extractFranchiseName(i.title);
            if (!fMap[fName]) fMap[fName] = [];
            fMap[fName].push(i);
        });
        Object.keys(fMap).sort((a, b) => a.localeCompare(b)).forEach(fName => {
            const sortedGroup = fMap[fName].sort((a, b) => (getSeasonSortScore(a) || 999999) - (getSeasonSortScore(b) || 999999));
            renderGroupBlock(container, fName, sortedGroup);
        });
    } else if (currentGroupBy === 'genre') {
        const map = {};
        items.forEach(i => (i.genres && i.genres.length ? i.genres : ['Unassigned']).forEach(g => {
            if (!map[g]) map[g] = [];
            map[g].push(i);
        }));
        Object.keys(map).sort().forEach(g => renderGroupBlock(container, g, map[g]));
    }
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function renderGroupBlock(container, title, items) {
    const sec = document.createElement('section');
    sec.className = 'space-y-3 mb-6';
    sec.innerHTML = `<div class="flex items-center space-x-2 border-b border-slate-800 pb-2"><h2 class="text-sm sm:text-base font-bold text-slate-200">${escapeHtml(title)}</h2><span class="px-2 py-0.5 text-[10px] bg-slate-800 text-slate-400 rounded-full">${items.length}</span></div>`;
    const grid = document.createElement('div');
    grid.className = currentViewMode === 'grid'
        ? 'grid grid-cols-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 gap-2 sm:gap-4'
        : 'space-y-2';
    items.forEach(i => grid.appendChild(currentViewMode === 'grid' ? createGridCard(i) : createListItem(i)));
    sec.appendChild(grid);
    container.appendChild(sec);
}

function createGridCard(item) {
    const card = document.createElement('div');
    const safeIdAttr = escapeHtml(item.id);
    const safeIdJs = escapeJsString(item.id);
    const fallbackCover = 'https://placehold.co/300x450/1e293b/94a3b8?text=No+Cover';
    const safeThumb = escapeHtml(sanitizeExternalUrl(item.thumbnail, fallbackCover));
    const readOnly = isReadOnlyVault();
    const isShared = !!item.is_shared;
    const isLocked = !!(item.sync_locked || item.local_only);
    const prog = int(item.progress);
    const tot = int(item.total);
    const score = int(item.score);
    const unitShort = getShortUnitLabel(item);
    const seasonLbl = formatSeasonBadge(item);
    const pct = item.progress_unit === 'percent' ? Math.min(100, prog) : (tot > 0 ? Math.min(100, Math.round((prog / tot) * 100)) : 0);
    const isBulkChecked = selectedBulkIds.has(item.id);

    card.className = `group bg-slate-900 border ${isBulkChecked ? 'border-amber-400 ring-2 ring-amber-400/40' : 'border-slate-800 hover:border-indigo-500'} rounded-xl sm:rounded-2xl overflow-hidden shadow flex flex-col cursor-pointer transition-all relative`;
    card.onclick = (e) => {
        if (isBulkSelectMode) {
            toggleBulkItemSelection(item.id);
            return;
        }
        if (!e.target.closest('.no-click') && !e.target.closest('[data-spoiler-toggle]')) {
            openDetailModal(item.id);
        }
    };

    card.innerHTML = `
        <div class="relative aspect-[2/3] w-full bg-slate-950 overflow-hidden">
            <img src="${safeThumb}" loading="lazy" class="w-full h-full object-cover group-hover:scale-105 transition-transform">
            <span class="absolute top-1 right-1 px-1.5 py-0.5 text-[8px] sm:text-[9px] font-bold uppercase rounded bg-slate-950/85 text-slate-200 border border-slate-800">${escapeHtml(item.status)}</span>
            ${seasonLbl ? `<span class="absolute bottom-2 left-1 px-1.5 py-0.5 text-[8px] font-semibold rounded bg-slate-950/85 text-indigo-300 border border-slate-800">${escapeHtml(seasonLbl)}</span>` : ''}
            ${(!isGuestMode && score > 0) ? `<span class="absolute bottom-2 right-1 px-1.5 py-0.5 text-[9px] font-bold rounded bg-amber-500/90 !text-slate-950 shadow">★ ${score}</span>` : ''}
            ${isBulkSelectMode ? `
                <div class="absolute top-1 left-1 w-5 h-5 rounded bg-slate-950/90 border ${isBulkChecked ? 'border-amber-400 bg-amber-500 !text-slate-950' : 'border-slate-600'} flex items-center justify-center text-xs font-bold">
                    ${isBulkChecked ? '✓' : ''}
                </div>
            ` : (!readOnly ? `
                <div class="no-click absolute top-1 left-1 flex items-center gap-1">
                    <button type="button" onclick="toggleItemShare('${safeIdJs}')" title="${isShared ? 'Shared' : 'Private'}"
                            class="p-1 rounded-md border ${isShared ? 'bg-purple-600/90 !text-white border-purple-400' : 'bg-slate-950/80 text-slate-400 border-slate-800 hover:text-white'}">
                        <i data-lucide="share-2" class="w-3 h-3"></i>
                    </button>
                    ${isLocked ? `<span class="p-1 rounded-md bg-amber-500/90 !text-slate-950 text-[9px] font-bold" title="Sync-Locked / Local-Only">🔒</span>` : ''}
                </div>
            ` : '')}
            <div class="absolute bottom-0 left-0 right-0 h-1 bg-slate-950/90">
                <div class="h-full bg-indigo-500 transition-all" style="width: ${pct}%"></div>
            </div>
        </div>
        <div class="p-1.5 sm:p-2.5 flex-1 flex flex-col justify-between space-y-1">
            <div>
                <h3 class="font-bold text-[10px] sm:text-sm text-slate-100 line-clamp-1">${escapeHtml(item.title)}</h3>
                ${(!isGuestMode && item.notes) ? `<p class="text-[9px] text-amber-400/90 line-clamp-1">📝 ${formatNotesWithSpoilers(item.notes)}</p>` : (item.altTitles ? `<p class="text-[8px] sm:text-xs text-slate-400 font-mono line-clamp-1">${escapeHtml(item.altTitles)}</p>` : '')}
            </div>
            <div class="flex items-center justify-between no-click pt-1 border-t border-slate-800">
                ${item.is_trashed ? `
                    <button type="button" onclick="restoreItemFromTrash('${safeIdJs}')" class="px-2 py-0.5 bg-emerald-600 !text-white rounded text-[9px] font-semibold">Restore</button>
                    <button type="button" onclick="permanentlyDeleteItem('${safeIdJs}')" class="px-2 py-0.5 bg-red-600 !text-white rounded text-[9px] font-semibold">Delete Forever</button>
                ` : (readOnly ? `
                    <span class="text-[9px] sm:text-xs font-bold text-indigo-400">${prog}/${tot || '?'} ${escapeHtml(unitShort)}</span>
                    <button type="button" onclick="copyByIdToMyVault('${safeIdJs}')" class="px-1.5 py-0.5 bg-purple-600 !text-white rounded text-[9px] font-semibold">+ Copy</button>
                ` : `
                    <div class="flex items-center space-x-1 bg-slate-950 p-0.5 rounded border border-slate-800">
                        <button type="button" onclick="adjustProgress('${safeIdJs}', -1)" class="p-0.5 hover:bg-slate-800 text-slate-300 rounded"><i data-lucide="minus" class="w-2.5 h-2.5"></i></button>
                        <span data-progress-id="${safeIdAttr}" class="text-[9px] sm:text-xs font-bold text-indigo-400 px-0.5">${prog}/${tot || '?'}</span>
                        <button type="button" onclick="adjustProgress('${safeIdJs}', 1)" class="p-0.5 bg-indigo-600 !text-white rounded"><i data-lucide="plus" class="w-2.5 h-2.5"></i></button>
                    </div>
                    <span class="text-[8px] text-slate-500 hidden sm:inline">${escapeHtml(unitShort)}</span>
                `)}
            </div>
        </div>
    `;
    const imgEl = card.querySelector('img');
    if (imgEl) {
        imgEl.addEventListener('error', () => { imgEl.src = fallbackCover; }, { once: true });
    }
    return card;
}

function createListItem(item) {
    const row = document.createElement('div');
    const safeIdAttr = escapeHtml(item.id);
    const safeIdJs = escapeJsString(item.id);
    const fallbackCover = 'https://placehold.co/100x150/1e293b/94a3b8?text=No+Cover';
    const safeThumb = escapeHtml(sanitizeExternalUrl(item.thumbnail, fallbackCover));
    const readOnly = isReadOnlyVault();
    const isShared = !!item.is_shared;
    const score = int(item.score);
    const seasonLbl = formatSeasonBadge(item);
    const unitShort = getShortUnitLabel(item);

    row.className = 'group bg-slate-900 border border-slate-800 hover:border-indigo-500 rounded-xl p-3 flex items-center justify-between gap-4 cursor-pointer';
    row.onclick = (e) => {
        if (isBulkSelectMode) {
            toggleBulkItemSelection(item.id);
            return;
        }
        if (!e.target.closest('.no-click') && !e.target.closest('[data-spoiler-toggle]')) {
            openDetailModal(item.id);
        }
    };
    row.innerHTML = `
        <div class="flex items-center space-x-3 flex-1 min-w-0">
            <img src="${safeThumb}" loading="lazy" class="w-12 h-16 object-cover rounded border border-slate-800 shrink-0">
            <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2 flex-wrap">
                    <h3 class="font-bold text-sm text-slate-200 truncate">${escapeHtml(item.title)}</h3>
                    ${seasonLbl ? `<span class="px-1.5 py-0.5 text-[10px] bg-slate-950 text-indigo-300 border border-slate-800 rounded">${escapeHtml(seasonLbl)}</span>` : ''}
                    ${(!isGuestMode && score > 0) ? `<span class="px-1.5 py-0.5 text-[10px] font-bold rounded bg-amber-500/20 text-amber-300 border border-amber-500/30">★ ${score}</span>` : ''}
                </div>
                <p class="text-xs text-slate-400 font-mono truncate">${(!isGuestMode && item.notes) ? `📝 ${formatNotesWithSpoilers(item.notes)}` : escapeHtml(item.altTitles || '')}</p>
            </div>
        </div>
        <div class="flex items-center space-x-2 no-click">
            ${!readOnly ? `
                <button type="button" onclick="toggleItemShare('${safeIdJs}')" class="p-1.5 rounded-lg border ${isShared ? 'bg-purple-600/20 text-purple-300 border-purple-500/40' : 'bg-slate-950 text-slate-500 border-slate-800'}">
                    <i data-lucide="share-2" class="w-3.5 h-3.5"></i>
                </button>
            ` : ''}
            <span class="text-xs px-2 py-1 rounded bg-slate-950 text-slate-300 border border-slate-800">${escapeHtml(item.status)}</span>
            <div class="flex items-center space-x-1 bg-slate-950 p-1 rounded border border-slate-800">
                <button type="button" onclick="adjustProgress('${safeIdJs}', -1)" class="p-1 text-slate-300"><i data-lucide="minus" class="w-3 h-3"></i></button>
                <span data-progress-id="${safeIdAttr}" class="text-xs font-bold text-indigo-400 px-2">${item.progress || 0}/${item.total || '?'} ${escapeHtml(unitShort)}</span>
                <button type="button" onclick="adjustProgress('${safeIdJs}', 1)" class="p-1 bg-indigo-600 !text-white rounded"><i data-lucide="plus" class="w-3 h-3"></i></button>
            </div>
        </div>
    `;
    const imgEl = row.querySelector('img');
    if (imgEl) {
        imgEl.addEventListener('error', () => { imgEl.src = fallbackCover; }, { once: true });
    }
    return row;
}

// --- OPTIMISTIC PROGRESS UPDATE WITH INSTANT UNDO TOAST ---
function adjustProgress(id, delta) {
    if (isReadOnlyVault()) return;
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    const prevProg = parseInt(item.progress) || 0;
    const prevConsumed = item.last_consumed_at || '';

    item.progress = Math.max(0, prevProg + delta);
    item.last_consumed_at = new Date().toISOString().slice(0, 10);

    document.querySelectorAll('[data-progress-id]').forEach(el => {
        if (el.getAttribute('data-progress-id') === String(id)) {
            el.textContent = `${item.progress || 0}/${item.total || '?'}`;
        }
    });
    if (activeDetailItem && activeDetailItem.id === id) {
        document.getElementById('detail-progress').innerText = item.progress;
    }

    clearTimeout(progressSaveTimers[id]);
    progressSaveTimers[id] = setTimeout(async () => {
        await saveItemToDB(item);
        showToast(`Updated "${item.title}" → ${item.progress}/${item.total || '?'}`, 'info', async () => {
            item.progress = prevProg;
            item.last_consumed_at = prevConsumed;
            await saveItemToDB(item);
            renderApp();
            if (activeDetailItem && activeDetailItem.id === id) {
                document.getElementById('detail-progress').innerText = item.progress;
            }
            showToast(`Reverted "${item.title}" back to ${prevProg}`, 'info');
        });
    }, 350);

    clearTimeout(autoSyncTimers[id]);
    autoSyncTimers[id] = setTimeout(() => {
        if (typeof autoPushSingleItemIfConnected === 'function') {
            autoPushSingleItemIfConnected(item);
        }
    }, 4000);
}

// --- ARCHIVE / SNOOZE, SOFT TRASH & REWATCH RESET WIZARD ---
async function toggleItemArchive(id) {
    if (isReadOnlyVault()) return;
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    item.is_archived = !item.is_archived;
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    if (activeDetailItem && activeDetailItem.id === id) closeDetailModal();
    showToast(item.is_archived ? `💤 Snoozed "${item.title}" (Moved to Snoozed tab)` : `Restored "${item.title}" to active list!`, 'info');
}

async function restoreItemFromTrash(id) {
    if (isReadOnlyVault()) return;
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    item.is_trashed = false;
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    showToast(`Restored "${item.title}" from Trash!`, 'success');
}

async function permanentlyDeleteItem(id) {
    if (isReadOnlyVault()) return;
    if (!confirm('Permanently delete this entry forever?')) return;
    const snapId = await deleteItemFromDB(id, true);
    await loadItems();
    renderApp();
    showToast('Permanently deleted item.', 'info', snapId);
}

async function startRewatchWizard(id) {
    if (isReadOnlyVault()) return;
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    const prevCopy = { ...item };
    item.rewatch_count = int(item.rewatch_count || 0) + 1;
    item.progress = 0;
    item.status = (item.type === 'manga' || item.type === 'novel') ? 'Reading' : 'Watching';
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    if (activeDetailItem && activeDetailItem.id === id) openDetailModal(id);
    showToast(`🔄 Started Rewatch/Reread #${item.rewatch_count} for "${item.title}"! (Previous rating & notes preserved)`, 'success', async () => {
        Object.assign(item, prevCopy);
        await saveItemToDB(item);
        await loadItems();
        renderApp();
    });
}

async function restoreFieldToApiDefault(itemId, fieldName) {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    const res = await apiFetch('/api/items/restore-field', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ item_id: itemId, field: fieldName })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        renderApp();
        if (activeDetailItem && activeDetailItem.id === itemId) openDetailModal(itemId);
        showToast(data.message, 'success');
    } else {
        showToast(data.message || 'Could not restore field', 'error');
    }
}

// --- RICHER STATS MODAL (TOTAL HOURS, EPISODES, CHAPTERS & 1-10 BAR CHART) ---
function openStatsModal() {
    const activeItems = mediaItems.filter(i => !i.is_trashed);
    document.getElementById('stat-total-anime').innerText = activeItems.filter(i => i.type === 'anime').length;
    document.getElementById('stat-total-manga').innerText = activeItems.filter(i => i.type === 'manga').length;
    if (document.getElementById('stat-total-novel')) {
        document.getElementById('stat-total-novel').innerText = activeItems.filter(i => i.type === 'novel').length;
    }
    document.getElementById('stat-total-movies').innerText = activeItems.filter(i => i.type === 'movie').length;
    document.getElementById('stat-total-tv').innerText = activeItems.filter(i => i.type === 'tv').length;

    let totalEps = 0, totalChaps = 0, totalMinutes = 0, totalRewatches = 0;
    const scoreDist = { 10: 0, 9: 0, 8: 0, 7: 0, 6: 0, 5: 0, 4: 0, 3: 0, 2: 0, 1: 0 };
    let scoredSum = 0, scoredCnt = 0;

    activeItems.forEach(i => {
        const p = int(i.progress || 0);
        const rw = int(i.rewatch_count || 0);
        totalRewatches += rw;
        const multiplier = 1 + rw;

        if (i.type === 'manga' || i.type === 'novel') {
            totalChaps += p * multiplier;
            totalMinutes += (p * multiplier) * 4;
        } else if (i.type === 'movie') {
            totalEps += p * multiplier;
            totalMinutes += (p * multiplier) * 115;
        } else {
            totalEps += p * multiplier;
            totalMinutes += (p * multiplier) * 24;
        }

        const sc = int(i.score || 0);
        if (sc >= 1 && sc <= 10) {
            scoreDist[sc] = (scoreDist[sc] || 0) + 1;
            scoredSum += sc;
            scoredCnt += 1;
        }
    });

    const totalHours = Math.round(totalMinutes / 60);
    const avgScore = scoredCnt > 0 ? (scoredSum / scoredCnt).toFixed(2) : '—';

    const deepMetricsEl = document.getElementById('stat-deep-consumption-metrics');
    if (deepMetricsEl) {
        deepMetricsEl.innerHTML = `
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Total Episodes Watched</p>
                <p class="text-lg font-bold text-indigo-400 mt-0.5">${totalEps.toLocaleString()}</p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Chapters / Vols Read</p>
                <p class="text-lg font-bold text-purple-400 mt-0.5">${totalChaps.toLocaleString()}</p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Est. Watch/Read Time</p>
                <p class="text-lg font-bold text-emerald-400 mt-0.5">${totalHours.toLocaleString()} hrs <span class="text-[10px] text-slate-400 font-normal">(${(totalHours / 24).toFixed(1)}d)</span></p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Avg Score • Rewatches</p>
                <p class="text-lg font-bold text-amber-400 mt-0.5">★ ${avgScore} <span class="text-[10px] text-slate-400 font-normal">• 🔄 ${totalRewatches}</span></p>
            </div>
        `;
    }

    const scoreChartEl = document.getElementById('stat-score-distribution');
    if (scoreChartEl) {
        const maxScoreBucket = Math.max(1, ...Object.values(scoreDist));
        scoreChartEl.innerHTML = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1].map(star => {
            const cnt = scoreDist[star] || 0;
            const widthPct = Math.round((cnt / maxScoreBucket) * 100);
            return `
                <div class="flex items-center gap-2 text-xs">
                    <span class="w-10 text-right font-bold text-amber-400">★ ${star}</span>
                    <div class="flex-1 h-3 bg-slate-900 rounded-full overflow-hidden border border-slate-800">
                        <div class="h-full bg-gradient-to-r from-indigo-500 to-amber-400 transition-all" style="width: ${widthPct}%"></div>
                    </div>
                    <span class="w-8 text-[11px] text-slate-400 font-mono">${cnt}</span>
                </div>
            `;
        }).join('');
    }

    const stCounts = {};
    activeItems.forEach(i => { stCounts[i.status] = (stCounts[i.status] || 0) + 1; });
    document.getElementById('stat-status-breakdown').innerHTML = Object.entries(stCounts).map(([st, cnt]) => `
        <div class="bg-slate-900 p-3 rounded-lg border border-slate-800">
            <p class="text-[11px] text-slate-400">${escapeHtml(st)}</p>
            <p class="text-lg font-bold text-white mt-0.5">${cnt}</p>
        </div>
    `).join('') || '<p class="text-xs text-slate-500">No data</p>';

    const genreCounts = {};
    activeItems.forEach(i => (i.genres || []).forEach(g => { genreCounts[g] = (genreCounts[g] || 0) + 1; }));
    document.getElementById('stat-genres-breakdown').innerHTML = Object.entries(genreCounts)
        .sort((a, b) => b[1] - a[1])
        .map(([g, c]) => `<span class="px-2.5 py-1 text-xs bg-slate-900 text-slate-300 border border-slate-800 rounded-lg">${escapeHtml(g)} (${c})</span>`)
        .join('') || '<p class="text-xs text-slate-500">No genres</p>';

    document.getElementById('stats-modal').classList.remove('hidden');
}
function closeStatsModal() { document.getElementById('stats-modal').classList.add('hidden'); }

// --- DETAIL MODAL & EDIT MODAL ---
function refreshDetailShareBadge(item) {
    const sBadge = document.getElementById('detail-shared-badge');
    const sBtnText = document.getElementById('detail-toggle-share-text');
    if (!sBadge || !sBtnText) return;
    if (item.is_shared) {
        sBadge.innerText = 'Shared';
        sBadge.className = 'px-2 py-0.5 text-xs font-bold uppercase rounded-md bg-purple-500/20 text-purple-300 border border-purple-500/30';
        sBtnText.innerText = 'Unshare';
    } else {
        sBadge.innerText = 'Private';
        sBadge.className = 'px-2 py-0.5 text-xs font-bold uppercase rounded-md bg-slate-800 text-slate-400';
        sBtnText.innerText = 'Share Title';
    }
}

async function openDetailModal(id) {
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    activeDetailItem = item;
    const readOnly = isReadOnlyVault();

    const fallbackCover = 'https://placehold.co/200x300';
    document.getElementById('detail-img').src = sanitizeExternalUrl(item.thumbnail, fallbackCover);
    document.getElementById('detail-title').innerText = item.title;
    const altC = document.getElementById('detail-alt-container');
    if (item.altTitles) {
        altC.classList.remove('hidden');
        document.getElementById('detail-alt-titles').innerText = item.altTitles;
    } else {
        altC.classList.add('hidden');
    }

    const scoreBadge = document.getElementById('detail-score-badge');
    if (scoreBadge) {
        if (!isGuestMode && int(item.score) > 0) {
            scoreBadge.innerText = `★ ${item.score} / 10`;
            scoreBadge.classList.remove('hidden');
        } else {
            scoreBadge.classList.add('hidden');
        }
    }

    const notesBox = document.getElementById('detail-notes-box');
    if (notesBox) {
        const parts = [];
        if (!isGuestMode && item.notes && item.notes.trim()) {
            parts.push(`📝 Note: ${formatNotesWithSpoilers(item.notes)}`);
        }
        if (item.adaptation_note && item.adaptation_note.trim()) {
            parts.push(`📖 Adaptation / Novel Checkpoint: ${escapeHtml(item.adaptation_note)}`);
        }
        if (item.drop_reason && item.drop_reason.trim()) {
            parts.push(`⏸️ Drop/Hold Reason: ${escapeHtml(item.drop_reason)}`);
        }
        if (parts.length > 0) {
            notesBox.innerHTML = parts.join('<br>');
            notesBox.classList.remove('hidden');
        } else {
            notesBox.classList.add('hidden');
        }
    }

    const metaDatesEl = document.getElementById('detail-history-meta');
    if (metaDatesEl) {
        const metaPills = [];
        const sBadge = formatSeasonBadge(item);
        if (sBadge) metaPills.push(`🗓️ Season: ${sBadge}`);
        if (int(item.rewatch_count) > 0) metaPills.push(`🔄 Rewatches: ${item.rewatch_count}`);
        if (item.started_at) metaPills.push(`▶️ Started: ${item.started_at}`);
        if (item.completed_at) metaPills.push(`✓ Finished: ${item.completed_at}`);
        if (item.last_consumed_at) metaPills.push(`🕒 Last Active: ${item.last_consumed_at}`);
        if (item.sync_locked || item.local_only) metaPills.push(`🔒 ${item.local_only ? 'Local-Only (Excluded from Push)' : 'Sync-Locked'}`);
        metaDatesEl.innerHTML = metaPills.map(p => `<span class="px-2 py-1 bg-slate-950 border border-slate-800 rounded text-[11px] text-slate-300">${escapeHtml(p)}</span>`).join('');
    }

    const provBox = document.getElementById('detail-provenance-box');
    if (provBox) {
        const prov = item.provenance || {};
        const provEntries = Object.entries(prov).map(([k, v]) => `${k}: ${v.source} (${v.at})`);
        if (provEntries.length > 0 && !readOnly) {
            provBox.innerHTML = `
                <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                    <span>Field Provenance: <code class="text-slate-300">${escapeHtml(provEntries.join(' • '))}</code></span>
                    ${(item.anilistId || item.malId) ? `<button type="button" onclick="restoreFieldToApiDefault('${escapeJsString(item.id)}', 'title')" class="px-2 py-0.5 bg-slate-800 hover:bg-slate-700 text-indigo-300 rounded text-[10px] font-semibold">Reset Title to API</button>` : ''}
                </div>
            `;
            provBox.classList.remove('hidden');
        } else {
            provBox.classList.add('hidden');
        }
    }

    document.getElementById('copy-title-btn').onclick = () => copyToClipboard(item.title);
    document.getElementById('detail-description').innerText = item.description || 'No description available.';
    document.getElementById('detail-type-badge').innerText = item.type === 'novel' ? 'Light / Web Novel' : item.type;
    document.getElementById('detail-status-badge').innerText = item.status;
    refreshDetailShareBadge(item);

    document.getElementById('detail-progress').innerText = item.progress || 0;
    document.getElementById('detail-total').innerText = item.total || '?';
    document.getElementById('detail-unit-label').innerText = item.progress_unit || ((item.type === 'manga' || item.type === 'novel') ? 'chapters' : 'episodes');

    document.getElementById('detail-btn-minus').onclick = () => adjustProgress(item.id, -1);
    document.getElementById('detail-btn-plus').onclick = () => adjustProgress(item.id, 1);

    const rewatchBtn = document.getElementById('detail-rewatch-btn');
    if (rewatchBtn) {
        rewatchBtn.classList.toggle('hidden', readOnly);
        rewatchBtn.onclick = () => startRewatchWizard(item.id);
    }

    const archiveBtn = document.getElementById('detail-archive-btn');
    if (archiveBtn) {
        archiveBtn.classList.toggle('hidden', readOnly);
        archiveBtn.innerText = item.is_archived ? 'Unsnooze' : '💤 Snooze';
        archiveBtn.onclick = () => toggleItemArchive(item.id);
    }

    document.getElementById('detail-progress-actions').classList.toggle('hidden', readOnly);
    document.getElementById('detail-delete-btn').classList.toggle('hidden', readOnly);
    document.getElementById('detail-edit-btn').classList.toggle('hidden', readOnly);

    const shareToggleBtn = document.getElementById('detail-toggle-share-btn');
    shareToggleBtn.classList.toggle('hidden', readOnly);
    shareToggleBtn.onclick = () => toggleItemShare(item.id);

    const cloneBtn = document.getElementById('detail-clone-btn');
    cloneBtn.classList.toggle('hidden', !readOnly);
    cloneBtn.onclick = () => copySharedItemToMyVault(item);

    document.getElementById('detail-genres').innerHTML = (item.genres || []).map(g => `<span class="px-2 py-1 text-xs bg-slate-950 border border-slate-800 text-slate-300 rounded">${escapeHtml(g)}</span>`).join('') || '<span class="text-xs text-slate-500">None</span>';

    const linksBox = document.getElementById('detail-links');
    linksBox.innerHTML = item.links ? item.links.split('\n').filter(Boolean).map(l => {
        let name = l, url = l.trim();
        if (l.includes('http')) {
            const parts = l.split(/:(.+)/);
            if (parts.length >= 2 && !parts[0].startsWith('http')) { name = parts[0].trim(); url = parts[1].trim(); }
        }
        const safeLinkUrl = sanitizeExternalUrl(url, '#');
        return `<a href="${escapeHtml(safeLinkUrl)}" target="_blank" rel="noopener noreferrer" class="px-3 py-1.5 bg-slate-950 border border-slate-800 text-indigo-400 rounded text-xs flex items-center gap-1"><i data-lucide="external-link" class="w-3.5 h-3.5"></i> ${escapeHtml(name)}</a>`;
    }).join('') : '<span class="text-xs text-slate-500">No links</span>';

    document.getElementById('detail-delete-btn').onclick = async () => {
        const snapId = await deleteItemFromDB(item.id, false);
        await loadItems();
        renderApp();
        closeDetailModal();
        showToast(`Moved "${item.title}" to Trash`, 'info', snapId);
    };
    document.getElementById('detail-edit-btn').onclick = () => { closeDetailModal(); openEditModal(item.id); };
    document.getElementById('detail-sync-anilist-btn').onclick = () => syncSingleToAniList(item);
    document.getElementById('detail-sync-mal-btn').onclick = () => syncSingleToMAL(item);
    document.getElementById('detail-sync-simkl-btn').onclick = () => syncSingleToSimkl(item);
    document.getElementById('detail-sync-trakt-btn').onclick = () => syncSingleToTrakt(item);

    switchDetailTab('overview');
    document.getElementById('detail-modal').classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function closeDetailModal() { document.getElementById('detail-modal').classList.add('hidden'); activeDetailItem = null; }

function switchDetailTab(tab) {
    ['overview', 'characters', 'staff', 'stats'].forEach(t => {
        const el = document.getElementById(`detail-tab-${t}`);
        const btn = document.getElementById(`detail-tab-btn-${t}`);
        if (t === tab) {
            if (el) el.classList.remove('hidden');
            if (btn) btn.className = "px-4 py-2.5 text-xs font-semibold text-indigo-400 border-b-2 border-indigo-500";
        } else {
            if (el) el.classList.add('hidden');
            if (btn) btn.className = "px-4 py-2.5 text-xs font-semibold text-slate-400 hover:text-white";
        }
    });
}

function populateEditStatusOptions(type, selectedStatus = null) {
    const sSel = document.getElementById('edit-status');
    const statuses = getStatusesForType(type);
    sSel.innerHTML = statuses.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('');
    if (selectedStatus && statuses.includes(selectedStatus)) sSel.value = selectedStatus;
}

function openEditModal(id = null) {
    if (isReadOnlyVault()) return;
    document.getElementById('edit-form').reset();
    if (id) {
        const item = mediaItems.find(i => i.id === id);
        if (item) {
            document.getElementById('edit-modal-heading').innerText = 'Edit Entry';
            document.getElementById('edit-id').value = item.id;
            document.getElementById('edit-type').value = item.type || currentType;
            populateEditStatusOptions(item.type || currentType, item.status);
            document.getElementById('edit-anilist-id').value = item.anilistId || '';
            document.getElementById('edit-mal-id').value = item.malId || '';
            document.getElementById('edit-simkl-id').value = item.simklId || '';
            document.getElementById('edit-trakt-id').value = item.traktId || '';
            document.getElementById('edit-tmdb-id').value = item.tmdbId || '';
            document.getElementById('edit-imdb-id').value = item.imdbId || '';
            document.getElementById('edit-title').value = item.title || '';
            document.getElementById('edit-alt-titles').value = item.altTitles || '';
            document.getElementById('edit-thumbnail').value = item.thumbnail || '';
            document.getElementById('edit-progress').value = item.progress || 0;
            document.getElementById('edit-total').value = item.total || 0;
            if (document.getElementById('edit-progress-unit')) {
                document.getElementById('edit-progress-unit').value = item.progress_unit || ((item.type === 'manga' || item.type === 'novel') ? 'chapters' : 'episodes');
            }
            if (document.getElementById('edit-score')) document.getElementById('edit-score').value = item.score || 0;
            if (document.getElementById('edit-rewatch-count')) document.getElementById('edit-rewatch-count').value = item.rewatch_count || 0;
            if (document.getElementById('edit-release-season')) document.getElementById('edit-release-season').value = (item.release_season || '').toUpperCase();
            if (document.getElementById('edit-season-year')) document.getElementById('edit-season-year').value = item.season_year || '';
            if (document.getElementById('edit-notes')) document.getElementById('edit-notes').value = item.notes || '';
            if (document.getElementById('edit-adaptation-note')) document.getElementById('edit-adaptation-note').value = item.adaptation_note || '';
            if (document.getElementById('edit-drop-reason')) document.getElementById('edit-drop-reason').value = item.drop_reason || '';
            document.getElementById('edit-genres').value = (item.genres || []).join(', ');
            document.getElementById('edit-tags').value = (item.custom_tags || []).join(', ');
            document.getElementById('edit-links').value = item.links || '';
            document.getElementById('edit-description').value = item.description || '';
            document.getElementById('edit-is-shared').checked = !!item.is_shared;
            if (document.getElementById('edit-sync-locked')) document.getElementById('edit-sync-locked').checked = !!item.sync_locked;
            if (document.getElementById('edit-local-only')) document.getElementById('edit-local-only').checked = !!item.local_only;
        }
    } else {
        document.getElementById('edit-modal-heading').innerText = 'Add New Entry';
        document.getElementById('edit-id').value = 'item-' + Date.now();
        document.getElementById('edit-type').value = currentType;
        populateEditStatusOptions(currentType);
        if (document.getElementById('edit-progress-unit')) {
            document.getElementById('edit-progress-unit').value = (currentType === 'manga' || currentType === 'novel') ? 'chapters' : 'episodes';
        }
        if (document.getElementById('edit-score')) document.getElementById('edit-score').value = 0;
        if (document.getElementById('edit-rewatch-count')) document.getElementById('edit-rewatch-count').value = 0;
        if (document.getElementById('edit-release-season')) document.getElementById('edit-release-season').value = '';
        if (document.getElementById('edit-season-year')) document.getElementById('edit-season-year').value = '';
        if (document.getElementById('edit-notes')) document.getElementById('edit-notes').value = '';
        if (document.getElementById('edit-adaptation-note')) document.getElementById('edit-adaptation-note').value = '';
        if (document.getElementById('edit-drop-reason')) document.getElementById('edit-drop-reason').value = '';
        document.getElementById('edit-is-shared').checked = false;
        if (document.getElementById('edit-sync-locked')) document.getElementById('edit-sync-locked').checked = false;
        if (document.getElementById('edit-local-only')) document.getElementById('edit-local-only').checked = false;
    }
    document.getElementById('edit-modal').classList.remove('hidden');
}
function closeEditModal() { document.getElementById('edit-modal').classList.add('hidden'); }

async function handleSaveItem(e) {
    e.preventDefault();
    const existing = mediaItems.find(i => i.id === document.getElementById('edit-id').value) || {};
    const item = {
        ...existing,
        id: document.getElementById('edit-id').value,
        type: document.getElementById('edit-type').value,
        anilistId: document.getElementById('edit-anilist-id').value ? parseInt(document.getElementById('edit-anilist-id').value) : null,
        malId: document.getElementById('edit-mal-id').value ? parseInt(document.getElementById('edit-mal-id').value) : null,
        simklId: document.getElementById('edit-simkl-id').value ? parseInt(document.getElementById('edit-simkl-id').value) : null,
        traktId: document.getElementById('edit-trakt-id').value ? parseInt(document.getElementById('edit-trakt-id').value) : null,
        tmdbId: document.getElementById('edit-tmdb-id').value ? parseInt(document.getElementById('edit-tmdb-id').value) : null,
        imdbId: document.getElementById('edit-imdb-id').value.trim() || null,
        title: document.getElementById('edit-title').value.trim(),
        altTitles: document.getElementById('edit-alt-titles').value.trim(),
        thumbnail: document.getElementById('edit-thumbnail').value.trim(),
        status: document.getElementById('edit-status').value,
        progress: parseInt(document.getElementById('edit-progress').value) || 0,
        total: parseInt(document.getElementById('edit-total').value) || 0,
        progress_unit: document.getElementById('edit-progress-unit') ? document.getElementById('edit-progress-unit').value : 'episodes',
        score: document.getElementById('edit-score') ? (parseInt(document.getElementById('edit-score').value) || 0) : 0,
        rewatch_count: document.getElementById('edit-rewatch-count') ? (parseInt(document.getElementById('edit-rewatch-count').value) || 0) : 0,
        release_season: document.getElementById('edit-release-season') ? document.getElementById('edit-release-season').value : (existing.release_season || ''),
        season_year: document.getElementById('edit-season-year') ? (parseInt(document.getElementById('edit-season-year').value) || 0) : (existing.season_year || 0),
        notes: document.getElementById('edit-notes') ? document.getElementById('edit-notes').value.trim() : '',
        adaptation_note: document.getElementById('edit-adaptation-note') ? document.getElementById('edit-adaptation-note').value.trim() : '',
        drop_reason: document.getElementById('edit-drop-reason') ? document.getElementById('edit-drop-reason').value.trim() : '',
        genres: document.getElementById('edit-genres').value.split(',').map(g => g.trim()).filter(Boolean),
        custom_tags: document.getElementById('edit-tags').value.split(',').map(t => t.trim()).filter(Boolean),
        links: document.getElementById('edit-links').value.trim(),
        description: document.getElementById('edit-description').value.trim(),
        is_shared: document.getElementById('edit-is-shared').checked,
        sync_locked: document.getElementById('edit-sync-locked') ? document.getElementById('edit-sync-locked').checked : false,
        local_only: document.getElementById('edit-local-only') ? document.getElementById('edit-local-only').checked : false
    };
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    closeEditModal();
    showToast('Saved to your personal vault!', 'success');
}

// --- BACKUP, IMPORT PREVIEW WITH CONFLICT RESOLUTION & ACTIVITY HISTORY ---
let pendingImportItems = [];

async function openDataModal() {
    document.getElementById('data-modal').classList.remove('hidden');
    const previewBox = document.getElementById('import-preview-box');
    if (previewBox) previewBox.classList.add('hidden');
    await loadActivityHistoryInModal();
}
function closeDataModal() { document.getElementById('data-modal').classList.add('hidden'); }

async function loadActivityHistoryInModal() {
    const box = document.getElementById('vault-activity-history-list');
    if (!box || !usePythonSQLite) return;
    try {
        const res = await apiFetch('/api/activity-history', { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        const list = data.history || [];
        box.innerHTML = list.slice(0, 15).map(h => `
            <div class="bg-slate-900 px-3 py-1.5 rounded-lg border border-slate-800 text-[11px] flex items-center justify-between gap-2 font-mono">
                <div class="truncate">
                    <span class="text-indigo-400 font-bold">${escapeHtml(h.action)}</span>
                    ${h.item_title ? `<span class="text-slate-200 ml-1.5">${escapeHtml(h.item_title)}</span>` : ''}
                    ${h.details ? `<span class="text-slate-500 text-[10px] ml-1.5">${escapeHtml(h.details)}</span>` : ''}
                </div>
                <span class="text-slate-500 text-[10px] shrink-0">${escapeHtml(h.timestamp)}</span>
            </div>
        `).join('') || '<p class="text-xs text-slate-500">No activity recorded yet.</p>';
    } catch (e) {}
}

function exportJSON() {
    const blob = new Blob([JSON.stringify(mediaItems, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'MediaVault_Backup.json';
    a.click();
    showToast('Exported JSON backup', 'success');
}

function exportExcel() {
    const ws = XLSX.utils.json_to_sheet(mediaItems.map(i => ({
        ID: i.id, Type: i.type, Title: i.title, AlternateTitles: i.altTitles,
        Status: i.status, Progress: i.progress, Total: i.total, Unit: i.progress_unit || 'episodes',
        Score: i.score || 0, Rewatches: i.rewatch_count || 0, Season: i.release_season || '', Year: i.season_year || '',
        Notes: i.notes || '', AdaptationNote: i.adaptation_note || '',
        Genres: (i.genres || []).join(', '), Tags: (i.custom_tags || []).join(', '), ThumbnailURL: i.thumbnail,
        Links: i.links, Description: i.description, Shared: i.is_shared ? 'Yes' : 'No'
    })));
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, "MediaVault");
    XLSX.writeFile(wb, 'MediaVault_Export.xlsx');
    showToast('Exported Excel', 'success');
}

async function triggerAdminDBSnapshot() {
    const res = await apiFetch('/api/admin/backup', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({}) });
    const data = await res.json();
    if (res.ok && data.success) {
        await refreshUsersModalData();
        showToast('Created verified encrypted backup snapshot!', 'success');
    } else {
        showToast(data.error || 'Backup failed', 'error');
    }
}

async function handleFileUpload(e) {
    if (isReadOnlyVault()) return;
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();

    const processParsedBatch = async (batch) => {
        pendingImportItems = batch.filter(i => i && i.title);
        if (!usePythonSQLite) {
            await saveItemsBatchToDB(pendingImportItems);
            await loadItems(); renderApp(); closeDataModal();
            showToast(`Imported ${pendingImportItems.length} items!`, 'success');
            return;
        }
        const res = await apiFetch('/api/items/import-preview', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: pendingImportItems })
        });
        const preview = await res.json();
        const previewBox = document.getElementById('import-preview-box');
        const summaryEl = document.getElementById('import-preview-summary');
        if (previewBox && summaryEl && res.ok) {
            summaryEl.innerHTML = `
                <div class="grid grid-cols-4 gap-2 text-center my-2">
                    <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">New</p><p class="text-sm font-bold text-emerald-400">+${preview.added_count}</p></div>
                    <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Updated</p><p class="text-sm font-bold text-indigo-400">${preview.updated_count}</p></div>
                    <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Conflicts</p><p class="text-sm font-bold text-amber-400">${preview.conflict_count}</p></div>
                    <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Unchanged</p><p class="text-sm font-bold text-slate-400">${preview.unchanged_count}</p></div>
                </div>
                ${preview.conflict_count > 0 ? `<p class="text-[11px] text-amber-300">⚠️ ${preview.conflict_count} entry(s) have existing local notes or ratings. Choose how to handle conflicts below:</p>` : `<p class="text-[11px] text-emerald-300">✓ Ready to import cleanly with automatic rollback snapshot.</p>`}
            `;
            previewBox.classList.remove('hidden');
        }
    };

    if (file.name.toLowerCase().endsWith('.json')) {
        reader.onload = async (ev) => {
            try {
                const arr = JSON.parse(ev.target.result);
                if (Array.isArray(arr)) await processParsedBatch(arr);
            } catch (err) { showToast('Invalid JSON file', 'error'); }
        };
        reader.readAsText(file);
    } else {
        reader.onload = async (ev) => {
            try {
                const wb = XLSX.read(new Uint8Array(ev.target.result), { type: 'array' });
                const rows = XLSX.utils.sheet_to_json(wb.Sheets[wb.SheetNames[0]]);
                const batch = rows.filter(r => r.Title || r.title).map((r, idx) => ({
                    id: r.ID || r.id || (`imp-${Date.now()}-${idx}`),
                    type: (r.Type || r.type || currentType).toLowerCase(),
                    title: String(r.Title || r.title).trim(),
                    altTitles: String(r.AlternateTitles || r.altTitles || '').trim(),
                    thumbnail: r.ThumbnailURL || r.thumbnail || '',
                    status: r.Status || r.status || 'Watching',
                    progress: parseInt(r.Progress || r.progress || 0),
                    total: parseInt(r.Total || r.total || 0),
                    progress_unit: r.Unit || r.progress_unit || 'episodes',
                    score: parseInt(r.Score || r.score || 0),
                    rewatch_count: parseInt(r.Rewatches || r.rewatch_count || 0),
                    release_season: String(r.Season || r.release_season || '').toUpperCase(),
                    season_year: parseInt(r.Year || r.season_year || 0),
                    notes: String(r.Notes || r.notes || '').trim(),
                    adaptation_note: String(r.AdaptationNote || r.adaptation_note || '').trim(),
                    genres: r.Genres ? String(r.Genres).split(',').map(g => g.trim()) : [],
                    custom_tags: r.Tags ? String(r.Tags).split(',').map(t => t.trim()) : [],
                    links: r.Links || r.links || '',
                    description: r.Description || r.description || '',
                    is_shared: String(r.Shared || '').toLowerCase() === 'yes'
                }));
                await processParsedBatch(batch);
            } catch (err) { showToast('Failed to read spreadsheet', 'error'); }
        };
        reader.readAsArrayBuffer(file);
    }
}

async function confirmApplyImport(conflictMode = 'preserve_local') {
    if (!pendingImportItems.length) return;
    const res = await apiFetch('/api/items/import-apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: pendingImportItems, conflict_mode: conflictMode })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        pendingImportItems = [];
        await loadItems();
        renderApp();
        closeDataModal();
        showToast(`Imported ${data.imported} titles (${conflictMode.replace('_', ' ')})!`, 'success', data.snapshot_id || null);
    } else {
        showToast('Import failed', 'error');
    }
}

// --- 100% LOCAL QR CODE GENERATOR (NO EXTERNAL API.QRSERVER.COM CALLS) ---
function renderQrOrPlaceholder(boxId, url, placeholderHtml) {
    const box = document.getElementById(boxId);
    if (!box) return;
    box.innerHTML = '';
    const safeQrUrl = sanitizeExternalUrl(url, '');
    if (safeQrUrl) {
        const wrapper = document.createElement('div');
        wrapper.className = 'bg-white p-2.5 rounded-xl shadow-md inline-block';
        box.appendChild(wrapper);
        if (typeof QRCode !== 'undefined') {
            new QRCode(wrapper, {
                text: safeQrUrl,
                width: 124,
                height: 124,
                colorDark: '#0f172a',
                colorLight: '#ffffff',
                correctLevel: QRCode.CorrectLevel.M
            });
        } else {
            wrapper.className = 'w-36 h-36 rounded-xl border border-slate-800 bg-slate-900/50 flex items-center justify-center p-3 text-center text-[11px] text-amber-400 leading-relaxed';
            wrapper.textContent = 'Local QR library (/static/vendor/qrcode.min.js) unavailable.';
        }
    } else {
        box.innerHTML = `
            <div class="w-36 h-36 rounded-xl border border-slate-800 bg-slate-900/50 flex items-center justify-center p-3 text-center text-[11px] text-slate-500 leading-relaxed">
                ${placeholderHtml}
            </div>
        `;
    }
}

async function openNetworkModal() {
    document.getElementById('network-modal').classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();
    try {
        const res = await apiFetch('/api/network-info', { cache: 'no-store' });
        if (!res.ok) return;
        const info = await res.json();

        const titleEl = document.getElementById('sqlite-status-title');
        const descEl = document.getElementById('sqlite-status-desc');
        if (titleEl && descEl) {
            if (info.lan_mode) {
                titleEl.innerText = `SQLite Server Active — LAN & Tailscale HTTPS Mode (Port ${info.port})`;
                descEl.innerText = `Serving encrypted HTTPS over Wi-Fi (${info.lan_ip || 'active'}) and Tailscale.`;
            } else {
                titleEl.innerText = `SQLite Server Active — Local-Only Mode (127.0.0.1:${info.port})`;
                descEl.innerText = `Listening only on this laptop (127.0.0.1). Run 'python app.py --lan' to serve over Wi-Fi & Tailscale IP.`;
            }
        }

        const lanBadge = document.getElementById('lan-badge');
        document.getElementById('lan-url-input').value = info.lan_url || 'Run: python app.py --lan';
        if (info.lan_url) {
            if (lanBadge) {
                lanBadge.innerText = 'HOSTING ACTIVE';
                lanBadge.className = 'inline-block px-2 py-0.5 text-[10px] font-bold uppercase bg-emerald-500/20 text-emerald-400 border border-emerald-500/30 rounded';
            }
            renderQrOrPlaceholder('lan-qr-box', info.lan_url, '');
        } else {
            if (lanBadge) {
                lanBadge.innerText = 'DISABLED (RUN --LAN)';
                lanBadge.className = 'inline-block px-2 py-0.5 text-[10px] font-bold uppercase bg-slate-800 text-slate-400 rounded';
            }
            renderQrOrPlaceholder('lan-qr-box', null, 'Disabled in Local-Only mode.<br>Use python app.py --lan');
        }

        const tsIpBadge = document.getElementById('ts-ip-badge');
        document.getElementById('tailscale-url-input').value = info.tailscale_ip_url || 'Run: python app.py --lan';
        if (info.tailscale_ip_url) {
            if (tsIpBadge) {
                tsIpBadge.innerText = 'HOSTING ACTIVE';
                tsIpBadge.className = 'inline-block px-2 py-0.5 text-[10px] font-bold uppercase bg-indigo-500/20 text-indigo-400 border border-indigo-500/30 rounded';
            }
            renderQrOrPlaceholder('tailscale-qr-box', info.tailscale_ip_url, '');
        } else {
            if (tsIpBadge) {
                tsIpBadge.innerText = 'DISABLED (RUN --LAN)';
                tsIpBadge.className = 'inline-block px-2 py-0.5 text-[10px] font-bold uppercase bg-slate-800 text-slate-400 rounded';
            }
            renderQrOrPlaceholder('tailscale-qr-box', null, 'Requires python<br>app.py --lan');
        }

        const tsServeBadge = document.getElementById('ts-serve-badge');
        const tsDnsLabel = document.getElementById('ts-serve-dns-label');
        document.getElementById('ts-serve-url-input').value = info.tailscale_serve_url || `Run: tailscale serve --bg ${info.port}`;
        if (info.tailscale_serve_url) {
            if (tsServeBadge) {
                tsServeBadge.innerText = 'HOSTING ACTIVE';
                tsServeBadge.className = 'inline-block px-2 py-0.5 text-[10px] font-bold uppercase bg-sky-500/20 text-sky-400 border border-sky-500/30 rounded';
            }
            if (tsDnsLabel) tsDnsLabel.innerText = `Hosting active on: ${info.tailscale_serve_url}`;
            renderQrOrPlaceholder('ts-serve-qr-box', info.tailscale_serve_url, '');
        } else {
            if (tsServeBadge) {
                tsServeBadge.innerText = 'NOT HOSTING';
                tsServeBadge.className = 'inline-block px-2 py-0.5 text-[10px] font-bold uppercase bg-slate-800 text-slate-400 rounded';
            }
            if (tsDnsLabel) tsDnsLabel.innerText = `Command: tailscale serve --bg ${info.port}`;
            renderQrOrPlaceholder('ts-serve-qr-box', null, `Click 'Start tailscale serve --bg' below`);
        }
    } catch (e) {}
}

function closeNetworkModal() { document.getElementById('network-modal').classList.add('hidden'); }

async function toggleTailscaleServeFromUI(action = 'start') {
    const res = await apiFetch('/api/tailscale-serve', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action })
    });
    const data = await res.json();
    if (res.ok && data.success) { showToast(data.message, 'success'); openNetworkModal(); }
    else showToast(data.error || 'Failed', 'error');
}


// --- DECLARATIVE EVENT LISTENERS & UNIVERSAL MODAL CLOSE HANDLER ---
let declarativeEventsBound = false;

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

function closeModalById(modalId) {
    const el = document.getElementById(modalId);
    if (!el) return;
    el.classList.add('hidden');
    if (modalId === 'detail-modal') {
        activeDetailItem = null;
    }
}

function bindDeclarativeIndexEvents() {
    if (declarativeEventsBound) return;
    declarativeEventsBound = true;

    const loginForm = document.getElementById('login-form');
    if (loginForm) loginForm.addEventListener('submit', handleLoginSubmit);

    const setupForm = document.getElementById('first-run-setup-form');
    if (setupForm) setupForm.addEventListener('submit', handleFirstRunSetupSubmit);

    const searchInput = document.getElementById('search-input');
    if (searchInput) {
        searchInput.addEventListener('input', (e) => handleSearch(e.target.value));
    }

    const vaultOwnerSelect = document.getElementById('vault-owner-select');
    if (vaultOwnerSelect) {
        vaultOwnerSelect.addEventListener('change', (e) => switchVaultOwner(e.target.value));
    }

    const sortBySelect = document.getElementById('sort-by-select');
    if (sortBySelect) {
        sortBySelect.addEventListener('change', (e) => changeSortBy(e.target.value));
    }

    const groupBySelect = document.getElementById('group-by-select');
    if (groupBySelect) {
        groupBySelect.addEventListener('change', (e) => changeGroupBy(e.target.value));
    }

    document.addEventListener('click', (e) => {
        // 1. Close sub-window when clicking on the blank backdrop space outside the modal card
        if (e.target && e.target.id && ALL_MODAL_IDS.includes(e.target.id)) {
            closeModalById(e.target.id);
            return;
        }

        // 2. Close sub-window when clicking any modal 'X' / 'Close' / 'Cancel' button
        const modalCloseBtn = e.target.closest(
            '[data-close-modal], button[onclick*="closeNotificationsModal"], button[onclick*="closeUsersModal"], button[onclick*="closeAniListModal"], button[onclick*="closeNetworkModal"], button[onclick*="closeCalendarModal"], button[onclick*="closeStatsModal"], button[onclick*="closeEditModal"], button[onclick*="closeDetailModal"], button[onclick*="closeApiSearchModal"], button[onclick*="closeDataModal"]'
        );
        if (modalCloseBtn) {
            const parentModal = modalCloseBtn.closest(ALL_MODAL_IDS.map(id => `#${id}`).join(', '));
            if (parentModal) {
                e.preventDefault();
                closeModalById(parentModal.id);
                return;
            }
        }

        const spoilerEl = e.target.closest('[data-spoiler-toggle]');
        if (spoilerEl) {
            e.stopPropagation();
            spoilerEl.classList.toggle('blur-sm');
            return;
        }

        const switchTypeBtn = e.target.closest('[data-switch-type]');
        if (switchTypeBtn) {
            const targetType = switchTypeBtn.getAttribute('data-switch-type');
            if (targetType) {
                switchType(targetType);
                closeSidebarOnMobile();
            }
            return;
        }

        const viewModeBtn = e.target.closest('[data-view-mode]');
        if (viewModeBtn) {
            const mode = viewModeBtn.getAttribute('data-view-mode');
            if (mode) setViewMode(mode);
            return;
        }

        const bulkStatusBtn = e.target.closest('[data-bulk-status]');
        if (bulkStatusBtn) {
            const st = bulkStatusBtn.getAttribute('data-bulk-status');
            const lbl = bulkStatusBtn.getAttribute('data-bulk-label') || 'Bulk update';
            if (st) executeBulkAction({ status: st }, lbl);
            return;
        }

        const bulkFlagBtn = e.target.closest('[data-bulk-flag]');
        if (bulkFlagBtn) {
            const flag = bulkFlagBtn.getAttribute('data-bulk-flag');
            const lbl = bulkFlagBtn.getAttribute('data-bulk-label') || 'Bulk update';
            if (flag) executeBulkAction({ [flag]: true }, lbl);
            return;
        }

        const actionEl = e.target.closest('[data-action]');
        if (!actionEl) return;
        const action = actionEl.getAttribute('data-action');

        switch (action) {
            case 'toggle-sidebar':
                toggleSidebar();
                break;
            case 'open-calendar':
                closeSidebarOnMobile();
                openCalendarModal();
                break;
            case 'quick-capture-inbox':
                closeSidebarOnMobile();
                quickCaptureToInbox();
                break;
            case 'spin-wheel':
                closeSidebarOnMobile();
                spinTheWheel();
                break;
            case 'run-deduplication':
                closeSidebarOnMobile();
                runVaultDeduplication();
                break;
            case 'open-users':
                closeSidebarOnMobile();
                openUsersModal();
                break;
            case 'open-api-search':
                closeSidebarOnMobile();
                if (typeof openApiSearchModal === 'function') openApiSearchModal();
                break;
            case 'open-edit':
                closeSidebarOnMobile();
                openEditModal();
                break;
            case 'open-sync-settings':
                closeSidebarOnMobile();
                if (typeof openSyncSettingsModal === 'function') openSyncSettingsModal();
                break;
            case 'sync-sqlite':
                closeSidebarOnMobile();
                syncToSQLite();
                break;
            case 'open-stats':
                closeSidebarOnMobile();
                openStatsModal();
                break;
            case 'open-network':
                closeSidebarOnMobile();
                openNetworkModal();
                break;
            case 'open-data':
                closeSidebarOnMobile();
                openDataModal();
                break;
            case 'toggle-theme':
                toggleTheme();
                break;
            case 'lock-session':
                lockVaultSession();
                break;
            case 'copy-all-shared':
                copyAllSharedToMyVault();
                break;
            case 'switch-vault-me':
                switchVaultOwner('me');
                break;
            case 'clear-search':
                clearSearchInput();
                break;
            case 'toggle-bulk-mode':
                toggleBulkSelectMode();
                break;
            case 'toggle-guest-mode':
                toggleGuestMode();
                break;
            case 'open-notifications':
                openNotificationsModalView(actionEl.getAttribute('data-notif-tab') || 'all');
                break;
            case 'bulk-select-all':
                selectAllFilteredForBulk();
                break;
            case 'toggle-genre-match-mode':
                toggleGenreMatchMode();
                break;
            case 'clear-genres':
                clearGenreFilters();
                break;
            default:
                break;
        }
    });
}


// --- KEYBOARD SHORTCUTS (/, N, G, ESC) ---
window.addEventListener('keydown', (e) => {
    const tag = (e.target.tagName || '').toLowerCase();
    const isTyping = tag === 'input' || tag === 'textarea' || tag === 'select' || e.target.isContentEditable;

    if (e.key === 'Escape') {
        ['detail-modal', 'edit-modal', 'api-modal', 'data-modal', 'stats-modal', 'calendar-modal', 'notifications-modal', 'users-modal', 'anilist-modal', 'network-modal'].forEach(mid => {
            const el = document.getElementById(mid);
            if (el && !el.classList.contains('hidden')) el.classList.add('hidden');
        });
        return;
    }
    if (isTyping) return;
    if (e.key === '/') {
        e.preventDefault();
        const sIn = document.getElementById('search-input');
        if (sIn) sIn.focus();
    } else if (e.key === 'n' || e.key === 'N') {
        e.preventDefault();
        openEditModal();
    } else if (e.key === 'g' || e.key === 'G') {
        e.preventDefault();
        toggleGuestMode();
    }
});

window.onload = async () => {
    initTheme();
    bindDeclarativeIndexEvents();
    await loadHtmlPartials();
    applySidebarState();
    await initDB();
    await checkPythonBackend();
    if (!usePythonSQLite || currentUser) {
        await loadItems();
        switchType(currentType);
        if (typeof refreshOAuthStatusBadges === 'function') refreshOAuthStatusBadges();
    } else {
        switchType(currentType);
    }

    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.get('oauth_success')) {
        const prov = urlParams.get('oauth_success').toUpperCase();
        await checkPythonBackend();
        showToast(`${prov} OAuth Connected! Token encrypted and saved to SQLite.`, 'success');
        if (typeof refreshOAuthStatusBadges === 'function') refreshOAuthStatusBadges();
        window.history.replaceState({}, document.title, window.location.pathname);
    } else if (urlParams.get('oauth_error')) {
        showToast(`OAuth Error: ${urlParams.get('oauth_error')}`, 'error');
        window.history.replaceState({}, document.title, window.location.pathname);
    }
};

window.addEventListener('message', async (event) => {
    if (event.origin !== window.location.origin) return;
    if (event.data && event.data.type === 'OAUTH_SUCCESS') {
        const prov = String(event.data.provider || '').toUpperCase();
        await checkPythonBackend();
        showToast(`${prov} OAuth Connected Successfully!`, 'success');
        if (typeof refreshOAuthStatusBadges === 'function') {
            await refreshOAuthStatusBadges();
        }
        const aniModal = document.getElementById('anilist-modal');
        if (aniModal && !aniModal.classList.contains('hidden') && typeof openSyncSettingsModal === 'function') {
            openSyncSettingsModal();
        }
    }
});