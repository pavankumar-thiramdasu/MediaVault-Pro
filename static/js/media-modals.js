// ============================================================================
// MediaVault Pro v6.4 — Stats, Detail, Edit Modals, Quicksearch, Wiki & Adaptation
// (static/js/media-modals.js)
// ============================================================================

const ADAPTATION_CACHE_KEY = 'mv_anime_adaptation_cache_v1';
const ADAPTATION_FOUND_TTL_MS = 14 * 24 * 60 * 60 * 1000; // 14 days
const ADAPTATION_MISS_TTL_MS = 3 * 24 * 60 * 60 * 1000;   // 3 days

let pendingEditExternalMeta = {};

function isCurrentlyOffline() {
    return typeof isOfflineMode !== 'undefined' && !!isOfflineMode;
}

// --- RICHER STATS MODAL ---
function openStatsModal() {
    const activeItems = mediaItems.filter(i => !i.is_trashed);
    document.getElementById('stat-total-anime').innerText = activeItems.filter(i => i.type === 'anime').length;
    document.getElementById('stat-total-manga').innerText = activeItems.filter(i => i.type === 'manga').length;
    if (document.getElementById('stat-total-novel')) {
        document.getElementById('stat-total-novel').innerText = activeItems.filter(i => i.type === 'novel').length;
    }
    document.getElementById('stat-total-movies').innerText = activeItems.filter(i => i.type === 'movie').length;
    document.getElementById('stat-total-tv').innerText = activeItems.filter(i => i.type === 'tv').length;

    let totalEps = 0, totalChaps = 0, totalMinutes = 0, totalRewatches = 0;
    const scoreDist = { 10: 0, 9: 0, 8: 0, 7: 0, 6: 0, 5: 0, 4: 0, 3: 0, 2: 0, 1: 0 };
    let scoredSum = 0, scoredCnt = 0;

    activeItems.forEach(i => {
        const p = int(i.progress || 0);
        const rw = int(i.rewatch_count || 0);
        totalRewatches += rw;
        const multiplier = 1 + rw;

        if (i.type === 'manga' || i.type === 'novel') {
            totalChaps += p * multiplier;
            totalMinutes += (p * multiplier) * 4;
        } else if (i.type === 'movie') {
            totalEps += p * multiplier;
            totalMinutes += (p * multiplier) * 115;
        } else {
            totalEps += p * multiplier;
            totalMinutes += (p * multiplier) * 24;
        }

        const sc = int(i.score || 0);
        if (sc >= 1 && sc <= 10) {
            scoreDist[sc] = (scoreDist[sc] || 0) + 1;
            scoredSum += sc;
            scoredCnt += 1;
        }
    });

    const totalHours = Math.round(totalMinutes / 60);
    const avgScore = scoredCnt > 0 ? (scoredSum / scoredCnt).toFixed(2) : '—';

    const deepMetricsEl = document.getElementById('stat-deep-consumption-metrics');
    if (deepMetricsEl) {
        deepMetricsEl.innerHTML = `
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Total Episodes Watched</p>
                <p class="text-lg font-bold text-indigo-400 mt-0.5">${totalEps.toLocaleString()}</p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Chapters / Vols Read</p>
                <p class="text-lg font-bold text-purple-400 mt-0.5">${totalChaps.toLocaleString()}</p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Est. Watch/Read Time</p>
                <p class="text-lg font-bold text-emerald-400 mt-0.5">${totalHours.toLocaleString()} hrs <span class="text-[10px] text-slate-400 font-normal">(${(totalHours / 24).toFixed(1)}d)</span></p>
            </div>
            <div class="bg-slate-900 p-3 rounded-xl border border-slate-800">
                <p class="text-[10px] text-slate-400 uppercase font-semibold">Avg Score • Rewatches</p>
                <p class="text-lg font-bold text-amber-400 mt-0.5">★ ${avgScore} <span class="text-[10px] text-slate-400 font-normal">• 🔄 ${totalRewatches}</span></p>
            </div>
        `;
    }

    const scoreChartEl = document.getElementById('stat-score-distribution');
    if (scoreChartEl) {
        const maxScoreBucket = Math.max(1, ...Object.values(scoreDist));
        scoreChartEl.innerHTML = [10, 9, 8, 7, 6, 5, 4, 3, 2, 1].map(star => {
            const cnt = scoreDist[star] || 0;
            const widthPct = Math.round((cnt / maxScoreBucket) * 100);
            return `
                <div class="flex items-center gap-2 text-xs">
                    <span class="w-10 text-right font-bold text-amber-400">★ ${star}</span>
                    <div class="flex-1 h-3 bg-slate-900 rounded-full overflow-hidden border border-slate-800">
                        <div class="h-full bg-gradient-to-r from-indigo-500 to-amber-400 transition-all" style="width: ${widthPct}%"></div>
                    </div>
                    <span class="w-8 text-[11px] text-slate-400 font-mono">${cnt}</span>
                </div>
            `;
        }).join('');
    }

    const stCounts = {};
    activeItems.forEach(i => { stCounts[i.status] = (stCounts[i.status] || 0) + 1; });
    document.getElementById('stat-status-breakdown').innerHTML = Object.entries(stCounts).map(([st, cnt]) => `
        <div class="bg-slate-900 p-3 rounded-lg border border-slate-800">
            <p class="text-[11px] text-slate-400">${escapeHtml(st)}</p>
            <p class="text-lg font-bold text-white mt-0.5">${cnt}</p>
        </div>
    `).join('') || '<p class="text-xs text-slate-500">No data</p>';

    const genreCounts = {};
    activeItems.forEach(i => (i.genres || []).forEach(g => { genreCounts[g] = (genreCounts[g] || 0) + 1; }));
    document.getElementById('stat-genres-breakdown').innerHTML = Object.entries(genreCounts)
        .sort((a, b) => b[1] - a[1])
        .map(([g, c]) => `<span class="px-2.5 py-1 text-xs bg-slate-900 text-slate-300 border border-slate-800 rounded-lg">${escapeHtml(g)} (${c})</span>`)
        .join('') || '<p class="text-xs text-slate-500">No genres</p>';

    document.getElementById('stats-modal').classList.remove('hidden');
}

function closeStatsModal() {
    closeModalById('stats-modal');
}

// ============================================================================
// DETAIL MODAL HELPERS: LINKS, QUICKSEARCH, WIKI & INFO-ONLY ANIME ADAPTATION
// ============================================================================

function renderDetailLinks(item) {
    const linksBox = document.getElementById('detail-links');
    if (!linksBox || !item) return;

    const entries = (typeof parseItemLinks === 'function') ? parseItemLinks(item) : [];
    if (entries.length === 0) {
        linksBox.innerHTML = '<span class="text-xs text-slate-500">No links saved yet. Use Quicksearch or paste a URL below.</span>';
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
                    <button type="button" onclick="pasteAndSaveDetailLink('${escapeJsString(site.name)}')"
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

// --- INFO-ONLY ANIME ADAPTATION LOOKUP (ANILIST + MANGAUPDATES FALLBACK) ---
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

    // Immediately show MangaUpdates anime adaptation metadata if already backfilled in SQLite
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

// --- DETAIL MODAL & EDIT MODAL ---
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

function ensureDetailComickSyncButton() {
    let btn = document.getElementById('detail-sync-comick-btn');
    if (btn) return btn;
    const malBtn = document.getElementById('detail-sync-mal-btn');
    if (!malBtn || !malBtn.parentNode) return null;
    btn = document.createElement('button');
    btn.id = 'detail-sync-comick-btn';
    btn.type = 'button';
    btn.className = 'px-2.5 py-1.5 bg-teal-600/20 hover:bg-teal-600/30 text-teal-300 border border-teal-500/40 rounded-lg text-xs font-semibold transition-all';
    btn.innerText = '↑ Comick';
    malBtn.insertAdjacentElement('afterend', btn);
    return btn;
}

function ensureDetailMangaBakaSyncButton() {
    let btn = document.getElementById('detail-sync-mangabaka-btn');
    if (btn) return btn;
    const anchor = document.getElementById('detail-sync-comick-btn') || document.getElementById('detail-sync-mal-btn');
    if (!anchor || !anchor.parentNode) return null;
    btn = document.createElement('button');
    btn.id = 'detail-sync-mangabaka-btn';
    btn.type = 'button';
    btn.className = 'px-2.5 py-1.5 bg-purple-600/20 hover:bg-purple-600/30 text-purple-300 border border-purple-500/40 rounded-lg text-xs font-semibold transition-all';
    btn.innerText = '↑ MangaBaka';
    anchor.insertAdjacentElement('afterend', btn);
    return btn;
}

async function openDetailModal(id) {
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    activeDetailItem = item;
    const readOnly = isReadOnlyVault();

    const fallbackCover = 'https://placehold.co/200x300';
    document.getElementById('detail-img').src = sanitizeExternalUrl(item.thumbnail, fallbackCover);
    document.getElementById('detail-title').innerText = item.title;
    const altC = document.getElementById('detail-alt-container');
    if (item.altTitles) {
        altC.classList.remove('hidden');
        document.getElementById('detail-alt-titles').innerText = item.altTitles;
    } else {
        altC.classList.add('hidden');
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
                    ${(item.anilistId || item.malId || item.mangabakaId) ? `<button type="button" onclick="restoreFieldToApiDefault('${escapeJsString(item.id)}', 'title')" class="px-2 py-0.5 bg-slate-800 hover:bg-slate-700 text-indigo-300 rounded text-[10px] font-semibold">Reset Title to API</button>` : ''}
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

    const comickBtn = ensureDetailComickSyncButton();
    if (comickBtn) {
        const supportsComick = ['anime', 'manga', 'novel'].includes(item.type);
        comickBtn.classList.toggle('hidden', !supportsComick);
        comickBtn.onclick = guardOfflineSync(typeof syncSingleToComick === 'function' ? syncSingleToComick : null);
    }

    const mbBtn = ensureDetailMangaBakaSyncButton();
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

// --- EDIT MODAL: MULTI-SOURCE METADATA MATCHER (ANILIST + MANGABAKA + COMICK + MANGADEX + MANGAUPDATES + MAL) ---
let editMatchCandidates = [];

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
                    <button type="button" onclick="applyEditMatchCandidate(${idx})" class="px-2.5 py-1 bg-emerald-600 hover:bg-emerald-500 !text-white rounded text-[11px] font-semibold shrink-0">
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

    // Merge alternate titles without changing your Primary Title or Links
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