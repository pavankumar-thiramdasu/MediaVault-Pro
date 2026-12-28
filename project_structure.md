# MediaVault Pro v5.2: Project Structure & Features

**Release:** v5.2, Modular 6-Category Edition  
**Stack:** Python 3 HTTP/HTTPS, SQLite WAL, modular HTML partials, vanilla JavaScript, Tailwind CSS

MediaVault Pro v5.2 builds on v5.1's OAuth integrations, local catalog, sequel reminders, per-user notifications, session caching, and MAL delta push. This release adds novels, backend-driven provider pushes, resilient API retries, smarter categorization, and a smaller HTML shell.

> This guide reflects the supplied v5.2 developer documentation and folder checklist. It describes the intended release, not an independently tested source-code audit.

## Project tree

```text
MediaVault_Pro/
├── app.py                       # HTTP server, API routes, icons and manifest
├── db.py                        # SQLite WAL, migration, auth, sessions, logging
├── network.py                   # LAN/Tailscale/TLS hosting (unchanged)
├── oauth_sync.py                # OAuth, sync, retries, catalog and matching
├── index.html                   # Lightweight application shell
└── static/
    ├── styles.css               # Themes and custom styling (unchanged)
    ├── app-core.js              # Core UI, HTML loader, categories and filters
    ├── app-sync.js              # OAuth, backend sync, catalog and auto-sync
    ├── app-notifications.js     # Reminders and per-user Activity Center
    ├── modals-account.html      # Account, notifications, OAuth and network
    └── modals-vault.html        # Calendar, catalog, item editor and backup
```

**Runtime data:** `mediavault.db`, `logs/mediavault_errors.log`, and `backups/` may be created by the application. Keep these, credentials, tokens, and certificate private keys out of Git.

## Six library categories

| Category | Internal key | Notes |
|---|---|---|
| Anime | `anime` | AniList/MAL and mapped animated series |
| Manga & Manhwa | `manga` | Manga and related comics |
| Light & Web Novels | `novel` | **New in v5.2**; AniList `NOVEL`, MAL `light_novel` / `novel`, manual web novels |
| Movies | `movie` | Movie tracking and provider sync |
| TV Shows | `tv` | Series tracking |
| Korean Dramas | `kdrama` | K-drama tracking |

## What's new in v5.2

### 1. Three-file HTML architecture

- `index.html` remains the entry page and contains the main shell, navigation and `#modals-root`.
- `static/modals-account.html` contains account/sharing/admin, notifications, OAuth and network dialogs.
- `static/modals-vault.html` contains calendar, statistics, edit/detail, catalog and backup dialogs.
- `static/app-core.js` loads both HTML partials **before** initializing the UI so modal IDs exist when scripts use them.
- OAuth redirects continue to target `/index.html`; the server must serve both partials from `/static/`.

### 2. Server-side provider pushes

- AniList push moves to the backend endpoint `/api/anilist/push`.
- AniList, MAL, Simkl and Trakt pushes are designed to run in server-side threads rather than depend on an open browser tab.
- Completion summaries are recorded per user in SQLite `user_notifications` and displayed in the Activity Center.
- Refreshing or closing the tab should not interrupt an already accepted server-side push, **provided the server process remains running**.

### 3. Retry and timeout protection

- `http_json_request()` handles HTTP 429 and transient timeouts using `Retry-After` when supplied or exponential backoff.
- MAL missing-ID lookup checks local `catalog_cache` before trying remote search.
- Failures should be logged without leaking access tokens, and individual failed items should not silently block the rest of a batch.

### 4. Anime/TV classification repair

- Simkl and Trakt pulls are intended not to overwrite existing `anime`, `manga` or `novel` categories with `tv`.
- Provider IDs and animation/country metadata help classify appropriate JP/CN/KR animated series as anime.
- **Deduplicate & Repair** can review and reclassify mistakenly imported TV entries. Back up the database before running bulk repairs.

### 5. Catalog improvements

- Prefetch expands to Light Novels and Marvel/DC superhero movies and series, using the available source APIs.
- A **Superhero** smart filter complements existing Airing, Almost Done, Up Next/Behind, custom-tag and genre filters.
- Central Catalog hides items already in the **current user's** vault, while leaving those catalog entries available to other users.
- Shared `catalog_cache` remains separate from personal `media` entries. Offline browsing only covers previously cached data.

### 6. Progress, grouping and account UX

- **Four-second debounced auto-sync:** +/- progress clicks save locally, then trigger a provider sync after the user stops clicking. The developer notes describe local save within about 300 ms.
- **By Franchise / Series:** Groups seasons, sequels and related parts under a common title.
- **Change My Username:** Users can rename their own account, including the admin username, without losing the role.
- Standard users see **Account & List Sharing** rather than admin-only wording; admin controls remain restricted.

### 7. App icon and mobile install metadata

`app.py` serves `/icon.svg`, `/favicon.ico`, and `/manifest.json` for browser tabs and mobile home-screen shortcuts. A manifest and icon do not by themselves guarantee offline PWA functionality.

## Features retained from v5.1

- Centralized per-user OAuth for AniList, MAL, Simkl and Trakt, including applicable PKCE flows.
- MAL delta push, MAL-to-AniList enrichment and sequel/airing reminders.
- Separate Release Reminders and App & Sync Activity Center.
- `SESSION_CACHE` with a documented five-minute TTL, per-user notifications, dismissed reminder states and redacted error logging.
- Ratings (1–10), episode notes, smart genre filters, selective sharing, catalog Quick Add, release calendar and cross-provider deduplication.
- Local, LAN HTTPS and Tailscale hosting through the unchanged `network.py`.

## File responsibilities

| File | Responsibility |
|---|---|
| `db.py` | SQLite WAL, migrations, authentication, sessions, notifications, errors, per-user catalog filtering |
| `oauth_sync.py` | Provider OAuth/Pull/Push, retry/backoff, novel routing, anime classification, superhero/novel prefetch |
| `app.py` | HTTP/HTTPS routes, background push dispatch, catalog, user preferences, icon and manifest endpoints |
| `network.py` | LAN/Tailscale IPs, TLS, firewall and dual-protocol server |
| `index.html` | App shell, sidebar, toolbar, `#modals-root` |
| `static/modals-account.html` | Account/sharing, OAuth, notifications and network dialogs |
| `static/modals-vault.html` | Catalog, calendar, item, statistics and backup dialogs |
| `static/app-core.js` | Partial loader, six categories, filters, franchise grouping, progress controls and username UI |
| `static/app-sync.js` | OAuth popups, backend push calls, auto-sync and owned-title catalog filtering |
| `static/app-notifications.js` | Per-user activity messages and release reminder actions |
| `static/styles.css` | Light/dark themes and styling |

## Notable routes

| Endpoint | Purpose |
|---|---|
| `/api/anilist/push` | **New:** server-side AniList push |
| `/api/users/preferences` | Username/password preference updates |
| `/api/catalog`, `/api/catalog/prefetch` | Local catalog search and prefetch |
| `/api/items/deduplicate` | Deduplication and classification repair |
| `/api/notifications` | Per-user activity notifications |
| `/api/reminders/action` | Checked/Dismissed reminder state |
| `/api/admin/error-logs` | Admin-only redacted error logs |
| `/icon.svg`, `/favicon.ico`, `/manifest.json` | App identity and install metadata |
| `/static/modals-account.html`, `/static/modals-vault.html` | HTML partials loaded at startup |

Confirm the actual HTTP methods and response formats in `app.py`.

## Startup

```powershell
python app.py
# or for LAN access
python app.py --lan
# or, if configured, Tailscale Serve
python app.py --lan --tailscale
```

Open the local address printed by the server. The developer notes use port `8080`.

## v5.2 upgrade checklist

- [ ] Back up `mediavault.db` before upgrading or running Deduplicate & Repair.
- [ ] Deploy all 11 source files together, including both new HTML partials.
- [ ] Confirm `loadHtmlPartials()` completes before UI initialization.
- [ ] Test all six categories, especially AniList/MAL Light Novels.
- [ ] Verify all four backend pushes complete and write per-user activity summaries after browser refresh.
- [ ] Test rate-limit and timeout recovery without duplicate writes.
- [ ] Run Deduplicate & Repair on a backed-up database and review category changes.
- [ ] Prefetch the catalog; verify superhero and novel results and owned-item hiding.
- [ ] Test username changes without losing admin rights.
- [ ] Test progress auto-sync, franchise grouping, icons and manifest.
- [ ] Ensure sensitive runtime files are ignored by Git.

## Related documents

- [`MEDIAVAULT_UPGRADE_GUIDE.md`](MEDIAVAULT_UPGRADE_GUIDE.md): v5.2 quick start and troubleshooting.
- [`MediaVault_Pro_v5_2_Developer_Documentation.md`](MediaVault_Pro_v5_2_Developer_Documentation.md): Full developer architecture and React migration guide.
