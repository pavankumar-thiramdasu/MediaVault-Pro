// ============================================================================
// MediaVault Pro v7.0 — 1-Click OAuth Popup, Unified Sync All + Live Progress
// Bar, Dry-Run Preview & Provider Sync (static/js/sync.js)
// ============================================================================

const ALL_SYNC_PROVIDERS = [
    { id: 'anilist', name: 'AniList', check: () => isAniListConnected(), filter: (i) => ['anime', 'manga', 'novel'].includes(i.type) },
    { id: 'mal', name: 'MyAnimeList', check: () => isMalConnected(), filter: (i) => ['anime', 'manga', 'novel'].includes(i.type) },
    { id: 'comick', name: 'Comick.dev', check: () => isComickConnected(), filter: (i) => ['anime', 'manga', 'novel'].includes(i.type) },
    { id: 'mangabaka', name: 'MangaBaka', check: () => isMangaBakaConnected(), filter: (i) => ['manga', 'novel'].includes(i.type) },
    { id: 'simkl', name: 'Simkl', check: () => isSimklConnected(), filter: (i) => !['manga', 'novel'].includes(i.type) },
    { id: 'trakt', name: 'Trakt.tv', check: () => isTraktConnected(), filter: (i) => !['manga', 'novel'].includes(i.type) },
];

let unifiedSyncRunning = false;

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

function getConnectedProvidersList() {
    return ALL_SYNC_PROVIDERS.filter((p) => p.check());
}

function updateConnectedSyncSummary() {
    const summaryEl = document.getElementById('sync-connected-summary');
    const pushBtn = document.getElementById('sync-all-push-btn');
    const pullBtn = document.getElementById('sync-all-pull-btn');
    const connected = getConnectedProvidersList();

    if (summaryEl) {
        if (connected.length === 0) {
            summaryEl.innerText = 'Connect at least 1 tracker below to enable 1-Click Sync All.';
        } else {
            summaryEl.innerText = `Connected (${connected.length}): ${connected.map((p) => p.name).join(' • ')}`;
        }
    }
    if (pushBtn) pushBtn.disabled = unifiedSyncRunning || connected.length === 0;
    if (pullBtn) pullBtn.disabled = unifiedSyncRunning || connected.length === 0;
}

function renderSyncProgressUI(label, pct, checklist = [], isActive = true) {
    const wrap = document.getElementById('sync-progress-wrapper');
    const lblEl = document.getElementById('sync-progress-label');
    const pctEl = document.getElementById('sync-progress-pct');
    const barEl = document.getElementById('sync-progress-bar');
    const listEl = document.getElementById('sync-provider-checklist');

    if (!wrap) return;
    wrap.classList.remove('hidden');

    const safePct = Math.max(0, Math.min(100, Math.round(pct)));
    if (lblEl) lblEl.innerText = label;
    if (pctEl) pctEl.innerText = `${safePct}%`;
    if (barEl) {
        barEl.style.width = `${safePct}%`;
        barEl.classList.toggle('mv-progress-active', isActive && safePct < 100);
    }

    if (listEl && Array.isArray(checklist)) {
        listEl.innerHTML = checklist.map((row) => {
            const cls = row.state === 'done'
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                : (row.state === 'error'
                    ? 'border-rose-500/40 bg-rose-500/10 text-rose-300'
                    : (row.state === 'running'
                        ? 'border-indigo-500/50 bg-indigo-500/15 text-indigo-200 animate-pulse-subtle'
                        : 'border-slate-800 bg-slate-900 text-slate-400'));
            const icon = row.state === 'done'
                ? '✓'
                : (row.state === 'error' ? '✕' : (row.state === 'running' ? '⏳' : '○'));
            return `
                <div class="px-2.5 py-1.5 rounded-lg border text-[11px] flex items-center justify-between gap-2 ${cls}">
                    <span class="font-bold truncate">${icon} ${escapeHtml(row.name)}</span>
                    <span class="text-[10px] font-mono shrink-0">${escapeHtml(row.detail || row.state)}</span>
                </div>
            `;
        }).join('');
    }
}

async function runSingleProviderWithProgress(providerId, providerName, direction, itemsPayload = []) {
    if (isReadOnlyVault() || !usePythonSQLite) return null;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to sync with external trackers.', 'info');
        return null;
    }

    const checklist = [{ id: providerId, name: providerName, state: 'running', detail: direction === 'push' ? `${itemsPayload.length} items` : 'Fetching...' }];
    renderSyncProgressUI(`${direction === 'push' ? 'Pushing to' : 'Pulling from'} ${providerName}...`, 22, checklist, true);

    try {
        const body = direction === 'push' ? { items: itemsPayload } : {};
        const res = await apiFetch(`/api/${encodeURIComponent(providerId)}/${encodeURIComponent(direction)}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        const data = await res.json();
        if (res.ok && data.success) {
            checklist[0].state = 'done';
            checklist[0].detail = direction === 'push'
                ? `${data.synced || 0} pushed`
                : `${data.count || 0} synced`;
            renderSyncProgressUI(`${providerName} ${direction} complete!`, 100, checklist, false);
            return { ok: true, data };
        }
        checklist[0].state = 'error';
        checklist[0].detail = 'Failed';
        renderSyncProgressUI(`${providerName} error: ${data.error || 'Sync failed'}`, 100, checklist, false);
        return { ok: false, data };
    } catch (e) {
        checklist[0].state = 'error';
        checklist[0].detail = 'Network err';
        renderSyncProgressUI(`${providerName} request failed`, 100, checklist, false);
        return { ok: false, data: { error: `${providerName} sync request failed` } };
    }
}

// --- UNIFIED "SYNC ALL CONNECTED TRACKERS" RUNNER (PUSH ALL & PULL ALL) ---
async function pushAllConnectedProviders() {
    if (unifiedSyncRunning || isReadOnlyVault() || !usePythonSQLite) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to push to trackers.', 'info');
        return;
    }
    const connected = getConnectedProvidersList();
    if (connected.length === 0) {
        showToast('No connected trackers found. Connect a provider first.', 'info');
        return;
    }

    unifiedSyncRunning = true;
    updateConnectedSyncSummary();

    const checklist = connected.map((p) => ({ id: p.id, name: p.name, state: 'pending', detail: 'Queued' }));
    renderSyncProgressUI(`Starting Smart Delta Push across ${connected.length} connected tracker(s)...`, 6, checklist, true);

    let totalSynced = 0;
    let totalFailed = 0;

    for (let idx = 0; idx < connected.length; idx++) {
        const prov = connected[idx];
        const items = mediaItems.filter((i) => !i.is_trashed && prov.filter(i));
        checklist[idx].state = 'running';
        checklist[idx].detail = `${items.length} titles...`;
        const startPct = Math.max(10, Math.round((idx / connected.length) * 100));
        renderSyncProgressUI(`Pushing (${idx + 1}/${connected.length}): ${prov.name}...`, startPct, checklist, true);

        try {
            const res = await apiFetch(`/api/${encodeURIComponent(prov.id)}/push`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ items })
            });
            const data = await res.json();
            if (res.ok && data.success) {
                const syncedCnt = int(data.synced || 0);
                totalSynced += syncedCnt;
                checklist[idx].state = 'done';
                checklist[idx].detail = `${syncedCnt} pushed, ${int(data.skipped || 0)} skip`;
            } else {
                totalFailed += 1;
                checklist[idx].state = 'error';
                checklist[idx].detail = (data.error || 'Error').slice(0, 26);
            }
        } catch (err) {
            totalFailed += 1;
            checklist[idx].state = 'error';
            checklist[idx].detail = 'Request error';
        }

        const donePct = Math.round(((idx + 1) / connected.length) * 100);
        renderSyncProgressUI(
            idx + 1 < connected.length ? `Finished ${prov.name} — moving to next...` : `Unified Push Complete (${totalSynced} synced, ${totalFailed} provider error(s))`,
            donePct,
            checklist,
            idx + 1 < connected.length
        );
    }

    unifiedSyncRunning = false;
    updateConnectedSyncSummary();
    if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
    showToast(
        `⚡ Push All Connected finished: ${totalSynced} title update(s) pushed across ${connected.length} tracker(s)${totalFailed ? ` (${totalFailed} error)` : ''}.`,
        totalFailed === 0 ? 'success' : 'info'
    );
}

async function pullAllConnectedProviders() {
    if (unifiedSyncRunning || isReadOnlyVault() || !usePythonSQLite) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to pull from trackers.', 'info');
        return;
    }
    const connected = getConnectedProvidersList();
    if (connected.length === 0) {
        showToast('No connected trackers found. Connect a provider first.', 'info');
        return;
    }

    unifiedSyncRunning = true;
    updateConnectedSyncSummary();

    const checklist = connected.map((p) => ({ id: p.id, name: p.name, state: 'pending', detail: 'Queued' }));
    renderSyncProgressUI(`Pulling from ${connected.length} connected tracker(s)...`, 6, checklist, true);

    let totalPulled = 0;
    let totalFailed = 0;

    for (let idx = 0; idx < connected.length; idx++) {
        const prov = connected[idx];
        checklist[idx].state = 'running';
        checklist[idx].detail = 'Pulling...';
        const startPct = Math.max(10, Math.round((idx / connected.length) * 100));
        renderSyncProgressUI(`Pulling (${idx + 1}/${connected.length}): ${prov.name}...`, startPct, checklist, true);

        try {
            const res = await apiFetch(`/api/${encodeURIComponent(prov.id)}/pull`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({})
            });
            const data = await res.json();
            if (res.ok && data.success) {
                const cnt = int(data.count || 0);
                totalPulled += cnt;
                checklist[idx].state = 'done';
                checklist[idx].detail = `${cnt} titles`;
            } else {
                totalFailed += 1;
                checklist[idx].state = 'error';
                checklist[idx].detail = (data.error || 'Error').slice(0, 26);
            }
        } catch (err) {
            totalFailed += 1;
            checklist[idx].state = 'error';
            checklist[idx].detail = 'Request error';
        }

        const donePct = Math.round(((idx + 1) / connected.length) * 100);
        renderSyncProgressUI(
            idx + 1 < connected.length ? `Finished ${prov.name} — moving to next...` : `Unified Pull Complete (${totalPulled} synced entries)`,
            donePct,
            checklist,
            idx + 1 < connected.length
        );
    }

    unifiedSyncRunning = false;
    updateConnectedSyncSummary();
    await loadItems();
    if (typeof renderApp === 'function') renderApp();
    if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
    await loadUndoSnapshotsInSyncModal();
    showToast(
        `⬇️ Pull All Connected complete (${totalPulled} synced entries${totalFailed ? `, ${totalFailed} error` : ''}).`,
        totalFailed === 0 ? 'success' : 'info'
    );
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
    updateConnectedSyncSummary();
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
    showToast('Pulling Anime, Manga & Light Novels from AniList...', 'info');
    const res = await runSingleProviderWithProgress('anilist', 'AniList', 'pull');
    if (res && res.ok) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`AniList Pull Complete! Synced ${res.data.count} titles.`, 'success', res.data.snapshot_id || null);
    } else if (res) {
        showToast(res.data.error || 'AniList pull failed', 'error');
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
    const res = await runSingleProviderWithProgress('anilist', 'AniList', 'push', items);
    if (res && res.ok) {
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        const d = res.data;
        showToast(`AniList Push: ${d.synced || 0} synced, ${d.skipped || 0} unchanged (${d.local_only_excluded || 0} local-only), ${d.failed || 0} failed.`, 'success');
    } else if (res) {
        showToast(res.data.error || 'AniList Push Error', 'error');
    }
}

// --- MYANIMELIST PULL & PUSH ---
async function pullFromMAL() {
    showToast('Pulling Anime, Manga & Light Novels from MyAnimeList...', 'info');
    const res = await runSingleProviderWithProgress('mal', 'MyAnimeList', 'pull');
    if (res && res.ok) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`MAL Pull Complete! Imported ${res.data.count} titles.`, 'success', res.data.snapshot_id || null);
    } else if (res) {
        showToast(res.data.error || 'MAL Pull failed', 'error');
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
    const res = await runSingleProviderWithProgress('mal', 'MyAnimeList', 'push', items);
    if (res && res.ok) {
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        const d = res.data;
        showToast(`MAL Push: ${d.synced || 0} synced, ${d.skipped || 0} unchanged (${d.local_only_excluded || 0} local-only), ${d.failed || 0} failed.`, 'success');
    } else if (res) {
        showToast(res.data.error || 'MAL Push Error', 'error');
    }
}

// --- COMICK.DEV PULL & PUSH ---
async function pullFromComick() {
    showToast('Pulling Manhwa, Manga & Anime from Comick.dev...', 'info');
    const res = await runSingleProviderWithProgress('comick', 'Comick.dev', 'pull');
    if (res && res.ok) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`Comick Pull Complete! Synced ${res.data.count} titles.`, 'success', res.data.snapshot_id || null);
    } else if (res) {
        showToast(res.data.error || 'Comick pull failed', 'error');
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
    const res = await runSingleProviderWithProgress('comick', 'Comick.dev', 'push', items);
    if (res && res.ok) {
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        const d = res.data;
        showToast(`Comick Push: ${d.synced || 0} synced, ${d.skipped || 0} unchanged/unmatched (${d.local_only_excluded || 0} local-only), ${d.failed || 0} failed.`, 'success');
    } else if (res) {
        showToast(res.data.error || 'Comick Push Error', 'error');
    }
}

// --- MANGABAKA PULL & PUSH (MANGA, MANHWA, MANHUA & NOVELS ONLY) ---
async function pullFromMangaBaka() {
    showToast('Pulling Manga, Manhwa, Manhua & Novels from MangaBaka...', 'info');
    const res = await runSingleProviderWithProgress('mangabaka', 'MangaBaka', 'pull');
    if (res && res.ok) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`MangaBaka Pull Complete! Synced ${res.data.count} titles.`, 'success', res.data.snapshot_id || null);
    } else if (res) {
        showToast(res.data.error || 'MangaBaka pull failed', 'error');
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
    const res = await runSingleProviderWithProgress('mangabaka', 'MangaBaka', 'push', items);
    if (res && res.ok) {
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        const d = res.data;
        const sgPart = (d.completion_safeguarded || 0) > 0 ? `, ${d.completion_safeguarded} ongoing safeguarded` : '';
        showToast(`MangaBaka Push: ${d.synced || 0} synced, ${d.skipped || 0} unchanged/unmatched (${d.local_only_excluded || 0} local-only${sgPart}), ${d.failed || 0} failed.`, 'success');
    } else if (res) {
        showToast(res.data.error || 'MangaBaka Push Error', 'error');
    }
}

// --- SIMKL PULL & PUSH ---
async function pullFromSimkl() {
    showToast('Pulling Anime, Movies & TV Shows from Simkl...', 'info');
    const res = await runSingleProviderWithProgress('simkl', 'Simkl', 'pull');
    if (res && res.ok) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`Simkl Pull Complete! Synced ${res.data.count} titles.`, 'success', res.data.snapshot_id || null);
    } else if (res) {
        showToast(res.data.error || 'Simkl Pull failed', 'error');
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
    const res = await runSingleProviderWithProgress('simkl', 'Simkl', 'push', items);
    if (res && res.ok) {
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        const d = res.data;
        showToast(`Simkl Push: ${d.synced || 0} synced, ${d.skipped || 0} skipped (${d.local_only_excluded || 0} local-only).`, 'success');
    } else if (res) {
        showToast(res.data.error || 'Simkl Push Error', 'error');
    }
}

// --- TRAKT.TV PULL & PUSH ---
async function pullFromTrakt() {
    showToast('Pulling Movies & TV Shows from Trakt.tv...', 'info');
    const res = await runSingleProviderWithProgress('trakt', 'Trakt.tv', 'pull');
    if (res && res.ok) {
        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        await loadUndoSnapshotsInSyncModal();
        showToast(`Trakt Pull Complete! Synced ${res.data.count} titles.`, 'success', res.data.snapshot_id || null);
    } else if (res) {
        showToast(res.data.error || 'Trakt Pull failed', 'error');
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
    const res = await runSingleProviderWithProgress('trakt', 'Trakt.tv', 'push', items);
    if (res && res.ok) {
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
        const d = res.data;
        showToast(`Trakt Push: ${d.synced || 0} synced, ${d.skipped || 0} skipped (${d.local_only_excluded || 0} local-only).`, 'success');
    } else if (res) {
        showToast(res.data.error || 'Trakt Push Error', 'error');
    }
}