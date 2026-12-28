// ============================================================================
// MediaVault Pro v6.0 — Cookie-Secured OAuth, Dry-Run Sync & Catalog (app-sync.js)
// ============================================================================
// [DEV NOTE - Security & Sync Upgrades in v6.0]:
// 1. Cookie-Secured OAuth Popup: startOAuthLogin() opens /api/oauth/start
//    via authenticated POST using the browser's HttpOnly session cookie without
//    exposing tokens or state in URLs.
// 2. XSS-Safe Catalog Rendering: Uses addEventListener instead of inline onclick/onerror.
// ============================================================================

let lastRenderedCatalogItems = [];

function isAniListConnected() { return Boolean(userSettingsCache.anilist_connected); }
function isMalConnected() { return Boolean(userSettingsCache.mal_connected); }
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
            document.getElementById('srv-anilist-cid').value = serverOAuthConfigCache.anilist_client_id || '';
            document.getElementById('srv-mal-cid').value = serverOAuthConfigCache.mal_client_id || '';
            document.getElementById('srv-simkl-cid').value = serverOAuthConfigCache.simkl_client_id || '';
            document.getElementById('srv-trakt-cid').value = serverOAuthConfigCache.trakt_client_id || '';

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
            setSecretPlaceholder('srv-simkl-sec', serverOAuthConfigCache.simkl_has_secret, 'Simkl');
            setSecretPlaceholder('srv-trakt-sec', serverOAuthConfigCache.trakt_has_secret, 'Trakt');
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
    const dryBox = document.getElementById('sync-dry-run-box');
    const dryContent = document.getElementById('sync-dry-run-content');
    if (dryBox && dryContent) {
        dryBox.classList.remove('hidden');
        dryContent.innerHTML = `<p class="text-xs text-indigo-300 animate-pulse">Running ${escapeHtml(provider.toUpperCase())} ${escapeHtml(direction.toUpperCase())} Dry-Run Preview (no changes written yet)...</p>`;
    }

    let itemsPayload = [];
    if (direction === 'push') {
        itemsPayload = (provider === 'anilist' || provider === 'mal')
            ? mediaItems.filter(i => ['anime', 'manga', 'novel'].includes(i.type))
            : mediaItems.filter(i => !['manga', 'novel'].includes(i.type));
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
                        <span class="text-xs font-bold text-white">🔍 ${escapeHtml(data.provider)} Pull Dry-Run Preview (${parseInt(data.total_remote) || 0} remote entries)</span>
                        <button type="button" id="close-dry-run-btn" class="text-slate-400 hover:text-white text-xs">Close ✕</button>
                    </div>
                    <div class="grid grid-cols-4 gap-2 text-center">
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">New to Add</p><p class="text-sm font-bold text-emerald-400">+${parseInt(data.to_add_count) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Will Update</p><p class="text-sm font-bold text-indigo-400">${parseInt(data.to_update_count) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">🔒 Protected</p><p class="text-sm font-bold text-amber-400">${parseInt(data.locked_skipped_count) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Unchanged</p><p class="text-sm font-bold text-slate-400">${parseInt(data.unchanged_count) || 0}</p></div>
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
                        <button type="button" id="close-dry-run-btn" class="text-slate-400 hover:text-white text-xs">Close ✕</button>
                    </div>
                    <div class="grid grid-cols-3 gap-2 text-center">
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Would Push</p><p class="text-sm font-bold text-emerald-400">${parseInt(data.would_sync_count) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Unchanged / Skipped</p><p class="text-sm font-bold text-slate-400">${parseInt(data.unchanged_or_skipped_count) || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">🔒 Local-Only Excluded</p><p class="text-sm font-bold text-amber-400">${parseInt(data.local_only_excluded) || 0}</p></div>
                    </div>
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
        showToast('Encrypted & saved Server OAuth App Credentials for all users!', 'success');
    } else {
        showToast(data.error || 'Failed to save OAuth config', 'error');
    }
}

async function refreshOAuthStatusBadges() {
    const setBadge = (id, connected) => {
        const el = document.getElementById(id);
        if (!el) return;
        if (connected) {
            el.className = "text-[11px] text-emerald-400 font-bold";
            el.innerText = "✓ Connected via OAuth";
        } else {
            el.className = "text-[11px] text-slate-400";
            el.innerText = "Not Connected";
        }
    };
    setBadge('anilist-user-badge', isAniListConnected());
    setBadge('mal-status-badge', isMalConnected());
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
            await fetchCalendarAndNotifications();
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
    showToast('Pulling Anime, Movies & TV Shows from Simkl...', 'info');
    const res = await apiFetch('/api/simkl/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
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
    showToast('Pulling Movies & TV Shows from Trakt.tv...', 'info');
    const res = await apiFetch('/api/trakt/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({})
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
            await fetchCalendarAndNotifications();
            showToast(`Trakt Push: ${data.synced || 0} synced, ${data.skipped || 0} skipped (${data.local_only_excluded || 0} local-only).`, 'success');
        } else {
            showToast(data.error || 'Trakt Push Error', 'error');
        }
    } catch (e) {
        showToast('Trakt Push continuing in background on server...', 'info');
    }
}

// --- CENTRAL CATALOG & QUICK ADD ---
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
    showToast('Prefetching Anime, Manga, Novels & Superheroes into SQLite...', 'info');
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

    lastRenderedCatalogItems = unownedList;

    if (unownedList.length === 0) {
        resC.innerHTML = `<p class="text-xs text-slate-400">No unowned titles found for this view (titles already in your Vault are hidden automatically). Click 'Prefetch Central Catalog' above to cache more titles!</p>`;
        return;
    }

    resC.innerHTML = unownedList.map((m, idx) => {
        const sBadge = (m.release_season && m.season_year) ? `${m.release_season} ${m.season_year}` : (m.season_year || '');
        const safeThumb = escapeHtml(sanitizeExternalUrl(m.thumbnail, 'https://placehold.co/100x150'));
        return `
            <div id="catalog-card-${idx}" class="bg-slate-950 p-3 rounded-xl border border-slate-800 flex items-center gap-4">
                <img src="${safeThumb}" data-fallback-thumb="1" class="w-12 h-16 object-cover rounded shrink-0">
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
                    <button type="button" data-catalog-idx="${idx}" data-card-id="catalog-card-${idx}" data-to-inbox="false" class="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-xs font-semibold shadow">
                        + Quick Add
                    </button>
                    <button type="button" data-catalog-idx="${idx}" data-card-id="catalog-card-${idx}" data-to-inbox="true" class="px-2.5 py-1 bg-slate-900 hover:bg-slate-800 text-amber-300 border border-slate-800 rounded-lg text-[10px] font-semibold">
                        📥 To Inbox
                    </button>
                </div>
            </div>
        `;
    }).join('');

    resC.querySelectorAll('img[data-fallback-thumb]').forEach(img => {
        img.addEventListener('error', () => { img.src = 'https://placehold.co/100x150'; }, { once: true });
    });
    resC.querySelectorAll('button[data-catalog-idx]').forEach(btn => {
        btn.addEventListener('click', () => {
            const idx = parseInt(btn.getAttribute('data-catalog-idx'), 10);
            const cardId = btn.getAttribute('data-card-id');
            const toInbox = btn.getAttribute('data-to-inbox') === 'true';
            importCatalogResultByIndex(idx, cardId, toInbox);
        });
    });
}

async function importCatalogResultByIndex(idx, cardDomId = null, toInbox = false) {
    const m = lastRenderedCatalogItems[idx];
    if (!m) return;
    await importCatalogResult(m, cardDomId, toInbox);
}

async function importCatalogResult(m, cardDomId = null, toInbox = false) {
    const rawType = (m.type || currentType).toLowerCase();
    const resolvedType = rawType === 'kdrama' ? 'tv' : rawType;
    const genresList = Array.isArray(m.genres) ? [...m.genres] : [];
    if (rawType === 'kdrama' && !genresList.includes('K-Drama')) {
        genresList.unshift('K-Drama');
    }
    const defaultStatus = toInbox ? 'To Review' : (['manga', 'novel'].includes(resolvedType) ? 'Plan to Read' : 'Plan to Watch');
    const newItem = {
        id: m.anilistId ? `anilist-${m.anilistId}` : (m.malId ? `mal-${resolvedType}-${m.malId}` : `item-${Date.now()}`),
        type: resolvedType,
        anilistId: m.anilistId ? parseInt(m.anilistId) : null,
        malId: m.malId ? parseInt(m.malId) : null,
        simklId: m.simklId ? parseInt(m.simklId) : null,
        tmdbId: m.tmdbId ? parseInt(m.tmdbId) : null,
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
        genres: genresList,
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