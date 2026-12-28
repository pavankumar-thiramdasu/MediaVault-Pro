# MediaVault Pro v6.3: FastAPI Architecture & Study Guide

Modular backend, 22-site registry, offline PWA, Tailscale sync, security and AI study reference.

## 1. Architecture Overview & Why FastAPI Is Faster
MediaVault Pro v6.3 is a self-hosted, local-first personal media tracker for Anime, Manga/Manhwa/Manhua, Light & Web Novels, Movies, and TV Shows (including K-Dramas). Building on the modular FastAPI foundation introduced in v6.2, v6.3 adds a unified 22-site daily reading/watching registry with embedded Base64 icons, card-tile smart chapter jumps, Detail Modal Quicksearch & Fan Wiki support, an info-only AniList Anime Adaptation banner, 4-stage metadata auto-enrichment, and persistent mobile Offline Mode with non-destructive Tailscale auto-sync.

- **1. Asynchronous ASGI Server (HTTP/1.1 Keep-Alive via Uvicorn):** Unlike Python's standard wsgiref server (which defaults to HTTP/1.0 and opens a new TCP socket per asset), Uvicorn maintains persistent HTTP/1.1 Keep-Alive connections and processes requests over an async event loop.

- **2. Compiled JSON Parsing (Rust-Backed Validation via Pydantic v2):** Every incoming API payload is validated by Pydantic v2 (pydantic-core / jiter), executing JSON parsing and schema validation in compiled Rust.

- **3. Zero Lock Contention (Auto-Closing SQLite WAL Connections):** All database operations use a custom \_AutoClosingSQLiteConnection context manager with Write-Ahead Logging (WAL), ensuring file handles close immediately after every query while allowing concurrent reads.

- **4. Local-First Offline PWA Architecture (v6.3):** Combines IndexedDB (MediaVaultOffline_v63) with navigator.storage.persist() and a Network-First Service Worker (sw.js v6.3.1) that enforces a 3.5-second Tailscale timeout on shell assets and caches external cover artwork for multi-day offline phone use.

## 2. Complete Modular Directory & File Map (v6.3)
The codebase is organized into 6 backend layers (Entry/Config, Developer Scripts, Security, Database Repositories, Business Services, External Integrations, and FastAPI Routers) plus 11 focused frontend JavaScript modules:

| **Layer / Folder** | **File Path** | **Primary Responsibility & Study Focus** |
|----|----|----|
| **Root Entry & Config** | app.py | FastAPI application factory (create_app), CSRF/CSP middleware (including dedicated /sw.js cover-cache CSP), and CLI server runner. |
| **Root Entry & Config** | asgi.py | Production ASGI entry point for Uvicorn / Gunicorn on Ubuntu Linux VMs. |
| **Root Entry & Config** | cli.py | Command-line maintenance tool (init-db, backup, list-backups, rotate-keys, export-key, restore-key). |
| **Root Entry & Config** | config.py | Environment variable loader, project-relative path resolver, and baseline config snapshot for test isolation. |
| **Root Entry & Config** | schemas.py | Pydantic v2 BaseModel request/response schemas (core skill for MCP tools & LangGraph structured state). |
| **Root Entry & Config** | dependencies.py | FastAPI Depends() functions: get_current_user, require_admin, cookie & IP extractors, OAuth popup renderer. |
| **Root Entry & Config** | network.py | Cross-platform LAN IP, Tailscale IP/DNS discovery, Windows Firewall helper, and X.509 SAN TLS certs. |
| **Scripts (scripts/)** | build_site_icons.py | Converts ./icons/ assets into 32x32 Base64 entries in static/js/site-icons.js (preserves inline SVGs; optional --fetch). |
| **Security (security/)** | passwords.py | Argon2id password hashing (\$argon2id\$), 9-128 char policy, and transparent legacy PBKDF2 upgrade on login. |
| **Security (security/)** | encryption.py | MultiFernet (AES-128-CBC + HMAC-SHA256) secret/backup encryption at rest, fail-closed key guard & rotation. |
| **Security (security/)** | rate_limit.py | Exponential backoff brute-force login throttling per IP and per account. |
| **Security (security/)** | sessions.py | HttpOnly mv_session cookie creation, 30-min sliding idle timeout, and 7-day absolute expiry. |
| **Security (security/)** | csrf.py | Constant-time CSRF token check, Origin vs. Host verification, and trusted proxy allowlist guard. |
| **Database (database/)** | connection.py | Auto-closing SQLite WAL connection factory, threading RLock, and log secret redaction. |
| **Database (database/)** | migrations.py | Pre-migration encrypted backup check, v5-\>v6.x FK CASCADE table rebuilds, and B-tree indexes. |
| **Repositories** | repositories/users.py | First-run admin setup, user authentication, and admin user list queries. |
| **Repositories** | repositories/media.py | Media CRUD, non-destructive \_merge_links, max(progress) merges, sync-lock, bulk edit, import diff & consistency repair. |
| **Repositories** | repositories/oauth.py | Atomic single-use OAuth state tokens, encrypted user settings, and server OAuth credentials. |
| **Repositories** | repositories/backups.py | Online SQLite backups, Fernet .db.enc encryption, PRAGMA integrity_check, and audit/error logs. |
| **Repositories** | repositories/sharing.py | Multi-user shared vault queries and selective item sharing updates. |
| **Repositories** | repositories/notifications.py | Activity history, 1-click undo snapshots, perishable notifications, and reminder states. |
| **Services (services/)** | auth_service.py | Status payload builder, self-service username/password update workflow, and admin user actions. |
| **Services (services/)** | media_service.py | Media save, delete, bulk update, import preview/apply, metadata enrichment, and consistency workflows. |
| **Services (services/)** | sync_service.py | Dry-run diff calculator, Caught-Up status preservation, and provider sync dispatcher. |
| **Services (services/)** | backup_service.py | Admin backup creation, plaintext confirmation guard, restore, and key rotation workflows. |
| **Services (services/)** | sharing_service.py | Read-only shared vault access enforcement (403 check) and cross-user item cloning workflow. |
| **Integrations** | http_client.py | Resilient HTTP/JSON client with HTTP 429 Retry-After backoff and OAuth credential lookup. |
| **Integrations** | oauth.py | OAuth 2.0 PKCE authorize URL builder and strict session-bound callback token exchange. |
| **Integrations** | anilist.py / mal.py | AniList GraphQL Pull/Push/SEQUEL extractor & MyAnimeList REST v2 Pull/Push with cross-enrichment. |
| **Integrations** | simkl.py / trakt.py | Simkl Pull/Push (Movies/TV/K-Drama/Anime) & Trakt.tv Pull/Push with automatic refresh_token rotation. |
| **Integrations** | catalog_search.py | Central catalog prefetcher (AniList + Marvel/DC), multi-API search, and release calendar engine. |
| **Integrations** | enrichment.py | 4-stage auto-enrichment pipeline: local catalog_cache -\> Batched AniList -\> MangaDex API -\> MAL v2 / Jikan v4. |
| **Routers (routers/)** | core, auth, media, catalog, sync, sharing, admin | 7 modular FastAPI APIRouter files mapping HTTP endpoints to Services and Repositories (incl. /api/items/enrich & /api/enrich/search). |
| **PWA Root Shell** | index.html & sw.js | Main UI shell (password eye toggles, offline pill) + v6.3.1 Network-First Shell (3.5s timeout) & Cache-First Cover Worker. |
| **Frontend (Core/Offline)** | offline-store.js & api.js | IndexedDB snapshot/queue/adaptation store, storage.persist(), CSRF apiFetch with timeouts, and Tailscale auto-sync. |
| **Frontend (Sites/UI)** | site-icons.js & site-registry.js | Embedded Base64 32x32 site icons, 22-site registry, smart chapter jumps, scrollable popover & delegated eye toggles. |
| **Frontend (Media Split)** | media.js, media-modals.js, media-data.js | 3-way split: grid/list cards & filters (media.js), Detail/Edit/Quicksearch/Wiki/Adaptation modals (media-modals.js), Excel/JSON/Enrich (media-data.js). |
| **Frontend (Modules)** | account.js, catalog.js, sync.js, notifications.js | Auth & logout cache wipe, catalog quick-add, OAuth sync dry-run UI, and reminders/notifications. |

## 3. How to Read & Trace Any Feature (Online & Offline Paths)
**3.1 Standard Online Request (3-Layer FastAPI Pattern)**

Every online mutation or query follows a predictable 3-step server path:

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th>Browser UI (static/js/*.js)<br />
| Sends JSON + HttpOnly Cookie ('mv_session') + Headers ('X-CSRF-Token', 'X-Requested-With: MediaVault')<br />
v<br />
1. FastAPI Router (routers/*.py)<br />
| Validates JSON via Pydantic v2 (schemas.py) &amp; enforces auth via Depends(get_current_user)<br />
v<br />
2. Service Layer (services/*.py)<br />
| Orchestrates business rules (creates Undo Snapshot, runs enrichment or external sync, logs audit event)<br />
v<br />
3. Repository / Integration Layer (database/repositories/*.py &amp; integrations/*.py)<br />
Executes atomic SQLite WAL queries or outbound GraphQL/REST requests (HTTP 429 retry-safe)</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

**3.2 Mobile Offline Tap & Non-Destructive Tailscale Reconnect Flow (v6.3)**

When your PC sleeps or Tailscale is turned off on your phone, MediaVault degrades cleanly instead of blocking access:

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th>1. Launch Offline -&gt; sw.js serves cached app shell after 3.5s timeout; api.js loads snapshot from IndexedDB<br />
-&gt; UI opens directly in Offline Mode ('Offline • Last synced ...') with cached cover art<br />
2. Offline +/- Tap -&gt; adjustProgress() updates card + smart Ch. N+1 links immediately (optimistic UI)<br />
-&gt; MVOffline.enqueueProgressChange() coalesces taps with original baseProgress in pending_queue<br />
3. Tailscale Back -&gt; 'online' event, tab focus, 25s poll, or 'Retry Sync' calls attemptReconnectSync()<br />
-&gt; Probes /api/status (refreshes CSRF token; real 401 redirects to login)<br />
4. Conflict-Safe -&gt; Pulls fresh SQLite items first (preserving PC edits to links, notes, score, covers)<br />
Merge -&gt; If server == baseProgress: applies exact offline target (supports -1 fixes)<br />
-&gt; If PC also moved ahead: applies max(serverProgress, offlineTarget)<br />
-&gt; Posts merged items to POST /api/items, clears flushed queue entries &amp; refreshes IndexedDB</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

## 4. Flask to FastAPI Study Guide (Bridging to AI, MCP & LangGraph)
Migrating MediaVault from Flask to modular FastAPI directly builds the core patterns used in modern AI engineering (Model Context Protocol servers, LangGraph agent workflows, and RAG backends):

| **Concept** | **Old Flask Pattern (v6.1)** | **FastAPI Pattern (v6.2–v6.3)** | **How It Applies to AI / MCP / LangGraph** |
|----|----|----|----|
| **Route Grouping** | Blueprint('vault', \_\_name\_\_) | APIRouter(tags=\['Media Vault'\]) | Organizes microservices, RAG endpoints, and agent webhook routers cleanly. |
| **Request Validation** | data = request.get_json(silent=True) | payload: BulkUpdateRequest = Body(...) | MCP tool input schemas and LangGraph structured outputs use the exact same Pydantic v2 BaseModel classes. |
| **Authentication Guard** | @login_required decorator + flask.g | user: dict = Depends(get_current_user) | Depends() injects vector DB clients, LLM clients, and per-user permissions cleanly into AI routes. |
| **Async & Streaming** | Synchronous WSGI (wsgi.py) | Asynchronous ASGI (asgi.py + Uvicorn) | Required for streaming LLM tokens (SSE/WebSockets) and concurrent async tool execution. |
| **Auto API Docs** | None (manual inspection) | Built-in Swagger UI at /docs | Auto-generates OpenAPI JSON specs that AI agents and tool-calling frameworks consume directly. |

## 5. v6.3 Feature Architecture Deep Dive
**5.1 Unified 22-Site Registry & Base64 Icon Pipeline**

Instead of fetching third-party favicons at runtime (which breaks offline and leaks browsing metadata), MediaVault embeds all site icons locally in static/js/site-icons.js (generated via scripts/build_site_icons.py) and maps them through static/js/site-registry.js:

| **Category** | **Sites Included** | **Card Tile Jump Behavior** | **Detail Modal Quicksearch** |
|----|----|----|----|
| **Manhwa / Manga — Direct Chapter Jump (12)** | Harimanga, MangaRead, ManhuaUS, VortexScans, AsuraScans.rip, AsuraScans.com, ElfToon, Kingofshojo, Arenascan, Thunderscans, MangaHub, Mgeko | progress = 0 opens main series page; progress \>= 1 jumps directly to chapter = progress + 1 using each site's URL builder. | 1-click search in new tab using Main or Alternate title + Paste & Save. |
| **Manhwa / Manga — Series Page Only (6)** | Comix.ws, Comix.to, MangaFire, MangaDex, WeebCentral, MyAnimeList | Always opens saved main series page (random chapter IDs, UUIDs, or reference catalog). | 1-click search in new tab using Main or Alternate title + Paste & Save. |
| **Anime — Series Page Only (4)** | Anidoor, Anime Nexus, Anikage, Anix | Always opens saved main series page (direct episode jumps intentionally kept on hold). | 1-click search for Anidoor, Anikage, Anix; homepage link for Anime Nexus. |

- **Card Strip & Floating Portal Popover:** Cards display 1–3 site icons directly beside the - 0/? + control; entries with 4+ links render 2 icons plus a +N button that opens a body-mounted floating portal popover (never clipped by card overflow-hidden). The global scroll listener ignores scrolls inside the popover list and uses overscroll-behavior: contain.

- **Strict Non-Destructive Storage:** Only main series home URLs are stored in SQLite (links column). Next-chapter URLs are computed dynamically on render and recomputed live whenever you tap + or -.

**5.2 Detail Modal Quicksearch, Fan Wiki & Info-Only Anime Adaptation**

- **Main / Alternate Title Switcher & 1-Click Paste-and-Save:** Splits item.title and pipe-delimited item.altTitles into a dropdown that dynamically updates every site search URL and the Fan Wiki Google search link. Clicking the clipboard button next to any site reads a copied URL and appends 'SiteName: https://...' non-destructively to item.links with deduplication.

- **Fan Wiki Detection:** Any link on fandom.com, wiki.gg, wikipedia.org, miraheze.org, or labeled 'Wiki:' renders with a distinct emerald Wiki badge in the Detail Modal and is automatically excluded from the compact card reading-site icon strip.

- **Info-Only Anime Adaptation Banner (Manga / Manhwa / Novel):** Queries AniList GraphQL relations (relationType == 'ADAPTATION', node.type == 'ANIME'), prioritizing TV \> ONA \> MOVIE \> OVA, and renders a compact status/year/episode banner only when an adaptation exists. Results cache in MVOffline IndexedDB (14-day TTL for hits, 3-day TTL for misses) so they stay visible offline.

- **Compact Scrollable Detail Header:** Long synopses (.mv-detail-desc-scroll) and alternate-title lists (.mv-detail-alt-scroll) are height-capped with independent scrolling so Progress, Genres, Links, and Quicksearch stay immediately reachable without excessive page scrolling.

**5.3 4-Stage Auto-Enrichment & Non-Destructive Batch Imports**

integrations/enrichment.py powers both Excel/JSON import auto-fill (POST /api/items/import-apply) and the 1-click vault backfill (POST /api/items/enrich), plus the manual Edit Modal matcher (GET /api/enrich/search):

- **Stage 1 — Local SQLite catalog_cache:** Zero-latency offline check before hitting any external API.

- **Stage 2 — Batched AniList GraphQL:** Groups up to 8 titles per HTTP request (no OAuth token required).

- **Stage 3 — MangaDex Public API:** Fills manhwa/manga titles missing from AniList or returning partial metadata.

- **Stage 4 — MAL v2 / Jikan v4 Fallback:** Uses your linked MAL token (or public Jikan v4) as a final safety net. Continues across stages if only partial data (e.g., cover without synopsis) is found, while \_merge_links and max(existing_progress, incoming_progress) preserve all existing user records.

**5.4 Mobile Offline Retention, Cover Caching & IndexedDB Design**

| **IndexedDB Store / Cache** | **Stored Contents** | **Retention & Wipe Behavior** |
|----|----|----|
| **MVOffline: meta** | Minimal user identity (id, username, role) and lastSyncedAt timestamp. Zero passwords, cookies, or CSRF tokens. | Kept across Tailscale drops; wiped immediately on Logout, Logout All, or real 401. |
| **MVOffline: snapshot** | Full user vault snapshot (all items, links, progress, notes, genres) updated after every online load or sync. | Kept & refreshed on reconnect (never wiped on Tailscale reconnect); wiped on Logout. |
| **MVOffline: pending_queue** | Coalesced offline +/- progress edits keyed by item.id with baseProgress, targetProgress, and lastConsumedAt. | Merged non-destructively into fresh SQLite items on reconnect; cleared per-item once confirmed; wiped on Logout. |
| **MVOffline: adaptations** | Cached AniList anime adaptation metadata for Manga/Manhwa/Novel titles. | Protected by navigator.storage.persist(); wiped on Logout. |
| **SW: mediavault-shell-v6.3.1** | Explicit allowlist of 22 static HTML, CSS, JS, and vendor assets (never /api/\*). | Network-First with 3.5s Tailscale timeout fallback so mobile launches don't hang. |
| **SW: mediavault-covers-v6.3.1** | Cache-First external & local cover images (opaque no-cors supported, capped at 450 entries). | Pre-warmed in background batches of 6 while online; cleared on Logout via postMessage. |

## 6. Security, Cryptography & CSP Architecture
- **Argon2id Password Hashing (security/passwords.py):** Uses Argon2id (64 MB memory cost, 3 iterations, 4 parallel lanes) with a 9-to-128 character passphrase policy. Legacy PBKDF2-HMAC-SHA256 accounts are verified and transparently upgraded to Argon2id on login. Login and First-Run Setup forms include CSP-safe delegated show/hide password eye toggles (reset automatically whenever the lock overlay opens).

- **MultiFernet Authenticated Encryption at Rest (security/encryption.py):** All user OAuth tokens, server OAuth client secrets, and .db.enc SQLite backup archives are encrypted using Fernet (AES-128-CBC + HMAC-SHA256). The master key lives outside SQLite in .mediavault.key (or MEDIAVAULT_MASTER_KEY). If an existing database contains enc:v1: ciphertext and the key is missing, the app fails closed and refuses to overwrite the key.

- **HttpOnly Sessions + Per-Session CSRF (security/sessions.py & csrf.py):** Session tokens are stored exclusively in an HttpOnly, SameSite=Lax cookie (mv_session) and are never returned in JSON bodies or URLs. Every state-changing request (POST, PUT, DELETE, PATCH) requires both X-Requested-With: MediaVault and a valid per-session X-CSRF-Token verified via secrets.compare_digest.

- **Split Content Security Policy — Document vs. Service Worker (app.py, v6.3):** Main HTML pages keep a strict connect-src allowlist ('self', AniList, MAL, Simkl, Trakt, iTunes, TVMaze) and img-src data: blob:. Because browsers evaluate fetch() calls inside a Service Worker against the worker's own connect-src header (not img-src), /sw.js receives a dedicated worker-only CSP (connect-src 'self' https: \[http:\] + Cache-Control: no-cache) so sw.js can fetch and cache external cover images without weakening main-page security.

## 7. Running on Windows (Python 3.14+) & Ubuntu VM + Tailscale
**7.1 Running Locally on Windows (Python 3.14+)**

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th># 1. Install pre-built binary wheels (avoids Rust compilation on Python 3.14)<br />
pip install --only-binary=:all: -r requirements.txt<br />
<br />
# Optional: Pillow wheel for automatic 32x32 resizing in scripts/build_site_icons.py<br />
pip install --only-binary=:all: pillow&gt;=11.0.0<br />
<br />
# 2. Start in Local Laptop Mode (127.0.0.1:8080)<br />
python app.py<br />
<br />
# 3. Start in LAN + Tailscale HTTPS Mode (Windows Firewall + SAN TLS cert)<br />
python app.py --lan<br />
<br />
# 4. Rebuild Base64 site icons (with optional remote icon fetch)<br />
python scripts/build_site_icons.py<br />
python scripts/build_site_icons.py --fetch anix=https://anix.com.pl<br />
<br />
# 5. Run the automated 8-module Pytest verification suite<br />
python -m pytest tests/ -v</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

**7.2 Hosting on an Ubuntu Linux VM (systemd + Uvicorn + Tailscale Serve)**

On an Ubuntu VM, bind Uvicorn to localhost (127.0.0.1:8080) and use Tailscale Serve as a private HTTPS reverse proxy with automatic, trusted .ts.net certificates (required for mobile PWA Service Workers and navigator.storage.persist()):

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th># Step 1: Create environment &amp; install binary dependencies on Ubuntu<br />
sudo apt update &amp;&amp; sudo apt install -y python3 python3-venv python3-pip<br />
cd /opt/mediavault &amp;&amp; python3 -m venv .venv &amp;&amp; source .venv/bin/activate<br />
pip install --only-binary=:all: -r requirements.txt<br />
<br />
# Step 2: Lock down sensitive files<br />
chmod 600 .env .mediavault.key mediavault.db<br />
<br />
# Step 3: /etc/systemd/system/mediavault.service<br />
[Unit]<br />
Description=MediaVault Pro v6.3 FastAPI Server<br />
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

## 8. Direct Chapter Links & Dynamic URL Templates
MediaVault v6.3 combines automatic site-rule chapter jumping (for the 12 predictable Manhwa/Manga sites) with manual URL template placeholders for any custom site saved in the 'Streaming / Reading Links' field:

- **Automatic Smart Jump (12 Registry Sites):** Save only the main series homepage URL (e.g., https://asurascans.com/series/solo-leveling). When progress = 0, clicking the card icon opens the main series page. Once progress \>= 1, clicking the icon (or the Detail Modal 'Ch. N -\>' button) automatically jumps to chapter = progress + 1.

- **Custom Placeholder 1 — {progress}:** Replaced automatically with your current episode/chapter number (e.g., 45).

- **Custom Placeholder 2 — {next}:** Replaced automatically with your next episode/chapter number (progress + 1, e.g., 46).

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th># Automatic (main series URL only - recommended for the 12 supported Manhwa/Manga sites):<br />
AsuraScans.com: https://asurascans.com/series/solo-leveling<br />
MangaRead: https://www.mangaread.org/manga/solo-leveling/<br />
<br />
# Custom templates (works on any unlisted site; supports both {next} and {progress}):<br />
Read Next: https://example-manga.com/series/solo-leveling/chapter-{next}<br />
Current Ch: https://example-manga.com/series/solo-leveling/chapter-{progress}<br />
<br />
# Fan Wiki link (automatically styled with emerald Wiki badge in Detail Modal):<br />
Wiki: https://solo-leveling.fandom.com/wiki/Solo_Leveling_Wiki</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

| **Future Roadmap & Backlog Notes:** Direct episode jump links for Anime, Movies, and TV shows (plus Movies/TV Quicksearch) remain intentionally on hold. On the frontend code-health backlog, static/js/media.js (~1,000 lines after the v6.3 3-way split into media.js, media-modals.js, and media-data.js) is earmarked for an optional future modular trim if further UI features are added. |
|----|
