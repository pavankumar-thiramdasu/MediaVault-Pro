// ============================================================================
// MediaVault Pro v7.1 — Dedicated Today View + Per-Title Cadence & Catch-Up Cost
// (static/js/today.js)
// ============================================================================
// - 100% CSP-safe (zero inline handlers; delegated data-today-* listeners only)
// - Offline-capable: reads directly from in-memory vault snapshot (`mediaItems`)
//   and caches, queuing +1 taps via existing `adjustProgress()`.
// - Sections: Continue, New Since Yesterday (Unread), Airing Today (Watching),
//   and Up Next (Sequels to Completed titles via AniList relations).
// ============================================================================

let isTodayViewActive = false;
let todayCategoryFilter = 'ALL';
let todayShowAllContinue = false;
let todayEventsBound = false;

const TODAY_WEEKDAYS = [
    'Sunday',
    'Monday',
    'Tuesday',
    'Wednesday',
    'Thursday',
    'Friday',
    'Saturday'
];

// ============================================================================
// PER-TITLE CADENCE & CATCH-UP COST CALCULATOR
// ============================================================================

function getSittingBatchSize(item) {
    const mtype = String((item && item.type) || 'anime').toLowerCase();
    const unit = String((item && item.progress_unit) || '').toLowerCase();
    if (unit === 'volumes') return 1;
    if (unit === 'pages') return 40;
    if (unit === 'minutes') return 60;
    if (unit === 'percent') return 25;
    if (mtype === 'manga' || mtype === 'novel') return 6;
    if (mtype === 'anime') return 3;
    if (mtype === 'tv') return 2;
    return 1;
}

function getMinutesPerUnit(item) {
    const mtype = String((item && item.type) || 'anime').toLowerCase();
    const unit = String((item && item.progress_unit) || '').toLowerCase();
    if (unit === 'minutes') return 1;
    if (unit === 'volumes') return 60;
    if (unit === 'pages') return 1.5;
    if (mtype === 'manga' || mtype === 'novel') return 4;
    if (mtype === 'movie') return 115;
    if (mtype === 'tv') return 45;
    return 24;
}

function formatDurationShort(totalMins) {
    const mins = Math.round(totalMins || 0);
    if (mins < 5) return '';
    if (mins < 60) return `~${mins}m`;
    const hrs = Math.floor(mins / 60);
    const rem = mins % 60;
    return rem >= 15 ? `~${hrs}h ${rem}m` : `~${hrs}h`;
}

function computeTitleCadenceAndCatchUp(item) {
    if (!item) {
        return { cadence: '', catchUp: '', behind: 0, sittings: 0, tone: 'neutral' };
    }

    const prog = Math.max(0, int(item.progress || 0));
    const tot = Math.max(0, int(item.total || 0));
    const unread = (typeof getItemUnreadCount === 'function') ? getItemUnreadCount(item) : 0;
    const onHiatus = (typeof isItemOnHiatus === 'function') ? isItemOnHiatus(item) : false;
    const relStatus = String(item.release_status || '').toUpperCase();

    // 1. Cadence badge (release schedule or personal pace)
    let cadence = '';
    if (onHiatus) {
        cadence = '⏸️ Hiatus';
    } else if (relStatus === 'RELEASING' || int(item.next_airing_at) > 0) {
        cadence = item.airing_day ? `Weekly (${item.airing_day.slice(0, 3)})` : 'Weekly';
    } else if (item.started_at && prog > 0) {
        const startMs = Date.parse(item.started_at);
        if (!Number.isNaN(startMs)) {
            const daysElapsed = Math.max(1, Math.round((Date.now() - startMs) / 86400000));
            const perDay = prog / daysElapsed;
            if (perDay >= 1.5) cadence = 'Binge pace';
            else if (perDay >= 0.14) cadence = 'Weekly pace';
            else cadence = 'Steady pace';
        }
    }

    // 2. Behind / Remaining count & sitting estimate
    let behind = 0;
    let isUnreadGap = false;
    if (unread > 0) {
        behind = unread;
        isUnreadGap = true;
    } else if (tot > 0 && prog < tot) {
        behind = tot - prog;
    }

    const batchSize = getSittingBatchSize(item);
    const sittings = behind > 0 ? Math.max(1, Math.ceil(behind / batchSize)) : 0;
    const estDuration = behind > 0 ? formatDurationShort(behind * getMinutesPerUnit(item)) : '';

    let catchUp = '';
    let tone = 'neutral';

    if (behind > 0) {
        const sittingText = sittings === 1 ? '~1 sitting' : `~${sittings} sittings`;
        const gapWord = isUnreadGap ? 'behind' : 'left';
        catchUp = `${behind} ${gapWord} (${sittingText}${estDuration ? ` · ${estDuration}` : ''})`;
        tone = isUnreadGap ? 'unread' : 'active';
    } else if (item.status === 'Caught Up' || relStatus === 'RELEASING') {
        catchUp = 'Caught up';
        tone = 'caughtup';
    } else if (tot > 0 && prog >= tot) {
        catchUp = 'Ready to complete';
        tone = 'caughtup';
    } else {
        catchUp = 'Ongoing';
        tone = 'neutral';
    }

    return { cadence, catchUp, behind, sittings, tone };
}

function getPrimarySiteJumpForItem(item) {
    if (!item || typeof parseItemLinks !== 'function') return null;
    const entries = parseItemLinks(item).filter((e) => !e.isWiki);
    if (entries.length === 0) return null;
    const first = entries[0];
    const target = (typeof resolveSiteJumpUrl === 'function')
        ? resolveSiteJumpUrl(item, first)
        : { href: first.url, isChapterJump: false, targetChapter: 0, tooltip: first.label };
    return {
        entry: first,
        href: target.href,
        isChapterJump: !!target.isChapterJump,
        targetChapter: int(target.targetChapter || 0),
        label: target.isChapterJump && target.targetChapter > 0
            ? `${first.label} Ch.${target.targetChapter}`
            : first.label,
        tooltip: target.tooltip || first.label
    };
}

// ============================================================================
// DATA COLLECTORS FOR TODAY SECTIONS
// ============================================================================

function matchesTodayFilterAndSearch(item) {
    if (!item) return false;
    if (todayCategoryFilter !== 'ALL') {
        if (todayCategoryFilter === 'screen') {
            if (!['movie', 'tv'].includes(item.type)) return false;
        } else if (item.type !== todayCategoryFilter) {
            return false;
        }
    }
    if (typeof searchQuery === 'string' && searchQuery) {
        const blob = `${item.title || ''} ${item.altTitles || ''} ${item.notes || ''} ${(item.genres || []).join(' ')}`.toLowerCase();
        if (!blob.includes(searchQuery)) return false;
    }
    return true;
}

function getTodayContinueItems() {
    if (!Array.isArray(mediaItems)) return [];
    const list = mediaItems.filter((it) => {
        if (!it || it.is_trashed || it.is_archived) return false;
        if (hideHiatusMode && isItemOnHiatus(it)) return false;
        if (!matchesTodayFilterAndSearch(it)) return false;

        const isActive = ['Watching', 'Reading'].includes(it.status);
        const isCaughtUpWithNew = it.status === 'Caught Up' && getItemUnreadCount(it) > 0;
        return isActive || isCaughtUpWithNew;
    });

    list.sort((a, b) => {
        const da = String(a.last_consumed_at || a.updated_at || '');
        const db = String(b.last_consumed_at || b.updated_at || '');
        if (db !== da) return db.localeCompare(da);
        const ua = getItemUnreadCount(a);
        const ub = getItemUnreadCount(b);
        if (ub !== ua) return ub - ua;
        return String(a.title || '').localeCompare(String(b.title || ''));
    });

    return list;
}

function getTodayUnreadItems() {
    const base = (typeof computeLocalUnreadItems === 'function')
        ? computeLocalUnreadItems()
        : (Array.isArray(globalUnreadItems) ? globalUnreadItems : []);

    return base.filter((u) => {
        const full = mediaItems.find((m) => String(m.id) === String(u.id)) || u;
        return matchesTodayFilterAndSearch(full);
    });
}

function formatAiringLocalTime(unixSec) {
    const ts = int(unixSec || 0);
    if (!ts) return '';
    try {
        return new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch (_) {
        return '';
    }
}

function getAiringTodayWatchingItems() {
    const now = new Date();
    const todayName = TODAY_WEEKDAYS[now.getDay()];
    const todayYmd = now.toISOString().slice(0, 10);
    const seen = new Set();
    const out = [];

    // 1. Check globalCalendarData[todayName] filtered strictly to Watching
    const calList = (typeof globalCalendarData !== 'undefined' && Array.isArray(globalCalendarData[todayName]))
        ? globalCalendarData[todayName]
        : [];
    calList.forEach((entry) => {
        const vaultItem = mediaItems.find((m) => String(m.id) === String(entry.id));
        const st = vaultItem ? vaultItem.status : entry.status;
        if (st !== 'Watching') return;
        if (vaultItem && (vaultItem.is_trashed || vaultItem.is_archived)) return;
        if (vaultItem && !matchesTodayFilterAndSearch(vaultItem)) return;
        seen.add(String(entry.id));
        out.push({
            id: entry.id,
            title: entry.title || (vaultItem && vaultItem.title) || 'Untitled',
            thumbnail: entry.thumbnail || (vaultItem && vaultItem.thumbnail) || '',
            nextEp: int(entry.nextEp || (vaultItem && vaultItem.next_airing_ep) || 0),
            airingAt: int((vaultItem && vaultItem.next_airing_at) || entry.airingAt || 0),
            progress: int((vaultItem && vaultItem.progress) || 0)
        });
    });

    // 2. Supplement from local vault snapshot (works offline too)
    mediaItems.forEach((it) => {
        if (!it || it.is_trashed || it.is_archived || it.type !== 'anime' || it.status !== 'Watching') return;
        if (seen.has(String(it.id))) return;
        if (!matchesTodayFilterAndSearch(it)) return;

        const nextAt = int(it.next_airing_at || 0);
        const sameWeekday = String(it.airing_day || '').toLowerCase() === todayName.toLowerCase();
        let sameDate = false;
        if (nextAt > 0) {
            try {
                sameDate = new Date(nextAt * 1000).toISOString().slice(0, 10) === todayYmd;
            } catch (_) {}
        }
        if (sameWeekday || sameDate) {
            seen.add(String(it.id));
            out.push({
                id: it.id,
                title: it.title || 'Untitled',
                thumbnail: it.thumbnail || '',
                nextEp: int(it.next_airing_ep || 0),
                airingAt: nextAt,
                progress: int(it.progress || 0)
            });
        }
    });

    out.sort((a, b) => (a.airingAt || 9999999999) - (b.airingAt || 9999999999) || a.title.localeCompare(b.title));
    return out;
}

function getUpNextSequelItems() {
    const ownedAni = new Set();
    const ownedMal = new Set();
    const ownedTitles = new Set();

    mediaItems.filter((i) => i && !i.is_trashed).forEach((i) => {
        if (i.anilistId) ownedAni.add(int(i.anilistId));
        if (i.malId) ownedMal.add(int(i.malId));
        if (i.title) ownedTitles.add(String(i.title).toLowerCase().replace(/[^a-z0-9]+/g, ''));
    });

    const seenKeys = new Set();
    const out = [];

    const tryPush = (entry) => {
        if (!entry || !entry.title) return;
        const normT = String(entry.title).toLowerCase().replace(/[^a-z0-9]+/g, '');
        if ((entry.anilistId && ownedAni.has(int(entry.anilistId))) ||
            (entry.malId && ownedMal.has(int(entry.malId))) ||
            (normT && ownedTitles.has(normT))) {
            return;
        }
        const dedupeKey = entry.anilistId
            ? `al:${entry.anilistId}`
            : (entry.malId ? `mal:${entry.malId}` : `t:${normT}`);
        if (seenKeys.has(dedupeKey)) return;
        seenKeys.add(dedupeKey);

        if (typeof searchQuery === 'string' && searchQuery) {
            const blob = `${entry.title} ${entry.parentTitle || ''} ${entry.message || ''}`.toLowerCase();
            if (!blob.includes(searchQuery)) return;
        }
        out.push(entry);
    };

    // 1. From /api/calendar release alerts
    if (typeof globalReleaseAlerts !== 'undefined' && Array.isArray(globalReleaseAlerts)) {
        globalReleaseAlerts.forEach((n) => {
            if (n.kind === 'sequel' && n.canAdd && !n.inList) {
                tryPush({
                    anilistId: int(n.anilistId) || null,
                    malId: int(n.malId) || null,
                    title: n.title || '',
                    parentTitle: '',
                    type: n.type || 'anime',
                    message: n.message || 'Upcoming / airing sequel',
                    reminderKey: n.reminderKey || '',
                    thumbnail: n.thumbnail || ''
                });
            }
        });
    }

    // 2. Directly from Completed titles' stored sequel_alert JSON (offline-ready)
    mediaItems.forEach((it) => {
        if (!it || it.is_trashed || it.status !== 'Completed' || !it.sequel_alert) return;
        try {
            const parsed = typeof it.sequel_alert === 'string'
                ? JSON.parse(it.sequel_alert)
                : it.sequel_alert;
            if (!parsed || parsed.alreadyInList || !parsed.title) return;
            const seasonPart = [parsed.season, parsed.seasonYear].filter(Boolean).join(' ');
            const statusLbl = parsed.status === 'RELEASING' ? 'Airing Now' : 'Upcoming';
            tryPush({
                anilistId: int(parsed.anilistId) || null,
                malId: int(parsed.malId) || null,
                title: parsed.title,
                parentTitle: it.title || '',
                type: it.type || 'anime',
                message: seasonPart ? `${statusLbl} · ${seasonPart}` : statusLbl,
                reminderKey: '',
                thumbnail: it.thumbnail || ''
            });
        } catch (_) {}
    });

    return out;
}

// ============================================================================
// TODAY VIEW RENDERER & LIVE SYNC
// ============================================================================

function openTodayView() {
    isTodayViewActive = true;
    if (typeof hideSiteLinksPopover === 'function') hideSiteLinksPopover();
    if (typeof closeMoreMenu === 'function') closeMoreMenu();

    // Hide library-only filter/status chrome while on Today
    const statusBar = document.getElementById('library-status-bar');
    if (statusBar) statusBar.classList.add('hidden');
    const filtersPanel = document.getElementById('filters-panel');
    if (filtersPanel) filtersPanel.classList.add('hidden');
    if (typeof isFiltersPanelOpen !== 'undefined') isFiltersPanelOpen = false;
    const filtersBtn = document.getElementById('filters-toggle-btn');
    if (filtersBtn) filtersBtn.setAttribute('aria-expanded', 'false');

    if (typeof isBulkSelectMode !== 'undefined' && isBulkSelectMode) {
        isBulkSelectMode = false;
        selectedBulkIds.clear();
        if (typeof updateBulkActionBar === 'function') updateBulkActionBar();
    }

    // Highlight Today in sidebar and deactivate library type buttons
    const alignClasses = isSidebarExpanded ? 'justify-start px-3' : 'justify-center md:justify-center px-2.5';
    ALL_LIBRARY_TYPES.forEach((t) => {
        const btn = document.getElementById(`tab-btn-${t}`);
        if (btn) {
            btn.className = `type-nav-btn w-full flex items-center ${alignClasses} gap-3 py-2.5 rounded-xl text-xs font-medium text-slate-400 hover:bg-slate-800 hover:text-white transition-all relative group`;
        }
    });
    const todayBtn = document.getElementById('nav-btn-today');
    if (todayBtn) {
        todayBtn.className = `sidebar-btn w-full flex items-center ${alignClasses} gap-3 p-2.5 bg-emerald-600 !text-white shadow-md rounded-xl text-xs font-semibold transition-all relative group`;
    }

    renderTodayView();
    if (typeof triggerTabCrossFade === 'function') triggerTabCrossFade();
}

function renderTodayView() {
    const container = document.getElementById('content-container');
    if (!container) return;

    const readOnly = (typeof isReadOnlyVault === 'function') ? isReadOnlyVault() : false;
    const fallbackCover = 'https://placehold.co/80x120/1e293b/94a3b8?text=MV';
    const todayLabel = new Date().toLocaleDateString(undefined, {
        weekday: 'long',
        month: 'short',
        day: 'numeric'
    });

    const continueAll = getTodayContinueItems();
    const visibleContinue = todayShowAllContinue ? continueAll : continueAll.slice(0, 10);
    const unreadList = getTodayUnreadItems();
    const airingList = getAiringTodayWatchingItems();
    const upNextList = getUpNextSequelItems();

    const scopeTabs = [
        { key: 'ALL', label: 'All' },
        { key: 'manga', label: 'Manga & Manhwa' },
        { key: 'anime', label: 'Anime' },
        { key: 'novel', label: 'Novels' },
        { key: 'screen', label: 'Movies & TV' }
    ];

    const continueRowsHtml = visibleContinue.length === 0
        ? `<p class="text-xs text-slate-500 italic py-6 text-center">No active Watching or Reading titles match right now. Pick a title from your library to get started!</p>`
        : visibleContinue.map((item) => {
            const safeId = escapeHtml(item.id);
            const safeThumb = escapeHtml(sanitizeExternalUrl(item.thumbnail, fallbackCover));
            const progText = (typeof formatCardProgressText === 'function')
                ? formatCardProgressText(item, true)
                : String(item.progress || 0);
            const meta = computeTitleCadenceAndCatchUp(item);
            const primarySite = getPrimarySiteJumpForItem(item);
            const unreadCnt = getItemUnreadCount(item);

            const toneCls = meta.tone === 'unread'
                ? 'text-cyan-300 font-semibold'
                : (meta.tone === 'caughtup' ? 'text-emerald-400 font-semibold' : 'text-slate-400');

            return `
                <div class="mv-today-row" data-today-row-id="${safeId}">
                    <div class="flex items-center gap-3 min-w-0 flex-1 cursor-pointer" data-today-action="open-detail" data-item-id="${safeId}">
                        <img src="${safeThumb}" data-today-thumb="1" loading="lazy" alt="" class="mv-today-thumb">
                        <div class="min-w-0 flex-1 space-y-0.5">
                            <div class="flex items-center gap-1.5 flex-wrap">
                                <h3 class="text-xs sm:text-sm font-bold text-slate-100 truncate">${escapeHtml(item.title)}</h3>
                                <span class="px-1.5 py-0.2 rounded text-[9px] font-bold uppercase bg-slate-800 text-indigo-300">${escapeHtml(item.type)}</span>
                                <span data-today-unread-id="${safeId}" class="mv-unread-pill ${unreadCnt > 0 ? '' : 'hidden'}">+${unreadCnt} New</span>
                            </div>
                            <p class="text-[11px] sm:text-xs text-slate-400 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                                <span data-today-prog-id="${safeId}" class="font-bold text-indigo-300">${escapeHtml(progText)}</span>
                                ${meta.cadence ? `<span>·</span><span class="text-slate-300">${escapeHtml(meta.cadence)}</span>` : ''}
                                <span>·</span>
                                <span data-today-cadence-id="${safeId}" class="${toneCls}">${escapeHtml(meta.catchUp)}</span>
                            </p>
                        </div>
                    </div>
                    <div class="flex items-center gap-1.5 shrink-0 flex-wrap justify-end">
                        ${!readOnly ? `
                            <button type="button" data-today-action="increment" data-item-id="${safeId}"
                                    title="Increment progress by +1"
                                    class="px-2.5 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-xs font-bold shadow transition-all">
                                +1
                            </button>
                        ` : ''}
                        ${primarySite ? `
                            <a href="${escapeHtml(primarySite.href)}" target="_blank" rel="noopener noreferrer"
                               data-today-site-id="${safeId}"
                               title="${escapeHtml(primarySite.tooltip)}"
                               class="px-2.5 py-1.5 bg-slate-800 hover:bg-slate-700 text-cyan-300 border border-slate-700 rounded-lg text-xs font-semibold flex items-center gap-1 transition-all whitespace-nowrap">
                                <span>${escapeHtml(primarySite.label)}</span>
                                <span>↗</span>
                            </a>
                        ` : `
                            <button type="button" data-today-action="open-detail" data-item-id="${safeId}"
                                    class="px-2.5 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 rounded-lg text-xs font-semibold transition-all">
                                Open
                            </button>
                        `}
                    </div>
                </div>
            `;
        }).join('');

    const unreadRowsHtml = unreadList.length === 0
        ? `<p class="text-xs text-slate-500 italic py-4 text-center">All caught up! Click <b>Check Releases</b> to scan for new chapters.</p>`
        : unreadList.slice(0, 8).map((u) => {
            const safeId = escapeHtml(u.id);
            const unit = (u.type === 'manga' || u.type === 'novel') ? 'Ch.' : 'Ep.';
            const fullItem = mediaItems.find((m) => String(m.id) === String(u.id)) || u;
            const primarySite = getPrimarySiteJumpForItem(fullItem);
            return `
                <div class="mv-today-mini-row">
                    <div class="min-w-0 flex-1 cursor-pointer" data-today-action="open-detail" data-item-id="${safeId}">
                        <div class="flex items-center gap-1.5">
                            <span class="text-xs font-bold text-slate-100 truncate">${escapeHtml(u.title)}</span>
                            <span class="mv-unread-pill shrink-0">+${int(u.unread_count)}</span>
                        </div>
                        <p class="text-[11px] text-slate-400">${unit} ${int(u.progress)} → <span class="text-cyan-300 font-semibold">${unit} ${int(u.latest_released)}</span></p>
                    </div>
                    <div class="flex items-center gap-1 shrink-0">
                        ${!readOnly ? `<button type="button" data-today-action="increment" data-item-id="${safeId}" class="px-2 py-1 bg-indigo-600 hover:bg-indigo-500 !text-white rounded text-[11px] font-bold">+1</button>` : ''}
                        ${primarySite ? `<a href="${escapeHtml(primarySite.href)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(primarySite.tooltip)}" class="px-2 py-1 bg-slate-800 hover:bg-slate-700 text-cyan-300 rounded text-[11px] font-semibold">↗</a>` : ''}
                    </div>
                </div>
            `;
        }).join('');

    const airingRowsHtml = airingList.length === 0
        ? `<p class="text-xs text-slate-500 italic py-4 text-center">No Watching anime scheduled to air today.</p>`
        : airingList.map((a) => {
            const timeStr = formatAiringLocalTime(a.airingAt);
            return `
                <div class="mv-today-mini-row cursor-pointer" data-today-action="open-detail" data-item-id="${escapeHtml(a.id)}">
                    <div class="min-w-0 flex-1">
                        <p class="text-xs font-bold text-slate-100 truncate">${escapeHtml(a.title)}</p>
                        <p class="text-[11px] text-slate-400">
                            ${a.nextEp > 0 ? `Ep ${a.nextEp}` : 'Airing today'}${timeStr ? ` · <span class="text-amber-300 font-semibold">${escapeHtml(timeStr)}</span>` : ''}
                        </p>
                    </div>
                    <span class="px-2 py-0.5 rounded bg-indigo-600/20 text-indigo-300 border border-indigo-500/35 text-[10px] font-semibold shrink-0">Watching</span>
                </div>
            `;
        }).join('');

    const upNextRowsHtml = upNextList.length === 0
        ? `<p class="text-xs text-slate-500 italic py-4 text-center">No unadded sequels detected for your Completed titles right now.</p>`
        : upNextList.slice(0, 6).map((s) => `
            <div class="mv-today-mini-row">
                <div class="min-w-0 flex-1">
                    <p class="text-xs font-bold text-slate-100 truncate">
                        ${s.parentTitle ? `<span class="text-slate-400 font-normal">Finished ${escapeHtml(s.parentTitle)} → </span>` : ''}
                        ${escapeHtml(s.title)}
                    </p>
                    <p class="text-[11px] text-purple-300/90 truncate">${escapeHtml(s.message || 'Sequel available')}</p>
                </div>
                ${!readOnly ? `
                    <button type="button" data-today-action="add-sequel"
                            data-anilist-id="${s.anilistId || ''}"
                            data-mal-id="${s.malId || ''}"
                            data-title="${escapeHtml(s.title)}"
                            data-media-type="${escapeHtml(s.type || 'anime')}"
                            data-reminder-key="${escapeHtml(s.reminderKey || '')}"
                            class="px-2.5 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-[11px] font-semibold shrink-0 shadow">
                        + Add to Plan
                    </button>
                ` : ''}
            </div>
        `).join('');

    container.innerHTML = `
        <div class="space-y-5">
            <!-- Today Header -->
            <div class="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-slate-800">
                <div>
                    <div class="flex items-center gap-2">
                        <h2 class="text-lg sm:text-xl font-bold text-white tracking-tight">Today</h2>
                        <span class="px-2 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-[11px] font-semibold text-slate-400">${escapeHtml(todayLabel)}</span>
                    </div>
                    <p class="text-xs text-slate-400 mt-0.5">
                        ${continueAll.length} active · ${unreadList.length} unread · ${airingList.length} airing today
                    </p>
                </div>
                <div class="flex flex-wrap items-center gap-2">
                    <div class="flex items-center gap-1 bg-slate-900 p-1 rounded-xl border border-slate-800 overflow-x-auto">
                        ${scopeTabs.map((t) => {
                            const active = todayCategoryFilter === t.key;
                            const cls = active
                                ? 'bg-indigo-600 !text-white font-bold shadow'
                                : 'text-slate-400 hover:text-white';
                            return `<button type="button" data-today-scope="${escapeHtml(t.key)}" class="px-2.5 py-1 rounded-lg text-[11px] whitespace-nowrap transition-all ${cls}">${escapeHtml(t.label)}</button>`;
                        }).join('')}
                    </div>
                    ${!readOnly ? `
                        <button type="button" data-today-action="check-releases" class="px-3 py-1.5 bg-cyan-600 hover:bg-cyan-500 !text-white rounded-xl text-xs font-semibold shadow flex items-center gap-1.5">
                            <i data-lucide="refresh-cw" class="w-3.5 h-3.5"></i>
                            <span>Check Releases</span>
                        </button>
                    ` : ''}
                </div>
            </div>

            <!-- Section 1: CONTINUE -->
            <section class="mv-today-card">
                <div class="mv-today-card-header">
                    <div class="flex items-center gap-2">
                        <i data-lucide="play-circle" class="w-4 h-4 text-indigo-400"></i>
                        <h3 class="text-xs font-bold uppercase tracking-wider text-slate-200">Continue</h3>
                        <span class="px-2 py-0.2 rounded-full bg-slate-800 text-[10px] font-bold text-slate-400">${continueAll.length}</span>
                    </div>
                    <span class="text-[11px] text-slate-500 hidden sm:inline">Sorted by last active · Cadence &amp; catch-up estimates</span>
                </div>
                <div class="divide-y divide-slate-800/80">
                    ${continueRowsHtml}
                </div>
                ${continueAll.length > 10 ? `
                    <div class="pt-2.5 mt-2 border-t border-slate-800/80 text-center">
                        <button type="button" data-today-action="toggle-show-all" class="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-indigo-300 rounded-lg text-xs font-semibold">
                            ${todayShowAllContinue ? 'Show Top 10' : `Show All ${continueAll.length} Active Titles`}
                        </button>
                    </div>
                ` : ''}
            </section>

            <!-- Section 2: NEW SINCE YESTERDAY (Unread) + AIRING TODAY (Watching only) -->
            <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
                <section class="mv-today-card">
                    <div class="mv-today-card-header">
                        <div class="flex items-center gap-2">
                            <i data-lucide="sparkles" class="w-4 h-4 text-cyan-400"></i>
                            <h3 class="text-xs font-bold uppercase tracking-wider text-cyan-300">New Since Yesterday</h3>
                            <span class="px-2 py-0.2 rounded-full bg-cyan-500/20 text-[10px] font-bold text-cyan-300">${unreadList.length}</span>
                        </div>
                        <button type="button" data-today-action="open-unread-modal" class="text-[11px] text-cyan-300 hover:underline font-semibold">
                            Open Unread Panel ↗
                        </button>
                    </div>
                    <div class="space-y-2">
                        ${unreadRowsHtml}
                    </div>
                </section>

                <section class="mv-today-card">
                    <div class="mv-today-card-header">
                        <div class="flex items-center gap-2">
                            <i data-lucide="tv" class="w-4 h-4 text-amber-400"></i>
                            <h3 class="text-xs font-bold uppercase tracking-wider text-amber-300">Airing Today</h3>
                            <span class="px-2 py-0.2 rounded-full bg-amber-500/20 text-[10px] font-bold text-amber-300">${airingList.length}</span>
                        </div>
                        <button type="button" data-today-action="open-calendar" class="text-[11px] text-indigo-300 hover:underline font-semibold">
                            Open Full Calendar ↗
                        </button>
                    </div>
                    <div class="space-y-2">
                        ${airingRowsHtml}
                    </div>
                </section>
            </div>

            <!-- Section 3: UP NEXT (Sequels to Completed Titles) -->
            <section class="mv-today-card">
                <div class="mv-today-card-header">
                    <div class="flex items-center gap-2">
                        <i data-lucide="fast-forward" class="w-4 h-4 text-purple-400"></i>
                        <h3 class="text-xs font-bold uppercase tracking-wider text-purple-300">Up Next (Sequels to Completed Titles)</h3>
                        <span class="px-2 py-0.2 rounded-full bg-purple-500/20 text-[10px] font-bold text-purple-300">${upNextList.length}</span>
                    </div>
                </div>
                <div class="space-y-2">
                    ${upNextRowsHtml}
                </div>
            </section>
        </div>
    `;

    container.querySelectorAll('img[data-today-thumb]').forEach((img) => {
        img.addEventListener('error', () => { img.src = fallbackCover; }, { once: true });
    });
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function syncTodayProgressForItem(item) {
    if (!isTodayViewActive || !item) return;
    const idStr = String(item.id);
    const meta = computeTitleCadenceAndCatchUp(item);
    const progText = (typeof formatCardProgressText === 'function')
        ? formatCardProgressText(item, true)
        : String(item.progress || 0);
    const unreadCnt = getItemUnreadCount(item);
    const primarySite = getPrimarySiteJumpForItem(item);

    document.querySelectorAll('[data-today-prog-id]').forEach((el) => {
        if (el.getAttribute('data-today-prog-id') === idStr) {
            el.textContent = progText;
        }
    });
    document.querySelectorAll('[data-today-cadence-id]').forEach((el) => {
        if (el.getAttribute('data-today-cadence-id') === idStr) {
            el.textContent = meta.catchUp;
        }
    });
    document.querySelectorAll('[data-today-unread-id]').forEach((el) => {
        if (el.getAttribute('data-today-unread-id') === idStr) {
            if (unreadCnt > 0) {
                el.textContent = `+${unreadCnt} New`;
                el.classList.remove('hidden');
            } else {
                el.classList.add('hidden');
            }
        }
    });
    if (primarySite) {
        document.querySelectorAll('[data-today-site-id]').forEach((linkEl) => {
            if (linkEl.getAttribute('data-today-site-id') === idStr) {
                linkEl.setAttribute('href', primarySite.href);
                linkEl.setAttribute('title', primarySite.tooltip);
                const firstSpan = linkEl.querySelector('span');
                if (firstSpan) firstSpan.textContent = primarySite.label;
            }
        });
    }
}

// ============================================================================
// DELEGATED EVENT ROUTER FOR TODAY VIEW
// ============================================================================

function bindTodayViewEvents() {
    if (todayEventsBound) return;
    todayEventsBound = true;

    document.addEventListener('click', (e) => {
        const scopeBtn = e.target.closest('[data-today-scope]');
        if (scopeBtn) {
            const scope = scopeBtn.getAttribute('data-today-scope');
            if (scope) {
                todayCategoryFilter = scope;
                todayShowAllContinue = false;
                renderTodayView();
            }
            return;
        }

        const actionEl = e.target.closest('[data-today-action]');
        if (!actionEl) return;
        const action = actionEl.getAttribute('data-today-action');

        switch (action) {
            case 'open-detail': {
                const itemId = actionEl.getAttribute('data-item-id');
                if (itemId && typeof openDetailModal === 'function') openDetailModal(itemId);
                break;
            }
            case 'increment': {
                e.stopPropagation();
                const itemId = actionEl.getAttribute('data-item-id');
                if (itemId && typeof adjustProgress === 'function') {
                    adjustProgress(itemId, 1);
                }
                break;
            }
            case 'check-releases':
                if (typeof triggerReleaseCheck === 'function') triggerReleaseCheck(false);
                break;
            case 'open-unread-modal':
                if (typeof openNotificationsModalView === 'function') openNotificationsModalView('unread');
                break;
            case 'open-calendar':
                if (typeof openCalendarModal === 'function') openCalendarModal();
                break;
            case 'toggle-show-all':
                todayShowAllContinue = !todayShowAllContinue;
                renderTodayView();
                break;
            case 'add-sequel': {
                const aniId = parseInt(actionEl.getAttribute('data-anilist-id'), 10) || null;
                const malId = parseInt(actionEl.getAttribute('data-mal-id'), 10) || null;
                const title = actionEl.getAttribute('data-title') || '';
                const mtype = actionEl.getAttribute('data-media-type') || 'anime';
                const remKey = actionEl.getAttribute('data-reminder-key') || '';
                if (title && typeof importSequelFromNotification === 'function') {
                    importSequelFromNotification(aniId, malId, title, mtype, remKey);
                }
                break;
            }
            default:
                break;
        }
    });
}

bindTodayViewEvents();