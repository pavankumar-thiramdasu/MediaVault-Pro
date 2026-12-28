# MediaVault Pro v6.2: FastAPI Architecture, Security & AI Study Guide

**Complete reference:** Modular codebase, Flask-to-FastAPI migration, security, Ubuntu/Tailscale deployment, and Pydantic/MCP/LangGraph/RAG learning paths.

## 1. Architecture Overview & Why FastAPI Is Faster

MediaVault Pro v6.2 is a self-hosted, local-first personal media tracker for Anime, Manga/Manhwa/Manhua, Light & Web Novels, Movies, and TV Shows (including K-Dramas). The v6.2 release migrates the monolithic Flask v6.1 codebase into a clean, modular FastAPI architecture designed both for production reliability and hands-on developer study.

**1. Asynchronous ASGI Server:** HTTP/1.1 Keep-Alive via Uvicorn:

Unlike Python's standard wsgiref server (which defaults to HTTP/1.0 and opens a new TCP socket per asset), Uvicorn maintains persistent HTTP/1.1 Keep-Alive connections and processes requests over an event loop.

**2. Compiled JSON Parsing:** Rust-Backed Validation (Pydantic v2):

Every incoming request body is validated by Pydantic v2 (pydantic-core / jiter), executing JSON parsing and schema validation in compiled Rust.

**3. Zero Lock Contention:** Auto-Closing SQLite WAL Connections:

All database operations use a custom \_AutoClosingSQLiteConnection context manager with Write-Ahead Logging (WAL), ensuring file handles close immediately after every query.

## 2. Complete Modular Directory & File Map

The codebase is organized into 5 distinct backend layers (Entry/Config, Security, Database Repositories, Business Services, External Integrations, and FastAPI Routers) plus 6 focused frontend JavaScript modules:

| **Layer / Folder** | **File Path** | **Primary Responsibility & Study Focus** |
|----|----|----|
| **Root Entry & Config** | app.py | FastAPI application factory (create_app), CSRF/CSP middleware, and CLI server runner. |
| **Root Entry & Config** | asgi.py | Production ASGI entry point for Uvicorn / Gunicorn on Ubuntu Linux VMs. |
| **Root Entry & Config** | cli.py | Command-line maintenance tool (init-db, backup, list-backups, rotate-keys, export-key). |
| **Root Entry & Config** | config.py | Environment variable loader, project-relative path resolver, and baseline config snapshot. |
| **Root Entry & Config** | schemas.py | Pydantic BaseModel request/response schemas (core skill for MCP tools & LangGraph state). |
| **Root Entry & Config** | dependencies.py | FastAPI Depends() functions: get_current_user, require_admin, cookie & IP extractors. |
| **Root Entry & Config** | network.py | Cross-platform LAN IP, Tailscale IP/DNS discovery, Windows Firewall, and X.509 SAN TLS certs. |
| **Security (security/)** | passwords.py | Argon2id password hashing (\$argon2id\$), 9-128 char policy, and transparent PBKDF2 upgrade. |
| **Security (security/)** | encryption.py | MultiFernet (AES-128-CBC + HMAC-SHA256) secret/backup encryption at rest & key rotation. |
| **Security (security/)** | rate_limit.py | Exponential backoff brute-force login throttling per IP and per account. |
| **Security (security/)** | sessions.py | HttpOnly cookie session creation, 30-min sliding idle timeout, and 7-day absolute expiry. |
| **Security (security/)** | csrf.py | Constant-time CSRF token check, Origin vs. Host verification, and trusted proxy guard. |
| **Database (database/)** | connection.py | Auto-closing SQLite WAL connection factory, threading RLock, and log secret redaction. |
| **Database (database/)** | migrations.py | Pre-migration encrypted backup check, v5-\>v6.2 FK CASCADE table rebuilds, and B-tree indexes. |
| **Repositories** | repositories/users.py | First-run admin setup, user authentication, and admin user list queries. |
| **Repositories** | repositories/media.py | Media CRUD, sync-lock protection, provenance tracking, bulk edit, import diff, consistency repair. |
| **Repositories** | repositories/oauth.py | Atomic single-use OAuth state tokens, encrypted user settings, and server OAuth credentials. |
| **Repositories** | repositories/backups.py | Online SQLite backups, Fernet .db.enc encryption, PRAGMA integrity_check, and audit/error logs. |
| **Repositories** | repositories/sharing.py | Multi-user shared vault queries and selective item sharing updates. |
| **Repositories** | repositories/notifications.py | Activity history, 1-click undo snapshots, perishable notifications, and reminder states. |
| **Services (services/)** | auth_service.py | Status payload builder, self-service username/password update workflow, admin user actions. |
| **Services (services/)** | media_service.py | Media save, delete, bulk update, import preview/apply, and consistency workflows. |
| **Services (services/)** | sync_service.py | Dry-run diff calculator, Caught-Up status preservation, and provider sync dispatcher. |
| **Services (services/)** | backup_service.py | Admin backup creation, plaintext confirmation guard, restore, and key rotation workflows. |
| **Services (services/)** | sharing_service.py | Read-only shared vault access enforcement (403 check) and item cloning workflow. |
| **Integrations** | http_client.py | Resilient HTTP/JSON client with HTTP 429 Retry-After backoff and OAuth credential lookup. |
| **Integrations** | oauth.py | OAuth 2.0 PKCE authorize URL builder and strict session-bound callback token exchange. |
| **Integrations** | anilist.py | AniList GraphQL Pull, Smart Delta Push, and SEQUEL relation alert extractor. |
| **Integrations** | mal.py | MyAnimeList REST v2 Pull, Smart Delta Push, and AniList GraphQL cross-enrichment. |
| **Integrations** | simkl.py | Simkl Pull & Push for Anime, Movies, and TV Shows (with K-Drama normalization). |
| **Integrations** | trakt.py | Trakt.tv Pull, Push, and automatic HTTP 401 refresh_token rotation. |
| **Integrations** | catalog_search.py | Central catalog prefetcher (AniList + Marvel/DC), multi-API search, and release calendar engine. |
| **Routers (routers/)** | core.py, auth.py, media.py, catalog.py, sync.py, sharing.py, admin.py | 7 modular FastAPI APIRouter files mapping HTTP endpoints to Services and Repositories. |
| **Frontend (static/js/)** | api.js, account.js, notifications.js, media.js, catalog.js, sync.js | 6 modular frontend scripts + Network-First sw.js Service Worker and Light/Dark CSS. |

## 3. How to Read & Trace Any Feature (The 3-Layer Pattern)

When studying the codebase or adding a new feature, every request follows a predictable 3-step path:

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th>Browser UI (static/js/*.js)<br />
│ Sends JSON + Cookie ('mv_session') + Header ('X-CSRF-Token')<br />
▼<br />
1. FastAPI Router (routers/*.py)<br />
│ Validates JSON body via Pydantic (schemas.py) &amp; checks auth via Depends(get_current_user)<br />
▼<br />
2. Service Layer (services/*.py)<br />
│ Orchestrates business rules (creates Undo Snapshot, calls External API or Repo, logs audit event)<br />
▼<br />
3. Repository / Integration Layer (database/repositories/*.py &amp; integrations/*.py)<br />
Executes atomic SQLite WAL queries or outbound GraphQL/REST requests</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

## 4. Flask to FastAPI Study Guide (Bridging to AI, MCP & LangGraph)

Converting MediaVault from Flask to FastAPI directly prepares you for building AI applications with MCP (Model Context Protocol), LangChain/LangGraph, and RAG:

| **Concept** | **Old Flask Pattern (v6.1)** | **New FastAPI Pattern (v6.2)** | **How It Applies to AI / MCP / LangGraph** |
|----|----|----|----|
| **Route Grouping** | Blueprint('vault', \_\_name\_\_) | APIRouter(tags=\['Media Vault'\]) | Organizes microservices, RAG endpoints, and agent webhooks. |
| **Request Validation** | data = request.get_json(silent=True) | payload: BulkUpdateRequest = Body(...) | MCP tool schemas and LangGraph structured outputs use the exact same Pydantic BaseModel classes. |
| **Authentication Guard** | @login_required decorator + flask.g | user: dict = Depends(get_current_user) | Depends() injects vector DB clients, LLM clients, and user permissions into AI routes. |
| **Async & Streaming** | Synchronous WSGI (wsgi.py) | Asynchronous ASGI (asgi.py + Uvicorn) | Required for streaming LLM tokens (SSE/WebSockets) and concurrent async tool calls. |
| **Auto API Docs** | None (manual inspection) | Built-in Swagger UI at /docs | Auto-generates OpenAPI specs that AI agents and OpenAPI toolkits can consume directly. |

## 5. Security & Cryptography Architecture

**• Argon2id Hashing:** Password Security (security/passwords.py):

Uses Argon2id (64 MB memory cost, 3 iterations, 4 parallel lanes) with a 9-to-128 character passphrase policy. Legacy PBKDF2-HMAC-SHA256 accounts are verified and transparently upgraded to Argon2id on login.

**• MultiFernet Authenticated Encryption:** Encryption at Rest (security/encryption.py):

All user OAuth tokens, server OAuth client secrets, and .db.enc SQLite backup archives are encrypted using Fernet (AES-128-CBC + HMAC-SHA256). The master key is stored outside SQLite in .mediavault.key (or MEDIAVAULT_MASTER_KEY). If an existing database contains enc:v1: values and the key is missing, the system fails closed and refuses to overwrite the key.

**• HttpOnly Sessions + Per-Session CSRF:** Cookie & CSRF Protection (security/sessions.py & csrf.py):

Session tokens are stored exclusively in an HttpOnly, SameSite=Lax cookie (mv_session) and are never returned in JSON bodies or URLs. Every state-changing request (POST, PUT, DELETE, PATCH) requires both X-Requested-With: MediaVault and a valid per-session X-CSRF-Token verified via secrets.compare_digest.

## 6. Running on Windows & Deploying to Ubuntu VM with Tailscale

### 6.1 Running Locally on Windows (Python 3.14+)

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th># 1. Install pre-built binary wheels (skips Rust compilation on Python 3.14)<br />
pip install --only-binary=:all: -r requirements.txt<br />
<br />
# 2. Start in Local Laptop Mode (127.0.0.1:8080)<br />
python app.py<br />
<br />
# 3. Start in LAN + Tailscale HTTPS Mode (opens Windows Firewall &amp; generates SAN cert)<br />
python app.py --lan<br />
<br />
# 4. Run the automated 9-module Pytest verification suite<br />
python -m pytest tests/ -v</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

### 6.2 Hosting on an Ubuntu Linux VM (systemd + Uvicorn + Tailscale Serve)

On an Ubuntu VM, the safest production architecture binds Uvicorn to localhost (127.0.0.1:8080) and uses Tailscale Serve as a reverse proxy with automatic, valid .ts.net HTTPS certificates:

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th># Step 1: Create environment &amp; install dependencies on Ubuntu<br />
sudo apt update &amp;&amp; sudo apt install -y python3 python3-venv python3-pip<br />
cd /opt/mediavault<br />
python3 -m venv .venv<br />
source .venv/bin/activate<br />
pip install --only-binary=:all: -r requirements.txt<br />
<br />
# Step 2: Lock down sensitive files<br />
chmod 600 .env .mediavault.key mediavault.db<br />
<br />
# Step 3: Create /etc/systemd/system/mediavault.service<br />
[Unit]<br />
Description=MediaVault Pro v6.2 FastAPI Server<br />
After=network.target tailscaled.service<br />
<br />
[Service]<br />
User=ubuntu<br />
WorkingDirectory=/opt/mediavault<br />
Environment="PATH=/opt/mediavault/.venv/bin"<br />
ExecStart=/opt/mediavault/.venv/bin/uvicorn asgi:app --host 127.0.0.1 --port 8080 --workers 1<br />
Restart=always<br />
RestartSec=3<br />
<br />
[Install]<br />
WantedBy=multi-user.target<br />
<br />
# Step 4: Enable service &amp; expose privately over Tailscale HTTPS<br />
sudo systemctl daemon-reload<br />
sudo systemctl enable --now mediavault<br />
sudo tailscale serve --bg 8080</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

## 7. Direct Episode & Chapter Links (1-Click Watch / Read URL Templates)

MediaVault supports dynamic URL placeholders inside the 'Streaming / Reading Links' field of any entry so you can jump straight to your current or next chapter/episode with one click:

**• Placeholder 1:** {progress} -\> Replaced automatically with your current episode/chapter number (e.g., 45).

**• Placeholder 2:** {next} -\> Replaced automatically with your next episode/chapter number (progress + 1, e.g., 46).

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th># Examples you can paste into 'Streaming / Reading Links' in the Edit Modal:<br />
Read Next: https://example-manga.com/series/solo-leveling/chapter-{next}<br />
Current Ch: https://example-manga.com/series/solo-leveling/chapter-{progress}<br />
Watch Ep: https://crunchyroll.com/watch/series-name/episode-{next}</th>
</tr>
</thead>
<tbody>
</tbody>
</table>
