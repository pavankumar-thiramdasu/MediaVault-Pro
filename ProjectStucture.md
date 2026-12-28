MediaVault/
│
├── app.py                       # FastAPI application factory & cross-platform server runner
├── asgi.py                      # ASGI production entry point (Uvicorn / Gunicorn on Ubuntu VM)
├── cli.py                       # Command-line maintenance utility (backups, key rotation, migrations)
├── config.py                    # Environment settings & path resolver
├── dependencies.py              # FastAPI Depends(): auth, admin guard & CSRF middleware
├── schemas.py                   # Shared Pydantic BaseModel schemas (FastAPI + AI/MCP ready)
├── network.py                   # LAN IP, Tailscale Serve & self-signed TLS helpers
├── requirements.txt             # Project dependencies
│
├── security/                    # [BATCH 1] Dedicated Security & Cryptography Layer
│   ├── __init__.py
│   ├── passwords.py             # Argon2id password hashing & legacy PBKDF2 auto-upgrade
│   ├── encryption.py            # MultiFernet encryption at rest, master key safety & rotation
│   ├── rate_limit.py            # Exponential backoff brute-force login throttling
│   ├── sessions.py              # HttpOnly cookie sessions, sliding idle & absolute expiry
│   └── csrf.py                  # CSRF token verification, Origin check & Host allowlist guard
│
├── database/                    # [BATCH 2 & 3] SQLite WAL Layer & Domain Repositories
│   ├── __init__.py
│   ├── connection.py            # Auto-closing SQLite WAL connection, DB_LOCK & secret redaction
│   ├── migrations.py            # init_sqlite_db(), v5->v6.1 FK table rebuilds & B-tree indexes
│   └── repositories/
│       ├── __init__.py
│       ├── users.py             # First-run admin setup, user CRUD & preferences
│       ├── media.py             # Media CRUD, bulk edit, import preview/apply & consistency check
│       ├── oauth.py             # Single-use OAuth states, user settings & server OAuth config
│       ├── backups.py           # Verified encrypted (.db.enc) backups, restore & audit/error logs
│       ├── sharing.py           # Private vs. shared vault queries & item sharing updates
│       └── notifications.py     # App notifications, activity history, undo snapshots & reminders
│
├── services/                    # [BATCH 3] Business Logic & Workflow Layer
│   ├── __init__.py
│   ├── auth_service.py          # Login, setup, session creation & password rotation workflows
│   ├── media_service.py         # Vault CRUD with automatic undo snapshots & activity logging
│   ├── sync_service.py          # Dry-run diff calculator & provider pull/push orchestration
│   ├── backup_service.py        # Backup verification, download guard & key rotation workflows
│   └── sharing_service.py       # Cross-user vault cloning & visibility workflows
│
├── integrations/                # [BATCH 4] External APIs (1 Dedicated File per Provider)
│   ├── __init__.py
│   ├── http_client.py           # Shared HTTP client with 429 retry backoff & OAuth cred lookup
│   ├── oauth.py                 # OAuth 2.0 PKCE authorize URL builder & callback token exchange
│   ├── anilist.py               # AniList GraphQL Pull, Smart Delta Push & sequel extractor
│   ├── mal.py                   # MyAnimeList REST v2 Pull, Delta Push & AniList enrichment
│   ├── simkl.py                 # Simkl Pull & Push (Movies, TV, K-Drama & Anime)
│   ├── trakt.py                 # Trakt.tv Pull, Push & automatic refresh_token rotation
│   └── catalog_search.py        # Local catalog cache, AniList/iTunes/TVMaze search & prefetch
│
├── routers/                     # [BATCH 5] FastAPI APIRouter Endpoints
│   ├── __init__.py
│   ├── core.py                  # Serves /, /index.html, /sw.js, /manifest.json, /static/*
│   ├── auth.py                  # /api/status, /api/auth/login, /api/auth/setup, /api/users
│   ├── media.py                 # /api/items, /api/items/bulk, /api/items/import-*, /api/undo
│   ├── catalog.py               # /api/search, /api/catalog, /api/catalog/prefetch, /api/calendar
│   ├── sync.py                  # /api/oauth/*, /api/{provider}/{direction}
│   ├── sharing.py               # /api/items/share, /api/items/clone
│   └── admin.py                 # /api/admin/*, /api/network-info, /api/tailscale-serve
│
├── index.html                   # [BATCH 6] Main HTML shell
├── sw.js                        # [BATCH 6] Network-First PWA Service Worker
│
├── static/                      # [BATCH 6] Frontend Assets
│   ├── js/
│   │   ├── api.js               # State, apiFetch, theme, sanitizers & undo toasts
│   │   ├── account.js           # Auth, setup, sharing, admin panel & network/QR modal
│   │   ├── media.js             # Cards, filters, sorting, +/- progress, bulk edit & modals
│   │   ├── catalog.js           # Central catalog & online metadata search UI
│   │   ├── sync.js              # 1-Click OAuth popup, Dry-Run preview & provider sync UI
│   │   └── notifications.js     # Season reminders, stalled nudges & activity notifications UI
│   ├── styles.css               # Dark + Fixed Light Mode CSS
│   ├── tailwind-built.css       # Copy from existing folder
│   ├── modals-account.html      # Copy from existing folder
│   ├── modals-vault.html        # Copy from existing folder
│   └── vendor/                  # Copy lucide.min.js, qrcode.min.js, xlsx.full.min.js
│
└── tests/                       # [BATCH 7] Modular Pytest Suite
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