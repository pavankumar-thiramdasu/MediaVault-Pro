// ============================================================================
// MediaVault Pro v6.2 — Network-First PWA Service Worker (Strict Static Allowlist)
// ============================================================================
// [STUDY NOTE]:
// - Uses a Network-First with Offline Fallback strategy so any edits you make to
//   /static/js/*.js or /static/styles.css load immediately without needing to
//   wipe browser history, while still working offline if the server is stopped.
// - NEVER caches /api/*, OAuth flows, or user data responses.
// ============================================================================

const CACHE_VERSION = 'mediavault-shell-v6.2.0';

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
    '/static/js/api.js',
    '/static/js/notifications.js',
    '/static/js/account.js',
    '/static/js/catalog.js',
    '/static/js/sync.js',
    '/static/js/media.js'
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

    // Strictly bypass cross-origin requests, any /api/* routes, and any path
    // not present in the explicit static application shell allowlist.
    if (
        url.origin !== self.location.origin ||
        url.pathname.startsWith('/api/') ||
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
                        cache.put(url.pathname, respClone).catch(() => {});
                    });
                }
                return networkResp;
            })
            .catch(() => {
                return caches.match(url.pathname).then((cachedResp) => {
                    if (cachedResp) return cachedResp;
                    return new Response('Offline — Connect to your MediaVault server.', {
                        status: 503,
                        headers: { 'Content-Type': 'text/plain; charset=utf-8' }
                    });
                });
            })
    );
});