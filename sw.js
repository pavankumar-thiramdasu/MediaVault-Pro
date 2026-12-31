// ============================================================================
// MediaVault Pro v7.1 — Network-First PWA Shell + Cover Artwork Cache Worker
// (sw.js)
// ============================================================================
// - Shell Assets: Network-First with a 3.5s Tailscale timeout fallback so
//   mobile PWA launches open instantly from cache when your PC is off.
// - Cover Artwork: Cache-First (supports proxied MangaDex covers at
//   /cover-proxy and opaque cross-origin AniList/MAL/TMDB images), capped at 450.
// - Security: NEVER caches /api/*, /quick-link, OAuth callbacks, or non-GET requests.
// ============================================================================

const SHELL_CACHE_VERSION = 'mediavault-shell-v7.1';
const COVER_CACHE_VERSION = 'mediavault-covers-v7.1';
const MAX_COVER_ENTRIES = 450;
const SHELL_FETCH_TIMEOUT_MS = 3500;
const COVER_FETCH_TIMEOUT_MS = 10000;

const STATIC_SHELL_ASSETS = [
    '/',
    '/index.html',
    '/manifest.json',
    '/icon.svg',
    '/static/tailwind-built.css',
    '/static/styles.css',
    '/static/vendor/lucide.min.js',
    '/static/vendor/xlsx.full.min.js',
    '/static/vendor/qrcode.min.js',
    '/static/modals-account.html',
    '/static/modals-vault.html',
    '/static/js/offline-store.js',
    '/static/js/api.js',
    '/static/js/site-icons.js',
    '/static/js/site-registry.js',
    '/static/js/notifications.js',
    '/static/js/account.js',
    '/static/js/catalog.js',
    '/static/js/sync.js',
    '/static/js/media-data.js',
    '/static/js/modal-stats.js',
    '/static/js/modal-detail.js',
    '/static/js/modal-edit.js',
    '/static/js/media-filters.js',
    '/static/js/media-cards.js',
    '/static/js/palette-smartlists.js',
    '/static/js/today.js',
    '/static/js/collections.js',
    '/static/js/media-actions.js',
    '/static/js/external-share.js'
];

const ALLOWLIST_SET = new Set(STATIC_SHELL_ASSETS);

function fetchWithTimeout(request, timeoutMs) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    return fetch(request, { signal: controller.signal }).finally(() => clearTimeout(timer));
}

function fetchImageWithRaceTimeout(request, timeoutMs) {
    return new Promise((resolve, reject) => {
        const timer = setTimeout(() => reject(new Error('Cover fetch timeout')), timeoutMs);
        fetch(request).then(
            (resp) => {
                clearTimeout(timer);
                resolve(resp);
            },
            (err) => {
                clearTimeout(timer);
                reject(err);
            }
        );
    });
}

function isMangaDexCoverUrl(rawUrl) {
    try {
        const parsed = new URL(rawUrl);
        return parsed.hostname.toLowerCase() === 'uploads.mangadex.org' && parsed.pathname.startsWith('/covers/');
    } catch (_) {
        return false;
    }
}

function isCacheableCoverRequest(req, url) {
    if (url.pathname.startsWith('/api/') || url.pathname === '/quick-link') return false;
    if (url.hostname === 'placehold.co') return false;
    if (url.protocol !== 'https:' && url.protocol !== 'http:') return false;

    if (url.origin === self.location.origin && url.pathname === '/cover-proxy') return true;
    if (req.destination === 'image') return true;
    return /\.(?:jpe?g|png|webp|avif|gif)(?:\?.*)?$/i.test(url.pathname);
}

async function trimCoverCacheIfNeeded(cache) {
    try {
        const keys = await cache.keys();
        if (keys.length <= MAX_COVER_ENTRIES) return;
        const overflow = keys.length - MAX_COVER_ENTRIES;
        await Promise.all(keys.slice(0, overflow).map((k) => cache.delete(k)));
    } catch (_) {}
}

async function precacheCoverUrls(urls) {
    if (!Array.isArray(urls) || urls.length === 0) return;
    try {
        const cache = await caches.open(COVER_CACHE_VERSION);
        const batchSize = 6;
        for (let i = 0; i < urls.length; i += batchSize) {
            const slice = urls.slice(i, i + batchSize);
            await Promise.all(
                slice.map(async (rawUrl) => {
                    try {
                        const isMd = isMangaDexCoverUrl(rawUrl);
                        const cacheUrl = isMd
                            ? `${self.location.origin}/cover-proxy?url=${encodeURIComponent(rawUrl)}`
                            : rawUrl;
                        const existing = await cache.match(cacheUrl);
                        if (existing) return;

                        const req = isMd
                            ? new Request(cacheUrl, { credentials: 'same-origin' })
                            : new Request(cacheUrl, {
                                mode: 'no-cors',
                                credentials: 'omit',
                                referrerPolicy: 'no-referrer'
                            });
                        const resp = await fetchWithTimeout(req, 8000);
                        if (resp && (resp.status === 200 || resp.type === 'opaque')) {
                            await cache.put(cacheUrl, resp);
                        }
                    } catch (_) {}
                })
            );
        }
        await trimCoverCacheIfNeeded(cache);
    } catch (_) {}
}

self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(SHELL_CACHE_VERSION).then((cache) => {
            return Promise.all(
                STATIC_SHELL_ASSETS.map((assetPath) =>
                    cache.add(assetPath).catch(() => {})
                )
            );
        }).then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', (event) => {
    const validCaches = new Set([SHELL_CACHE_VERSION, COVER_CACHE_VERSION]);
    event.waitUntil(
        caches.keys().then((keys) => {
            return Promise.all(
                keys.map((key) => {
                    if (!validCaches.has(key)) {
                        return caches.delete(key);
                    }
                })
            );
        }).then(() => self.clients.claim())
    );
});

self.addEventListener('message', (event) => {
    const msg = event.data || {};
    if (msg.type === 'SKIP_WAITING') {
        self.skipWaiting();
    } else if (msg.type === 'CLEAR_COVER_CACHE') {
        event.waitUntil(caches.delete(COVER_CACHE_VERSION).catch(() => {}));
    } else if (msg.type === 'PRECACHE_COVERS' && Array.isArray(msg.urls)) {
        event.waitUntil(precacheCoverUrls(msg.urls));
    }
});

self.addEventListener('fetch', (event) => {
    const req = event.request;
    if (req.method !== 'GET') return;

    const url = new URL(req.url);

    // 1. Strictly bypass all /api/* and /quick-link routes
    if (
        url.origin === self.location.origin &&
        (url.pathname.startsWith('/api/') || url.pathname === '/quick-link')
    ) {
        return;
    }

    // 2. Same-Origin App Shell Allowlist (Network-First with fast Tailscale timeout)
    if (url.origin === self.location.origin && ALLOWLIST_SET.has(url.pathname)) {
        event.respondWith(
            fetchWithTimeout(req, SHELL_FETCH_TIMEOUT_MS)
                .then((networkResp) => {
                    if (networkResp && networkResp.status === 200 && networkResp.type === 'basic') {
                        const respClone = networkResp.clone();
                        caches.open(SHELL_CACHE_VERSION).then((cache) => {
                            cache.put(url.pathname, respClone).catch(() => {});
                        });
                    }
                    return networkResp;
                })
                .catch(async () => {
                    const cache = await caches.open(SHELL_CACHE_VERSION);
                    const cachedResp = await cache.match(url.pathname);
                    if (cachedResp) return cachedResp;

                    if (req.mode === 'navigate') {
                        const fallbackIndex = (await cache.match('/index.html')) || (await cache.match('/'));
                        if (fallbackIndex) return fallbackIndex;
                    }
                    return new Response('Offline — Connect to your MediaVault server.', {
                        status: 503,
                        headers: { 'Content-Type': 'text/plain; charset=utf-8' }
                    });
                })
        );
        return;
    }

    // 3. Cover Artwork Cache (Cache-First for proxied MangaDex & external cover images)
    if (isCacheableCoverRequest(req, url)) {
        event.respondWith(
            caches.open(COVER_CACHE_VERSION).then(async (cache) => {
                const cached = await cache.match(req.url);
                if (cached) return cached;

                try {
                    const networkResp = await fetchImageWithRaceTimeout(req, COVER_FETCH_TIMEOUT_MS);
                    if (networkResp && (networkResp.status === 200 || networkResp.type === 'opaque')) {
                        cache.put(req.url, networkResp.clone())
                            .then(() => trimCoverCacheIfNeeded(cache))
                            .catch(() => {});
                    }
                    return networkResp;
                } catch (_) {
                    return new Response('', { status: 504 });
                }
            })
        );
    }
});