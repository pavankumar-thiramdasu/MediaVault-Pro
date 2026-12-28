// ============================================================================
// MediaVault Pro v7.0 — Library Rendering, Top-Right Status & Unread Badges,
// Hiatus Filters, Website Filter, 3D Hover Cards & Declarative Events
// (static/js/media.js)
// ============================================================================

const progressBaselineMap = {};
let currentSiteFilter = 'ALL';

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
    renderApp();
}

function toggleHideHiatusMode() {
    hideHiatusMode = !hideHiatusMode;
    const btn = document.getElementById('hide-hiatus-btn');
    if (btn) {
        btn.className = hideHiatusMode
            ? 'px-2.5 py-2 bg-amber-600 !text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow'
            : 'px-2.5 py-2 bg-slate-950 hover:bg-slate-800 border border-slate-800 rounded-xl text-slate-300 text-xs font-semibold flex items-center gap-1.5';
    }
    renderApp();
    showToast(hideHiatusMode ? '⏸️ Hiding Hiatus titles from view' : 'Showing Hiatus titles again', 'info');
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

    if (typeof refreshCardSiteLinksForItem === 'function') {
        refreshCardSiteLinksForItem(item);
    }
    if (typeof refreshUnreadFromVault === 'function') {
        refreshUnreadFromVault();
    }
}

// --- WEEKLY RELEASE CALENDAR MODAL ---
function openCalendarModal() {
    const box = document.getElementById('calendar-days-container');
    const modal = document.getElementById('calendar-modal');
    if (modal) modal.classList.remove('hidden');
    if (!box) return;

    const days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Upcoming / TBA"];
    box.innerHTML = days.map(d => {
        const list = (typeof globalCalendarData !== 'undefined' && globalCalendarData[d]) ? globalCalendarData[d] : [];
        return `
            <div class="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-3">
                <div class="flex items-center justify-between border-b border-slate-800 pb-2">
                    <h4 class="text-xs font-bold uppercase tracking-wider text-indigo-400">${escapeHtml(d)}</h4>
                    <span class="px-2 py-0.5 text-[10px] bg-slate-900 text-slate-400 rounded-full">${list.length}</span>
                </div>
                <div class="space-y-2">
                    ${list.length === 0 ? `<p class="text-[11px] text-slate-500 italic">No releases scheduled</p>` : list.map(i => {
                        const safeCalThumb = escapeHtml(sanitizeExternalUrl(i.thumbnail, 'https://placehold.co/100x150'));
                        return `
                        <div data-calendar-item-id="${escapeHtml(i.id)}" onclick="closeCalendarModal(); openDetailModal('${escapeJsString(i.id)}')" class="bg-slate-900 hover:border-indigo-500 border border-slate-800 p-2.5 rounded-lg flex items-center gap-2.5 cursor-pointer transition-all">
                            <img src="${safeCalThumb}" class="w-9 h-12 object-cover rounded shrink-0">
                            <div class="min-w-0 flex-1">
                                <p class="text-xs font-bold text-white truncate">${escapeHtml(i.title)}</p>
                                <p class="text-[10px] text-slate-400">Ep ${i.nextEp} • ${escapeHtml(i.status)}</p>
                            </div>
                        </div>
                    `}).join('')}
                </div>
            </div>
        `;
    }).join('');
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function closeCalendarModal() {
    closeModalById('calendar-modal');
}

// --- PICK FOR ME / SPIN THE WHEEL ---
function spinTheWheel() {
    const eligible = mediaItems.filter(i =>
        i.type === currentType &&
        !i.is_archived &&
        !i.is_trashed &&
        !(hideHiatusMode && isItemOnHiatus(i)) &&
        ['Plan to Watch', 'Plan to Read', 'Watching', 'Reading', 'To Review'].includes(i.status)
    );
    if (eligible.length === 0) {
        showToast('No unwatched/unread items found in this category!', 'error');
        return;
    }
    const pick = eligible[Math.floor(Math.random() * eligible.length)];
    openDetailModal(pick.id);
    showToast(`🎲 Picked for you: "${pick.title}"!`, 'success');
}

// --- CAPTURE INBOX ("TO REVIEW") QUICK ADD ---
async function quickCaptureToInbox() {
    if (isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to add new titles.', 'info');
        return;
    }
    const rawTitle = prompt('📥 Quick Capture to Inbox ("To Review"):\nEnter Title to save for later:');
    if (!rawTitle || !rawTitle.trim()) return;
    const rawNote = prompt('Optional: Where did this recommendation come from? (e.g. Friend, YouTube, URL, Note):') || '';
    const item = {
        id: `inbox-${Date.now()}`,
        type: currentType,
        title: rawTitle.trim(),
        status: 'To Review',
        progress: 0,
        total: 0,
        score: 0,
        notes: rawNote.trim(),
        source_credit: rawNote.trim(),
        is_shared: false
    };
    await saveItemToDB(item);
    await loadItems();
    renderStatusTabs();
    renderSiteFilterDropdown();
    renderApp();
    showToast(`📥 Captured "${item.title}" to your "To Review" Inbox!`, 'success');
}

// --- LIBRARY CONSISTENCY CHECKER ---
async function runVaultDeduplication() {
    if (isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to run Consistency & Repair.', 'info');
        return;
    }
    try {
        const res = await apiFetch('/api/vault/consistency', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ auto_repair: true })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            renderApp();
            if (typeof fetchCalendarAndNotifications === 'function') await fetchCalendarAndNotifications();
            const msg = `Consistency Check: ${data.merged_duplicates || 0} duplicates merged, ${data.repaired_types || 0} types fixed, ${data.fixed_progress || 0} progress fixed.`;
            showToast(msg, 'success', data.snapshot_id || null);
        }
    } catch (e) {
        showToast('Consistency check failed', 'error');
    }
}

// --- ATOMIC MULTI-SELECT BULK EDIT MODE ---
function toggleBulkSelectMode() {
    if (isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to use Bulk Edit.', 'info');
        return;
    }
    isBulkSelectMode = !isBulkSelectMode;
    selectedBulkIds.clear();
    updateBulkActionBar();
    renderApp();
}

function toggleBulkItemSelection(id) {
    if (selectedBulkIds.has(id)) selectedBulkIds.delete(id);
    else selectedBulkIds.add(id);
    updateBulkActionBar();
    renderApp();
}

function selectAllFilteredForBulk() {
    getFilteredAndSortedItems().forEach(i => selectedBulkIds.add(i.id));
    updateBulkActionBar();
    renderApp();
}

function updateBulkActionBar() {
    const bar = document.getElementById('bulk-action-bar');
    const cnt = document.getElementById('bulk-selected-count');
    const toggleBtn = document.getElementById('bulk-mode-toggle-btn');
    if (toggleBtn) {
        toggleBtn.className = isBulkSelectMode
            ? 'px-2.5 py-2 bg-amber-600 !text-white rounded-xl text-xs font-bold flex items-center gap-1.5 shadow'
            : 'px-2.5 py-2 bg-slate-950 hover:bg-slate-800 border border-slate-800 rounded-xl text-slate-300 text-xs font-semibold flex items-center gap-1.5';
    }
    if (!bar) return;
    if (isBulkSelectMode) {
        bar.classList.remove('hidden');
        if (cnt) cnt.innerText = `${selectedBulkIds.size} selected`;
    } else {
        bar.classList.add('hidden');
    }
}

async function executeBulkAction(updatesObj, label = 'Bulk update') {
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to apply bulk changes.', 'info');
        return;
    }
    if (selectedBulkIds.size === 0) {
        showToast('Select at least 1 card first!', 'error');
        return;
    }
    const ids = Array.from(selectedBulkIds);
    try {
        const res = await apiFetch('/api/items/bulk', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ item_ids: ids, updates: updatesObj })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            selectedBulkIds.clear();
            isBulkSelectMode = false;
            updateBulkActionBar();
            await loadItems();
            renderApp();
            showToast(`${label} applied to ${data.updated_count} item(s)!`, 'success', data.snapshot_id || null);
        }
    } catch (e) {
        showToast('Bulk update failed', 'error');
    }
}

// --- 5-CATEGORY LIBRARY SWITCHER, STATUS TABS & FILTERS ---
function switchType(type) {
    currentType = type;
    currentStatusFilter = 'ALL';
    currentTagFilter = 'ALL';
    currentSiteFilter = 'ALL';
    selectedGenres.clear();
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
    renderStatusTabs();
    renderSiteFilterDropdown();
    renderTagFilterPills();
    renderGenreFilterBar();
    renderApp();
}

function renderStatusTabs() {
    const container = document.getElementById('status-tabs-container');
    if (!container) return;
    const typeItems = mediaItems.filter(i => i.type === currentType);
    const archivedCnt = typeItems.filter(i => i.is_archived && !i.is_trashed).length;
    const trashedCnt = typeItems.filter(i => i.is_trashed).length;
    const inboxCnt = typeItems.filter(i => !i.is_archived && !i.is_trashed && i.status === 'To Review').length;

    const statuses = ['ALL', ...getStatusesForType(currentType)];
    let html = statuses.map(s => {
        const isActive = currentStatusFilter === s;
        const activeClass = isActive
            ? 'bg-indigo-600 !text-white font-bold shadow'
            : 'bg-slate-900 text-slate-400 hover:text-white border border-slate-800';
        const label = s === 'ALL' ? 'All Active' : (s === 'To Review' ? `📥 Inbox (${inboxCnt})` : s);
        return `<button type="button" data-status-filter="${escapeHtml(s)}" onclick="setStatusFilter('${escapeJsString(s)}')" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap ${activeClass}">${escapeHtml(label)}</button>`;
    }).join('');

    if (archivedCnt > 0 || currentStatusFilter === '__ARCHIVED__') {
        const isArch = currentStatusFilter === '__ARCHIVED__';
        html += `<button type="button" data-status-filter="__ARCHIVED__" onclick="setStatusFilter('__ARCHIVED__')" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap ${isArch ? 'bg-amber-600 !text-white font-bold shadow' : 'bg-slate-900 text-amber-400/80 border border-slate-800 hover:text-amber-300'}">💤 Snoozed (${archivedCnt})</button>`;
    }
    if (trashedCnt > 0 || currentStatusFilter === '__TRASH__') {
        const isTr = currentStatusFilter === '__TRASH__';
        html += `<button type="button" data-status-filter="__TRASH__" onclick="setStatusFilter('__TRASH__')" class="px-3 py-1.5 rounded-xl text-xs whitespace-nowrap ${isTr ? 'bg-rose-600 !text-white font-bold shadow' : 'bg-slate-900 text-rose-400/80 border border-slate-800 hover:text-rose-300'}">🗑️ Trash (${trashedCnt})</button>`;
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
        let cls = 'bg-slate-900 text-slate-400 border border-slate-800 hover:text-white';
        if (isActive) {
            if (pill.key === '⏸️ Hiatus') cls = 'bg-amber-500 !text-slate-950 font-bold shadow';
            else if (pill.key === '🆕 Unread / New Chapters') cls = 'bg-cyan-500 !text-slate-950 font-bold shadow';
            else cls = 'bg-purple-600 !text-white font-bold shadow';
        }
        return `<button type="button" data-tag-filter="${escapeHtml(pill.key)}" onclick="setTagFilter('${escapeJsString(pill.key)}')" class="px-2.5 py-1 rounded-lg text-[11px] whitespace-nowrap transition-all ${cls}">${escapeHtml(pill.label)}</button>`;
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
            summaryEl.innerText = 'All Genres (Click multiple genres below to filter)';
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
            <button type="button" data-genre-filter="${escapeHtml(g)}" onclick="toggleGenreSelection('${escapeJsString(g)}')" class="px-2.5 py-1 rounded-lg text-[11px] whitespace-nowrap flex items-center gap-1 transition-all ${cls}">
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
    renderApp();
}

function clearGenreFilters() {
    selectedGenres.clear();
    renderGenreFilterBar();
    renderApp();
}

function toggleGenreMatchMode() {
    genreMatchMode = genreMatchMode === 'ALL' ? 'ANY' : 'ALL';
    renderGenreFilterBar();
    renderApp();
}

function setStatusFilter(s) { currentStatusFilter = s; renderStatusTabs(); renderApp(); }
function setTagFilter(t) { currentTagFilter = t; renderTagFilterPills(); renderApp(); }
function changeGroupBy(val) { currentGroupBy = val; renderApp(); }
function changeSortBy(val) { currentSortBy = val; renderApp(); }
function setViewMode(mode) { currentViewMode = mode; renderApp(); }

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
    renderGenreFilterBar();
    renderTagFilterPills();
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
        } else {
            if (i.is_trashed || i.is_archived) return false;
            if (currentStatusFilter !== 'ALL' && i.status !== currentStatusFilter) return false;
        }

        if (hideHiatusMode && currentTagFilter !== '⏸️ Hiatus' && isItemOnHiatus(i)) {
            return false;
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

function renderApp() {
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
    const safeIdJs = escapeJsString(item.id);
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
    card.onclick = (e) => {
        if (isBulkSelectMode) {
            toggleBulkItemSelection(item.id);
            return;
        }
        if (!e.target.closest('.no-click') && !e.target.closest('[data-spoiler-toggle]')) {
            openDetailModal(item.id);
        }
    };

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
                    <button type="button" onclick="toggleItemShare('${safeIdJs}')" title="${isShared ? 'Shared' : 'Private'}"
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
                    <button type="button" onclick="restoreItemFromTrash('${safeIdJs}')" class="px-2 py-0.5 bg-emerald-600 !text-white rounded text-[10px] font-semibold">Restore</button>
                    <button type="button" onclick="permanentlyDeleteItem('${safeIdJs}')" class="px-2 py-0.5 bg-red-600 !text-white rounded text-[10px] font-semibold">Delete</button>
                ` : (readOnly ? `
                    <span class="text-[10px] sm:text-xs font-bold text-indigo-400 whitespace-nowrap">${escapeHtml(formatCardProgressText(item, true))}</span>
                    <button type="button" onclick="copyByIdToMyVault('${safeIdJs}')" class="px-2 py-0.5 bg-purple-600 !text-white rounded text-[10px] font-semibold shrink-0">+ Copy</button>
                ` : `
                    <div class="flex items-center space-x-1 bg-slate-950 p-0.5 rounded border border-slate-800 shrink-0">
                        <button type="button" onclick="adjustProgress('${safeIdJs}', -1)" class="p-0.5 hover:bg-slate-800 text-slate-300 rounded" title="Decrease progress"><i data-lucide="minus" class="w-3 h-3"></i></button>
                        <button type="button" data-progress-id="${safeIdAttr}" data-progress-layout="grid"
                                onclick="event.stopPropagation(); openInlineProgressEditor(this, '${safeIdJs}', false)"
                                title="Click to type chapter / episode number directly"
                                class="mv-progress-editable text-[10px] sm:text-xs font-bold text-indigo-400 px-1 whitespace-nowrap">${escapeHtml(progressDisplay)}</button>
                        <button type="button" onclick="adjustProgress('${safeIdJs}', 1)" class="p-0.5 bg-indigo-600 !text-white rounded" title="Increase progress"><i data-lucide="plus" class="w-3 h-3"></i></button>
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
    const safeIdJs = escapeJsString(item.id);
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
    row.onclick = (e) => {
        if (isBulkSelectMode) {
            toggleBulkItemSelection(item.id);
            return;
        }
        if (!e.target.closest('.no-click') && !e.target.closest('[data-spoiler-toggle]')) {
            openDetailModal(item.id);
        }
    };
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
                <button type="button" onclick="toggleItemShare('${safeIdJs}')" class="p-1.5 rounded-lg border ${isShared ? 'bg-purple-600/20 text-purple-300 border-purple-500/40' : 'bg-slate-950 text-slate-500 border-slate-800'}">
                    <i data-lucide="share-2" class="w-3.5 h-3.5"></i>
                </button>
            ` : ''}
            <span title="${escapeHtml(badgeMeta.tooltip)}" class="mv-status-pill ${badgeMeta.cls}">${escapeHtml(badgeMeta.label)}</span>
            ${readOnly ? `
                <span class="text-xs font-bold text-indigo-400 px-2 whitespace-nowrap">${escapeHtml(progressDisplay)}</span>
            ` : `
                <div class="flex items-center space-x-1 bg-slate-950 p-1 rounded border border-slate-800">
                    <button type="button" onclick="adjustProgress('${safeIdJs}', -1)" class="p-1 text-slate-300" title="Decrease progress"><i data-lucide="minus" class="w-3 h-3"></i></button>
                    <button type="button" data-progress-id="${safeIdAttr}" data-progress-layout="list"
                            onclick="event.stopPropagation(); openInlineProgressEditor(this, '${safeIdJs}', false)"
                            title="Click to type chapter / episode number directly"
                            class="mv-progress-editable text-xs font-bold text-indigo-400 px-2 whitespace-nowrap">${escapeHtml(progressDisplay)}</button>
                    <button type="button" onclick="adjustProgress('${safeIdJs}', 1)" class="p-1 bg-indigo-600 !text-white rounded" title="Increase progress"><i data-lucide="plus" class="w-3 h-3"></i></button>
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

// --- CLICK-TO-TYPE INLINE CHAPTER / EPISODE EDITOR ---
function openInlineProgressEditor(triggerEl, id, isDetailModal = false) {
    if (!triggerEl || isReadOnlyVault()) return;
    if (triggerEl.dataset.editing === '1') return;

    const item = mediaItems.find(i => i.id === id);
    if (!item) return;

    triggerEl.dataset.editing = '1';
    const currentProg = Math.max(0, parseInt(item.progress, 10) || 0);

    const input = document.createElement('input');
    input.type = 'text';
    input.inputMode = 'numeric';
    input.pattern = '[0-9]*';
    input.value = String(currentProg);
    input.setAttribute('aria-label', `Set progress for ${item.title}`);
    input.className = isDetailModal
        ? 'mv-progress-inline-input mv-progress-inline-input-detail'
        : 'mv-progress-inline-input';

    triggerEl.classList.add('hidden');
    triggerEl.insertAdjacentElement('afterend', input);

    requestAnimationFrame(() => {
        input.focus();
        input.select();
    });

    let finished = false;
    const closeEditor = (shouldCommit) => {
        if (finished) return;
        finished = true;

        const rawVal = input.value.trim();
        input.remove();
        triggerEl.classList.remove('hidden');
        delete triggerEl.dataset.editing;

        if (!shouldCommit || rawVal === '') return;
        const parsed = parseInt(rawVal.replace(/[^0-9]/g, ''), 10);
        if (Number.isNaN(parsed) || parsed < 0) return;
        setProgressDirect(id, parsed);
    };

    input.addEventListener('click', (ev) => ev.stopPropagation());
    input.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter') {
            ev.preventDefault();
            ev.stopPropagation();
            closeEditor(true);
        } else if (ev.key === 'Escape') {
            ev.preventDefault();
            ev.stopPropagation();
            closeEditor(false);
        }
    });
    input.addEventListener('blur', () => closeEditor(true));
}

async function setProgressDirect(id, newValue) {
    if (isReadOnlyVault()) return;
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;

    const targetProg = Math.max(0, parseInt(newValue, 10));
    if (Number.isNaN(targetProg)) return;

    const prevProg = Math.max(0, parseInt(item.progress, 10) || 0);
    const prevConsumed = item.last_consumed_at || '';

    const pendingBase = progressBaselineMap[id];
    const snapBaseProg = pendingBase ? pendingBase.progress : prevProg;
    const snapBaseConsumed = pendingBase ? pendingBase.lastConsumedAt : prevConsumed;
    clearTimeout(progressSaveTimers[id]);
    delete progressBaselineMap[id];

    if (targetProg === prevProg && !pendingBase) return;

    item.progress = targetProg;
    item.last_consumed_at = new Date().toISOString().slice(0, 10);

    syncProgressUIForItem(item);
    if (typeof hideSiteLinksPopover === 'function') {
        hideSiteLinksPopover();
    }

    const saveRes = (typeof saveProgressWithOfflineFallback === 'function')
        ? await saveProgressWithOfflineFallback(item, snapBaseProg)
        : { ok: true, offline: false };

    if (!saveRes || !saveRes.ok) return;

    const progressLabel = formatCardProgressText(item, false);
    const toastMsg = saveRes.offline
        ? `Queued offline: "${item.title}" → ${progressLabel} (will sync when Tailscale reconnects)`
        : `Updated "${item.title}" → ${progressLabel}`;

    showToast(toastMsg, 'info', async () => {
        const beforeUndoProg = parseInt(item.progress, 10) || 0;
        item.progress = snapBaseProg;
        item.last_consumed_at = snapBaseConsumed;

        if (typeof saveProgressWithOfflineFallback === 'function') {
            await saveProgressWithOfflineFallback(item, beforeUndoProg);
        } else {
            await saveItemToDB(item);
        }
        syncProgressUIForItem(item);
        showToast(`Reverted "${item.title}" back to ${snapBaseProg}`, 'info');
    });

    clearTimeout(autoSyncTimers[id]);
    autoSyncTimers[id] = setTimeout(() => {
        if (typeof isOfflineMode !== 'undefined' && isOfflineMode) return;
        if (typeof autoPushSingleItemIfConnected === 'function') {
            autoPushSingleItemIfConnected(item);
        }
    }, 4000);
}

// --- OPTIMISTIC PROGRESS UPDATE WITH INSTANT UNDO & OFFLINE QUEUE FALLBACK ---
function adjustProgress(id, delta) {
    if (isReadOnlyVault()) return;
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;

    const prevProg = parseInt(item.progress, 10) || 0;
    const prevConsumed = item.last_consumed_at || '';

    if (!(id in progressBaselineMap)) {
        progressBaselineMap[id] = { progress: prevProg, lastConsumedAt: prevConsumed };
    }
    const burstBase = progressBaselineMap[id];

    item.progress = Math.max(0, prevProg + delta);
    item.last_consumed_at = new Date().toISOString().slice(0, 10);

    syncProgressUIForItem(item);
    if (typeof hideSiteLinksPopover === 'function') {
        hideSiteLinksPopover();
    }

    clearTimeout(progressSaveTimers[id]);
    progressSaveTimers[id] = setTimeout(async () => {
        const snapBaseProg = burstBase.progress;
        const snapBaseConsumed = burstBase.lastConsumedAt;
        delete progressBaselineMap[id];

        const saveRes = (typeof saveProgressWithOfflineFallback === 'function')
            ? await saveProgressWithOfflineFallback(item, snapBaseProg)
            : { ok: true, offline: false };

        if (!saveRes || !saveRes.ok) return;

        const progressLabel = formatCardProgressText(item, false);
        const toastMsg = saveRes.offline
            ? `Queued offline: "${item.title}" → ${progressLabel} (will sync when Tailscale reconnects)`
            : `Updated "${item.title}" → ${progressLabel}`;

        showToast(toastMsg, 'info', async () => {
            const beforeUndoProg = parseInt(item.progress, 10) || 0;
            item.progress = snapBaseProg;
            item.last_consumed_at = snapBaseConsumed;

            if (typeof saveProgressWithOfflineFallback === 'function') {
                await saveProgressWithOfflineFallback(item, beforeUndoProg);
            } else {
                await saveItemToDB(item);
            }
            syncProgressUIForItem(item);
            showToast(`Reverted "${item.title}" back to ${snapBaseProg}`, 'info');
        });
    }, 350);

    clearTimeout(autoSyncTimers[id]);
    autoSyncTimers[id] = setTimeout(() => {
        if (typeof isOfflineMode !== 'undefined' && isOfflineMode) return;
        if (typeof autoPushSingleItemIfConnected === 'function') {
            autoPushSingleItemIfConnected(item);
        }
    }, 4000);
}

// --- ARCHIVE / SNOOZE, SOFT TRASH & REWATCH RESET WIZARD ---
async function toggleItemArchive(id) {
    if (isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to snooze or unsnooze items.', 'info');
        return;
    }
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    item.is_archived = !item.is_archived;
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    if (activeDetailItem && activeDetailItem.id === id) closeDetailModal();
    showToast(item.is_archived ? `💤 Snoozed "${item.title}" (Moved to Snoozed tab)` : `Restored "${item.title}" to active list!`, 'info');
}

async function restoreItemFromTrash(id) {
    if (isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to restore items.', 'info');
        return;
    }
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    item.is_trashed = false;
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    showToast(`Restored "${item.title}" from Trash!`, 'success');
}

async function permanentlyDeleteItem(id) {
    if (isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to delete items.', 'info');
        return;
    }
    if (!confirm('Permanently delete this entry forever?')) return;
    const snapId = await deleteItemFromDB(id, true);
    await loadItems();
    renderApp();
    showToast('Permanently deleted item.', 'info', snapId);
}

async function startRewatchWizard(id) {
    if (isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to start a rewatch/reread.', 'info');
        return;
    }
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    const prevCopy = { ...item };
    item.rewatch_count = int(item.rewatch_count || 0) + 1;
    item.progress = 0;
    item.status = (item.type === 'manga' || item.type === 'novel') ? 'Reading' : 'Watching';
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    if (activeDetailItem && activeDetailItem.id === id) openDetailModal(id);
    showToast(`🔄 Started Rewatch/Reread #${item.rewatch_count} for "${item.title}"! (Previous rating & notes preserved)`, 'success', async () => {
        Object.assign(item, prevCopy);
        await saveItemToDB(item);
        await loadItems();
        renderApp();
    });
}

async function restoreFieldToApiDefault(itemId, fieldName) {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to reset fields.', 'info');
        return;
    }
    const res = await apiFetch('/api/items/restore-field', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ item_id: itemId, field: fieldName })
    });
    const data = await res.json();
    if (res.ok && data.success) {
        await loadItems();
        renderApp();
        if (activeDetailItem && activeDetailItem.id === itemId) openDetailModal(itemId);
        showToast(data.message, 'success');
    } else {
        showToast(data.message || 'Could not restore field', 'error');
    }
}

// --- DECLARATIVE EVENT LISTENERS & UNIVERSAL MODAL CLOSE HANDLER ---
let declarativeEventsBound = false;

function bindDeclarativeIndexEvents() {
    if (declarativeEventsBound) return;
    declarativeEventsBound = true;

    const loginForm = document.getElementById('login-form');
    if (loginForm) loginForm.addEventListener('submit', handleLoginSubmit);

    const setupForm = document.getElementById('first-run-setup-form');
    if (setupForm) setupForm.addEventListener('submit', handleFirstRunSetupSubmit);

    const searchInput = document.getElementById('search-input');
    if (searchInput) {
        searchInput.addEventListener('input', (e) => handleSearch(e.target.value));
    }

    const vaultOwnerSelect = document.getElementById('vault-owner-select');
    if (vaultOwnerSelect) {
        vaultOwnerSelect.addEventListener('change', (e) => switchVaultOwner(e.target.value));
    }

    const siteFilterSelect = document.getElementById('site-filter-select');
    if (siteFilterSelect) {
        siteFilterSelect.addEventListener('change', (e) => changeSiteFilter(e.target.value));
    }

    const sortBySelect = document.getElementById('sort-by-select');
    if (sortBySelect) {
        sortBySelect.addEventListener('change', (e) => changeSortBy(e.target.value));
    }

    const groupBySelect = document.getElementById('group-by-select');
    if (groupBySelect) {
        groupBySelect.addEventListener('change', (e) => changeGroupBy(e.target.value));
    }

    document.addEventListener('click', (e) => {
        if (e.target && e.target.id && ALL_MODAL_IDS.includes(e.target.id)) {
            closeModalById(e.target.id);
            return;
        }

        const modalCloseBtn = e.target.closest(
            '[data-close-modal], button[onclick*="closeNotificationsModal"], button[onclick*="closeUsersModal"], button[onclick*="closeAniListModal"], button[onclick*="closeNetworkModal"], button[onclick*="closeCalendarModal"], button[onclick*="closeStatsModal"], button[onclick*="closeEditModal"], button[onclick*="closeDetailModal"], button[onclick*="closeApiSearchModal"], button[onclick*="closeDataModal"]'
        );
        if (modalCloseBtn) {
            const parentModal = modalCloseBtn.closest(ALL_MODAL_IDS.map(id => `#${id}`).join(', '));
            if (parentModal) {
                e.preventDefault();
                closeModalById(parentModal.id);
                return;
            }
        }

        const spoilerEl = e.target.closest('[data-spoiler-toggle]');
        if (spoilerEl) {
            e.stopPropagation();
            spoilerEl.classList.toggle('blur-sm');
            return;
        }

        const switchTypeBtn = e.target.closest('[data-switch-type]');
        if (switchTypeBtn) {
            const targetType = switchTypeBtn.getAttribute('data-switch-type');
            if (targetType) {
                switchType(targetType);
                closeSidebarOnMobile();
            }
            return;
        }

        const viewModeBtn = e.target.closest('[data-view-mode]');
        if (viewModeBtn) {
            const mode = viewModeBtn.getAttribute('data-view-mode');
            if (mode) setViewMode(mode);
            return;
        }

        const bulkStatusBtn = e.target.closest('[data-bulk-status]');
        if (bulkStatusBtn) {
            const st = bulkStatusBtn.getAttribute('data-bulk-status');
            const lbl = bulkStatusBtn.getAttribute('data-bulk-label') || 'Bulk update';
            if (st) executeBulkAction({ status: st }, lbl);
            return;
        }

        const bulkHiatusBtn = e.target.closest('[data-bulk-hiatus]');
        if (bulkHiatusBtn) {
            const hv = parseInt(bulkHiatusBtn.getAttribute('data-bulk-hiatus'), 10);
            const lbl = bulkHiatusBtn.getAttribute('data-bulk-label') || 'Updated Hiatus';
            if (!Number.isNaN(hv)) executeBulkAction({ manual_hiatus: hv }, lbl);
            return;
        }

        const bulkFlagBtn = e.target.closest('[data-bulk-flag]');
        if (bulkFlagBtn) {
            const flag = bulkFlagBtn.getAttribute('data-bulk-flag');
            const lbl = bulkFlagBtn.getAttribute('data-bulk-label') || 'Bulk update';
            if (flag) executeBulkAction({ [flag]: true }, lbl);
            return;
        }

        const actionEl = e.target.closest('[data-action]');
        if (!actionEl) return;
        const action = actionEl.getAttribute('data-action');

        switch (action) {
            case 'toggle-sidebar':
                toggleSidebar();
                break;
            case 'retry-offline-sync':
                if (typeof attemptReconnectSync === 'function') attemptReconnectSync(true);
                break;
            case 'check-releases':
                closeSidebarOnMobile();
                if (typeof triggerReleaseCheck === 'function') triggerReleaseCheck(false);
                break;
            case 'toggle-hide-hiatus':
                toggleHideHiatusMode();
                break;
            case 'bulk-auto-find-links':
                if (typeof runBulkAutoLinkFinderFromSelection === 'function') runBulkAutoLinkFinderFromSelection();
                break;
            case 'open-calendar':
                closeSidebarOnMobile();
                openCalendarModal();
                break;
            case 'quick-capture-inbox':
                closeSidebarOnMobile();
                quickCaptureToInbox();
                break;
            case 'spin-wheel':
                closeSidebarOnMobile();
                spinTheWheel();
                break;
            case 'run-deduplication':
                closeSidebarOnMobile();
                runVaultDeduplication();
                break;
            case 'open-users':
                closeSidebarOnMobile();
                openUsersModal();
                break;
            case 'open-api-search':
                closeSidebarOnMobile();
                if (typeof openApiSearchModal === 'function') openApiSearchModal();
                break;
            case 'open-edit':
                closeSidebarOnMobile();
                openEditModal();
                break;
            case 'open-sync-settings':
                closeSidebarOnMobile();
                if (typeof openSyncSettingsModal === 'function') openSyncSettingsModal();
                break;
            case 'sync-sqlite':
                closeSidebarOnMobile();
                syncToSQLite();
                break;
            case 'open-stats':
                closeSidebarOnMobile();
                openStatsModal();
                break;
            case 'open-network':
                closeSidebarOnMobile();
                openNetworkModal();
                break;
            case 'open-data':
                closeSidebarOnMobile();
                openDataModal();
                break;
            case 'toggle-theme':
                toggleTheme();
                break;
            case 'lock-session':
                lockVaultSession();
                break;
            case 'copy-all-shared':
                copyAllSharedToMyVault();
                break;
            case 'switch-vault-me':
                switchVaultOwner('me');
                break;
            case 'clear-search':
                clearSearchInput();
                break;
            case 'toggle-bulk-mode':
                toggleBulkSelectMode();
                break;
            case 'toggle-guest-mode':
                toggleGuestMode();
                break;
            case 'open-notifications':
                openNotificationsModalView(actionEl.getAttribute('data-notif-tab') || 'all');
                break;
            case 'bulk-select-all':
                selectAllFilteredForBulk();
                break;
            case 'toggle-genre-match-mode':
                toggleGenreMatchMode();
                break;
            case 'clear-genres':
                clearGenreFilters();
                break;
            default:
                break;
        }
    });
}

// --- KEYBOARD SHORTCUTS (/, N, G, ESC) ---
window.addEventListener('keydown', (e) => {
    const tag = (e.target.tagName || '').toLowerCase();
    const isTyping = tag === 'input' || tag === 'textarea' || tag === 'select' || e.target.isContentEditable;

    if (e.key === 'Escape') {
        if (e.target && e.target.classList && e.target.classList.contains('mv-progress-inline-input')) {
            return;
        }
        if (typeof hideSiteLinksPopover === 'function') hideSiteLinksPopover();
        ALL_MODAL_IDS.forEach(mid => closeModalById(mid));
        return;
    }
    if (isTyping) return;
    if (e.key === '/') {
        e.preventDefault();
        const sIn = document.getElementById('search-input');
        if (sIn) sIn.focus();
    } else if (e.key === 'n' || e.key === 'N') {
        e.preventDefault();
        openEditModal();
    } else if (e.key === 'g' || e.key === 'G') {
        e.preventDefault();
        toggleGuestMode();
    }
});

window.onload = async () => {
    initTheme();
    bindDeclarativeIndexEvents();
    if (typeof registerOfflineServiceWorker === 'function') {
        await registerOfflineServiceWorker();
    }
    await loadHtmlPartials();
    applySidebarState();
    await initDB();
    await checkPythonBackend();
    if (!usePythonSQLite || currentUser) {
        await loadItems();
        switchType(currentType);
        if (!isOfflineMode && typeof refreshOAuthStatusBadges === 'function') {
            refreshOAuthStatusBadges();
        }
    } else {
        switchType(currentType);
    }

    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.get('oauth_success')) {
        const prov = urlParams.get('oauth_success').toUpperCase();
        await checkPythonBackend();
        showToast(`${prov} OAuth Connected! Token encrypted and saved to SQLite.`, 'success');
        if (typeof refreshOAuthStatusBadges === 'function') refreshOAuthStatusBadges();
        window.history.replaceState({}, document.title, window.location.pathname);
    } else if (urlParams.get('oauth_error')) {
        showToast(`OAuth Error: ${urlParams.get('oauth_error')}`, 'error');
        window.history.replaceState({}, document.title, window.location.pathname);
    }
};

window.addEventListener('message', async (event) => {
    if (event.origin !== window.location.origin) return;
    if (event.data && event.data.type === 'OAUTH_SUCCESS') {
        const prov = String(event.data.provider || '').toUpperCase();
        await checkPythonBackend();
        showToast(`${prov} OAuth Connected Successfully!`, 'success');
        if (typeof refreshOAuthStatusBadges === 'function') {
            await refreshOAuthStatusBadges();
        }
        const aniModal = document.getElementById('anilist-modal');
        if (aniModal && !aniModal.classList.contains('hidden') && typeof openSyncSettingsModal === 'function') {
            openSyncSettingsModal();
        }
    }
});