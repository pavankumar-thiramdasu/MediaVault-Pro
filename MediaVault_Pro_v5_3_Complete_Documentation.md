# MediaVault Pro v5.3 (Feature-Complete Edition)

**Complete Developer Documentation, Full Technology Stack Reference, Architecture, Update Log & React Upgrade Guide**

*Version: 5.3 Final Milestone \| Architecture: Local-First Python 3 HTTP/HTTPS + SQLite WAL + Modular HTML/JS + OAuth 2.0 PKCE*

## 1. Complete Technology Stack, Libraries & Protocols Used

MediaVault Pro v5.3 is intentionally engineered as a zero-bloat, local-first full-stack web application. It relies almost entirely on Python's built-in standard library on the backend and lightweight, zero-build browser standards on the frontend so it can run on any laptop, Raspberry Pi, or cloud VPS for years without dependency breakage.

| **Category / Layer** | **Technology / Library / Protocol** | **Where & Why It Is Used in MediaVault Pro** |
|----|----|----|
| Backend Runtime & Server | Python 3 (http.server, ThreadingHTTPServer, socket, ssl) | Powers the multi-threaded REST API server (app.py) and custom DualProtocolHTTPServer (network.py) that accepts both HTTP and HTTPS on a single port (8080) by peeking at the first TCP byte (0x16 TLS handshake). |
| Primary Database | SQLite 3 with WAL Mode (Write-Ahead Logging) | Stores all multi-user vaults, sessions, OAuth tokens, catalog cache, undo snapshots, and logs in mediavault.db. WAL mode + a 15s busy timeout + threading.RLock() enables concurrent reads and safe multi-threaded writes. |
| Offline Browser Fallback DB | Browser IndexedDB API + localStorage | Provides offline fallback storage (MediaVaultProDB_v5) if index.html is opened without the Python backend, and persists UI preferences (theme, session token, auto-sync toggle) in localStorage. |
| Cryptography & Security | PBKDF2-HMAC-SHA256 (hashlib, secrets), X.509 RSA-2048 TLS (cryptography / OpenSSL) | Salts and hashes user passwords with 100,000 iterations; generates cryptographically secure session tokens; creates local self-signed SSL certificates with Subject Alternative Names (SAN) for LAN and Tailscale IPs. |
| Authentication & API Security | OAuth 2.0 + PKCE (S256 & Plain), Custom Anti-CSRF Headers, Regex Secret Redaction | Connects AniList, MyAnimeList, Simkl, and Trakt via 1-Click OAuth popups; enforces 'X-Requested-With: MediaVault' against CSRF attacks; strips Bearer tokens and secrets from logs. |
| External APIs & Query Languages | GraphQL (AniList API v2) & REST JSON/Form APIs (MyAnimeList v2, Simkl, Trakt.tv, iTunes, TVMaze) | Fetches and pushes Anime, Manga, Light Novels, Movies, TV Shows, K-Dramas, and Marvel/DC Superheroes, including sequel relation graphs and airing countdowns. |
| Frontend Markup & Styling | HTML5 (Split Modular Partials), Tailwind CSS (CDN), Custom CSS3 (styles.css) | Splits the UI into index.html + 2 lazy-injected modal partials (modals-account.html, modals-vault.html) styled with responsive Tailwind utility classes and Dark/Light mode variables. |
| Frontend Logic & Architecture | Modular Vanilla JavaScript (ES2022+, Fetch API, DOM APIs) | Split across app-core.js, app-sync.js, and app-notifications.js. Implements Optimistic UI updates, debounced auto-sync, seasonal sorting, and spoiler blurring. |
| Frontend Utility Libraries | Lucide Icons, SheetJS (xlsx.full.min.js), QRCode.js | Renders crisp SVG vector icons (Lucide), parses and exports Excel/CSV spreadsheets client-side (SheetJS), and generates scannable mobile Wi-Fi/Tailscale QR codes (QRCode.js). |
| Mobile & Network Integration | Progressive Web App (PWA manifest.json + SVG App Icon), Tailscale CLI & Windows netsh | Allows installing MediaVault Pro to iPad/Phone home screens as a standalone app and automates Tailscale Serve (.ts.net HTTPS) and Windows Firewall rules. |

## 2. v5.3 Final Milestone Update Log

- **Seasonal Sorting & Grouping (Winter / Spring / Summer / Fall + Year):** Extracts release_season and season_year from AniList and MyAnimeList. Adds 'Season & Year (Newest/Oldest)' to the Sort dropdown and 'By Release Season' to the Group dropdown.

- **Per-Title Sync Ownership (Sync-Lock & Local-Only) + Field Provenance:** Locking an entry (sync_locked) protects your local title, status, progress, score, and notes during API pulls. Marking an entry Local-Only excludes it from all external pushes. Tracks field provenance (manual vs api + date) with 1-click reset to cached API defaults.

- **Sync Dry-Run Preview & 1-Click Pre-Sync Rollback:** Every provider card in the OAuth modal now includes 'Dry-Run Pull' and 'Dry-Run Push' buttons to preview changes before writing to SQLite. Every Pull, Import, and Bulk Edit saves an undo snapshot in undo_snapshots for instant 1-click rollback.

- **Import Preview & Conflict Resolution Modal:** Uploading a JSON, Excel, or CSV file previews New, Updated, Conflicted, and Unchanged counts first, allowing you to preserve local notes/scores, overwrite, or skip existing entries.

- **Configurable Progress Units, 'Caught Up' Status & Rewatch Reset Wizard:** Supports episodes, chapters, volumes, pages, minutes, and % per entry; adds 'Caught Up' status (preserved across API pulls) and a 'Start Rewatch/Reread' wizard that increments rewatch_count (+1) while keeping your rating and notes.

- **Capture Inbox ('To Review'), Snooze/Archive & Soft-Delete Trash:** Quickly save recommendations to 'To Review' via the top-bar Inbox button, snooze stalled titles into 'Snoozed', and recover deleted items from 'Trash'.

- **Optimistic UI with Toast Undo, Atomic Bulk Edit & Stalled Nudges (\>60d):** Every +1/-1 click, delete, or bulk edit shows an interactive \[Undo\] button on the toast. Titles untouched for 60+ days surface a gentle Stalled Nudge with 1-click Snooze or On Hold buttons.

- **Enhanced Vault Statistics, Spoiler Blur (\|\|text\|\|), Guest Mode & Shortcuts:** Calculates Total Episodes, Total Chapters, Estimated Watch/Read Hours, and a 1-10 Star Rating Distribution Chart. Supports \|\|spoiler\|\| click-to-reveal blurring, Guest Mode (G), Search (/), and New Entry (N) shortcuts.

## 3. Modular Project Layout & SQLite Database Tables

Project Root Files (5): app.py, db.py, oauth_sync.py, network.py, index.html  
Static Folder Files (6): static/styles.css, static/app-core.js, static/app-sync.js, static/app-notifications.js, static/modals-account.html, static/modals-vault.html  
Auto-Generated Folders: ./backups/ (verified rolling SQLite snapshots), ./logs/ (redacted error logs).

- 1\. users — Multi-user accounts, PBKDF2 password hashes, roles, lockout counters, and sharing flags.

- 2\. sessions — Persistent 30-day session tokens backed by the in-memory SESSION_CACHE (5-min TTL).

- 3\. user_settings — Per-user OAuth access/refresh tokens and personal preferences.

- 4\. server_oauth_config — Shared OAuth Client IDs and Secrets configured once by Admin.

- 5\. media — Unified 6-category media table with cross-provider IDs, progress_unit, release_season, rewatch_count, sync_locked, local_only, is_archived, is_trashed, and provenance_json.

- 6\. catalog_cache — Offline metadata cache for Anime, Manga, Light Novels, and Marvel/DC Superheroes.

- 7\. user_notifications — Per-user perishable app/sync activity notifications.

- 8\. dismissed_reminders — Tracks per-user 'checked' and 'dismissed' states for season and stalled alerts.

- 9\. activity_history — Audit trail of user status, progress, bulk edit, import, and rollback actions.

- 10\. undo_snapshots — Pre-change JSON snapshots enabling 1-click rollback of syncs, imports, and deletes.

- 11\. security_logs — Login, lockout, password change, and admin security audit events.

- 12\. error_logs — Secret-redacted application error log table mirrored to ./logs/mediavault_errors.log.

## 4. Future React Upgrade Guide

When you are ready to practice React, your Python backend (app.py, db.py, oauth_sync.py, network.py) requires zero changes. You can scaffold a Vite + React project and map your current modular frontend files directly into React components:

- index.html -\> App.jsx, Sidebar.jsx, Toolbar.jsx, BulkActionBar.jsx

- static/modals-account.html -\> NotificationsModal.jsx, AccountSharingModal.jsx, OAuthSyncModal.jsx, NetworkModal.jsx

- static/modals-vault.html -\> CalendarModal.jsx, StatsModal.jsx, EditEntryModal.jsx, DetailModal.jsx, CatalogModal.jsx, BackupImportModal.jsx

- static/app-core.js + app-sync.js + app-notifications.js -\> Custom React Hooks: useAuth(), useVaultItems(), useNotifications(), and useOAuthSync().
