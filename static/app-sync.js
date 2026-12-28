// ============================================================================
// MediaVault Pro — 1-Click OAuth, Multi-Platform Sync & Delta Push (app-sync.js)
// ============================================================================

function getAniListToken() { return userSettingsCache.anilist_access_token || ''; }
function getMalAccessToken() { return userSettingsCache.mal_access_token || ''; }
function getSimklAccessToken() { return userSettingsCache.simkl_access_token || ''; }
function getTraktAccessToken() { return userSettingsCache.trakt_access_token || ''; }

function openSyncSettingsModal() {
    document.getElementById('anilist-token-input').value = getAniListToken();
    document.getElementById('mal-token-input').value = getMalAccessToken();
    document.getElementById('simkl-token-input').value = getSimklAccessToken();
    document.getElementById('trakt-token-input').value = getTraktAccessToken();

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
    const aniToken = getAniListToken();
    const aniBadge = document.getElementById('anilist-user-badge');
    if (aniBadge) {
        aniBadge.className = aniToken ? "text-[11px] text-emerald-400 font-bold" : "text-[11px] text-slate-400";
        aniBadge.innerText = aniToken ? "✓ Connected via OAuth" : "Not Connected";
    }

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

// --- ANILIST PULL & PUSH ---
async function pullFromAniList() {
    if (isReadOnlyVault()) return;
    showToast('Pulling Anime & Manga from AniList...', 'info');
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
            fetchAppNotificationsAndReminders();
            showToast(`AniList Pull Complete! Synced ${data.count} titles.`, 'success');
            pushPersistentNotification('AniList Pull Complete', `Successfully synced ${data.count} titles from AniList.`, 'SYNC');
        } else {
            showToast(data.error || 'AniList pull failed', 'error');
        }
    } catch (e) {
        showToast('AniList pull request failed', 'error');
    }
}

async function syncSingleToAniList(item) {
    const token = getAniListToken();
    if (!token) { showToast('Connect AniList first!', 'error'); return false; }

    let targetId = item.anilistId;
    if (!targetId) {
        try {
            const sRes = await fetch('https://graphql.anilist.co', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    query: `query ($s: String, $t: MediaType) { Media (search: $s, type: $t) { id } }`,
                    variables: { s: item.title, t: item.type === 'anime' ? 'ANIME' : 'MANGA' }
                })
            });
            const sData = await sRes.json();
            if (sData.data?.Media?.id) {
                targetId = sData.data.Media.id;
                item.anilistId = targetId;
                await saveItemToDB(item);
            }
        } catch (e) {}
    }
    if (!targetId) return false;

    let statusEnum = 'CURRENT';
    if (item.status === 'Completed') statusEnum = 'COMPLETED';
    else if (item.status === 'On Hold') statusEnum = 'PAUSED';
    else if (item.status === 'Dropped') statusEnum = 'DROPPED';
    else if (['Plan to Watch', 'Plan to Read'].includes(item.status)) statusEnum = 'PLANNING';

    try {
        const res = await fetch('https://graphql.anilist.co', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${token}` },
            body: JSON.stringify({
                query: `mutation ($id: Int, $status: MediaListStatus, $progress: Int, $score: Float) { SaveMediaListEntry (mediaId: $id, status: $status, progress: $progress, score: $score) { id } }`,
                variables: { 
                    id: parseInt(targetId), 
                    status: statusEnum, 
                    progress: parseInt(item.progress || 0),
                    score: parseFloat(item.score || 0) 
                }
            })
        });
        const d = await res.json();
        return !!d.data?.SaveMediaListEntry;
    } catch (e) { return false; }
}

async function pushAllToAniList() {
    const currentItems = mediaItems.filter(i => i.type === 'anime' || i.type === 'manga');
    showToast(`Pushing ${currentItems.length} items to AniList...`, 'info');
    let okCount = 0;
    for (let item of currentItems) {
        if (await syncSingleToAniList(item)) okCount++;
        await new Promise(r => setTimeout(r, 350));
    }
    showToast(`AniList Push Complete! Synced ${okCount} titles.`, 'success');
    pushPersistentNotification('AniList Push Complete', `Pushed ${okCount} titles successfully.`, 'SYNC');
}

// --- MYANIMELIST PULL & DELTA PUSH ---
async function pullFromMAL() {
    if (isReadOnlyVault()) return;
    showToast('Pulling from MyAnimeList (English Titles & Sequels)...', 'info');
    const res = await apiFetch('/api/mal/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getMalAccessToken() })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems(); renderApp();
        fetchAppNotificationsAndReminders();
        showToast(`MAL Pull Complete! Imported ${data.count} titles.`, 'success');
        pushPersistentNotification('MAL Pull Complete', `Successfully imported ${data.count} titles from MyAnimeList.`, 'SYNC');
    } else showToast(data.error || 'MAL Pull failed', 'error');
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
    const items = mediaItems.filter(i => i.type === 'anime' || i.type === 'manga');
    showToast(`Smart Delta Pushing ${items.length} titles to MAL...`, 'info');
    const res = await apiFetch('/api/mal/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getMalAccessToken(), items })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        const synced = data.synced || 0;
        const skipped = data.skipped || 0;
        const failed = data.failed || 0;
        showToast(`MAL Push: ${synced} synced, ${skipped} unchanged, ${failed} failed.`, 'success');
        pushPersistentNotification('MAL Push Summary', `Synced ${synced} titles. Skipped: ${skipped}, Failed: ${failed}.`, 'SYNC');
    } else {
        showToast(data.error || 'MAL Push Error', 'error');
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
        await loadItems(); renderApp();
        showToast(`Simkl Pull Complete! Synced ${data.count} titles.`, 'success');
        pushPersistentNotification('Simkl Pull Complete', `Successfully imported ${data.count} titles from Simkl.`, 'SYNC');
    } else showToast(data.error || 'Simkl Pull failed', 'error');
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
    const items = mediaItems.filter(i => i.type !== 'manga');
    showToast(`Pushing ${items.length} titles to Simkl...`, 'info');
    try {
        const res = await apiFetch('/api/simkl/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: getSimklAccessToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            const synced = data.synced || 0;
            const skipped = data.skipped || 0;
            const failed = data.failed || 0;
            showToast(`Simkl Push: ${synced} synced, ${skipped} skipped, ${failed} failed.`, 'success');
            pushPersistentNotification('Simkl Push Summary', `Synced ${synced} titles. Skipped: ${skipped}, Failed: ${failed}.`, 'SYNC');
        } else {
            showToast(data.error || 'Simkl Push Error', 'error');
        }
    } catch (err) {
        showToast('Simkl Push failed', 'error');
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
        await loadItems(); renderApp();
        showToast(`Trakt Pull Complete! Synced ${data.count} titles.`, 'success');
        pushPersistentNotification('Trakt Pull Complete', `Successfully imported ${data.count} titles from Trakt.`, 'SYNC');
    } else showToast(data.error || 'Trakt Pull failed', 'error');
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
    const items = mediaItems.filter(i => i.type !== 'manga');
    showToast(`Pushing ${items.length} titles to Trakt.tv...`, 'info');
    try {
        const res = await apiFetch('/api/trakt/push', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: getTraktAccessToken(), items })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            const synced = data.synced || 0;
            const skipped = data.skipped || 0;
            const failed = data.failed || 0;
            showToast(`Trakt Push: ${synced} synced, ${skipped} skipped, ${failed} failed.`, 'success');
            pushPersistentNotification('Trakt Push Summary', `Synced ${synced} titles. Skipped: ${skipped}, Failed: ${failed}.`, 'SYNC');
        } else {
            showToast(data.error || 'Trakt Push Error', 'error');
        }
    } catch (e) {
        showToast('Trakt Push failed', 'error');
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
    resC.innerHTML = `<p class="text-xs text-indigo-400">Loading local catalog cache...</p>`;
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
    showToast('Prefetching trending titles from AniList into local SQLite...', 'info');
    const res = await apiFetch('/api/catalog/prefetch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pages: 2 })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        showToast(`Prefetched & cached ${data.cached} titles into central SQLite DB!`, 'success');
        loadCentralCatalogPreview();
    } else {
        showToast('Prefetch failed', 'error');
    }
}

function renderCatalogResults(list) {
    const resC = document.getElementById('api-results');
    if (!list || list.length === 0) {
        resC.innerHTML = `<p class="text-xs text-slate-400">No results found. Click 'Prefetch Central Catalog' above to load popular titles offline!</p>`;
        return;
    }
    resC.innerHTML = list.map(m => `
        <div class="bg-slate-950 p-3 rounded-xl border border-slate-800 flex items-center gap-4">
            <img src="${escapeHtml(m.thumbnail || 'https://placehold.co/100x150')}" class="w-12 h-16 object-cover rounded">
            <div class="flex-1 min-w-0">
                <h4 class="text-sm font-bold text-white truncate">${escapeHtml(m.title)}</h4>
                <p class="text-xs text-slate-400 font-mono truncate">${escapeHtml(m.altTitles || '')}</p>
                <div class="flex items-center gap-2 mt-1">
                    <span class="text-[10px] text-indigo-400">${escapeHtml(m.release_status || 'Released')}</span>
                    ${m.mean_score ? `<span class="text-[10px] text-amber-400 font-bold">★ ${m.mean_score / 10}</span>` : ''}
                </div>
            </div>
            <button onclick='importCatalogResult(${JSON.stringify(m).replace(/'/g, "&#39;")})' class="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded text-xs font-semibold shrink-0">
                + Quick Add
            </button>
        </div>
    `).join('');
}

async function importCatalogResult(m) {
    closeApiSearchModal();
    const newItem = {
        id: m.anilistId ? `anilist-${m.anilistId}` : (m.malId ? `mal-${m.malId}` : `item-${Date.now()}`),
        type: m.type || currentType,
        anilistId: m.anilistId || null,
        malId: m.malId || null,
        simklId: m.simklId || null,
        tmdbId: m.tmdbId || null,
        imdbId: m.imdbId || null,
        title: m.title,
        altTitles: m.altTitles || '',
        thumbnail: m.thumbnail || '',
        status: m.type === 'manga' ? 'Plan to Read' : 'Plan to Watch',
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
    showToast(`Quick-Added "${m.title}" to your Vault!`, 'success');
}