# MediaVault Pro v5.1

**Complete Developer Documentation, System Architecture, Update Log & React Upgrade Guide**

*Version: 5.1 (Modular Full-Stack Edition) \| Stack: Python 3 HTTP/HTTPS + SQLite WAL + Modular Vanilla JS + Tailwind CSS*

## 1. v5.1 Update Log & New Features Implemented

MediaVault Pro v5.1 introduces a modularized codebase, separated per-user notification systems, intelligent sequel verification across AniList and MyAnimeList, in-memory session caching, and redacted background error logging.

- **Smart Sequel & Airing Reminder Engine:** Automatically checks if Season 2 (or any sequel) is already in your vault before prompting you to add it. If Season 2 is NOT in your vault, it displays a New Season Alert with '+ Add to List', direct 'View AniList' and 'View MAL' links, a 'Checked' button (which hides the '+ Add to List' button while keeping the alert visible), and a 'Dismiss' button. If Season 2 IS already in your vault and currently airing, it automatically removes the '+ Add to List' button and switches to an 'Airing Now in Your List' reminder.

- **MAL Sequel & Airing Cross-Enrichment:** Even for anime imported from MyAnimeList, the backend batch-queries AniList's public GraphQL relation graph using your MAL IDs (idMal_in) so MAL entries automatically receive English titles, upcoming episode timers, and Season 2 alerts.

- **Two Strictly Separated Notification Systems (Per-User):** 1) Release & Season Reminders (Amber Calendar-Bell): Dedicated exclusively to anime/manga airing episodes and new seasons.  
  2) App & Sync Activity Center (Indigo Inbox): Dedicated exclusively to perishable system events (e.g., 'MAL Push: 12 synced, 85 unchanged, 0 failed'), stored per user in the SQLite user_notifications table.

- **Always-Visible Toasts & Live Sync Modal Banner:** Raised `#toast-container` to `z-[100]` above all modal overlays (z-50) and added a Live Sync Status Banner directly inside the OAuth & Sync modal so sync progress is immediately visible without closing the window.

- **Smart Delta Push for MyAnimeList (Fixes HTTP 307 Redirect):** Fetches your current remote MAL list in a single fast GET call first, compares status/progress/score against your local vault, skips unchanged entries, and sends paced PATCH requests (with 0.35s delay) only for changed items.

- **In-Memory Session Caching & Silent Redacted Error Logs:** Active user sessions are cached in SESSION_CACHE (5-minute TTL) with instant invalidation on logout, lock, or password change. All console error dumps are replaced by log_error(), which strips Bearer tokens/secrets and writes to logs/mediavault_errors.log and the SQLite error_logs table (viewable and clearable by Admin in the UI).

- **Personal Rating (1-10) & Episode Notes + 'Up Next / Behind' Filter:** Added personal score (1-10 stars) and episode notes/timestamps (e.g., 'Paused at 14:20') plus a smart 'Up Next / Behind' filter pill that highlights airing shows where a new episode has aired that you haven't watched yet.

## 2. Modular Project Architecture & File Breakdown

To keep files clean, maintainable, and easy to edit or upgrade in batches, MediaVault Pro v5.1 splits the backend and frontend into focused single-responsibility modules:

| **File Path** | **Layer** | **Primary Responsibility** |
|----|----|----|
| app.py | Backend Router | HTTP/HTTPS request handler, anti-CSRF verification, API routing, and 24h background catalog sync thread. |
| db.py | Data Access Layer | SQLite WAL connection manager, schema migrations, SESSION_CACHE, PBKDF2 password hashing, and redacted log_error(). |
| oauth_sync.py | Integration Engine | OAuth 2.0 + PKCE flows, AniList/MAL/Simkl/Trakt pull & delta push, MAL-to-AniList enrichment, and Sequel Reminder Engine. |
| network.py | Network & TLS | LAN IP & Tailscale detection, DualProtocolHTTPServer (HTTP+HTTPS on one port), self-signed X.509 cert generator, and firewall helper. |
| index.html | Frontend Markup | Responsive shell, collapsible sidebar, dual top-bar notification buttons, and modal windows. |
| static/styles.css | Styling Layer | Dark/Light theme overrides, custom scrollbars, line-clamping, and animations. |
| static/app-core.js | Core UI State | Authentication, multi-user switching, library filtering (status, smart tags, Up Next, multi-genre), cards, and admin panel. |
| static/app-sync.js | OAuth & Catalog UI | 1-Click OAuth popup handlers, live modal sync banner updates, pull/push triggers, and local catalog search. |
| static/app-notifications.js | Notification UI | Separated Release Reminders vs Perishable App Activity Center, badge counters, and Checked/Dismiss actions. |

## 3. SQLite Database Schema (mediavault.db)

All tables run under SQLite Write-Ahead Logging (PRAGMA journal_mode=WAL) with a thread-safe re-entrant lock (DB_LOCK) and automatic rolling backups in ./backups/ before batch writes.

- **users:** Stores user accounts (id, username, PBKDF2 password_hash, salt, role, is_locked, failed_attempts, share_list).

- **sessions:** Persistent 30-day session tokens backed by the in-memory SESSION_CACHE (5-minute TTL) for fast lookups.

- **user_settings:** Per-user key-value store holding personal OAuth access/refresh tokens for AniList, MAL, Simkl, and Trakt.

- **server_oauth_config:** Server-wide OAuth Client IDs and Client Secrets configured once by the Admin.

- **media:** Per-user media vault entries including cross-provider IDs (anilistId, malId, simklId, traktId, tmdbId, imdbId), progress, total, score (1-10), notes, genres, custom_tags, airing schedule, and sequel_alert JSON.

- **catalog_cache:** Shared offline catalog of trending/popular titles prefetched from AniList and third-party APIs.

- **user_notifications:** Strictly per-user perishable app/sync notifications (id, user_id, badge, title, message, created_at).

- **dismissed_reminders:** Tracks per-user reminder_key states ('checked' removes the +Add button; 'dismiss' hides the alert).

- **security_logs:** Audit trail of logins, lockouts, password changes, and admin actions.

- **error_logs:** Silent, secret-redacted application error log table (mirrored to ./logs/mediavault_errors.log).

## 4. Network & Multi-Device Hosting Modes

- **Mode 1 — Laptop Local-Only (python app.py):** Binds strictly to 127.0.0.1:8080 over HTTP. Ideal when working locally on your workstation with zero external network exposure.

- **Mode 2 — Wi-Fi & Tailscale IP over HTTPS (python app.py --lan):** Binds to 0.0.0.0:8080 using DualProtocolHTTPServer, which peeks at the first TCP byte (0x16 TLS handshake vs HTTP ASCII) to serve both HTTP (localhost) and encrypted HTTPS (https://192.168.x.x:8080 on Wi-Fi and https://100.x.y.z:8080 on Tailscale) on the exact same port.

- **Mode 3 — Tailscale Serve HTTPS Domain (python app.py --tailscale):** Runs 'tailscale serve --bg 8080' to expose your vault on your private Tailnet domain (https://\<machine\>.\<tailnet\>.ts.net) with a trusted Let's Encrypt TLS certificate—perfect for reading/updating on an iPad or phone without browser certificate warnings.

## 5. Web Development Concepts & Future React Upgrade Roadmap

Throughout the v5.1 code, you will find \[DEV NOTE\] comments explaining how each pattern works. Because the backend API (app.py) is already a pure JSON REST API using X-Session-Token authentication, you can upgrade the frontend to React in the future without rewriting your Python backend!

| **Current Vanilla JS Pattern** | **Future React Equivalent** | **How It Works** |
|----|----|----|
| let mediaItems = \[\]; renderApp(); | const \[mediaItems, setMediaItems\] = useState(\[\]); | In Vanilla JS, we mutate globals and manually call renderApp(). In React, calling setMediaItems() automatically re-renders only the changed cards. |
| window.onload = async () =\> { ... } | useEffect(() =\> { initApp(); }, \[\]); | Runs once when the main App component mounts to check /api/status and load items. |
| getFilteredItems() in app-core.js | const filtered = useMemo(() =\> ..., \[mediaItems, filters\]); | Caches the filtered list of anime/manga so searching or toggling genres stays instantaneous. |
| createGridCard(item) HTML string | \<MediaCard item={item} onIncrement={...} /\> | Turns the template literal string into a reusable JSX component with props. |
| currentUser & userSettingsCache | AuthContext (createContext / useContext) | Provides the logged-in user and OAuth status badges to any component in the tree without prop drilling. |
| apiFetch(url, options) | Custom Hook: useApi() or Axios instance | Automatically attaches 'X-Requested-With: MediaVault' and 'X-Session-Token' to every request. |
