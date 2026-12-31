// ============================================================================
// MediaVault Pro v7.1 — IndexedDB Offline Snapshot, Sync Queue & Storage Guard
// (static/js/offline-store.js)
// ============================================================================
// Stores:
//   - meta          : minimal session info & last-synced timestamp (NO secrets)
//   - snapshot      : full user vault snapshot for instant offline viewing
//   - pending_queue : coalesced offline +/- progress edits (keyed by item.id)
//   - adaptations   : cached AniList anime adaptation lookups for offline view
// ============================================================================

(function () {
    const DB_NAME = 'MediaVaultOffline_v63';
    const DB_VERSION = 1;
    const STORE_META = 'meta';
    const STORE_SNAPSHOT = 'snapshot';
    const STORE_QUEUE = 'pending_queue';
    const STORE_ADAPTATIONS = 'adaptations';
    const ADAPTATION_LS_KEY = 'mv_anime_adaptation_cache_v1';

    let dbPromise = null;

    function openOfflineDB() {
        if (dbPromise) return dbPromise;
        if (typeof indexedDB === 'undefined') {
            return Promise.resolve(null);
        }
        dbPromise = new Promise((resolve) => {
            try {
                const req = indexedDB.open(DB_NAME, DB_VERSION);
                req.onupgradeneeded = (e) => {
                    const db = e.target.result;
                    if (!db.objectStoreNames.contains(STORE_META)) {
                        db.createObjectStore(STORE_META, { keyPath: 'key' });
                    }
                    if (!db.objectStoreNames.contains(STORE_SNAPSHOT)) {
                        db.createObjectStore(STORE_SNAPSHOT, { keyPath: 'id' });
                    }
                    if (!db.objectStoreNames.contains(STORE_QUEUE)) {
                        db.createObjectStore(STORE_QUEUE, { keyPath: 'id' });
                    }
                    if (!db.objectStoreNames.contains(STORE_ADAPTATIONS)) {
                        db.createObjectStore(STORE_ADAPTATIONS, { keyPath: 'cacheKey' });
                    }
                };
                req.onsuccess = (e) => resolve(e.target.result);
                req.onerror = () => {
                    dbPromise = null;
                    resolve(null);
                };
            } catch (_) {
                dbPromise = null;
                resolve(null);
            }
        });
        return dbPromise;
    }

    function runTx(storeNames, mode, executor) {
        return openOfflineDB().then((db) => {
            if (!db) return null;
            return new Promise((resolve) => {
                try {
                    const tx = db.transaction(storeNames, mode);
                    let resultVal = null;
                    tx.oncomplete = () => resolve(resultVal);
                    tx.onerror = () => resolve(null);
                    tx.onabort = () => resolve(null);
                    const maybePromise = executor(tx, (val) => { resultVal = val; });
                    if (maybePromise && typeof maybePromise.catch === 'function') {
                        maybePromise.catch(() => {});
                    }
                } catch (_) {
                    resolve(null);
                }
            });
        });
    }

    // Request persistent browser storage so mobile OSes avoid evicting offline data
    async function requestPersistentStorage() {
        try {
            if (navigator.storage && typeof navigator.storage.persisted === 'function') {
                const already = await navigator.storage.persisted();
                if (already) return true;
                if (typeof navigator.storage.persist === 'function') {
                    return await navigator.storage.persist();
                }
            }
        } catch (_) {}
        return false;
    }

    function sanitizeSessionUser(user) {
        if (!user || !user.id) return null;
        return {
            id: String(user.id),
            username: String(user.username || 'User'),
            role: String(user.role || 'user'),
            share_list: !!user.share_list,
        };
    }

    async function saveSession(user, syncedAt = Date.now()) {
        const cleanUser = sanitizeSessionUser(user);
        if (!cleanUser) return false;
        const ok = await runTx([STORE_META], 'readwrite', (tx, setResult) => {
            tx.objectStore(STORE_META).put({
                key: 'session',
                user: cleanUser,
                savedAt: Date.now(),
                lastSyncedAt: syncedAt,
            });
            setResult(true);
        });
        return !!ok;
    }

    async function getSession() {
        return await runTx([STORE_META], 'readonly', (tx, setResult) => {
            const req = tx.objectStore(STORE_META).get('session');
            req.onsuccess = () => setResult(req.result || null);
        });
    }

    async function saveVaultSnapshot(user, items, syncedAt = Date.now()) {
        const cleanUser = sanitizeSessionUser(user);
        if (!cleanUser || !Array.isArray(items)) return false;

        const ok = await runTx([STORE_META, STORE_SNAPSHOT], 'readwrite', (tx, setResult) => {
            const metaStore = tx.objectStore(STORE_META);
            const snapStore = tx.objectStore(STORE_SNAPSHOT);

            snapStore.clear();
            items.forEach((item) => {
                if (item && item.id) {
                    snapStore.put(item);
                }
            });

            metaStore.put({
                key: 'session',
                user: cleanUser,
                savedAt: Date.now(),
                lastSyncedAt: syncedAt,
            });
            metaStore.put({
                key: 'sync_info',
                userId: cleanUser.id,
                itemCount: items.length,
                lastSyncedAt: syncedAt,
            });
            setResult(true);
        });

        if (ok) {
            precacheCovers(items);
        }
        return !!ok;
    }

    async function getVaultSnapshot() {
        const res = await runTx([STORE_META, STORE_SNAPSHOT], 'readonly', (tx, setResult) => {
            const out = { session: null, syncInfo: null, items: [] };
            const sReq = tx.objectStore(STORE_META).get('session');
            const iReq = tx.objectStore(STORE_META).get('sync_info');
            const allReq = tx.objectStore(STORE_SNAPSHOT).getAll();

            sReq.onsuccess = () => { out.session = sReq.result || null; };
            iReq.onsuccess = () => { out.syncInfo = iReq.result || null; };
            allReq.onsuccess = () => { out.items = allReq.result || []; };
            setResult(out);
        });
        return res || { session: null, syncInfo: null, items: [] };
    }

    async function upsertSnapshotItem(item) {
        if (!item || !item.id) return false;
        const ok = await runTx([STORE_SNAPSHOT], 'readwrite', (tx, setResult) => {
            tx.objectStore(STORE_SNAPSHOT).put(item);
            setResult(true);
        });
        return !!ok;
    }

    async function removeSnapshotItem(itemId) {
        if (!itemId) return false;
        const ok = await runTx([STORE_SNAPSHOT], 'readwrite', (tx, setResult) => {
            tx.objectStore(STORE_SNAPSHOT).delete(String(itemId));
            setResult(true);
        });
        return !!ok;
    }

    // Coalesce multiple offline +/- or direct edits on the same title while
    // preserving its original baseProgress, net delta, and edit mode for
    // conflict-safe merging on reconnect (including manual downward fixes).
    async function enqueueProgressChange(userId, item, baseProgress, targetProgress, options = {}) {
        if (!userId || !item || !item.id) return false;
        const itemId = String(item.id);
        const uid = String(userId);
        const cleanBase = Math.max(0, parseInt(baseProgress, 10) || 0);
        const cleanTarget = Math.max(0, parseInt(targetProgress, 10) || 0);
        const consumedAt = item.last_consumed_at || new Date().toISOString().slice(0, 10);
        const incomingMode = (options && options.mode === 'direct') ? 'direct' : 'delta';

        const ok = await runTx([STORE_QUEUE, STORE_SNAPSHOT], 'readwrite', (tx, setResult) => {
            const qStore = tx.objectStore(STORE_QUEUE);
            const snapStore = tx.objectStore(STORE_SNAPSHOT);

            // Always keep the local snapshot in sync with the user's offline tap
            snapStore.put({
                ...item,
                progress: cleanTarget,
                last_consumed_at: consumedAt,
            });

            const getReq = qStore.get(itemId);
            getReq.onsuccess = () => {
                const existing = getReq.result;
                const effectiveBase = (existing && existing.userId === uid)
                    ? existing.baseProgress
                    : cleanBase;
                const effectiveMode = (incomingMode === 'direct' || (existing && existing.userId === uid && existing.mode === 'direct'))
                    ? 'direct'
                    : 'delta';

                // Net-zero change (e.g., +1 then -1 back to starting chapter) -> unqueue
                if (cleanTarget === effectiveBase) {
                    qStore.delete(itemId);
                    setResult({ queued: false, baseProgress: effectiveBase, targetProgress: cleanTarget });
                    return;
                }

                const entry = {
                    id: itemId,
                    userId: uid,
                    op: 'progress',
                    mode: effectiveMode,
                    baseProgress: effectiveBase,
                    targetProgress: cleanTarget,
                    delta: cleanTarget - effectiveBase,
                    lastConsumedAt: consumedAt,
                    title: String(item.title || ''),
                    updatedAt: Date.now(),
                };
                qStore.put(entry);
                setResult({ queued: true, entry });
            };
        });
        return ok || false;
    }

    async function getPendingQueue(userId = null) {
        const all = await runTx([STORE_QUEUE], 'readonly', (tx, setResult) => {
            const req = tx.objectStore(STORE_QUEUE).getAll();
            req.onsuccess = () => setResult(req.result || []);
        });
        const list = Array.isArray(all) ? all : [];
        if (!userId) return list;
        const uid = String(userId);
        return list.filter((entry) => entry && entry.userId === uid);
    }

    async function getPendingCount(userId = null) {
        const list = await getPendingQueue(userId);
        return list.length;
    }

    async function removePendingEntries(itemIds) {
        if (!Array.isArray(itemIds) || itemIds.length === 0) return false;
        const ok = await runTx([STORE_QUEUE], 'readwrite', (tx, setResult) => {
            const qStore = tx.objectStore(STORE_QUEUE);
            itemIds.forEach((id) => qStore.delete(String(id)));
            setResult(true);
        });
        return !!ok;
    }

    async function clearPendingQueue() {
        const ok = await runTx([STORE_QUEUE], 'readwrite', (tx, setResult) => {
            tx.objectStore(STORE_QUEUE).clear();
            setResult(true);
        });
        return !!ok;
    }

    // IndexedDB-backed Anime Adaptation Cache (protected by navigator.storage.persist)
    async function getAdaptationCache(cacheKey) {
        if (!cacheKey) return null;
        return await runTx([STORE_ADAPTATIONS], 'readonly', (tx, setResult) => {
            const req = tx.objectStore(STORE_ADAPTATIONS).get(String(cacheKey));
            req.onsuccess = () => setResult(req.result || null);
        });
    }

    async function setAdaptationCache(cacheKey, record) {
        if (!cacheKey || !record) return false;
        const ok = await runTx([STORE_ADAPTATIONS], 'readwrite', (tx, setResult) => {
            tx.objectStore(STORE_ADAPTATIONS).put({
                ...record,
                cacheKey: String(cacheKey),
            });
            setResult(true);
        });
        return !!ok;
    }

    // Used on real HTTP 401 when we want to protect vault contents immediately
    // while optionally retaining same-user queued edits until re-authentication.
    async function clearVaultSnapshotOnly() {
        await runTx([STORE_META, STORE_SNAPSHOT], 'readwrite', (tx, setResult) => {
            tx.objectStore(STORE_META).clear();
            tx.objectStore(STORE_SNAPSHOT).clear();
            setResult(true);
        });
    }

    // Full security wipe — called on Logout, Sign Out All Devices, or User Switch
    async function clearAllOfflineData() {
        await runTx([STORE_META, STORE_SNAPSHOT, STORE_QUEUE, STORE_ADAPTATIONS], 'readwrite', (tx, setResult) => {
            tx.objectStore(STORE_META).clear();
            tx.objectStore(STORE_SNAPSHOT).clear();
            tx.objectStore(STORE_QUEUE).clear();
            tx.objectStore(STORE_ADAPTATIONS).clear();
            setResult(true);
        });

        try {
            localStorage.removeItem(ADAPTATION_LS_KEY);
        } catch (_) {}

        try {
            if (navigator.serviceWorker && navigator.serviceWorker.controller) {
                navigator.serviceWorker.controller.postMessage({ type: 'CLEAR_COVER_CACHE' });
            } else if (typeof caches !== 'undefined') {
                const keys = await caches.keys();
                await Promise.all(
                    keys.filter((k) => k.startsWith('mediavault-covers-')).map((k) => caches.delete(k))
                );
            }
        } catch (_) {}
    }

    // Proactively ask the Service Worker to cache cover artwork while online
    function precacheCovers(items, maxCount = 250) {
        try {
            if (!Array.isArray(items) || items.length === 0) return;
            if (!navigator.serviceWorker || !navigator.serviceWorker.controller) return;
            const urls = [];
            const seen = new Set();
            for (const item of items) {
                if (urls.length >= maxCount) break;
                if (!item || item.is_trashed || !item.thumbnail) continue;
                const raw = String(item.thumbnail).trim();
                if (!/^https?:\/\//i.test(raw) || raw.includes('placehold.co')) continue;
                if (seen.has(raw)) continue;
                seen.add(raw);
                urls.push(raw);
            }
            if (urls.length > 0) {
                navigator.serviceWorker.controller.postMessage({
                    type: 'PRECACHE_COVERS',
                    urls,
                });
            }
        } catch (_) {}
    }

    function formatLastSynced(timestampMs) {
        const ts = Number(timestampMs || 0);
        if (!ts) return 'recently';
        const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
        if (diffSec < 60) return 'just now';
        const diffMin = Math.floor(diffSec / 60);
        if (diffMin < 60) return `${diffMin}m ago`;
        const diffHr = Math.floor(diffMin / 60);
        if (diffHr < 24) return `${diffHr}h ago`;
        const diffDay = Math.floor(diffHr / 24);
        return `${diffDay}d ago`;
    }

    window.MVOffline = {
        open: openOfflineDB,
        requestPersistentStorage,
        saveSession,
        getSession,
        saveVaultSnapshot,
        getVaultSnapshot,
        upsertSnapshotItem,
        removeSnapshotItem,
        enqueueProgressChange,
        getPendingQueue,
        getPendingCount,
        removePendingEntries,
        clearPendingQueue,
        getAdaptationCache,
        setAdaptationCache,
        clearVaultSnapshotOnly,
        clearAllOfflineData,
        precacheCovers,
        formatLastSynced,
    };
})();