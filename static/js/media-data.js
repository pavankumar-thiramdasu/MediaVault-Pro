// ============================================================================
// MediaVault Pro v7.1 — Backup, Import/Export, Option B File-Only Enricher,
// 1-Click Bookmarklet, Batch Auto-Link Runner, Domain Migrator & Link Health
// (static/js/media-data.js)
// ============================================================================

let lastEnrichedSideItems = [];
let batchAutoLinkRunning = false;
let dataModalEventsBound = false;

async function openDataModal() {
    document.getElementById('data-modal').classList.remove('hidden');
    const previewBox = document.getElementById('import-preview-box');
    if (previewBox) previewBox.classList.add('hidden');
    populateBookmarkletSetup();
    await loadActivityHistoryInModal();
    if (typeof lucide !== 'undefined') lucide.createIcons();
}

function closeDataModal() {
    closeModalById('data-modal');
}

// ============================================================================
// 1-CLICK BROWSER BOOKMARKLET & TAMPERMONKEY SETUP
// ============================================================================

function getBookmarkletHref() {
    const origin = window.location.origin;
    return `javascript:(function(){var u=encodeURIComponent(location.href),t=encodeURIComponent(document.title||'');window.open('${origin}/quick-link?url='+u+'&title='+t,'mv_quick_link','width=520,height=580,noopener=no');})();`;
}

function populateBookmarkletSetup() {
    const dragLink = document.getElementById('mv-bookmarklet-drag-link');
    const tmPre = document.getElementById('mv-tampermonkey-code');
    const origin = window.location.origin;

    if (dragLink) {
        dragLink.setAttribute('href', getBookmarkletHref());
    }
    if (tmPre) {
        tmPre.textContent = `// ==UserScript==
// @name         Send Current Tab to MediaVault Pro v7.1
// @namespace    mediavault-local
// @version      7.1
// @description  1-click button to link Cloudflare-protected manga & anime pages to MediaVault
// @match        https://qimanga.com/*
// @match        https://asurascans.com/*
// @match        https://mangafire.to/*
// @match        https://anime.nexus/*
// @match        https://comix.to/*
// @match        https://weebcentral.com/*
// @grant        none
// ==/UserScript==
(function() {
  const btn = document.createElement('button');
  btn.textContent = '📌 MediaVault';
  Object.assign(btn.style, {
    position:'fixed', bottom:'18px', right:'18px', zIndex:999999,
    padding:'8px 13px', borderRadius:'10px', border:'1px solid #6366f1',
    background:'#0f172a', color:'#fff', fontWeight:'700', fontSize:'12px',
    cursor:'pointer', boxShadow:'0 8px 24px rgba(0,0,0,0.45)'
  });
  btn.onclick = () => {
    const u = encodeURIComponent(location.href);
    const t = encodeURIComponent(document.title || '');
    window.open('${origin}/quick-link?url=' + u + '&title=' + t, 'mv_quick_link', 'width=520,height=580');
  };
  document.body.appendChild(btn);
})();`;
    }
}

function copyBookmarkletCode() {
    copyToClipboard(getBookmarkletHref());
}

// ============================================================================
// BATCH AUTO-LINK FINDER RUNNER (CHUNKED 10 TITLES AT A TIME)
// ============================================================================

async function runBatchAutoLinkFinder(overrideItemIds = null) {
    if (batchAutoLinkRunning || isReadOnlyVault() || !usePythonSQLite) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to run Batch Auto-Link Finder.', 'info');
        return;
    }

    const targets = Array.isArray(overrideItemIds) && overrideItemIds.length > 0
        ? mediaItems.filter((i) => overrideItemIds.includes(i.id) && !i.is_trashed)
        : mediaItems.filter((i) => i.type === currentType && !i.is_trashed && !i.is_archived && ['anime', 'manga', 'novel'].includes(i.type));

    if (targets.length === 0) {
        showToast('No eligible anime/manga/novel titles found for Auto-Link Finder.', 'info');
        return;
    }

    const probeChk = document.getElementById('batch-link-probe-sites');
    const probeSites = probeChk ? probeChk.checked : true;
    const wrap = document.getElementById('batch-link-progress-wrap');
    const statusEl = document.getElementById('batch-link-status');
    const pctEl = document.getElementById('batch-link-pct');
    const barEl = document.getElementById('batch-link-progress-bar');
    const runBtn = document.getElementById('batch-link-run-btn');

    batchAutoLinkRunning = true;
    if (runBtn) runBtn.disabled = true;
    if (wrap) wrap.classList.remove('hidden');

    const chunkSize = 10;
    let processed = 0;
    let totalApplied = 0;
    let totalHigh = 0;
    let totalBlocked = 0;
    let lastSnapshotId = null;

    const updateBar = (msg, pct, active = true) => {
        if (statusEl) statusEl.innerText = msg;
        if (pctEl) pctEl.innerText = `${pct}%`;
        if (barEl) {
            barEl.style.width = `${pct}%`;
            barEl.classList.toggle('mv-progress-active', active && pct < 100);
        }
    };

    updateBar(`Scanning ${targets.length} title(s) in chunks of ${chunkSize}...`, 5, true);

    try {
        for (let start = 0; start < targets.length; start += chunkSize) {
            const slice = targets.slice(start, start + chunkSize);
            const ids = slice.map((i) => i.id);
            updateBar(`Checking titles ${start + 1}–${start + slice.length} of ${targets.length}...`, Math.max(8, Math.round((processed / targets.length) * 100)), true);

            const res = await apiFetch('/api/items/discover-links', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    item_ids: ids,
                    include_trackers: true,
                    probe_sites: probeSites,
                    force_refresh: false,
                    auto_apply_high_confidence: true
                })
            });
            const data = await res.json();
            if (res.ok && data.success) {
                totalApplied += int(data.applied_count || 0);
                totalHigh += int(data.total_high || 0);
                totalBlocked += int(data.total_blocked || 0);
                if (data.snapshot_id) lastSnapshotId = data.snapshot_id;
            }
            processed += slice.length;
            const pct = Math.round((processed / targets.length) * 100);
            updateBar(`Processed ${processed}/${targets.length} — ${totalApplied} updated (${totalHigh} verified links found)`, pct, processed < targets.length);
        }

        await loadItems();
        if (typeof renderApp === 'function') renderApp();
        showToast(
            `🔍 Batch Auto-Link complete: updated ${totalApplied} title(s) with ${totalHigh} verified link(s)${totalBlocked ? ` (${totalBlocked} Cloudflare-protected sites skipped)` : ''}.`,
            totalApplied > 0 ? 'success' : 'info',
            lastSnapshotId
        );
    } catch (e) {
        updateBar('Batch Auto-Link interrupted.', 100, false);
        showToast('Batch Auto-Link Finder encountered an error.', 'error');
    } finally {
        batchAutoLinkRunning = false;
        if (runBtn) runBtn.disabled = false;
    }
}

async function runBulkAutoLinkFinderFromSelection() {
    if (selectedBulkIds.size === 0) {
        showToast('Select at least 1 card first!', 'error');
        return;
    }
    const ids = Array.from(selectedBulkIds);
    openDataModal();
    await runBatchAutoLinkFinder(ids);
}

// ============================================================================
// BULK DOMAIN MIGRATOR & BROKEN-LINK HEALTH SCANNER
// ============================================================================

async function previewDomainMigrationUI() {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    const oldDomain = (document.getElementById('domain-old-input')?.value || '').trim();
    const newDomain = (document.getElementById('domain-new-input')?.value || '').trim();
    const box = document.getElementById('domain-migrate-preview');
    if (!oldDomain || !newDomain) {
        showToast('Enter both Old Domain and New Domain (e.g. asuracomic.net → asurascans.com).', 'error');
        return;
    }
    try {
        const res = await apiFetch('/api/items/domain-migrate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ old_domain: oldDomain, new_domain: newDomain, apply: false })
        });
        const data = await res.json();
        if (box && res.ok && data.success) {
            box.classList.remove('hidden');
            if ((data.affected_items || 0) === 0) {
                box.innerHTML = `<p class="text-slate-400">No saved links match <code>${escapeHtml(data.old_domain)}</code>.</p>`;
            } else {
                const samples = (data.samples || []).slice(0, 5).map((s) => `<li class="truncate">• ${escapeHtml(s.title)} (${s.replaced_urls} link)</li>`).join('');
                box.innerHTML = `
                    <p class="text-amber-300 font-bold">Found ${data.affected_items} title(s) (${data.replaced_urls} URLs) using <code>${escapeHtml(data.old_domain)}</code> → <code>${escapeHtml(data.new_domain)}</code></p>
                    <ul class="text-slate-400 space-y-0.5">${samples}</ul>
                `;
            }
        }
    } catch (e) {
        showToast('Domain migration preview failed.', 'error');
    }
}

async function applyDomainMigrationUI() {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    const oldDomain = (document.getElementById('domain-old-input')?.value || '').trim();
    const newDomain = (document.getElementById('domain-new-input')?.value || '').trim();
    if (!oldDomain || !newDomain) {
        showToast('Enter both Old Domain and New Domain first.', 'error');
        return;
    }
    try {
        const res = await apiFetch('/api/items/domain-migrate', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ old_domain: oldDomain, new_domain: newDomain, apply: true })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            if (typeof renderApp === 'function') renderApp();
            const box = document.getElementById('domain-migrate-preview');
            if (box) {
                box.classList.remove('hidden');
                box.innerHTML = `<p class="text-emerald-400 font-bold">✓ Swapped ${data.replaced_urls || 0} URL(s) across ${data.updated_items || 0} title(s)!</p>`;
            }
            showToast(
                `Swapped ${data.old_domain} → ${data.new_domain} on ${data.updated_items || 0} title(s)!`,
                data.updated_items > 0 ? 'success' : 'info',
                data.snapshot_id || null
            );
        } else {
            showToast(data.error || 'Domain swap failed', 'error');
        }
    } catch (e) {
        showToast('Domain swap request failed', 'error');
    }
}

async function runBrokenLinkHealthScan() {
    if (!usePythonSQLite || isReadOnlyVault()) return;
    if (typeof isOfflineMode !== 'undefined' && isOfflineMode) {
        showToast('Offline Mode — reconnect to Tailscale to scan link health.', 'info');
        return;
    }
    const box = document.getElementById('link-health-results');
    const btn = document.getElementById('link-health-scan-btn');
    if (btn) btn.disabled = true;
    if (box) box.innerHTML = `<p class="text-rose-300 animate-pulse">Scanning up to 60 saved links in ${escapeHtml(currentType.toUpperCase())} (throttled per domain)...</p>`;

    try {
        const res = await apiFetch('/api/items/check-links', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ media_type: currentType, max_links: 60 })
        });
        const data = await res.json();
        if (!res.ok || !data.success) {
            if (box) box.innerHTML = `<p class="text-red-400">${escapeHtml(data.error || 'Scan failed')}</p>`;
            return;
        }

        const c = data.counts || {};
        const broken = data.broken || [];
        const prot = data.protected || [];

        let html = `
            <div class="grid grid-cols-4 gap-1.5 text-center mb-2">
                <div class="bg-slate-900 p-1.5 rounded border border-slate-800"><p class="text-[9px] text-slate-400">OK</p><p class="font-bold text-emerald-400">${c.ok || 0}</p></div>
                <div class="bg-slate-900 p-1.5 rounded border border-slate-800"><p class="text-[9px] text-slate-400">Dead / 404</p><p class="font-bold text-rose-400">${c.broken || 0}</p></div>
                <div class="bg-slate-900 p-1.5 rounded border border-slate-800"><p class="text-[9px] text-slate-400">403 CF</p><p class="font-bold text-amber-400">${c.protected || 0}</p></div>
                <div class="bg-slate-900 p-1.5 rounded border border-slate-800"><p class="text-[9px] text-slate-400">Timeout</p><p class="font-bold text-slate-400">${c.timeout || 0}</p></div>
            </div>
        `;

        if (broken.length > 0) {
            html += broken.map((b) => `
                <div class="bg-slate-900 border border-rose-500/30 rounded-lg p-2 flex items-center justify-between gap-2">
                    <div class="min-w-0 flex-1">
                        <p class="font-bold text-rose-300 truncate">${escapeHtml(b.title)} <span class="text-[10px] text-slate-400">(${escapeHtml(b.reason)})</span></p>
                        <p class="text-[10px] font-mono text-slate-500 truncate">${escapeHtml(b.url)}</p>
                    </div>
                    <button type="button" data-modal-action="open-detail-from-data" data-item-id="${escapeHtml(b.item_id)}" class="px-2 py-1 bg-cyan-600/20 hover:bg-cyan-600/30 text-cyan-300 border border-cyan-500/40 rounded text-[10px] font-semibold shrink-0">Fix / Auto-Find</button>
                </div>
            `).join('');
        } else {
            html += `<p class="text-emerald-400">✓ Zero dead 404 links detected among ${data.scanned || 0} scanned URLs.</p>`;
        }

        if (prot.length > 0) {
            html += `<p class="text-[10px] text-amber-300/90 pt-1">🛡️ ${prot.length} link(s) returned HTTP 403/503 (Cloudflare-protected) — kept safely untouched.</p>`;
        }

        if (box) box.innerHTML = html;
    } catch (e) {
        if (box) box.innerHTML = `<p class="text-red-400">Health scan failed.</p>`;
    } finally {
        if (btn) btn.disabled = false;
    }
}

// ============================================================================
// OPTION B SIDE TOOL: ENRICH EXCEL / JSON FILE ONLY (DOWNLOAD WITHOUT IMPORT)
// ============================================================================

function parseSpreadsheetRowsToMediaBatch(rows) {
    return (rows || [])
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
                release_status: String(r.ReleaseStatus || r.release_status || '').toUpperCase().trim(),
                manual_hiatus: parseInt(r.ManualHiatus ?? r.manual_hiatus ?? 0, 10) || 0,
                latest_released: parseInt(r.LatestReleased ?? r.latest_released ?? 0, 10) || 0,
                notes: String(r.Notes || r.notes || '').trim(),
                adaptation_note: String(r.AdaptationNote || r.adaptation_note || '').trim(),
                genres: r.Genres ? String(r.Genres).split(',').map(g => g.trim()).filter(Boolean) : [],
                custom_tags: r.Tags ? String(r.Tags).split(',').map(t => t.trim()).filter(Boolean) : [],
                links: linkVal,
                description: String(r.Description || r.description || '').trim(),
                is_shared: String(r.Shared || '').toLowerCase() === 'yes'
            };
        });
}

function handleEnrichFileOnlyUpload(e) {
    const file = e.target.files[0];
    if (!file || !usePythonSQLite) return;
    const statusEl = document.getElementById('enrich-only-status');
    const dlBar = document.getElementById('enrich-only-download-bar');
    if (dlBar) dlBar.classList.add('hidden');
    if (statusEl) statusEl.innerText = `Reading "${file.name}"...`;

    const runBackendEnrich = async (itemsBatch) => {
        if (!itemsBatch || itemsBatch.length === 0) {
            if (statusEl) statusEl.innerText = 'No valid Title rows found in file.';
            return;
        }
        if (statusEl) statusEl.innerText = `Enriching ${itemsBatch.length} row(s) via AniList / MangaBaka / MangaDex / MangaUpdates / MAL...`;
        try {
            const res = await apiFetch('/api/items/enrich-file', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ items: itemsBatch, only_missing: true })
            });
            const data = await res.json();
            if (res.ok && data.success) {
                lastEnrichedSideItems = data.items || [];
                if (statusEl) statusEl.innerText = data.message || `Enriched ${lastEnrichedSideItems.length} rows!`;
                if (dlBar) dlBar.classList.remove('hidden');
                showToast(data.message || 'File enrichment complete — ready to download!', 'success');
            } else {
                if (statusEl) statusEl.innerText = data.error || 'Enrichment failed.';
            }
        } catch (err) {
            if (statusEl) statusEl.innerText = 'Enrichment request failed.';
        } finally {
            e.target.value = '';
        }
    };

    const reader = new FileReader();
    if (file.name.toLowerCase().endsWith('.json')) {
        reader.onload = (ev) => {
            try {
                const parsed = JSON.parse(ev.target.result);
                const arr = Array.isArray(parsed) ? parsed : (Array.isArray(parsed.items) ? parsed.items : []);
                runBackendEnrich(arr);
            } catch (_) {
                if (statusEl) statusEl.innerText = 'Invalid JSON file.';
            }
        };
        reader.readAsText(file);
    } else {
        reader.onload = (ev) => {
            try {
                const wb = XLSX.read(new Uint8Array(ev.target.result), { type: 'array' });
                const rows = XLSX.utils.sheet_to_json(wb.Sheets[wb.SheetNames[0]]);
                runBackendEnrich(parseSpreadsheetRowsToMediaBatch(rows));
            } catch (_) {
                if (statusEl) statusEl.innerText = 'Failed to parse spreadsheet.';
            }
        };
        reader.readAsArrayBuffer(file);
    }
}

function mapMediaListToExportRows(list) {
    return (list || []).map(i => ({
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
        ReleaseStatus: i.release_status || '',
        ManualHiatus: i.manual_hiatus || 0,
        LatestReleased: i.latest_released || 0,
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
    }));
}

function downloadEnrichedSideFile(format = 'xlsx') {
    if (!lastEnrichedSideItems || lastEnrichedSideItems.length === 0) {
        showToast('Upload and enrich a file first.', 'info');
        return;
    }
    if (format === 'json') {
        const blob = new Blob([JSON.stringify(lastEnrichedSideItems, null, 2)], { type: 'application/json' });
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'MediaVault_Enriched_Export.json';
        a.click();
        showToast('Downloaded Enriched JSON!', 'success');
    } else {
        const ws = XLSX.utils.json_to_sheet(mapMediaListToExportRows(lastEnrichedSideItems));
        const wb = XLSX.utils.book_new();
        XLSX.utils.book_append_sheet(wb, ws, 'MediaVaultEnriched');
        XLSX.writeFile(wb, 'MediaVault_Enriched_Export.xlsx');
        showToast('Downloaded Enriched Excel (.xlsx)!', 'success');
    }
}

// ============================================================================
// ACTIVITY HISTORY, STANDARD EXPORT, IMPORT & VAULT ENRICHMENT
// ============================================================================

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
    const ws = XLSX.utils.json_to_sheet(mapMediaListToExportRows(mediaItems));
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
                await processParsedBatch(parseSpreadsheetRowsToMediaBatch(rows));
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

// --- DELEGATED DATA MODAL EVENTS ---
function bindDataModalDelegatedEvents() {
    if (dataModalEventsBound) return;
    dataModalEventsBound = true;

    document.addEventListener('change', (e) => {
        if (!e.target) return;
        if (e.target.id === 'import-file-input') {
            handleFileUpload(e);
        } else if (e.target.id === 'enrich-only-file-input') {
            handleEnrichFileOnlyUpload(e);
        }
    });

    document.addEventListener('click', (e) => {
        const actionEl = e.target.closest('[data-modal-action]');
        if (!actionEl) return;
        const action = actionEl.getAttribute('data-modal-action');

        switch (action) {
            case 'export-json':
                exportJSON();
                break;
            case 'export-excel':
                exportExcel();
                break;
            case 'apply-import':
                confirmApplyImport(actionEl.getAttribute('data-mode') || 'preserve_local');
                break;
            case 'download-enriched':
                downloadEnrichedSideFile(actionEl.getAttribute('data-format') || 'xlsx');
                break;
            case 'bookmarklet-drag-hint':
                e.preventDefault();
                showToast('Drag this button onto your browser bookmarks bar!', 'info');
                break;
            case 'copy-bookmarklet':
                copyBookmarkletCode();
                break;
            case 'copy-tampermonkey': {
                const pre = document.getElementById('mv-tampermonkey-code');
                if (pre) copyToClipboard(pre.textContent || '');
                break;
            }
            case 'run-batch-autolink':
                runBatchAutoLinkFinder();
                break;
            case 'preview-domain-migration':
                previewDomainMigrationUI();
                break;
            case 'apply-domain-migration':
                applyDomainMigrationUI();
                break;
            case 'scan-link-health':
                runBrokenLinkHealthScan();
                break;
            case 'undo-snapshot':
                triggerUndoSnapshot();
                break;
            case 'enrich-missing':
                enrichMissingVaultMetadata();
                break;
            case 'fix-broken-link': {
                const itemId = actionEl.getAttribute('data-item-id');
                if (itemId) {
                    closeDataModal();
                    openDetailModal(itemId);
                }
                break;
            }
            default:
                break;
        }
    });
}

bindDataModalDelegatedEvents();