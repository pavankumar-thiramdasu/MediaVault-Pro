[← Back to README](../README.md)

# MediaVault Pro v7.1 — Project Structure

Modular directory map for the **FastAPI** edition of **MediaVault Pro** (`v7.1`).

## Directory Tree

```text
MediaVault Pro v7.1/
│
├── app.py                       # FastAPI factory, strict script-src 'self' CSP, CSRF middleware & server runner
├── asgi.py                      # ASGI production entry point (Uvicorn / Gunicorn on Ubuntu VM)
├── cli.py                       # CLI maintenance & side file-enricher utility (init-db, backups, rotate-keys, enrich-file)
├── config.py                    # Environment settings, session timeouts & project-relative path resolver
├── dependencies.py              # FastAPI Depends(): auth, admin guard, IP extractor & OAuth popup renderer
├── schemas.py                   # Pydantic v2 schemas (CRUD, allowlisted settings, Auto-Links, Collections, Wrapped)
├── network.py                   # LAN IP, Tailscale IP/DNS, Tailscale Serve & self-signed SAN TLS cert helpers
├── requirements.txt             # Python dependencies (--only-binary=:all: friendly for Python 3.14)
├── package.json                 # Tailwind CSS v3 local build scripts
├── tailwind.config.js           # Tailwind content scan config
├── README.md                    # Setup, v7.1 feature overview, Tailscale/mobile usage & CLI reference
│
├── docs/                        # Project Documentation & Screenshots
│   ├── Project_Structure.md
│   ├── v7.1-highlights.md
│   ├── MediaVault_pro_v7.1_FastAPI_Architecture_and_Study_Guide.md
│   ├── MediaVault_pro_v7.1_Setup_and_Operations_Instructions.md
│   └── screenshots.md
│
├── scripts/                     # Local Developer & Asset Utilities
│   └── build_site_icons.py      # Resizes local icons (32x32) & builds Base64 static/js/site-icons.js (supports --fetch)
│
├── security/                    # Dedicated Security & Cryptography Layer
│   ├── __init__.py
│   ├── passwords.py             # Argon2id password hashing (9-128 chars) & transparent legacy PBKDF2 auto-upgrade
│   ├── encryption.py            # MultiFernet encryption at rest, master key fail-closed guard & key rotation
│   ├── rate_limit.py            # Exponential backoff brute-force login throttling
│   ├── sessions.py              # SHA-256 hashed session tokens at rest, HttpOnly mv_session cookies & sliding expiry
│   └── csrf.py                  # Constant-time CSRF token check, Origin check & Host allowlist guard
│
├── database/                    # SQLite WAL Layer & Domain Repositories
│   ├── __init__.py
│   ├── connection.py            # Auto-closing SQLite WAL connection, DB_LOCK & log secret redaction
│   ├── migrations.py            # init_sqlite_db(), v5->v7.1 FK CASCADE migrations, rich-details & collections tables
│   └── repositories/
│       ├── __init__.py
│       ├── users.py             # First-run admin setup, user CRUD & preferences
│       ├── oauth.py             # Single-use OAuth states, encrypted user settings & server OAuth config
│       ├── backups.py           # Verified encrypted (.db.enc) backups, restore & security/error logs
│       ├── sharing.py           # Private vs. shared vault queries & selective item sharing updates
│       ├── notifications.py     # App notifications, activity history, 1-click undo snapshots & reminders
│       └── media/               # Modular Media Repository Package (8 modules + full __init__.py re-exports)
│           ├── __init__.py
│           ├── helpers.py       # Pure title normalization, link-merge & multi-key lookup helpers
│           ├── queries.py       # Vault reads & local catalog_cache queries
│           ├── mutations.py     # Item upserts, batch saves, bulk edits, field restore & consumption_log writes
│           ├── bulk.py          # Multi-site import preview/apply, deduplication & consistency repair
│           ├── links.py         # Non-destructive link append, domain migration & 24h discovery cache
│           ├── analytics.py     # Activity heatmap, streaks, 12-week trends & Yearly Wrapped aggregator
│           ├── rich_details.py  # 7-day SQLite cache for lazy-loaded AniList/Jikan rich metadata
│           └── collections.py   # Custom Collections CRUD & item membership queries
│
├── services/                    # Business Logic & Workflow Layer
│   ├── __init__.py
│   ├── auth_service.py          # Login, setup, session creation & password rotation workflows
│   ├── media_service.py         # Vault CRUD, Auto-Links, Bookmarklet, Releases, Rich Details, Wrapped & Collections
│   ├── sync_service.py          # Dry-run diff calculator, Caught-Up preservation & 6-provider sync orchestration
│   ├── backup_service.py        # Backup verification, plaintext download guard & key rotation workflows
│   └── sharing_service.py       # Cross-user read-only vault access & item cloning workflows
│
├── integrations/                # External APIs (1 Dedicated Module per Provider / Pipeline)
│   ├── __init__.py
│   ├── http_client.py           # Shared HTTP client with HTTP 429 retry backoff & OAuth credential lookup
│   ├── oauth.py                 # OAuth 2.0 PKCE authorize URL builder & session-bound callback token exchange
│   ├── anilist.py               # AniList GraphQL Pull/Push, SEQUEL extractor & lazy Rich Details (+ Jikan fallback)
│   ├── mal.py                   # MyAnimeList REST v2 Pull, Smart Delta Push & AniList cross-enrichment
│   ├── comick.py                # Comick.dev Library API v1 Pull, Smart Delta Push & /titles lookup
│   ├── mangabaka.py             # MangaBaka API v1 Full Manga/Novel Tracker (openid scope + ongoing safeguard)
│   ├── mangaupdates.py          # MangaUpdates API v1 metadata-only enricher (aliases, hiatus & adaptation notes)
│   ├── simkl.py                 # Simkl Pull & Push (Movies, TV, K-Drama & Anime)
│   ├── trakt.py                 # Trakt.tv Pull, Push & automatic refresh_token rotation
│   ├── catalog_search.py        # Local catalog cache, AniList/iTunes/TVMaze search, prefetch & release calendar
│   ├── enrichment.py            # 7-stage auto-enrichment (cache -> AniList -> MangaBaka -> Comick -> MangaDex -> MU -> MAL)
│   ├── link_finder.py           # Opt-in 2-pass Auto-Link Finder (trackers + polite httpx probe) & Broken-Link Scanner
│   ├── release_checker.py       # On-demand (24h cached) latest chapter/episode checker (AniList, MangaBaka, MangaDex, MU)
│   └── recommendations.py       # Local "For You (8+ Rated)" recommendation engine (AniList + MangaBaka, owned exclusion)
│
├── routers/                     # FastAPI APIRouter Endpoints
│   ├── __init__.py
│   ├── core.py                  # Serves /, /index.html, confirmed /quick-link bridge, /cover-proxy, /sw.js & /static/*
│   ├── auth.py                  # /api/status, /api/auth/*, /api/settings (allowlisted) & /api/users
│   ├── media.py                 # CRUD, bulk, import, enrich*, links, releases, unread, rich-details, wrapped & collections
│   ├── catalog.py               # /api/search, /api/catalog, /api/catalog/recommendations, /api/enrich/search & /api/calendar
│   ├── sync.py                  # /api/oauth/*, /api/{provider}/{direction} (6 providers)
│   ├── sharing.py               # /api/items/share, /api/items/clone
│   └── admin.py                 # /api/admin/*, /api/network-info, /api/tailscale-serve
│
├── index.html                   # Quiet header, clean sidebar + Tools drawer, collapsible Filters & v7.1 modular scripts
├── sw.js                        # v7.1 Network-First PWA Shell (3.5s timeout) + Cache-First Cover Artwork Worker
│
├── static/                      # Frontend Assets (18 CSP-Safe Vanilla JS Modules + Local Vendor Libraries)
│   ├── js/
│   │   ├── offline-store.js     # IndexedDB vault snapshot, delta/direct offline queue & storage.persist()
│   │   ├── api.js               # Global state, CSRF/timeout apiFetch, conflict-safe offline merge & theme cross-fade
│   │   ├── site-icons.js        # Auto-generated Base64 32x32 icon dictionary + Anime Nexus inline SVG
│   │   ├── site-registry.js     # 30-site daily registry (incl. ManhuaUS), smart chapter jump, card strip & popover
│   │   ├── notifications.js     # Unified header bell badge + Unread Chapters, Season Reminders & Activity UI
│   │   ├── account.js           # Auth, first-run setup, sharing, admin panel, logout wipe, network QR & modal router
│   │   ├── catalog.js           # Central catalog search & "For You (8+ Rated)" discovery tab UI
│   │   ├── sync.js              # 1-Click OAuth popup, Unified Sync All + live progress bar & Dry-Run preview UI
│   │   ├── media-data.js        # Backup/Import, Option B File Enricher, Bookmarklet, Batch Auto-Link & Domain Tools
│   │   ├── modal-stats.js       # Vault Statistics, Activity Heatmap, Streaks & Yearly Wrapped recap UI
│   │   ├── modal-detail.js      # Sleek 6-tab Detail Modal, rich-details loader, <br> cleaner & malSync:: handler
│   │   ├── modal-edit.js        # Short progressive +Add / full Edit modal, metadata matcher & vault modal router
│   │   ├── media-filters.js     # Collapsible Filters panel, Manga/Manhwa/Manhua format pills, search, sort & filter
│   │   ├── media-cards.js       # Grid/List cards, top-right status & +N New badges & live progress UI sync
│   │   ├── palette-smartlists.js# Global Ctrl+K Command Palette & Saved Smart Lists presets
│   │   ├── today.js             # Dedicated Today view with per-title cadence & catch-up cost estimates
│   │   ├── collections.js       # SQLite-backed Custom Collections filter bar & Detail Modal picker
│   │   └── media-actions.js     # Tools drawer, overflow menu, calendar, bulk edit, optimistic +/- & bootstrap
│   ├── styles.css               # Dark + Light Mode CSS, clean hover lift, tab cross-fade, cmdk, Today & Wrapped
│   ├── tailwind-input.css       # Tailwind source directives
│   ├── tailwind-built.css       # Locally compiled minified Tailwind CSS
│   ├── modals-account.html      # CSP-safe Notifications, Account, Sharing, Admin, Unified Sync & Network modals
│   ├── modals-vault.html        # CSP-safe Calendar, Stats, Short +Add/Edit, 6-Tab Detail, Catalog & Data modals
│   └── vendor/                  # Local offline-safe libs: lucide.min.js, qrcode.min.js, xlsx.full.min.js
│
└── tests/                       # Modular Pytest Verification Suite (31 automated tests)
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
| `security/` | Argon2id password hashing, MultiFernet encryption, rate limiting, SHA-256 hashed session cookies, and CSRF/Origin/Host guards |
| `database/` | SQLite WAL connection management, schema migrations (`v5`→`v7.1`), and modular domain repositories (incl. `media/` package) |
| `services/` | Core business workflows separating route handlers from SQLite queries and external APIs |
| `integrations/` | Isolated API clients (6 trackers + MangaUpdates + Jikan fallback), enrichment, auto-link finder, release checker, and recommendations |
| `routers/` | FastAPI `APIRouter` modules exposing core HTML/PWA assets and `/api/*` endpoints |
| `static/` | 18 CSP-safe vanilla JS modules (zero inline handlers), Tailwind/custom stylesheets, modal HTML partials, and offline vendor libraries |
| `tests/` | Pytest verification suite covering 31 automated tests across auth, security, media, sync, OAuth, backups, migrations, sharing, and v7.0/v7.1 features |

## Interactive API Documentation

Once the server is running (`python app.py`), open FastAPI's built-in interactive Swagger UI docs at [http://localhost:8080/docs](http://localhost:8080/docs) (or `https://localhost:8080/docs` when running with `--lan`).

## Architecture & Security

```mermaid
flowchart TD
    Client["Browser / Mobile PWA<br/>(Strict CSP Vanilla JS + IndexedDB + Service Worker)"]
    Access["Localhost / LAN HTTPS / Tailscale Serve (.ts.net)"]
    Security["FastAPI App & Security Middleware<br/>(Argon2id, Hashed Sessions, CSRF, script-src 'self', Rate Limit)"]
    Routers["APIRouters<br/>(core, auth, media, catalog, sync, sharing, admin)"]
    Services["Service Layer<br/>(auth, media, sync, backup, sharing)"]
    DB[("SQLite WAL + MultiFernet<br/>(Modular Repositories, Rich Cache & Collections)")]
    Trackers["External Integrations<br/>(AniList, MAL/Jikan, Comick, MangaBaka, Simkl, Trakt, MU)"]

    Client --> Access --> Security --> Routers --> Services
    Services --> DB
    Services --> Trackers
```