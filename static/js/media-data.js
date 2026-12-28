// ============================================================================
// MediaVault Pro v6.4 — Backup, Import/Export & Multi-Source Enrichment
// (static/js/media-data.js)
// ============================================================================

async function openDataModal() {
    document.getElementById('data-modal').classList.remove('hidden');
    const previewBox = document.getElementById('import-preview-box');
    if (previewBox) previewBox.classList.add('hidden');
    await loadActivityHistoryInModal();
}

function closeDataModal() {
    closeModalById('data-modal');
}

async function loadActivityHistoryInModal() {
    const box = document.getElementById('vault-activity-history-list');
    if (!box || !usePythonSQLite) return;
    try {
        const res = await apiFetch('/api/activity-history', { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        const list = data.history || [];
        box.innerHTML = list.slice(0, 15).map(h => `
            <div class="bg-slate-900 px-3 py-1.5 rounded-lg border border-slate-800 text-[11px] flex items-center justify-between gap-2 font-mono">
                <div class="truncate">
                    <span class="text-indigo-400 font-bold">${escapeHtml(h.action)}</span>
                    ${h.item_title ? `<span class="text-slate-200 ml-1.5">${escapeHtml(h.item_title)}</span>` : ''}
                    ${h.details ? `<span class="text-slate-500 text-[10px] ml-1.5">${escapeHtml(h.details)}</span>` : ''}
                </div>
                <span class="text-slate-500 text-[10px] shrink-0">${escapeHtml(h.timestamp)}</span>
            </div>
        `).join('') || '<p class="text-xs text-slate-500">No activity recorded yet.</p>';
    } catch (e) {}
}

function exportJSON() {
    const blob = new Blob([JSON.stringify(mediaItems, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'MediaVault_Backup.json';
    a.click();
    showToast('Exported JSON backup', 'success');
}

function exportExcel() {
    const ws = XLSX.utils.json_to_sheet(mediaItems.map(i => ({
        ID: i.id,
        Type: i.type,
        Title: i.title,
        AlternateTitles: i.altTitles,
        Status: i.status,
        Progress: i.progress,
        Total: i.total,
        Unit: i.progress_unit || 'episodes',
        Score: i.score || 0,
        Rewatches: i.rewatch_count || 0,
        Season: i.release_season || '',
        Year: i.season_year || '',
        Notes: i.notes || '',
        AdaptationNote: i.adaptation_note || '',
        Genres: (i.genres || []).join(', '),
        Tags: (i.custom_tags || []).join(', '),
        ThumbnailURL: i.thumbnail,
        Links: i.links,
        Description: i.description,
        Shared: i.is_shared ? 'Yes' : 'No',
        AniListID: i.anilistId || '',
        MALID: i.malId || '',
        MangaBakaID: i.mangabakaId || '',
        MangaUpdatesID: i.mangaupdatesId || ''
    })));
    const wb = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(wb, ws, "MediaVault");
    XLSX.writeFile(wb, 'MediaVault_Export.xlsx');
    showToast('Exported Excel', 'success');
}

function parseOptionalIntCell(val) {
    if (val === undefined || val === null || val === '') return null;
    const parsed = parseInt(String(val).trim(), 10);
    return Number.isNaN(parsed) || parsed <= 0 ? null : parsed;
}

async function handleFileUpload(e) {
    if (isReadOnlyVault()) return;
    const file = e.target.files[0];
    if (!file) return;
    const reader = new FileReader();

    const processParsedBatch = async (batch) => {
        pendingImportItems = batch.filter(i => i && i.title);
        if (pendingImportItems.length === 0) {
            showToast('No valid rows with a Title column found in file.', 'error');
            return;
        }
        if (!usePythonSQLite) {
            await saveItemsBatchToDB(pendingImportItems);
            await loadItems();
            renderApp();
            closeDataModal();
            showToast(`Imported ${pendingImportItems.length} items!`, 'success');
            return;
        }
        try {
            const res = await apiFetch('/api/items/import-preview', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ items: pendingImportItems })
            });
            const rawText = await res.text();
            let preview = {};
            try {
                preview = rawText ? JSON.parse(rawText) : {};
            } catch (_) {
                showToast(`Preview failed (HTTP ${res.status}): ${rawText.slice(0, 120)}`, 'error');
                return;
            }
            const previewBox = document.getElementById('import-preview-box');
            const summaryEl = document.getElementById('import-preview-summary');
            if (previewBox && summaryEl && res.ok) {
                summaryEl.innerHTML = `
                    <div class="grid grid-cols-4 gap-2 text-center my-2">
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">New</p><p class="text-sm font-bold text-emerald-400">+${preview.added_count || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Merge / Update</p><p class="text-sm font-bold text-indigo-400">${preview.updated_count || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Conflicts</p><p class="text-sm font-bold text-amber-400">${preview.conflict_count || 0}</p></div>
                        <div class="bg-slate-900 p-2 rounded border border-slate-800"><p class="text-[10px] text-slate-400">Unchanged</p><p class="text-sm font-bold text-slate-400">${preview.unchanged_count || 0}</p></div>
                    </div>
                    ${preview.conflict_count > 0
                        ? `<p class="text-[11px] text-amber-300">⚠️ ${preview.conflict_count} entry(s) have existing local notes or ratings. Use "Merge & Import" to append new site links and keep your higher chapter count & local notes.</p>`
                        : `<p class="text-[11px] text-emerald-300">✓ Ready to merge cleanly (appends new site links, keeps higher progress & saves an undo snapshot).</p>`}
                `;
                previewBox.classList.remove('hidden');
            } else {
                showToast(preview.error || `Preview failed (HTTP ${res.status})`, 'error');
            }
        } catch (err) {
            showToast(`Preview error: ${err.message || err}`, 'error');
        }
    };

    if (file.name.toLowerCase().endsWith('.json')) {
        reader.onload = async (ev) => {
            try {
                const arr = JSON.parse(ev.target.result);
                if (Array.isArray(arr)) await processParsedBatch(arr);
            } catch (err) { showToast('Invalid JSON file', 'error'); }
        };
        reader.readAsText(file);
    } else {
        reader.onload = async (ev) => {
            try {
                const wb = XLSX.read(new Uint8Array(ev.target.result), { type: 'array' });
                const rows = XLSX.utils.sheet_to_json(wb.Sheets[wb.SheetNames[0]]);

                const batch = rows
                    .filter(r => r.Title || r.title || r.Name || r.name || r.Manga || r.manga)
                    .map((r, idx) => {
                        const titleVal = String(r.Title || r.title || r.Name || r.name || r.Manga || r.manga).trim();
                        const linkVal = String(
                            r.Links || r.links || r.Link || r.link || r.URL || r.url || r.Url || r.Website || r.website || ''
                        ).trim();
                        const rawType = String(r.Type || r.type || currentType).toLowerCase().trim();
                        const defaultSt = ['manga', 'novel'].includes(rawType) ? 'Reading' : 'Watching';

                        return {
                            id: r.ID || r.id || (`imp-${Date.now()}-${idx}`),
                            type: rawType,
                            anilistId: parseOptionalIntCell(r.AniListID ?? r.anilistId),
                            malId: parseOptionalIntCell(r.MALID ?? r.malId),
                            mangabakaId: parseOptionalIntCell(r.MangaBakaID ?? r.mangabakaId ?? r.mangabaka_id),
                            mangaupdatesId: parseOptionalIntCell(r.MangaUpdatesID ?? r.mangaupdatesId ?? r.mangaupdates_id),
                            title: titleVal,
                            altTitles: String(r.AlternateTitles || r.altTitles || '').trim(),
                            thumbnail: String(r.ThumbnailURL || r.thumbnail || '').trim(),
                            status: String(r.Status || r.status || defaultSt).trim(),
                            progress: parseInt(r.Progress || r.progress || r.Chapter || r.chapter || 0, 10) || 0,
                            total: parseInt(r.Total || r.total || 0, 10) || 0,
                            progress_unit: String(r.Unit || r.progress_unit || (['manga', 'novel'].includes(rawType) ? 'chapters' : 'episodes')).toLowerCase().trim(),
                            score: parseInt(r.Score || r.score || 0, 10) || 0,
                            rewatch_count: parseInt(r.Rewatches || r.rewatch_count || 0, 10) || 0,
                            release_season: String(r.Season || r.release_season || '').toUpperCase().trim(),
                            season_year: parseInt(r.Year || r.season_year || 0, 10) || 0,
                            notes: String(r.Notes || r.notes || '').trim(),
                            adaptation_note: String(r.AdaptationNote || r.adaptation_note || '').trim(),
                            genres: r.Genres ? String(r.Genres).split(',').map(g => g.trim()).filter(Boolean) : [],
                            custom_tags: r.Tags ? String(r.Tags).split(',').map(t => t.trim()).filter(Boolean) : [],
                            links: linkVal,
                            description: String(r.Description || r.description || '').trim(),
                            is_shared: String(r.Shared || '').toLowerCase() === 'yes'
                        };
                    });
                await processParsedBatch(batch);
            } catch (err) { showToast('Failed to read spreadsheet', 'error'); }
        };
        reader.readAsArrayBuffer(file);
    }
}

function formatEnrichmentSummary(enr) {
    if (!enr || typeof enr !== 'object') return '';
    const parts = [];
    if (enr.from_anilist) parts.push(`AniList: ${enr.from_anilist}`);
    if (enr.from_mangabaka) parts.push(`MangaBaka: ${enr.from_mangabaka}`);
    if (enr.from_comick) parts.push(`Comick: ${enr.from_comick}`);
    if (enr.from_mangadex) parts.push(`MangaDex: ${enr.from_mangadex}`);
    if (enr.from_mangaupdates) parts.push(`MangaUpdates: ${enr.from_mangaupdates}`);
    if (enr.from_mal) parts.push(`MAL: ${enr.from_mal}`);
    const breakdown = parts.length ? ` • ${parts.join(', ')}` : '';
    return ` (Filled ${enr.enriched || 0}${breakdown})`;
}

async function confirmApplyImport(conflictMode = 'preserve_local') {
    if (!pendingImportItems.length) {
        showToast('No parsed items ready to import. Select the file again.', 'error');
        return;
    }
    const autoEnrichChk = document.getElementById('import-auto-enrich-checkbox');
    const autoEnrich = autoEnrichChk ? autoEnrichChk.checked : true;

    showToast(
        autoEnrich
            ? `Fetching covers & metadata (AniList / MangaBaka / MangaDex / MangaUpdates / MAL) for ${pendingImportItems.length} title(s)...`
            : `Importing ${pendingImportItems.length} title(s)...`,
        'info'
    );

    try {
        const res = await apiFetch('/api/items/import-apply', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                items: pendingImportItems,
                conflict_mode: conflictMode,
                auto_enrich: autoEnrich
            })
        });
        const rawText = await res.text();
        let data = {};
        try {
            data = rawText ? JSON.parse(rawText) : {};
        } catch (_) {
            showToast(`Server returned HTTP ${res.status}: ${rawText.slice(0, 140)}`, 'error');
            return;
        }

        if (res.ok && data.success) {
            pendingImportItems = [];
            const fileInput = document.getElementById('import-file-input');
            if (fileInput) fileInput.value = '';
            await loadItems();
            renderApp();
            closeDataModal();
            const enrText = autoEnrich ? formatEnrichmentSummary(data.enrichment) : '';
            showToast(`Imported ${data.imported} titles${enrText}!`, 'success', data.snapshot_id || null);
        } else {
            showToast(data.error || `Import failed (HTTP ${res.status})`, 'error');
        }
    } catch (err) {
        showToast(`Import request failed: ${err.message || err}`, 'error');
    }
}

async function enrichMissingVaultMetadata() {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    showToast(`Searching AniList, MangaBaka, MangaDex, MangaUpdates & MAL for missing metadata in ${currentType.toUpperCase()}...`, 'info');
    try {
        const res = await apiFetch('/api/items/enrich', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ media_type: currentType, only_missing: true })
        });
        const rawText = await res.text();
        let data = {};
        try {
            data = rawText ? JSON.parse(rawText) : {};
        } catch (_) {
            showToast(`Server returned HTTP ${res.status}: ${rawText.slice(0, 140)}`, 'error');
            return;
        }

        if (res.ok && data.success) {
            await loadItems();
            renderApp();
            showToast(
                data.message || `Auto-filled ${data.enriched || 0}/${data.checked || 0} title(s).`,
                data.enriched > 0 ? 'success' : 'info',
                data.snapshot_id || null
            );
        } else {
            showToast(data.error || `Metadata enrichment failed (HTTP ${res.status})`, 'error');
        }
    } catch (err) {
        showToast(`Enrichment request failed: ${err.message || err}`, 'error');
    }
}