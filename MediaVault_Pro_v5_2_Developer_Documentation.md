# MediaVault Pro v5.2

**Complete Developer Documentation, Modular HTML/JS Architecture, Update Log & React Upgrade Guide**

*Version: 5.2 (Modular 6-Category Edition) \| Stack: Python 3 HTTP/HTTPS + SQLite WAL + Split HTML Partials + Vanilla JS + Tailwind CSS*

## 1. Complete v5.2 & v5.1 Update Log

MediaVault Pro v5.2 builds on v5.1 by splitting the frontend HTML into 3 modular files, adding a 6th Light/Web Novels category, making all 4 provider pushes 100% refresh-proof on the Python backend, fixing Anime vs. TV Show classification, and adding rate-limit backoff for AniList (HTTP 429) and MyAnimeList timeouts.

- **3-File Modular HTML Architecture (Zero Backend Breakage):** Splits the large index.html file into index.html (Main App Shell), static/modals-account.html (Notifications, Account/Sharing/Admin, OAuth & Network modals), and static/modals-vault.html (Calendar, Stats, Edit, Detail, Catalog & Backup modals). app-core.js fetches and injects the two modal partials into \#modals-root before initializing the database, so app.py and oauth_sync.py require zero changes.

- **100% Refresh-Proof Backend Pushes (All 4 Providers):** Moved AniList batch push from browser JavaScript to /api/anilist/push in oauth_sync.py. All 4 providers (AniList, MAL, Simkl, Trakt) now execute on background Python threads and log their final summary directly to SQLite (user_notifications), so refreshing or closing the browser tab never interrupts a push.

- **HTTP 429 Rate-Limit Backoff & MAL Search Timeout Protection:** http_json_request() in oauth_sync.py automatically detects HTTP 429 (Too Many Requests) and socket timeouts, pauses with exponential backoff (or Retry-After headers), and retries cleanly. Missing MAL IDs are looked up in your local SQLite catalog_cache first before querying MAL online.

- **Anime vs. TV Show Misclassification Lock & Auto-Repair:** Simkl and Trakt pulls can no longer overwrite an existing 'anime', 'manga', or 'novel' item into 'tv'. Animated shows from JP/CN/KR or with a malId/anilistId are automatically classified as 'anime', and clicking 'Deduplicate Vault' auto-repairs any misclassified anime in your TV tab.

- **6th Category Tab: Light Novels & Web Novels (novel):** Automatically routes Light Novels from AniList (format: NOVEL) and MyAnimeList (media_type: light_novel/novel) into a dedicated 'Novels' tab while allowing you to track Web Novels and sync progress seamlessly.

- **Marvel & DC Superhero Catalog Prefetcher + Superhero Filter Pill:** Prefetches Marvel and DC superhero movies (via iTunes API) and TV series (via TVMaze API) into your offline catalog_cache and adds a 'Superhero' smart filter pill alongside 'Up Next / Behind'.

- **Per-User Owned Title Filtering in Central Catalog:** Once you add a title to your vault (from a notification or Quick Add), search_local_catalog() and renderCatalogResults() automatically hide it from your Central Catalog view while keeping it visible for other users.

- **Custom SVG App Icon, Favicon & Mobile/iPad PWA Manifest:** Serves a custom vector MediaVault emblem at /icon.svg and /favicon.ico plus /manifest.json so desktop browser tabs and iPad/Mobile 'Add to Home Screen' web apps show a crisp custom icon instead of a generic globe.

- **Self-Service Username Renaming & Standard-User UI Polish:** Allows renaming 'admin' to your own personal username in Account Settings (persisting across restarts) and dynamically labels the modal 'Account & List Sharing' for standard users so they never see 'Admin Control' wording.

- **4-Second Debounced Auto-Sync on + / - Progress Clicks & Franchise Grouping:** Clicking + or - on any card saves to SQLite in 300ms and automatically syncs that single title to your connected providers 4 seconds after your last click. Also adds 'By Franchise / Series' to the Group dropdown.

## 2. Complete Modular File Structure (11 Files)

| **File Path** | **Layer** | **Primary Responsibility** |
|----|----|----|
| app.py | Backend Router | HTTP/HTTPS request handler, /icon.svg & /manifest.json endpoints, API routing, and 24h catalog sync thread. |
| db.py | Data Access Layer | SQLite WAL manager, schema migrations, SESSION_CACHE, PBKDF2 auth, owned-catalog filter, and redacted log_error(). |
| oauth_sync.py | Integration Engine | OAuth 2.0 + PKCE, HTTP 429 retry client, AniList/MAL/Simkl/Trakt pull & backend push, Novels & Superhero prefetch. |
| network.py | Network & TLS | LAN IP & Tailscale detection, DualProtocolHTTPServer (HTTP+HTTPS on one port), X.509 cert generator, and firewall helper. |
| index.html | Main App Shell | Lightweight main HTML shell (~170 lines): head links, lock screen, collapsible 6-category sidebar, toolbar, and \#modals-root. |
| static/modals-account.html | HTML Partial 1 | Dual Notifications/Reminders modal, Account & List Sharing (+ Admin) modal, 1-Click OAuth modal, and Tailscale/Network modal. |
| static/modals-vault.html | HTML Partial 2 | Weekly Release Calendar, Vault Statistics, Add/Edit Entry form, Detailed View modal, Central Catalog, and Backup/Excel modal. |
| static/styles.css | Styling Layer | Dark/Light theme overrides, custom scrollbars, line-clamping, and subtle animations. |
| static/app-core.js | Core UI State | HTML partial loader, auth, 6-category switcher, Franchise/Genre/Status grouping, Up Next & Superhero filters, and 4s auto-sync trigger. |
| static/app-sync.js | OAuth & Catalog UI | 1-Click OAuth popups, backend push callers, auto-sync single item helper, and Central Catalog UI with instant owned-item removal. |
| static/app-notifications.js | Notification UI | Separated Season Reminders vs Perishable App Activity Center, badge counters, and Checked/Dismiss actions. |

## 3. How the 3-File HTML Split Works Seamlessly

A common question in web development is whether splitting index.html into smaller files breaks backend routes or OAuth callbacks. Here is why this design works with zero side effects:

- **OAuth Redirects Still Land on /index.html:** MyAnimeList and browser redirects point to http://localhost:8080/index.html. Because index.html remains in your project root as the entry shell, oauth_sync.py and app.py continue to serve it without any path changes.

- **app.py Already Serves Everything in ./static/:** The static file handler in app.py serves any file inside the ./static/ folder. Placing modals-account.html and modals-vault.html inside ./static/ makes them immediately accessible at /static/modals-account.html and /static/modals-vault.html.

- **Synchronous-Style Boot Order via async/await:** In static/app-core.js, window.onload calls 'await loadHtmlPartials()' BEFORE 'await initDB()' and 'await checkPythonBackend()'. This guarantees that every modal element ID (#users-modal, \#anilist-modal, \#edit-modal, etc.) is injected into the DOM before any JavaScript logic tries to read or update it.

## 4. Hosting & Multi-Device Deployment Guide

- **Home / Laptop + Tailscale Serve (Recommended for Personal & Family Use):** Run 'python app.py --lan --tailscale'. Tailscale Serve provides a private https://\<machine\>.\<tailnet\>.ts.net domain with an automatic Let's Encrypt TLS certificate. On your iPad or phone, open that URL in Safari/Chrome and tap 'Add to Home Screen' to install MediaVault Pro with its custom app icon.

- **24/7 Cloud VPS Hosting (Oracle Cloud, Hetzner, DigitalOcean):** If deploying on a Linux VPS behind Nginx, Caddy, or Cloudflare, ensure the SQLite database file (mediavault.db) and ./backups/ folder are stored on a persistent disk volume. app.py automatically checks the 'X-Forwarded-Proto: https' header so 1-Click OAuth callbacks use https:// automatically.

## 5. How Your Split Files Map to a Future React Upgrade

By splitting index.html into 3 HTML files and your JavaScript into 3 modules, your project now mirrors a component-based React tree:

- **index.html -\> AppShell.jsx + Sidebar.jsx + Toolbar.jsx:** The main layout shell and 6-category navigation bar become your top-level layout components.

- **static/modals-account.html -\> AccountModal.jsx, OAuthSyncModal.jsx, NotificationsModal.jsx, NetworkModal.jsx:** Each modal block inside modals-account.html maps 1-to-1 to a self-contained React modal component.

- **static/modals-vault.html -\> ReleaseCalendarModal.jsx, EditEntryModal.jsx, DetailModal.jsx, CatalogModal.jsx:** Each media management modal inside modals-vault.html becomes a reusable React component receiving 'activeItem' as a prop.

- **Python Backend (app.py + db.py + oauth_sync.py) -\> Stays 100% Unchanged!:** Because your Python backend already communicates exclusively via JSON REST endpoints (/api/status, /api/items, /api/calendar, etc.) using the X-Session-Token header, your future React app can call the exact same Python backend without rewriting a single backend file.
