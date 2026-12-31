// ============================================================================
// MediaVault Pro v7.1 — Detail Modal, Linked-ID Strip, Auto-Link Finder,
// Hiatus Toggle, Quicksearch & Anime Adaptation Lookup (static/js/modal-detail.js)
// ============================================================================

const ADAPTATION_CACHE_KEY = 'mv_anime_adaptation_cache_v1';
const ADAPTATION_FOUND_TTL_MS = 14 * 24 * 60 * 60 * 1000;
const ADAPTATION_MISS_TTL_MS = 3 * 24 * 60 * 60 * 1000;

let lastDetailDiscoveryResult = null;

// --- LINKED-ID PILL STRIP ---
function renderDetailLinkedIdsStrip(item) {
    const strip = document.getElementById('detail-linked-ids-strip');
    if (!strip || !item) return;

    const mtype = item.type || 'manga';
    const mediaPath = (mtype === 'manga' || mtype === 'novel') ? 'manga' : 'anime';
    const linksStr = String(item.links || '');
    const comickMatch = linksStr.match(/https?:\/\/(?:www\.)?comick\.(?:dev|io)\/[^\s]+/i);
    const comickUrl = comickMatch ? comickMatch[0] : (String(item.id || '').startsWith('comick-') ? `https://comick.dev/` : '');

    const pills = [];
    const addPill = (code, name, url, linked) => {
        if (linked && url) {
            pills.push(
                `<a href="${escapeHtml(sanitizeExternalUrl(url, '#'))}" target="_blank" rel="noopener noreferrer" ` +
                `title="Open on ${escapeHtml(name)}" class="mv-id-pill mv-id-pill-linked">${escapeHtml(code)} ↗</a>`
            );
        } else {
            pills.push(
                `<span title="${escapeHtml(name)} ID not linked yet" class="mv-id-pill mv-id-pill-unlinked">${escapeHtml(code)}</span>`
            );
        }
    };

    if (['anime', 'manga', 'novel'].includes(mtype)) {
        addPill('AL', 'AniList', item.anilistId ? `https://anilist.co/${mediaPath}/${item.anilistId}` : '', Boolean(item.anilistId));
        addPill('MAL', 'MyAnimeList', item.malId ? `https://myanimelist.net/${mediaPath}/${item.malId}` : '', Boolean(item.malId));
    }
    if (['manga', 'novel'].includes(mtype)) {
        addPill('MB', 'MangaBaka', item.mangabakaId ? `https://mangabaka.org/${item.mangabakaId}` : '', Boolean(item.mangabakaId));
        addPill('MU', 'MangaUpdates', item.mangaupdatesId ? `https://www.mangaupdates.com/series.html?id=${item.mangaupdatesId}` : '', Boolean(item.mangaupdatesId));
    }
    if (['anime', 'manga', 'novel'].includes(mtype)) {
        addPill('CK', 'Comick', comickUrl, Boolean(comickUrl));
    }
    if (['anime', 'movie', 'tv'].includes(mtype)) {
        const skPath = mtype === 'movie' ? 'movies' : (mtype === 'anime' ? 'anime' : 'tv');
        addPill('SK', 'Simkl', item.simklId ? `https://simkl.com/${skPath}/${item.simklId}` : '', Boolean(item.simklId));
        addPill('TK', 'Trakt', item.traktId ? `https://trakt.tv/search/trakt/${item.traktId}?id_type=${mtype === 'movie' ? 'movie' : 'show'}` : '', Boolean(item.traktId));
    }

    strip.innerHTML = pills.join('');
}

function renderDetailLinks(item) {
    const linksBox = document.getElementById('detail-links');
    if (!linksBox || !item) return;

    const entries = (typeof parseItemLinks === 'function') ? parseItemLinks(item) : [];
    if (entries.length === 0) {
        linksBox.innerHTML = '<span class="text-xs text-slate-500">No links saved yet. Use Auto-Find Links, Quicksearch, or paste a URL below.</span>';
        return;
    }

    const ordered = [
        ...entries.filter(e => !e.isWiki),
        ...entries.filter(e => e.isWiki),
    ];

    linksBox.innerHTML = ordered.map((entry) => {
        const iconHtml = (typeof renderIconVisualHtml === 'function')
            ? renderIconVisualHtml(entry, 15)
            : '<i data-lucide="external-link" class="w-3.5 h-3.5"></i>';
        const target = (typeof resolveSiteJumpUrl === 'function')
            ? resolveSiteJumpUrl(item, entry)
            : { href: entry.url, isChapterJump: false, targetChapter: 0 };

        if (entry.isWiki) {
            return `
                <a href="${escapeHtml(entry.url)}" target="_blank" rel="noopener noreferrer"
                   title="Open Fan Wiki: ${escapeHtml(entry.url)}"
                   class="mv-wiki-link-pill px-3 py-1.5 bg-slate-950 border rounded-lg text-xs font-semibold flex items-center gap-1.5 hover:bg-slate-800 transition-all">
                    <span>📖</span>
                    <span>${escapeHtml(entry.label)}</span>
                    <i data-lucide="external-link" class="w-3 h-3 opacity-75"></i>
                </a>
            `;
        }

        const showJumpPill = target.isChapterJump && target.href !== entry.url;
        if (showJumpPill) {
            return `
                <div class="inline-flex items-center bg-slate-950 border border-slate-800 rounded-lg overflow-hidden">
                    <a href="${escapeHtml(entry.url)}" target="_blank" rel="noopener noreferrer"
                       title="${escapeHtml(entry.label)} • Main Series Page"
                       class="px-2.5 py-1.5 text-indigo-400 hover:bg-slate-800 text-xs font-medium flex items-center gap-1.5 transition-all">
                        ${iconHtml}
                        <span>${escapeHtml(entry.label)}</span>
                    </a>
                    <a href="${escapeHtml(target.href)}" target="_blank" rel="noopener noreferrer"
                       title="${escapeHtml(target.tooltip)}"
                       class="px-2 py-1.5 bg-indigo-600/20 hover:bg-indigo-600/35 text-indigo-300 border-l border-slate-800 text-[11px] font-bold transition-all">
                        Ch.${target.targetChapter} →
                    </a>
                </div>
            `;
        }

        return `
            <a href="${escapeHtml(target.href)}" target="_blank" rel="noopener noreferrer"
               title="${escapeHtml(target.tooltip || entry.url)}"
               class="px-3 py-1.5 bg-slate-950 border border-slate-800 hover:border-indigo-500 text-indigo-400 rounded-lg text-xs font-medium flex items-center gap-1.5 transition-all">
                ${iconHtml}
                <span>${escapeHtml(entry.label)}</span>
                <i data-lucide="external-link" class="w-3 h-3 opacity-70"></i>
            </a>
        `;
    }).join('');

    if (typeof lucide !== 'undefined') lucide.createIcons();
}

// --- OPT-IN DETAIL AUTO-LINK FINDER ---
async function runDetailAutoLinkFinder(forceRefresh = false) {
    if (isReadOnlyVault() || !activeDetailItem || !usePythonSQLite) return;
    if (isCurrentlyOffline()) {
        showToast('Offline Mode — reconnect to Tailscale to run Auto-Link Finder.', 'info');
        return;
    }

    const panel = document.getElementById('detail-auto-link-panel');
    const resultsBox = document.getElementById('detail-auto-link-results');
    if (!panel || !resultsBox) return;

    panel.classList.remove('hidden');
    resultsBox.innerHTML = `<p class="text-cyan-300 animate-pulse">Pass 1: Building tracker links from IDs... Pass 2: Politely probing reading/watching sites for "${escapeHtml(activeDetailItem.title)}"...</p>`;

    try {
        const res = await apiFetch('/api/items/discover-links', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                item_id: activeDetailItem.id,
                include_trackers: true,
                probe_sites: true,
                force_refresh: !!forceRefresh,
                auto_apply_high_confidence: false
            })
        });
        const data = await res.json();
        if (!res.ok || !data.success || !data.results || !data.results.length) {
            resultsBox.innerHTML = `<p class="text-red-400">${escapeHtml(data.error || 'Auto-Link Finder failed.')}</p>`;
            return;
        }

        const r = data.results[0];
        lastDetailDiscoveryResult = r;

        const high = r.high_confidence || [];
        const possible = r.possible_matches || [];
        const blocked = r.blocked || [];

        const renderRow = (entry, idx, group, preChecked) => {
            const badge = group === 'high'
                ? '<span class="px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 text-[9px] font-bold uppercase">High Match</span>'
                : '<span class="px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-300 text-[9px] font-bold uppercase">Verify</span>';
            return `
                <div class="flex items-center justify-between gap-2 bg-slate-900 px-2.5 py-2 rounded-lg border border-slate-800 hover:border-cyan-500/40">
                    <label class="flex items-center gap-2 min-w-0 flex-1 cursor-pointer">
                        <input type="checkbox" class="detail-autolink-chk rounded text-cyan-500 focus:ring-0"
                               data-site-name="${escapeHtml(entry.site_name)}"
                               data-site-url="${escapeHtml(entry.url)}"
                               ${preChecked ? 'checked' : ''}>
                        <div class="min-w-0 flex-1">
                            <div class="flex items-center gap-1.5 flex-wrap">
                                <span class="font-bold text-slate-200">${escapeHtml(entry.site_name)}</span>
                                ${badge}
                                <span class="text-[10px] text-slate-400 truncate">${escapeHtml(entry.matched_title || '')}</span>
                            </div>
                            <p class="text-[10px] text-slate-500 font-mono truncate">${escapeHtml(entry.url)}</p>
                        </div>
                    </label>
                    <a href="${escapeHtml(sanitizeExternalUrl(entry.url, '#'))}" target="_blank" rel="noopener noreferrer"
                       class="px-2 py-1 bg-slate-950 hover:bg-slate-800 text-indigo-300 border border-slate-800 rounded text-[10px] font-semibold shrink-0">Open ↗</a>
                </div>
            `;
        };

        let html = '';
        if (high.length > 0) {
            html += `<div class="space-y-1.5"><p class="text-[10px] font-bold uppercase text-emerald-400">✓ High Confidence (${high.length} — Pre-Checked)</p>${high.map((e, i) => renderRow(e, i, 'high', true)).join('')}</div>`;
        }
        if (possible.length > 0) {
            html += `<div class="space-y-1.5"><p class="text-[10px] font-bold uppercase text-amber-400">⚠ Possible Matches (${possible.length} — Unchecked, Verify Before Saving)</p>${possible.map((e, i) => renderRow(e, i, 'possible', false)).join('')}</div>`;
        }
        if (blocked.length > 0) {
            html += `
                <div class="space-y-1.5">
                    <p class="text-[10px] font-bold uppercase text-yellow-400">🛡️ Cloudflare / Protected (${blocked.length} — Use Bookmarklet or Open Manually)</p>
                    <div class="flex flex-wrap gap-1.5">
                        ${blocked.map((b) => `
                            <a href="${escapeHtml(sanitizeExternalUrl(b.manual_url, '#'))}" target="_blank" rel="noopener noreferrer"
                               title="${escapeHtml(b.reason || 'Protected site')}"
                               class="px-2.5 py-1 bg-amber-500/15 hover:bg-amber-500/25 text-amber-300 border border-amber-500/35 rounded-lg text-[11px] font-semibold">
                                ${escapeHtml(b.site_name)} • Open Manually ↗
                            </a>
                        `).join('')}
                    </div>
                </div>
            `;
        }

        if (high.length === 0 && possible.length === 0) {
            html += `<p class="text-slate-400 italic">No new links discovered automatically (${r.skipped_existing?.length || 0} already linked, ${r.not_found_count || 0} not found). Try the manual Quicksearch below or the 1-Click Bookmarklet!</p>`;
        } else {
            html += `
                <div class="flex items-center justify-between gap-2 pt-2 border-t border-slate-800">
                    <span class="text-[10px] text-slate-400">Appends safely via <code>_merge_links()</code> (never overwrites existing links)</span>
                    <button type="button" data-modal-action="apply-detail-auto-links" class="px-3.5 py-1.5 bg-emerald-600 hover:bg-emerald-500 !text-white rounded-lg text-xs font-bold shadow">
                        ✓ Save Selected Links
                    </button>
                </div>
            `;
        }

        resultsBox.innerHTML = html;
    } catch (e) {
        resultsBox.innerHTML = `<p class="text-red-400">Auto-Link Finder request failed.</p>`;
    }
}

async function applySelectedDetailAutoLinks() {
    if (!activeDetailItem || isReadOnlyVault()) return;
    const checks = Array.from(document.querySelectorAll('#detail-auto-link-results .detail-autolink-chk:checked'));
    if (checks.length === 0) {
        showToast('Select at least 1 link to save.', 'info');
        return;
    }

    const lines = checks.map((c) => `${c.getAttribute('data-site-name')}: ${c.getAttribute('data-site-url')}`);
    try {
        const res = await apiFetch('/api/items/discover-links/apply', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                updates: [{ item_id: activeDetailItem.id, links: lines.join('\n') }],
                snapshot_label: `Auto-Link: ${activeDetailItem.title}`
            })
        });
        const data = await res.json();
        if (res.ok && data.success) {
            await loadItems();
            const refreshed = mediaItems.find((m) => m.id === activeDetailItem.id);
            if (refreshed) {
                activeDetailItem = refreshed;
                renderDetailLinks(refreshed);
                renderDetailLinkedIdsStrip(refreshed);
                refreshDetailQuicksearchLinks();
            }
            if (typeof renderSiteFilterDropdown === 'function') renderSiteFilterDropdown();
            if (typeof renderApp === 'function') renderApp();
            const panel = document.getElementById('detail-auto-link-panel');
            if (panel) panel.classList.add('hidden');
            showToast(`Saved ${lines.length} discovered link(s) to "${activeDetailItem.title}"!`, 'success', data.snapshot_id || null);
        } else {
            showToast(data.error || 'Could not save discovered links', 'error');
        }
    } catch (e) {
        showToast('Failed saving discovered links', 'error');
    }
}

async function toggleDetailHiatusStatus(id) {
    if (isReadOnlyVault()) return;
    if (isCurrentlyOffline()) {
        showToast('Offline Mode — reconnect to Tailscale to change hiatus status.', 'info');
        return;
    }
    const item = mediaItems.find((i) => i.id === id);
    if (!item) return;

    const currentlyHiatus = isItemOnHiatus(item);
    item.manual_hiatus = currentlyHiatus ? -1 : 1;
    item.is_hiatus = !currentlyHiatus;

    await saveItemToDB(item);
    await loadItems();
    const fresh = mediaItems.find((i) => i.id === id) || item;
    if (activeDetailItem && activeDetailItem.id === id) {
        openDetailModal(id);
    }
    if (typeof renderApp === 'function') renderApp();
    showToast(
        fresh.is_hiatus ? `⏸️ Marked "${fresh.title}" as On Hiatus` : `▶️ Cleared Hiatus for "${fresh.title}"`,
        'success'
    );
}

// --- QUICKSEARCH & MANUAL / CLIPBOARD LINK ADD ---
function getTitleVariantsForQuicksearch(item) {
    const out = [];
    const seen = new Set();
    const add = (t) => {
        const clean = String(t || '').trim();
        if (!clean) return;
        const key = clean.toLowerCase();
        if (seen.has(key)) return;
        seen.add(key);
        out.push(clean);
    };
    add(item && item.title);
    if (item && item.altTitles) {
        String(item.altTitles).split('|').forEach(add);
    }
    return out;
}

function renderDetailQuicksearchSection(item) {
    const sec = document.getElementById('detail-quicksearch-section');
    const titleSel = document.getElementById('detail-qs-title-select');
    const quickAddBox = document.getElementById('detail-quick-add-box');
    const quickUrlInput = document.getElementById('detail-quick-add-url');
    if (!sec || !item) return;

    const sites = (typeof getQuicksearchSitesForType === 'function')
        ? getQuicksearchSitesForType(item.type)
        : [];
    if (sites.length === 0) {
        sec.classList.add('hidden');
        return;
    }

    sec.classList.remove('hidden');
    if (quickUrlInput) quickUrlInput.value = '';
    if (quickAddBox) quickAddBox.classList.toggle('hidden', isReadOnlyVault());

    if (titleSel) {
        const variants = getTitleVariantsForQuicksearch(item);
        titleSel.innerHTML = variants.map((v, idx) =>
            `<option value="${escapeHtml(v)}">${idx === 0 ? 'Main: ' : 'Alt: '}${escapeHtml(v)}</option>`
        ).join('');
    }

    refreshDetailQuicksearchLinks();
}

function refreshDetailQuicksearchLinks() {
    const item = activeDetailItem;
    if (!item) return;

    const titleSel = document.getElementById('detail-qs-title-select');
    const grid = document.getElementById('detail-qs-sites-grid');
    const wikiBtn = document.getElementById('detail-qs-wiki-btn');
    if (!grid) return;

    const queryTitle = (titleSel && titleSel.value) ? titleSel.value : (item.title || '');
    const readOnly = isReadOnlyVault();

    if (wikiBtn && typeof buildWikiQuicksearchUrl === 'function') {
        wikiBtn.href = buildWikiQuicksearchUrl(queryTitle);
        wikiBtn.title = `Search Fan Wiki for "${queryTitle}"`;
    }

    const sites = (typeof getQuicksearchSitesForType === 'function')
        ? getQuicksearchSitesForType(item.type)
        : [];
    const savedEntries = (typeof parseItemLinks === 'function') ? parseItemLinks(item) : [];
    const savedSiteIds = new Set(savedEntries.map(e => e.site && e.site.id).filter(Boolean));

    grid.innerHTML = sites.map((site) => {
        const isSaved = savedSiteIds.has(site.id);
        const iconUri = (typeof getSiteIconDataUri === 'function') ? getSiteIconDataUri(site) : '';
        const iconHtml = iconUri
            ? `<img src="${iconUri}" alt="${escapeHtml(site.name)}" width="15" height="15" class="mv-site-icon-img shrink-0">`
            : `<span class="mv-site-icon-fallback shrink-0">${escapeHtml(site.short)}</span>`;

        const hasSearch = typeof site.searchUrl === 'function';
        const href = hasSearch ? site.searchUrl(queryTitle) : site.homeUrl;
        const subText = isSaved
            ? '✓ Saved'
            : (hasSearch ? 'Quicksearch' : 'Homepage');
        const subCls = isSaved ? 'text-emerald-400 font-semibold' : 'text-slate-400';

        return `
            <div class="bg-slate-900 border ${isSaved ? 'border-emerald-500/40' : 'border-slate-800 hover:border-indigo-500/60'} rounded-lg px-2.5 py-2 flex items-center justify-between gap-2 transition-all">
                <a href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer"
                   title="${hasSearch ? `Search "${escapeHtml(queryTitle)}" on ${escapeHtml(site.name)}` : `Open ${escapeHtml(site.name)} homepage`}"
                   class="flex items-center gap-2 min-w-0 flex-1">
                    ${iconHtml}
                    <div class="min-w-0 flex-1">
                        <p class="text-xs font-semibold text-slate-200 truncate leading-tight">${escapeHtml(site.name)}</p>
                        <p class="text-[10px] ${subCls} truncate leading-tight">${subText}</p>
                    </div>
                </a>
                ${!readOnly ? `
                    <button type="button" data-modal-action="paste-detail-link" data-site-name="${escapeHtml(site.name)}"
                            title="Paste copied ${escapeHtml(site.name)} URL from clipboard & save"
                            class="px-1.5 py-1 bg-slate-950 hover:bg-slate-800 text-slate-400 hover:text-indigo-300 border border-slate-800 rounded text-[10px] shrink-0">
                        📋
                    </button>
                ` : ''}
            </div>
        `;
    }).join('');
}

function normalizePastedUrl(raw) {
    const s = String(raw || '').trim();
    if (!s) return '';
    if (/^https?:\/\//i.test(s)) return s;
    if (/^[a-z0-9-]+(\.[a-z0-9-]+)+([/?#].*)?$/i.test(s)) {
        return `https://${s}`;
    }
    return '';
}

async function appendLinkToActiveDetailItem(rawUrl, preferredLabel = '', forceWiki = false) {
    if (isReadOnlyVault() || !activeDetailItem) return false;
    if (isCurrentlyOffline()) {
        showToast('Offline Mode — reconnect to Tailscale to save new links.', 'info');
        return false;
    }
    const item = activeDetailItem;

    const normalized = normalizePastedUrl(rawUrl);
    const safeUrl = normalized ? sanitizeExternalUrl(normalized, '') : '';
    if (!safeUrl || !/^https?:\/\//i.test(safeUrl)) {
        showToast('Please paste a valid http(s) URL.', 'error');
        return false;
    }

    const dedupeKey = safeUrl.replace(/\/+$/, '').toLowerCase();
    const existingEntries = (typeof parseItemLinks === 'function') ? parseItemLinks(item) : [];
    if (existingEntries.some(e => e.url.replace(/\/+$/, '').toLowerCase() === dedupeKey)) {
        showToast('That link is already saved on this entry!', 'info');
        return false;
    }

    const matchedSite = (typeof matchSiteByUrl === 'function') ? matchSiteByUrl(safeUrl) : null;
    let label = String(preferredLabel || '').trim();
    if (forceWiki) {
        label = 'Wiki';
    } else if (!label) {
        if (typeof isWikiLinkEntry === 'function' && isWikiLinkEntry('', safeUrl)) {
            label = 'Wiki';
        } else if (matchedSite) {
            label = matchedSite.name;
        } else {
            try {
                const host = new URL(safeUrl).hostname.replace(/^www\./, '');
                const root = host.split('.')[0] || host;
                label = root.charAt(0).toUpperCase() + root.slice(1);
            } catch (_) {
                label = 'Link';
            }
        }
    }

    const newLine = `${label}: ${safeUrl}`;
    const existingRaw = String(item.links || '').trim();
    item.links = existingRaw ? `${existingRaw}\n${newLine}` : newLine;

    await saveItemToDB(item);
    renderDetailLinks(item);
    renderDetailLinkedIdsStrip(item);
    refreshDetailQuicksearchLinks();
    if (typeof renderSiteFilterDropdown === 'function') renderSiteFilterDropdown();
    renderApp();
    showToast(`Saved ${label} link to "${item.title}"!`, 'success');
    return true;
}

async function saveManualDetailLink(forceWiki = false) {
    if (isCurrentlyOffline()) {
        showToast('Offline Mode — reconnect to Tailscale to save new links.', 'info');
        return;
    }
    const input = document.getElementById('detail-quick-add-url');
    if (!input) return;
    const val = input.value.trim();
    if (!val) {
        input.focus();
        showToast('Paste a URL into the box first.', 'error');
        return;
    }
    const ok = await appendLinkToActiveDetailItem(val, '', forceWiki);
    if (ok) input.value = '';
}

async function pasteAndSaveDetailLink(preferredSiteName = '') {
    if (isReadOnlyVault() || !activeDetailItem) return;
    if (isCurrentlyOffline()) {
        showToast('Offline Mode — reconnect to Tailscale to save new links.', 'info');
        return;
    }
    const input = document.getElementById('detail-quick-add-url');

    let clipText = '';
    if (navigator.clipboard && typeof navigator.clipboard.readText === 'function') {
        try {
            clipText = (await navigator.clipboard.readText()).trim();
        } catch (_) {
            clipText = '';
        }
    }

    if (!clipText && input && input.value.trim()) {
        clipText = input.value.trim();
    }

    if (!clipText) {
        if (input) input.focus();
        showToast('Clipboard access blocked or empty — paste the URL into the box and click "+ Save Link".', 'info');
        return;
    }

    const matched = (typeof matchSiteByUrl === 'function') ? matchSiteByUrl(normalizePastedUrl(clipText)) : null;
    const labelToUse = matched ? matched.name : preferredSiteName;
    const ok = await appendLinkToActiveDetailItem(clipText, labelToUse, false);
    if (ok && input) input.value = '';
}

// --- INFO-ONLY ANIME ADAPTATION LOOKUP ---
function readAdaptationCache() {
    try {
        return JSON.parse(localStorage.getItem(ADAPTATION_CACHE_KEY) || '{}') || {};
    } catch (_) {
        return {};
    }
}

function writeAdaptationCache(cacheObj) {
    try {
        const keys = Object.keys(cacheObj);
        if (keys.length > 400) {
            keys
                .sort((a, b) => (cacheObj[a].checkedAt || 0) - (cacheObj[b].checkedAt || 0))
                .slice(0, keys.length - 350)
                .forEach((k) => delete cacheObj[k]);
        }
        localStorage.setItem(ADAPTATION_CACHE_KEY, JSON.stringify(cacheObj));
    } catch (_) {}
}

async function getCachedAdaptationRecord(cacheKey) {
    if (window.MVOffline && typeof window.MVOffline.getAdaptationCache === 'function') {
        const idbRec = await window.MVOffline.getAdaptationCache(cacheKey);
        if (idbRec) return idbRec;
    }
    const lsCache = readAdaptationCache();
    const lsRec = lsCache[cacheKey] || null;
    if (lsRec && window.MVOffline && typeof window.MVOffline.setAdaptationCache === 'function') {
        window.MVOffline.setAdaptationCache(cacheKey, lsRec).catch(() => {});
    }
    return lsRec;
}

async function saveCachedAdaptationRecord(cacheKey, record) {
    if (window.MVOffline && typeof window.MVOffline.setAdaptationCache === 'function') {
        await window.MVOffline.setAdaptationCache(cacheKey, record);
    }
    const lsCache = readAdaptationCache();
    lsCache[cacheKey] = record;
    writeAdaptationCache(lsCache);
}

function formatAdaptationStatus(status) {
    const map = {
        RELEASING: 'Airing Now',
        NOT_YET_RELEASED: 'Upcoming',
        FINISHED: 'Finished',
        HIATUS: 'On Hiatus',
        CANCELLED: 'Cancelled',
    };
    return map[String(status || '').toUpperCase()] || '';
}

function buildMangaUpdatesAdaptationFallback(item) {
    const note = String((item && item.adaptation_note) || '').trim();
    if (!note || !/anime\s+adaptation/i.test(note)) return null;
    const detailText = note.replace(/^anime\s+adaptation\s*/i, '').replace(/^\((.*)\)$/, '$1').trim();
    return {
        found: true,
        title: item.title || 'Anime Adaptation',
        format: 'MangaUpdates',
        statusLabel: detailText || 'Confirmed Adaptation',
        year: 0,
        episodes: 0,
    };
}

function renderAnimeAdaptationBanner(adaptation) {
    const banner = document.getElementById('detail-adaptation-banner');
    if (!banner) return;
    if (!adaptation || !adaptation.found || !adaptation.title) {
        banner.classList.add('hidden');
        banner.innerHTML = '';
        return;
    }

    const parts = [];
    if (adaptation.format) parts.push(adaptation.format);
    if (adaptation.statusLabel) parts.push(adaptation.statusLabel);
    if (adaptation.year) parts.push(String(adaptation.year));
    if (adaptation.episodes) parts.push(`${adaptation.episodes} eps`);

    banner.innerHTML = `
        <div class="flex items-center gap-2 min-w-0">
            <span class="px-2 py-0.5 rounded bg-indigo-600/30 text-indigo-300 border border-indigo-500/40 text-[10px] font-bold uppercase shrink-0">📺 Anime Adaptation</span>
            <span class="font-semibold text-slate-100 truncate">${escapeHtml(adaptation.title)}</span>
        </div>
        ${parts.length ? `<span class="text-[11px] text-indigo-300 font-medium whitespace-nowrap shrink-0">${escapeHtml(parts.join(' • '))}</span>` : ''}
    `;
    banner.classList.remove('hidden');
}

async function loadAnimeAdaptationInfo(item) {
    const banner = document.getElementById('detail-adaptation-banner');
    if (!banner) return;
    banner.classList.add('hidden');
    banner.innerHTML = '';

    if (!item || (item.type !== 'manga' && item.type !== 'novel')) return;

    const muFallback = buildMangaUpdatesAdaptationFallback(item);
    if (muFallback) {
        renderAnimeAdaptationBanner(muFallback);
    }

    const cacheKey = item.anilistId
        ? `al:${item.anilistId}`
        : `title:${String(item.title || '').trim().toLowerCase()}`;
    if (!cacheKey || cacheKey === 'title:') return;

    const itemId = item.id;
    const cached = await getCachedAdaptationRecord(cacheKey);
    if (!activeDetailItem || activeDetailItem.id !== itemId) return;

    const now = Date.now();
    if (cached) {
        const ttl = cached.found ? ADAPTATION_FOUND_TTL_MS : ADAPTATION_MISS_TTL_MS;
        if (cached.found) {
            renderAnimeAdaptationBanner(cached);
        }
        if ((now - (cached.checkedAt || 0)) < ttl) {
            return;
        }
    }

    if (typeof navigator !== 'undefined' && navigator.onLine === false) return;

    const query = `
        query ($id: Int, $search: String) {
            Media(id: $id, search: $search, type: MANGA) {
                id
                relations {
                    edges {
                        relationType
                        node {
                            id
                            type
                            format
                            status
                            episodes
                            seasonYear
                            title { english romaji }
                        }
                    }
                }
            }
        }
    `;
    const variables = item.anilistId
        ? { id: parseInt(item.anilistId, 10) }
        : { search: String(item.title || '').trim() };

    try {
        const res = await fetch('https://graphql.anilist.co', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
            body: JSON.stringify({ query, variables }),
        });
        if (!res.ok) return;
        const json = await res.json();
        const edges = (json && json.data && json.data.Media && json.data.Media.relations && json.data.Media.relations.edges) || [];

        const animeEdges = edges
            .filter(e => e && e.relationType === 'ADAPTATION' && e.node && e.node.type === 'ANIME')
            .map(e => e.node);

        const fmtRank = { TV: 1, ONA: 2, MOVIE: 3, OVA: 4, TV_SHORT: 5, SPECIAL: 6 };
        animeEdges.sort((a, b) => (fmtRank[a.format] || 99) - (fmtRank[b.format] || 99));

        const best = animeEdges[0];
        const result = best
            ? {
                found: true,
                title: (best.title && (best.title.english || best.title.romaji)) || '',
                format: best.format || '',
                statusLabel: formatAdaptationStatus(best.status),
                year: best.seasonYear || 0,
                episodes: best.episodes || 0,
                checkedAt: now,
            }
            : { found: false, checkedAt: now };

        await saveCachedAdaptationRecord(cacheKey, result);

        if (activeDetailItem && activeDetailItem.id === itemId && result.found) {
            renderAnimeAdaptationBanner(result);
        }
    } catch (_) {}
}

// --- DETAIL MODAL LIFECYCLE ---
function refreshDetailShareBadge(item) {
    const sBadge = document.getElementById('detail-shared-badge');
    const sBtnText = document.getElementById('detail-toggle-share-text');
    if (!sBadge || !sBtnText) return;
    if (item.is_shared) {
        sBadge.innerText = 'Shared';
        sBadge.className = 'px-2 py-0.5 text-xs font-bold uppercase rounded-md bg-purple-500/20 text-purple-300 border border-purple-500/30';
        sBtnText.innerText = 'Unshare';
    } else {
        sBadge.innerText = 'Private';
        sBadge.className = 'px-2 py-0.5 text-xs font-bold uppercase rounded-md bg-slate-800 text-slate-400';
        sBtnText.innerText = 'Share Title';
    }
}

async function openDetailModal(id) {
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    activeDetailItem = item;
    const readOnly = isReadOnlyVault();

    const autoLinkPanel = document.getElementById('detail-auto-link-panel');
    if (autoLinkPanel) autoLinkPanel.classList.add('hidden');

    const fallbackCover = 'https://placehold.co/200x300/1e293b/94a3b8?text=No+Cover';
    const detailImg = document.getElementById('detail-img');
    if (detailImg) {
        if (!detailImg.dataset.errorBound) {
            detailImg.dataset.errorBound = '1';
            detailImg.addEventListener('error', () => {
                if (detailImg.src !== fallbackCover) detailImg.src = fallbackCover;
            });
        }
        detailImg.src = sanitizeExternalUrl(item.thumbnail, fallbackCover);
    }

    document.getElementById('detail-title').innerText = item.title;
    const altC = document.getElementById('detail-alt-container');
    if (item.altTitles) {
        altC.classList.remove('hidden');
        document.getElementById('detail-alt-titles').innerText = item.altTitles;
    } else {
        altC.classList.add('hidden');
    }

    const onHiatus = isItemOnHiatus(item);
    const hiatusBadge = document.getElementById('detail-hiatus-badge');
    if (hiatusBadge) hiatusBadge.classList.toggle('hidden', !onHiatus);

    const unreadCnt = getItemUnreadCount(item);
    const unreadBadge = document.getElementById('detail-unread-badge');
    if (unreadBadge) {
        if (unreadCnt > 0) {
            unreadBadge.innerText = `+${unreadCnt} New (Latest: ${int(item.latest_released)})`;
            unreadBadge.classList.remove('hidden');
        } else {
            unreadBadge.classList.add('hidden');
        }
    }

    const scoreBadge = document.getElementById('detail-score-badge');
    if (scoreBadge) {
        if (!isGuestMode && int(item.score) > 0) {
            scoreBadge.innerText = `★ ${item.score} / 10`;
            scoreBadge.classList.remove('hidden');
        } else {
            scoreBadge.classList.add('hidden');
        }
    }

    renderDetailLinkedIdsStrip(item);

    const notesBox = document.getElementById('detail-notes-box');
    if (notesBox) {
        const parts = [];
        if (!isGuestMode && item.notes && item.notes.trim()) {
            parts.push(`📝 Note: ${formatNotesWithSpoilers(item.notes)}`);
        }
        if (item.adaptation_note && item.adaptation_note.trim()) {
            parts.push(`📖 Adaptation / Novel Checkpoint: ${escapeHtml(item.adaptation_note)}`);
        }
        if (item.drop_reason && item.drop_reason.trim()) {
            parts.push(`⏸️ Drop/Hold Reason: ${escapeHtml(item.drop_reason)}`);
        }
        if (parts.length > 0) {
            notesBox.innerHTML = parts.join('<br>');
            notesBox.classList.remove('hidden');
        } else {
            notesBox.classList.add('hidden');
        }
    }

    const metaDatesEl = document.getElementById('detail-history-meta');
    if (metaDatesEl) {
        const metaPills = [];
        const sBadge = formatSeasonBadge(item);
        if (sBadge) metaPills.push(`🗓️ Season: ${sBadge}`);
        if (int(item.rewatch_count) > 0) metaPills.push(`🔄 Rewatches: ${item.rewatch_count}`);
        if (item.started_at) metaPills.push(`▶️ Started: ${item.started_at}`);
        if (item.completed_at) metaPills.push(`✓ Finished: ${item.completed_at}`);
        if (item.last_consumed_at) metaPills.push(`🕒 Last Active: ${item.last_consumed_at}`);
        if (item.sync_locked || item.local_only) metaPills.push(`🔒 ${item.local_only ? 'Local-Only (Excluded from Push)' : 'Sync-Locked'}`);
        metaDatesEl.innerHTML = metaPills.map(p => `<span class="px-2 py-1 bg-slate-950 border border-slate-800 rounded text-[11px] text-slate-300">${escapeHtml(p)}</span>`).join('');
    }

    const provBox = document.getElementById('detail-provenance-box');
    if (provBox) {
        const prov = item.provenance || {};
        const provEntries = Object.entries(prov).map(([k, v]) => `${k}: ${v.source} (${v.at})`);
        if (provEntries.length > 0 && !readOnly) {
            provBox.innerHTML = `
                <div class="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                    <span>Field Provenance: <code class="text-slate-300">${escapeHtml(provEntries.join(' • '))}</code></span>
                    ${(item.anilistId || item.malId || item.mangabakaId) ? `<button type="button" data-modal-action="restore-api-field" data-item-id="${escapeHtml(item.id)}" data-field="title" class="px-2 py-0.5 bg-slate-800 hover:bg-slate-700 text-indigo-300 rounded text-[10px] font-semibold">Reset Title to API</button>` : ''}
                </div>
            `;
            provBox.classList.remove('hidden');
        } else {
            provBox.classList.add('hidden');
        }
    }

    document.getElementById('copy-title-btn').onclick = () => copyToClipboard(item.title);
    document.getElementById('detail-description').innerText = item.description || 'No description available.';
    document.getElementById('detail-type-badge').innerText = item.type === 'novel' ? 'Light / Web Novel' : item.type;
    document.getElementById('detail-status-badge').innerText = item.status;
    refreshDetailShareBadge(item);

    const detailProgEl = document.getElementById('detail-progress');
    if (detailProgEl) {
        const staleInput = detailProgEl.nextElementSibling;
        if (staleInput && staleInput.classList && staleInput.classList.contains('mv-progress-inline-input')) {
            staleInput.remove();
        }
        detailProgEl.classList.remove('hidden');
        delete detailProgEl.dataset.editing;
        detailProgEl.innerText = item.progress || 0;

        if (!readOnly) {
            detailProgEl.classList.add('mv-progress-editable', 'px-1.5');
            detailProgEl.title = 'Click to type chapter / episode number directly';
            detailProgEl.setAttribute('role', 'button');
            detailProgEl.setAttribute('tabindex', '0');
            detailProgEl.onclick = (ev) => {
                ev.stopPropagation();
                if (typeof openInlineProgressEditor === 'function') {
                    openInlineProgressEditor(detailProgEl, item.id, true);
                }
            };
            detailProgEl.onkeydown = (ev) => {
                if (ev.key === 'Enter' || ev.key === ' ') {
                    ev.preventDefault();
                    ev.stopPropagation();
                    if (typeof openInlineProgressEditor === 'function') {
                        openInlineProgressEditor(detailProgEl, item.id, true);
                    }
                }
            };
        } else {
            detailProgEl.classList.remove('mv-progress-editable', 'px-1.5');
            detailProgEl.removeAttribute('title');
            detailProgEl.removeAttribute('role');
            detailProgEl.removeAttribute('tabindex');
            detailProgEl.onclick = null;
            detailProgEl.onkeydown = null;
        }
    }

    document.getElementById('detail-total').innerText = item.total || '?';
    document.getElementById('detail-unit-label').innerText = item.progress_unit || ((item.type === 'manga' || item.type === 'novel') ? 'chapters' : 'episodes');

    document.getElementById('detail-btn-minus').onclick = () => {
        adjustProgress(item.id, -1);
        renderDetailLinks(item);
    };
    document.getElementById('detail-btn-plus').onclick = () => {
        adjustProgress(item.id, 1);
        renderDetailLinks(item);
    };

    const hiatusBtn = document.getElementById('detail-hiatus-btn');
    if (hiatusBtn) {
        hiatusBtn.classList.toggle('hidden', readOnly);
        hiatusBtn.innerText = onHiatus ? '▶️ Clear Hiatus' : '⏸️ Mark Hiatus';
        hiatusBtn.onclick = () => toggleDetailHiatusStatus(item.id);
    }

    const rewatchBtn = document.getElementById('detail-rewatch-btn');
    if (rewatchBtn) {
        rewatchBtn.classList.toggle('hidden', readOnly);
        rewatchBtn.onclick = () => startRewatchWizard(item.id);
    }

    const archiveBtn = document.getElementById('detail-archive-btn');
    if (archiveBtn) {
        archiveBtn.classList.toggle('hidden', readOnly);
        archiveBtn.innerText = item.is_archived ? 'Unsnooze' : '💤 Snooze';
        archiveBtn.onclick = () => toggleItemArchive(item.id);
    }

    const autoFindBtn = document.getElementById('detail-auto-find-btn');
    if (autoFindBtn) {
        const supportsAutoFind = ['anime', 'manga', 'novel'].includes(item.type);
        autoFindBtn.classList.toggle('hidden', readOnly || !supportsAutoFind);
    }

    document.getElementById('detail-progress-actions').classList.toggle('hidden', readOnly);
    document.getElementById('detail-delete-btn').classList.toggle('hidden', readOnly);
    document.getElementById('detail-edit-btn').classList.toggle('hidden', readOnly);

    const shareToggleBtn = document.getElementById('detail-toggle-share-btn');
    shareToggleBtn.classList.toggle('hidden', readOnly);
    shareToggleBtn.onclick = () => toggleItemShare(item.id);

    const cloneBtn = document.getElementById('detail-clone-btn');
    cloneBtn.classList.toggle('hidden', !readOnly);
    cloneBtn.onclick = () => copySharedItemToMyVault(item);

    document.getElementById('detail-genres').innerHTML = (item.genres || []).map(g => `<span class="px-2 py-1 text-xs bg-slate-950 border border-slate-800 text-slate-300 rounded">${escapeHtml(g)}</span>`).join('') || '<span class="text-xs text-slate-500">None</span>';

    renderDetailLinks(item);
    renderDetailQuicksearchSection(item);

    document.getElementById('detail-delete-btn').onclick = async () => {
        if (isCurrentlyOffline()) {
            showToast('Offline Mode — reconnect to Tailscale to delete items.', 'info');
            return;
        }
        const snapId = await deleteItemFromDB(item.id, false);
        await loadItems();
        renderApp();
        closeDetailModal();
        showToast(`Moved "${item.title}" to Trash`, 'info', snapId);
    };
    document.getElementById('detail-edit-btn').onclick = () => {
        if (isCurrentlyOffline()) {
            showToast('Offline Mode — only +/- chapter updates queue offline. Reconnect Tailscale for full edits.', 'info');
            return;
        }
        closeDetailModal();
        openEditModal(item.id);
    };

    const guardOfflineSync = (fn) => () => {
        if (isCurrentlyOffline()) {
            showToast('Offline Mode — reconnect to Tailscale to push to external trackers.', 'info');
            return;
        }
        if (typeof fn === 'function') fn(item);
    };
    document.getElementById('detail-sync-anilist-btn').onclick = guardOfflineSync(syncSingleToAniList);
    document.getElementById('detail-sync-mal-btn').onclick = guardOfflineSync(syncSingleToMAL);
    document.getElementById('detail-sync-simkl-btn').onclick = guardOfflineSync(syncSingleToSimkl);
    document.getElementById('detail-sync-trakt-btn').onclick = guardOfflineSync(syncSingleToTrakt);

    const comickBtn = document.getElementById('detail-sync-comick-btn');
    if (comickBtn) {
        const supportsComick = ['anime', 'manga', 'novel'].includes(item.type);
        comickBtn.classList.toggle('hidden', !supportsComick);
        comickBtn.onclick = guardOfflineSync(typeof syncSingleToComick === 'function' ? syncSingleToComick : null);
    }

    const mbBtn = document.getElementById('detail-sync-mangabaka-btn');
    if (mbBtn) {
        const supportsMangaBaka = ['manga', 'novel'].includes(item.type);
        mbBtn.classList.toggle('hidden', !supportsMangaBaka);
        mbBtn.onclick = guardOfflineSync(typeof syncSingleToMangaBaka === 'function' ? syncSingleToMangaBaka : null);
    }

    switchDetailTab('overview');
    document.getElementById('detail-modal').classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();

    loadAnimeAdaptationInfo(item);
}

function closeDetailModal() {
    closeModalById('detail-modal');
}

function switchDetailTab(tab) {
    ['overview', 'characters', 'staff', 'stats'].forEach(t => {
        const el = document.getElementById(`detail-tab-${t}`);
        const btn = document.getElementById(`detail-tab-btn-${t}`);
        if (t === tab) {
            if (el) el.classList.remove('hidden');
            if (btn) btn.className = "px-4 py-2.5 text-xs font-semibold text-indigo-400 border-b-2 border-indigo-500";
        } else {
            if (el) el.classList.add('hidden');
            if (btn) btn.className = "px-4 py-2.5 text-xs font-semibold text-slate-400 hover:text-white";
        }
    });
}