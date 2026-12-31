// ============================================================================
// MediaVault Pro v7.1 — Sleek 6-Tab Detail Modal, Lazy-Loaded Rich Details,
// Synopsis <br> Cleaner, MAL-Sync Note Handler, Auto-Link Finder & Quicksearch
// (static/js/modal-detail.js)
// ============================================================================

const ADAPTATION_CACHE_KEY = 'mv_anime_adaptation_cache_v1';
const ADAPTATION_FOUND_TTL_MS = 14 * 24 * 60 * 60 * 1000;
const ADAPTATION_MISS_TTL_MS = 3 * 24 * 60 * 60 * 1000;

const DETAIL_TABS = ['overview', 'links', 'characters', 'staff', 'stats', 'provenance'];
const MALSYNC_TOKEN_RE = /,?\s*malSync::([A-Za-z0-9+/=_-]+)::/g;

let lastDetailDiscoveryResult = null;
const richDetailsMemoryCache = new Map();

// ============================================================================
// SYNOPSIS CLEANER (<br> & HTML TAG STRIPPER) + MAL-SYNC NOTE PARSER
// ============================================================================

function cleanSynopsisText(rawDesc) {
    if (!rawDesc) return 'No description available.';
    let text = String(rawDesc)
        .replace(/\r\n/g, '\n')
        .replace(/<br\s*\/?>/gi, '\n')
        .replace(/<\/p>\s*<p[^>]*>/gi, '\n\n')
        .replace(/<\/?(?:p|div|i|b|em|strong|u|span|blockquote|ul|ol|li|a)[^>]*>/gi, '')
        .replace(/&nbsp;/gi, ' ')
        .replace(/&quot;/gi, '"')
        .replace(/&#0?39;|&apos;/gi, "'")
        .replace(/&amp;/gi, '&')
        .replace(/&lt;/gi, '<')
        .replace(/&gt;/gi, '>')
        .replace(/\n{3,}/g, '\n\n')
        .trim();
    return text || 'No description available.';
}

function parseMalSyncNotes(rawNotes) {
    const raw = String(rawNotes || '');
    const tokens = [];
    let match;
    MALSYNC_TOKEN_RE.lastIndex = 0;
    while ((match = MALSYNC_TOKEN_RE.exec(raw)) !== null) {
        const b64 = match[1];
        let decodedObj = null;
        let decodedUrl = '';
        try {
            const normalizedB64 = b64.replace(/-/g, '+').replace(/_/g, '/');
            const padded = normalizedB64 + '='.repeat((4 - (normalizedB64.length % 4)) % 4);
            const decodedStr = atob(padded);
            decodedObj = JSON.parse(decodedStr);
            const candUrl = decodedObj && (decodedObj.u || decodedObj.url || '');
            if (candUrl && /^https?:\/\//i.test(String(candUrl).trim())) {
                decodedUrl = sanitizeExternalUrl(String(candUrl).trim(), '');
            }
        } catch (_) {}
        tokens.push({
            rawToken: match[0].trim(),
            decodedObj,
            decodedUrl
        });
    }

    const cleanNote = raw
        .replace(MALSYNC_TOKEN_RE, ' ')
        .replace(/\s{2,}/g, ' ')
        .replace(/^[,;\s]+|[,;\s]+$/g, '')
        .trim();

    return {
        cleanNote,
        malSyncTokens: tokens
    };
}

// ============================================================================
// LINKED-ID PILL STRIP & SAVED LINKS
// ============================================================================

function renderDetailLinkedIdsStrip(item) {
    const strip = document.getElementById('detail-linked-ids-strip');
    if (!strip || !item) return;

    const mtype = item.type || 'manga';
    const mediaPath = (mtype === 'manga' || mtype === 'novel') ? 'manga' : 'anime';
    const linksStr = String(item.links || '');
    const comickMatch = linksStr.match(/https?:\/\/(?:www\.)?comick\.(?:dev|io)\/[^\s]+/i);
    const comickUrl = comickMatch ? comickMatch[0] : (String(item.id || '').startsWith('comick-') ? 'https://comick.dev/' : '');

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
        linksBox.innerHTML = '<span class="text-xs text-slate-500">No reading/watching links saved yet. Open the <b>Links &amp; Finder</b> tab to discover or paste links.</span>';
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

// ============================================================================
// LAZY-LOADED RICH METADATA (4-CARD STRIP, CHARACTERS, STAFF, COMMUNITY STATS)
// ============================================================================

function renderDetailFourCardMeta(item, richDetails = null, loading = false) {
    const grid = document.getElementById('detail-rich-meta-grid');
    if (!grid || !item) return;

    const mtype = String(item.type || 'anime').toLowerCase();
    const d = richDetails || {};
    const pendingVal = loading ? 'Loading...' : '—';

    let cards = [];
    if (mtype === 'anime') {
        cards = [
            { label: 'DIRECTOR / CREATOR', value: d.author || pendingVal },
            { label: 'STUDIO', value: d.studio || d.artist || pendingVal },
            { label: 'COUNTRY', value: d.country ? `${d.country}${d.origin_format ? ` • ${d.origin_format}` : ''}` : pendingVal },
            { label: 'SOURCE', value: d.source_material || d.adaptation || pendingVal }
        ];
    } else if (mtype === 'manga' || mtype === 'novel') {
        const countryVal = d.country
            ? `${d.country}${d.origin_format ? ` • ${d.origin_format}` : ''}`
            : (typeof detectItemOriginFormat === 'function' ? detectItemOriginFormat(item) : pendingVal);
        const adaptVal = d.adaptation || (item.adaptation_note ? String(item.adaptation_note).trim() : '') || (loading ? 'Loading...' : 'None');
        cards = [
            { label: 'AUTHOR', value: d.author || pendingVal },
            { label: 'ARTIST', value: d.artist || pendingVal },
            { label: 'COUNTRY', value: countryVal },
            { label: 'ADAPTATION', value: adaptVal }
        ];
    } else {
        const sBadge = (typeof formatSeasonBadge === 'function') ? formatSeasonBadge(item) : '';
        cards = [
            { label: 'CATEGORY', value: mtype.toUpperCase() },
            { label: 'YEAR / SEASON', value: sBadge || '—' },
            { label: 'TOTAL', value: item.total ? `${item.total} ${getShortUnitLabel(item)}` : '—' },
            { label: 'STATUS', value: item.status || '—' }
        ];
    }

    grid.innerHTML = cards.map((c) => `
        <div class="mv-detail-meta-card">
            <p class="text-[10px] font-bold uppercase tracking-wider text-slate-500">${escapeHtml(c.label)}</p>
            <p title="${escapeHtml(c.value)}" class="text-xs sm:text-sm font-semibold text-slate-100 mt-1 truncate">${escapeHtml(c.value)}</p>
        </div>
    `).join('');
}

function renderDetailCharactersTab(details, loading = false, message = '') {
    const grid = document.getElementById('detail-characters-grid');
    if (!grid) return;

    if (loading) {
        grid.innerHTML = `<p class="col-span-full text-xs text-indigo-400 animate-pulse py-6 text-center">Loading characters from AniList / MAL...</p>`;
        return;
    }

    const chars = (details && Array.isArray(details.characters)) ? details.characters : [];
    if (chars.length === 0) {
        grid.innerHTML = `<p class="col-span-full text-xs text-slate-500 italic py-6 text-center">${escapeHtml(message || 'No character data available for this title.')}</p>`;
        return;
    }

    const fallbackAvatar = 'https://placehold.co/80x110/1e293b/94a3b8?text=Char';
    grid.innerHTML = chars.map((c) => {
        const safeImg = escapeHtml(sanitizeExternalUrl(c.image, fallbackAvatar));
        const roleCls = String(c.role || '').toUpperCase() === 'MAIN'
            ? 'bg-indigo-500/20 text-indigo-300 border-indigo-500/40'
            : 'bg-slate-800 text-slate-400 border-slate-700';
        return `
            <div class="bg-slate-950 border border-slate-800 rounded-xl p-2.5 flex items-center justify-between gap-3">
                <div class="flex items-center gap-2.5 min-w-0 flex-1">
                    <img src="${safeImg}" data-rich-avatar="1" loading="lazy" alt="${escapeHtml(c.name)}" class="w-11 h-14 object-cover rounded-lg border border-slate-800 shrink-0">
                    <div class="min-w-0 flex-1">
                        <p class="text-xs font-bold text-slate-100 truncate">${escapeHtml(c.name)}</p>
                        ${c.native_name ? `<p class="text-[10px] text-slate-500 truncate">${escapeHtml(c.native_name)}</p>` : ''}
                        <span class="inline-block mt-1 px-1.5 py-0.2 text-[9px] font-bold uppercase rounded border ${roleCls}">${escapeHtml(c.role || 'Supporting')}</span>
                    </div>
                </div>
                ${c.voice_actor ? `
                    <div class="text-right min-w-0 shrink-0 max-w-[42%]">
                        <p class="text-[10px] text-slate-400 truncate">${escapeHtml(c.voice_actor)}</p>
                        <p class="text-[9px] text-slate-500 uppercase">JP Voice</p>
                    </div>
                ` : ''}
            </div>
        `;
    }).join('');

    grid.querySelectorAll('img[data-rich-avatar]').forEach((img) => {
        img.addEventListener('error', () => { img.src = fallbackAvatar; }, { once: true });
    });
}

function renderDetailStaffTab(details, loading = false, message = '') {
    const grid = document.getElementById('detail-staff-grid');
    if (!grid) return;

    if (loading) {
        grid.innerHTML = `<p class="col-span-full text-xs text-indigo-400 animate-pulse py-6 text-center">Loading staff &amp; authors from AniList / MAL...</p>`;
        return;
    }

    const staff = (details && Array.isArray(details.staff)) ? details.staff : [];
    const studios = (details && Array.isArray(details.studios)) ? details.studios : [];

    if (staff.length === 0 && studios.length === 0) {
        grid.innerHTML = `<p class="col-span-full text-xs text-slate-500 italic py-6 text-center">${escapeHtml(message || 'No staff or author data available for this title.')}</p>`;
        return;
    }

    const fallbackAvatar = 'https://placehold.co/80x110/1e293b/94a3b8?text=Staff';
    let html = '';

    if (studios.length > 0) {
        html += `
            <div class="col-span-full bg-slate-950 border border-slate-800 rounded-xl p-3 space-y-2">
                <p class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Studios &amp; Producers</p>
                <div class="flex flex-wrap gap-1.5">
                    ${studios.map((s) => `
                        <span class="px-2.5 py-1 rounded-lg text-xs font-semibold border ${s.is_animation_studio ? 'bg-indigo-600/20 text-indigo-300 border-indigo-500/40' : 'bg-slate-900 text-slate-300 border-slate-800'}">
                            ${escapeHtml(s.name)}${s.is_main ? ' ★' : ''}
                        </span>
                    `).join('')}
                </div>
            </div>
        `;
    }

    html += staff.map((st) => {
        const safeImg = escapeHtml(sanitizeExternalUrl(st.image, fallbackAvatar));
        return `
            <div class="bg-slate-950 border border-slate-800 rounded-xl p-2.5 flex items-center gap-3">
                <img src="${safeImg}" data-rich-avatar="1" loading="lazy" alt="${escapeHtml(st.name)}" class="w-11 h-14 object-cover rounded-lg border border-slate-800 shrink-0">
                <div class="min-w-0 flex-1">
                    <p class="text-xs font-bold text-slate-100 truncate">${escapeHtml(st.name)}</p>
                    <p class="text-[11px] text-indigo-300 font-medium truncate mt-0.5">${escapeHtml(st.role || 'Creator')}</p>
                    ${st.native_name ? `<p class="text-[10px] text-slate-500 truncate">${escapeHtml(st.native_name)}</p>` : ''}
                </div>
            </div>
        `;
    }).join('');

    grid.innerHTML = html;
    grid.querySelectorAll('img[data-rich-avatar]').forEach((img) => {
        img.addEventListener('error', () => { img.src = fallbackAvatar; }, { once: true });
    });
}

function renderDetailStatsTab(details, loading = false, message = '') {
    const box = document.getElementById('detail-stats-container');
    if (!box) return;

    if (loading) {
        box.innerHTML = `<p class="text-xs text-indigo-400 animate-pulse py-6 text-center">Loading community scores &amp; rankings...</p>`;
        return;
    }

    const st = (details && details.stats) ? details.stats : null;
    const hasAnyStat = st && (
        st.mean_score > 0 ||
        st.average_score > 0 ||
        st.popularity > 0 ||
        st.favourites > 0 ||
        (st.score_distribution && st.score_distribution.length > 0)
    );

    if (!hasAnyStat) {
        box.innerHTML = `<p class="text-xs text-slate-500 italic py-6 text-center">${escapeHtml(message || 'No community statistics available for this title.')}</p>`;
        return;
    }

    const scoreVal = st.average_score || st.mean_score || 0;
    const rankings = Array.isArray(st.rankings) ? st.rankings : [];
    const scoreDist = Array.isArray(st.score_distribution) ? st.score_distribution : [];
    const statusDist = Array.isArray(st.status_distribution) ? st.status_distribution : [];

    let html = `
        <div class="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <p class="text-[10px] font-bold uppercase text-slate-400">Community Score</p>
                <p class="text-xl font-bold text-amber-400 mt-1">${scoreVal ? `${scoreVal}%` : '—'}</p>
            </div>
            <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <p class="text-[10px] font-bold uppercase text-slate-400">Mean Score</p>
                <p class="text-xl font-bold text-indigo-400 mt-1">${st.mean_score ? `${(st.mean_score / 10).toFixed(1)}/10` : '—'}</p>
            </div>
            <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <p class="text-[10px] font-bold uppercase text-slate-400">Popularity</p>
                <p class="text-xl font-bold text-emerald-400 mt-1">${st.popularity ? st.popularity.toLocaleString() : '—'}</p>
            </div>
            <div class="bg-slate-950 p-3.5 rounded-xl border border-slate-800">
                <p class="text-[10px] font-bold uppercase text-slate-400">Favourites</p>
                <p class="text-xl font-bold text-rose-400 mt-1">${st.favourites ? st.favourites.toLocaleString() : '—'}</p>
            </div>
        </div>
    `;

    if (rankings.length > 0) {
        html += `
            <div class="flex flex-wrap gap-2">
                ${rankings.map((r) => `
                    <span class="px-2.5 py-1 bg-slate-950 border border-slate-800 rounded-lg text-xs text-slate-200">
                        <b class="text-amber-400">#${int(r.rank)}</b> ${escapeHtml(r.context)}${r.year ? ` (${int(r.year)})` : ''}
                    </span>
                `).join('')}
            </div>
        `;
    }

    if (scoreDist.length > 0) {
        const maxAmt = Math.max(1, ...scoreDist.map((x) => int(x.amount)));
        html += `
            <div class="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-2">
                <p class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Score Distribution</p>
                <div class="space-y-1.5">
                    ${[...scoreDist].reverse().map((s) => {
                        const pct = Math.max(3, Math.round((int(s.amount) / maxAmt) * 100));
                        return `
                            <div class="flex items-center gap-2 text-xs">
                                <span class="w-9 text-right font-mono font-bold text-amber-300">${int(s.score)}</span>
                                <div class="flex-1 h-2.5 bg-slate-900 rounded-full overflow-hidden border border-slate-800">
                                    <div class="h-full bg-gradient-to-r from-indigo-500 to-amber-400" style="width:${pct}%"></div>
                                </div>
                                <span class="w-16 text-[10px] text-slate-400 font-mono text-right">${int(s.amount).toLocaleString()}</span>
                            </div>
                        `;
                    }).join('')}
                </div>
            </div>
        `;
    }

    if (statusDist.length > 0) {
        const statusColors = {
            CURRENT: 'text-indigo-400',
            COMPLETED: 'text-emerald-400',
            PLANNING: 'text-cyan-400',
            PAUSED: 'text-amber-400',
            DROPPED: 'text-rose-400'
        };
        html += `
            <div class="bg-slate-950 p-4 rounded-xl border border-slate-800 space-y-2">
                <p class="text-[10px] font-bold uppercase tracking-wider text-slate-400">Community Status Breakdown</p>
                <div class="grid grid-cols-2 sm:grid-cols-5 gap-2">
                    ${statusDist.map((s) => `
                        <div class="bg-slate-900 p-2.5 rounded-lg border border-slate-800">
                            <p class="text-[10px] uppercase text-slate-400">${escapeHtml(s.status)}</p>
                            <p class="text-sm font-bold ${statusColors[s.status] || 'text-white'} mt-0.5">${int(s.amount).toLocaleString()}</p>
                        </div>
                    `).join('')}
                </div>
            </div>
        `;
    }

    box.innerHTML = html;
}

async function loadDetailRichMetadata(item, force = false) {
    if (!item) return;
    const itemId = String(item.id);
    const cacheStatusEl = document.getElementById('detail-rich-cache-status');

    if (!['anime', 'manga', 'novel'].includes(item.type)) {
        renderDetailFourCardMeta(item, null, false);
        renderDetailCharactersTab(null, false, 'Characters are available for Anime, Manga, and Novels.');
        renderDetailStaffTab(null, false, 'Staff / Authors are available for Anime, Manga, and Novels.');
        renderDetailStatsTab(null, false, 'Community Stats are available for Anime, Manga, and Novels.');
        return;
    }

    if (!force && richDetailsMemoryCache.has(itemId)) {
        const cached = richDetailsMemoryCache.get(itemId);
        renderDetailFourCardMeta(item, cached.details, false);
        renderDetailCharactersTab(cached.details, false, cached.message);
        renderDetailStaffTab(cached.details, false, cached.message);
        renderDetailStatsTab(cached.details, false, cached.message);
        if (cacheStatusEl && cached.fetched_at) {
            cacheStatusEl.innerText = `Cached from ${String(cached.source || 'AniList').toUpperCase()} (${String(cached.fetched_at).slice(0, 10)})`;
        }
        return;
    }

    if (!usePythonSQLite || isCurrentlyOffline()) {
        renderDetailFourCardMeta(item, null, false);
        const offMsg = 'Offline Mode — connect to your MediaVault server once to cache Characters, Staff & Stats.';
        renderDetailCharactersTab(null, false, offMsg);
        renderDetailStaffTab(null, false, offMsg);
        renderDetailStatsTab(null, false, offMsg);
        return;
    }

    renderDetailFourCardMeta(item, null, true);
    renderDetailCharactersTab(null, true);
    renderDetailStaffTab(null, true);
    renderDetailStatsTab(null, true);

    try {
        const res = await apiFetch(
            `/api/items/${encodeURIComponent(itemId)}/rich-details?force=${force ? 'true' : 'false'}`,
            { cache: 'no-store' }
        );
        if (!res.ok) {
            throw new Error(`HTTP ${res.status}`);
        }
        const data = await res.json();
        if (!activeDetailItem || String(activeDetailItem.id) !== itemId) return;

        richDetailsMemoryCache.set(itemId, data);
        renderDetailFourCardMeta(item, data.details, false);
        renderDetailCharactersTab(data.details, false, data.message);
        renderDetailStaffTab(data.details, false, data.message);
        renderDetailStatsTab(data.details, false, data.message);

        if (cacheStatusEl) {
            if (data.available && data.fetched_at) {
                const modeLbl = data.cached ? 'SQLite cache' : 'fresh fetch';
                cacheStatusEl.innerText = `Source: ${String(data.source || 'AniList').toUpperCase()} (${modeLbl} • ${String(data.fetched_at).slice(0, 10)})`;
            } else {
                cacheStatusEl.innerText = data.message || 'No AniList / MAL rich metadata matched this entry.';
            }
        }
        if (force && data.available) {
            showToast('Refreshed Characters, Staff & Community Stats!', 'success');
        }
    } catch (_) {
        if (!activeDetailItem || String(activeDetailItem.id) !== itemId) return;
        renderDetailFourCardMeta(item, null, false);
        const errMsg = 'Could not load rich details right now. Click Refresh Rich Details in Provenance to retry.';
        renderDetailCharactersTab(null, false, errMsg);
        renderDetailStaffTab(null, false, errMsg);
        renderDetailStatsTab(null, false, errMsg);
    }
}

// ============================================================================
// OPT-IN DETAIL AUTO-LINK FINDER
// ============================================================================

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

// ============================================================================
// QUICKSEARCH & MANUAL / CLIPBOARD LINK ADD
// ============================================================================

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

// ============================================================================
// INFO-ONLY ANIME ADAPTATION LOOKUP (MANGA / NOVELS)
// ============================================================================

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

// ============================================================================
// PROVENANCE TAB RENDERING (SYNC AUDIT, EXTERNAL IDS & TUCKED MAL-SYNC NOTES)
// ============================================================================

function renderDetailProvenanceTab(item, parsedNotes, readOnly) {
    const provBox = document.getElementById('detail-provenance-box');
    const idsBox = document.getElementById('detail-provenance-ids');
    const malSyncBox = document.getElementById('detail-malsync-box');
    const malSyncHint = document.getElementById('detail-malsync-link-hint');

    if (provBox) {
        const prov = item.provenance || {};
        const provEntries = Object.entries(prov);
        const flags = [];
        if (item.sync_locked) flags.push('🔒 Sync-Locked (Protected on Pull)');
        if (item.local_only) flags.push('🛡️ Local-Only (Excluded from Push)');
        if (item.source_credit) flags.push(`📌 Source: ${item.source_credit}`);
        if (item.updated_at) flags.push(`Updated: ${String(item.updated_at).replace('T', ' ').slice(0, 19)}`);

        provBox.innerHTML = `
            <div class="flex flex-wrap items-center justify-between gap-2">
                <p class="text-xs font-bold uppercase tracking-wider text-indigo-300">Field Provenance &amp; Sync Flags</p>
                ${(!readOnly && (item.anilistId || item.malId || item.mangabakaId)) ? `
                    <button type="button" data-modal-action="restore-api-field" data-item-id="${escapeHtml(item.id)}" data-field="title" class="px-2.5 py-1 bg-slate-800 hover:bg-slate-700 text-indigo-300 rounded-lg text-[11px] font-semibold">
                        Reset Title to API
                    </button>
                ` : ''}
            </div>
            ${flags.length ? `<div class="flex flex-wrap gap-1.5 pt-1">${flags.map(f => `<span class="px-2 py-0.5 bg-slate-900 border border-slate-800 rounded text-[11px] text-slate-300">${escapeHtml(f)}</span>`).join('')}</div>` : ''}
            ${provEntries.length > 0 ? `
                <div class="grid grid-cols-1 sm:grid-cols-2 gap-1.5 pt-2">
                    ${provEntries.map(([field, info]) => `
                        <div class="bg-slate-900 px-2.5 py-1.5 rounded-lg border border-slate-800 flex items-center justify-between text-[11px]">
                            <span class="font-semibold text-slate-200 capitalize">${escapeHtml(field)}</span>
                            <span class="font-mono text-slate-400">${escapeHtml(info.source || 'manual')} • ${escapeHtml(info.at || '')}</span>
                        </div>
                    `).join('')}
                </div>
            ` : `<p class="text-xs text-slate-500 italic pt-1">No field-level provenance changes recorded yet.</p>`}
        `;
    }

    if (idsBox) {
        const idPairs = [
            ['Local ID', item.id],
            ['AniList ID', item.anilistId],
            ['MAL ID', item.malId],
            ['MangaBaka ID', item.mangabakaId],
            ['MangaUpdates ID', item.mangaupdatesId],
            ['Simkl ID', item.simklId],
            ['Trakt ID', item.traktId],
            ['TMDB ID', item.tmdbId],
            ['IMDb ID', item.imdbId],
            ['Release Checked', item.release_checked_at ? String(item.release_checked_at).slice(0, 10) : ''],
            ['MU Enriched', item.mu_enriched_at ? String(item.mu_enriched_at).slice(0, 10) : '']
        ].filter(([, val]) => val !== null && val !== undefined && String(val).trim() !== '');

        idsBox.innerHTML = `
            <p class="text-xs font-bold uppercase tracking-wider text-slate-400">Linked External IDs &amp; Timestamps</p>
            <div class="flex flex-wrap gap-2 pt-1">
                ${idPairs.map(([lbl, val]) => `
                    <span class="px-2.5 py-1 bg-slate-900 border border-slate-800 rounded-lg text-[11px] font-mono text-slate-300">
                        <span class="text-slate-500">${escapeHtml(lbl)}:</span> ${escapeHtml(String(val))}
                    </span>
                `).join('')}
            </div>
        `;
    }

    const tokens = (parsedNotes && parsedNotes.malSyncTokens) ? parsedNotes.malSyncTokens : [];
    if (malSyncBox) {
        if (tokens.length > 0) {
            malSyncBox.classList.remove('hidden');
            malSyncBox.innerHTML = `
                <details class="text-xs">
                    <summary class="cursor-pointer font-bold text-amber-300 flex items-center justify-between gap-2">
                        <span>📦 Imported MAL-Sync Metadata (${tokens.length} tucked from Notes)</span>
                        <span class="text-[10px] font-normal text-slate-400">Click to inspect</span>
                    </summary>
                    <div class="mt-2.5 space-y-2">
                        ${tokens.map((t) => `
                            <div class="bg-slate-900 p-2.5 rounded-lg border border-slate-800 space-y-1">
                                ${t.decodedUrl ? `
                                    <div class="flex items-center justify-between gap-2">
                                        <a href="${escapeHtml(t.decodedUrl)}" target="_blank" rel="noopener noreferrer" class="text-indigo-300 hover:underline font-mono truncate">${escapeHtml(t.decodedUrl)}</a>
                                        ${!readOnly ? `<button type="button" data-modal-action="save-malsync-link" data-url="${escapeHtml(t.decodedUrl)}" class="px-2 py-0.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded text-[10px] font-semibold shrink-0">+ Save Link</button>` : ''}
                                    </div>
                                ` : ''}
                                <code class="block text-[10px] text-slate-500 break-all">${escapeHtml(t.rawToken)}</code>
                            </div>
                        `).join('')}
                    </div>
                </details>
            `;
        } else {
            malSyncBox.classList.add('hidden');
            malSyncBox.innerHTML = '';
        }
    }

    if (malSyncHint) {
        const savedUrls = new Set(
            ((typeof parseItemLinks === 'function') ? parseItemLinks(item) : [])
                .map((e) => e.url.replace(/\/+$/, '').toLowerCase())
        );
        const firstNewUrl = tokens
            .map((t) => t.decodedUrl)
            .find((u) => u && !savedUrls.has(u.replace(/\/+$/, '').toLowerCase()));

        if (firstNewUrl && !readOnly) {
            malSyncHint.classList.remove('hidden');
            malSyncHint.innerHTML = `
                <div class="min-w-0 flex-1">
                    <p class="font-bold text-indigo-300">📦 URL found inside imported MAL-Sync note</p>
                    <p class="text-[11px] text-slate-400 font-mono truncate">${escapeHtml(firstNewUrl)}</p>
                </div>
                <button type="button" data-modal-action="save-malsync-link" data-url="${escapeHtml(firstNewUrl)}" class="px-3 py-1.5 bg-indigo-600 hover:bg-indigo-500 !text-white rounded-lg text-xs font-semibold shrink-0">
                    + Save to Links
                </button>
            `;
        } else {
            malSyncHint.classList.add('hidden');
            malSyncHint.innerHTML = '';
        }
    }
}

// ============================================================================
// DETAIL MODAL LIFECYCLE & 6-TAB SWITCHER
// ============================================================================

function refreshDetailShareBadge(item) {
    const sBadge = document.getElementById('detail-shared-badge');
    const sBtnText = document.getElementById('detail-toggle-share-text');
    if (!sBadge || !sBtnText) return;
    if (item.is_shared) {
        sBadge.innerText = 'Shared';
        sBadge.className = 'px-2 py-0.5 text-[10px] font-bold uppercase rounded-md bg-purple-500/20 text-purple-300 border border-purple-500/30';
        sBtnText.innerText = 'Unshare';
    } else {
        sBadge.innerText = 'Private';
        sBadge.className = 'px-2 py-0.5 text-[10px] font-bold uppercase rounded-md bg-slate-800 text-slate-400';
        sBtnText.innerText = 'Share';
    }
}

function closeDetailSyncDropdown() {
    const menu = document.getElementById('detail-sync-dropdown-menu');
    const btn = document.getElementById('detail-sync-dropdown-btn');
    if (menu) menu.classList.add('hidden');
    if (btn) btn.setAttribute('aria-expanded', 'false');
}

async function openDetailModal(id) {
    const item = mediaItems.find(i => i.id === id);
    if (!item) return;
    activeDetailItem = item;
    const readOnly = isReadOnlyVault();

    closeDetailSyncDropdown();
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
        detailImg.alt = item.title || 'Cover';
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
            unreadBadge.innerText = `+${unreadCnt} New`;
            unreadBadge.title = `Latest released: ${int(item.latest_released)}`;
            unreadBadge.classList.remove('hidden');
        } else {
            unreadBadge.classList.add('hidden');
        }
    }

    const scoreBadge = document.getElementById('detail-score-badge');
    if (scoreBadge) {
        if (!isGuestMode && int(item.score) > 0) {
            scoreBadge.innerText = `★ ${item.score}/10`;
            scoreBadge.classList.remove('hidden');
        } else {
            scoreBadge.classList.add('hidden');
        }
    }

    renderDetailLinkedIdsStrip(item);

    // Unified metadata line next to tracker pills (Season, Started, Last Active, Rewatches, Lock)
    const metaDatesEl = document.getElementById('detail-history-meta');
    const metaDivider = document.getElementById('detail-meta-divider');
    if (metaDatesEl) {
        const metaPills = [];
        const sBadge = formatSeasonBadge(item);
        if (sBadge) metaPills.push(`🗓️ ${sBadge}`);
        if (item.started_at) metaPills.push(`Started: ${item.started_at}`);
        if (item.completed_at) metaPills.push(`Finished: ${item.completed_at}`);
        if (item.last_consumed_at) metaPills.push(`Last Active: ${item.last_consumed_at}`);
        if (int(item.rewatch_count) > 0) metaPills.push(`🔄 ${item.rewatch_count}x`);
        if (item.sync_locked || item.local_only) metaPills.push(`🔒 ${item.local_only ? 'Local-Only' : 'Sync-Locked'}`);
        metaDatesEl.innerHTML = metaPills.map(p => `<span class="px-2 py-0.5 bg-slate-950/90 border border-slate-800 rounded text-[10px] text-slate-300 whitespace-nowrap">${escapeHtml(p)}</span>`).join('');
        if (metaDivider) metaDivider.classList.toggle('hidden', metaPills.length === 0);
    }

    // Parse personal notes, cleanly excluding raw malSync:: tokens from header banner
    const parsedNotes = parseMalSyncNotes(item.notes);
    const notesBox = document.getElementById('detail-notes-box');
    if (notesBox) {
        const parts = [];
        if (!isGuestMode && parsedNotes.cleanNote) {
            parts.push(`📝 ${formatNotesWithSpoilers(parsedNotes.cleanNote)}`);
        }
        if (item.adaptation_note && item.adaptation_note.trim()) {
            parts.push(`📖 Checkpoint: ${escapeHtml(item.adaptation_note)}`);
        }
        if (item.drop_reason && item.drop_reason.trim()) {
            parts.push(`⏸️ Reason: ${escapeHtml(item.drop_reason)}`);
        }
        if (parts.length > 0) {
            notesBox.innerHTML = parts.join('<br>');
            notesBox.classList.remove('hidden');
        } else {
            notesBox.classList.add('hidden');
        }
    }

    renderDetailProvenanceTab(item, parsedNotes, readOnly);

    document.getElementById('copy-title-btn').onclick = () => copyToClipboard(item.title);
    document.getElementById('detail-description').textContent = cleanSynopsisText(item.description);
    document.getElementById('detail-type-badge').innerText = item.type === 'novel' ? 'Novel' : item.type;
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
        rewatchBtn.innerText = (item.type === 'manga' || item.type === 'novel') ? '🔄 Reread' : '🔄 Rewatch';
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

    document.getElementById('detail-genres').innerHTML = (item.genres || []).map(g => `<span class="px-2.5 py-1 text-xs bg-slate-950 border border-slate-800 text-slate-300 rounded-lg">${escapeHtml(g)}</span>`).join('') || '<span class="text-xs text-slate-500">None</span>';
    
    if (typeof renderDetailCollectionsSection === 'function') renderDetailCollectionsSection(item);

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

    // Single Consolidated "Sync Tracker" Dropdown
    const syncWrap = document.getElementById('detail-sync-dropdown-wrap');
    if (syncWrap) syncWrap.classList.toggle('hidden', readOnly);

    const guardOfflineSync = (fn) => () => {
        closeDetailSyncDropdown();
        if (isCurrentlyOffline()) {
            showToast('Offline Mode — reconnect to Tailscale to push to external trackers.', 'info');
            return;
        }
        if (typeof fn === 'function') fn(item);
    };

    const aniBtn = document.getElementById('detail-sync-anilist-btn');
    if (aniBtn) {
        aniBtn.classList.toggle('hidden', !['anime', 'manga', 'novel'].includes(item.type));
        aniBtn.onclick = guardOfflineSync(typeof syncSingleToAniList === 'function' ? syncSingleToAniList : null);
    }
    const malBtn = document.getElementById('detail-sync-mal-btn');
    if (malBtn) {
        malBtn.classList.toggle('hidden', !['anime', 'manga', 'novel'].includes(item.type));
        malBtn.onclick = guardOfflineSync(typeof syncSingleToMAL === 'function' ? syncSingleToMAL : null);
    }
    const comickBtn = document.getElementById('detail-sync-comick-btn');
    if (comickBtn) {
        comickBtn.classList.toggle('hidden', !['anime', 'manga', 'novel'].includes(item.type));
        comickBtn.onclick = guardOfflineSync(typeof syncSingleToComick === 'function' ? syncSingleToComick : null);
    }
    const mbBtn = document.getElementById('detail-sync-mangabaka-btn');
    if (mbBtn) {
        mbBtn.classList.toggle('hidden', !['manga', 'novel'].includes(item.type));
        mbBtn.onclick = guardOfflineSync(typeof syncSingleToMangaBaka === 'function' ? syncSingleToMangaBaka : null);
    }
    const simklBtn = document.getElementById('detail-sync-simkl-btn');
    if (simklBtn) {
        simklBtn.classList.toggle('hidden', !['anime', 'movie', 'tv'].includes(item.type));
        simklBtn.onclick = guardOfflineSync(typeof syncSingleToSimkl === 'function' ? syncSingleToSimkl : null);
    }
    const traktBtn = document.getElementById('detail-sync-trakt-btn');
    if (traktBtn) {
        traktBtn.classList.toggle('hidden', !['movie', 'tv'].includes(item.type));
        traktBtn.onclick = guardOfflineSync(typeof syncSingleToTrakt === 'function' ? syncSingleToTrakt : null);
    }

    switchDetailTab('overview');
    document.getElementById('detail-modal').classList.remove('hidden');
    if (typeof lucide !== 'undefined') lucide.createIcons();

    loadAnimeAdaptationInfo(item);
    loadDetailRichMetadata(item, false);
}

function closeDetailModal() {
    closeDetailSyncDropdown();
    closeModalById('detail-modal');
}

function switchDetailTab(tab) {
    DETAIL_TABS.forEach(t => {
        const el = document.getElementById(`detail-tab-${t}`);
        const btn = document.getElementById(`detail-tab-btn-${t}`);
        const isActive = t === tab;
        if (el) el.classList.toggle('hidden', !isActive);
        if (btn) {
            btn.setAttribute('aria-selected', isActive ? 'true' : 'false');
            btn.className = isActive
                ? 'px-3.5 py-2.5 text-xs font-semibold text-indigo-400 border-b-2 border-indigo-500 whitespace-nowrap'
                : 'px-3.5 py-2.5 text-xs font-semibold text-slate-400 hover:text-white whitespace-nowrap';
        }
    });
}