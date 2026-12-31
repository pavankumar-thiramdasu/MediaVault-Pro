// ============================================================================
// MediaVault Pro v7.1 — Auth, Sharing, Admin Panel, Offline Wipe, Network UI
// & Delegated Account/Sync Modal Event Router (static/js/account.js)
// ============================================================================

let accountModalEventsBound = false;

function showLockOverlay(errorText = '', isFirstRunSetup = false) {
    const overlay = document.getElementById('auth-lock-overlay');
    const loginForm = document.getElementById('login-form');
    const setupForm = document.getElementById('first-run-setup-form');
    const titleEl = document.getElementById('auth-overlay-title');
    const subEl = document.getElementById('auth-overlay-subtitle');

    if (typeof resetPasswordToggles === 'function') {
        resetPasswordToggles();
    }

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
            body: JSON.stringify({ username, password }),
            timeoutMs: 8000
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            errEl.innerText = data.error || 'Login failed';
            errEl.classList.remove('hidden');
            return;
        }

        usePythonSQLite = true;
        isOfflineMode = false;
        if (typeof stopReconnectPolling === 'function') stopReconnectPolling();

        currentUser = data.user;
        userSettingsCache = data.settings || {};
        sharedUsersCache = data.shared_users || [];
        serverOAuthConfigCache = data.server_oauth_config || {};
        if (typeof appSystemNotifications !== 'undefined') {
            appSystemNotifications = data.notifications || [];
        }
        currentVaultOwner = 'me';

        document.getElementById('login-password').value = '';
        if (typeof resetPasswordToggles === 'function') resetPasswordToggles();

        hideLockOverlay();
        updateUserUIHeader();

        let flushedOfflineCount = 0;
        if (window.MVOffline) {
            window.MVOffline.requestPersistentStorage();
            // Wipe any queued edits that belonged to a different user
            const allQueued = await window.MVOffline.getPendingQueue();
            const foreignIds = allQueued
                .filter((q) => q.userId && q.userId !== String(currentUser.id))
                .map((q) => q.id);
            if (foreignIds.length > 0) {
                await window.MVOffline.removePendingEntries(foreignIds);
            }

            const sameUserPending = await window.MVOffline.getPendingCount(currentUser.id);
            offlinePendingCount = sameUserPending;
            if (sameUserPending > 0 && typeof flushOfflineProgressQueue === 'function') {
                const flushRes = await flushOfflineProgressQueue(false);
                flushedOfflineCount = flushRes.synced || 0;
            }
        }

        if (flushedOfflineCount === 0) {
            await loadItems();
            if (typeof renderApp === 'function') renderApp();
        }
        if (typeof updateOfflineStatusBanner === 'function') updateOfflineStatusBanner();
        if (typeof refreshOAuthStatusBadges === 'function') refreshOAuthStatusBadges();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();

        const syncSuffix = flushedOfflineCount > 0
            ? ` (Synced ${flushedOfflineCount} offline chapter update${flushedOfflineCount === 1 ? '' : 's'}!)`
            : '';
        showToast(`Unlocked ${currentUser.username}'s Vault!${syncSuffix}`, 'success');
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
            body: JSON.stringify({ username, password }),
            timeoutMs: 8000
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            errEl.innerText = data.error || 'Setup failed';
            errEl.classList.remove('hidden');
            return;
        }

        usePythonSQLite = true;
        isOfflineMode = false;
        if (typeof stopReconnectPolling === 'function') stopReconnectPolling();

        currentUser = data.user;
        userSettingsCache = data.settings || {};
        sharedUsersCache = data.shared_users || [];
        serverOAuthConfigCache = data.server_oauth_config || {};
        currentVaultOwner = 'me';

        document.getElementById('setup-password').value = '';
        document.getElementById('setup-password-confirm').value = '';
        if (typeof resetPasswordToggles === 'function') resetPasswordToggles();

        if (window.MVOffline) {
            await window.MVOffline.clearAllOfflineData();
            window.MVOffline.requestPersistentStorage();
        }

        hideLockOverlay();
        updateUserUIHeader();
        await loadItems();
        if (typeof updateOfflineStatusBanner === 'function') updateOfflineStatusBanner();
        if (typeof renderApp === 'function') renderApp();
        showToast(`🎉 Initial Administrator Account Created! Welcome, ${currentUser.username}.`, 'success');
    } catch (err) {
        errEl.innerText = 'Network error connecting to server';
        errEl.classList.remove('hidden');
    }
}

async function lockVaultSession() {
    if (usePythonSQLite && !isOfflineMode) {
        try {
            await apiFetch('/api/auth/logout', { method: 'POST', timeoutMs: 4000 });
        } catch (e) {}
    }

    // Security wipe: clear all offline snapshots, pending queues, adaptation & cover caches
    if (window.MVOffline) {
        await window.MVOffline.clearAllOfflineData();
    }
    isOfflineMode = false;
    offlineLastSyncedAt = 0;
    offlinePendingCount = 0;
    if (typeof stopReconnectPolling === 'function') stopReconnectPolling();

    currentUser = null;
    userSettingsCache = {};
    sharedUsersCache = [];
    mediaItems = [];
    if (typeof appSystemNotifications !== 'undefined') appSystemNotifications = [];
    if (typeof globalReleaseAlerts !== 'undefined') globalReleaseAlerts = [];
    if (typeof refreshSeparateBadgeCounts === 'function') refreshSeparateBadgeCounts();
    closeUsersModal();
    closeSidebarOnMobile();
    if (typeof updateOfflineStatusBanner === 'function') updateOfflineStatusBanner();
    if (typeof renderApp === 'function') renderApp();
    showLockOverlay();
    showToast('Signed out & cleared offline cache', 'info');
}

async function logoutAllDevices() {
    if (isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to revoke sessions on other devices.', 'info');
        return;
    }
    if (!confirm('Sign out of all active sessions across every browser and device?')) return;
    try {
        const res = await apiFetch('/api/auth/logout-all', { method: 'POST', timeoutMs: 6000 });
        if (res.ok) {
            if (window.MVOffline) {
                await window.MVOffline.clearAllOfflineData();
            }
            isOfflineMode = false;
            offlineLastSyncedAt = 0;
            offlinePendingCount = 0;
            if (typeof stopReconnectPolling === 'function') stopReconnectPolling();

            currentUser = null;
            mediaItems = [];
            closeUsersModal();
            if (typeof updateOfflineStatusBanner === 'function') updateOfflineStatusBanner();
            if (typeof renderApp === 'function') renderApp();
            showLockOverlay();
            showToast('Signed out of all devices & cleared offline cache.', 'success');
        }
    } catch (e) {
        showToast('Failed to revoke sessions', 'error');
    }
}

function updateUserUIHeader() {
    const isAdmin = currentUser && currentUser.role === 'admin';
    const sub = document.getElementById('sidebar-user-subtitle');
    if (sub && currentUser) {
        if (isOfflineMode) {
            sub.innerText = `${currentUser.username} • Offline`;
        } else {
            sub.innerText = isAdmin ? `${currentUser.username} (Admin)` : `${currentUser.username}'s Vault`;
        }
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
        const sharedOpts = isOfflineMode
            ? ''
            : sharedUsersCache.map(u => `<option value="${escapeHtml(u.id)}">Shared: ${escapeHtml(u.username)} (${u.item_count || 0} shared)</option>`).join('');
        sel.innerHTML = `<option value="me">My Vault (${escapeHtml(currentUser.username)})</option>${sharedOpts}`;
        sel.value = (!isOfflineMode && (prevVal === 'me' || sharedUsersCache.some(u => u.id === prevVal))) ? prevVal : 'me';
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
    if (isOfflineMode && ownerId && ownerId !== 'me') {
        showToast('Shared vaults require an active connection to your MediaVault server.', 'info');
        currentVaultOwner = 'me';
        updateUserUIHeader();
        return;
    }
    currentVaultOwner = ownerId || 'me';
    updateUserUIHeader();
    await loadItems();
    if (typeof renderApp === 'function') renderApp();
}

// --- SELECTIVE LIST SHARING ---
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
    if (isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to change sharing settings.', 'info');
        return;
    }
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
    if (typeof renderApp === 'function') renderApp();
    if (activeDetailItem && activeDetailItem.id === id && typeof refreshDetailShareBadge === 'function') {
        refreshDetailShareBadge(item);
    }
    showToast(item.is_shared ? `"${item.title}" added to Shared List` : `"${item.title}" set to Private`, 'info');
}

async function bulkShareItems(mode, statusFilter = null) {
    if (isReadOnlyVault()) {
        showToast('Switch back to My Vault first!', 'error');
        return;
    }
    if (isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to update shared titles.', 'info');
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
            if (typeof renderApp === 'function') renderApp();
            await refreshUsersModalData();
            showToast('Updated shared titles!', 'success');
        }
    } catch (e) {
        showToast('Failed to update shared items', 'error');
    }
}

async function copySharedItemToMyVault(item) {
    if (!item || isOfflineMode) return;
    const res = await apiFetch('/api/items/clone', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: [{ ...item, is_shared: false }] })
    });
    if (res.ok) showToast(`Copied "${item.title}" to your Vault!`, 'success');
}

async function copyAllSharedToMyVault() {
    if (!isReadOnlyVault() || mediaItems.length === 0 || isOfflineMode) return;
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

// --- ACCOUNT, SHARING, VERIFIED BACKUPS & ADMIN MODAL ---
async function openUsersModal() {
    if (!usePythonSQLite) {
        showToast('Run python app.py to use Multi-User & List Sharing!', 'error');
        return;
    }
    if (isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to open Account & Admin settings.', 'info');
        return;
    }
    const m = document.getElementById('users-modal');
    if (m) m.classList.remove('hidden');
    await refreshUsersModalData();
}

function closeUsersModal() {
    closeModalById('users-modal');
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

async function triggerAdminDBSnapshot() {
    const res = await apiFetch('/api/admin/backup', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await refreshUsersModalData();
        showToast('Created verified encrypted backup snapshot!', 'success');
    } else {
        showToast(data.error || 'Backup failed', 'error');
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
        if (typeof renderApp === 'function') renderApp();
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
                    <button type="button" data-account-action="view-shared-user" data-user-id="${escapeHtml(u.id)}" class="px-3 py-1.5 bg-purple-600 hover:bg-purple-500 !text-white rounded-lg text-xs font-semibold">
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
                            <button type="button" data-account-action="admin-reset-password" data-user-id="${escapeHtml(u.id)}" data-username="${escapeHtml(u.username)}" class="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-lg text-[11px] font-medium">Reset Password</button>
                            ${!isSelf ? `
                                <button type="button" data-account-action="admin-toggle-lock" data-user-id="${escapeHtml(u.id)}" data-lock="${u.is_locked ? '0' : '1'}" class="px-2.5 py-1 ${u.is_locked ? 'bg-emerald-600/20 text-emerald-300' : 'bg-amber-500/20 text-amber-300'} rounded-lg text-[11px] font-semibold">
                                    ${u.is_locked ? 'Unlock' : 'Lock'}
                                </button>
                                <button type="button" data-account-action="admin-delete-user" data-user-id="${escapeHtml(u.id)}" data-username="${escapeHtml(u.username)}" class="px-2.5 py-1 bg-red-500/20 text-red-300 rounded-lg text-[11px] font-semibold">Delete</button>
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
                            <button type="button" data-account-action="admin-download-backup" data-filename="${escapeHtml(b.filename)}" data-decrypt="0" class="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-indigo-300 rounded text-[10px] font-semibold">Download .enc</button>
                            ${b.encrypted ? `<button type="button" data-account-action="admin-download-backup" data-filename="${escapeHtml(b.filename)}" data-decrypt="1" class="px-2 py-1 bg-slate-900 hover:bg-slate-800 text-slate-400 border border-slate-700 rounded text-[10px] font-medium" title="Requires explicit confirmation">Decrypt .db</button>` : ''}
                            ${b.verified ? `<button type="button" data-account-action="admin-restore-backup" data-filename="${escapeHtml(b.filename)}" class="px-2 py-1 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border border-amber-500/30 rounded text-[10px] font-semibold">Restore</button>` : ''}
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

// --- 100% LOCAL QR CODE & TAILSCALE / MOBILE NETWORK MODAL ---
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
    if (isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to view live network URLs & QR codes.', 'info');
        return;
    }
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
                titleEl.innerText = `FastAPI SQLite Server Active — LAN & Tailscale HTTPS Mode (Port ${info.port})`;
                descEl.innerText = `Serving encrypted HTTPS over Wi-Fi (${info.lan_ip || 'active'}) and Tailscale.`;
            } else {
                titleEl.innerText = `FastAPI SQLite Server Active — Local-Only Mode (127.0.0.1:${info.port})`;
                descEl.innerText = `Listening only on this machine (127.0.0.1). Run 'python app.py --lan' to serve over Wi-Fi & Tailscale IP.`;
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

function closeNetworkModal() {
    closeModalById('network-modal');
}

async function toggleTailscaleServeFromUI(action = 'start') {
    if (isOfflineMode) {
        showToast('Offline Mode — server unreachable.', 'info');
        return;
    }
    const res = await apiFetch('/api/tailscale-serve', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        showToast(data.message, 'success');
        openNetworkModal();
    } else {
        showToast(data.error || 'Failed', 'error');
    }
}

// --- DELEGATED EVENT ROUTER FOR ACCOUNT, NOTIFICATIONS, SYNC & NETWORK MODALS ---
function bindAccountModalEvents() {
    if (accountModalEventsBound) return;
    accountModalEventsBound = true;

    const pullMap = {
        anilist: () => typeof pullFromAniList === 'function' && pullFromAniList(),
        mal: () => typeof pullFromMAL === 'function' && pullFromMAL(),
        comick: () => typeof pullFromComick === 'function' && pullFromComick(),
        mangabaka: () => typeof pullFromMangaBaka === 'function' && pullFromMangaBaka(),
        simkl: () => typeof pullFromSimkl === 'function' && pullFromSimkl(),
        trakt: () => typeof pullFromTrakt === 'function' && pullFromTrakt(),
    };

    const pushMap = {
        anilist: () => typeof pushAllToAniList === 'function' && pushAllToAniList(),
        mal: () => typeof pushAllToMAL === 'function' && pushAllToMAL(),
        comick: () => typeof pushAllToComick === 'function' && pushAllToComick(),
        mangabaka: () => typeof pushAllToMangaBaka === 'function' && pushAllToMangaBaka(),
        simkl: () => typeof pushAllToSimkl === 'function' && pushAllToSimkl(),
        trakt: () => typeof pushAllToTrakt === 'function' && pushAllToTrakt(),
    };

    const manualTokenMap = {
        anilist: () => typeof saveAndVerifyToken === 'function' && saveAndVerifyToken(),
        mal: () => typeof saveMalConfig === 'function' && saveMalConfig(),
        comick: () => typeof saveComickConfig === 'function' && saveComickConfig(),
        mangabaka: () => typeof saveMangaBakaConfig === 'function' && saveMangaBakaConfig(),
        simkl: () => typeof saveSimklConfig === 'function' && saveSimklConfig(),
        trakt: () => typeof saveTraktConfig === 'function' && saveTraktConfig(),
    };

    document.addEventListener('click', (e) => {
        const actionEl = e.target.closest('[data-account-action]');
        if (!actionEl) return;
        const action = actionEl.getAttribute('data-account-action');

        switch (action) {
            case 'switch-notif-tab':
                if (typeof switchNotificationsTab === 'function') {
                    switchNotificationsTab(actionEl.getAttribute('data-tab') || 'all');
                }
                break;
            case 'trigger-release-check':
                if (typeof triggerReleaseCheck === 'function') {
                    triggerReleaseCheck(actionEl.getAttribute('data-force') === '1');
                }
                break;
            case 'clear-all-notifs':
                if (typeof clearAllAppNotifications === 'function') clearAllAppNotifications();
                break;
            case 'lock-session':
                lockVaultSession();
                break;
            case 'logout-all-devices':
                logoutAllDevices();
                break;
            case 'bulk-share':
                bulkShareItems(
                    actionEl.getAttribute('data-mode') || 'all',
                    actionEl.getAttribute('data-status') || null
                );
                break;
            case 'change-own-username':
                changeOwnUsername();
                break;
            case 'change-own-password':
                changeOwnPassword();
                break;
            case 'view-shared-user': {
                const uid = actionEl.getAttribute('data-user-id');
                closeUsersModal();
                if (uid) switchVaultOwner(uid);
                break;
            }
            case 'trigger-admin-backup':
                triggerAdminDBSnapshot();
                break;
            case 'clear-admin-error-logs':
                clearAdminErrorLogs();
                break;
            case 'admin-reset-password': {
                const uid = actionEl.getAttribute('data-user-id');
                const uname = actionEl.getAttribute('data-username') || '';
                if (uid) adminResetUserPassword(uid, uname);
                break;
            }
            case 'admin-toggle-lock': {
                const uid = actionEl.getAttribute('data-user-id');
                const lockVal = actionEl.getAttribute('data-lock') === '1';
                if (uid) adminToggleUserLock(uid, lockVal);
                break;
            }
            case 'admin-delete-user': {
                const uid = actionEl.getAttribute('data-user-id');
                const uname = actionEl.getAttribute('data-username') || '';
                if (uid) adminDeleteUser(uid, uname);
                break;
            }
            case 'admin-download-backup': {
                const fname = actionEl.getAttribute('data-filename');
                const decrypt = actionEl.getAttribute('data-decrypt') === '1';
                if (fname) downloadAdminBackupSnapshot(fname, decrypt);
                break;
            }
            case 'admin-restore-backup': {
                const fname = actionEl.getAttribute('data-filename');
                if (fname) restoreAdminBackupSnapshot(fname);
                break;
            }
            case 'sync-all-push':
                if (typeof pushAllConnectedProviders === 'function') pushAllConnectedProviders();
                break;
            case 'sync-all-pull':
                if (typeof pullAllConnectedProviders === 'function') pullAllConnectedProviders();
                break;
            case 'open-notif-system':
                if (typeof openNotificationsModalView === 'function') openNotificationsModalView('system');
                break;
            case 'oauth-connect': {
                const prov = actionEl.getAttribute('data-provider');
                if (prov && typeof startOAuthLogin === 'function') startOAuthLogin(prov);
                break;
            }
            case 'sync-dry-run': {
                const prov = actionEl.getAttribute('data-provider');
                const dir = actionEl.getAttribute('data-direction');
                if (prov && dir && typeof previewSyncDryRun === 'function') previewSyncDryRun(prov, dir);
                break;
            }
            case 'oauth-disconnect': {
                const prov = actionEl.getAttribute('data-provider');
                if (prov && typeof disconnectOAuthProvider === 'function') disconnectOAuthProvider(prov);
                break;
            }
            case 'sync-pull': {
                const prov = actionEl.getAttribute('data-provider');
                if (prov && pullMap[prov]) pullMap[prov]();
                break;
            }
            case 'sync-push': {
                const prov = actionEl.getAttribute('data-provider');
                if (prov && pushMap[prov]) pushMap[prov]();
                break;
            }
            case 'save-server-oauth':
                if (typeof saveServerOAuthConfig === 'function') saveServerOAuthConfig();
                break;
            case 'save-manual-token': {
                const prov = actionEl.getAttribute('data-provider');
                if (prov && manualTokenMap[prov]) manualTokenMap[prov]();
                break;
            }
            case 'copy-input-value': {
                const tid = actionEl.getAttribute('data-target-id');
                const inp = tid ? document.getElementById(tid) : null;
                if (inp && typeof copyToClipboard === 'function') copyToClipboard(inp.value);
                break;
            }
            case 'toggle-tailscale-serve':
                toggleTailscaleServeFromUI(actionEl.getAttribute('data-ts-action') || 'start');
                break;
            default:
                break;
        }
    });

    document.addEventListener('change', (e) => {
        const target = e.target;
        if (!target || !target.id) return;
        if (target.id === 'share-my-list-checkbox') {
            updateMyUserPreferences();
        } else if (target.id === 'auto-sync-progress-checkbox') {
            if (typeof toggleAutoSyncOnProgress === 'function') {
                toggleAutoSyncOnProgress(target.checked);
            }
        }
    });

    document.addEventListener('submit', (e) => {
        if (e.target && e.target.id === 'admin-create-user-form') {
            adminCreateUser(e);
        }
    });
}

bindAccountModalEvents();