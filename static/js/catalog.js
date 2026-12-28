// ============================================================================
// MediaVault Pro v7.0 — Central Catalog & Local "For You (8+ Rated)" Discovery
// (static/js/catalog.js)
// ============================================================================

let lastRenderedCatalogItems = [];
let lastForYouItems = [];
let activeCatalogTab = 'search';
let forYouLoadedType = '';

function openApiSearchModal(initialTab = 'search') {
    if (isReadOnlyVault()) return;
    const modal = document.getElementById('api-modal');
    if (modal) modal.classList.remove('hidden');
    switchCatalogModalTab(initialTab);
}

function closeApiSearchModal() {
    closeModalById('api-modal');
}

function switchCatalogModalTab(tab = 'search') {
    activeCatalogTab = tab === 'foryou' ? 'foryou' : 'search';
    const searchPanel = document.getElementById('catalog-search-panel');
    const forYouPanel = document.getElementById('catalog-foryou-panel');
    const searchBtn = document.getElementById('catalog-tab-search');
    const forYouBtn = document.getElementById('catalog-tab-foryou');

    if (searchPanel) searchPanel.classList.toggle('hidden', activeCatalogTab !== 'search');
    if (forYouPanel) forYouPanel.classList.toggle('hidden', activeCatalogTab !== 'foryou');

    const activeSearchCls = 'px-3 py-1.5 bg-indigo-600 !text-white rounded-lg text-xs font-bold shadow';
    const activeForYouCls = 'px-3 py-1.5 bg-amber-600 !text-white rounded-lg text-xs font-bold shadow';
    const inactiveCls = 'px-3 py-1.5 bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-800 rounded-lg text-xs font-semibold';

    if (searchBtn) searchBtn.className = activeCatalogTab === 'search' ? activeSearchCls : inactiveCls;
    if (forYouBtn) forYouBtn.className = activeCatalogTab === 'foryou' ? activeForYouCls : inactiveCls;

    if (activeCatalogTab === 'search') {
        loadCentralCatalogPreview();
    } else {
        loadForYouRecommendations(false);
    }
}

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

async function loadForYouRecommendations(force = false) {
    const box = document.getElementById('foryou-results');
    const seedsBar = document.getElementById('foryou-seeds-bar');
    if (!box) return;

    const queryType = ['anime', 'manga', 'novel'].includes(currentType) ? currentType : 'all';
    if (!force && forYouLoadedType === queryType && lastForYouItems.length > 0) {
        renderForYouResults(lastForYouItems);
        return;
    }

    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        box.innerHTML = `<p class="text-xs text-amber-300">Offline Mode — reconnect to fetch fresh AniList & MangaBaka recommendations.</p>`;
        return;
    }

    box.innerHTML = `<p class="text-xs text-amber-300 animate-pulse">Querying AniList & MangaBaka recommendations from your 8+ rated titles...</p>`;
    try {
        const res = await apiFetch(`/api/catalog/recommendations?type=${encodeURIComponent(queryType)}&limit=24`, { cache: 'no-store' });
        const data = await res.json();
        if (!res.ok) {
            box.innerHTML = `<p class="text-xs text-red-400">${escapeHtml(data.error || 'Could not load recommendations.')}</p>`;
            return;
        }
        forYouLoadedType = queryType;
        lastForYouItems = data.items || [];

        if (seedsBar) {
            const seeds = data.seeds || [];
            if (seeds.length > 0) {
                seedsBar.innerText = `Seeded from ${data.seed_count} titles rated 8+: ${seeds.map(s => `${s.title} (★${s.score})`).join(' • ')}`;
            } else {
                seedsBar.innerText = data.message || 'Rate titles 8/10 or higher to unlock tailored recommendations.';
            }
        }

        renderForYouResults(lastForYouItems, data.message);
    } catch (e) {
        box.innerHTML = `<p class="text-xs text-red-400">Failed to fetch recommendations.</p>`;
    }
}

function renderForYouResults(list, emptyMsg = '') {
    const box = document.getElementById('foryou-results');
    if (!box) return;

    if (!list || list.length === 0) {
        box.innerHTML = `<p class="text-xs text-slate-400 py-4 text-center">${escapeHtml(emptyMsg || 'No new unowned recommendations found right now. Try rating a few more titles 8+ or switching tabs!')}</p>`;
        return;
    }

    box.innerHTML = list.map((m, idx) => {
        const safeThumb = escapeHtml(sanitizeExternalUrl(m.thumbnail, 'https://placehold.co/100x150'));
        const reasons = (m.because_you_rated || []).slice(0, 2).join(' • ');
        return `
            <div id="foryou-card-${idx}" class="bg-slate-950 p-3 rounded-xl border border-slate-800 hover:border-amber-500/40 flex items-center gap-4 transition-all">
                <img src="${safeThumb}" data-fallback-thumb="1" class="w-12 h-16 object-cover rounded shrink-0">
                <div class="flex-1 min-w-0">
                    <div class="flex items-center gap-2 flex-wrap">
                        <span class="px-1.5 py-0.5 text-[9px] font-bold uppercase rounded bg-amber-500/20 text-amber-300">${escapeHtml(m.source_api || 'For You')}</span>
                        <span class="px-1.5 py-0.5 text-[9px] font-bold uppercase rounded bg-indigo-500/20 text-indigo-300">${escapeHtml(m.type || 'manga')}</span>
                        <h4 class="text-sm font-bold text-white truncate">${escapeHtml(m.title)}</h4>
                    </div>
                    ${reasons ? `<p class="text-[11px] text-emerald-300 mt-0.5 truncate">Because you rated: ${escapeHtml(reasons)}</p>` : ''}
                    <div class="flex items-center gap-2 mt-1 flex-wrap">
                        ${m.season_year ? `<span class="text-[10px] text-slate-400">🗓️ ${int(m.season_year)}</span>` : ''}
                        ${m.mean_score ? `<span class="text-[10px] text-amber-400 font-bold">★ ${(m.mean_score / 10).toFixed(1)}</span>` : ''}
                        ${(m.genres || []).slice(0, 4).map(g => `<span class="text-[9px] px-1.5 py-0.2 bg-slate-900 border border-slate-800 text-slate-300 rounded">${escapeHtml(g)}</span>`).join('')}
                    </div>
                </div>
                <div class="flex flex-col gap-1.5 shrink-0">
                    <button type="button" data-foryou-idx="${idx}" data-to-inbox="true" class="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 !text-white rounded-lg text-xs font-semibold shadow">
                        📥 Add to Inbox
                    </button>
                    <button type="button" data-foryou-idx="${idx}" data-to-inbox="false" class="px-2.5 py-1 bg-slate-900 hover:bg-slate-800 text-indigo-300 border border-slate-800 rounded-lg text-[10px] font-semibold">
                        + Plan to Read/Watch
                    </button>
                </div>
            </div>
        `;
    }).join('');

    box.querySelectorAll('img[data-fallback-thumb]').forEach(img => {
        img.addEventListener('error', () => { img.src = 'https://placehold.co/100x150'; }, { once: true });
    });
    box.querySelectorAll('button[data-foryou-idx]').forEach(btn => {
        btn.addEventListener('click', () => {
            const idx = parseInt(btn.getAttribute('data-foryou-idx'), 10);
            const toInbox = btn.getAttribute('data-to-inbox') === 'true';
            const rec = lastForYouItems[idx];
            if (rec) importCatalogResult(rec, `foryou-card-${idx}`, toInbox);
        });
    });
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
        if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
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
    const ownedMb = new Set(activeVault.map(i => i.mangabakaId).filter(Boolean));

    const unownedList = (list || []).filter(m => {
        if (m.anilistId && ownedAnilist.has(m.anilistId)) return false;
        if (m.malId && ownedMal.has(m.malId)) return false;
        if (m.mangabakaId && ownedMb.has(m.mangabakaId)) return false;
        const normT = (m.title || '').toLowerCase().replace(/[^a-z0-9]+/g, '');
        if (normT && ownedTitles.has(normT)) return false;
        return true;
    });

    lastRenderedCatalogItems = unownedList;

    if (unownedList.length === 0) {
        resC.innerHTML = `<p class="text-xs text-slate-400">No unowned titles found for this view (titles already in your Vault are hidden automatically). Click 'Prefetch' above to cache more titles!</p>`;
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
        id: m.anilistId
            ? `anilist-${m.anilistId}`
            : (m.mangabakaId ? `mangabaka-${m.mangabakaId}` : (m.malId ? `mal-${resolvedType}-${m.malId}` : `item-${Date.now()}`)),
        type: resolvedType,
        anilistId: m.anilistId ? parseInt(m.anilistId, 10) : null,
        malId: m.malId ? parseInt(m.malId, 10) : null,
        mangabakaId: m.mangabakaId ? parseInt(m.mangabakaId, 10) : null,
        mangaupdatesId: m.mangaupdatesId ? parseInt(m.mangaupdatesId, 10) : null,
        simklId: m.simklId ? parseInt(m.simklId, 10) : null,
        tmdbId: m.tmdbId ? parseInt(m.tmdbId, 10) : null,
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
    if (typeof renderApp === 'function') renderApp();
    if (cardDomId) {
        const el = document.getElementById(cardDomId);
        if (el) el.remove();
    }
    showToast(toInbox ? `📥 Saved "${m.title}" to your Inbox (To Review)!` : `Quick-Added "${m.title}" to your Vault!`, 'success');
}