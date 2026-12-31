// ============================================================================
// MediaVault Pro v7.1 — Custom Collections (Filters Bar + Detail Modal Picker)
// (static/js/collections.js)
// ============================================================================
// - 100% CSP-safe (zero inline event handlers; delegated data-collection-* only)
// - Backed by SQLite `/api/collections` with localStorage offline fallback.
// ============================================================================

let userCollections = [];
let currentCollectionFilter = 'ALL';
let collectionsEventsBound = false;

function getCollectionsCacheKey() {
    const uid = (typeof currentUser !== 'undefined' && currentUser && currentUser.id)
        ? String(currentUser.id)
        : 'default';
    return `mediavault_collections_v1_${uid}`;
}

function readCachedCollections() {
    try {
        const raw = localStorage.getItem(getCollectionsCacheKey());
        const parsed = raw ? JSON.parse(raw) : [];
        return Array.isArray(parsed) ? parsed : [];
    } catch (_) {
        return [];
    }
}

function writeCachedCollections(list) {
    try {
        localStorage.setItem(getCollectionsCacheKey(), JSON.stringify(list || []));
    } catch (_) {}
}

async function loadUserCollections() {
    if (!usePythonSQLite || !currentUser) {
        userCollections = [];
        currentCollectionFilter = 'ALL';
        renderCollectionsFilterBar();
        return;
    }

    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        userCollections = readCachedCollections();
        renderCollectionsFilterBar();
        return;
    }

    try {
        const res = await apiFetch('/api/collections', { cache: 'no-store' });
        if (res.ok) {
            const data = await res.json();
            userCollections = Array.isArray(data.collections) ? data.collections : [];
            writeCachedCollections(userCollections);
        }
    } catch (_) {
        userCollections = readCachedCollections();
    }

    if (currentCollectionFilter !== 'ALL' && !userCollections.some((c) => c.id === currentCollectionFilter)) {
        currentCollectionFilter = 'ALL';
    }

    renderCollectionsFilterBar();
    if (typeof activeDetailItem !== 'undefined' && activeDetailItem) {
        renderDetailCollectionsSection(activeDetailItem);
    }
}

function isItemInActiveCollection(itemId) {
    if (!currentCollectionFilter || currentCollectionFilter === 'ALL') return true;
    const col = userCollections.find((c) => c.id === currentCollectionFilter);
    if (!col) return true;
    return Array.isArray(col.item_ids) && col.item_ids.includes(String(itemId));
}

function setCollectionFilter(collectionId) {
    if (currentCollectionFilter === collectionId) {
        currentCollectionFilter = 'ALL';
    } else {
        currentCollectionFilter = collectionId || 'ALL';
    }
    renderCollectionsFilterBar();
    if (typeof updateFiltersActiveBadge === 'function') updateFiltersActiveBadge();
    if (typeof renderApp === 'function') renderApp();
}

function renderCollectionsFilterBar() {
    const smartBar = document.getElementById('smart-lists-bar');
    if (!smartBar) return;

    let bar = document.getElementById('collections-filter-bar');
    if (!bar) {
        bar = document.createElement('div');
        bar.id = 'collections-filter-bar';
        bar.className = 'flex flex-wrap items-center gap-1.5 pt-2 border-t border-slate-800/70';
        smartBar.insertAdjacentElement('afterend', bar);
    }

    const readOnly = (typeof isReadOnlyVault === 'function') ? isReadOnlyVault() : false;
    const activeTabIds = new Set(
        (Array.isArray(mediaItems) ? mediaItems : [])
            .filter((i) => i && i.type === currentType && !i.is_trashed && !i.is_archived)
            .map((i) => String(i.id))
    );

    const pillsHtml = userCollections.map((col) => {
        const isActive = currentCollectionFilter === col.id;
        const tabMatchCount = (col.item_ids || []).filter((iid) => activeTabIds.has(String(iid))).length;
        const activeCls = isActive ? 'mv-smartlist-pill-active' : '';
        return `
            <span class="mv-smartlist-chip ${activeCls}" title="${escapeHtml(col.name)} (${col.item_count || 0} total across vault, ${tabMatchCount} on this tab)">
                <button type="button" data-collection-filter="${escapeHtml(col.id)}" class="mv-smartlist-btn">
                    📁 ${escapeHtml(col.name)} <span class="opacity-70">(${tabMatchCount})</span>
                </button>
                ${!readOnly ? `
                    <button type="button" data-collection-delete="${escapeHtml(col.id)}" aria-label="Delete collection ${escapeHtml(col.name)}" title="Delete Collection" class="mv-smartlist-del">
                        ×
                    </button>
                ` : ''}
            </span>
        `;
    }).join('');

    bar.innerHTML = `
        <span class="text-[10px] font-bold uppercase tracking-wider text-slate-500 shrink-0 mr-1">Collections:</span>
        ${pillsHtml || '<span class="text-[11px] text-slate-500 italic mr-1">None yet</span>'}
        ${!readOnly ? `
            <button type="button" data-collection-action="create" class="mv-smartlist-save-btn" title="Create a new manual Custom Collection">
                + New Collection
            </button>
        ` : ''}
    `;
}

function renderDetailCollectionsSection(item) {
    const genresEl = document.getElementById('detail-genres');
    if (!genresEl || !genresEl.parentElement || !item) return;

    let sec = document.getElementById('detail-collections-section');
    if (!sec) {
        sec = document.createElement('div');
        sec.id = 'detail-collections-section';
        genresEl.parentElement.insertAdjacentElement('afterend', sec);
    }

    const readOnly = (typeof isReadOnlyVault === 'function') ? isReadOnlyVault() : false;
    const itemIdStr = String(item.id);

    const pillsHtml = userCollections.map((col) => {
        const isMember = Array.isArray(col.item_ids) && col.item_ids.includes(itemIdStr);
        const cls = isMember
            ? 'bg-purple-600/25 text-purple-200 border-purple-400/60 font-bold'
            : 'bg-slate-950 text-slate-400 border-slate-800 hover:text-white hover:border-slate-700';
        if (readOnly) {
            return isMember
                ? `<span class="px-2.5 py-1 text-xs rounded-lg border ${cls}">📁 ${escapeHtml(col.name)}</span>`
                : '';
        }
        return `
            <button type="button"
                    data-collection-toggle-item="${escapeHtml(col.id)}"
                    data-item-id="${escapeHtml(itemIdStr)}"
                    data-member="${isMember ? '0' : '1'}"
                    class="px-2.5 py-1 text-xs rounded-lg border transition-all ${cls}">
                ${isMember ? '✓ ' : '+ '}📁 ${escapeHtml(col.name)}
            </button>
        `;
    }).join('');

    if (readOnly && !pillsHtml.trim()) {
        sec.classList.add('hidden');
        return;
    }

    sec.classList.remove('hidden');
    sec.innerHTML = `
        <div class="flex items-center justify-between gap-2 mb-1.5">
            <p class="text-[10px] font-bold text-slate-400 uppercase tracking-wider">Custom Collections</p>
            ${!readOnly ? `
                <button type="button" data-collection-action="create-for-item" data-item-id="${escapeHtml(itemIdStr)}"
                        class="text-[11px] text-purple-300 hover:text-purple-200 font-semibold">
                    + New Collection
                </button>
            ` : ''}
        </div>
        <div class="flex flex-wrap gap-1.5">
            ${pillsHtml || '<span class="text-xs text-slate-500 italic">Click "+ New Collection" to organize titles into custom groups.</span>'}
        </div>
    `;
}

async function createUserCollectionPrompt(autoAssignItemId = null) {
    if (isReadOnlyVault() || !usePythonSQLite) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to create collections.', 'info');
        return;
    }

    const rawName = prompt('Create Custom Collection:\nEnter a collection name (e.g. "Peak Manhwa", "Weekend Binge"):');
    if (!rawName || !rawName.trim()) return;

    try {
        const res = await apiFetch('/api/collections', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: rawName.trim().slice(0, 60), icon: 'folder', color: 'purple' })
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            showToast(data.error || 'Could not create collection', 'error');
            return;
        }

        userCollections = Array.isArray(data.collections) ? data.collections : userCollections;
        writeCachedCollections(userCollections);

        const created = data.collection;
        if (autoAssignItemId && created && created.id) {
            await toggleItemInCollection(created.id, autoAssignItemId, true, false);
        }

        renderCollectionsFilterBar();
        if (activeDetailItem) renderDetailCollectionsSection(activeDetailItem);
        showToast(`Created collection "${created ? created.name : rawName.trim()}"!`, 'success');
    } catch (_) {
        showToast('Failed to create collection', 'error');
    }
}

async function deleteUserCollection(collectionId) {
    if (isReadOnlyVault() || !usePythonSQLite) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to delete collections.', 'info');
        return;
    }
    const col = userCollections.find((c) => c.id === collectionId);
    if (!col) return;
    if (!confirm(`Delete collection "${col.name}"? (Your titles will NOT be deleted.)`)) return;

    try {
        const res = await apiFetch(`/api/collections/${encodeURIComponent(collectionId)}`, {
            method: 'DELETE'
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            showToast(data.error || 'Could not delete collection', 'error');
            return;
        }
        userCollections = Array.isArray(data.collections) ? data.collections : [];
        writeCachedCollections(userCollections);
        if (currentCollectionFilter === collectionId) {
            currentCollectionFilter = 'ALL';
        }
        renderCollectionsFilterBar();
        if (typeof updateFiltersActiveBadge === 'function') updateFiltersActiveBadge();
        if (activeDetailItem) renderDetailCollectionsSection(activeDetailItem);
        if (typeof renderApp === 'function') renderApp();
        showToast(`Deleted collection "${col.name}"`, 'info');
    } catch (_) {
        showToast('Failed to delete collection', 'error');
    }
}

async function toggleItemInCollection(collectionId, itemId, member, notify = true) {
    if (isReadOnlyVault() || !usePythonSQLite) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to edit collections.', 'info');
        return;
    }
    try {
        const res = await apiFetch(`/api/collections/${encodeURIComponent(collectionId)}/items`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ item_id: String(itemId), member: !!member })
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            showToast(data.error || 'Could not update collection', 'error');
            return;
        }
        userCollections = Array.isArray(data.collections) ? data.collections : userCollections;
        writeCachedCollections(userCollections);
        renderCollectionsFilterBar();
        if (activeDetailItem && String(activeDetailItem.id) === String(itemId)) {
            renderDetailCollectionsSection(activeDetailItem);
        }
        if (currentCollectionFilter !== 'ALL' && typeof renderApp === 'function') {
            renderApp();
        }
        if (notify) {
            const col = userCollections.find((c) => c.id === collectionId);
            showToast(
                member
                    ? `Added to "${col ? col.name : 'Collection'}"`
                    : `Removed from "${col ? col.name : 'Collection'}"`,
                'info'
            );
        }
    } catch (_) {
        showToast('Failed updating collection', 'error');
    }
}

function bindCollectionsEvents() {
    if (collectionsEventsBound) return;
    collectionsEventsBound = true;

    document.addEventListener('click', (e) => {
        const filterBtn = e.target.closest('[data-collection-filter]');
        if (filterBtn) {
            const cid = filterBtn.getAttribute('data-collection-filter');
            if (cid) setCollectionFilter(cid);
            return;
        }

        const delBtn = e.target.closest('[data-collection-delete]');
        if (delBtn) {
            e.stopPropagation();
            const cid = delBtn.getAttribute('data-collection-delete');
            if (cid) deleteUserCollection(cid);
            return;
        }

        const toggleBtn = e.target.closest('[data-collection-toggle-item]');
        if (toggleBtn) {
            const cid = toggleBtn.getAttribute('data-collection-toggle-item');
            const iid = toggleBtn.getAttribute('data-item-id');
            const member = toggleBtn.getAttribute('data-member') === '1';
            if (cid && iid) toggleItemInCollection(cid, iid, member, true);
            return;
        }

        const actionBtn = e.target.closest('[data-collection-action]');
        if (actionBtn) {
            const act = actionBtn.getAttribute('data-collection-action');
            if (act === 'create') {
                createUserCollectionPrompt(null);
            } else if (act === 'create-for-item') {
                createUserCollectionPrompt(actionBtn.getAttribute('data-item-id') || null);
            }
        }
    });
}

bindCollectionsEvents();