// ============================================================================
// MediaVault Pro v7.1 — Tools Drawer, More Menu, Calendar, Inbox/Pick/Bulk,
// Optimistic Progress, Delegated Event Router & App Bootstrap
// (static/js/media-actions.js)
// ============================================================================

const progressBaselineMap = {};
let declarativeEventsBound = false;

// --- TOOLS DRAWER & "..." OVERFLOW MENU CONTROLS ---
function openToolsDrawer() {
    const modal = document.getElementById('tools-drawer-modal');
    const btn = document.getElementById('sidebar-tools-btn');
    if (modal) modal.classList.remove('hidden');
    if (btn) btn.setAttribute('aria-expanded', 'true');
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function closeToolsDrawer() {
    closeModalById('tools-drawer-modal');
}

function toggleToolsDrawer() {
    const modal = document.getElementById('tools-drawer-modal');
    if (!modal) return;
    if (modal.classList.contains('hidden')) openToolsDrawer();
    else closeToolsDrawer();
}

function closeMoreMenu() {
    const menu = document.getElementById('more-actions-menu');
    const btn = document.getElementById('more-actions-btn');
    if (menu) menu.classList.add('hidden');
    if (btn) btn.setAttribute('aria-expanded', 'false');
}

function toggleMoreMenu(forceState = null) {
    const menu = document.getElementById('more-actions-menu');
    const btn = document.getElementById('more-actions-btn');
    if (!menu) return;
    const shouldOpen = (forceState !== null) ? !!forceState : menu.classList.contains('hidden');
    menu.classList.toggle('hidden', !shouldOpen);
    if (btn) btn.setAttribute('aria-expanded', shouldOpen ? 'true' : 'false');
    if (shouldOpen && typeof lucide !== 'undefined') lucide.createIcons();
}

// Lightweight Today shortcut until Step 4 loads the full dedicated Today view
function openTodayViewEntry() {
    if (typeof openTodayView === 'function') {
        openTodayView();
        return;
    }
    changeSortBy('updated_desc');
    const sortSel = document.getElementById('sort-by-select');
    if (sortSel) sortSel.value = 'updated_desc';
    showToast('Sorted by recently active titles — full Today dashboard arrives in Step 4!', 'info');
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
                        <div data-calendar-item-id="${escapeHtml(i.id)}" class="bg-slate-900 hover:border-indigo-500 border border-slate-800 p-2.5 rounded-lg flex items-center gap-2.5 cursor-pointer transition-all">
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
    closeMoreMenu();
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
    const pill = document.getElementById('bulk-mode-state-pill');
    if (pill) {
        pill.innerText = isBulkSelectMode ? 'ON' : 'OFF';
        pill.className = isBulkSelectMode
            ? 'px-1.5 py-0.5 rounded bg-amber-500 !text-slate-950 text-[10px] font-bold'
            : 'text-[10px] text-slate-500';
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
        ? await saveProgressWithOfflineFallback(item, snapBaseProg, 'direct')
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
            await saveProgressWithOfflineFallback(item, beforeUndoProg, 'direct');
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
            ? await saveProgressWithOfflineFallback(item, snapBaseProg, 'delta')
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
                await saveProgressWithOfflineFallback(item, beforeUndoProg, 'direct');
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
        vaultOwnerSelect.addEventListener('change', (e) => {
            closeMoreMenu();
            switchVaultOwner(e.target.value);
        });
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
        // Close the "..." overflow menu when clicking outside of it
        const moreMenu = document.getElementById('more-actions-menu');
        // Tablet (768px-1023px): tapping outside the expanded sidebar closes it
        if (
            isSidebarExpanded &&
            window.innerWidth >= 768 &&
            window.innerWidth < 1024 &&
            !e.target.closest('#app-sidebar')
        ) {
            isSidebarExpanded = false;
            applySidebarState();
            return;
        }
        if (
            moreMenu &&
            !moreMenu.classList.contains('hidden') &&
            !e.target.closest('#more-actions-menu') &&
            !e.target.closest('#more-actions-btn')
        ) {
            closeMoreMenu();
        }

        if (e.target && e.target.id && ALL_MODAL_IDS.includes(e.target.id)) {
            closeModalById(e.target.id);
            return;
        }

        const modalCloseBtn = e.target.closest('[data-close-modal]');
        if (modalCloseBtn) {
            const explicitId = modalCloseBtn.getAttribute('data-close-modal');
            const parentModal = explicitId
                ? document.getElementById(explicitId)
                : modalCloseBtn.closest(ALL_MODAL_IDS.map(id => `#${id}`).join(', '));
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

        const calItemEl = e.target.closest('[data-calendar-item-id]');
        if (calItemEl) {
            const itemId = calItemEl.getAttribute('data-calendar-item-id');
            if (itemId) {
                closeCalendarModal();
                openDetailModal(itemId);
            }
            return;
        }

        const statusFilterBtn = e.target.closest('[data-status-filter]');
        if (statusFilterBtn) {
            const st = statusFilterBtn.getAttribute('data-status-filter');
            if (st !== null) setStatusFilter(st);
            return;
        }

        const formatFilterBtn = e.target.closest('[data-format-filter]');
        if (formatFilterBtn) {
            const fmt = formatFilterBtn.getAttribute('data-format-filter');
            if (fmt !== null && typeof setFormatFilter === 'function') setFormatFilter(fmt);
            return;
        }

        const tagFilterBtn = e.target.closest('[data-tag-filter]');
        if (tagFilterBtn) {
            const tag = tagFilterBtn.getAttribute('data-tag-filter');
            if (tag !== null) setTagFilter(tag);
            return;
        }

        const genreFilterBtn = e.target.closest('[data-genre-filter]');
        if (genreFilterBtn) {
            const genre = genreFilterBtn.getAttribute('data-genre-filter');
            if (genre !== null) toggleGenreSelection(genre);
            return;
        }

        const cardActionBtn = e.target.closest('[data-card-action]');
        if (cardActionBtn) {
            if (isBulkSelectMode) return;
            const cardAction = cardActionBtn.getAttribute('data-card-action');
            const itemId = cardActionBtn.getAttribute('data-item-id');
            if (!itemId) return;
            e.stopPropagation();
            switch (cardAction) {
                case 'toggle-share':
                    if (typeof toggleItemShare === 'function') toggleItemShare(itemId);
                    break;
                case 'restore-trash':
                    restoreItemFromTrash(itemId);
                    break;
                case 'permanent-delete':
                    permanentlyDeleteItem(itemId);
                    break;
                case 'copy-to-vault':
                    if (typeof copyByIdToMyVault === 'function') copyByIdToMyVault(itemId);
                    break;
                case 'adjust-progress': {
                    const delta = parseInt(cardActionBtn.getAttribute('data-delta'), 10);
                    if (!Number.isNaN(delta)) adjustProgress(itemId, delta);
                    break;
                }
                case 'inline-progress':
                    openInlineProgressEditor(cardActionBtn, itemId, false);
                    break;
                default:
                    break;
            }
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
            case 'toggle-filters-panel':
                if (typeof toggleFiltersPanel === 'function') toggleFiltersPanel();
                break;
            case 'reset-all-filters':
                if (typeof resetAllFilters === 'function') resetAllFilters();
                break;
            case 'toggle-more-menu':
                toggleMoreMenu();
                break;
            case 'toggle-tools-drawer':
                closeSidebarOnMobile();
                toggleToolsDrawer();
                break;
            case 'open-today':
                closeSidebarOnMobile();
                openTodayViewEntry();
                break;
            case 'open-command-palette':
                if (typeof openCommandPalette === 'function') {
                    openCommandPalette();
                } else {
                    const sIn = document.getElementById('search-input');
                    if (sIn) {
                        sIn.focus();
                        sIn.select();
                    }
                }
                break;
            case 'retry-offline-sync':
                if (typeof attemptReconnectSync === 'function') attemptReconnectSync(true);
                break;
            case 'check-releases':
                closeSidebarOnMobile();
                closeToolsDrawer();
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
                closeToolsDrawer();
                openCalendarModal();
                break;
            case 'quick-capture-inbox':
                closeSidebarOnMobile();
                closeToolsDrawer();
                quickCaptureToInbox();
                break;
            case 'spin-wheel':
                closeSidebarOnMobile();
                closeToolsDrawer();
                spinTheWheel();
                break;
            case 'run-deduplication':
                closeSidebarOnMobile();
                closeToolsDrawer();
                runVaultDeduplication();
                break;
            case 'open-users':
                closeSidebarOnMobile();
                closeToolsDrawer();
                openUsersModal();
                break;
            case 'open-api-search':
                closeSidebarOnMobile();
                closeToolsDrawer();
                if (typeof openApiSearchModal === 'function') openApiSearchModal();
                break;
            case 'open-edit':
                closeSidebarOnMobile();
                closeToolsDrawer();
                openEditModal();
                break;
            case 'open-sync-settings':
                closeSidebarOnMobile();
                closeToolsDrawer();
                if (typeof openSyncSettingsModal === 'function') openSyncSettingsModal();
                break;
            case 'sync-sqlite':
                closeSidebarOnMobile();
                closeToolsDrawer();
                syncToSQLite();
                break;
            case 'open-stats':
                closeSidebarOnMobile();
                closeToolsDrawer();
                openStatsModal();
                break;
            case 'open-network':
                closeSidebarOnMobile();
                closeToolsDrawer();
                openNetworkModal();
                break;
            case 'open-data':
                closeSidebarOnMobile();
                closeToolsDrawer();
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
                openNotificationsModalView(actionEl.getAttribute('data-notif-tab') || 'unread');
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

// --- KEYBOARD SHORTCUTS (Ctrl+K, /, N, G, ESC) ---
window.addEventListener('keydown', (e) => {
    const tag = (e.target.tagName || '').toLowerCase();
    const isTyping = tag === 'input' || tag === 'textarea' || tag === 'select' || e.target.isContentEditable;

    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (typeof openCommandPalette === 'function') {
            openCommandPalette();
        } else {
            const sIn = document.getElementById('search-input');
            if (sIn) {
                sIn.focus();
                sIn.select();
            }
        }
        return;
    }

    if (e.key === 'Escape') {
        if (e.target && e.target.classList && e.target.classList.contains('mv-progress-inline-input')) {
            return;
        }
        closeMoreMenu();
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
    if (typeof updateViewModeButtons === 'function') updateViewModeButtons();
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