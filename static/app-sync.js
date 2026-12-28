// ============================================================================
// MediaVault Pro v5.2 — Refresh-Proof Backend Sync, Auto-Sync & Catalog (app-sync.js)
// ============================================================================
// [DEV NOTE - Why Moving Pushes to the Backend Matters]:
// Previously, pushAllToAniList looped in browser JavaScript, so refreshing the
// page stopped the sync halfway. Now, all 4 providers (AniList, MAL, Simkl, Trakt)
// send 1 batch request to the Python server. Even if you refresh or close your
// browser tab, Python finishes the push in the background and logs the result!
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

function openSyncSettingsModal() {
    document.getElementById('anilist-token-input').value = getAniListToken();
    document.getElementById('mal-token-input').value = getMalAccessToken();
    document.getElementById('simkl-token-input').value = getSimklAccessToken();
    document.getElementById('trakt-token-input').value = getTraktAccessToken();

    const autoSyncChk = document.getElementById('auto-sync-progress-checkbox');
    if (autoSyncChk) {
        autoSyncChk.checked = isAutoSyncOnProgressEnabled();
    }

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
    lucide.createIcons();
}

function closeAniListModal() {
    document.getElementById('anilist-modal').classList.add('hidden');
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

// --- DEBOUNCED AUTO-SYNC ON + / - PROGRESS CHANGE ---
async function autoPushSingleItemIfConnected(item) {
    if (!usePythonSQLite || isReadOnlyVault() || !isAutoSyncOnProgressEnabled() || !item) return;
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

// --- ANILIST PULL & 100% REFRESH-PROOF BACKEND PUSH ---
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
            showToast(`AniList Pull Complete! Synced ${data.count} titles.`, 'success');
        } else {
            showToast(data.error || 'AniList pull failed', 'error');
        }
    } catch (e) {
        showToast('AniList pull request failed', 'error');
    }
}

async function syncSingleToAniList(item) {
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
    const items = mediaItems.filter(i => ['anime', 'manga', 'novel'].includes(i.type));
    showToast(`Smart Delta Pushing ${items.length} titles to AniList in background...`, 'info');
    try {
        const res = await apiFetch('/api/anilist/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: getAniListToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await fetchCalendarAndNotifications();
            showToast(`AniList Push: ${data.synced || 0} synced, ${data.skipped || 0} unchanged, ${data.failed || 0} failed.`, 'success');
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
        showToast(`MAL Pull Complete! Imported ${data.count} titles.`, 'success');
    } else {
        showToast(data.error || 'MAL Pull failed', 'error');
    }
}

async function syncSingleToMAL(item) {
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
    const items = mediaItems.filter(i => ['anime', 'manga', 'novel'].includes(i.type));
    showToast(`Smart Delta Pushing ${items.length} titles to MAL in background...`, 'info');
    try {
        const res = await apiFetch('/api/mal/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: getMalAccessToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await fetchCalendarAndNotifications();
            showToast(`MAL Push: ${data.synced || 0} synced, ${data.skipped || 0} unchanged, ${data.failed || 0} failed.`, 'success');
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
        showToast(`Simkl Pull Complete! Synced ${data.count} titles.`, 'success');
    } else {
        showToast(data.error || 'Simkl Pull failed', 'error');
    }
}

async function syncSingleToSimkl(item) {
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
    const items = mediaItems.filter(i => !['manga', 'novel'].includes(i.type));
    showToast(`Pushing ${items.length} titles to Simkl in background...`, 'info');
    try {
        const res = await apiFetch('/api/simkl/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: getSimklAccessToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await fetchCalendarAndNotifications();
            showToast(`Simkl Push: ${data.synced || 0} synced, ${data.skipped || 0} skipped, ${data.failed || 0} failed.`, 'success');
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
        showToast(`Trakt Pull Complete! Synced ${data.count} titles.`, 'success');
    } else {
        showToast(data.error || 'Trakt Pull failed', 'error');
    }
}

async function syncSingleToTrakt(item) {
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
    const items = mediaItems.filter(i => !['manga', 'novel'].includes(i.type));
    showToast(`Pushing ${items.length} titles to Trakt.tv in background...`, 'info');
    try {
        const res = await apiFetch('/api/trakt/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: getTraktAccessToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await fetchCalendarAndNotifications();
            showToast(`Trakt Push: ${data.synced || 0} synced, ${data.skipped || 0} skipped, ${data.failed || 0} failed.`, 'success');
        } else {
            showToast(data.error || 'Trakt Push Error', 'error');
        }
    } catch (e) {
        showToast('Trakt Push continuing in background on server...', 'info');
    }
}

// --- CENTRAL CATALOG & QUICK ADD (HIDES TITLES ALREADY IN YOUR VAULT!) ---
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

    // Also filter client-side against mediaItems so any just-added title is hidden immediately
    const ownedTitles = new Set(mediaItems.map(i => (i.title || '').toLowerCase().replace(/[^a-z0-9]+/g, '')));
    const ownedAnilist = new Set(mediaItems.map(i => i.anilistId).filter(Boolean));
    const ownedMal = new Set(mediaItems.map(i => i.malId).filter(Boolean));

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

    resC.innerHTML = unownedList.map((m, idx) => `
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
                    ${m.mean_score ? `<span class="text-[10px] text-amber-400 font-bold">★ ${(m.mean_score / 10).toFixed(1)}</span>` : ''}
                    ${(m.genres || []).slice(0, 3).map(g => `<span class="text-[9px] px-1.5 py-0.2 bg-slate-900 border border-slate-800 text-slate-300 rounded">${escapeHtml(g)}</span>`).join('')}
                </div>
            </div>
            <button onclick='importCatalogResult(${JSON.stringify(m).replace(/'/g, "&#39;")}, "catalog-card-${idx}")' class="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-xs font-semibold shrink-0 shadow">
                + Quick Add
            </button>
        </div>
    `).join('');
}

async function importCatalogResult(m, cardDomId = null) {
    const resolvedType = m.type || currentType;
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
        status: ['manga', 'novel'].includes(resolvedType) ? 'Plan to Read' : 'Plan to Watch',
        progress: 0,
        total: m.total || 0,
        score: 0,
        notes: '',
        genres: m.genres || [],
        description: m.description || '',
        release_status: m.release_status || '',
        season_year: m.season_year || 0,
        is_shared: false
    };
    await saveItemToDB(newItem);
    await loadItems();
    renderApp();
    // Immediately remove the added card from the Central Catalog modal so you don't see it again!
    if (cardDomId) {
        const el = document.getElementById(cardDomId);
        if (el) el.remove();
    }
    showToast(`Quick-Added "${m.title}" to your Vault!`, 'success');
}