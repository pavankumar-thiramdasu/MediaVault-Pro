// ============================================================================
// MediaVault Pro v7.1 — Library Grid/List Rendering, Status & Unread Badges,
// Progress Formatting & Live UI Sync (static/js/media-cards.js)
// ============================================================================

// --- HIGH-CONTRAST STATUS BADGE META ---
function getCardStatusBadgeMeta(item) {
    if (typeof isItemOnHiatus === 'function' && isItemOnHiatus(item)) {
        return {
            label: '⏸️ HIATUS',
            cls: 'mv-status-hiatus',
            tooltip: `On Hiatus (${item.status || 'Active'})`
        };
    }
    const st = String((item && item.status) || '').trim();
    const map = {
        'Reading': { label: 'READING', cls: 'mv-status-reading' },
        'Watching': { label: 'WATCHING', cls: 'mv-status-reading' },
        'Caught Up': { label: 'CAUGHT UP', cls: 'mv-status-caughtup' },
        'Completed': { label: 'COMPLETED', cls: 'mv-status-completed' },
        'On Hold': { label: 'ON HOLD', cls: 'mv-status-onhold' },
        'Dropped': { label: 'DROPPED', cls: 'mv-status-dropped' },
        'Plan to Read': { label: 'PLAN TO READ', cls: 'mv-status-plan' },
        'Plan to Watch': { label: 'PLAN TO WATCH', cls: 'mv-status-plan' },
        'To Review': { label: 'INBOX', cls: 'mv-status-review' }
    };
    const hit = map[st] || { label: st.toUpperCase() || 'ACTIVE', cls: 'mv-status-onhold' };
    return { ...hit, tooltip: st };
}

// --- CARD PROGRESS FORMATTER ---
function getProgressPrefix(item) {
    const u = String((item && item.progress_unit) || '').toLowerCase().trim();
    if (u === 'chapters') return 'Ch.';
    if (u === 'episodes') return 'Ep.';
    if (u === 'volumes') return 'Vol.';
    if (u === 'pages') return 'Pg.';
    if (u === 'minutes' || u === 'percent') return '';
    return (item && (item.type === 'manga' || item.type === 'novel')) ? 'Ch.' : 'Ep.';
}

function formatCardProgressText(item, includeUnitWhenTotal = false) {
    const prog = int(item && item.progress);
    const tot = int(item && item.total);
    const u = String((item && item.progress_unit) || '').toLowerCase().trim();

    if (u === 'percent') return `${prog}%`;
    if (u === 'minutes') return tot > 0 ? `${prog}/${tot}m` : `${prog}m`;

    if (tot > 0) {
        return includeUnitWhenTotal ? `${prog}/${tot} ${getShortUnitLabel(item)}` : `${prog}/${tot}`;
    }
    const prefix = getProgressPrefix(item);
    return prefix ? `${prefix} ${prog}` : String(prog);
}

function computeProgressPercent(item) {
    const prog = int(item && item.progress);
    const tot = int(item && item.total);
    if (item && item.progress_unit === 'percent') return Math.min(100, Math.max(0, prog));
    return tot > 0 ? Math.min(100, Math.max(0, Math.round((prog / tot) * 100))) : 0;
}

function syncProgressUIForItem(item) {
    if (!item) return;
    const idStr = String(item.id);
    const pct = computeProgressPercent(item);
    const unreadCnt = (typeof getItemUnreadCount === 'function') ? getItemUnreadCount(item) : 0;

    document.querySelectorAll('[data-progress-id]').forEach(el => {
        if (el.getAttribute('data-progress-id') === idStr) {
            const isList = el.getAttribute('data-progress-layout') === 'list';
            el.textContent = formatCardProgressText(item, isList);
        }
    });

    document.querySelectorAll('[data-progress-bar-id]').forEach(bar => {
        if (bar.getAttribute('data-progress-bar-id') === idStr) {
            bar.style.width = `${pct}%`;
        }
    });

    document.querySelectorAll('[data-unread-pill-id]').forEach(pill => {
        if (pill.getAttribute('data-unread-pill-id') === idStr) {
            if (unreadCnt > 0) {
                pill.textContent = `+${unreadCnt} New`;
                pill.classList.remove('hidden');
            } else {
                pill.classList.add('hidden');
            }
        }
    });

    if (activeDetailItem && String(activeDetailItem.id) === idStr) {
        const dp = document.getElementById('detail-progress');
        if (dp) dp.innerText = item.progress || 0;
        const dub = document.getElementById('detail-unread-badge');
        if (dub) {
            if (unreadCnt > 0) {
                dub.innerText = `+${unreadCnt} New`;
                dub.classList.remove('hidden');
            } else {
                dub.classList.add('hidden');
            }
        }
        if (typeof renderDetailLinks === 'function') renderDetailLinks(item);
    }

    if (typeof syncTodayProgressForItem === 'function') {
        syncTodayProgressForItem(item);
    }

    if (typeof refreshCardSiteLinksForItem === 'function') {
        refreshCardSiteLinksForItem(item);
    }
    if (typeof refreshUnreadFromVault === 'function') {
        refreshUnreadFromVault();
    }
}

// --- MAIN LIBRARY RENDERER ---
function renderApp() {
    if (typeof isTodayViewActive !== 'undefined' && isTodayViewActive && typeof renderTodayView === 'function') {
        renderTodayView();
        return;
    }

    if (typeof hideSiteLinksPopover === 'function') hideSiteLinksPopover();
    const container = document.getElementById('content-container');
    if (!container) return;
    const items = getFilteredAndSortedItems();
    if (items.length === 0) {
        container.innerHTML = `<div class="text-center py-20 text-slate-500">No items found matching your current filters.</div>`;
        return;
    }
    container.innerHTML = '';

    if (currentStatusFilter === '__TRASH__') {
        renderGroupBlock(container, '🗑️ Soft-Deleted Trash (Recoverable)', items);
    } else if (currentStatusFilter === '__ARCHIVED__') {
        renderGroupBlock(container, '💤 Snoozed / Archived Titles', items);
    } else if (currentGroupBy === 'none') {
        renderGroupBlock(container, 'All', items);
    } else if (currentGroupBy === 'hiatus') {
        const onHiatus = items.filter((i) => isItemOnHiatus(i));
        const activeList = items.filter((i) => !isItemOnHiatus(i));
        if (onHiatus.length > 0) renderGroupBlock(container, '⏸️ On Hiatus', onHiatus);
        if (activeList.length > 0) renderGroupBlock(container, '▶️ Active / Publishing', activeList);
    } else if (currentGroupBy === 'status') {
        getStatusesForType(currentType).forEach(st => {
            const grp = items.filter(i => i.status === st);
            if (grp.length > 0) renderGroupBlock(container, st, grp);
        });
    } else if (currentGroupBy === 'season') {
        const sGroups = new Map();
        const sortedBySeason = [...items].sort((a, b) => getSeasonSortScore(b) - getSeasonSortScore(a));
        sortedBySeason.forEach(i => {
            const lbl = formatSeasonBadge(i) || 'Unknown Season / TBA';
            if (!sGroups.has(lbl)) sGroups.set(lbl, []);
            sGroups.get(lbl).push(i);
        });
        sGroups.forEach((grp, lbl) => renderGroupBlock(container, `🗓️ ${lbl}`, grp));
    } else if (currentGroupBy === 'franchise') {
        const fMap = {};
        items.forEach(i => {
            const fName = extractFranchiseName(i.title);
            if (!fMap[fName]) fMap[fName] = [];
            fMap[fName].push(i);
        });
        Object.keys(fMap).sort((a, b) => a.localeCompare(b)).forEach(fName => {
            const sortedGroup = fMap[fName].sort((a, b) => (getSeasonSortScore(a) || 999999) - (getSeasonSortScore(b) || 999999));
            renderGroupBlock(container, fName, sortedGroup);
        });
    } else if (currentGroupBy === 'genre') {
        const map = {};
        items.forEach(i => (i.genres && i.genres.length ? i.genres : ['Unassigned']).forEach(g => {
            if (!map[g]) map[g] = [];
            map[g].push(i);
        }));
        Object.keys(map).sort().forEach(g => renderGroupBlock(container, g, map[g]));
    } else if (currentGroupBy === 'website') {
        const siteGroups = new Map();
        const noSiteItems = [];
        const singleSiteSelected = currentSiteFilter !== 'ALL' && currentSiteFilter !== '__NO_SITE__';

        items.forEach((i) => {
            const entries = getItemNonWikiSiteEntries(i);
            if (entries.length === 0) {
                noSiteItems.push(i);
                return;
            }
            const seenForItem = new Set();
            entries.forEach((entry) => {
                const info = getCanonicalSiteInfo(entry);
                if (singleSiteSelected && info.key !== currentSiteFilter) return;
                if (!info.name || seenForItem.has(info.name)) return;
                seenForItem.add(info.name);
                if (!siteGroups.has(info.name)) siteGroups.set(info.name, []);
                siteGroups.get(info.name).push(i);
            });
        });

        Array.from(siteGroups.keys()).sort((a, b) => a.localeCompare(b)).forEach((siteName) => {
            renderGroupBlock(container, `🌐 ${siteName}`, siteGroups.get(siteName));
        });
        if (noSiteItems.length > 0) {
            renderGroupBlock(container, '🚫 No Website Link', noSiteItems);
        }
    }
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function renderGroupBlock(container, title, items) {
    const sec = document.createElement('section');
    sec.className = 'space-y-3 mb-6';
    sec.innerHTML = `<div class="flex items-center space-x-2 border-b border-slate-800 pb-2"><h2 class="text-sm sm:text-base font-bold text-slate-200">${escapeHtml(title)}</h2><span class="px-2 py-0.5 text-[10px] bg-slate-800 text-slate-400 rounded-full">${items.length}</span></div>`;
    const grid = document.createElement('div');
    grid.className = currentViewMode === 'grid' ? 'mv-card-grid' : 'space-y-2';
    items.forEach(i => grid.appendChild(currentViewMode === 'grid' ? createGridCard(i) : createListItem(i)));
    sec.appendChild(grid);
    container.appendChild(sec);
}

function createGridCard(item) {
    const card = document.createElement('div');
    const safeIdAttr = escapeHtml(item.id);
    const fallbackCover = 'https://placehold.co/300x450/1e293b/94a3b8?text=No+Cover';
    const safeThumb = escapeHtml(sanitizeExternalUrl(item.thumbnail, fallbackCover));
    const readOnly = isReadOnlyVault();
    const isShared = !!item.is_shared;
    const isLocked = !!(item.sync_locked || item.local_only);
    const tot = int(item.total);
    const score = int(item.score);
    const unitShort = getShortUnitLabel(item);
    const seasonLbl = formatSeasonBadge(item);
    const pct = computeProgressPercent(item);
    const isBulkChecked = selectedBulkIds.has(item.id);
    const progressDisplay = formatCardProgressText(item, false);
    const cardSiteLinksHtml = (typeof renderCardSiteLinks === 'function') ? renderCardSiteLinks(item) : '';

    const badgeMeta = getCardStatusBadgeMeta(item);
    const unreadCnt = getItemUnreadCount(item);

    card.className = `mv-card-3d group bg-slate-900 border ${isBulkChecked ? 'border-amber-400 ring-2 ring-amber-400/40' : 'border-slate-800 hover:border-indigo-500'} rounded-xl sm:rounded-2xl overflow-hidden shadow flex flex-col cursor-pointer relative`;
    card.addEventListener('click', (e) => {
        if (isBulkSelectMode) {
            toggleBulkItemSelection(item.id);
            return;
        }
        if (!e.target.closest('.no-click') && !e.target.closest('[data-spoiler-toggle]')) {
            openDetailModal(item.id);
        }
    });

    card.innerHTML = `
        <div class="mv-card-cover-sheen">
            <img src="${safeThumb}" loading="lazy" class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-300">
            <!-- Top-Right High-Contrast Status Highlight & +N New Unread Stack -->
            <div class="mv-cover-top-right">
                <span title="${escapeHtml(badgeMeta.tooltip)}" class="mv-status-pill ${badgeMeta.cls}">${escapeHtml(badgeMeta.label)}</span>
                <span data-unread-pill-id="${safeIdAttr}" class="mv-unread-pill ${unreadCnt > 0 ? '' : 'hidden'}">+${unreadCnt} New</span>
            </div>
            ${seasonLbl ? `<span class="mv-cover-bottom-left px-1.5 py-0.5 text-[9px] font-semibold rounded bg-slate-950/85 text-indigo-300 border border-slate-800">${escapeHtml(seasonLbl)}</span>` : ''}
            ${(!isGuestMode && score > 0) ? `<span class="mv-cover-bottom-right px-1.5 py-0.5 text-[10px] font-bold rounded bg-amber-500/90 !text-slate-950 shadow">★ ${score}</span>` : ''}
            ${isBulkSelectMode ? `
                <div class="mv-cover-top-left mv-cover-bulk-check rounded bg-slate-950/90 border ${isBulkChecked ? 'border-amber-400 bg-amber-500 !text-slate-950' : 'border-slate-600'} text-xs font-bold">
                    ${isBulkChecked ? '✓' : ''}
                </div>
            ` : (!readOnly ? `
                <div class="no-click mv-cover-top-left">
                    <button type="button" data-card-action="toggle-share" data-item-id="${safeIdAttr}" title="${isShared ? 'Shared' : 'Private'}"
                            class="p-1 rounded-md border ${isShared ? 'bg-purple-600/90 !text-white border-purple-400' : 'bg-slate-950/80 text-slate-400 border-slate-800 hover:text-white'}">
                        <i data-lucide="share-2" class="w-3 h-3"></i>
                    </button>
                    ${isLocked ? `<span class="p-1 rounded-md bg-amber-500/90 !text-slate-950 text-[9px] font-bold" title="Sync-Locked / Local-Only">🔒</span>` : ''}
                </div>
            ` : '')}
            <div class="mv-cover-progress-track">
                <div data-progress-bar-id="${safeIdAttr}" class="h-full bg-indigo-500 transition-all" style="width: ${pct}%"></div>
            </div>
        </div>
        <div class="p-2 sm:p-3 flex-1 flex flex-col justify-between gap-2">
            <div class="space-y-0.5">
                <h3 title="${escapeHtml(item.title)}" class="font-bold text-xs sm:text-sm text-slate-100 line-clamp-2 leading-snug">${escapeHtml(item.title)}</h3>
                ${item.altTitles ? `<p title="${escapeHtml(item.altTitles)}" class="text-[10px] sm:text-xs text-slate-400 font-mono line-clamp-1">${escapeHtml(item.altTitles)}</p>` : ''}
                ${(!isGuestMode && item.notes) ? `<p class="text-[10px] text-amber-400/90 line-clamp-1">📝 ${formatNotesWithSpoilers(item.notes)}</p>` : ''}
            </div>
            <div class="mv-card-footer no-click">
                ${item.is_trashed ? `
                    <button type="button" data-card-action="restore-trash" data-item-id="${safeIdAttr}" class="px-2 py-0.5 bg-emerald-600 !text-white rounded text-[10px] font-semibold">Restore</button>
                    <button type="button" data-card-action="permanent-delete" data-item-id="${safeIdAttr}" class="px-2 py-0.5 bg-red-600 !text-white rounded text-[10px] font-semibold">Delete</button>
                ` : (readOnly ? `
                    <span class="text-[10px] sm:text-xs font-bold text-indigo-400 whitespace-nowrap">${escapeHtml(formatCardProgressText(item, true))}</span>
                    <button type="button" data-card-action="copy-to-vault" data-item-id="${safeIdAttr}" class="px-2 py-0.5 bg-purple-600 !text-white rounded text-[10px] font-semibold shrink-0">+ Copy</button>
                ` : `
                    <div class="flex items-center space-x-1 bg-slate-950 p-0.5 rounded border border-slate-800 shrink-0">
                        <button type="button" data-card-action="adjust-progress" data-item-id="${safeIdAttr}" data-delta="-1" class="p-0.5 hover:bg-slate-800 text-slate-300 rounded" title="Decrease progress"><i data-lucide="minus" class="w-3 h-3"></i></button>
                        <button type="button" data-card-action="inline-progress" data-item-id="${safeIdAttr}" data-progress-id="${safeIdAttr}" data-progress-layout="grid"
                                title="Click to type chapter / episode number directly"
                                class="mv-progress-editable text-[10px] sm:text-xs font-bold text-indigo-400 px-1 whitespace-nowrap">${escapeHtml(progressDisplay)}</button>
                        <button type="button" data-card-action="adjust-progress" data-item-id="${safeIdAttr}" data-delta="1" class="p-0.5 bg-indigo-600 !text-white rounded" title="Increase progress"><i data-lucide="plus" class="w-3 h-3"></i></button>
                    </div>
                    ${cardSiteLinksHtml || (tot > 0 ? `<span class="text-[9px] text-slate-500 hidden sm:inline shrink-0">${escapeHtml(unitShort)}</span>` : '')}
                `)}
            </div>
        </div>
    `;
    const imgEl = card.querySelector('img');
    if (imgEl) {
        imgEl.addEventListener('error', () => { imgEl.src = fallbackCover; }, { once: true });
    }
    return card;
}

function createListItem(item) {
    const row = document.createElement('div');
    const safeIdAttr = escapeHtml(item.id);
    const fallbackCover = 'https://placehold.co/100x150/1e293b/94a3b8?text=No+Cover';
    const safeThumb = escapeHtml(sanitizeExternalUrl(item.thumbnail, fallbackCover));
    const readOnly = isReadOnlyVault();
    const isShared = !!item.is_shared;
    const score = int(item.score);
    const seasonLbl = formatSeasonBadge(item);
    const progressDisplay = formatCardProgressText(item, true);
    const badgeMeta = getCardStatusBadgeMeta(item);
    const unreadCnt = getItemUnreadCount(item);
    const cardSiteLinksHtml = (!item.is_trashed && typeof renderCardSiteLinks === 'function')
        ? renderCardSiteLinks(item)
        : '';

    row.className = 'mv-card-3d group bg-slate-900 border border-slate-800 hover:border-indigo-500 rounded-xl p-3 flex items-center justify-between gap-4 cursor-pointer';
    row.addEventListener('click', (e) => {
        if (isBulkSelectMode) {
            toggleBulkItemSelection(item.id);
            return;
        }
        if (!e.target.closest('.no-click') && !e.target.closest('[data-spoiler-toggle]')) {
            openDetailModal(item.id);
        }
    });
    row.innerHTML = `
        <div class="flex items-center space-x-3 flex-1 min-w-0">
            <img src="${safeThumb}" loading="lazy" class="w-12 h-16 object-cover rounded border border-slate-800 shrink-0">
            <div class="min-w-0 flex-1">
                <div class="flex items-center gap-2 flex-wrap">
                    <h3 title="${escapeHtml(item.title)}" class="font-bold text-sm text-slate-200 truncate">${escapeHtml(item.title)}</h3>
                    <span data-unread-pill-id="${safeIdAttr}" class="mv-unread-pill ${unreadCnt > 0 ? '' : 'hidden'}">+${unreadCnt} New</span>
                    ${seasonLbl ? `<span class="px-1.5 py-0.5 text-[10px] bg-slate-950 text-indigo-300 border border-slate-800 rounded">${escapeHtml(seasonLbl)}</span>` : ''}
                    ${(!isGuestMode && score > 0) ? `<span class="px-1.5 py-0.5 text-[10px] font-bold rounded bg-amber-500/20 text-amber-300 border border-amber-500/30">★ ${score}</span>` : ''}
                </div>
                <p class="text-xs text-slate-400 font-mono truncate">${(!isGuestMode && item.notes) ? `📝 ${formatNotesWithSpoilers(item.notes)}` : escapeHtml(item.altTitles || '')}</p>
            </div>
        </div>
        <div class="flex items-center space-x-2 no-click shrink-0">
            ${cardSiteLinksHtml}
            ${!readOnly ? `
                <button type="button" data-card-action="toggle-share" data-item-id="${safeIdAttr}" class="p-1.5 rounded-lg border ${isShared ? 'bg-purple-600/20 text-purple-300 border-purple-500/40' : 'bg-slate-950 text-slate-500 border-slate-800'}">
                    <i data-lucide="share-2" class="w-3.5 h-3.5"></i>
                </button>
            ` : ''}
            <span title="${escapeHtml(badgeMeta.tooltip)}" class="mv-status-pill ${badgeMeta.cls}">${escapeHtml(badgeMeta.label)}</span>
            ${readOnly ? `
                <span class="text-xs font-bold text-indigo-400 px-2 whitespace-nowrap">${escapeHtml(progressDisplay)}</span>
            ` : `
                <div class="flex items-center space-x-1 bg-slate-950 p-1 rounded border border-slate-800">
                    <button type="button" data-card-action="adjust-progress" data-item-id="${safeIdAttr}" data-delta="-1" class="p-1 text-slate-300" title="Decrease progress"><i data-lucide="minus" class="w-3 h-3"></i></button>
                    <button type="button" data-card-action="inline-progress" data-item-id="${safeIdAttr}" data-progress-id="${safeIdAttr}" data-progress-layout="list"
                            title="Click to type chapter / episode number directly"
                            class="mv-progress-editable text-xs font-bold text-indigo-400 px-2 whitespace-nowrap">${escapeHtml(progressDisplay)}</button>
                    <button type="button" data-card-action="adjust-progress" data-item-id="${safeIdAttr}" data-delta="1" class="p-1 bg-indigo-600 !text-white rounded" title="Increase progress"><i data-lucide="plus" class="w-3 h-3"></i></button>
                </div>
            `}
        </div>
    `;
    const imgEl = row.querySelector('img');
    if (imgEl) {
        imgEl.addEventListener('error', () => { imgEl.src = fallbackCover; }, { once: true });
    }
    return row;
}