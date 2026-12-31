// ============================================================================
// MediaVault Pro v7.1 — Edit / Add Entry Modal, Multi-Source Metadata Matcher
// & Delegated Vault Modal Event Router (static/js/modal-edit.js)
// ============================================================================

let pendingEditExternalMeta = {};
let editMatchCandidates = [];
let vaultModalEventsBound = false;

function insertNextTemplatePlaceholder() {
    const ta = document.getElementById('edit-links');
    if (!ta) return;
    const start = ta.selectionStart || ta.value.length;
    const end = ta.selectionEnd || ta.value.length;
    const token = '{next}';
    ta.value = ta.value.slice(0, start) + token + ta.value.slice(end);
    ta.focus();
    ta.setSelectionRange(start + token.length, start + token.length);
}

function populateEditStatusOptions(type, selectedStatus = null) {
    const sSel = document.getElementById('edit-status');
    if (!sSel) return;
    const statuses = getStatusesForType(type);
    sSel.innerHTML = statuses.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join('');
    if (selectedStatus && statuses.includes(selectedStatus)) sSel.value = selectedStatus;
}

function openEditModal(id = null) {
    if (isReadOnlyVault()) return;
    if (isCurrentlyOffline()) {
        showToast('Offline Mode — only +/- chapter updates queue offline. Reconnect Tailscale to add or edit entries.', 'info');
        return;
    }
    document.getElementById('edit-form').reset();
    pendingEditExternalMeta = {};

    const matchBox = document.getElementById('edit-match-results');
    if (matchBox) {
        matchBox.innerHTML = '';
        matchBox.classList.add('hidden');
    }
    const matchIn = document.getElementById('edit-match-query');
    if (matchIn) matchIn.value = '';
    editMatchCandidates = [];

    if (id) {
        const item = mediaItems.find(i => i.id === id);
        if (item) {
            document.getElementById('edit-modal-heading').innerText = 'Edit Entry';
            document.getElementById('edit-id').value = item.id;
            document.getElementById('edit-type').value = item.type || currentType;
            populateEditStatusOptions(item.type || currentType, item.status);
            document.getElementById('edit-anilist-id').value = item.anilistId || '';
            document.getElementById('edit-mal-id').value = item.malId || '';
            document.getElementById('edit-simkl-id').value = item.simklId || '';
            document.getElementById('edit-trakt-id').value = item.traktId || '';
            document.getElementById('edit-tmdb-id').value = item.tmdbId || '';
            document.getElementById('edit-imdb-id').value = item.imdbId || '';
            document.getElementById('edit-title').value = item.title || '';
            document.getElementById('edit-alt-titles').value = item.altTitles || '';
            document.getElementById('edit-thumbnail').value = item.thumbnail || '';
            if (document.getElementById('edit-manual-hiatus')) {
                document.getElementById('edit-manual-hiatus').value = String(int(item.manual_hiatus || 0));
            }
            document.getElementById('edit-progress').value = item.progress || 0;
            document.getElementById('edit-total').value = item.total || 0;
            if (document.getElementById('edit-progress-unit')) {
                document.getElementById('edit-progress-unit').value = String(item.progress_unit || ((item.type === 'manga' || item.type === 'novel') ? 'chapters' : 'episodes')).toLowerCase().trim();
            }
            if (document.getElementById('edit-score')) document.getElementById('edit-score').value = item.score || 0;
            if (document.getElementById('edit-rewatch-count')) document.getElementById('edit-rewatch-count').value = item.rewatch_count || 0;
            if (document.getElementById('edit-release-season')) document.getElementById('edit-release-season').value = (item.release_season || '').toUpperCase();
            if (document.getElementById('edit-season-year')) document.getElementById('edit-season-year').value = item.season_year || '';
            if (document.getElementById('edit-notes')) document.getElementById('edit-notes').value = item.notes || '';
            if (document.getElementById('edit-adaptation-note')) document.getElementById('edit-adaptation-note').value = item.adaptation_note || '';
            if (document.getElementById('edit-drop-reason')) document.getElementById('edit-drop-reason').value = item.drop_reason || '';
            document.getElementById('edit-genres').value = (item.genres || []).join(', ');
            document.getElementById('edit-tags').value = (item.custom_tags || []).join(', ');
            document.getElementById('edit-links').value = item.links || '';
            document.getElementById('edit-description').value = item.description || '';
            document.getElementById('edit-is-shared').checked = !!item.is_shared;
            if (document.getElementById('edit-sync-locked')) document.getElementById('edit-sync-locked').checked = !!item.sync_locked;
            if (document.getElementById('edit-local-only')) document.getElementById('edit-local-only').checked = !!item.local_only;
        }
    } else {
        document.getElementById('edit-modal-heading').innerText = 'Add New Entry';
        document.getElementById('edit-id').value = 'item-' + Date.now();
        document.getElementById('edit-type').value = currentType;
        populateEditStatusOptions(currentType);
        if (document.getElementById('edit-manual-hiatus')) document.getElementById('edit-manual-hiatus').value = '0';
        if (document.getElementById('edit-progress-unit')) {
            document.getElementById('edit-progress-unit').value = (currentType === 'manga' || currentType === 'novel') ? 'chapters' : 'episodes';
        }
        if (document.getElementById('edit-score')) document.getElementById('edit-score').value = 0;
        if (document.getElementById('edit-rewatch-count')) document.getElementById('edit-rewatch-count').value = 0;
        if (document.getElementById('edit-release-season')) document.getElementById('edit-release-season').value = '';
        if (document.getElementById('edit-season-year')) document.getElementById('edit-season-year').value = '';
        if (document.getElementById('edit-notes')) document.getElementById('edit-notes').value = '';
        if (document.getElementById('edit-adaptation-note')) document.getElementById('edit-adaptation-note').value = '';
        if (document.getElementById('edit-drop-reason')) document.getElementById('edit-drop-reason').value = '';
        document.getElementById('edit-is-shared').checked = false;
        if (document.getElementById('edit-sync-locked')) document.getElementById('edit-sync-locked').checked = false;
        if (document.getElementById('edit-local-only')) document.getElementById('edit-local-only').checked = false;
    }
    document.getElementById('edit-modal').classList.remove('hidden');
}

function closeEditModal() {
    pendingEditExternalMeta = {};
    closeModalById('edit-modal');
}

// --- MULTI-SOURCE METADATA MATCHER ---
async function searchMetadataForEditModal() {
    if (isCurrentlyOffline()) {
        showToast('Offline Mode — reconnect to Tailscale to search metadata.', 'info');
        return;
    }
    const qInput = document.getElementById('edit-match-query');
    const titleInput = document.getElementById('edit-title');
    const typeInput = document.getElementById('edit-type');
    const box = document.getElementById('edit-match-results');
    if (!box) return;

    const query = (qInput && qInput.value.trim()) || (titleInput && titleInput.value.trim()) || '';
    const mtype = (typeInput && typeInput.value) || currentType;
    if (!query) {
        showToast('Enter a title to search!', 'error');
        return;
    }

    box.classList.remove('hidden');
    box.innerHTML = `<p class="text-[11px] text-indigo-400 p-2">Searching AniList, MangaBaka, Comick, MangaDex, MangaUpdates & MAL for "${escapeHtml(query)}"...</p>`;

    try {
        const res = await apiFetch(`/api/enrich/search?q=${encodeURIComponent(query)}&type=${encodeURIComponent(mtype)}`);
        const rawText = await res.text();
        let data = {};
        try {
            data = rawText ? JSON.parse(rawText) : {};
        } catch (_) {
            box.innerHTML = `<p class="text-[11px] text-red-400 p-2">Server returned HTTP ${res.status}</p>`;
            return;
        }
        if (!res.ok) {
            box.innerHTML = `<p class="text-[11px] text-red-400 p-2">${escapeHtml(data.error || 'Search failed')}</p>`;
            return;
        }

        editMatchCandidates = data.items || [];
        if (editMatchCandidates.length === 0) {
            box.innerHTML = `<p class="text-[11px] text-slate-400 p-2">No matches found. Try typing fewer keywords or an alternate/Korean/Japanese title.</p>`;
            return;
        }

        const fallbackCover = 'https://placehold.co/60x90/1e293b/94a3b8?text=No+Cover';
        const badgeStyles = {
            MangaBaka: 'bg-purple-500/20 text-purple-300',
            MangaUpdates: 'bg-amber-500/20 text-amber-300',
            Comick: 'bg-teal-500/20 text-teal-300',
            MangaDex: 'bg-orange-500/20 text-orange-300',
            MAL: 'bg-blue-500/20 text-blue-300',
            AniList: 'bg-indigo-500/20 text-indigo-300'
        };

        box.innerHTML = editMatchCandidates.map((m, idx) => {
            const safeThumb = escapeHtml(sanitizeExternalUrl(m.thumbnail, fallbackCover));
            const hasDesc = Boolean(m.description && m.description.trim());
            const badgeCls = badgeStyles[m.source_api] || 'bg-indigo-500/20 text-indigo-300';
            return `
                <div class="bg-slate-900 border border-slate-800 rounded-lg p-2 flex items-center gap-2.5">
                    <img src="${safeThumb}" data-match-thumb="1" class="w-9 h-12 object-cover rounded shrink-0">
                    <div class="min-w-0 flex-1">
                        <div class="flex items-center gap-1.5 flex-wrap">
                            <span class="px-1.5 py-0.5 text-[9px] font-bold uppercase rounded ${badgeCls}">${escapeHtml(m.source_api || 'API')}</span>
                            <p class="text-xs font-bold text-white truncate">${escapeHtml(m.title)}</p>
                            ${m.season_year ? `<span class="text-[10px] text-slate-400">(${int(m.season_year)})</span>` : ''}
                        </div>
                        <p class="text-[10px] text-slate-400 line-clamp-1">${escapeHtml(hasDesc ? m.description : 'No description available')}</p>
                    </div>
                    <button type="button" data-modal-action="apply-edit-match" data-match-idx="${idx}" class="px-2.5 py-1 bg-emerald-600 hover:bg-emerald-500 !text-white rounded text-[11px] font-semibold shrink-0">
                        Apply
                    </button>
                </div>
            `;
        }).join('');

        box.querySelectorAll('img[data-match-thumb]').forEach(img => {
            img.addEventListener('error', () => { img.src = fallbackCover; }, { once: true });
        });
    } catch (e) {
        box.innerHTML = `<p class="text-[11px] text-red-400 p-2">Search request failed.</p>`;
    }
}

function applyEditMatchCandidate(idx) {
    const m = editMatchCandidates[idx];
    if (!m) return;

    if (m.thumbnail) document.getElementById('edit-thumbnail').value = m.thumbnail;
    if (m.description) document.getElementById('edit-description').value = m.description;
    if (m.genres && m.genres.length) {
        const curGenres = document.getElementById('edit-genres').value.split(',').map(g => g.trim()).filter(Boolean);
        const mergedGenres = Array.from(new Set([...curGenres, ...m.genres]));
        document.getElementById('edit-genres').value = mergedGenres.join(', ');
    }
    if (m.total && (!parseInt(document.getElementById('edit-total').value, 10))) {
        document.getElementById('edit-total').value = m.total;
    }
    if (m.anilistId) document.getElementById('edit-anilist-id').value = m.anilistId;
    if (m.malId) document.getElementById('edit-mal-id').value = m.malId;
    if (m.mangabakaId) pendingEditExternalMeta.mangabakaId = parseInt(m.mangabakaId, 10);
    if (m.mangaupdatesId) pendingEditExternalMeta.mangaupdatesId = parseInt(m.mangaupdatesId, 10);
    if (m.mu_enriched_at) pendingEditExternalMeta.mu_enriched_at = m.mu_enriched_at;
    if (m.release_status) pendingEditExternalMeta.release_status = m.release_status;
    if (m.adaptation_note && document.getElementById('edit-adaptation-note') && !document.getElementById('edit-adaptation-note').value.trim()) {
        document.getElementById('edit-adaptation-note').value = m.adaptation_note;
    }
    if (m.season_year && !document.getElementById('edit-season-year').value) {
        document.getElementById('edit-season-year').value = m.season_year;
    }

    const primaryLower = (document.getElementById('edit-title').value || '').trim().toLowerCase();
    const altInput = document.getElementById('edit-alt-titles');
    const existingAlts = new Set((altInput.value || '').split('|').map(s => s.trim()).filter(Boolean));
    if (m.title && m.title.trim().toLowerCase() !== primaryLower) {
        existingAlts.add(m.title.trim());
    }
    if (m.altTitles) {
        String(m.altTitles).split('|').map(s => s.trim()).filter(Boolean).forEach(a => {
            if (a.toLowerCase() !== primaryLower) existingAlts.add(a);
        });
    }
    altInput.value = Array.from(existingAlts).join(' | ');

    const box = document.getElementById('edit-match-results');
    if (box) box.classList.add('hidden');
    showToast(`Applied cover & metadata from ${m.source_api}! Click "Save Entry" to keep changes.`, 'success');
}

async function handleSaveItem(e) {
    e.preventDefault();
    if (isCurrentlyOffline()) {
        showToast('Offline Mode — reconnect to Tailscale to save full entry edits.', 'info');
        return;
    }
    const existing = mediaItems.find(i => i.id === document.getElementById('edit-id').value) || {};
    const item = {
        ...existing,
        id: document.getElementById('edit-id').value,
        type: document.getElementById('edit-type').value,
        anilistId: document.getElementById('edit-anilist-id').value ? parseInt(document.getElementById('edit-anilist-id').value, 10) : null,
        malId: document.getElementById('edit-mal-id').value ? parseInt(document.getElementById('edit-mal-id').value, 10) : null,
        simklId: document.getElementById('edit-simkl-id').value ? parseInt(document.getElementById('edit-simkl-id').value, 10) : null,
        traktId: document.getElementById('edit-trakt-id').value ? parseInt(document.getElementById('edit-trakt-id').value, 10) : null,
        tmdbId: document.getElementById('edit-tmdb-id').value ? parseInt(document.getElementById('edit-tmdb-id').value, 10) : null,
        imdbId: document.getElementById('edit-imdb-id').value.trim() || null,
        mangabakaId: pendingEditExternalMeta.mangabakaId ?? existing.mangabakaId ?? null,
        mangaupdatesId: pendingEditExternalMeta.mangaupdatesId ?? existing.mangaupdatesId ?? null,
        mu_enriched_at: pendingEditExternalMeta.mu_enriched_at ?? existing.mu_enriched_at ?? '',
        release_status: pendingEditExternalMeta.release_status || existing.release_status || '',
        manual_hiatus: document.getElementById('edit-manual-hiatus') ? parseInt(document.getElementById('edit-manual-hiatus').value, 10) : int(existing.manual_hiatus || 0),
        title: document.getElementById('edit-title').value.trim(),
        altTitles: document.getElementById('edit-alt-titles').value.trim(),
        thumbnail: document.getElementById('edit-thumbnail').value.trim(),
        status: document.getElementById('edit-status').value,
        progress: parseInt(document.getElementById('edit-progress').value, 10) || 0,
        total: parseInt(document.getElementById('edit-total').value, 10) || 0,
        progress_unit: document.getElementById('edit-progress-unit') ? document.getElementById('edit-progress-unit').value : 'episodes',
        score: document.getElementById('edit-score') ? (parseInt(document.getElementById('edit-score').value, 10) || 0) : 0,
        rewatch_count: document.getElementById('edit-rewatch-count') ? (parseInt(document.getElementById('edit-rewatch-count').value, 10) || 0) : 0,
        release_season: document.getElementById('edit-release-season') ? document.getElementById('edit-release-season').value : (existing.release_season || ''),
        season_year: document.getElementById('edit-season-year') ? (parseInt(document.getElementById('edit-season-year').value, 10) || 0) : (existing.season_year || 0),
        notes: document.getElementById('edit-notes') ? document.getElementById('edit-notes').value.trim() : '',
        adaptation_note: document.getElementById('edit-adaptation-note') ? document.getElementById('edit-adaptation-note').value.trim() : '',
        drop_reason: document.getElementById('edit-drop-reason') ? document.getElementById('edit-drop-reason').value.trim() : '',
        genres: document.getElementById('edit-genres').value.split(',').map(g => g.trim()).filter(Boolean),
        custom_tags: document.getElementById('edit-tags').value.split(',').map(t => t.trim()).filter(Boolean),
        links: document.getElementById('edit-links').value.trim(),
        description: document.getElementById('edit-description').value.trim(),
        is_shared: document.getElementById('edit-is-shared').checked,
        sync_locked: document.getElementById('edit-sync-locked') ? document.getElementById('edit-sync-locked').checked : false,
        local_only: document.getElementById('edit-local-only') ? document.getElementById('edit-local-only').checked : false
    };
    pendingEditExternalMeta = {};
    await saveItemToDB(item);
    await loadItems();
    renderApp();
    closeEditModal();
    showToast('Saved to your personal vault!', 'success');
}

// --- DELEGATED EVENT ROUTER FOR ALL VAULT MODALS (modals-vault.html + dynamic content) ---
function bindVaultModalEvents() {
    if (vaultModalEventsBound) return;
    vaultModalEventsBound = true;

    document.addEventListener('click', (e) => {
        const tabBtn = e.target.closest('[data-detail-tab]');
        if (tabBtn) {
            const tab = tabBtn.getAttribute('data-detail-tab');
            if (tab && typeof switchDetailTab === 'function') switchDetailTab(tab);
            return;
        }

        const actionEl = e.target.closest('[data-modal-action]');
        if (!actionEl) return;
        const action = actionEl.getAttribute('data-modal-action');

        switch (action) {
            case 'search-edit-metadata':
                searchMetadataForEditModal();
                break;
            case 'apply-edit-match': {
                const idx = parseInt(actionEl.getAttribute('data-match-idx'), 10);
                if (!Number.isNaN(idx)) applyEditMatchCandidate(idx);
                break;
            }
            case 'insert-next-placeholder':
                insertNextTemplatePlaceholder();
                break;
            case 'run-detail-auto-link':
                if (typeof runDetailAutoLinkFinder === 'function') {
                    runDetailAutoLinkFinder(actionEl.getAttribute('data-force') === '1');
                }
                break;
            case 'close-detail-auto-link-panel': {
                const panel = document.getElementById('detail-auto-link-panel');
                if (panel) panel.classList.add('hidden');
                break;
            }
            case 'apply-detail-auto-links':
                if (typeof applySelectedDetailAutoLinks === 'function') applySelectedDetailAutoLinks();
                break;
            case 'paste-detail-link':
                if (typeof pasteAndSaveDetailLink === 'function') {
                    pasteAndSaveDetailLink(actionEl.getAttribute('data-site-name') || '');
                }
                break;
            case 'save-manual-detail-link':
                if (typeof saveManualDetailLink === 'function') {
                    saveManualDetailLink(actionEl.getAttribute('data-wiki') === '1');
                }
                break;
            case 'restore-api-field': {
                const itemId = actionEl.getAttribute('data-item-id');
                const field = actionEl.getAttribute('data-field');
                if (itemId && field && typeof restoreFieldToApiDefault === 'function') {
                    restoreFieldToApiDefault(itemId, field);
                }
                break;
            }
            case 'switch-catalog-tab':
                if (typeof switchCatalogModalTab === 'function') {
                    switchCatalogModalTab(actionEl.getAttribute('data-tab') || 'search');
                }
                break;
            case 'catalog-prefetch':
                if (typeof triggerCatalogPrefetch === 'function') triggerCatalogPrefetch();
                break;
            case 'search-online-api':
                if (typeof searchOnlineApi === 'function') searchOnlineApi();
                break;
            case 'refresh-foryou':
                if (typeof loadForYouRecommendations === 'function') loadForYouRecommendations(true);
                break;
            case 'export-json':
                if (typeof exportJSON === 'function') exportJSON();
                break;
            case 'export-excel':
                if (typeof exportExcel === 'function') exportExcel();
                break;
            case 'confirm-import':
                if (typeof confirmApplyImport === 'function') {
                    confirmApplyImport(actionEl.getAttribute('data-mode') || 'preserve_local');
                }
                break;
            case 'download-enriched-file':
                if (typeof downloadEnrichedSideFile === 'function') {
                    downloadEnrichedSideFile(actionEl.getAttribute('data-format') || 'xlsx');
                }
                break;
            case 'bookmarklet-drag-hint':
                e.preventDefault();
                showToast('Drag this button onto your browser bookmarks bar!', 'info');
                break;
            case 'copy-bookmarklet':
                if (typeof copyBookmarkletCode === 'function') copyBookmarkletCode();
                break;
            case 'copy-userscript': {
                const pre = document.getElementById('mv-tampermonkey-code');
                if (pre) copyToClipboard(pre.textContent);
                break;
            }
            case 'run-batch-auto-link':
                if (typeof runBatchAutoLinkFinder === 'function') runBatchAutoLinkFinder();
                break;
            case 'preview-domain-migration':
                if (typeof previewDomainMigrationUI === 'function') previewDomainMigrationUI();
                break;
            case 'apply-domain-migration':
                if (typeof applyDomainMigrationUI === 'function') applyDomainMigrationUI();
                break;
            case 'run-link-health-scan':
                if (typeof runBrokenLinkHealthScan === 'function') runBrokenLinkHealthScan();
                break;
            case 'undo-last-snapshot':
                if (typeof triggerUndoSnapshot === 'function') triggerUndoSnapshot();
                break;
            case 'enrich-missing-vault':
                if (typeof enrichMissingVaultMetadata === 'function') enrichMissingVaultMetadata();
                break;
            case 'open-detail-from-data': {
                const itemId = actionEl.getAttribute('data-item-id');
                if (typeof closeDataModal === 'function') closeDataModal();
                if (itemId && typeof openDetailModal === 'function') openDetailModal(itemId);
                break;
            }
            default:
                break;
        }
    });

    document.addEventListener('change', (e) => {
        const target = e.target;
        if (!target || !target.id) return;
        if (target.id === 'edit-type') {
            populateEditStatusOptions(target.value);
        } else if (target.id === 'detail-qs-title-select') {
            if (typeof refreshDetailQuicksearchLinks === 'function') refreshDetailQuicksearchLinks();
        } else if (target.id === 'import-file-input') {
            if (typeof handleFileUpload === 'function') handleFileUpload(e);
        } else if (target.id === 'enrich-only-file-input') {
            if (typeof handleEnrichFileOnlyUpload === 'function') handleEnrichFileOnlyUpload(e);
        }
    });

    document.addEventListener('submit', (e) => {
        if (e.target && e.target.id === 'edit-form') {
            handleSaveItem(e);
        }
    });

    document.addEventListener('keydown', (e) => {
        if (e.key !== 'Enter' || !e.target || !e.target.id) return;
        if (e.target.id === 'edit-match-query') {
            e.preventDefault();
            searchMetadataForEditModal();
        } else if (e.target.id === 'detail-quick-add-url') {
            e.preventDefault();
            if (typeof saveManualDetailLink === 'function') saveManualDetailLink(false);
        } else if (e.target.id === 'api-search-input') {
            if (typeof searchOnlineApi === 'function') searchOnlineApi();
        }
    });
}

bindVaultModalEvents();