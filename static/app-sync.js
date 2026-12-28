// ============================================================================
// MediaVault Pro — 1-Click OAuth & Multi-Platform Sync (app-sync.js)
// ============================================================================

function getAniListToken() { return userSettingsCache.anilist_access_token || ''; }
function getMalAccessToken() { return userSettingsCache.mal_access_token || ''; }
function getSimklAccessToken() { return userSettingsCache.simkl_access_token || ''; }
function getTraktAccessToken() { return userSettingsCache.trakt_access_token || ''; }

function openSyncSettingsModal() {
    document.getElementById('anilist-token-input').value = getAniListToken();
    document.getElementById('mal-token-input').value = getMalAccessToken();

    // Show Admin One-Time OAuth App Setup Box if logged in as admin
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



// function startOAuthLogin(provider) {
//     if (!usePythonSQLite) {
//         showToast('Run python app.py first to use 1-Click OAuth!', 'error');
//         return;
//     }
//     window.location.href = `/api/oauth/start?provider=${encodeURIComponent(provider)}&session=${encodeURIComponent(getSessionToken())}`;
// }

function startOAuthLogin(provider) {
    if (!usePythonSQLite) {
        showToast('Run python app.py first to use 1-Click OAuth!', 'error');
        return;
    }
    const authUrl = `/api/oauth/start?provider=${encodeURIComponent(provider)}&session=${encodeURIComponent(getSessionToken())}`;
    
    // Open in a clean popup window (~550x700 pixels) that users can easily see and close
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
        // Fallback if browser blocks popups: open in a new tab instead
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
    // 1. AniList Badge
    const aniBadge = document.getElementById('anilist-user-badge');
    const aniToken = getAniListToken();
    if (aniBadge) {
        if (!aniToken) {
            aniBadge.className = "text-[11px] text-slate-400";
            aniBadge.innerText = "Not Connected";
        } else {
            try {
                const res = await fetch('https://graphql.anilist.co', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${aniToken}` },
                    body: JSON.stringify({ query: "query { Viewer { id name } }" })
                });
                const d = await res.json();
                if (d.data?.Viewer) {
                    aniBadge.className = "text-[11px] text-emerald-400 font-bold";
                    aniBadge.innerText = `✓ Connected (${d.data.Viewer.name})`;
                } else {
                    aniBadge.className = "text-[11px] text-red-400";
                    aniBadge.innerText = "Token Expired";
                }
            } catch (e) {
                aniBadge.className = "text-[11px] text-emerald-400 font-bold";
                aniBadge.innerText = "✓ Token Saved";
            }
        }
    }

    // 2. MAL, Simkl, Trakt Badges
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
    await apiFetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(settingsObj)
    });
}

async function saveAndVerifyToken() {
    const token = document.getElementById('anilist-token-input').value.trim();
    await saveSettingsToBackend({ anilist_access_token: token });
    await refreshOAuthStatusBadges();
    showToast('Saved AniList token!', 'success');
}

async function saveMalConfig() {
    const tok = document.getElementById('mal-token-input').value.trim();
    await saveSettingsToBackend({ mal_access_token: tok });
    await refreshOAuthStatusBadges();
    showToast('Saved MAL token!', 'success');
}

async function saveSimklConfig() {
    const tok = document.getElementById('simkl-token-input').value.trim();
    saveSettingsToBackend({ simkl_access_token: tok });
    refreshOAuthStatusBadges();
    showToast('Saved Simkl token!', 'success');
}

async function saveTraktConfig() {
    const tok = document.getElementById('trakt-token-input').value.trim();
    saveSettingsToBackend({ trakt_access_token: tok });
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
            showToast(`AniList Pull Complete! Synced ${data.count} titles.`, 'success');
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
                query: `mutation ($id: Int, $status: MediaListStatus, $progress: Int) { SaveMediaListEntry (mediaId: $id, status: $status, progress: $progress) { id } }`,
                variables: { id: parseInt(targetId), status: statusEnum, progress: parseInt(item.progress || 0) }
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
}

// --- MYANIMELIST PULL & PUSH ---
async function pullFromMAL() {
    if (isReadOnlyVault()) return;
    showToast('Pulling from MyAnimeList...', 'info');
    const res = await apiFetch('/api/mal/pull', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getMalAccessToken() })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems(); renderApp();
        showToast(`MAL Pull Complete! Imported ${data.count} titles.`, 'success');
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
    showToast(`Syncing ${items.length} titles to MAL...`, 'info');
    const res = await apiFetch('/api/mal/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getMalAccessToken(), items })
    });
    const data = await res.json();
    if (res.ok && data.success) showToast(`MAL Push Complete! Synced ${data.synced} titles.`, 'success');
    else showToast(data.error || 'MAL Push Error', 'error');
}

// --- SIMKL PULL & PUSH (Anime, Movies, TV Shows, K-Dramas) ---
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
    const res = await apiFetch('/api/simkl/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getSimklAccessToken(), items })
    });
    const data = await res.json();
    if (res.ok && data.success) showToast(`Simkl Push Complete! Synced ${data.synced} titles.`, 'success');
    else showToast(data.error || 'Simkl Push Error', 'error');
}

// --- TRAKT.TV PULL & PUSH (Movies, TV Shows, K-Dramas) ---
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
    const res = await apiFetch('/api/trakt/push', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token: getTraktAccessToken(), items })
    });
    const data = await res.json();
    if (res.ok && data.success) showToast(`Trakt Push Complete! Synced ${data.synced} titles.`, 'success');
    else showToast(data.error || 'Trakt Push Error', 'error');
}

// --- UNIFIED AUTO-FETCH METADATA (ANILIST + SIMKL / TVMAZE / ITUNES) ---
function openApiSearchModal() {
    if (isReadOnlyVault()) return;
    document.getElementById('api-modal').classList.remove('hidden');
}
function closeApiSearchModal() { document.getElementById('api-modal').classList.add('hidden'); }

async function searchOnlineApi() {
    const q = document.getElementById('api-search-input').value.trim();
    if (!q) return;
    const resC = document.getElementById('api-results');
    resC.innerHTML = `<p class="text-xs text-indigo-400">Searching ${currentType.toUpperCase()} metadata...</p>`;

    // For Movies, TV Shows, and K-Dramas, use our Python unified search endpoint
    if (['movie', 'tv', 'kdrama'].includes(currentType) && usePythonSQLite) {
        try {
            const res = await apiFetch(`/api/search?q=${encodeURIComponent(q)}&type=${encodeURIComponent(currentType)}`);
            const list = await res.json();
            resC.innerHTML = (list || []).map(m => `
                <div class="bg-slate-950 p-3 rounded-xl border border-slate-800 flex items-center gap-4">
                    <img src="${escapeHtml(m.thumbnail || 'https://placehold.co/100x150')}" class="w-12 h-16 object-cover rounded">
                    <div class="flex-1 min-w-0">
                        <h4 class="text-sm font-bold text-white truncate">${escapeHtml(m.title)}</h4>
                        <p class="text-xs text-slate-400 font-mono truncate">${escapeHtml(m.altTitles || '')}</p>
                    </div>
                    <button onclick='importGenericApiResult(${JSON.stringify(m).replace(/'/g, "&#39;")})' class="px-3 py-1.5 bg-indigo-600 !text-white rounded text-xs font-semibold">Import</button>
                </div>
            `).join('') || '<p class="text-xs text-slate-400">No results found</p>';
            return;
        } catch (e) {}
    }

    // Default AniList GraphQL Search for Anime & Manga/Manhwa
    try {
        const query = `
            query ($search: String, $type: MediaType) {
                Page (page: 1, perPage: 6) {
                    media (search: $search, type: $type) {
                        id idMal title { romaji english native } coverImage { large } episodes chapters status genres description
                    }
                }
            }
        `;
        const res = await fetch('https://graphql.anilist.co', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ query, variables: { search: q, type: currentType === 'manga' ? 'MANGA' : 'ANIME' } })
        });
        const d = await res.json();
        const list = d.data?.Page?.media || [];
        resC.innerHTML = list.map(m => {
            const title = m.title.english || m.title.romaji;
            const altArr = [m.title.romaji, m.title.native, m.title.english].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i && v !== title);
            return `
                <div class="bg-slate-950 p-3 rounded-xl border border-slate-800 flex items-center gap-4">
                    <img src="${escapeHtml(m.coverImage?.large)}" class="w-12 h-16 object-cover rounded">
                    <div class="flex-1 min-w-0">
                        <h4 class="text-sm font-bold text-white truncate">${escapeHtml(title)}</h4>
                        <p class="text-xs text-slate-400 font-mono truncate">${escapeHtml(altArr.join(' | '))}</p>
                    </div>
                    <button onclick='importAniListApiResult(${JSON.stringify(m).replace(/'/g, "&#39;")})' class="px-3 py-1.5 bg-indigo-600 !text-white rounded text-xs font-semibold">Import</button>
                </div>
            `;
        }).join('') || '<p class="text-xs text-slate-400">No results</p>';
    } catch (err) {
        resC.innerHTML = '<p class="text-xs text-red-400">Search error</p>';
    }
}

function importGenericApiResult(m) {
    closeApiSearchModal();
    openEditModal();
    document.getElementById('edit-simkl-id').value = m.simklId || '';
    document.getElementById('edit-tmdb-id').value = m.tmdbId || '';
    document.getElementById('edit-imdb-id').value = m.imdbId || '';
    document.getElementById('edit-title').value = m.title || '';
    document.getElementById('edit-alt-titles').value = m.altTitles || '';
    document.getElementById('edit-thumbnail').value = m.thumbnail || '';
    document.getElementById('edit-total').value = m.total || 0;
    document.getElementById('edit-genres').value = (m.genres || []).join(', ');
    document.getElementById('edit-description').value = m.description || '';
    showToast('Imported metadata!', 'success');
}

function importAniListApiResult(m) {
    closeApiSearchModal();
    openEditModal();
    const primaryTitle = m.title.english || m.title.romaji || m.title.native;
    const altArr = [m.title.romaji, m.title.native, m.title.english].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i && v !== primaryTitle);
    document.getElementById('edit-anilist-id').value = m.id;
    document.getElementById('edit-mal-id').value = m.idMal || '';
    document.getElementById('edit-title').value = primaryTitle;
    document.getElementById('edit-alt-titles').value = altArr.join(' | ');
    document.getElementById('edit-thumbnail').value = m.coverImage?.large || '';
    document.getElementById('edit-total').value = currentType === 'manga' ? m.chapters || 0 : m.episodes || 0;
    document.getElementById('edit-genres').value = (m.genres || []).join(', ');
    document.getElementById('edit-description').value = m.description || '';
    showToast('Imported metadata!', 'success');
}

async function fetchAniListDetails(anilistId) {
    if (anilistDetailsCache.has(anilistId)) {
        renderAniListMediaDetails(anilistDetailsCache.get(anilistId));
        return;
    }
    const query = `
        query ($id: Int) {
            Media (id: $id) {
                meanScore popularity favourites
                characters (page: 1, perPage: 12, sort: [ROLE, RELEVANCE]) { nodes { name { full } image { large } } }
                staff (page: 1, perPage: 8, sort: [RELEVANCE]) { edges { role node { name { full } image { large } } } }
            }
        }
    `;
    try {
        const res = await fetch('https://graphql.anilist.co', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ query, variables: { id: anilistId } })
        });
        const d = await res.json();
        if (d.data?.Media) {
            anilistDetailsCache.set(anilistId, d.data.Media);
            renderAniListMediaDetails(d.data.Media);
        }
    } catch (e) {}
}

function renderAniListMediaDetails(m) {
    document.getElementById('detail-characters-grid').innerHTML = (m.characters?.nodes || []).map(c => `
        <div class="bg-slate-950 p-2 rounded-xl border border-slate-800 flex items-center space-x-3">
            <img src="${escapeHtml(c.image?.large)}" class="w-10 h-10 object-cover rounded">
            <p class="text-xs font-bold text-white truncate">${escapeHtml(c.name?.full)}</p>
        </div>
    `).join('') || '<p class="text-xs text-slate-500">No characters found.</p>';

    document.getElementById('detail-staff-grid').innerHTML = (m.staff?.edges || []).map(s => `
        <div class="bg-slate-950 p-2 rounded-xl border border-slate-800 flex items-center space-x-3">
            <img src="${escapeHtml(s.node?.image?.large)}" class="w-10 h-10 object-cover rounded">
            <div class="min-w-0">
                <p class="text-xs font-bold text-white truncate">${escapeHtml(s.node?.name?.full)}</p>
                <p class="text-[10px] text-slate-400 truncate">${escapeHtml(s.role)}</p>
            </div>
        </div>
    `).join('') || '<p class="text-xs text-slate-500">No staff found.</p>';

    document.getElementById('detail-stats-container').innerHTML = `
        <div class="bg-slate-950 p-3 rounded-xl border border-slate-800"><p class="text-[11px] text-slate-400">Mean Score</p><p class="text-lg font-bold text-white">${m.meanScore || 'N/A'}</p></div>
        <div class="bg-slate-950 p-3 rounded-xl border border-slate-800"><p class="text-[11px] text-slate-400">Popularity</p><p class="text-lg font-bold text-white">${m.popularity?.toLocaleString() || 'N/A'}</p></div>
        <div class="bg-slate-950 p-3 rounded-xl border border-slate-800"><p class="text-[11px] text-slate-400">Favourites</p><p class="text-lg font-bold text-white">${m.favourites?.toLocaleString() || 'N/A'}</p></div>
    `;
}