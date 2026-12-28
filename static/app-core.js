// ============================================================================
// MediaVault Pro — Core UI, Multi-User, Selective Sharing & Storage (app-core.js)
// ============================================================================

let isSidebarExpanded = false;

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

const MANGA_STATUSES = ['Reading', 'Completed', 'On Hold', 'Dropped', 'Plan to Read'];
const WATCH_STATUSES = ['Watching', 'Completed', 'On Hold', 'Dropped', 'Plan to Watch'];

function getStatusesForType(type) {
    return type === 'manga' ? MANGA_STATUSES : WATCH_STATUSES;
}

let currentType = 'manga';
let currentViewMode = 'grid';
let currentGroupBy = 'status';
let currentStatusFilter = 'ALL';
let searchQuery = '';
let searchDebounceTimer = null;
const progressSaveTimers = {};
const anilistDetailsCache = new Map();
let mediaItems = [];
let db = null;
let usePythonSQLite = false;
let activeDetailItem = null;

// Multi-User & OAuth State
let currentUser = null;
let currentVaultOwner = 'me';
let sharedUsersCache = [];
let userSettingsCache = {};
let serverOAuthConfigCache = {};

function getSessionToken() {
    return localStorage.getItem('mediavault_session_token') || '';
}

function setSessionToken(token) {
    if (token) localStorage.setItem('mediavault_session_token', token);
    else localStorage.removeItem('mediavault_session_token');
}

async function apiFetch(url, options = {}) {
    const headers = {
        'X-Requested-With': 'MediaVault',
        'X-Session-Token': getSessionToken(),
        ...(options.headers || {})
    };
    return fetch(url, { ...options, headers });
}

function isReadOnlyVault() {
    return usePythonSQLite && currentVaultOwner !== 'me' && currentUser && currentVaultOwner !== currentUser.id;
}

// --- DARK / LIGHT THEME ---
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
    lucide.createIcons();
}

function escapeHtml(str) {
    if (!str) return '';
    return String(str).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#039;');
}
function escapeJsString(str) {
    if (!str) return '';
    return String(str).replace(/\\/g, '\\\\').replace(/'/g, "\\'").replace(/"/g, '\\"');
}

function showToast(message, type = 'info') {
    const container = document.getElementById('toast-container');
    if (!container) return;
    const toast = document.createElement('div');
    const bg = type === 'success' ? 'bg-emerald-600' : (type === 'error' ? 'bg-red-600' : 'bg-indigo-600');
    toast.className = `px-4 py-3 rounded-xl shadow-xl text-xs font-semibold !text-white transition-all transform translate-y-2 opacity-0 ${bg}`;
    toast.innerHTML = escapeHtml(message);
    container.appendChild(toast);
    requestAnimationFrame(() => toast.classList.remove('translate-y-2', 'opacity-0'));
    setTimeout(() => { toast.classList.add('opacity-0', 'translate-y-2'); setTimeout(() => toast.remove(), 300); }, 3500);
}

function copyToClipboard(text) {
    if (!text) return;
    const el = document.createElement('textarea');
    el.value = text;
    document.body.appendChild(el);
    el.select();
    document.execCommand('copy');
    document.body.removeChild(el);
    showToast('Copied to clipboard!', 'success');
}

// --- MULTI-USER AUTHENTICATION & LOCKING ---
function showLockOverlay(errorText = '') {
    const overlay = document.getElementById('auth-lock-overlay');
    const errEl = document.getElementById('login-error-msg');
    if (errEl) {
        if (errorText) {
            errEl.innerText = errorText;
            errEl.classList.remove('hidden');
        } else {
            errEl.classList.add('hidden');
        }
    }
    if (overlay) overlay.classList.remove('hidden');
    lucide.createIcons();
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
        setSessionToken(data.token);
        currentUser = data.user;
        userSettingsCache = data.settings || {};
        sharedUsersCache = data.shared_users || [];
        serverOAuthConfigCache = data.server_oauth_config || {};
        currentVaultOwner = 'me';
        document.getElementById('login-password').value = '';
        hideLockOverlay();
        updateUserUIHeader();
        await loadItems();
        renderApp();
        if (typeof refreshOAuthStatusBadges === 'function') refreshOAuthStatusBadges();
        showToast(`Unlocked ${currentUser.username}'s Vault!`, 'success');
    } catch (err) {
        errEl.innerText = 'Network error connecting to server';
        errEl.classList.remove('hidden');
    }
}

async function lockVaultSession() {
    if (usePythonSQLite) {
        try { await apiFetch('/api/auth/logout', { method: 'POST' }); } catch (e) {}
    }
    setSessionToken('');
    currentUser = null;
    userSettingsCache = {};
    mediaItems = [];
    closeUsersModal();
    closeSidebarOnMobile();
    renderApp();
    showLockOverlay();
    showToast('Vault locked', 'info');
}

function updateUserUIHeader() {
    const sub = document.getElementById('sidebar-user-subtitle');
    if (sub && currentUser) {
        sub.innerText = `${currentUser.username} (${currentUser.role})`;
    }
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

// --- SELECTIVE LIST SHARING ---
function updateSharedCounterLabel() {
    const counterEl = document.getElementById('shared-items-counter');
    if (!counterEl) return;
    if (isReadOnlyVault()) {
        counterEl.innerText = `${mediaItems.length} shared`;
        return;
    }
    const sharedCount = mediaItems.filter(i => i.is_shared).length;
    counterEl.innerText = `${sharedCount} / ${mediaItems.length}`;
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

// --- USERS, SHARING & ADMIN MODAL ---
async function openUsersModal() {
    if (!usePythonSQLite) {
        showToast('Run python app.py to use Multi-User & List Sharing!', 'error');
        return;
    }
    document.getElementById('users-modal').classList.remove('hidden');
    await refreshUsersModalData();
}

function closeUsersModal() {
    document.getElementById('users-modal').classList.add('hidden');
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

        document.getElementById('profile-username-label').innerText = `${currentUser.username} (${currentUser.role.toUpperCase()})`;
        document.getElementById('share-my-list-checkbox').checked = !!currentUser.share_list;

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
                    <button onclick="closeUsersModal(); switchVaultOwner('${escapeJsString(u.id)}');" class="px-3 py-1.5 bg-purple-600 hover:bg-purple-500 !text-white rounded-lg text-xs font-semibold">
                        View Shared List
                    </button>
                </div>
            `).join('');
        }

        const adminSec = document.getElementById('admin-management-section');
        const adminList = document.getElementById('admin-users-list');
        if (currentUser.role === 'admin' && data.all_users) {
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
                            <button onclick="adminResetUserPassword('${escapeJsString(u.id)}', '${escapeJsString(u.username)}')" class="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg text-[11px] font-medium">Reset PIN/Pass</button>
                            ${!isSelf ? `
                                <button onclick="adminToggleUserLock('${escapeJsString(u.id)}', ${!u.is_locked})" class="px-2.5 py-1 ${u.is_locked ? 'bg-emerald-600/20 text-emerald-300' : 'bg-amber-500/20 text-amber-300'} rounded-lg text-[11px] font-semibold">
                                    ${u.is_locked ? 'Unlock' : 'Lock'}
                                </button>
                                <button onclick="adminDeleteUser('${escapeJsString(u.id)}', '${escapeJsString(u.username)}')" class="px-2.5 py-1 bg-red-500/20 text-red-300 rounded-lg text-[11px] font-semibold">Delete</button>
                            ` : `<span class="text-[10px] text-slate-500 px-2">Current Admin</span>`}
                        </div>
                    </div>
                `;
            }).join('');
        } else {
            adminSec.classList.add('hidden');
        }
        lucide.createIcons();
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

async function changeOwnPassword() {
    const newPw = document.getElementById('self-new-password').value;
    if (!newPw || newPw.length < 3) {
        showToast('Password/PIN must be at least 3 characters', 'error');
        return;
    }
    const res = await apiFetch('/api/users/preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ new_password: newPw })
    });
    if (res.ok) {
        document.getElementById('self-new-password').value = '';
        showToast('Password / PIN updated!', 'success');
    }
}

async function adminCreateUser(e) {
    e.preventDefault();
    const username = document.getElementById('admin-new-username').value.trim();
    const password = document.getElementById('admin-new-password').value;
    const role = document.getElementById('admin-new-role').value;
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
    const newPw = prompt(`Enter new Password / PIN for '${username}' (min 3 chars):`);
    if (!newPw) return;
    const res = await apiFetch('/api/admin/users', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'reset_password', user_id: userId, new_password: newPw })
    });
    if (res.ok) {
        showToast(`Password reset for '${username}'!`, 'success');
        await refreshUsersModalData();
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
        const req = indexedDB.open('MediaVaultProDB_v2', 1);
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
    try {
        const res = await apiFetch('/api/status', { cache: 'no-store' });
        if (res.ok) {
            const data = await res.json();
            usePythonSQLite = true;
            if (badge) badge.innerText = 'SQLite Connected';
            if (!data.authenticated) {
                showLockOverlay();
                return true;
            }
            currentUser = data.user;
            userSettingsCache = data.settings || {};
            sharedUsersCache = data.shared_users || [];
            serverOAuthConfigCache = data.server_oauth_config || {};
            hideLockOverlay();
            updateUserUIHeader();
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
        const res = await apiFetch(`/api/items?owner_id=${encodeURIComponent(ownerParam)}`, { cache: 'no-store' });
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

async function deleteItemFromDB(id) {
    if (isReadOnlyVault()) return;
    if (usePythonSQLite) {
        await apiFetch(`/api/items/${encodeURIComponent(id)}`, { method: 'DELETE' });
        return;
    }
    return new Promise((resolve) => {
        if (!db) return resolve();
        const req = db.transaction('media', 'readwrite').objectStore('media').delete(id);
        req.onsuccess = () => resolve();
    });
}

async function loadItems() {
    mediaItems = await getAllItemsFromDB();
    updateCounts();
    updateSharedCounterLabel();
}

async function syncToSQLite() {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    await saveItemsBatchToDB(mediaItems);
    await loadItems();
    renderApp();
    showToast(`Synced ${mediaItems.length} items to SQLite DB!`, 'success');
}

// --- LIBRARY TYPE SWITCHER & RENDERER ---
function switchType(type) {
    currentType = type;
    currentStatusFilter = 'ALL';
    const types = ['anime', 'manga', 'movie', 'tv', 'kdrama'];
    const activeColors = {
        anime: 'bg-indigo-600 !text-white shadow-md',
        manga: 'bg-purple-600 !text-white shadow-md',
        movie: 'bg-rose-600 !text-white shadow-md',
        tv: 'bg-amber-600 !text-white shadow-md',
        kdrama: 'bg-emerald-600 !text-white shadow-md',
    };
    const alignClasses = isSidebarExpanded ? 'justify-start px-3' : 'justify-center md:justify-center px-2.5';

    types.forEach(t => {
        const btn = document.getElementById(`tab-btn-${t}`);
        if (!btn) return;
        if (t === type) {
            btn.className = `type-nav-btn w-full flex items-center ${alignClasses} gap-3 py-2.5 rounded-xl text-xs font-semibold ${activeColors[t]} transition-all relative group`;
        } else {
            btn.className = `type-nav-btn w-full flex items-center ${alignClasses} gap-3 py-2.5 rounded-xl text-xs font-medium text-slate-400 hover:bg-slate-800 hover:text-white transition-all relative group`;
        }
    });
    renderStatusTabs();
    renderApp();
}

function renderStatusTabs() {
    const container = document.getElementById('status-tabs-container');
    if (!container) return;
    const statuses = ['ALL', ...getStatusesForType(currentType)];
    container.innerHTML = statuses.map(s => {
        const isActive = currentStatusFilter === s;
        const activeClass = isActive
            ? 'bg-indigo-600 !text-white font-bold shadow'
            : 'bg-slate-900 text-slate-400 hover:text-white border border-slate-800';
        return `<button onclick="setStatusFilter('${s}')" class="px-3.5 py-1.5 rounded-xl text-xs whitespace-nowrap ${activeClass}">${s === 'ALL' ? 'All' : s}</button>`;
    }).join('');
}

function setStatusFilter(s) { currentStatusFilter = s; renderStatusTabs(); renderApp(); }
function handleSearch(val) {
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => { searchQuery = val.trim().toLowerCase(); renderApp(); }, 150);
}
function changeGroupBy(val) { currentGroupBy = val; renderApp(); }
function setViewMode(mode) { currentViewMode = mode; renderApp(); }

function updateCounts() {
    ['anime', 'manga', 'movie', 'tv', 'kdrama'].forEach(t => {
        const el = document.getElementById(`badge-${t}-count`);
        if (el) el.innerText = mediaItems.filter(i => i.type === t).length;
    });
}

function getFilteredItems() {
    return mediaItems.filter(i => {
        if (i.type !== currentType) return false;
        if (currentStatusFilter !== 'ALL' && i.status !== currentStatusFilter) return false;
        if (searchQuery) {
            const matchTitle = i.title?.toLowerCase().includes(searchQuery);
            const matchAlt = i.altTitles?.toLowerCase().includes(searchQuery);
            const matchGenre = (i.genres || []).some(g => g.toLowerCase().includes(searchQuery));
            if (!matchTitle && !matchAlt && !matchGenre) return false;
        }
        return true;
    });
}

function renderApp() {
    const container = document.getElementById('content-container');
    if (!container) return;
    const items = getFilteredItems();
    if (items.length === 0) {
        container.innerHTML = `<div class="text-center py-20 text-slate-500">No items found in this category.</div>`;
        return;
    }
    container.innerHTML = '';
    if (currentGroupBy === 'none') {
        renderGroupBlock(container, 'All', items);
    } else if (currentGroupBy === 'status') {
        getStatusesForType(currentType).forEach(st => {
            const grp = items.filter(i => i.status === st);
            if (grp.length > 0) renderGroupBlock(container, st, grp);
        });
    } else if (currentGroupBy === 'genre') {
        const map = {};
        items.forEach(i => (i.genres && i.genres.length ? i.genres : ['Unassigned']).forEach(g => {
            if (!map[g]) map[g] = [];
            map[g].push(i);
        }));
        Object.keys(map).sort().forEach(g => renderGroupBlock(container, g, map[g]));
    }
    lucide.createIcons();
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
    const safeThumb = escapeHtml(item.thumbnail || 'https://placehold.co/300x450/1e293b/94a3b8?text=No+Cover');
    const readOnly = isReadOnlyVault();
    const isShared = !!item.is_shared;

    card.className = 'group bg-slate-900 border border-slate-800 hover:border-indigo-500 rounded-xl sm:rounded-2xl overflow-hidden shadow flex flex-col cursor-pointer transition-all';
    card.onclick = (e) => { if (!e.target.closest('.no-click')) openDetailModal(item.id); };
    card.innerHTML = `
        <div class="relative aspect-[2/3] w-full bg-slate-950 overflow-hidden">
            <img src="${safeThumb}" loading="lazy" class="w-full h-full object-cover group-hover:scale-105 transition-transform" onerror="this.src='https://placehold.co/300x450/1e293b/94a3b8?text=No+Cover'">
            <span class="absolute top-1 right-1 px-1.5 py-0.5 text-[8px] sm:text-[9px] font-bold uppercase rounded bg-slate-950/80 text-slate-200 border border-slate-800">${escapeHtml(item.status)}</span>
            ${!readOnly ? `
                <button onclick="toggleItemShare('${safeIdJs}')" title="${isShared ? 'Shared' : 'Private'}"
                        class="no-click absolute top-1 left-1 p-1 rounded-md border ${isShared ? 'bg-purple-600/90 !text-white border-purple-400' : 'bg-slate-950/80 text-slate-400 border-slate-800 hover:text-white'}">
                    <i data-lucide="share-2" class="w-3 h-3"></i>
                </button>
            ` : ''}
        </div>
        <div class="p-1.5 sm:p-2.5 flex-1 flex flex-col justify-between space-y-1">
            <div>
                <h3 class="font-bold text-[10px] sm:text-sm text-slate-100 line-clamp-1">${escapeHtml(item.title)}</h3>
                ${item.altTitles ? `<p class="text-[8px] sm:text-xs text-slate-400 font-mono line-clamp-1">${escapeHtml(item.altTitles)}</p>` : ''}
            </div>
            <div class="flex items-center justify-between no-click pt-1 border-t border-slate-800">
                ${readOnly ? `
                    <span class="text-[9px] sm:text-xs font-bold text-indigo-400">${item.progress || 0}/${item.total || '?'}</span>
                    <button onclick="copyByIdToMyVault('${safeIdJs}')" class="px-1.5 py-0.5 bg-purple-600 !text-white rounded text-[9px] font-semibold">+ Copy</button>
                ` : `
                    <div class="flex items-center space-x-1 bg-slate-950 p-0.5 rounded border border-slate-800">
                        <button onclick="adjustProgress('${safeIdJs}', -1)" class="p-0.5 hover:bg-slate-800 text-slate-300 rounded"><i data-lucide="minus" class="w-2.5 h-2.5"></i></button>
                        <span data-progress-id="${safeIdAttr}" class="text-[9px] sm:text-xs font-bold text-indigo-400 px-0.5">${item.progress || 0}/${item.total || '?'}</span>
                        <button onclick="adjustProgress('${safeIdJs}', 1)" class="p-0.5 bg-indigo-600 !text-white rounded"><i data-lucide="plus" class="w-2.5 h-2.5"></i></button>
                    </div>
                `}
            </div>
        </div>
    `;
    return card;
}

function createListItem(item) {
    const row = document.createElement('div');
    const safeIdAttr = escapeHtml(item.id);
    const safeIdJs = escapeJsString(item.id);
    const safeThumb = escapeHtml(item.thumbnail || 'https://placehold.co/100x150/1e293b/94a3b8?text=No+Cover');
    const readOnly = isReadOnlyVault();
    const isShared = !!item.is_shared;

    row.className = 'group bg-slate-900 border border-slate-800 hover:border-indigo-500 rounded-xl p-3 flex items-center justify-between gap-4 cursor-pointer';
    row.onclick = (e) => { if (!e.target.closest('.no-click')) openDetailModal(item.id); };
    row.innerHTML = `
        <div class="flex items-center space-x-3 flex-1 min-w-0">
            <img src="${safeThumb}" loading="lazy" class="w-12 h-16 object-cover rounded border border-slate-800 shrink-0">
            <div class="min-w-0 flex-1">
                <h3 class="font-bold text-sm text-slate-200 truncate">${escapeHtml(item.title)}</h3>
                <p class="text-xs text-slate-400 font-mono truncate">${escapeHtml(item.altTitles || '')}</p>
            </div>
        </div>
        <div class="flex items-center space-x-2 no-click">
            ${!readOnly ? `
                <button onclick="toggleItemShare('${safeIdJs}')" class="p-1.5 rounded-lg border ${isShared ? 'bg-purple-600/20 text-purple-300 border-purple-500/40' : 'bg-slate-950 text-slate-500 border-slate-800'}">
                    <i data-lucide="share-2" class="w-3.5 h-3.5"></i>
                </button>
            ` : ''}
            <span class="text-xs px-2 py-1 rounded bg-slate-950 text-slate-300 border border-slate-800">${escapeHtml(item.status)}</span>
            <div class="flex items-center space-x-1 bg-slate-950 p-1 rounded border border-slate-800">
                <button onclick="adjustProgress('${safeIdJs}', -1)" class="p-1 text-slate-300"><i data-lucide="minus" class="w-3 h-3"></i></button>
                <span data-progress-id="${safeIdAttr}" class="text-xs font-bold text-indigo-400 px-2">${item.progress || 0}/${item.total || '?'}</span>
                <button onclick="adjustProgress('${safeIdJs}', 1)" class="p-1 bg-indigo-600 !text-white rounded"><i data-lucide="plus" class="w-3 h-3"></i></button>
            </div>
        </div>
    `;
    return row;
}

function adjustProgress(id, delta) {
    if (isReadOnlyVault()) return;
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    item.progress = Math.max(0, (parseInt(item.progress) || 0) + delta);
    document.querySelectorAll('[data-progress-id]').forEach(el => {
        if (el.getAttribute('data-progress-id') === String(id)) {
            el.textContent = `${item.progress || 0}/${item.total || '?'}`;
        }
    });
    if (activeDetailItem && activeDetailItem.id === id) {
        document.getElementById('detail-progress').innerText = item.progress;
    }
    clearTimeout(progressSaveTimers[id]);
    progressSaveTimers[id] = setTimeout(() => saveItemToDB(item), 300);
}

// --- STATS MODAL ---
function openStatsModal() {
    document.getElementById('stat-total-anime').innerText = mediaItems.filter(i => i.type === 'anime').length;
    document.getElementById('stat-total-manga').innerText = mediaItems.filter(i => i.type === 'manga').length;
    document.getElementById('stat-total-movies').innerText = mediaItems.filter(i => i.type === 'movie').length;
    document.getElementById('stat-total-tv').innerText = mediaItems.filter(i => i.type === 'tv').length;
    document.getElementById('stat-total-kdrama').innerText = mediaItems.filter(i => i.type === 'kdrama').length;

    const stCounts = {};
    mediaItems.forEach(i => { stCounts[i.status] = (stCounts[i.status] || 0) + 1; });
    document.getElementById('stat-status-breakdown').innerHTML = Object.entries(stCounts).map(([st, cnt]) => `
        <div class="bg-slate-900 p-3 rounded-lg border border-slate-800">
            <p class="text-[11px] text-slate-400">${escapeHtml(st)}</p>
            <p class="text-lg font-bold text-white mt-0.5">${cnt}</p>
        </div>
    `).join('') || '<p class="text-xs text-slate-500">No data</p>';

    const genreCounts = {};
    mediaItems.forEach(i => (i.genres || []).forEach(g => { genreCounts[g] = (genreCounts[g] || 0) + 1; }));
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

    document.getElementById('detail-img').src = item.thumbnail || 'https://placehold.co/200x300';
    document.getElementById('detail-title').innerText = item.title;
    const altC = document.getElementById('detail-alt-container');
    if (item.altTitles) {
        altC.classList.remove('hidden');
        document.getElementById('detail-alt-titles').innerText = item.altTitles;
    } else {
        altC.classList.add('hidden');
    }

    document.getElementById('copy-title-btn').onclick = () => copyToClipboard(item.title);
    document.getElementById('detail-description').innerText = item.description || 'No description available.';
    document.getElementById('detail-type-badge').innerText = item.type;
    document.getElementById('detail-status-badge').innerText = item.status;
    refreshDetailShareBadge(item);

    document.getElementById('detail-progress').innerText = item.progress || 0;
    document.getElementById('detail-total').innerText = item.total || '?';
    document.getElementById('detail-unit-label').innerText = item.type === 'manga' ? 'chapters' : 'episodes';

    document.getElementById('detail-btn-minus').onclick = () => adjustProgress(item.id, -1);
    document.getElementById('detail-btn-plus').onclick = () => adjustProgress(item.id, 1);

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
        return `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" class="px-3 py-1.5 bg-slate-950 border border-slate-800 text-indigo-400 rounded text-xs flex items-center gap-1"><i data-lucide="external-link" class="w-3.5 h-3.5"></i> ${escapeHtml(name)}</a>`;
    }).join('') : '<span class="text-xs text-slate-500">No links</span>';

    document.getElementById('detail-delete-btn').onclick = async () => {
        await deleteItemFromDB(item.id);
        await loadItems();
        renderApp();
        closeDetailModal();
        showToast('Deleted entry from vault', 'info');
    };
    document.getElementById('detail-edit-btn').onclick = () => { closeDetailModal(); openEditModal(item.id); };
    document.getElementById('detail-sync-anilist-btn').onclick = () => syncSingleToAniList(item);
    document.getElementById('detail-sync-mal-btn').onclick = () => syncSingleToMAL(item);
    document.getElementById('detail-sync-simkl-btn').onclick = () => syncSingleToSimkl(item);
    document.getElementById('detail-sync-trakt-btn').onclick = () => syncSingleToTrakt(item);

    switchDetailTab('overview');
    document.getElementById('detail-modal').classList.remove('hidden');
    lucide.createIcons();
    if (item.anilistId && typeof fetchAniListDetails === 'function') fetchAniListDetails(item.anilistId);
}

function closeDetailModal() { document.getElementById('detail-modal').classList.add('hidden'); activeDetailItem = null; }

function switchDetailTab(tab) {
    ['overview', 'characters', 'staff', 'stats'].forEach(t => {
        const el = document.getElementById(`detail-tab-${t}`);
        const btn = document.getElementById(`detail-tab-btn-${t}`);
        if (t === tab) {
            el.classList.remove('hidden');
            btn.className = "px-4 py-2.5 text-xs font-semibold text-indigo-400 border-b-2 border-indigo-500";
        } else {
            el.classList.add('hidden');
            btn.className = "px-4 py-2.5 text-xs font-semibold text-slate-400 hover:text-white";
        }
    });
}

function populateEditStatusOptions(type, selectedStatus = null) {
    const sSel = document.getElementById('edit-status');
    const statuses = getStatusesForType(type);
    sSel.innerHTML = statuses.map(s => `<option value="${s}">${s}</option>`).join('');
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
            document.getElementById('edit-genres').value = (item.genres || []).join(', ');
            document.getElementById('edit-links').value = item.links || '';
            document.getElementById('edit-description').value = item.description || '';
            document.getElementById('edit-is-shared').checked = !!item.is_shared;
        }
    } else {
        document.getElementById('edit-modal-heading').innerText = 'Add New Entry';
        document.getElementById('edit-id').value = 'item-' + Date.now();
        document.getElementById('edit-type').value = currentType;
        populateEditStatusOptions(currentType);
        document.getElementById('edit-is-shared').checked = false;
    }
    document.getElementById('edit-modal').classList.remove('hidden');
}
function closeEditModal() { document.getElementById('edit-modal').classList.add('hidden'); }

async function handleSaveItem(e) {
    e.preventDefault();
    const item = {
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
        genres: document.getElementById('edit-genres').value.split(',').map(g => g.trim()).filter(Boolean),
        links: document.getElementById('edit-links').value.trim(),
        description: document.getElementById('edit-description').value.trim(),
        is_shared: document.getElementById('edit-is-shared').checked
    };
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    closeEditModal();
    showToast('Saved to your personal vault!', 'success');
}

// --- BACKUP, EXCEL EXPORT & NETWORK MODAL ---
function openDataModal() { document.getElementById('data-modal').classList.remove('hidden'); }
function closeDataModal() { document.getElementById('data-modal').classList.add('hidden'); }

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
        Status: i.status, Progress: i.progress, Total: i.total,
        Genres: (i.genres || []).join(', '), ThumbnailURL: i.thumbnail,
        Links: i.links, Description: i.description, Shared: i.is_shared ? 'Yes' : 'No'
    })));
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, "MediaVault");
    XLSX.writeFile(wb, 'MediaVault_Export.xlsx');
    showToast('Exported Excel', 'success');
}

async function handleFileUpload(e) {
    if (isReadOnlyVault()) return;
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    if (file.name.toLowerCase().endsWith('.json')) {
        reader.onload = async (ev) => {
            try {
                const arr = JSON.parse(ev.target.result);
                if (Array.isArray(arr)) {
                    await saveItemsBatchToDB(arr.filter(i => i && i.title));
                    await loadItems(); renderApp(); closeDataModal();
                    showToast('Imported JSON backup!', 'success');
                }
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
                    genres: r.Genres ? String(r.Genres).split(',').map(g => g.trim()) : [],
                    links: r.Links || r.links || '',
                    description: r.Description || r.description || '',
                    is_shared: String(r.Shared || '').toLowerCase() === 'yes'
                }));
                await saveItemsBatchToDB(batch);
                await loadItems(); renderApp(); closeDataModal();
                showToast(`Imported ${batch.length} rows!`, 'success');
            } catch (err) { showToast('Failed to read spreadsheet', 'error'); }
        };
        reader.readAsArrayBuffer(file);
    }
}

async function openNetworkModal() {
    document.getElementById('network-modal').classList.remove('hidden');
    try {
        const res = await apiFetch('/api/network-info', { cache: 'no-store' });
        if (!res.ok) return;
        const info = await res.json();
        document.getElementById('lan-url-input').value = info.lan_url || 'Run: python app.py --lan';
        document.getElementById('tailscale-url-input').value = info.tailscale_ip_url || 'Run: python app.py --lan';
        document.getElementById('ts-serve-url-input').value = info.tailscale_serve_url || `Run: tailscale serve --bg ${info.port}`;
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

window.onload = async () => {
    initTheme();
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
        showToast(`${prov} OAuth Connected! Your personal token is now saved.`, 'success');
        window.history.replaceState({}, document.title, window.location.pathname);
    } else if (urlParams.get('oauth_error')) {
        showToast(`OAuth Error: ${urlParams.get('oauth_error')}`, 'error');
        window.history.replaceState({}, document.title, window.location.pathname);
    }
};

window.addEventListener('message', async (event) => {
    if (event.data && event.data.type === 'OAUTH_SUCCESS') {
        const prov = event.data.provider.toUpperCase();
        showToast(`${prov} OAuth Connected Successfully!`, 'success');
        if (typeof refreshOAuthStatusBadges === 'function') {
            await refreshOAuthStatusBadges();
        }
    }
});