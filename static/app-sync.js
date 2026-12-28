// ============================================================================
// MediaVault Pro v5.3 — Dry-Run Sync, Rollback Snapshots & Catalog (app-sync.js)
// ============================================================================
// [DEV NOTE - Sync Dry-Run & Rollback Architecture]:
// 1. Dry-Run Preview (`previewSyncDryRun`): Calls `/api/<provider>/pull` or `/push`
//    with `dry_run: true`. The Python backend computes the exact delta (adds,
//    updates, sync-lock skips, local-only exclusions) without writing to SQLite.
// 2. Rollback Snapshots (`loadUndoSnapshotsInSyncModal`): Before any real Pull,
//    Import, or Bulk Edit, `db.py` saves a snapshot in `undo_snapshots` so you
//    can roll back an entire sync batch in 1 click!
// ============================================================================

function getAniListToken() { return userSettingsCache.anilist_access_token || ''; }
function getMalAccessToken() { return userSettingsCache.mal_access_token || ''; }
function getSimklAccessToken() { return userSettingsCache.simkl_access_token || ''; }
function getTraktAccessToken() { return userSettingsCache.trakt_access_token || ''; }

function isAutoSyncOnProgressEnabled() {
    return localStorage.getItem('mediavault_auto_sync_progress') !== 'false';
}

function toggleAutoSyncOnProgress(checked) {
    localStorage.setItem('mediavault_auto_sync_progress', checked ? 'true' : 'false');
    showToast(checked ? 'Auto-Push on + / - Progress enabled!' : 'Auto-Push on Progress disabled', 'info');
}

async function openSyncSettingsModal() {
    document.getElementById('anilist-token-input').value = getAniListToken();
    document.getElementById('mal-token-input').value = getMalAccessToken();
    document.getElementById('simkl-token-input').value = getSimklAccessToken();
    document.getElementById('trakt-token-input').value = getTraktAccessToken();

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
            document.getElementById('srv-anilist-cid').value = serverOAuthConfigCache.anilist_client_id || '';
            document.getElementById('srv-anilist-sec').value = serverOAuthConfigCache.anilist_client_secret || '';
            document.getElementById('srv-mal-cid').value = serverOAuthConfigCache.mal_client_id || '';
            document.getElementById('srv-mal-sec').value = serverOAuthConfigCache.mal_client_secret || '';
            document.getElementById('srv-simkl-cid').value = serverOAuthConfigCache.simkl_client_id || '';
            document.getElementById('srv-simkl-sec').value = serverOAuthConfigCache.simkl_client_secret || '';
            document.getElementById('srv-trakt-cid').value = serverOAuthConfigCache.trakt_client_id || '';
            document.getElementById('srv-trakt-sec').value = serverOAuthConfigCache.trakt_client_secret || '';
        } else {
            adminBox.classList.add('hidden');
        }
    }

    document.getElementById('anilist-modal').classList.remove('hidden');
    refreshOAuthStatusBadges();
    await loadUndoSnapshotsInSyncModal();
    lucide.createIcons();
}

function closeAniListModal() {
    document.getElementById('anilist-modal').classList.add('hidden');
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
                <button onclick="triggerUndoSnapshot('${escapeJsString(s.id)}'); loadUndoSnapshotsInSyncModal();" class="px-2.5 py-1 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border border-amber-500/30 rounded-lg text-[11px] font-semibold">
                    ↩ Rollback to Here
                </button>
            </div>
        `).join('');
    } catch (e) {}
}

// --- SYNC DRY-RUN PREVIEW ENGINE ---
async function previewSyncDryRun(provider, direction = 'pull') {
    if (isReadOnlyVault() || !usePythonSQLite) return;
    const tokenMap = {
        anilist: getAniListToken(),
        mal: getMalAccessToken(),
        simkl: getSimklAccessToken(),
        trakt: getTraktAccessToken()
    };
    const tok = tokenMap[provider] || '';
    const dryBox = document.getElementById('sync-dry-run-box');
    const dryContent = document.getElementById('sync-dry-run-content');
    if (dryBox && dryContent) {
        dryBox.classList.remove('hidden');
        dryContent.innerHTML = `<p class="text-xs text-indigo-300 animate-pulse">Running ${provider.toUpperCase()} ${direction.toUpperCase()} Dry-Run Preview (no changes written yet)...</p>`;
    }

    let itemsPayload = [];
    if (direction === 'push') {
        itemsPayload = (provider === 'anilist' || provider === 'mal')
            ? mediaItems.filter(i => ['anime', 'manga', 'novel'].includes(i.type))
            : mediaItems.filter(i => !['manga', 'novel'].includes(i.type));
    }

    try {
        const res = await apiFetch(`/api/${provider}/${direction}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: tok, items: itemsPayload, dry_run: true })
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
                        <span class="text-xs font-bold text-white">🔍 ${escapeHtml(data.provider)} Pull Dry-Run Preview (${data.total_remote} remote entries)</span>
                        <button onclick="document.getElementById('sync-dry-run-box').classList.add('hidden')" class="text-slate-400 hover:text-white text-xs">Close ✕</button>
                    </div>
                    <div class="grid grid-cols-4 gap-2 text-center">
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">New to Add</p><p class="text-sm font-bold text-emerald-400">+${data.to_add_count}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Will Update</p><p class="text-sm font-bold text-indigo-400">${data.to_update_count}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">🔒 Protected</p><p class="text-sm font-bold text-amber-400">${data.locked_skipped_count}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Unchanged</p><p class="text-sm font-bold text-slate-400">${data.unchanged_count}</p></div>
                    </div>
                    ${sampleHtml ? `<div class="flex flex-wrap gap-1.5 pt-1">${sampleHtml}</div>` : ''}
                </div>
            `;
        } else {
            const samplePushHtml = (data.sample_changes || []).slice(0, 6).map(c =>
                `<span class="px-2 py-0.5 bg-emerald-500/15 text-emerald-300 rounded text-[10px]">↑ ${escapeHtml(c.title)}</span>`
            ).join(' ');

            dryContent.innerHTML = `
                <div class="space-y-2.5">
                    <div class="flex items-center justify-between">
                        <span class="text-xs font-bold text-white">🔍 ${escapeHtml(data.provider)} Push Dry-Run Preview</span>
                        <button onclick="document.getElementById('sync-dry-run-box').classList.add('hidden')" class="text-slate-400 hover:text-white text-xs">Close ✕</button>
                    </div>
                    <div class="grid grid-cols-3 gap-2 text-center">
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Would Push</p><p class="text-sm font-bold text-emerald-400">${data.would_sync_count}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Unchanged / Skipped</p><p class="text-sm font-bold text-slate-400">${data.unchanged_or_skipped_count}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">🔒 Local-Only Excluded</p><p class="text-sm font-bold text-amber-400">${data.local_only_excluded}</p></div>
                    </div>
                    ${samplePushHtml ? `<div class="flex flex-wrap gap-1.5 pt-1">${samplePushHtml}</div>` : ''}
                </div>
            `;
        }
    } catch (e) {
        if (dryContent) dryContent.innerHTML = `<p class="text-xs text-red-400">Dry-run request failed.</p>`;
    }
}

function startOAuthLogin(provider) {
    if (!usePythonSQLite) {
        showToast('Run python app.py first to use 1-Click OAuth!', 'error');
        return;
    }
    const authUrl = `/api/oauth/start?provider=${encodeURIComponent(provider)}&session=${encodeURIComponent(getSessionToken())}`;
    const width = 550;
    const height = 700;
    const left = (window.innerWidth - width) / 2;
    const top = (window.innerHeight - height) / 2;

    const popup = window.open(
        authUrl,
        `oauth_${provider}`,
        `toolbar=no,location=no,directories=no,status=no,menubar=no,scrollbars=yes,resizable=yes,width=${width},height=${height},top=${top},left=${left}`
    );
    if (!popup) {
        window.open(authUrl, '_blank');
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
    const payload = {
        anilist_client_id: document.getElementById('srv-anilist-cid').value.trim(),
        anilist_client_secret: document.getElementById('srv-anilist-sec').value.trim(),
        mal_client_id: document.getElementById('srv-mal-cid').value.trim(),
        mal_client_secret: document.getElementById('srv-mal-sec').value.trim(),
        simkl_client_id: document.getElementById('srv-simkl-cid').value.trim(),
        simkl_client_secret: document.getElementById('srv-simkl-sec').value.trim(),
        trakt_client_id: document.getElementById('srv-trakt-cid').value.trim(),
        trakt_client_secret: document.getElementById('srv-trakt-sec').value.trim(),
    };
    const res = await apiFetch('/api/admin/oauth-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    });
    const data = await res.json();
    if (res.ok && data.success) {
        serverOAuthConfigCache = data.server_oauth_config || {};
        showToast('Saved Server OAuth App Credentials for all users!', 'success');
    } else {
        showToast(data.error || 'Failed to save OAuth config', 'error');
    }
}

async function refreshOAuthStatusBadges() {
    const setBadge = (id, tok) => {
        const el = document.getElementById(id);
        if (!el) return;
        if (tok) {
            el.className = "text-[11px] text-emerald-400 font-bold";
            el.innerText = "✓ Connected via OAuth";
        } else {
            el.className = "text-[11px] text-slate-400";
            el.innerText = "Not Connected";
        }
    };
    setBadge('anilist-user-badge', getAniListToken());
    setBadge('mal-status-badge', getMalAccessToken());
    setBadge('simkl-status-badge', getSimklAccessToken());
    setBadge('trakt-status-badge', getTraktAccessToken());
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
    await saveSettingsToBackend({ anilist_access_token: token });
    refreshOAuthStatusBadges();
    showToast('Saved AniList token!', 'success');
}

async function saveMalConfig() {
    const tok = document.getElementById('mal-token-input').value.trim();
    await saveSettingsToBackend({ mal_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Saved MAL token!', 'success');
}

async function saveSimklConfig() {
    const tok = document.getElementById('simkl-token-input').value.trim();
    await saveSettingsToBackend({ simkl_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Saved Simkl token!', 'success');
}

async function saveTraktConfig() {
    const tok = document.getElementById('trakt-token-input').value.trim();
    await saveSettingsToBackend({ trakt_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Saved Trakt token!', 'success');
}

// --- DEBOUNCED AUTO-SYNC ON + / - PROGRESS CHANGE (RESPECTS LOCAL-ONLY) ---
async function autoPushSingleItemIfConnected(item) {
    if (!usePythonSQLite || isReadOnlyVault() || !isAutoSyncOnProgressEnabled() || !item || item.local_only || item.is_trashed) return;
    const syncedProviders = [];
    try {
        if (['anime', 'manga', 'novel'].includes(item.type)) {
            if (getAniListToken()) {
                const r = await apiFetch('/api/anilist/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ token: getAniListToken(), items: [item] })
                });
                if (r.ok) syncedProviders.push('AniList');
            }
            if (getMalAccessToken()) {
                const r = await apiFetch('/api/mal/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ token: getMalAccessToken(), items: [item] })
                });
                if (r.ok) syncedProviders.push('MAL');
            }
        }
        if (!['manga', 'novel'].includes(item.type)) {
            if (getSimklAccessToken()) {
                const r = await apiFetch('/api/simkl/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ token: getSimklAccessToken(), items: [item] })
                });
                if (r.ok) syncedProviders.push('Simkl');
            }
            if (getTraktAccessToken()) {
                const r = await apiFetch('/api/trakt/push', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ token: getTraktAccessToken(), items: [item] })
                });
                if (r.ok) syncedProviders.push('Trakt');
            }
        }
        if (syncedProviders.length > 0) {
            showToast(`Auto-synced "${item.title}" (${item.progress}/${item.total || '?'}) → ${syncedProviders.join(', ')}`, 'success');
        }
    } catch (e) {}
}

// --- ANILIST PULL & PUSH (WITH 1-CLICK ROLLBACK SNAPSHOT) ---
async function pullFromAniList() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Anime, Manga & Light Novels from AniList...', 'info');
    try {
        const res = await apiFetch('/api/anilist/pull', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: getAniListToken() })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            renderApp();
            await fetchCalendarAndNotifications();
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
        showToast(`"${item.title}" is marked Local-Only (Uncheck Local-Only in Edit to push).`, 'error');
        return false;
    }
    const res = await apiFetch('/api/anilist/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getAniListToken(), items: [item] })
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
            body: JSON.stringify({ token: getAniListToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await fetchCalendarAndNotifications();
            showToast(`AniList Push: ${data.synced || 0} synced, ${data.skipped || 0} unchanged (${data.local_only_excluded || 0} local-only), ${data.failed || 0} failed.`, 'success');
        } else {
            showToast(data.error || 'AniList Push Error', 'error');
        }
    } catch (e) {
        showToast('AniList Push running in background on server...', 'info');
    }
}

// --- MYANIMELIST PULL & DELTA PUSH ---
async function pullFromMAL() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Anime, Manga & Light Novels from MyAnimeList...', 'info');
    const res = await apiFetch('/api/mal/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getMalAccessToken() })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        renderApp();
        await fetchCalendarAndNotifications();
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
        body: JSON.stringify({ token: getMalAccessToken(), items: [item] })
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
            body: JSON.stringify({ token: getMalAccessToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await fetchCalendarAndNotifications();
            showToast(`MAL Push: ${data.synced || 0} synced, ${data.skipped || 0} unchanged (${data.local_only_excluded || 0} local-only), ${data.failed || 0} failed.`, 'success');
        } else {
            showToast(data.error || 'MAL Push Error', 'error');
        }
    } catch (e) {
        showToast('MAL Push continuing in background on server...', 'info');
    }
}

// --- SIMKL PULL & PUSH ---
async function pullFromSimkl() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Anime, Movies, TV & K-Dramas from Simkl...', 'info');
    const res = await apiFetch('/api/simkl/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getSimklAccessToken() })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        renderApp();
        await fetchCalendarAndNotifications();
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
        body: JSON.stringify({ token: getSimklAccessToken(), items: [item] })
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
            body: JSON.stringify({ token: getSimklAccessToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await fetchCalendarAndNotifications();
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
    showToast('Pulling Movies, TV & K-Dramas from Trakt.tv...', 'info');
    const res = await apiFetch('/api/trakt/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getTraktAccessToken() })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        renderApp();
        await fetchCalendarAndNotifications();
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
        body: JSON.stringify({ token: getTraktAccessToken(), items: [item] })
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
            body: JSON.stringify({ token: getTraktAccessToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await fetchCalendarAndNotifications();
            showToast(`Trakt Push: ${data.synced || 0} synced, ${data.skipped || 0} skipped (${data.local_only_excluded || 0} local-only).`, 'success');
        } else {
            showToast(data.error || 'Trakt Push Error', 'error');
        }
    } catch (e) {
        showToast('Trakt Push continuing in background on server...', 'info');
    }
}

// --- CENTRAL CATALOG & QUICK ADD (HIDES OWNED TITLES & PRESERVES SEASON) ---
function openApiSearchModal() {
    if (isReadOnlyVault()) return;
    document.getElementById('api-modal').classList.remove('hidden');
    loadCentralCatalogPreview();
}
function closeApiSearchModal() { document.getElementById('api-modal').classList.add('hidden'); }

async function loadCentralCatalogPreview() {
    const resC = document.getElementById('api-results');
    if (!resC) return;
    resC.innerHTML = `<p class="text-xs text-indigo-400">Loading unowned titles from local catalog cache...</p>`;
    try {
        const res = await apiFetch(`/api/catalog?type=${encodeURIComponent(currentType)}&q=`, { cache: 'no-store' });
        const data = await res.json();
        const list = data.items || [];
        renderCatalogResults(list);
    } catch (e) {
        resC.innerHTML = `<p class="text-xs text-slate-500">Could not load local catalog.</p>`;
    }
}

async function searchOnlineApi() {
    const q = document.getElementById('api-search-input').value.trim();
    if (!q) {
        loadCentralCatalogPreview();
        return;
    }
    const resC = document.getElementById('api-results');
    resC.innerHTML = `<p class="text-xs text-indigo-400">Searching local catalog & online APIs...</p>`;
    try {
        const res = await apiFetch(`/api/search?q=${encodeURIComponent(q)}&type=${encodeURIComponent(currentType)}`);
        const list = await res.json();
        renderCatalogResults(list);
    } catch (e) {
        resC.innerHTML = `<p class="text-xs text-red-400">Search error</p>`;
    }
}

async function triggerCatalogPrefetch() {
    showToast('Prefetching Anime, Manga, Novels & Marvel/DC Superheroes into SQLite...', 'info');
    const res = await apiFetch('/api/catalog/prefetch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pages: 2 })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await fetchCalendarAndNotifications();
        showToast(`Prefetched & cached ${data.cached} titles into central SQLite DB!`, 'success');
        loadCentralCatalogPreview();
    } else {
        showToast('Prefetch failed', 'error');
    }
}

function renderCatalogResults(list) {
    const resC = document.getElementById('api-results');
    if (!resC) return;

    const activeVault = mediaItems.filter(i => !i.is_trashed);
    const ownedTitles = new Set(activeVault.map(i => (i.title || '').toLowerCase().replace(/[^a-z0-9]+/g, '')));
    const ownedAnilist = new Set(activeVault.map(i => i.anilistId).filter(Boolean));
    const ownedMal = new Set(activeVault.map(i => i.malId).filter(Boolean));

    const unownedList = (list || []).filter(m => {
        if (m.anilistId && ownedAnilist.has(m.anilistId)) return false;
        if (m.malId && ownedMal.has(m.malId)) return false;
        const normT = (m.title || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
        if (normT && ownedTitles.has(normT)) return false;
        return true;
    });

    if (unownedList.length === 0) {
        resC.innerHTML = `<p class="text-xs text-slate-400">No unowned titles found for this view (titles already in your Vault are hidden automatically). Click 'Prefetch Central Catalog' above to cache more titles!</p>`;
        return;
    }

    resC.innerHTML = unownedList.map((m, idx) => {
        const sBadge = (m.release_season && m.season_year) ? `${m.release_season} ${m.season_year}` : (m.season_year || '');
        return `
            <div id="catalog-card-${idx}" class="bg-slate-950 p-3 rounded-xl border border-slate-800 flex items-center gap-4">
                <img src="${escapeHtml(m.thumbnail || 'https://placehold.co/100x150')}" class="w-12 h-16 object-cover rounded shrink-0">
                <div class="flex-1 min-w-0">
                    <div class="flex items-center gap-2">
                        <span class="px-1.5 py-0.5 text-[9px] font-bold uppercase rounded bg-indigo-500/20 text-indigo-300">${escapeHtml(m.type || currentType)}</span>
                        <h4 class="text-sm font-bold text-white truncate">${escapeHtml(m.title)}</h4>
                    </div>
                    <p class="text-xs text-slate-400 font-mono truncate">${escapeHtml(m.altTitles || '')}</p>
                    <div class="flex items-center gap-2 mt-1 flex-wrap">
                        <span class="text-[10px] text-indigo-400">${escapeHtml(m.release_status || 'Released')}</span>
                        ${sBadge ? `<span class="text-[10px] text-emerald-400 font-semibold">🗓️ ${escapeHtml(String(sBadge))}</span>` : ''}
                        ${m.mean_score ? `<span class="text-[10px] text-amber-400 font-bold">★ ${(m.mean_score / 10).toFixed(1)}</span>` : ''}
                        ${(m.genres || []).slice(0, 3).map(g => `<span class="text-[9px] px-1.5 py-0.2 bg-slate-900 border border-slate-800 text-slate-300 rounded">${escapeHtml(g)}</span>`).join('')}
                    </div>
                </div>
                <div class="flex flex-col gap-1.5 shrink-0">
                    <button onclick='importCatalogResult(${JSON.stringify(m).replace(/'/g, "&#39;")}, "catalog-card-${idx}", false)' class="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-xs font-semibold shadow">
                        + Quick Add
                    </button>
                    <button onclick='importCatalogResult(${JSON.stringify(m).replace(/'/g, "&#39;")}, "catalog-card-${idx}", true)' class="px-2.5 py-1 bg-slate-900 hover:bg-slate-800 text-amber-300 border border-slate-800 rounded-lg text-[10px] font-semibold">
                        📥 To Inbox
                    </button>
                </div>
            </div>
        `;
    }).join('');
}

async function importCatalogResult(m, cardDomId = null, toInbox = false) {
    const resolvedType = m.type || currentType;
    const defaultStatus = toInbox ? 'To Review' : (['manga', 'novel'].includes(resolvedType) ? 'Plan to Read' : 'Plan to Watch');
    const newItem = {
        id: m.anilistId ? `anilist-${m.anilistId}` : (m.malId ? `mal-${resolvedType}-${m.malId}` : `item-${Date.now()}`),
        type: resolvedType,
        anilistId: m.anilistId || null,
        malId: m.malId || null,
        simklId: m.simklId || null,
        tmdbId: m.tmdbId || null,
        imdbId: m.imdbId || null,
        title: m.title,
        altTitles: m.altTitles || '',
        thumbnail: m.thumbnail || '',
        status: defaultStatus,
        progress: 0,
        total: m.total || 0,
        progress_unit: ['manga', 'novel'].includes(resolvedType) ? 'chapters' : 'episodes',
        score: 0,
        notes: '',
        genres: m.genres || [],
        description: m.description || '',
        release_status: m.release_status || '',
        release_season: (m.release_season || '').toUpperCase(),
        season_year: m.season_year || 0,
        is_shared: false
    };
    await saveItemToDB(newItem);
    await loadItems();
    renderApp();
    if (cardDomId) {
        const el = document.getElementById(cardDomId);
        if (el) el.remove();
    }
    showToast(toInbox ? `📥 Saved "${m.title}" to your Inbox (To Review)!` : `Quick-Added "${m.title}" to your Vault!`, 'success');
}