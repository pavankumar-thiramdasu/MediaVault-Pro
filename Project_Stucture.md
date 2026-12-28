MediaVault/
│
├── app.py                       # FastAPI application factory, CSRF/CSP middleware (incl. /sw.js cover CSP) & server runner
├── asgi.py                      # ASGI production entry point (Uvicorn / Gunicorn on Ubuntu VM)
├── cli.py                       # Command-line maintenance utility (init-db, backups, key rotation, export/restore key)
├── config.py                    # Environment settings, session timeouts & project-relative path resolver
├── dependencies.py              # FastAPI Depends(): auth, admin guard, IP extractor & OAuth popup renderer
├── schemas.py                   # Shared Pydantic v2 BaseModel schemas (FastAPI + AI/MCP ready)
├── network.py                   # LAN IP, Tailscale IP/DNS, Tailscale Serve & self-signed SAN TLS cert helpers
├── requirements.txt             # Python dependencies (--only-binary=:all: friendly for Python 3.14)
├── package.json                 # Tailwind CSS v3 local build scripts
├── tailwind.config.js           # Tailwind content scan config
├── README.md                    # Setup, v6.3 feature overview, Tailscale/mobile usage & CLI reference
├── ProjectStucture.md           # Modular project directory map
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
│   ├── migrations.py            # init_sqlite_db(), v5->v6.x FK CASCADE table rebuilds & B-tree indexes
│   └── repositories/
│       ├── __init__.py
│       ├── users.py             # First-run admin setup, user CRUD & preferences
│       ├── media.py             # Media CRUD, non-destructive _merge_links, bulk edit, import diff & consistency check
│       ├── oauth.py             # Single-use OAuth states, encrypted user settings & server OAuth config
│       ├── backups.py           # Verified encrypted (.db.enc) backups, restore & security/error logs
│       ├── sharing.py           # Private vs. shared vault queries & selective item sharing updates
│       └── notifications.py     # App notifications, activity history, 1-click undo snapshots & reminders
│
├── services/                    # Business Logic & Workflow Layer
│   ├── __init__.py
│   ├── auth_service.py          # Login, setup, session creation & password rotation workflows
│   ├── media_service.py         # Vault CRUD, metadata enrichment, import apply, undo snapshots & activity logging
│   ├── sync_service.py          # Dry-run diff calculator, Caught-Up preservation & provider pull/push orchestration
│   ├── backup_service.py        # Backup verification, plaintext download guard & key rotation workflows
│   └── sharing_service.py       # Cross-user read-only vault access & item cloning workflows
│
├── integrations/                # External APIs (1 Dedicated Module per Provider / Pipeline)
│   ├── __init__.py
│   ├── http_client.py           # Shared HTTP client with HTTP 429 retry backoff & OAuth credential lookup
│   ├── oauth.py                 # OAuth 2.0 PKCE authorize URL builder & session-bound callback token exchange
│   ├── anilist.py               # AniList GraphQL Pull, Smart Delta Push & SEQUEL relation extractor
│   ├── mal.py                   # MyAnimeList REST v2 Pull, Smart Delta Push & AniList cross-enrichment
│   ├── simkl.py                 # Simkl Pull & Push (Movies, TV, K-Drama & Anime)
│   ├── trakt.py                 # Trakt.tv Pull, Push & automatic refresh_token rotation
│   ├── catalog_search.py        # Local catalog cache, AniList/iTunes/TVMaze search, prefetch & release calendar
│   └── enrichment.py            # 4-stage auto-enrichment (catalog_cache -> AniList -> MangaDex -> MAL/Jikan)
│
├── routers/                     # FastAPI APIRouter Endpoints
│   ├── __init__.py
│   ├── core.py                  # Serves /, /index.html, /sw.js, /manifest.json, /icon.svg & /static/*
│   ├── auth.py                  # /api/status, /api/auth/login, /api/auth/setup, /api/auth/logout*, /api/users
│   ├── media.py                 # /api/items, /api/items/bulk, /api/items/import-*, /api/items/enrich, /api/undo
│   ├── catalog.py               # /api/search, /api/catalog, /api/catalog/prefetch, /api/enrich/search, /api/calendar
│   ├── sync.py                  # /api/oauth/*, /api/{provider}/{direction}
│   ├── sharing.py               # /api/items/share, /api/items/clone
│   └── admin.py                 # /api/admin/*, /api/network-info, /api/tailscale-serve
│
├── index.html                   # Main HTML shell (password eye toggles, offline pill & modular script loader)
├── sw.js                        # v6.3.1 Network-First PWA Shell (3.5s timeout) + Cache-First Cover Artwork Worker
│
├── static/                      # Frontend Assets (Split Modular JS + Local Vendor Libraries)
│   ├── js/
│   │   ├── offline-store.js     # IndexedDB vault snapshot, coalesced +/- offline queue, adaptation cache & storage.persist()
│   │   ├── api.js               # Global state, CSRF/timeout apiFetch, Offline Mode & non-destructive Tailscale auto-sync
│   │   ├── site-icons.js        # Auto-generated Base64 32x32 icon dictionary + Anime Nexus inline SVG
│   │   ├── site-registry.js     # 22-site daily registry, smart chapter jump, card icon strip, scrollable popover & password toggle
│   │   ├── notifications.js     # Season reminders, stalled nudges & activity notifications UI
│   │   ├── account.js           # Auth, first-run setup, sharing, admin panel, logout cache wipe & network/QR modal
│   │   ├── catalog.js           # Central catalog & online metadata search UI
│   │   ├── sync.js              # 1-Click OAuth popup, Dry-Run preview & provider sync UI
│   │   ├── media-data.js        # JSON/Excel export, import preview/apply & 1-click missing metadata enrichment
│   │   ├── media-modals.js      # Stats, Detail Modal (Quicksearch, Fan Wiki, Anime Adaptation banner) & Edit Matcher
│   │   └── media.js             # Card/list rendering, filters, sorting, optimistic +/- progress & declarative events
│   ├── styles.css               # Dark + Light Mode CSS, card grid, site pills, scrollable detail boxes & offline banner
│   ├── tailwind-input.css       # Tailwind source directives
│   ├── tailwind-built.css       # Locally compiled minified Tailwind CSS
│   ├── modals-account.html      # Account, List Sharing, Admin, Sync & Network/QR modal partials
│   ├── modals-vault.html        # Detail, Edit, Catalog Search, Stats, Data/Import, Calendar & Notifications modal partials
│   └── vendor/                  # Local offline-safe libs: lucide.min.js, qrcode.min.js, xlsx.full.min.js
│
└── tests/                       # Modular Pytest Verification Suite
    ├── __init__.py
    ├── conftest.py
    ├── test_auth.py
    ├── test_security.py
    ├── test_media.py
    ├── test_sync.py
    ├── test_oauth.py
    ├── test_backups.py
    ├── test_migrations.py
    └── test_sharing.py