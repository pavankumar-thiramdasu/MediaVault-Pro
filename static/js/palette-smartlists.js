// ============================================================================
// MediaVault Pro v7.1 — Global Ctrl+K Command Palette & Saved Smart Lists
// (static/js/palette-smartlists.js)
// ============================================================================
// - 100% CSP-safe (zero inline event handlers; delegated data-* listeners only)
// - Ctrl+K Command Palette searches across all 5 vault libraries (with inline
//   +1 progress increment), Saved Smart Lists, and quick app commands.
// - Saved Smart Lists persist per-user in localStorage (offline-safe) and live
//   inside the collapsible Filters panel (#smart-lists-bar).
// ============================================================================

const BUILTIN_SMART_LISTS = [
    {
        id: 'builtin-unread-manhwa',
        name: '🆕 Unread Manhwa',
        builtin: true,
        filters: {
            type: 'manga',
            status: 'ALL',
            format: 'Manhwa',
            site: 'ALL',
            tag: '🆕 Unread / New Chapters',
            hideHiatus: false,
            genres: [],
            genreMatchMode: 'ALL',
            sort: 'unread_desc',
            group: 'none',
            minScore: 0,
            searchQuery: ''
        }
    },
    {
        id: 'builtin-8plus-onhold',
        name: '⭐ 8+ On Hold',
        builtin: true,
        filters: {
            type: null, // Applies to whichever library tab is currently open
            status: 'On Hold',
            format: 'ALL',
            site: 'ALL',
            tag: 'ALL',
            hideHiatus: false,
            genres: [],
            genreMatchMode: 'ALL',
            sort: 'score_desc',
            group: 'none',
            minScore: 8,
            searchQuery: ''
        }
    },
    {
        id: 'builtin-airing-watching',
        name: '🔥 Airing Watching',
        builtin: true,
        filters: {
            type: 'anime',
            status: 'Watching',
            format: 'ALL',
            site: 'ALL',
            tag: '🔥 Airing',
            hideHiatus: false,
            genres: [],
            genreMatchMode: 'ALL',
            sort: 'updated_desc',
            group: 'none',
            minScore: 0,
            searchQuery: ''
        }
    }
];

let activeSmartListId = null;
let cmdkSelectedIndex = 0;
let cmdkCurrentEntries = [];
let paletteEventsBound = false;

// ============================================================================
// SAVED SMART LISTS (STORAGE, RENDERING & APPLY)
// ============================================================================

function getSmartListsStorageKey() {
    const uid = (typeof currentUser !== 'undefined' && currentUser && currentUser.id)
        ? String(currentUser.id)
        : 'default';
    return `mediavault_smart_lists_v1_${uid}`;
}

function loadCustomSmartLists() {
    try {
        const raw = localStorage.getItem(getSmartListsStorageKey());
        if (!raw) return [];
        const parsed = JSON.parse(raw);
        return Array.isArray(parsed) ? parsed.filter((x) => x && x.id && x.name && x.filters) : [];
    } catch (_) {
        return [];
    }
}

function saveCustomSmartLists(list) {
    try {
        localStorage.setItem(getSmartListsStorageKey(), JSON.stringify(list || []));
    } catch (_) {}
}

function getAllSmartLists() {
    return [...BUILTIN_SMART_LISTS, ...loadCustomSmartLists()];
}

function renderSmartListsBar() {
    const bar = document.getElementById('smart-lists-bar');
    if (!bar) return;

    const lists = getAllSmartLists();
    bar.classList.remove('hidden');

    const pillsHtml = lists.map((sl) => {
        const isActive = activeSmartListId === sl.id;
        const activeCls = isActive ? 'mv-smartlist-pill-active' : '';
        return `
            <span class="mv-smartlist-chip ${activeCls}">
                <button type="button" data-smartlist-apply="${escapeHtml(sl.id)}" class="mv-smartlist-btn" title="Apply saved filter preset">
                    ${escapeHtml(sl.name)}
                </button>
                ${!sl.builtin ? `
                    <button type="button" data-smartlist-delete="${escapeHtml(sl.id)}" aria-label="Delete smart list ${escapeHtml(sl.name)}" title="Delete Smart List" class="mv-smartlist-del">
                        ×
                    </button>
                ` : ''}
            </span>
        `;
    }).join('');

    bar.innerHTML = `
        <span class="text-[10px] font-bold uppercase tracking-wider text-slate-500 shrink-0 mr-1">Smart Lists:</span>
        ${pillsHtml}
        <button type="button" data-smartlist-action="save-current" class="mv-smartlist-save-btn" title="Save current Filters, Sort, Group & Genres as a reusable Smart List">
            + Save Current
        </button>
    `;
}

function applySmartList(listId) {
    const target = getAllSmartLists().find((sl) => sl.id === listId);
    if (!target) return;

    // Clicking an already-active smart list toggles it off
    if (activeSmartListId === listId) {
        activeSmartListId = null;
        if (typeof resetAllFilters === 'function') resetAllFilters();
        return;
    }

    const f = target.filters || {};
    const targetType = (f.type && ALL_LIBRARY_TYPES.includes(f.type)) ? f.type : currentType;
    if (typeof isTodayViewActive !== 'undefined' && isTodayViewActive && typeof switchType === 'function') {
        switchType(targetType, { preserveFilters: true });
    } else if (f.type && ALL_LIBRARY_TYPES.includes(f.type) && f.type !== currentType) {
        if (typeof switchType === 'function') {
            switchType(f.type, { preserveFilters: true });
        } else {
            currentType = f.type;
        }
    }

    activeSmartListId = target.id;
    currentStatusFilter = f.status || 'ALL';
    currentFormatFilter = f.format || 'ALL';
    currentSiteFilter = f.site || 'ALL';
    currentTagFilter = f.tag || 'ALL';
    hideHiatusMode = !!f.hideHiatus;
    currentSortBy = f.sort || 'default';
    currentGroupBy = f.group || 'status';
    currentMinScore = int(f.minScore || 0);
    genreMatchMode = f.genreMatchMode === 'ANY' ? 'ANY' : 'ALL';
    selectedGenres = new Set(Array.isArray(f.genres) ? f.genres : []);
    searchQuery = String(f.searchQuery || '').trim().toLowerCase();

    // Sync visible controls
    const sortSel = document.getElementById('sort-by-select');
    if (sortSel) sortSel.value = currentSortBy;
    const grpSel = document.getElementById('group-by-select');
    if (grpSel) grpSel.value = currentGroupBy;
    const searchIn = document.getElementById('search-input');
    if (searchIn) {
        searchIn.value = f.searchQuery || '';
        const clearBtn = document.getElementById('search-clear-btn');
        if (clearBtn) clearBtn.classList.toggle('hidden', !searchIn.value);
    }
    const hiatusBtn = document.getElementById('hide-hiatus-btn');
    if (hiatusBtn) {
        hiatusBtn.className = hideHiatusMode
            ? 'px-2.5 py-1.5 bg-amber-600 !text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow'
            : 'px-2.5 py-1.5 bg-slate-950 hover:bg-slate-800 border border-slate-800 rounded-xl text-slate-300 text-xs font-semibold flex items-center gap-1.5';
    }

    if (typeof renderStatusTabs === 'function') renderStatusTabs();
    if (typeof renderSiteFilterDropdown === 'function') renderSiteFilterDropdown();
    if (typeof renderFormatFilterPills === 'function') renderFormatFilterPills();
    if (typeof renderTagFilterPills === 'function') renderTagFilterPills();
    if (typeof renderGenreFilterBar === 'function') renderGenreFilterBar();
    renderSmartListsBar();
    if (typeof updateFiltersActiveBadge === 'function') updateFiltersActiveBadge();
    if (typeof renderApp === 'function') renderApp();
    showToast(`Applied Smart List: ${target.name}`, 'info');
}

function saveCurrentFiltersAsSmartList() {
    const rawName = prompt('Save current filter setup as a Smart List:\nEnter a short name (e.g. "Weekend Manhwa" or "Action 8+"):');
    if (!rawName || !rawName.trim()) return;
    const cleanName = rawName.trim().slice(0, 40);

    const customLists = loadCustomSmartLists();
    const newEntry = {
        id: `smart-${Date.now()}`,
        name: cleanName,
        builtin: false,
        filters: {
            type: currentType,
            status: currentStatusFilter,
            format: currentFormatFilter,
            site: currentSiteFilter,
            tag: currentTagFilter,
            hideHiatus: !!hideHiatusMode,
            genres: Array.from(selectedGenres),
            genreMatchMode: genreMatchMode,
            sort: currentSortBy,
            group: currentGroupBy,
            minScore: int(currentMinScore || 0),
            searchQuery: (document.getElementById('search-input')?.value || '').trim()
        }
    };

    customLists.push(newEntry);
    saveCustomSmartLists(customLists);
    activeSmartListId = newEntry.id;
    renderSmartListsBar();
    showToast(`Saved Smart List "${cleanName}"!`, 'success');
}

function deleteCustomSmartList(listId) {
    const customLists = loadCustomSmartLists();
    const hit = customLists.find((x) => x.id === listId);
    if (!hit) return;
    if (!confirm(`Delete Smart List "${hit.name}"?`)) return;

    const remaining = customLists.filter((x) => x.id !== listId);
    saveCustomSmartLists(remaining);
    if (activeSmartListId === listId) {
        activeSmartListId = null;
    }
    renderSmartListsBar();
    showToast(`Deleted Smart List "${hit.name}"`, 'info');
}

// ============================================================================
// GLOBAL CTRL+K COMMAND PALETTE
// ============================================================================

function ensureCommandPaletteModal() {
    let modal = document.getElementById('command-palette-modal');
    if (modal) return modal;

    if (Array.isArray(ALL_MODAL_IDS) && !ALL_MODAL_IDS.includes('command-palette-modal')) {
        ALL_MODAL_IDS.push('command-palette-modal');
    }

    modal = document.createElement('div');
    modal.id = 'command-palette-modal';
    modal.className = 'mv-cmdk-overlay hidden';
    modal.setAttribute('role', 'dialog');
    modal.setAttribute('aria-modal', 'true');
    modal.setAttribute('aria-label', 'Command Palette');
    modal.innerHTML = `
        <div class="mv-modal-card mv-cmdk-card">
            <div class="mv-cmdk-input-row">
                <i data-lucide="search" class="w-4 h-4 text-indigo-400 shrink-0"></i>
                <input type="text" id="cmdk-input" autocomplete="off" spellcheck="false"
                       placeholder="Jump to any title, apply a Smart List, or run a command..."
                       class="mv-cmdk-input">
                <span class="mv-kbd-hint">ESC</span>
            </div>
            <div id="cmdk-results" class="mv-cmdk-results" role="listbox"></div>
            <div class="mv-cmdk-footer">
                <span><span class="mv-kbd-hint">↑</span> <span class="mv-kbd-hint">↓</span> Navigate</span>
                <span><span class="mv-kbd-hint">Enter</span> Open / Run</span>
                <span><span class="mv-kbd-hint">Ctrl+K</span> Toggle Palette</span>
            </div>
        </div>
    `;
    document.body.appendChild(modal);
    if (typeof lucide !== 'undefined') lucide.createIcons();
    return modal;
}

function getCommandPaletteCommands() {
    return [
        { id: 'cmd-today', label: 'Open Today View', hint: 'Continue, Unread & Airing', keywords: 'today continue reading watching', icon: 'calendar-check', run: () => typeof openTodayViewEntry === 'function' && openTodayViewEntry() },
        { id: 'cmd-add', label: 'Add New Title', hint: 'Shortcut: N', keywords: 'add new entry create title', icon: 'plus-circle', run: () => typeof openEditModal === 'function' && openEditModal() },
        { id: 'cmd-releases', label: 'Check New Releases', hint: 'Scan new chapters & episodes', keywords: 'check releases unread chapters episodes update', icon: 'sparkles', run: () => typeof triggerReleaseCheck === 'function' && triggerReleaseCheck(false) },
        { id: 'cmd-unread', label: 'Open Unread & Notifications', hint: 'Unread, Reminders & Activity', keywords: 'notifications bell unread reminders activity', icon: 'bell', run: () => typeof openNotificationsModalView === 'function' && openNotificationsModalView('unread') },
        { id: 'cmd-sync', label: 'Open 1-Click OAuth & Sync', hint: 'AniList, MAL, MangaBaka, Comick, Simkl, Trakt', keywords: 'sync oauth anilist mal mangabaka comick simkl trakt push pull', icon: 'refresh-cw', run: () => typeof openSyncSettingsModal === 'function' && openSyncSettingsModal() },
        { id: 'cmd-catalog', label: 'Open Catalog & For You (8+)', hint: 'Search & Recommendations', keywords: 'catalog search recommendations for you discover', icon: 'compass', run: () => typeof openApiSearchModal === 'function' && openApiSearchModal() },
        { id: 'cmd-stats', label: 'Open Stats & Activity Heatmap', hint: 'Streaks, volume & ratings', keywords: 'stats statistics heatmap streak ratings wrapped', icon: 'bar-chart-2', run: () => typeof openStatsModal === 'function' && openStatsModal() },
        { id: 'cmd-calendar', label: 'Open Weekly Release Calendar', hint: 'Airing schedule', keywords: 'calendar schedule airing weekly', icon: 'calendar', run: () => typeof openCalendarModal === 'function' && openCalendarModal() },
        { id: 'cmd-pick', label: 'Pick For Me (Random Title)', hint: 'Spin the wheel', keywords: 'random pick spin wheel decide', icon: 'shuffle', run: () => typeof spinTheWheel === 'function' && spinTheWheel() },
        { id: 'cmd-data', label: 'Open Backup, Bookmarklet & Link Tools', hint: 'Export, Import, Domain Swap, Health', keywords: 'backup export import excel json bookmarklet domain swap link health enrich', icon: 'database', run: () => typeof openDataModal === 'function' && openDataModal() },
        { id: 'cmd-repair', label: 'Run Consistency Check & Repair', hint: 'Merge duplicates & fix bounds', keywords: 'deduplicate repair consistency fix duplicates', icon: 'shield-check', run: () => typeof runVaultDeduplication === 'function' && runVaultDeduplication() },
        { id: 'cmd-account', label: 'Open Account, Sharing & Admin', hint: 'Profile, password & backups', keywords: 'account users profile sharing admin password', icon: 'user-circle', run: () => typeof openUsersModal === 'function' && openUsersModal() },
        { id: 'cmd-network', label: 'Open Tailscale / Mobile QR', hint: 'LAN & Tailscale Serve URLs', keywords: 'network mobile qr tailscale lan', icon: 'smartphone', run: () => typeof openNetworkModal === 'function' && openNetworkModal() },
        { id: 'cmd-filters', label: 'Toggle Filters Panel', hint: 'Sort, Group, Site, Genres', keywords: 'filters sort group genre site', icon: 'sliders-horizontal', run: () => typeof toggleFiltersPanel === 'function' && toggleFiltersPanel() },
        { id: 'cmd-hiatus', label: hideHiatusMode ? 'Show Hiatus Titles' : 'Hide Hiatus Titles', hint: 'Toggle hiatus visibility', keywords: 'hiatus hide show pause', icon: 'pause-circle', run: () => typeof toggleHideHiatusMode === 'function' && toggleHideHiatusMode() },
        { id: 'cmd-bulk', label: isBulkSelectMode ? 'Exit Bulk Edit Mode' : 'Enter Bulk Edit Mode', hint: 'Multi-select cards', keywords: 'bulk edit multi select', icon: 'check-square', run: () => typeof toggleBulkSelectMode === 'function' && toggleBulkSelectMode() },
        { id: 'cmd-guest', label: isGuestMode ? 'Turn Off Guest Mode' : 'Turn On Guest Mode', hint: 'Shortcut: G', keywords: 'guest privacy hide notes score', icon: 'eye-off', run: () => typeof toggleGuestMode === 'function' && toggleGuestMode() },
        { id: 'cmd-theme', label: 'Toggle Dark / Light Theme', hint: 'Switch color mode', keywords: 'theme dark light mode appearance', icon: 'sun', run: () => typeof toggleTheme === 'function' && toggleTheme() },
        { id: 'cmd-lib-anime', label: 'Switch Library → Anime', hint: 'Anime shelf', keywords: 'library anime tab', icon: 'tv', run: () => typeof switchType === 'function' && switchType('anime') },
        { id: 'cmd-lib-manga', label: 'Switch Library → Manga & Manhwa', hint: 'Manga / Manhwa / Manhua shelf', keywords: 'library manga manhwa manhua tab', icon: 'book-open', run: () => typeof switchType === 'function' && switchType('manga') },
        { id: 'cmd-lib-novel', label: 'Switch Library → Novels', hint: 'Light & Web Novels shelf', keywords: 'library novel light web novel tab', icon: 'scroll-text', run: () => typeof switchType === 'function' && switchType('novel') },
        { id: 'cmd-lib-movie', label: 'Switch Library → Movies', hint: 'Movies shelf', keywords: 'library movie film tab', icon: 'film', run: () => typeof switchType === 'function' && switchType('movie') },
        { id: 'cmd-lib-tv', label: 'Switch Library → TV Shows', hint: 'TV Shows & K-Dramas shelf', keywords: 'library tv show kdrama tab', icon: 'clapperboard', run: () => typeof switchType === 'function' && switchType('tv') },
        { id: 'cmd-lock', label: 'Sign Out / Lock Vault', hint: 'Clear session & offline cache', keywords: 'logout sign out lock', icon: 'lock', run: () => typeof lockVaultSession === 'function' && lockVaultSession() }
    ];
}

function buildCommandPaletteEntries(rawQuery) {
    const q = String(rawQuery || '').trim().toLowerCase();
    const entries = [];
    const activeVault = (Array.isArray(mediaItems) ? mediaItems : []).filter((i) => !i.is_trashed);

    // 1. Vault Titles
    let matchedTitles = [];
    if (!q) {
        matchedTitles = [...activeVault]
            .filter((i) => ['Watching', 'Reading', 'Caught Up'].includes(i.status))
            .sort((a, b) => String(b.last_consumed_at || b.updated_at || '').localeCompare(String(a.last_consumed_at || a.updated_at || '')))
            .slice(0, 6);
    } else {
        const scored = [];
        activeVault.forEach((it) => {
            const titleLow = String(it.title || '').toLowerCase();
            const altLow = String(it.altTitles || '').toLowerCase();
            const genreLow = (it.genres || []).join(' ').toLowerCase();
            const noteLow = String(it.notes || '').toLowerCase();

            let score = 0;
            if (titleLow === q) score = 100;
            else if (titleLow.startsWith(q)) score = 85;
            else if (titleLow.includes(q)) score = 70;
            else if (altLow.includes(q)) score = 60;
            else if (genreLow.includes(q) || noteLow.includes(q)) score = 40;
            if (score > 0) scored.push({ score, item: it });
        });
        scored.sort((a, b) => b.score - a.score || (a.item.title || '').localeCompare(b.item.title || ''));
        matchedTitles = scored.slice(0, 10).map((s) => s.item);
    }

    matchedTitles.forEach((it) => {
        entries.push({
            kind: 'item',
            group: q ? 'Titles in Your Vault' : 'Recently Active Titles',
            id: `item:${it.id}`,
            item: it
        });
    });

    // 2. Saved Smart Lists
    const smartLists = getAllSmartLists().filter((sl) => !q || sl.name.toLowerCase().includes(q) || 'smart list filter preset'.includes(q));
    smartLists.slice(0, q ? 6 : 4).forEach((sl) => {
        entries.push({
            kind: 'smartlist',
            group: 'Saved Smart Lists',
            id: `sl:${sl.id}`,
            smartList: sl
        });
    });

    // 3. Quick Commands & Navigation
    const allCmds = getCommandPaletteCommands();
    const matchedCmds = q
        ? allCmds.filter((c) => `${c.label} ${c.hint} ${c.keywords}`.toLowerCase().includes(q))
        : allCmds.slice(0, 8);
    matchedCmds.slice(0, 10).forEach((cmd) => {
        entries.push({
            kind: 'command',
            group: 'Commands & Navigation',
            id: cmd.id,
            cmd
        });
    });

    return entries;
}

function renderCommandPaletteResults(rawQuery = '') {
    const box = document.getElementById('cmdk-results');
    if (!box) return;

    cmdkCurrentEntries = buildCommandPaletteEntries(rawQuery);
    if (cmdkSelectedIndex >= cmdkCurrentEntries.length) cmdkSelectedIndex = 0;

    if (cmdkCurrentEntries.length === 0) {
        box.innerHTML = `<p class="text-xs text-slate-500 text-center py-8 italic">No matching titles, smart lists, or commands.</p>`;
        return;
    }

    const fallbackCover = 'https://placehold.co/60x90/1e293b/94a3b8?text=MV';
    const readOnly = (typeof isReadOnlyVault === 'function') ? isReadOnlyVault() : false;
    let lastGroup = '';
    let html = '';

    cmdkCurrentEntries.forEach((entry, idx) => {
        if (entry.group !== lastGroup) {
            lastGroup = entry.group;
            html += `<div class="mv-cmdk-group-label">${escapeHtml(entry.group)}</div>`;
        }

        const isSel = idx === cmdkSelectedIndex;
        const selCls = isSel ? 'mv-cmdk-row-active' : '';

        if (entry.kind === 'item') {
            const it = entry.item;
            const safeThumb = escapeHtml(sanitizeExternalUrl(it.thumbnail, fallbackCover));
            const progText = (typeof formatCardProgressText === 'function')
                ? formatCardProgressText(it, true)
                : String(it.progress || 0);
            const unreadCnt = (typeof getItemUnreadCount === 'function') ? getItemUnreadCount(it) : 0;

            html += `
                <div class="mv-cmdk-row ${selCls}" role="option" aria-selected="${isSel ? 'true' : 'false'}" data-cmdk-idx="${idx}">
                    <div class="flex items-center gap-2.5 min-w-0 flex-1">
                        <img src="${safeThumb}" data-cmdk-thumb="1" alt="" class="mv-cmdk-thumb">
                        <div class="min-w-0 flex-1">
                            <div class="flex items-center gap-1.5">
                                <span class="text-xs font-bold text-slate-100 truncate">${escapeHtml(it.title)}</span>
                                ${unreadCnt > 0 ? `<span class="mv-unread-pill">+${unreadCnt} New</span>` : ''}
                            </div>
                            <p class="text-[11px] text-slate-400 truncate">
                                <span class="uppercase text-[10px] text-indigo-300 font-semibold">${escapeHtml(it.type)}</span>
                                • ${escapeHtml(it.status || '')}
                                • <span data-cmdk-prog-id="${escapeHtml(it.id)}" class="text-slate-200 font-semibold">${escapeHtml(progText)}</span>
                            </p>
                        </div>
                    </div>
                    ${!readOnly ? `
                        <button type="button" data-cmdk-plus="${escapeHtml(it.id)}" class="mv-cmdk-plus-btn" title="Increment progress by +1">
                            +1
                        </button>
                    ` : ''}
                </div>
            `;
        } else if (entry.kind === 'smartlist') {
            const sl = entry.smartList;
            html += `
                <div class="mv-cmdk-row ${selCls}" role="option" aria-selected="${isSel ? 'true' : 'false'}" data-cmdk-idx="${idx}">
                    <div class="flex items-center gap-2.5 min-w-0 flex-1">
                        <span class="mv-cmdk-icon-box text-amber-400"><i data-lucide="bookmark" class="w-3.5 h-3.5"></i></span>
                        <div class="min-w-0 flex-1">
                            <p class="text-xs font-bold text-slate-100 truncate">${escapeHtml(sl.name)}</p>
                            <p class="text-[10px] text-slate-400 truncate">Apply Smart List preset</p>
                        </div>
                    </div>
                    <span class="text-[10px] font-semibold text-indigo-300 shrink-0">Preset</span>
                </div>
            `;
        } else if (entry.kind === 'command') {
            const c = entry.cmd;
            html += `
                <div class="mv-cmdk-row ${selCls}" role="option" aria-selected="${isSel ? 'true' : 'false'}" data-cmdk-idx="${idx}">
                    <div class="flex items-center gap-2.5 min-w-0 flex-1">
                        <span class="mv-cmdk-icon-box text-indigo-300"><i data-lucide="${escapeHtml(c.icon || 'terminal')}" class="w-3.5 h-3.5"></i></span>
                        <div class="min-w-0 flex-1">
                            <p class="text-xs font-semibold text-slate-100 truncate">${escapeHtml(c.label)}</p>
                            ${c.hint ? `<p class="text-[10px] text-slate-400 truncate">${escapeHtml(c.hint)}</p>` : ''}
                        </div>
                    </div>
                    <span class="text-[10px] text-slate-500 shrink-0">Run</span>
                </div>
            `;
        }
    });

    box.innerHTML = html;
    box.querySelectorAll('img[data-cmdk-thumb]').forEach((img) => {
        img.addEventListener('error', () => { img.src = fallbackCover; }, { once: true });
    });
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function updateCommandPaletteSelection(newIdx) {
    if (cmdkCurrentEntries.length === 0) return;
    cmdkSelectedIndex = (newIdx + cmdkCurrentEntries.length) % cmdkCurrentEntries.length;
    const rows = document.querySelectorAll('#cmdk-results [data-cmdk-idx]');
    rows.forEach((row) => {
        const idx = parseInt(row.getAttribute('data-cmdk-idx'), 10);
        const isActive = idx === cmdkSelectedIndex;
        row.classList.toggle('mv-cmdk-row-active', isActive);
        row.setAttribute('aria-selected', isActive ? 'true' : 'false');
        if (isActive) {
            row.scrollIntoView({ block: 'nearest' });
        }
    });
}

function executeCommandPaletteEntry(idx) {
    const entry = cmdkCurrentEntries[idx];
    if (!entry) return;
    closeCommandPalette();

    if (entry.kind === 'item' && entry.item) {
        if (typeof openDetailModal === 'function') openDetailModal(entry.item.id);
    } else if (entry.kind === 'smartlist' && entry.smartList) {
        applySmartList(entry.smartList.id);
    } else if (entry.kind === 'command' && entry.cmd && typeof entry.cmd.run === 'function') {
        entry.cmd.run();
    }
}

function openCommandPalette() {
    const lockOverlay = document.getElementById('auth-lock-overlay');
    if (lockOverlay && !lockOverlay.classList.contains('hidden')) return;

    const modal = ensureCommandPaletteModal();
    if (!modal.classList.contains('hidden')) {
        closeCommandPalette();
        return;
    }

    if (typeof closeMoreMenu === 'function') closeMoreMenu();
    modal.classList.remove('hidden');
    cmdkSelectedIndex = 0;

    const input = document.getElementById('cmdk-input');
    if (input) {
        input.value = '';
        renderCommandPaletteResults('');
        requestAnimationFrame(() => input.focus());
    }
}

function closeCommandPalette() {
    closeModalById('command-palette-modal');
}

// ============================================================================
// DELEGATED EVENT LISTENERS (SMART LISTS + COMMAND PALETTE)
// ============================================================================

function bindPaletteAndSmartListEvents() {
    if (paletteEventsBound) return;
    paletteEventsBound = true;

    document.addEventListener('click', (e) => {
        // Smart List apply / save / delete
        const slApply = e.target.closest('[data-smartlist-apply]');
        if (slApply) {
            const id = slApply.getAttribute('data-smartlist-apply');
            if (id) applySmartList(id);
            return;
        }

        const slDel = e.target.closest('[data-smartlist-delete]');
        if (slDel) {
            e.stopPropagation();
            const id = slDel.getAttribute('data-smartlist-delete');
            if (id) deleteCustomSmartList(id);
            return;
        }

        const slAction = e.target.closest('[data-smartlist-action]');
        if (slAction) {
            if (slAction.getAttribute('data-smartlist-action') === 'save-current') {
                saveCurrentFiltersAsSmartList();
            }
            return;
        }

        // Command Palette inline +1 increment button
        const plusBtn = e.target.closest('[data-cmdk-plus]');
        if (plusBtn) {
            e.stopPropagation();
            const itemId = plusBtn.getAttribute('data-cmdk-plus');
            if (itemId && typeof adjustProgress === 'function') {
                adjustProgress(itemId, 1);
                const fresh = mediaItems.find((m) => String(m.id) === String(itemId));
                if (fresh) {
                    const progEl = document.querySelector(`[data-cmdk-prog-id="${CSS.escape(String(itemId))}"]`);
                    if (progEl && typeof formatCardProgressText === 'function') {
                        progEl.textContent = formatCardProgressText(fresh, true);
                    }
                }
            }
            return;
        }

        // Command Palette row click
        const rowEl = e.target.closest('[data-cmdk-idx]');
        if (rowEl) {
            const idx = parseInt(rowEl.getAttribute('data-cmdk-idx'), 10);
            if (!Number.isNaN(idx)) executeCommandPaletteEntry(idx);
            return;
        }
    });

    document.addEventListener('input', (e) => {
        if (e.target && e.target.id === 'cmdk-input') {
            cmdkSelectedIndex = 0;
            renderCommandPaletteResults(e.target.value);
        }
    });

    document.addEventListener('keydown', (e) => {
        const modal = document.getElementById('command-palette-modal');
        if (!modal || modal.classList.contains('hidden')) return;

        if (e.key === 'ArrowDown') {
            e.preventDefault();
            updateCommandPaletteSelection(cmdkSelectedIndex + 1);
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            updateCommandPaletteSelection(cmdkSelectedIndex - 1);
        } else if (e.key === 'Enter') {
            e.preventDefault();
            executeCommandPaletteEntry(cmdkSelectedIndex);
        } else if (e.key === 'Escape') {
            e.preventDefault();
            closeCommandPalette();
        }
    });
}

bindPaletteAndSmartListEvents();