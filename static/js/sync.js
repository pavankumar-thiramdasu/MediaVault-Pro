// ============================================================================
// MediaVault Pro v6.4 — 1-Click OAuth Popup, Dry-Run Preview & Provider Sync
// (static/js/sync.js) — Supports AniList, MAL, Comick, MangaBaka, Simkl & Trakt
// ============================================================================

function isAniListConnected() { return Boolean(userSettingsCache.anilist_connected); }
function isMalConnected() { return Boolean(userSettingsCache.mal_connected); }
function isComickConnected() { return Boolean(userSettingsCache.comick_connected); }
function isMangaBakaConnected() { return Boolean(userSettingsCache.mangabaka_connected); }
function isSimklConnected() { return Boolean(userSettingsCache.simkl_connected); }
function isTraktConnected() { return Boolean(userSettingsCache.trakt_connected); }

function isAutoSyncOnProgressEnabled() {
    return localStorage.getItem('mediavault_auto_sync_progress') !== 'false';
}

function toggleAutoSyncOnProgress(checked) {
    localStorage.setItem('mediavault_auto_sync_progress', checked ? 'true' : 'false');
    showToast(checked ? 'Auto-Push on + / - Progress enabled!' : 'Auto-Push on Progress disabled', 'info');
}

async function openSyncSettingsModal() {
    const setTokenInputState = (inputId, connected, label) => {
        const el = document.getElementById(inputId);
        if (!el) return;
        el.value = '';
        el.placeholder = connected
            ? `•••••••••••• (${label} connected — enter new token to replace)`
            : `Manual ${label} Token...`;
    };
    setTokenInputState('anilist-token-input', isAniListConnected(), 'AniList');
    setTokenInputState('mal-token-input', isMalConnected(), 'MAL');
    setTokenInputState('comick-token-input', isComickConnected(), 'Comick');
    setTokenInputState('mangabaka-token-input', isMangaBakaConnected(), 'MangaBaka');
    setTokenInputState('simkl-token-input', isSimklConnected(), 'Simkl');
    setTokenInputState('trakt-token-input', isTraktConnected(), 'Trakt');

    const autoSyncChk = document.getElementById('auto-sync-progress-checkbox');
    if (autoSyncChk) {
        autoSyncChk.checked = isAutoSyncOnProgressEnabled();
    }

    const dryRunBox = document.getElementById('sync-dry-run-box');
    if (dryRunBox) dryRunBox.classList.add('hidden');

    const adminBox = document.getElementById('admin-oauth-setup-box');
    if (adminBox) {
        if (currentUser && currentUser.role === 'admin') {
            adminBox.classList.remove('hidden');
            const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v || ''; };
            setVal('srv-anilist-cid', serverOAuthConfigCache.anilist_client_id);
            setVal('srv-mal-cid', serverOAuthConfigCache.mal_client_id);
            setVal('srv-comick-cid', serverOAuthConfigCache.comick_client_id);
            setVal('srv-mangabaka-cid', serverOAuthConfigCache.mangabaka_client_id);
            setVal('srv-simkl-cid', serverOAuthConfigCache.simkl_client_id);
            setVal('srv-trakt-cid', serverOAuthConfigCache.trakt_client_id);

            const setSecretPlaceholder = (id, hasSec, name) => {
                const el = document.getElementById(id);
                if (!el) return;
                el.value = '';
                el.placeholder = hasSec
                    ? `•••••••••••• (${name} Secret stored — enter new value to replace)`
                    : `${name} Client Secret`;
            };
            setSecretPlaceholder('srv-anilist-sec', serverOAuthConfigCache.anilist_has_secret, 'AniList');
            setSecretPlaceholder('srv-mal-sec', serverOAuthConfigCache.mal_has_secret, 'MAL');
            setSecretPlaceholder('srv-comick-sec', serverOAuthConfigCache.comick_has_secret, 'Comick');
            setSecretPlaceholder('srv-mangabaka-sec', serverOAuthConfigCache.mangabaka_has_secret, 'MangaBaka');
            setSecretPlaceholder('srv-simkl-sec', serverOAuthConfigCache.simkl_has_secret, 'Simkl');
            setSecretPlaceholder('srv-trakt-sec', serverOAuthConfigCache.trakt_has_secret, 'Trakt');
        } else {
            adminBox.classList.add('hidden');
        }
    }

    document.getElementById('anilist-modal').classList.remove('hidden');
    refreshOAuthStatusBadges();
    await loadUndoSnapshotsInSyncModal();
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function closeAniListModal() {
    closeModalById('anilist-modal');
}

async function loadUndoSnapshotsInSyncModal() {
    const box = document.getElementById('sync-undo-snapshots-list');
    if (!box || !usePythonSQLite) return;
    try {
        const res = await apiFetch('/api/undo', { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        const snaps = data.snapshots || [];
        if (snaps.length === 0) {
            box.innerHTML = `<p class="text-xs text-slate-500 italic">No rollback snapshots recorded yet. Snapshots are created automatically before every Pull, Import, or Bulk Edit.</p>`;
            return;
        }
        box.innerHTML = snaps.slice(0, 5).map(s => `
            <div class="bg-slate-900 px-3 py-2 rounded-lg border border-slate-800 flex items-center justify-between gap-2 text-xs">
                <div>
                    <span class="font-bold text-slate-200">${escapeHtml(s.label)}</span>
                    <span class="text-[10px] text-slate-500 font-mono ml-2">${escapeHtml(s.created_at)}</span>
                </div>
                <button type="button" data-rollback-id="${escapeHtml(s.id)}" class="px-2.5 py-1 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border border-amber-500/30 rounded-lg text-[11px] font-semibold">
                    ↩ Rollback to Here
                </button>
            </div>
        `).join('');

        box.querySelectorAll('button[data-rollback-id]').forEach(btn => {
            btn.addEventListener('click', () => {
                const snapId = btn.getAttribute('data-rollback-id');
                triggerUndoSnapshot(snapId);
                loadUndoSnapshotsInSyncModal();
            });
        });
    } catch (e) {}
}

// --- SYNC DRY-RUN PREVIEW ENGINE ---
async function previewSyncDryRun(provider, direction = 'pull') {
    if (isReadOnlyVault() || !usePythonSQLite) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to run sync previews.', 'info');
        return;
    }
    const dryBox = document.getElementById('sync-dry-run-box');
    const dryContent = document.getElementById('sync-dry-run-content');
    if (dryBox && dryContent) {
        dryBox.classList.remove('hidden');
        dryContent.innerHTML = `<p class="text-xs text-indigo-300 animate-pulse">Running ${escapeHtml(provider.toUpperCase())} ${escapeHtml(direction.toUpperCase())} Dry-Run Preview (no changes written yet)...</p>`;
    }

    let itemsPayload = [];
    if (direction === 'push') {
        if (provider === 'mangabaka') {
            itemsPayload = mediaItems.filter(i => ['manga', 'novel'].includes(i.type) && !i.is_trashed);
        } else if (provider === 'anilist' || provider === 'mal' || provider === 'comick') {
            itemsPayload = mediaItems.filter(i => ['anime', 'manga', 'novel'].includes(i.type) && !i.is_trashed);
        } else {
            itemsPayload = mediaItems.filter(i => !['manga', 'novel'].includes(i.type) && !i.is_trashed);
        }
    }

    try {
        const res = await apiFetch(`/api/${encodeURIComponent(provider)}/${encodeURIComponent(direction)}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items: itemsPayload, dry_run: true })
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            if (dryContent) dryContent.innerHTML = `<p class="text-xs text-red-400">${escapeHtml(data.error || 'Dry-run failed')}</p>`;
            return;
        }

        if (direction === 'pull') {
            const sampleHtml = [
                ...(data.sample_adds || []).slice(0, 4).map(a => `<span class="px-2 py-0.5 bg-emerald-500/15 text-emerald-300 rounded text-[10px]">+ ${escapeHtml(a.title)}</span>`),
                ...(data.sample_updates || []).slice(0, 4).map(u => `<span class="px-2 py-0.5 bg-indigo-500/15 text-indigo-300 rounded text-[10px]">↻ ${escapeHtml(u.title)}: ${escapeHtml(u.local)} → ${escapeHtml(u.remote)}</span>`),
                ...(data.sample_locked || []).slice(0, 3).map(l => `<span class="px-2 py-0.5 bg-amber-500/15 text-amber-300 rounded text-[10px]">🔒 ${escapeHtml(l.title)} (Protected)</span>`)
            ].join(' ');

            dryContent.innerHTML = `
                <div class="space-y-2.5">
                    <div class="flex items-center justify-between">
                        <span class="text-xs font-bold text-white">🔍 ${escapeHtml(data.provider)} Pull Dry-Run Preview (${parseInt(data.total_remote, 10) || 0} remote entries)</span>
                        <button type="button" id="close-dry-run-btn" class="text-slate-400 hover:text-white text-xs">Close ✕</button>
                    </div>
                    <div class="grid grid-cols-4 gap-2 text-center">
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">New to Add</p><p class="text-sm font-bold text-emerald-400">+${parseInt(data.to_add_count, 10) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Will Update</p><p class="text-sm font-bold text-indigo-400">${parseInt(data.to_update_count, 10) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">🔒 Protected</p><p class="text-sm font-bold text-amber-400">${parseInt(data.locked_skipped_count, 10) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Unchanged</p><p class="text-sm font-bold text-slate-400">${parseInt(data.unchanged_count, 10) || 0}</p></div>
                    </div>
                    ${sampleHtml ? `<div class="flex flex-wrap gap-1.5 pt-1">${sampleHtml}</div>` : ''}
                </div>
            `;
        } else {
            const samplePushHtml = (data.sample_changes || []).slice(0, 6).map(c =>
                `<span class="px-2 py-0.5 bg-emerald-500/15 text-emerald-300 rounded text-[10px]">↑ ${escapeHtml(c.title)}${c.completion_safeguarded ? ' (Kept Reading)' : ''}</span>`
            ).join(' ');
            const safeguardBanner = (data.completion_safeguarded || 0) > 0
                ? `<p class="text-[11px] text-purple-300">🛡️ Completion safeguard active: ${parseInt(data.completion_safeguarded, 10)} ongoing series will push as <b>reading</b> instead of Completed.</p>`
                : '';

            dryContent.innerHTML = `
                <div class="space-y-2.5">
                    <div class="flex items-center justify-between">
                        <span class="text-xs font-bold text-white">🔍 ${escapeHtml(data.provider)} Push Dry-Run Preview</span>
                        <button type="button" id="close-dry-run-btn" class="text-slate-400 hover:text-white text-xs">Close ✕</button>
                    </div>
                    <div class="grid grid-cols-3 gap-2 text-center">
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Would Push</p><p class="text-sm font-bold text-emerald-400">${parseInt(data.would_sync_count, 10) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Unchanged / Skipped</p><p class="text-sm font-bold text-slate-400">${parseInt(data.unchanged_or_skipped_count, 10) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">🔒 Local-Only Excluded</p><p class="text-sm font-bold text-amber-400">${parseInt(data.local_only_excluded, 10) || 0}</p></div>
                    </div>
                    ${safeguardBanner}
                    ${samplePushHtml ? `<div class="flex flex-wrap gap-1.5 pt-1">${samplePushHtml}</div>` : ''}
                </div>
            `;
        }
        const closeBtn = document.getElementById('close-dry-run-btn');
        if (closeBtn) {
            closeBtn.addEventListener('click', () => { document.getElementById('sync-dry-run-box').classList.add('hidden'); });
        }
    } catch (e) {
        if (dryContent) dryContent.innerHTML = `<p class="text-xs text-red-400">Dry-run request failed.</p>`;
    }
}

async function startOAuthLogin(provider) {
    if (!usePythonSQLite) {
        showToast('Run python app.py first to use 1-Click OAuth!', 'error');
        return;
    }
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale before starting OAuth.', 'info');
        return;
    }
    const width = 550;
    const height = 700;
    const left = (window.innerWidth - width) / 2;
    const top = (window.innerHeight - height) / 2;

    const popup = window.open(
        'about:blank',
        `oauth_${provider}`,
        `toolbar=no,location=no,directories=no,status=no,menubar=no,scrollbars=yes,resizable=yes,width=${width},height=${height},top=${top},left=${left}`
    );

    try {
        const res = await apiFetch('/api/oauth/start', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ provider })
        });
        const data = await res.json();
        if (!res.ok || !data.success || !data.auth_url) {
            if (popup) popup.close();
            showToast(data.error || 'Failed to initiate OAuth flow', 'error');
            return;
        }
        const safeAuthUrl = sanitizeExternalUrl(data.auth_url, '');
        if (!safeAuthUrl) {
            if (popup) popup.close();
            showToast('Invalid authorization URL returned', 'error');
            return;
        }
        if (popup) {
            popup.location.href = safeAuthUrl;
        } else {
            window.open(safeAuthUrl, '_blank', 'noopener,noreferrer');
        }
    } catch (e) {
        if (popup) popup.close();
        showToast('Network error starting OAuth flow', 'error');
    }
}

async function disconnectOAuthProvider(provider) {
    if (!usePythonSQLite) return;
    const res = await apiFetch('/api/oauth/disconnect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider })
    });
    if (res.ok) {
        const data = await res.json();
        userSettingsCache = data.settings || {};
        refreshOAuthStatusBadges();
        showToast(`Disconnected ${provider.toUpperCase()} from your account.`, 'info');
    }
}

async function saveServerOAuthConfig() {
    const getVal = (id) => { const el = document.getElementById(id); return el ? el.value.trim() : ''; };
    const payload = {
        anilist_client_id: getVal('srv-anilist-cid'),
        anilist_client_secret: getVal('srv-anilist-sec'),
        mal_client_id: getVal('srv-mal-cid'),
        mal_client_secret: getVal('srv-mal-sec'),
        comick_client_id: getVal('srv-comick-cid'),
        comick_client_secret: getVal('srv-comick-sec'),
        mangabaka_client_id: getVal('srv-mangabaka-cid'),
        mangabaka_client_secret: getVal('srv-mangabaka-sec'),
        simkl_client_id: getVal('srv-simkl-cid'),
        simkl_client_secret: getVal('srv-simkl-sec'),
        trakt_client_id: getVal('srv-trakt-cid'),
        trakt_client_secret: getVal('srv-trakt-sec'),
    };
    const res = await apiFetch('/api/admin/oauth-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (res.ok && data.success) {
        serverOAuthConfigCache = data.server_oauth_config || {};
        showToast('Encrypted & saved Server OAuth App Credentials for all users!', 'success');
    } else {
        showToast(data.error || 'Failed to save OAuth config', 'error');
    }
}

async function refreshOAuthStatusBadges() {
    const setBadge = (id, connected, connectedText = '✓ Connected via OAuth') => {
        const el = document.getElementById(id);
        if (!el) return;
        if (connected) {
            el.className = "text-[11px] text-emerald-400 font-bold";
            el.innerText = connectedText;
        } else {
            el.className = "text-[11px] text-slate-400";
            el.innerText = "Not Connected";
        }
    };
    setBadge('anilist-user-badge', isAniListConnected());
    setBadge('mal-status-badge', isMalConnected());
    const comickUser = userSettingsCache.comick_username ? `✓ Connected (@${userSettingsCache.comick_username})` : '✓ Connected via OAuth';
    setBadge('comick-status-badge', isComickConnected(), comickUser);
    const mbUser = userSettingsCache.mangabaka_username ? `✓ Connected (@${userSettingsCache.mangabaka_username})` : '✓ Connected via OAuth';
    setBadge('mangabaka-status-badge', isMangaBakaConnected(), mbUser);
    setBadge('simkl-status-badge', isSimklConnected());
    setBadge('trakt-status-badge', isTraktConnected());
}

async function saveSettingsToBackend(settingsObj) {
    Object.assign(userSettingsCache, settingsObj);
    if (!usePythonSQLite) return;
    const res = await apiFetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(settingsObj)
    });
    if (res.ok) {
        const d = await res.json();
        if (d.settings) userSettingsCache = d.settings;
    }
}

async function saveAndVerifyToken() {
    const token = document.getElementById('anilist-token-input').value.trim();
    if (!token) return;
    await saveSettingsToBackend({ anilist_access_token: token });
    refreshOAuthStatusBadges();
    showToast('Encrypted & saved AniList token!', 'success');
}

async function saveMalConfig() {
    const tok = document.getElementById('mal-token-input').value.trim();
    if (!tok) return;
    await saveSettingsToBackend({ mal_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Encrypted & saved MAL token!', 'success');
}

async function saveComickConfig() {
    const tok = document.getElementById('comick-token-input').value.trim();
    if (!tok) return;
    await saveSettingsToBackend({ comick_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Encrypted & saved Comick token!', 'success');
}

async function saveMangaBakaConfig() {
    const tok = document.getElementById('mangabaka-token-input').value.trim();
    if (!tok) return;
    await saveSettingsToBackend({ mangabaka_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Encrypted & saved MangaBaka token!', 'success');
}

async function saveSimklConfig() {
    const tok = document.getElementById('simkl-token-input').value.trim();
    if (!tok) return;
    await saveSettingsToBackend({ simkl_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Encrypted & saved Simkl token!', 'success');
}

async function saveTraktConfig() {
    const tok = document.getElementById('trakt-token-input').value.trim();
    if (!tok) return;
    await saveSettingsToBackend({ trakt_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Encrypted & saved Trakt token!', 'success');
}

// --- DEBOUNCED AUTO-SYNC ON + / - PROGRESS CHANGE ---
async function autoPushSingleItemIfConnected(item) {
    if (!usePythonSQLite || isReadOnlyVault() || !isAutoSyncOnProgressEnabled() || !item || item.local_only || item.is_trashed) return;
    const syncedProviders = [];
    try {
        if (['anime', 'manga', 'novel'].includes(item.type)) {
            if (isAniListConnected()) {
                const r = await apiFetch('/api/anilist/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ items: [item] })
                });
                if (r.ok) syncedProviders.push('AniList');
            }
            if (isMalConnected()) {
                const r = await apiFetch('/api/mal/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ items: [item] })
                });
                if (r.ok) syncedProviders.push('MAL');
            }
            if (isComickConnected()) {
                const r = await apiFetch('/api/comick/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ items: [item] })
                });
                if (r.ok) syncedProviders.push('Comick');
            }
        }
        if (['manga', 'novel'].includes(item.type) && isMangaBakaConnected()) {
            const r = await apiFetch('/api/mangabaka/push', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ items: [item] })
            });
            if (r.ok) syncedProviders.push('MangaBaka');
        }
        if (!['manga', 'novel'].includes(item.type)) {
            if (isSimklConnected()) {
                const r = await apiFetch('/api/simkl/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ items: [item] })
                });
                if (r.ok) syncedProviders.push('Simkl');
            }
            if (isTraktConnected()) {
                const r = await apiFetch('/api/trakt/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ items: [item] })
                });
                if (r.ok) syncedProviders.push('Trakt');
            }
        }
        if (syncedProviders.length > 0) {
            showToast(`Auto-synced "${item.title}" (${item.progress}/${item.total || '?'}) → ${syncedProviders.join(', ')}`, 'success');
        }
    } catch (e) {}
}

// --- ANILIST PULL & PUSH ---
async function pullFromAniList() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Anime, Manga & Light Novels from AniList...', 'info');
    try {
        const res = await apiFetch('/api/anilist/pull', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({})
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            if (typeof renderApp === 'function') renderApp();
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            await loadUndoSnapshotsInSyncModal();
            showToast(`AniList Pull Complete! Synced ${data.count} titles.`, 'success', data.snapshot_id || null);
        } else {
            showToast(data.error || 'AniList pull failed', 'error');
        }
    } catch (e) {
        showToast('AniList pull request failed', 'error');
    }
}

async function syncSingleToAniList(item) {
    if (item.local_only) {
        showToast(`"${item.title}" is marked Local-Only.`, 'error');
        return false;
    }
    const res = await apiFetch('/api/anilist/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: [item] })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        showToast(`Synced "${item.title}" to AniList!`, 'success');
        return true;
    }
    showToast(data.error || 'AniList Sync Error', 'error');
    return false;
}

async function pushAllToAniList() {
    const items = mediaItems.filter(i => ['anime', 'manga', 'novel'].includes(i.type) && !i.is_trashed);
    showToast(`Smart Delta Pushing ${items.length} titles to AniList...`, 'info');
    try {
        const res = await apiFetch('/api/anilist/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            showToast(`AniList Push: ${data.synced || 0} synced, ${data.skipped || 0} unchanged (${data.local_only_excluded || 0} local-only), ${data.failed || 0} failed.`, 'success');
        } else {
            showToast(data.error || 'AniList Push Error', 'error');
        }
    } catch (e) {
        showToast('AniList Push running in background on server...', 'info');
    }
}

// --- MYANIMELIST PULL & PUSH ---
async function pullFromMAL() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Anime, Manga & Light Novels from MyAnimeList...', 'info');
    const res = await apiFetch('/api/mal/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`MAL Pull Complete! Imported ${data.count} titles.`, 'success', data.snapshot_id || null);
    } else {
        showToast(data.error || 'MAL Pull failed', 'error');
    }
}

async function syncSingleToMAL(item) {
    if (item.local_only) {
        showToast(`"${item.title}" is marked Local-Only.`, 'error');
        return;
    }
    const res = await apiFetch('/api/mal/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: [item] })
    });
    const data = await res.json();
    if (res.ok && data.success) showToast(`Synced "${item.title}" to MAL!`, 'success');
    else showToast(data.error || 'MAL Sync Error', 'error');
}

async function pushAllToMAL() {
    const items = mediaItems.filter(i => ['anime', 'manga', 'novel'].includes(i.type) && !i.is_trashed);
    showToast(`Smart Delta Pushing ${items.length} titles to MAL...`, 'info');
    try {
        const res = await apiFetch('/api/mal/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            showToast(`MAL Push: ${data.synced || 0} synced, ${data.skipped || 0} unchanged (${data.local_only_excluded || 0} local-only), ${data.failed || 0} failed.`, 'success');
        } else {
            showToast(data.error || 'MAL Push Error', 'error');
        }
    } catch (e) {
        showToast('MAL Push continuing in background on server...', 'info');
    }
}

// --- COMICK.DEV PULL & PUSH ---
async function pullFromComick() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Manhwa, Manga & Anime from Comick.dev...', 'info');
    try {
        const res = await apiFetch('/api/comick/pull', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({})
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            if (typeof renderApp === 'function') renderApp();
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            await loadUndoSnapshotsInSyncModal();
            showToast(`Comick Pull Complete! Synced ${data.count} titles.`, 'success', data.snapshot_id || null);
        } else {
            showToast(data.error || 'Comick pull failed', 'error');
        }
    } catch (e) {
        showToast('Comick pull request failed', 'error');
    }
}

async function syncSingleToComick(item) {
    if (item.local_only) {
        showToast(`"${item.title}" is marked Local-Only.`, 'error');
        return false;
    }
    const res = await apiFetch('/api/comick/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: [item] })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        if ((data.synced || 0) > 0) {
            showToast(`Synced "${item.title}" to Comick.dev!`, 'success');
        } else {
            showToast(`"${item.title}" was skipped (already up to date or no Comick match found).`, 'info');
        }
        return true;
    }
    showToast(data.error || 'Comick Sync Error', 'error');
    return false;
}

async function pushAllToComick() {
    const items = mediaItems.filter(i => ['anime', 'manga', 'novel'].includes(i.type) && !i.is_trashed);
    showToast(`Smart Delta Pushing ${items.length} titles to Comick.dev...`, 'info');
    try {
        const res = await apiFetch('/api/comick/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            showToast(`Comick Push: ${data.synced || 0} synced, ${data.skipped || 0} unchanged/unmatched (${data.local_only_excluded || 0} local-only), ${data.failed || 0} failed.`, 'success');
        } else {
            showToast(data.error || 'Comick Push Error', 'error');
        }
    } catch (e) {
        showToast('Comick Push continuing in background on server...', 'info');
    }
}

// --- MANGABAKA PULL & PUSH (MANGA, MANHWA, MANHUA & NOVELS ONLY) ---
async function pullFromMangaBaka() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Manga, Manhwa, Manhua & Novels from MangaBaka...', 'info');
    try {
        const res = await apiFetch('/api/mangabaka/pull', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({})
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            if (typeof renderApp === 'function') renderApp();
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            await loadUndoSnapshotsInSyncModal();
            showToast(`MangaBaka Pull Complete! Synced ${data.count} titles.`, 'success', data.snapshot_id || null);
        } else {
            showToast(data.error || 'MangaBaka pull failed', 'error');
        }
    } catch (e) {
        showToast('MangaBaka pull request failed', 'error');
    }
}

async function syncSingleToMangaBaka(item) {
    if (!item || !['manga', 'novel'].includes(item.type)) {
        showToast('MangaBaka only tracks Manga, Manhwa, Manhua & Novels.', 'info');
        return false;
    }
    if (item.local_only) {
        showToast(`"${item.title}" is marked Local-Only.`, 'error');
        return false;
    }
    const res = await apiFetch('/api/mangabaka/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: [item] })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        if ((data.synced || 0) > 0) {
            const sgNote = (data.completion_safeguarded || 0) > 0 ? ' (kept Reading — ongoing series)' : '';
            showToast(`Synced "${item.title}" to MangaBaka!${sgNote}`, 'success');
        } else {
            showToast(`"${item.title}" was skipped (already up to date or no MangaBaka match found).`, 'info');
        }
        return true;
    }
    showToast(data.error || 'MangaBaka Sync Error', 'error');
    return false;
}

async function pushAllToMangaBaka() {
    const items = mediaItems.filter(i => ['manga', 'novel'].includes(i.type) && !i.is_trashed);
    showToast(`Smart Delta Pushing ${items.length} manga/novel titles to MangaBaka...`, 'info');
    try {
        const res = await apiFetch('/api/mangabaka/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            const sgPart = (data.completion_safeguarded || 0) > 0 ? `, ${data.completion_safeguarded} ongoing safeguarded` : '';
            showToast(`MangaBaka Push: ${data.synced || 0} synced, ${data.skipped || 0} unchanged/unmatched (${data.local_only_excluded || 0} local-only${sgPart}), ${data.failed || 0} failed.`, 'success');
        } else {
            showToast(data.error || 'MangaBaka Push Error', 'error');
        }
    } catch (e) {
        showToast('MangaBaka Push continuing in background on server...', 'info');
    }
}

// --- SIMKL PULL & PUSH ---
async function pullFromSimkl() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Anime, Movies & TV Shows from Simkl...', 'info');
    const res = await apiFetch('/api/simkl/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`Simkl Pull Complete! Synced ${data.count} titles.`, 'success', data.snapshot_id || null);
    } else {
        showToast(data.error || 'Simkl Pull failed', 'error');
    }
}

async function syncSingleToSimkl(item) {
    if (item.local_only) {
        showToast(`"${item.title}" is marked Local-Only.`, 'error');
        return;
    }
    const res = await apiFetch('/api/simkl/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: [item] })
    });
    const data = await res.json();
    if (res.ok && data.success) showToast(`Synced "${item.title}" to Simkl!`, 'success');
    else showToast(data.error || 'Simkl Sync Error', 'error');
}

async function pushAllToSimkl() {
    const items = mediaItems.filter(i => !['manga', 'novel'].includes(i.type) && !i.is_trashed);
    showToast(`Pushing ${items.length} titles to Simkl...`, 'info');
    try {
        const res = await apiFetch('/api/simkl/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            showToast(`Simkl Push: ${data.synced || 0} synced, ${data.skipped || 0} skipped (${data.local_only_excluded || 0} local-only).`, 'success');
        } else {
            showToast(data.error || 'Simkl Push Error', 'error');
        }
    } catch (err) {
        showToast('Simkl Push continuing in background on server...', 'info');
    }
}

// --- TRAKT.TV PULL & PUSH ---
async function pullFromTrakt() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Movies & TV Shows from Trakt.tv...', 'info');
    const res = await apiFetch('/api/trakt/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`Trakt Pull Complete! Synced ${data.count} titles.`, 'success', data.snapshot_id || null);
    } else {
        showToast(data.error || 'Trakt Pull failed', 'error');
    }
}

async function syncSingleToTrakt(item) {
    if (item.local_only) {
        showToast(`"${item.title}" is marked Local-Only.`, 'error');
        return;
    }
    const res = await apiFetch('/api/trakt/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ items: [item] })
    });
    const data = await res.json();
    if (res.ok && data.success) showToast(`Synced "${item.title}" to Trakt!`, 'success');
    else showToast(data.error || 'Trakt Sync Error', 'error');
}

async function pushAllToTrakt() {
    const items = mediaItems.filter(i => !['manga', 'novel'].includes(i.type) && !i.is_trashed);
    showToast(`Pushing ${items.length} titles to Trakt.tv...`, 'info');
    try {
        const res = await apiFetch('/api/trakt/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            showToast(`Trakt Push: ${data.synced || 0} synced, ${data.skipped || 0} skipped (${data.local_only_excluded || 0} local-only).`, 'success');
        } else {
            showToast(data.error || 'Trakt Push Error', 'error');
        }
    } catch (e) {
        showToast('Trakt Push continuing in background on server...', 'info');
    }
}