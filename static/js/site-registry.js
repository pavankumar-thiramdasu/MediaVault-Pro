// ============================================================================
// MediaVault Pro v7.1 — Daily Site Registry (30 Sites), Smart Chapter Jump & Cards
// (static/js/site-registry.js)
// ============================================================================

(function () {
    const FALLBACK_BADGE_COLORS = [
        '#4f46e5', // indigo
        '#0891b2', // cyan
        '#059669', // emerald
        '#d97706', // amber
        '#e11d48', // rose
        '#7c3aed', // violet
        '#2563eb', // blue
        '#ea580c', // orange
        '#0d9488', // teal
        '#c026d3', // fuchsia
    ];

    function stripTrailingSlash(u) {
        return String(u || '').trim().replace(/\/+$/, '');
    }

    function stripUrlQueryAndSlash(rawUrl) {
        const s = String(rawUrl || '').trim();
        try {
            const parsed = new URL(s);
            const cleanPath = parsed.pathname.replace(/\/+$/, '');
            return `${parsed.origin}${cleanPath}`;
        } catch (e) {
            return stripTrailingSlash(s.split(/[?#]/)[0]);
        }
    }

    function extractOriginAndSlug(rawUrl, pathPrefix) {
        try {
            const parsed = new URL(rawUrl);
            const cleanPath = parsed.pathname.replace(/\/+$/, '');
            const re = new RegExp(`^/${pathPrefix}/([^/]+)$`, 'i');
            const m = cleanPath.match(re);
            if (!m) return null;
            return { origin: parsed.origin, slug: m[1] };
        } catch (e) {
            return null;
        }
    }

    function safeOrigin(rawUrl) {
        try {
            return new URL(rawUrl).origin;
        } catch (e) {
            return '';
        }
    }

    function encodeQueryPlus(q) {
        return encodeURIComponent(String(q || '').trim()).replace(/%20/g, '+');
    }

    function encodeQueryPercent(q) {
        return encodeURIComponent(String(q || '').trim());
    }

    function getFallbackBadgeColor(seedStr) {
        const s = String(seedStr || 'site').toLowerCase();
        let hash = 0;
        for (let i = 0; i < s.length; i++) {
            hash = ((hash << 5) - hash) + s.charCodeAt(i);
            hash |= 0;
        }
        return FALLBACK_BADGE_COLORS[Math.abs(hash) % FALLBACK_BADGE_COLORS.length];
    }

    // ------------------------------------------------------------------------
    // 30-Site Daily Registry (24 Manhwa/Manga + 4 Anime + 2 Both-Tab Trackers)
    // Unlisted sites saved in item.links are also supported automatically
    // with color-coded domain monogram badges.
    // ------------------------------------------------------------------------
    const DAILY_SITE_REGISTRY = [
        // === MANHWA / MANGA — DIRECT CHAPTER JUMP (16 SITES) ===
        {
            id: 'harimanga',
            name: 'Harimanga',
            short: 'HM',
            iconKey: 'harimanga',
            category: 'manga',
            domains: ['harimanga.co.uk', 'harimanga.me', 'harimanga.com'],
            homeUrl: 'https://www.harimanga.co.uk/',
            searchUrl: (q) => `https://www.harimanga.co.uk/home?s=${encodeQueryPlus(q)}&post_type=wp-manga`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter-${next}`,
        },
        {
            id: 'mangaread',
            name: 'MangaRead',
            short: 'MR',
            iconKey: 'mangaread',
            category: 'manga',
            domains: ['mangaread.org'],
            homeUrl: 'https://www.mangaread.org/',
            searchUrl: (q) => `https://www.mangaread.org/?s=${encodeQueryPlus(q)}&post_type=wp-manga`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter-${next}/`,
        },
        {
            id: 'manhuaus',
            name: 'ManhuaUS',
            short: 'MU',
            iconKey: 'manhuaus',
            category: 'manga',
            domains: ['manhuaus.com'],
            homeUrl: 'https://manhuaus.com/',
            searchUrl: (q) => `https://manhuaus.com/?s=${encodeQueryPlus(q)}&post_type=wp-manga`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter-${next}/`,
        },
        {
            id: 'vortexscans',
            name: 'VortexScans',
            short: 'VS',
            iconKey: 'vortexscans',
            category: 'manga',
            domains: ['vortexscans.org'],
            homeUrl: 'https://vortexscans.org/',
            searchUrl: (q) => `https://vortexscans.org/series?genre=&searchTerm=${encodeQueryPercent(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter-${next}`,
        },
        {
            id: 'asurascans_rip',
            name: 'AsuraScans.rip',
            short: 'AR',
            iconKey: 'asurascans',
            category: 'manga',
            domains: ['asurascans.rip'],
            homeUrl: 'https://asurascans.rip/',
            searchUrl: (q) => `https://asurascans.rip/search/?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter-${next}/`,
        },
        {
            id: 'asurascans_com',
            name: 'AsuraScans.com',
            short: 'AS',
            iconKey: 'asurascans',
            category: 'manga',
            domains: ['asurascans.com', 'asuracomic.net'],
            homeUrl: 'https://asurascans.com/',
            searchUrl: (q) => `https://asurascans.com/browse?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter/${next}`,
        },
        {
            id: 'elftoon',
            name: 'ElfToon',
            short: 'ET',
            iconKey: 'elftoon',
            category: 'manga',
            domains: ['elftoon.net'],
            homeUrl: 'https://elftoon.net/',
            searchUrl: (q) => `https://elftoon.net/search?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter/${next}`,
        },
        {
            id: 'kingofshojo',
            name: 'Kingofshojo',
            short: 'KS',
            iconKey: 'kingofshojo',
            category: 'manga',
            domains: ['kingofshojo.com'],
            homeUrl: 'https://kingofshojo.com/',
            searchUrl: (q) => `https://kingofshojo.com/?s=${encodeQueryPlus(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => {
                const info = extractOriginAndSlug(base, 'manga');
                return info ? `${safeOrigin(base)}/${info.slug}-chapter-${next}/` : base;
            },
        },
        {
            id: 'arenascan',
            name: 'Arenascan',
            short: 'AN',
            iconKey: 'arenascan',
            category: 'manga',
            domains: ['arenascan.com', 'arenascans.com'],
            homeUrl: 'https://arenascan.com/',
            searchUrl: (q) => `https://arenascan.com/?s=${encodeQueryPlus(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => {
                const info = extractOriginAndSlug(base, 'manga');
                return info ? `${safeOrigin(base)}/${info.slug}-chapter-${next}/` : base;
            },
        },
        {
            id: 'thunderscans',
            name: 'Thunderscans',
            short: 'TS',
            iconKey: 'thunderscans',
            category: 'manga',
            domains: ['en-thunderscans.com', 'thunderscans.com'],
            homeUrl: 'https://en-thunderscans.com/',
            searchUrl: (q) => `https://en-thunderscans.com/?s=${encodeQueryPlus(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => {
                const info = extractOriginAndSlug(base, 'comics');
                if (!info) return base;
                const cleanSlug = info.slug.replace(/^\d+-/, '');
                return `${safeOrigin(base)}/${cleanSlug}-chapter-${next}/`;
            },
        },
        {
            id: 'mangahub',
            name: 'MangaHub',
            short: 'MH',
            iconKey: 'mangahub',
            category: 'manga',
            domains: ['mangahub.io'],
            homeUrl: 'https://mangahub.io/',
            searchUrl: (q) => `https://mangahub.io/search?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => {
                const info = extractOriginAndSlug(base, 'manga');
                return info ? `${safeOrigin(base)}/chapter/${info.slug}/chapter-${next}` : base;
            },
        },
        {
            id: 'mgeko',
            name: 'Mgeko',
            short: 'MG',
            iconKey: 'mgeko',
            category: 'manga',
            domains: ['mgeko.cc', 'mgeko.com'],
            homeUrl: 'https://www.mgeko.cc/',
            searchUrl: (q) => `https://www.mgeko.cc/search/?search=${encodeQueryPlus(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => {
                const info = extractOriginAndSlug(base, 'manga');
                return info ? `${safeOrigin(base)}/reader/en/${info.slug}-chapter-${next}-eng-li/` : base;
            },
        },
        {
            id: 'kaynscans',
            name: 'Kaynscans',
            short: 'KY',
            iconKey: 'kaynscans',
            category: 'manga',
            domains: ['kaynscans.com'],
            homeUrl: 'https://kaynscans.com/',
            searchUrl: (q) => `https://kaynscans.com/search?q=${encodeQueryPlus(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter/${next}`,
        },
        {
            id: 'topmanhua',
            name: 'Topmanhua',
            short: 'TM',
            iconKey: 'topmanhua',
            category: 'manga',
            domains: ['topmanhua.fan', 'topmanhua.com'],
            homeUrl: 'https://www.topmanhua.fan/',
            searchUrl: (q) => `https://www.topmanhua.fan/?s=${encodeQueryPlus(q)}&post_type=wp-manga`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter-${next}`,
        },
        {
            id: 'coffeemanga',
            name: 'CoffeeManga',
            short: 'CM',
            iconKey: 'coffeemanga',
            category: 'manga',
            domains: ['coffeemanga.net', 'coffeemanga.io'],
            homeUrl: 'https://coffeemanga.net/',
            searchUrl: (q) => `https://coffeemanga.net/search?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => `${stripUrlQueryAndSlash(base)}/chapter-${next}/`,
        },
        {
            id: 'qimanga',
            name: 'Qimanga',
            short: 'QM',
            iconKey: 'qimanga',
            category: 'manga',
            domains: ['qimanga.com'],
            homeUrl: 'https://qimanga.com/',
            searchUrl: (q) => `https://qimanga.com/browse?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: true,
            buildChapterUrl: (base, next) => {
                try {
                    const parsed = new URL(base);
                    const m = parsed.pathname.replace(/\/+$/, '').match(/^\/series\/([^/]+)/i);
                    return m ? `${parsed.origin}/series/${m[1]}/chapter-${next}` : base;
                } catch (e) {
                    return base;
                }
            },
        },

        // === MANHWA / MANGA — SERIES PAGE & TRACKER REFERENCES (8 SITES) ===
        {
            id: 'comix_ws',
            name: 'Comix.ws',
            short: 'CW',
            iconKey: 'comix',
            category: 'manga',
            domains: ['comix.ws'],
            homeUrl: 'https://comix.ws/',
            searchUrl: (q) => `https://comix.ws/browse?q=${encodeQueryPercent(q)}&sort=relevance%3Adesc`,
            supportsChapterJump: false,
        },
        {
            id: 'comix_to',
            name: 'Comix.to',
            short: 'CT',
            iconKey: 'comix',
            category: 'manga',
            domains: ['comix.to'],
            homeUrl: 'https://comix.to/',
            searchUrl: (q) => `https://comix.to/browse?q=${encodeQueryPercent(q)}&sort=relevance%3Adesc`,
            supportsChapterJump: false,
        },
        {
            id: 'mangafire',
            name: 'MangaFire',
            short: 'MF',
            iconKey: 'mangafire',
            category: 'manga',
            domains: ['mangafire.to'],
            homeUrl: 'https://mangafire.to/',
            searchUrl: (q) => `https://mangafire.to/browse?keyword=${encodeQueryPlus(q)}&sort=relevance%3Adesc`,
            supportsChapterJump: false,
        },
        {
            id: 'mangadex',
            name: 'MangaDex',
            short: 'MD',
            iconKey: 'mangadex',
            category: 'manga',
            domains: ['mangadex.org'],
            homeUrl: 'https://mangadex.org/',
            searchUrl: (q) => `https://mangadex.org/search?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: false,
        },
        {
            id: 'weebcentral',
            name: 'WeebCentral',
            short: 'WC',
            iconKey: 'weebcentral',
            category: 'manga',
            domains: ['weebcentral.com'],
            homeUrl: 'https://weebcentral.com/',
            searchUrl: (q) => `https://weebcentral.com/search?display_mode=Full+Display&text=${encodeQueryPlus(q)}&sort=Best+Match&order=Descending&official=Any&anime=Any&adult=Any`,
            supportsChapterJump: false,
        },
        {
            id: 'mangabaka',
            name: 'MangaBaka',
            short: 'MB',
            iconKey: 'mangabaka',
            category: 'manga',
            domains: ['mangabaka.org', 'mangabaka.dev'],
            homeUrl: 'https://mangabaka.org/',
            searchUrl: (q) => `https://mangabaka.org/search?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: false,
        },
        {
            id: 'mangaupdates',
            name: 'MangaUpdates',
            short: 'BA',
            iconKey: 'mangaupdates',
            category: 'manga',
            domains: ['mangaupdates.com', 'baka-updates.com'],
            homeUrl: 'https://www.mangaupdates.com/',
            searchUrl: (q) => `https://www.mangaupdates.com/site/search/result?search=${encodeQueryPlus(q)}`,
            supportsChapterJump: false,
        },
        {
            id: 'myanimelist',
            name: 'MyAnimeList',
            short: 'MAL',
            iconKey: 'myanimelist',
            category: 'both',
            domains: ['myanimelist.net'],
            homeUrl: 'https://myanimelist.net/',
            searchUrl: (q) => `https://myanimelist.net/search/all?q=${encodeQueryPercent(q)}&cat=all`,
            animeSearchUrl: (q) => `https://myanimelist.net/anime.php?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: false,
        },

        // === TRACKER / REFERENCE — BOTH MANGA & ANIME (2 SITES) ===
        {
            id: 'comick',
            name: 'Comick',
            short: 'CK',
            iconKey: 'comick',
            category: 'both',
            domains: ['comick.dev', 'comick.io'],
            homeUrl: 'https://comick.dev/',
            searchUrl: (q) => `https://comick.dev/search?q=${encodeQueryPercent(q)}`,
            animeSearchUrl: (q) => `https://comick.dev/search?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: false,
        },
        {
            id: 'anilist',
            name: 'AniList',
            short: 'AL',
            iconKey: 'anilist',
            category: 'both',
            domains: ['anilist.co'],
            homeUrl: 'https://anilist.co/',
            searchUrl: (q) => `https://anilist.co/search/manga?search=${encodeQueryPercent(q)}`,
            animeSearchUrl: (q) => `https://anilist.co/search/anime?search=${encodeQueryPercent(q)}`,
            supportsChapterJump: false,
        },

        // === ANIME — SERIES PAGE ONLY (4 SITES) ===
        {
            id: 'anidoor',
            name: 'Anidoor',
            short: 'AD',
            iconKey: 'anidoor',
            category: 'anime',
            domains: ['anidoor.me'],
            homeUrl: 'https://anidoor.me/home/',
            searchUrl: (q) => `https://anidoor.me/browse/?q=${encodeQueryPercent(q)}`,
            supportsChapterJump: false,
        },
        {
            id: 'animenexus',
            name: 'Anime Nexus',
            short: 'NX',
            iconKey: 'animenexus',
            category: 'anime',
            domains: ['anime.nexus'],
            homeUrl: 'https://anime.nexus/',
            searchUrl: null,
            supportsChapterJump: false,
        },
        {
            id: 'anikage',
            name: 'Anikage',
            short: 'AK',
            iconKey: 'anikage',
            category: 'anime',
            domains: ['anikage.cc'],
            homeUrl: 'https://anikage.cc/',
            searchUrl: (q) => `https://anikage.cc/browse?search=${encodeQueryPercent(q)}`,
            supportsChapterJump: false,
        },
        {
            id: 'anix',
            name: 'Anix',
            short: 'AX',
            iconKey: 'anix',
            category: 'anime',
            domains: ['anix.com.pl'],
            homeUrl: 'https://anix.com.pl/',
            searchUrl: (q) => `https://anix.com.pl/?s=${encodeQueryPlus(q)}`,
            supportsChapterJump: false,
        },
    ];

    function normalizeHost(rawUrl) {
        try {
            return new URL(rawUrl).hostname.toLowerCase().replace(/^www\./, '');
        } catch (e) {
            return '';
        }
    }

    function matchSiteByUrl(rawUrl) {
        const host = normalizeHost(rawUrl);
        if (!host) return null;
        return DAILY_SITE_REGISTRY.find((s) =>
            s.domains.some((d) => host === d || host.endsWith('.' + d))
        ) || null;
    }

    function getSiteIconDataUri(siteOrKey) {
        const icons = window.SITE_ICONS || {};
        if (!siteOrKey) return '';
        const key = typeof siteOrKey === 'string' ? siteOrKey : siteOrKey.iconKey;
        return (key && icons[key]) ? icons[key] : '';
    }

    function isWikiLinkEntry(label, rawUrl) {
        const l = String(label || '').trim().toLowerCase();
        const host = normalizeHost(rawUrl);
        if (l === 'wiki' || l.startsWith('wiki ') || l.endsWith(' wiki') || l.includes('fandom')) return true;
        return (
            host.endsWith('fandom.com') ||
            host.endsWith('wiki.gg') ||
            host.endsWith('wikipedia.org') ||
            host.endsWith('miraheze.org')
        );
    }

    function deriveFallbackLabel(rawUrl) {
        const host = normalizeHost(rawUrl);
        if (!host) return 'Site';
        const parts = host.split('.').filter(Boolean);
        const root = parts.length >= 2 ? parts[0] : host;
        return root.charAt(0).toUpperCase() + root.slice(1);
    }

    function deriveShortLetters(label) {
        const words = String(label || '').trim().split(/[\s._-]+/).filter(Boolean);
        if (words.length >= 2) {
            return (words[0][0] + words[1][0]).toUpperCase();
        }
        const clean = String(label || 'LK').replace(/[^a-zA-Z0-9]/g, '');
        if (!clean) return 'LK';
        return clean.slice(0, 2).toUpperCase();
    }

    function normalizeCandidateUrl(raw) {
        const s = String(raw || '').trim();
        if (!s) return '';
        if (/^https?:\/\//i.test(s)) return s;
        if (/^[a-z0-9-]+(\.[a-z0-9-]+)+([/?#].*)?$/i.test(s)) {
            return `https://${s}`;
        }
        return '';
    }

    // Splits raw links across real newlines, literal escaped "\n", AND
    // multiple URLs on the same line (even with zero spaces between them).
    function splitRawLinkChunks(raw) {
        const normalizedText = String(raw || '').trim().replace(/\\r\\n|\\n/g, '\n');
        if (!normalizedText) return [];

        const chunks = [];
        normalizedText.split(/\r?\n/).forEach((rawLine) => {
            const line = rawLine.trim();
            if (!line) return;

            const urlMatches = Array.from(line.matchAll(/https?:\/\//gi));
            if (urlMatches.length <= 1) {
                chunks.push(line);
                return;
            }

            const splitStarts = [0];
            for (let idx = 1; idx < urlMatches.length; idx++) {
                const urlStart = urlMatches[idx].index;
                const prevUrlStart = urlMatches[idx - 1].index;
                const between = line.slice(prevUrlStart, urlStart);

                if (/[?&][a-zA-Z0-9_.-]+=$/.test(between)) {
                    continue;
                }

                const delimLabelM = between.match(/[\s,;|]+([A-Za-z][A-Za-z0-9 ._-]{1,28})\s*:\s*$/);
                if (delimLabelM) {
                    const labelOffset = between.length - delimLabelM[0].length + delimLabelM[0].indexOf(delimLabelM[1]);
                    const candStart = prevUrlStart + labelOffset;
                    if (candStart > splitStarts[splitStarts.length - 1]) {
                        splitStarts.push(candStart);
                        continue;
                    }
                }

                const camelLabelM = between.match(/([a-z0-9/_-])([A-Z][A-Za-z0-9 ._-]{1,28})\s*:\s*$/);
                if (camelLabelM) {
                    const candStart = prevUrlStart + camelLabelM.index + 1;
                    if (candStart > splitStarts[splitStarts.length - 1]) {
                        splitStarts.push(candStart);
                        continue;
                    }
                }

                if (urlStart > splitStarts[splitStarts.length - 1]) {
                    splitStarts.push(urlStart);
                }
            }

            for (let sIdx = 0; sIdx < splitStarts.length; sIdx++) {
                const startPos = splitStarts[sIdx];
                const endPos = (sIdx + 1 < splitStarts.length) ? splitStarts[sIdx + 1] : line.length;
                const piece = line.slice(startPos, endPos).replace(/^[ \t\r\n,;|]+|[ \t\r\n,;|]+$/g, '');
                if (piece) chunks.push(piece);
            }
        });

        return chunks;
    }

    function parseItemLinks(item) {
        const raw = String((item && item.links) || '');
        if (!raw.trim()) return [];
        const seen = new Set();
        const parsed = [];

        splitRawLinkChunks(raw).forEach((trimmed) => {
            if (!trimmed) return;

            let label = '';
            let candidateUrl = trimmed;

            const httpIdx = trimmed.search(/https?:\/\//i);
            if (httpIdx > 0) {
                const prefix = trimmed.slice(0, httpIdx).replace(/[:\-\s]+$/, '').trim();
                label = prefix;
                candidateUrl = trimmed.slice(httpIdx).trim();
            } else if (httpIdx === -1) {
                const colonIdx = trimmed.indexOf(':');
                if (colonIdx > 0) {
                    const maybeDomain = trimmed.slice(colonIdx + 1).trim();
                    if (normalizeCandidateUrl(maybeDomain)) {
                        label = trimmed.slice(0, colonIdx).trim();
                        candidateUrl = maybeDomain;
                    }
                }
            }

            const normalized = normalizeCandidateUrl(candidateUrl);
            if (!normalized) return;

            const safeUrl = (typeof sanitizeExternalUrl === 'function')
                ? sanitizeExternalUrl(normalized, '')
                : normalized;
            if (!safeUrl || !/^https?:\/\//i.test(safeUrl)) return;

            const dedupeKey = safeUrl.replace(/\/+$/, '').toLowerCase();
            if (seen.has(dedupeKey)) return;
            seen.add(dedupeKey);

            const site = matchSiteByUrl(safeUrl);
            const host = normalizeHost(safeUrl);
            const finalLabel = label || (site ? site.name : deriveFallbackLabel(safeUrl));
            const isWiki = isWikiLinkEntry(finalLabel, safeUrl);

            parsed.push({
                label: finalLabel,
                url: safeUrl,
                host,
                site,
                siteKey: site ? site.id : `host:${host || finalLabel.toLowerCase()}`,
                siteName: site ? site.name : finalLabel,
                iconUri: site ? getSiteIconDataUri(site) : '',
                short: site ? site.short : deriveShortLetters(finalLabel),
                badgeColor: getFallbackBadgeColor(host || finalLabel),
                isWiki,
            });
        });

        return parsed;
    }

    function resolveSiteJumpUrl(item, entry) {
        const baseUrl = entry.url;
        const prog = Math.max(0, parseInt(item && item.progress, 10) || 0);
        const nextNum = prog + 1;

        if (baseUrl.includes('{next}') || baseUrl.includes('{progress}')) {
            const resolved = baseUrl
                .replace(/\{next\}/g, String(nextNum))
                .replace(/\{progress\}/g, String(prog));
            return {
                href: resolved,
                isChapterJump: baseUrl.includes('{next}'),
                targetChapter: nextNum,
                tooltip: `${entry.label} • Open Ch. ${nextNum}`,
            };
        }

        if (prog <= 0) {
            return {
                href: baseUrl,
                isChapterJump: false,
                targetChapter: 0,
                tooltip: `${entry.label} • Main Page`,
            };
        }

        const isManga = item && item.type === 'manga';
        if (isManga && entry.site && entry.site.supportsChapterJump && typeof entry.site.buildChapterUrl === 'function') {
            const built = entry.site.buildChapterUrl(baseUrl, nextNum);
            const jumped = built && built !== baseUrl;
            return {
                href: built || baseUrl,
                isChapterJump: jumped,
                targetChapter: jumped ? nextNum : 0,
                tooltip: jumped ? `${entry.label} • Jump to Ch. ${nextNum}` : `${entry.label} • Main Page`,
            };
        }

        return {
            href: baseUrl,
            isChapterJump: false,
            targetChapter: 0,
            tooltip: entry.isWiki ? `${entry.label} (Wiki)` : `${entry.label} • Open Site`,
        };
    }

    function renderIconVisualHtml(entry, sizePx = 15) {
        if (entry.iconUri) {
            return `<img src="${entry.iconUri}" alt="${escapeHtml(entry.label)}" width="${sizePx}" height="${sizePx}" class="mv-site-icon-img" loading="lazy">`;
        }
        if (entry.isWiki) {
            return `<span class="mv-site-icon-fallback mv-site-icon-wiki">W</span>`;
        }
        const bg = entry.badgeColor || '#475569';
        return `<span class="mv-site-icon-fallback" style="background:${bg};">${escapeHtml(entry.short)}</span>`;
    }

    function renderCardSiteLinks(item) {
        if (!item) return '';
        if (item.type !== 'manga' && item.type !== 'anime' && item.type !== 'novel') return '';

        const allEntries = parseItemLinks(item).filter((e) => !e.isWiki);
        if (allEntries.length === 0) return '';

        const safeItemId = escapeHtml(item.id);
        const showOverflow = allEntries.length > 3;
        const visible = showOverflow ? allEntries.slice(0, 2) : allEntries;
        const overflowCount = allEntries.length - visible.length;

        const pillsHtml = visible.map((entry) => {
            const target = resolveSiteJumpUrl(item, entry);
            const jumpClass = target.isChapterJump ? 'mv-site-pill-jump' : '';
            return `<a href="${escapeHtml(target.href)}" target="_blank" rel="noopener noreferrer" ` +
                `title="${escapeHtml(target.tooltip)}" aria-label="${escapeHtml(target.tooltip)}" ` +
                `class="mv-site-pill ${jumpClass}">` +
                `${renderIconVisualHtml(entry, 15)}` +
                `</a>`;
        }).join('');

        const overflowBtn = showOverflow
            ? `<button type="button" class="mv-site-pill mv-site-more-btn" ` +
              `data-site-popover-item="${safeItemId}" ` +
              `title="Show all ${allEntries.length} site links" ` +
              `aria-label="Show all ${allEntries.length} site links">+${overflowCount}</button>`
            : '';

        return `<div class="mv-card-links no-click" data-card-links-id="${safeItemId}">${pillsHtml}${overflowBtn}</div>`;
    }

    // ------------------------------------------------------------------------
    // Floating Portal Popover for 4+ Links (Hover on Desktop + Tap on Mobile)
    // ------------------------------------------------------------------------
    let popoverEl = null;
    let popoverHideTimer = null;
    let activePopoverAnchor = null;

    function ensurePopoverEl() {
        if (popoverEl) return popoverEl;
        popoverEl = document.createElement('div');
        popoverEl.id = 'mv-site-popover-portal';
        popoverEl.className = 'mv-site-popover hidden';
        popoverEl.addEventListener('mouseenter', () => clearTimeout(popoverHideTimer));
        popoverEl.addEventListener('mouseleave', () => scheduleHidePopover(260));
        popoverEl.addEventListener('click', (e) => e.stopPropagation());
        popoverEl.addEventListener('wheel', (e) => e.stopPropagation(), { passive: true });
        document.body.appendChild(popoverEl);
        return popoverEl;
    }

    function hideSiteLinksPopover() {
        clearTimeout(popoverHideTimer);
        if (popoverEl) popoverEl.classList.add('hidden');
        activePopoverAnchor = null;
    }

    function scheduleHidePopover(delayMs = 280) {
        clearTimeout(popoverHideTimer);
        popoverHideTimer = setTimeout(hideSiteLinksPopover, delayMs);
    }

    function openSiteLinksPopover(anchorEl, itemId) {
        if (!anchorEl || typeof mediaItems === 'undefined') return;
        const item = mediaItems.find((i) => i.id === itemId);
        if (!item) return;

        const entries = parseItemLinks(item).filter((e) => !e.isWiki);
        if (entries.length === 0) return;

        const el = ensurePopoverEl();
        clearTimeout(popoverHideTimer);
        activePopoverAnchor = anchorEl;

        const prog = Math.max(0, parseInt(item.progress, 10) || 0);
        const headerText = (item.type === 'manga' && prog > 0)
            ? `Direct Links (Next: Ch. ${prog + 1})`
            : `Direct Site Links (${entries.length})`;

        el.innerHTML = `
            <div class="mv-site-popover-header">${escapeHtml(headerText)}</div>
            <div class="mv-site-popover-list">
                ${entries.map((entry) => {
                    const target = resolveSiteJumpUrl(item, entry);
                    const subBadge = target.isChapterJump
                        ? `<span class="mv-site-popover-ch">Ch.${target.targetChapter}</span>`
                        : `<span class="mv-site-popover-main">Site</span>`;
                    return `<a href="${escapeHtml(target.href)}" target="_blank" rel="noopener noreferrer" ` +
                        `class="mv-site-popover-row" title="${escapeHtml(target.tooltip)}">` +
                        `<span class="mv-site-popover-left">${renderIconVisualHtml(entry, 15)}<span class="truncate">${escapeHtml(entry.label)}</span></span>` +
                        `${subBadge}` +
                        `</a>`;
                }).join('')}
            </div>
        `;

        el.classList.remove('hidden');

        const rect = anchorEl.getBoundingClientRect();
        const popW = el.offsetWidth || 215;
        const popH = el.offsetHeight || 160;
        let left = rect.right - popW;
        if (left < 8) left = 8;
        if (left + popW > window.innerWidth - 8) left = window.innerWidth - popW - 8;

        let top = rect.top - popH - 4;
        if (top < 8) top = rect.bottom + 4;

        el.style.left = `${Math.round(left)}px`;
        el.style.top = `${Math.round(top)}px`;
    }

    function toggleSiteLinksPopover(anchorEl, itemId) {
        if (popoverEl && !popoverEl.classList.contains('hidden') && activePopoverAnchor === anchorEl) {
            hideSiteLinksPopover();
            return;
        }
        openSiteLinksPopover(anchorEl, itemId);
    }

    function refreshCardSiteLinksForItem(item) {
        if (!item) return;
        const containers = document.querySelectorAll('[data-card-links-id]');
        containers.forEach((el) => {
            if (el.getAttribute('data-card-links-id') === String(item.id)) {
                const wrapper = document.createElement('div');
                wrapper.innerHTML = renderCardSiteLinks(item);
                if (wrapper.firstElementChild) {
                    el.replaceWith(wrapper.firstElementChild);
                }
            }
        });
    }

    // ------------------------------------------------------------------------
    // Show / Hide Password Eye Toggle & Site Popover (CSP-Safe Delegated Handler)
    // ------------------------------------------------------------------------
    function setPasswordToggleState(btn, reveal) {
        const targetId = btn.getAttribute('data-toggle-password');
        const input = targetId ? document.getElementById(targetId) : null;
        if (!input) return;

        input.type = reveal ? 'text' : 'password';
        btn.setAttribute('aria-pressed', reveal ? 'true' : 'false');
        btn.setAttribute('aria-label', reveal ? 'Hide password' : 'Show password');

        const openIcon = btn.querySelector('.mv-pw-eye-open');
        const closedIcon = btn.querySelector('.mv-pw-eye-closed');
        if (openIcon) openIcon.classList.toggle('hidden', reveal);
        if (closedIcon) closedIcon.classList.toggle('hidden', !reveal);
    }

    function resetPasswordToggles() {
        document.querySelectorAll('[data-toggle-password]').forEach((btn) => {
            setPasswordToggleState(btn, false);
        });
    }

    document.addEventListener('click', (e) => {
        const pwBtn = e.target.closest('[data-toggle-password]');
        if (pwBtn) {
            e.preventDefault();
            const targetId = pwBtn.getAttribute('data-toggle-password');
            const input = targetId ? document.getElementById(targetId) : null;
            if (input) {
                setPasswordToggleState(pwBtn, input.type === 'password');
            }
            return;
        }

        const popBtn = e.target.closest('[data-site-popover-item]');
        if (popBtn) {
            e.stopPropagation();
            const itemId = popBtn.getAttribute('data-site-popover-item');
            if (itemId) toggleSiteLinksPopover(popBtn, itemId);
            return;
        }

        if (!popoverEl || popoverEl.classList.contains('hidden')) return;
        if (!e.target.closest('#mv-site-popover-portal') && !e.target.closest('[data-site-popover-item]')) {
            hideSiteLinksPopover();
        }
    });

    document.addEventListener('mouseover', (e) => {
        const btn = e.target.closest('[data-site-popover-item]');
        if (btn && window.matchMedia('(hover: hover)').matches) {
            openSiteLinksPopover(btn, btn.getAttribute('data-site-popover-item'));
        }
    });

    document.addEventListener('mouseout', (e) => {
        const btn = e.target.closest('[data-site-popover-item]');
        if (btn && window.matchMedia('(hover: hover)').matches) {
            scheduleHidePopover(300);
        }
    });

    window.addEventListener('scroll', (e) => {
        if (!popoverEl || popoverEl.classList.contains('hidden')) return;
        if (e.target && popoverEl.contains(e.target)) return;
        hideSiteLinksPopover();
    }, { passive: true, capture: true });

    window.addEventListener('resize', hideSiteLinksPopover, { passive: true });

    function getQuicksearchSitesForType(mediaType) {
        if (mediaType === 'anime') {
            return DAILY_SITE_REGISTRY
                .filter((s) => s.category === 'anime' || s.category === 'both')
                .map((s) => (s.category === 'both' && typeof s.animeSearchUrl === 'function')
                    ? { ...s, searchUrl: s.animeSearchUrl }
                    : s);
        }
        if (mediaType === 'manga' || mediaType === 'novel') {
            return DAILY_SITE_REGISTRY.filter((s) => s.category === 'manga' || s.category === 'both');
        }
        return [];
    }

    function getRegistrySitesForMediaType(mediaType) {
        if (mediaType === 'anime') {
            return DAILY_SITE_REGISTRY.filter((s) => s.category === 'anime' || s.category === 'both');
        }
        if (mediaType === 'manga' || mediaType === 'novel') {
            return DAILY_SITE_REGISTRY.filter((s) => s.category === 'manga' || s.category === 'both');
        }
        return [];
    }

    function buildWikiQuicksearchUrl(titleQuery) {
        const q = encodeQueryPlus(`${String(titleQuery || '').trim()} fandom wiki`);
        return `https://www.google.com/search?q=${q}`;
    }

    window.DAILY_SITE_REGISTRY = DAILY_SITE_REGISTRY;
    window.matchSiteByUrl = matchSiteByUrl;
    window.getSiteIconDataUri = getSiteIconDataUri;
    window.isWikiLinkEntry = isWikiLinkEntry;
    window.parseItemLinks = parseItemLinks;
    window.resolveSiteJumpUrl = resolveSiteJumpUrl;
    window.renderIconVisualHtml = renderIconVisualHtml;
    window.renderCardSiteLinks = renderCardSiteLinks;
    window.refreshCardSiteLinksForItem = refreshCardSiteLinksForItem;
    window.openSiteLinksPopover = openSiteLinksPopover;
    window.toggleSiteLinksPopover = toggleSiteLinksPopover;
    window.hideSiteLinksPopover = hideSiteLinksPopover;
    window.getQuicksearchSitesForType = getQuicksearchSitesForType;
    window.getRegistrySitesForMediaType = getRegistrySitesForMediaType;
    window.buildWikiQuicksearchUrl = buildWikiQuicksearchUrl;
    window.resetPasswordToggles = resetPasswordToggles;
})();