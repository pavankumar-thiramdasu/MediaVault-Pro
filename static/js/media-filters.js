// ============================================================================
// MediaVault Pro v7.1 — Library Switcher, Collapsible Filters Panel, Format
// Pills (Manga/Manhwa/Manhua), Smart Lists Hook, Website/Status/Tag/Genre
// Filters & Sorting (static/js/media-filters.js)
// ============================================================================

let currentSiteFilter = 'ALL';
let currentMinScore = 0;
let isFiltersPanelOpen = false;

// --- COLLAPSIBLE FILTERS PANEL & ACTIVE COUNT BADGE ---
function toggleFiltersPanel(forceState = null) {
    const panel = document.getElementById('filters-panel');
    const btn = document.getElementById('filters-toggle-btn');
    if (!panel) return;
    isFiltersPanelOpen = (forceState !== null) ? !!forceState : !isFiltersPanelOpen;
    panel.classList.toggle('hidden', !isFiltersPanelOpen);
    if (btn) {
        btn.setAttribute('aria-expanded', isFiltersPanelOpen ? 'true' : 'false');
    }
    if (isFiltersPanelOpen && typeof renderSmartListsBar === 'function') {
        renderSmartListsBar();
    }
    updateFiltersActiveBadge();
    if (isFiltersPanelOpen && typeof renderCollectionsFilterBar === 'function') renderCollectionsFilterBar();
    if (isFiltersPanelOpen && typeof lucide !== 'undefined') lucide.createIcons();
}

function getActiveFilterCount() {
    let cnt = 0;
    if (currentSiteFilter && currentSiteFilter !== 'ALL') cnt += 1;
    if (currentSortBy && currentSortBy !== 'default') cnt += 1;
    if (currentGroupBy && currentGroupBy !== 'status') cnt += 1;
    if (hideHiatusMode) cnt += 1;
    if (currentType === 'manga' && currentFormatFilter && currentFormatFilter !== 'ALL') cnt += 1;
    if (currentTagFilter && currentTagFilter !== 'ALL') cnt += 1;
    if (selectedGenres && selectedGenres.size > 0) cnt += 1;
    if (int(currentMinScore) > 0) cnt += 1;
    if (typeof currentCollectionFilter !== 'undefined' && currentCollectionFilter && currentCollectionFilter !== 'ALL') cnt += 1;
    return cnt;
}

function updateFiltersActiveBadge() {
    const badge = document.getElementById('filters-active-count');
    const btn = document.getElementById('filters-toggle-btn');
    const count = getActiveFilterCount();

    if (badge) {
        badge.innerText = String(count);
        badge.classList.toggle('hidden', count === 0);
    }
    if (btn) {
        const active = isFiltersPanelOpen || count > 0;
        btn.className = active
            ? 'px-3 py-1.5 bg-indigo-600/20 hover:bg-indigo-600/30 border border-indigo-500/45 rounded-xl text-indigo-200 text-xs font-semibold flex items-center gap-1.5 transition-all'
            : 'px-3 py-1.5 bg-slate-900 hover:bg-slate-800 border border-slate-800 rounded-xl text-slate-300 hover:text-white text-xs font-semibold flex items-center gap-1.5 transition-all';
    }
}

function resetAllFilters() {
    if (typeof isTodayViewActive !== 'undefined') isTodayViewActive = false;
    const statusBar = document.getElementById('library-status-bar');
    if (statusBar) statusBar.classList.remove('hidden');

    currentStatusFilter = 'ALL';
    currentSiteFilter = 'ALL';
    currentSortBy = 'default';
    currentGroupBy = 'status';
    currentFormatFilter = 'ALL';
    currentTagFilter = 'ALL';
    currentMinScore = 0;
    hideHiatusMode = false;
    selectedGenres.clear();
    if (typeof activeSmartListId !== 'undefined') activeSmartListId = null;

    if (typeof currentCollectionFilter !== 'undefined') currentCollectionFilter = 'ALL';

    const siteSel = document.getElementById('site-filter-select');
    if (siteSel) siteSel.value = 'ALL';
    const sortSel = document.getElementById('sort-by-select');
    if (sortSel) sortSel.value = 'default';
    const grpSel = document.getElementById('group-by-select');
    if (grpSel) grpSel.value = 'status';
    const hiatusBtn = document.getElementById('hide-hiatus-btn');
    if (hiatusBtn) {
        hiatusBtn.className = 'px-2.5 py-1.5 bg-slate-950 hover:bg-slate-800 border border-slate-800 rounded-xl text-slate-300 text-xs font-semibold flex items-center gap-1.5';
    }

    renderStatusTabs();
    renderSiteFilterDropdown();
    renderFormatFilterPills();
    renderTagFilterPills();
    renderGenreFilterBar();
    if (typeof renderSmartListsBar === 'function') renderSmartListsBar();
    if (typeof renderCollectionsFilterBar === 'function') renderCollectionsFilterBar();
    updateFiltersActiveBadge();
    renderApp();
    showToast('Filters reset to default', 'info');
}

// --- ORIGIN FORMAT DETECTION (MANGA / MANHWA / MANHUA) ---
function detectItemOriginFormat(item) {
    if (!item) return 'Manga';
    const explicit = String(item.origin_format || '').toLowerCase();
    if (explicit.includes('manhwa')) return 'Manhwa';
    if (explicit.includes('manhua')) return 'Manhua';
    if (explicit.includes('manga')) return 'Manga';

    const cc = String(item.country_code || '').toUpperCase();
    if (cc === 'KR') return 'Manhwa';
    if (cc === 'CN' || cc === 'TW') return 'Manhua';
    if (cc === 'JP') return 'Manga';

    const blob = `${item.title || ''} ${item.altTitles || ''} ${(item.genres || []).join(' ')} ${(item.custom_tags || []).join(' ')} ${item.links || ''}`.toLowerCase();
    if (/\bmanhwa\b|\bwebtoon\b|asurascans|vortexscans|qimanga|harimanga|arenascan|thunderscans|elftoon|kaynscans/.test(blob)) {
        return 'Manhwa';
    }
    if (/\bmanhua\b|manhuaus|topmanhua/.test(blob)) {
        return 'Manhua';
    }
    if (/[\uac00-\ud7af]/.test(String(item.altTitles || ''))) return 'Manhwa';
    return 'Manga';
}

function renderFormatFilterPills() {
    const wrap = document.getElementById('format-filters-wrapper');
    const container = document.getElementById('format-filters-container');
    if (!wrap || !container) return;

    if (currentType !== 'manga') {
        wrap.classList.add('hidden');
        return;
    }
    wrap.classList.remove('hidden');

    const activeManga = mediaItems.filter((i) => i.type === 'manga' && !i.is_trashed && !i.is_archived);
    const counts = { ALL: activeManga.length, Manga: 0, Manhwa: 0, Manhua: 0 };
    activeManga.forEach((it) => {
        const fmt = detectItemOriginFormat(it);
        if (fmt in counts) counts[fmt] += 1;
    });

    const opts = ['ALL', 'Manga', 'Manhwa', 'Manhua'];
    container.innerHTML = opts.map((opt) => {
        const isActive = currentFormatFilter === opt;
        const cls = isActive
            ? 'bg-indigo-600 !text-white font-bold shadow'
            : 'bg-slate-950 text-slate-400 hover:text-white border border-slate-800';
        const lbl = opt === 'ALL' ? 'All' : `${opt} (${counts[opt]})`;
        return `<button type="button" data-format-filter="${escapeHtml(opt)}" class="px-2.5 py-1 rounded-lg text-[11px] whitespace-nowrap transition-all ${cls}">${escapeHtml(lbl)}</button>`;
    }).join('');
}

function setFormatFilter(fmt) {
    currentFormatFilter = fmt || 'ALL';
    renderFormatFilterPills();
    updateFiltersActiveBadge();
    renderApp();
}

// --- WEBSITE / SOURCE HELPERS (REUSES site-registry.js) ---
function getItemNonWikiSiteEntries(item) {
    if (!item || typeof parseItemLinks !== 'function') return [];
    return parseItemLinks(item).filter((entry) => !entry.isWiki);
}

function getCanonicalSiteInfo(entry) {
    if (!entry) return { key: '', name: '' };
    if (entry.site) {
        return { key: entry.site.id, name: entry.site.name };
    }
    const hostKey = entry.siteKey || `host:${entry.host || String(entry.label || '').toLowerCase()}`;
    const displayName = entry.siteName || entry.label || entry.host || 'Other Site';
    return { key: hostKey, name: displayName };
}

function getItemPrimarySiteName(item) {
    const entries = getItemNonWikiSiteEntries(item);
    if (entries.length === 0) return '';
    return getCanonicalSiteInfo(entries[0]).name;
}

function getItemSiteCount(item) {
    const entries = getItemNonWikiSiteEntries(item);
    const uniqueKeys = new Set(entries.map((e) => getCanonicalSiteInfo(e).key).filter(Boolean));
    return uniqueKeys.size;
}

function renderSiteFilterDropdown() {
    const sel = document.getElementById('site-filter-select');
    if (!sel) return;

    const tabItems = mediaItems.filter((i) => i.type === currentType && !i.is_trashed && !i.is_archived);
    const siteCounts = new Map();
    let noLinkCount = 0;

    const scopedRegistry = (typeof getRegistrySitesForMediaType === 'function')
        ? getRegistrySitesForMediaType(currentType)
        : [];
    scopedRegistry.forEach((s) => {
        siteCounts.set(s.id, { key: s.id, name: s.name, count: 0, registered: true });
    });

    tabItems.forEach((item) => {
        const entries = getItemNonWikiSiteEntries(item);
        if (entries.length === 0) {
            noLinkCount += 1;
            return;
        }
        const seenKeys = new Set();
        entries.forEach((entry) => {
            const info = getCanonicalSiteInfo(entry);
            if (!info.key || seenKeys.has(info.key)) return;
            seenKeys.add(info.key);
            if (!siteCounts.has(info.key)) {
                siteCounts.set(info.key, { key: info.key, name: info.name, count: 0, registered: Boolean(entry.site) });
            }
            siteCounts.get(info.key).count += 1;
        });
    });

    const activeSites = Array.from(siteCounts.values())
        .filter((s) => s.count > 0)
        .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));

    const emptyRegisteredSites = Array.from(siteCounts.values())
        .filter((s) => s.count === 0 && s.registered)
        .sort((a, b) => a.name.localeCompare(b.name));

    const validKeys = new Set(['ALL', '__NO_SITE__', ...activeSites.map((s) => s.key), ...emptyRegisteredSites.map((s) => s.key)]);
    if (!validKeys.has(currentSiteFilter)) {
        currentSiteFilter = 'ALL';
    }

    let html = `<option value="ALL">All Websites (${tabItems.length})</option>`;
    html += `<option value="__NO_SITE__">🚫 No Website Link (${noLinkCount})</option>`;

    if (activeSites.length > 0) {
        html += `<optgroup label="Active Websites on This Tab">`;
        html += activeSites.map((s) =>
            `<option value="${escapeHtml(s.key)}">${escapeHtml(s.name)} (${s.count})</option>`
        ).join('');
        html += `</optgroup>`;
    }

    if (emptyRegisteredSites.length > 0) {
        html += `<optgroup label="Other Registered Sites (0)">`;
        html += emptyRegisteredSites.map((s) =>
            `<option value="${escapeHtml(s.key)}">${escapeHtml(s.name)} (0)</option>`
        ).join('');
        html += `</optgroup>`;
    }

    sel.innerHTML = html;
    sel.value = currentSiteFilter;
}

function changeSiteFilter(val) {
    currentSiteFilter = val || 'ALL';
    updateFiltersActiveBadge();
    renderApp();
}

function toggleHideHiatusMode() {
    hideHiatusMode = !hideHiatusMode;
    const btn = document.getElementById('hide-hiatus-btn');
    if (btn) {
        btn.className = hideHiatusMode
            ? 'px-2.5 py-1.5 bg-amber-600 !text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow'
            : 'px-2.5 py-1.5 bg-slate-950 hover:bg-slate-800 border border-slate-800 rounded-xl text-slate-300 text-xs font-semibold flex items-center gap-1.5';
    }
    updateFiltersActiveBadge();
    renderApp();
    showToast(hideHiatusMode ? '⏸️ Hiding Hiatus titles from view' : 'Showing Hiatus titles again', 'info');
}

// --- 5-CATEGORY LIBRARY SWITCHER, STATUS TABS & FILTERS ---
function triggerTabCrossFade() {
    const container = document.getElementById('content-container');
    if (!container) return;
    container.classList.remove('mv-tab-fade-in');
    void container.offsetWidth;
    container.classList.add('mv-tab-fade-in');
}

function switchType(type, options = {}) {
    if (typeof isTodayViewActive !== 'undefined') isTodayViewActive = false;

    const statusBar = document.getElementById('library-status-bar');
    if (statusBar) statusBar.classList.remove('hidden');

    currentType = type;
    if (!options || !options.preserveFilters) {
        currentStatusFilter = 'ALL';
        currentTagFilter = 'ALL';
        currentSiteFilter = 'ALL';
        currentFormatFilter = 'ALL';
        currentMinScore = 0;
        selectedGenres.clear();
        if (typeof activeSmartListId !== 'undefined') activeSmartListId = null;
    }

    const activeColors = {
        anime: 'bg-indigo-600 !text-white shadow-md',
        manga: 'bg-purple-600 !text-white shadow-md',
        novel: 'bg-cyan-600 !text-white shadow-md',
        movie: 'bg-rose-600 !text-white shadow-md',
        tv: 'bg-amber-600 !text-white shadow-md',
    };
    const alignClasses = isSidebarExpanded ? 'justify-start px-3' : 'justify-center md:justify-center px-2.5';

    ALL_LIBRARY_TYPES.forEach(t => {
        const btn = document.getElementById(`tab-btn-${t}`);
        if (!btn) return;
        if (t === type) {
            btn.className = `type-nav-btn w-full flex items-center ${alignClasses} gap-3 py-2.5 rounded-xl text-xs font-semibold ${activeColors[t]} transition-all relative group`;
        } else {
            btn.className = `type-nav-btn w-full flex items-center ${alignClasses} gap-3 py-2.5 rounded-xl text-xs font-medium text-slate-400 hover:bg-slate-800 hover:text-white transition-all relative group`;
        }
    });

    const todayBtn = document.getElementById('nav-btn-today');
    if (todayBtn) {
        todayBtn.className = `sidebar-btn w-full flex items-center ${alignClasses} gap-3 p-2.5 text-slate-300 hover:bg-slate-800 hover:text-white rounded-xl text-xs font-semibold transition-all relative group`;
    }

    if (!options || !options.preserveFilters) {
        renderStatusTabs();
        renderSiteFilterDropdown();
        renderFormatFilterPills();
        renderTagFilterPills();
        renderGenreFilterBar();
        if (typeof renderSmartListsBar === 'function') renderSmartListsBar();
        updateFiltersActiveBadge();
        renderApp();
        triggerTabCrossFade();
    }
}

function renderStatusTabs() {
    const container = document.getElementById('status-tabs-container');
    if (!container) return;
    const typeItems = mediaItems.filter(i => i.type === currentType);
    const activeItems = typeItems.filter(i => !i.is_archived && !i.is_trashed);
    const archivedCnt = typeItems.filter(i => i.is_archived && !i.is_trashed).length;
    const trashedCnt = typeItems.filter(i => i.is_trashed).length;
    const inboxCnt = activeItems.filter(i => i.status === 'To Review').length;
    const hiatusCnt = activeItems.filter(i => isItemOnHiatus(i)).length;

    const baseStatuses = getStatusesForType(currentType).filter(s => s !== 'To Review');
    const orderedTabs = [
        { key: 'ALL', label: 'All Active', kind: 'default' },
        ...baseStatuses.map(s => ({ key: s, label: s, kind: 'default' })),
        { key: '__HIATUS__', label: hiatusCnt > 0 ? `⏸️ Hiatus (${hiatusCnt})` : '⏸️ Hiatus', kind: 'hiatus' },
        { key: 'To Review', label: inboxCnt > 0 ? `📥 Inbox (${inboxCnt})` : '📥 Inbox', kind: 'default' }
    ];

    let html = orderedTabs.map(tab => {
        const isActive = currentStatusFilter === tab.key;
        let cls;
        if (isActive) {
            cls = tab.kind === 'hiatus'
                ? 'bg-amber-500 !text-slate-950 font-bold shadow'
                : 'bg-indigo-600 !text-white font-bold shadow';
        } else {
            cls = tab.kind === 'hiatus'
                ? 'bg-slate-900 text-amber-300/90 hover:text-amber-200 border border-slate-800'
                : 'bg-slate-900 text-slate-400 hover:text-white border border-slate-800';
        }
        return `<button type="button" data-status-filter="${escapeHtml(tab.key)}" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap transition-all ${cls}">${escapeHtml(tab.label)}</button>`;
    }).join('');

    if (archivedCnt > 0 || currentStatusFilter === '__ARCHIVED__') {
        const isArch = currentStatusFilter === '__ARCHIVED__';
        html += `<button type="button" data-status-filter="__ARCHIVED__" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap ${isArch ? 'bg-amber-600 !text-white font-bold shadow' : 'bg-slate-900 text-amber-400/80 border border-slate-800 hover:text-amber-300'}">💤 Snoozed (${archivedCnt})</button>`;
    }
    if (trashedCnt > 0 || currentStatusFilter === '__TRASH__') {
        const isTr = currentStatusFilter === '__TRASH__';
        html += `<button type="button" data-status-filter="__TRASH__" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap ${isTr ? 'bg-rose-600 !text-white font-bold shadow' : 'bg-slate-900 text-rose-400/80 border border-slate-800 hover:text-rose-300'}">🗑️ Trash (${trashedCnt})</button>`;
    }
    container.innerHTML = html;
}

function isItemUpNextOrBehind(item) {
    const prog = int(item.progress || 0);
    const tot = int(item.total || 0);
    const nextEp = int(item.next_airing_ep || 0);
    if (!['Watching', 'Reading', 'Caught Up'].includes(item.status)) return false;
    if (getItemUnreadCount(item) > 0) return true;
    if (nextEp > 1 && prog < (nextEp - 1)) return true;
    if (tot > 0 && prog > 0 && prog < tot && item.status !== 'Caught Up') return true;
    return false;
}

function isItemSuperhero(item) {
    const blob = `${item.title || ''} ${item.altTitles || ''} ${(item.genres || []).join(' ')} ${(item.custom_tags || []).join(' ')} ${item.description || ''}`.toLowerCase();
    return [
        'superhero', 'marvel', 'dc comics', 'avengers', 'spider-man', 'batman',
        'superman', 'justice league', 'x-men', 'deadpool', 'daredevil',
        'iron man', 'wolverine', 'guardians of the galaxy', 'invincible', 'the boys'
    ].some(kw => blob.includes(kw));
}

function renderTagFilterPills() {
    const container = document.getElementById('tag-filters-container');
    if (!container) return;
    const activeTabItems = mediaItems.filter(i => i.type === currentType && !i.is_trashed && !i.is_archived);
    const unreadTabCount = activeTabItems.filter(i => getItemUnreadCount(i) > 0).length;
    const hiatusTabCount = activeTabItems.filter(i => isItemOnHiatus(i)).length;

    const baseTags = [
        { key: 'ALL', label: 'ALL' },
        { key: '🆕 Unread / New Chapters', label: `🆕 Unread / New Chapters${unreadTabCount > 0 ? ` (${unreadTabCount})` : ''}` },
        { key: '⏸️ Hiatus', label: `⏸️ Hiatus${hiatusTabCount > 0 ? ` (${hiatusTabCount})` : ''}` },
        { key: '▶️ Up Next', label: '▶️ Up Next' },
        { key: '🔥 Airing', label: '🔥 Airing' },
        { key: '⏳ Almost Done', label: '⏳ Almost Done' },
        { key: '🔒 Sync-Locked', label: '🔒 Sync-Locked' },
        { key: '🦸 Superhero', label: '🦸 Superhero' },
        { key: '🍿 Binge', label: '🍿 Binge' },
        { key: '⭐ Favorite', label: '⭐ Favorite' }
    ];

    const extraTags = new Set();
    mediaItems.filter(i => i.type === currentType && !i.is_trashed).forEach(i => {
        (i.custom_tags || []).forEach(t => {
            if (t && !['Binge', 'Favorite', 'Superhero'].includes(t)) extraTags.add(`🏷️ ${t}`);
        });
    });

    const allPills = [
        ...baseTags,
        ...Array.from(extraTags).map(t => ({ key: t, label: t }))
    ];

    container.innerHTML = allPills.map(pill => {
        const isActive = currentTagFilter === pill.key;
        let cls = 'bg-slate-950 text-slate-400 border border-slate-800 hover:text-white';
        if (isActive) {
            if (pill.key === '⏸️ Hiatus') cls = 'bg-amber-500 !text-slate-950 font-bold shadow';
            else if (pill.key === '🆕 Unread / New Chapters') cls = 'bg-cyan-500 !text-slate-950 font-bold shadow';
            else cls = 'bg-purple-600 !text-white font-bold shadow';
        }
        return `<button type="button" data-tag-filter="${escapeHtml(pill.key)}" class="px-2.5 py-1 rounded-lg text-[11px] whitespace-nowrap transition-all ${cls}">${escapeHtml(pill.label)}</button>`;
    }).join('');
}

function getItemGenresAndThemes(item) {
    const set = new Set((item.genres || []).map(g => g.trim()).filter(Boolean));
    (item.custom_tags || []).forEach(t => { if (t) set.add(t.trim()); });
    const textBlob = `${item.title || ''} ${item.altTitles || ''} ${item.description || ''}`.toLowerCase();
    if (textBlob.includes('isekai') || textBlob.includes('another world') || textBlob.includes('reincarnat')) {
        set.add('Isekai');
    }
    if (isItemSuperhero(item)) {
        set.add('Superhero');
    }
    return Array.from(set);
}

function renderGenreFilterBar() {
    const container = document.getElementById('genre-pills-container');
    const summaryEl = document.getElementById('selected-genres-summary');
    const clearBtn = document.getElementById('clear-genres-btn');
    const modeBtn = document.getElementById('genre-match-mode-btn');
    if (!container) return;

    const genreCounts = {};
    mediaItems.filter(i => i.type === currentType && !i.is_trashed && !i.is_archived).forEach(item => {
        getItemGenresAndThemes(item).forEach(g => {
            genreCounts[g] = (genreCounts[g] || 0) + 1;
        });
    });

    const sortedGenres = Object.keys(genreCounts).sort((a, b) => a.localeCompare(b));

    if (summaryEl) {
        if (selectedGenres.size === 0) {
            summaryEl.innerText = 'All Genres';
            summaryEl.className = 'text-[11px] text-slate-400 font-medium';
        } else {
            const joiner = genreMatchMode === 'ALL' ? ' + ' : ' OR ';
            summaryEl.innerText = Array.from(selectedGenres).join(joiner);
            summaryEl.className = 'text-[11px] text-emerald-400 font-bold';
        }
    }
    if (clearBtn) clearBtn.classList.toggle('hidden', selectedGenres.size === 0);
    if (modeBtn) {
        modeBtn.innerText = genreMatchMode === 'ALL' ? 'Mode: Match ALL (AND)' : 'Mode: Match ANY (OR)';
        modeBtn.className = genreMatchMode === 'ALL'
            ? 'px-2.5 py-1 bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-300 border border-indigo-500/40 rounded-lg text-[10px] font-semibold transition-all'
            : 'px-2.5 py-1 bg-amber-600/20 hover:bg-amber-600/30 text-amber-300 border border-amber-500/40 rounded-lg text-[10px] font-semibold transition-all';
    }

    if (sortedGenres.length === 0) {
        container.innerHTML = `<span class="text-[11px] text-slate-500 italic">No genres available in this category yet.</span>`;
        return;
    }

    container.innerHTML = sortedGenres.map(g => {
        const isSelected = selectedGenres.has(g);
        const cnt = genreCounts[g];
        const cls = isSelected
            ? 'bg-emerald-600 !text-white font-bold border border-emerald-400 shadow-sm'
            : 'bg-slate-950 text-slate-300 hover:text-white hover:border-slate-700 border border-slate-800';
        return `
            <button type="button" data-genre-filter="${escapeHtml(g)}" class="px-2.5 py-1 rounded-lg text-[11px] whitespace-nowrap flex items-center gap-1 transition-all ${cls}">
                ${isSelected ? '<span>✓</span>' : ''}
                <span>${escapeHtml(g)}</span>
                <span class="text-[9px] opacity-75">(${cnt})</span>
            </button>
        `;
    }).join('');
}

function toggleGenreSelection(genre) {
    if (selectedGenres.has(genre)) selectedGenres.delete(genre);
    else selectedGenres.add(genre);
    renderGenreFilterBar();
    updateFiltersActiveBadge();
    renderApp();
}

function clearGenreFilters() {
    selectedGenres.clear();
    renderGenreFilterBar();
    updateFiltersActiveBadge();
    renderApp();
}

function toggleGenreMatchMode() {
    genreMatchMode = genreMatchMode === 'ALL' ? 'ANY' : 'ALL';
    renderGenreFilterBar();
    renderApp();
}

function updateViewModeButtons() {
    const gridBtn = document.getElementById('view-mode-grid');
    const listBtn = document.getElementById('view-mode-list');
    const activeCls = 'px-2 py-1 rounded text-xs bg-indigo-600 !text-white shadow transition-all';
    const inactiveCls = 'px-2 py-1 rounded text-xs text-slate-400 hover:text-white transition-all';
    if (gridBtn) gridBtn.className = currentViewMode === 'grid' ? activeCls : inactiveCls;
    if (listBtn) listBtn.className = currentViewMode === 'list' ? activeCls : inactiveCls;
}

function setStatusFilter(s) { currentStatusFilter = s; renderStatusTabs(); renderApp(); }
function setTagFilter(t) { currentTagFilter = t; renderTagFilterPills(); updateFiltersActiveBadge(); renderApp(); }
function changeGroupBy(val) { currentGroupBy = val; updateFiltersActiveBadge(); renderApp(); }
function changeSortBy(val) { currentSortBy = val; updateFiltersActiveBadge(); renderApp(); }
function setViewMode(mode) {
    currentViewMode = mode;
    updateViewModeButtons();
    if (typeof closeMoreMenu === 'function') closeMoreMenu();
    renderApp();
}

function handleSearch(val) {
    clearTimeout(searchDebounceTimer);
    const clearBtn = document.getElementById('search-clear-btn');
    if (clearBtn) clearBtn.classList.toggle('hidden', !val);
    searchDebounceTimer = setTimeout(() => { searchQuery = val.trim().toLowerCase(); renderApp(); }, 150);
}

function clearSearchInput() {
    const sIn = document.getElementById('search-input');
    if (sIn) {
        sIn.value = '';
        handleSearch('');
    }
}

function updateCounts() {
    ALL_LIBRARY_TYPES.forEach(t => {
        const el = document.getElementById(`badge-${t}-count`);
        if (el) el.innerText = mediaItems.filter(i => i.type === t && !i.is_trashed && !i.is_archived).length;
    });
    renderStatusTabs();
    renderSiteFilterDropdown();
    renderFormatFilterPills();
    renderGenreFilterBar();
    renderTagFilterPills();
    if (typeof renderSmartListsBar === 'function') renderSmartListsBar();
    updateFiltersActiveBadge();
}

// --- SEASONAL SORT WEIGHT HELPER ---
function getSeasonSortScore(item) {
    const yr = int(item.season_year || 0);
    if (!yr) return 0;
    const sMap = { WINTER: 1, SPRING: 2, SUMMER: 3, FALL: 4 };
    const sWeight = sMap[(item.release_season || '').toUpperCase()] || 0;
    return (yr * 10) + sWeight;
}

function formatSeasonBadge(item) {
    const yr = int(item.season_year || 0);
    const s = (item.release_season || '').toUpperCase();
    if (s && yr) return `${s[0] + s.slice(1).toLowerCase()} ${yr}`;
    if (yr) return `${yr}`;
    return '';
}

function getFilteredAndSortedItems() {
    const filtered = mediaItems.filter(i => {
        if (i.type !== currentType) return false;

        if (currentStatusFilter === '__TRASH__') {
            if (!i.is_trashed) return false;
        } else if (currentStatusFilter === '__ARCHIVED__') {
            if (i.is_trashed || !i.is_archived) return false;
        } else if (currentStatusFilter === '__HIATUS__') {
            if (i.is_trashed || i.is_archived || !isItemOnHiatus(i)) return false;
        } else {
            if (i.is_trashed || i.is_archived) return false;
            if (currentStatusFilter !== 'ALL' && i.status !== currentStatusFilter) return false;
        }

        if (int(currentMinScore) > 0 && int(i.score || 0) < int(currentMinScore)) {
            return false;
        }

        if (typeof isItemInActiveCollection === 'function' && !isItemInActiveCollection(i.id)) return false;

        if (
            hideHiatusMode &&
            currentStatusFilter !== '__HIATUS__' &&
            currentTagFilter !== '⏸️ Hiatus' &&
            isItemOnHiatus(i)
        ) {
            return false;
        }

        if (currentType === 'manga' && currentFormatFilter && currentFormatFilter !== 'ALL') {
            if (detectItemOriginFormat(i) !== currentFormatFilter) return false;
        }

        if (currentSiteFilter && currentSiteFilter !== 'ALL') {
            const siteEntries = getItemNonWikiSiteEntries(i);
            if (currentSiteFilter === '__NO_SITE__') {
                if (siteEntries.length > 0) return false;
            } else {
                const matched = siteEntries.some((entry) => getCanonicalSiteInfo(entry).key === currentSiteFilter);
                if (!matched) return false;
            }
        }

        if (currentTagFilter !== 'ALL') {
            const tags = i.custom_tags || [];
            const prog = int(i.progress || 0);
            const tot = int(i.total || 0);
            if (currentTagFilter === '🆕 Unread / New Chapters' && getItemUnreadCount(i) <= 0) return false;
            else if (currentTagFilter === '⏸️ Hiatus' && !isItemOnHiatus(i)) return false;
            else if (currentTagFilter === '▶️ Up Next' && !isItemUpNextOrBehind(i)) return false;
            else if (currentTagFilter === '🔥 Airing' && i.release_status !== 'RELEASING') return false;
            else if (currentTagFilter === '⏳ Almost Done' && !(tot > 0 && prog >= tot - 2 && prog < tot)) return false;
            else if (currentTagFilter === '🔒 Sync-Locked' && !(i.sync_locked || i.local_only)) return false;
            else if (currentTagFilter === '🦸 Superhero' && !isItemSuperhero(i)) return false;
            else if (currentTagFilter === '🍿 Binge' && !tags.includes('Binge')) return false;
            else if (currentTagFilter === '⭐ Favorite' && !tags.includes('Favorite')) return false;
            else if (currentTagFilter.startsWith('🏷️ ')) {
                const rawTag = currentTagFilter.replace('🏷️ ', '');
                if (!tags.includes(rawTag)) return false;
            }
        }

        if (selectedGenres.size > 0) {
            const itemGenresLower = getItemGenresAndThemes(i).map(g => g.toLowerCase());
            const selArr = Array.from(selectedGenres).map(g => g.toLowerCase());
            if (genreMatchMode === 'ALL') {
                if (!selArr.every(sg => itemGenresLower.includes(sg))) return false;
            } else {
                if (!selArr.some(sg => itemGenresLower.includes(sg))) return false;
            }
        }

        if (searchQuery) {
            const matchTitle = i.title?.toLowerCase().includes(searchQuery);
            const matchAlt = i.altTitles?.toLowerCase().includes(searchQuery);
            const matchNotes = i.notes?.toLowerCase().includes(searchQuery);
            const matchAdapt = i.adaptation_note?.toLowerCase().includes(searchQuery);
            const matchGenre = getItemGenresAndThemes(i).some(g => g.toLowerCase().includes(searchQuery));
            if (!matchTitle && !matchAlt && !matchNotes && !matchAdapt && !matchGenre) return false;
        }
        return true;
    });

    if (currentSortBy === 'unread_desc') {
        filtered.sort((a, b) =>
            (getItemUnreadCount(b) - getItemUnreadCount(a)) ||
            ((b.status === 'Caught Up' ? 1 : 0) - (a.status === 'Caught Up' ? 1 : 0)) ||
            (a.title || '').localeCompare(b.title || '')
        );
    } else if (currentSortBy === 'hiatus_first') {
        filtered.sort((a, b) =>
            ((isItemOnHiatus(b) ? 1 : 0) - (isItemOnHiatus(a) ? 1 : 0)) ||
            (a.title || '').localeCompare(b.title || '')
        );
    } else if (currentSortBy === 'season_desc') {
        filtered.sort((a, b) => getSeasonSortScore(b) - getSeasonSortScore(a) || (a.title || '').localeCompare(b.title || ''));
    } else if (currentSortBy === 'season_asc') {
        filtered.sort((a, b) => (getSeasonSortScore(a) || 999999) - (getSeasonSortScore(b) || 999999) || (a.title || '').localeCompare(b.title || ''));
    } else if (currentSortBy === 'score_desc') {
        filtered.sort((a, b) => int(b.score) - int(a.score) || (a.title || '').localeCompare(b.title || ''));
    } else if (currentSortBy === 'progress_desc') {
        filtered.sort((a, b) => int(b.progress) - int(a.progress));
    } else if (currentSortBy === 'updated_desc') {
        filtered.sort((a, b) => String(b.last_consumed_at || b.updated_at || '').localeCompare(String(a.last_consumed_at || a.updated_at || '')));
    } else if (currentSortBy === 'title_asc') {
        filtered.sort((a, b) => (a.title || '').localeCompare(b.title || ''));
    } else if (currentSortBy === 'website_asc') {
        filtered.sort((a, b) => {
            const sa = getItemPrimarySiteName(a);
            const sb = getItemPrimarySiteName(b);
            if (!sa && !sb) return (a.title || '').localeCompare(b.title || '');
            if (!sa) return 1;
            if (!sb) return -1;
            return sa.localeCompare(sb) || (a.title || '').localeCompare(b.title || '');
        });
    } else if (currentSortBy === 'site_count_desc') {
        filtered.sort((a, b) => getItemSiteCount(b) - getItemSiteCount(a) || (a.title || '').localeCompare(b.title || ''));
    }

    return filtered;
}

function getFilteredItems() {
    return getFilteredAndSortedItems();
}

function extractFranchiseName(title) {
    if (!title) return 'Other';
    let base = String(title)
        .replace(/\s*[:\-–—]\s*(Season|Part|Cour|Arc|Chapter|Movie|OVA|Special|The Final|Final Season|2nd|3rd|4th|5th).*$/i, '')
        .replace(/\s+\b(Season\s*\d+|Part\s*\d+|\d+(?:st|nd|rd|th)\s+Season|II|III|IV)\b.*$/i, '')
        .replace(/\s*\((?:TV|OVA|Movie|\d{4})\)\s*$/i, '')
        .trim();
    return base || title;
}