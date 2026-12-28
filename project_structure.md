# MediaVault Pro v6.2: Project Structure

**Edition:** FastAPI Modular Edition  
**Stack:** FastAPI + Uvicorn (ASGI), Pydantic v2, SQLite WAL, modular vanilla JavaScript, Argon2id, MultiFernet.

MediaVault Pro v6.2 migrates the v6.1 Flask application into a layered FastAPI project. The frontend remains a lightweight HTML/CSS/JavaScript app, while backend responsibilities are divided into routers, services, repositories, integrations and security modules.

> Based on the supplied FastAPI architecture/study guide and project checklist. The documentation describes the intended structure; the application source and test output were not supplied for independent verification.

## Directory tree

```text
MediaVault/
├── app.py                        # FastAPI factory and local server launcher
├── asgi.py                       # ASGI entry for Uvicorn / deployment
├── cli.py                        # Database and encryption maintenance CLI
├── config.py                     # Environment and runtime path configuration
├── dependencies.py               # FastAPI Depends() auth/admin helpers
├── schemas.py                    # Pydantic v2 request/response models
├── network.py                    # LAN, Tailscale and TLS helpers
├── requirements.txt             # Python dependencies
├── .env.example                  # Safe configuration template
├── .gitignore                    # Runtime files, secrets and backups
├── index.html                    # Main application shell
├── sw.js                         # PWA service worker
├── security/
│   ├── __init__.py
│   ├── passwords.py              # Argon2id and legacy PBKDF2 migration
│   ├── encryption.py             # Fernet/MultiFernet and key lifecycle
│   ├── rate_limit.py             # Login throttling
│   ├── sessions.py               # HttpOnly cookie sessions
│   └── csrf.py                   # CSRF and Origin/Host checks
├── database/
│   ├── __init__.py
│   ├── connection.py             # Auto-closing SQLite WAL connections
│   ├── migrations.py             # Schema and foreign-key migrations
│   └── repositories/
│       ├── __init__.py
│       ├── users.py              # Accounts and preferences
│       ├── media.py              # Media CRUD, imports and bulk operations
│       ├── oauth.py              # OAuth states and encrypted credentials
│       ├── backups.py            # Verified backups, logs and restore
│       ├── sharing.py            # Shared-vault access
│       └── notifications.py      # Activity, reminders and undo
├── services/
│   ├── __init__.py
│   ├── auth_service.py
│   ├── media_service.py
│   ├── sync_service.py
│   ├── backup_service.py
│   └── sharing_service.py
├── integrations/
│   ├── __init__.py
│   ├── http_client.py            # HTTP 429/timeout retry handling
│   ├── oauth.py                  # OAuth authorization and callbacks
│   ├── anilist.py
│   ├── mal.py
│   ├── simkl.py
│   ├── trakt.py
│   └── catalog_search.py
├── routers/
│   ├── __init__.py
│   ├── core.py
│   ├── auth.py
│   ├── media.py
│   ├── catalog.py
│   ├── sync.py
│   ├── sharing.py
│   └── admin.py
├── static/
│   ├── js/
│   │   ├── api.js
│   │   ├── account.js
│   │   ├── media.js
│   │   ├── catalog.js
│   │   ├── sync.js
│   │   └── notifications.js
│   ├── styles.css
│   ├── tailwind-built.css
│   ├── modals-account.html
│   ├── modals-vault.html
│   └── vendor/                  # Local Lucide, SheetJS and QRCode assets
└── tests/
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
```

The architecture notes refer to a modular test suite as **nine modules**, while the supplied folder tree names eight `test_*.py` modules plus `conftest.py`. Use the actual repository contents as authoritative.

## How the layers work

1. **Frontend (`static/js/`)** sends JSON requests with the `mv_session` cookie and CSRF header.
2. **Router (`routers/`)** receives the request, validates Pydantic schemas and enforces dependencies such as `get_current_user`.
3. **Service (`services/`)** applies business rules, such as sync-lock behavior, undo snapshots or import conflict resolution.
4. **Repository (`database/repositories/`)** reads/writes SQLite; **integration (`integrations/`)** calls provider APIs.
5. **Response** returns structured JSON to update the UI.

## Main improvements over Flask v6.1

- Flask Blueprints become FastAPI `APIRouter` modules.
- Request validation moves to Pydantic v2 models in `schemas.py`.
- Authentication/admin guards use `Depends()` in `dependencies.py`.
- Uvicorn serves the ASGI application; `asgi.py` provides a deployment entry point.
- Provider integrations and database repositories are split into focused modules.
- The frontend is divided into six JavaScript modules.
- FastAPI generates interactive OpenAPI documentation at `/docs` when enabled.

## Features retained

- Five categories: Anime, Manga/Manhwa/Manhua, Light/Web Novels, Movies and TV Shows (including K-Dramas).
- One-click OAuth for AniList, MAL, Simkl and Trakt.
- SQLite WAL, Argon2id, HttpOnly sessions, CSRF and encrypted OAuth secrets/backups.
- Central Catalog, release reminders, progress tracking, import previews, undo, sharing and sync protection.
- Local/LAN/Tailscale hosting and PWA static asset support.
- Direct episode/chapter link templates using `{progress}` and `{next}` where supported.

## Run and verify

```powershell
python -m pip install --only-binary=:all: -r requirements.txt
python app.py
# Or for LAN/Tailscale IP mode
python app.py --lan
```

- App: `http://localhost:8080/index.html`
- FastAPI interactive docs: `http://localhost:8080/docs`
- Tests: `python -m pytest tests/ -v`

For an Ubuntu deployment, the supplied guide describes Uvicorn bound to `127.0.0.1:8080`, a systemd service, and Tailscale Serve as the HTTPS entry point. Do not expose the API docs or administration endpoints to untrusted users without reviewing access controls.

## Runtime and secret files

Keep `mediavault.db`, WAL/SHM files, `.env`, `.mediavault.key`, `.setup_token`, backups, logs and private TLS keys out of Git. Back up the master encryption key separately from encrypted `.db.enc` archives.

## Related documentation

- [`README.md`](README.md): Setup, CLI maintenance and deployment.
- [`MediaVault_v6.2_FastAPI_Architecture_and_Study_Guide.md`](MediaVault_v6.2_FastAPI_Architecture_and_Study_Guide.md): Developer study guide for the Flask-to-FastAPI migration.
