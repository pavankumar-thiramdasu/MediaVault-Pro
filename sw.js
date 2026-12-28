// ============================================================================
// MediaVault Pro v6.0 — Versioned PWA Service Worker (Strict Static Allowlist)
// ============================================================================
// Security & Privacy Rule:
// - Caches ONLY explicitly allowlisted static application shell assets.
// - NEVER caches /api/*, OAuth flows, query-string URLs, or user responses.
// ============================================================================

const CACHE_VERSION = 'mediavault-shell-v6.0.1';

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
    '/static/app-notifications.js',
    '/static/app-core.js',
    '/static/app-sync.js'
];

const ALLOWLIST_SET = new Set(STATIC_SHELL_ASSETS);

self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_VERSION).then((cache) => {
            return cache.addAll(STATIC_SHELL_ASSETS).catch(() => {});
        }).then(() => self.skipWaiting())
    );
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) => {
            return Promise.all(
                keys.map((key) => {
                    if (key !== CACHE_VERSION) {
                        return caches.delete(key);
                    }
                })
            );
        }).then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', (event) => {
    const req = event.request;
    if (req.method !== 'GET') return;

    const url = new URL(req.url);

    // Strictly bypass cross-origin requests, any query-string URLs, and any path
    // not present in the explicit static application shell allowlist.
    if (
        url.origin !== self.location.origin ||
        url.search !== '' ||
        !ALLOWLIST_SET.has(url.pathname)
    ) {
        return;
    }

    event.respondWith(
        fetch(req)
            .then((networkResp) => {
                if (networkResp && networkResp.status === 200 && networkResp.type === 'basic') {
                    const respClone = networkResp.clone();
                    caches.open(CACHE_VERSION).then((cache) => {
                        cache.put(req, respClone).catch(() => {});
                    });
                }
                return networkResp;
            })
            .catch(() => {
                return caches.match(req).then((cachedResp) => {
                    if (cachedResp) return cachedResp;
                    return new Response('Offline — Connect to your MediaVault server.', {
                        status: 503,
                        headers: { 'Content-Type': 'text/plain; charset=utf-8' }
                    });
                });
            })
    );
});