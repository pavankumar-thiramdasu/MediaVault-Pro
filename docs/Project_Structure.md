[← Back to README](../README.md)

# MediaVault Pro v7.0 — Project Structure

Modular directory map for the **FastAPI** edition of **MediaVault Pro** (`v7.0`).

## Directory Tree

```text
MediaVault Pro v7.0/
│
├── app.py                       # FastAPI application factory, CSRF/CSP middleware (incl. /sw.js cover CSP) & server runner
├── asgi.py                      # ASGI production entry point (Uvicorn / Gunicorn on Ubuntu VM)
├── cli.py                       # CLI maintenance & side file-enricher utility (init-db, backups, rotate-keys, enrich-file)
├── config.py                    # Environment settings, session timeouts & project-relative path resolver
├── dependencies.py              # FastAPI Depends(): auth, admin guard, IP extractor & OAuth popup renderer
├── schemas.py                   # Shared Pydantic v2 BaseModel schemas (CRUD, Auto-Links, Bookmarklet, Releases & Heatmap)
├── network.py                   # LAN IP, Tailscale IP/DNS, Tailscale Serve & self-signed SAN TLS cert helpers
├── requirements.txt             # Python dependencies (--only-binary=:all: friendly for Python 3.14)
├── package.json                 # Tailwind CSS v3 local build scripts
├── tailwind.config.js           # Tailwind content scan config
├── README.md                    # Setup, v7.0 feature overview, Tailscale/mobile usage & CLI reference
├── Project_Structure.md         # Modular project directory map (v7.0)
│
├── scripts/                     # Local Developer & Asset Utilities
│   └── build_site_icons.py      # Resizes local icons (32x32) & builds Base64 static/js/site-icons.js (supports --fetch)
│
├── security/                    # Dedicated Security & Cryptography Layer
│   ├── __init__.py
│   ├── passwords.py             # Argon2id password hashing (9-128 chars) & transparent legacy PBKDF2 auto-upgrade
│   ├── encryption.py            # MultiFernet encryption at rest, master key fail-closed guard & key rotation
│   ├── rate_limit.py            # Exponential backoff brute-force login throttling
│   ├── sessions.py              # HttpOnly mv_session cookie sessions, sliding idle & absolute expiry
│   └── csrf.py                  # Constant-time CSRF token check, Origin check & Host allowlist guard
│
├── database/                    # SQLite WAL Layer & Domain Repositories
│   ├── __init__.py
│   ├── connection.py            # Auto-closing SQLite WAL connection, DB_LOCK & log secret redaction
│   ├── migrations.py            # init_sqlite_db(), v5->v7.0 FK CASCADE migrations, consumption_log & link_discovery_cache
│   └── repositories/
│       ├── __init__.py
│       ├── users.py             # First-run admin setup, user CRUD & preferences
│       ├── media.py             # Media CRUD, Hiatus, Unread, _merge_links, Domain Migrator, Link Cache & Heatmap queries
│       ├── oauth.py             # Single-use OAuth states, encrypted user settings & server OAuth config
│       ├── backups.py           # Verified encrypted (.db.enc) backups, restore & security/error logs
│       ├── sharing.py           # Private vs. shared vault queries & selective item sharing updates
│       └── notifications.py     # App notifications, activity history, 1-click undo snapshots & reminders
│
├── services/                    # Business Logic & Workflow Layer
│   ├── __init__.py
│   ├── auth_service.py          # Login, setup, session creation & password rotation workflows
│   ├── media_service.py         # Vault CRUD, Auto-Link Finder, Bookmarklet, Releases, Unread, Domain Swap, Health & File Enricher
│   ├── sync_service.py          # Dry-run diff calculator, Caught-Up preservation & 6-provider sync orchestration
│   ├── backup_service.py        # Backup verification, plaintext download guard & key rotation workflows
│   └── sharing_service.py       # Cross-user read-only vault access & item cloning workflows
│
├── integrations/                # External APIs (1 Dedicated Module per Provider / Pipeline)
│   ├── __init__.py
│   ├── http_client.py           # Shared HTTP client with HTTP 429 retry backoff & OAuth credential lookup
│   ├── oauth.py                 # OAuth 2.0 PKCE authorize URL builder & session-bound callback token exchange
│   ├── anilist.py               # AniList GraphQL Pull, Smart Delta Push & SEQUEL relation extractor
│   ├── mal.py                   # MyAnimeList REST v2 Pull, Smart Delta Push & AniList cross-enrichment
│   ├── comick.py                # Comick.dev Library API v1 Pull, Smart Delta Push & /titles lookup
│   ├── mangabaka.py             # MangaBaka API v1 Full Manga/Novel Tracker (openid scope + ongoing-completion safeguard)
│   ├── mangaupdates.py          # MangaUpdates API v1 metadata-only enricher (aliases, hiatus & anime adaptation notes)
│   ├── simkl.py                 # Simkl Pull & Push (Movies, TV, K-Drama & Anime)
│   ├── trakt.py                 # Trakt.tv Pull, Push & automatic refresh_token rotation
│   ├── catalog_search.py        # Local catalog cache, AniList/iTunes/TVMaze search, prefetch & release calendar
│   ├── enrichment.py            # 7-stage auto-enrichment (cache -> AniList -> MangaBaka -> Comick -> MangaDex -> MU -> MAL/Jikan)
│   ├── link_finder.py           # Opt-in 2-pass Auto-Link Finder (trackers + polite httpx probe) & Broken-Link Health Scanner
│   ├── release_checker.py       # On-demand (24h cached) latest chapter/episode checker (AniList, MangaBaka, MangaDex, MU)
│   └── recommendations.py       # Local "For You (8+ Rated)" recommendation engine (AniList + MangaBaka, owned exclusion)
│
├── routers/                     # FastAPI APIRouter Endpoints
│   ├── __init__.py
│   ├── core.py                  # Serves /, /index.html, /quick-link bookmarklet bridge, /cover-proxy, /sw.js, /manifest.json & /static/*
│   ├── auth.py                  # /api/status, /api/auth/login, /api/auth/setup, /api/auth/logout*, /api/users
│   ├── media.py                 # CRUD, bulk, import, enrich, enrich-file, discover-links, quick-link, unread, check-releases, domain-migrate, check-links, stats/activity
│   ├── catalog.py               # /api/search, /api/catalog, /api/catalog/recommendations, /api/catalog/prefetch, /api/enrich/search, /api/calendar
│   ├── sync.py                  # /api/oauth/*, /api/{provider}/{direction} (6 providers)
│   ├── sharing.py               # /api/items/share, /api/items/clone
│   └── admin.py                 # /api/admin/*, /api/network-info, /api/tailscale-serve
│
├── index.html                   # Main HTML shell (Unread/Reminders/Activity pills, Hide Hiatus, Bulk Hiatus & ?v=7.0 scripts)
├── sw.js                        # v7.0 Network-First PWA Shell (3.5s timeout) + Cache-First Cover Artwork Worker
│
├── static/                      # Frontend Assets (Split Modular JS + Local Vendor Libraries)
│   ├── js/
│   │   ├── offline-store.js     # IndexedDB vault snapshot, coalesced +/- offline queue, adaptation cache & storage.persist()
│   │   ├── api.js               # Global state, CSRF/timeout apiFetch, hiatus/unread helpers, theme cross-fade & Tailscale auto-sync
│   │   ├── site-icons.js        # Auto-generated Base64 32x32 icon dictionary + Anime Nexus inline SVG
│   │   ├── site-registry.js     # 30-site daily registry (incl. ManhuaUS), smart chapter jump, card strip & floating popover
│   │   ├── notifications.js     # Dedicated Unread Chapters panel + Season Reminders + App Activity UI
│   │   ├── account.js           # Auth, first-run setup, sharing, admin panel, logout cache wipe & network/QR modal
│   │   ├── catalog.js           # Central catalog search & "For You (8+ Rated)" discovery tab UI
│   │   ├── sync.js              # 1-Click OAuth popup, Unified Sync All + live progress bar & Dry-Run preview UI
│   │   ├── media-data.js        # Backup/Import, Option B File-Only Enricher, Bookmarklet, Batch Auto-Link, Domain Swapper & Link Health
│   │   ├── media-modals.js      # Stats + Activity Heatmap, Detail (Linked-ID strip, Auto-Link Finder, Hiatus, Quicksearch) & Edit Modal
│   │   └── media.js             # 3D hover cards, top-right status & +N New badges, filters, sorting, optimistic +/- & events
│   ├── styles.css               # Dark + Light Mode CSS, 3D hover/modal/theme transitions, status pills, heatmap & sync progress bar
│   ├── tailwind-input.css       # Tailwind source directives
│   ├── tailwind-built.css       # Locally compiled minified Tailwind CSS
│   ├── modals-account.html      # Tri-panel Notifications, Account, Sharing, Admin, Unified Sync All + Progress Bar & Network modals
│   ├── modals-vault.html        # Detail, Edit, Catalog + For You, Stats + Heatmap, Data/Tools/Bookmarklet & Calendar modals
│   └── vendor/                  # Local offline-safe libs: lucide.min.js, qrcode.min.js, xlsx.full.min.js
│
└── tests/                       # Modular Pytest Verification Suite (24 automated tests)
    ├── __init__.py
    ├── conftest.py
    ├── test_auth.py
    ├── test_security.py
    ├── test_media.py
    ├── test_sync.py
    ├── test_oauth.py
    ├── test_backups.py
    ├── test_migrations.py
    ├── test_sharing.py
    └── test_v7_features.py
```

## Layer Overview

| Path | Role |
| --- | --- |
| Root (`*.py`, `*.json`, `*.js`) | FastAPI entry point, ASGI/CLI runners, config, Pydantic schemas, network/TLS helpers, and build configs |
| `scripts/` | Local asset utility for resizing icons and generating Base64 `site-icons.js` |
| `security/` | Argon2id password hashing, MultiFernet encryption, rate limiting, session cookies, and CSRF/Origin/Host guards |
| `database/` | SQLite WAL connection management, schema migrations (`v5`→`v7.0`), and 6 domain repositories |
| `services/` | Core business workflows separating route handlers from SQLite queries and external APIs |
| `integrations/` | Isolated API clients (6 trackers + MangaUpdates), enrichment, auto-link finder, release checker, and recommendations |
| `routers/` | FastAPI `APIRouter` modules exposing core HTML/PWA assets and `/api/*` endpoints |
| `static/` | Modular vanilla JS frontend, Tailwind/custom stylesheets, modal HTML partials, and offline vendor libraries |
| `tests/` | Pytest verification suite covering 24 automated tests across auth, security, media, sync, OAuth, backups, migrations, sharing, and v7 features |

## Interactive API Documentation

Once the server is running (`python app.py`), open FastAPI's built-in interactive Swagger UI docs at [http://localhost:8080/docs](http://localhost:8080/docs) (or `https://localhost:8080/docs` when running with `--lan`).

## Architecture & Security

```mermaid
flowchart TD
    Client["Browser / Mobile PWA<br/>(Vanilla JS + IndexedDB + Service Worker)"]
    Access["Localhost / LAN HTTPS / Tailscale Serve (.ts.net)"]
    Security["FastAPI App & Security Middleware<br/>(Argon2id, HttpOnly Sessions, CSRF, CSP, Rate Limit)"]
    Routers["APIRouters<br/>(core, auth, media, catalog, sync, sharing, admin)"]
    Services["Service Layer<br/>(auth, media, sync, backup, sharing)"]
    DB[("SQLite WAL + MultiFernet<br/>(Domain Repositories & Encrypted .db.enc Backups)")]
    Trackers["External Integrations<br/>(AniList, MAL, Comick, MangaBaka, Simkl, Trakt, MU)"]

    Client --> Access --> Security --> Routers --> Services
    Services --> DB
    Services --> Trackers
```