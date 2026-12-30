[← Back to README](../README.md)

# MediaVault Pro v7.0 — FastAPI Architecture, Security & Study Guide

**Release v7.0.0 • Windows (Python 3.14+) & Ubuntu Linux VM • Local-First Non-Destructive Workflows**

---

## 01. Architecture Overview & Why FastAPI Scales Cleanly

MediaVault Pro v7.0 is a self-hosted, local-first personal media tracker for **Anime**, **Manga / Manhwa / Manhua**, **Light & Web Novels**, **Movies**, and **TV Shows (including K-Dramas)**.

1. **Asynchronous ASGI Server (`Uvicorn`):** Maintains persistent HTTP/1.1 Keep-Alive connections instead of opening a new socket per asset.
2. **Rust-Backed Validation (`Pydantic v2`):** Every API request is validated by compiled Rust (`pydantic-core`), ensuring strict type safety across all 40+ endpoints.
3. **Zero Lock Contention (`SQLite WAL`):** `_AutoClosingSQLiteConnection` enables Write-Ahead Logging and `PRAGMA foreign_keys=ON` on every connection, closing file handles immediately on exit to prevent Windows `[WinError 32]` locks.
4. **Local-First Offline PWA (`sw.js` v7.0 + `offline-store.js`):** Combines IndexedDB (`MediaVaultOffline_v63`) with `navigator.storage.persist()` and a Network-First Service Worker (3.5s Tailscale timeout) + Cache-First Cover Artwork worker.

---

## 02. Complete Modular Directory & File Map (v7.0)

| Layer / Folder | File Path | Primary Responsibility |
| --- | --- | --- |
| **Root Entry & Config** | `app.py`, `asgi.py`, `cli.py`, `config.py`, `schemas.py`, `dependencies.py`, `network.py` | FastAPI app factory, CSRF/CSP middleware, Pydantic v2 schemas, `Depends()` auth guards, CLI maintenance + `enrich-file`, and LAN/Tailscale TLS helpers. |
| **Security (`security/`)** | `passwords.py`, `encryption.py`, `rate_limit.py`, `sessions.py`, `csrf.py` | Argon2id hashing, MultiFernet encryption/key rotation, brute-force throttling, HttpOnly `mv_session` cookies, and constant-time CSRF/Host checks. |
| **Database (`database/`)** | `connection.py`, `migrations.py`, `repositories/*.py` | Auto-closing WAL connections, idempotent v7.0 migrations (`manual_hiatus`, `latest_released`, `release_checked_at`, `consumption_log`, `link_discovery_cache`), and domain repositories. |
| **Services (`services/`)** | `auth_service.py`, `media_service.py`, `sync_service.py`, `backup_service.py`, `sharing_service.py` | Business workflows: CRUD, Auto-Link Finder, Bookmarklet Quick-Link, Release Checker, Unread feed, Domain Migrator, Link Health, File-Only Enricher, and 6-provider sync orchestration. |
| **Integrations (`integrations/`)** | `http_client.py`, `oauth.py`, `anilist.py`, `mal.py`, `comick.py`, `mangabaka.py`, `mangaupdates.py`, `simkl.py`, `trakt.py`, `catalog_search.py`, `enrichment.py`, `link_finder.py`, `release_checker.py`, `recommendations.py` | 1 dedicated module per external API/pipeline: 6 OAuth trackers, 7-stage metadata enricher, 2-pass Auto-Link Finder + Link Health Scanner, Release Checker, and "For You (8+)" Recommendations. |
| **Routers (`routers/`)** | `core.py`, `auth.py`, `media.py`, `catalog.py`, `sync.py`, `sharing.py`, `admin.py` | 7 modular `APIRouter` files mapping HTTP endpoints (including `/quick-link` and `/cover-proxy`) to Services. |
| **Frontend (`static/`)** | `index.html`, `sw.js`, `styles.css`, `modals-account.html`, `modals-vault.html`, `static/js/*.js` | 11 modular Vanilla JS files + locally compiled Tailwind CSS + GPU-composited 3D card/modal/theme transitions. |
| **Tests (`tests/`)** | `conftest.py` + 9 `test_*.py` modules | 24 automated Pytest tests (16 core/security/migration + 8 v7.0 feature tests). |

---

## 03. v7.0 Feature Architecture Deep Dive

### 3.1 Opt-In Two-Pass Auto-Link Finder (`integrations/link_finder.py`)
* **Pass 1 (Instant Trackers, 0 scraping):** Builds exact URLs for AniList, MAL, MangaBaka, MangaUpdates, MangaDex (plus MangaDex cross-links), and Comick from stored IDs.
* **Pass 2 (Polite Site Probe):** Uses per-domain locks (`concurrency = 1`, `1.5s` spacing) via `httpx.Client` and stdlib `HTMLParser` to parse search results and score matches strictly against `title` + `altTitles`.
* **Safeguards:** Categorizes results into **High Confidence** (pre-checked), **Possible Match** (unchecked), and **Blocked** (Cloudflare `403`/`503` with `Open Manually ↗` fallback). Caches misses/hits for 24 hours in `link_discovery_cache` and always appends via `_merge_links()` with an automatic Undo snapshot.

### 3.2 Hiatus Tracking & Top-Right Card Status Highlight
* **Database:** Adds `manual_hiatus` (`0` = auto-detect from `release_status == 'HIATUS'`, `1` = forced on, `-1` = forced off) so manual overrides never corrupt external tracker list statuses during Push.
* **UI:** Renders high-contrast color-coded top-right cover pills (`HIATUS`, `READING`, `CAUGHT UP`, `COMPLETED`, `ON HOLD`, `DROPPED`, `PLAN TO READ`, `INBOX`), plus **`⏸️ Hiatus`** quick filter, **`Hide Hiatus`** toolbar toggle, and Hiatus sort/group options.

### 3.3 Unread / New Chapter Checker & Dedicated Unread Panel (`integrations/release_checker.py`)
* Queries clean JSON APIs only (**AniList** for airing anime; **MangaBaka → MangaDex → MangaUpdates** for manga/manhwa/novels) with a 24-hour per-item cache (`release_checked_at`).
* Kept strictly separate from Season Reminders and App Activity via its own **`Unread`** top-bar button, `GET /api/items/unread` endpoint, and Notifications Center tab.

### 3.4 1-Click Browser Bookmarklet (`/quick-link` + `POST /api/items/quick-link`)
* Opens a lightweight same-origin popup at `/quick-link?url=...&title=...` using your existing HttpOnly `mv_session` cookie and per-session CSRF token — bypassing third-party site CSP/Cloudflare restrictions without weakening MediaVault's security.
* Automatically strips chapter suffixes (e.g., `/chapter-43`), fuzzy-matches Main + Alt titles, and either links immediately, shows close candidates, or adds to Inbox (`To Review`).

### 3.5 Activity Heatmap & Consumption Log (`consumption_log`)
* Every positive manual progress delta (including flushed offline Tailscale updates) is accumulated into `consumption_log(user_id, log_date, media_type, units_added)` with `ON DELETE CASCADE`.
* `GET /api/stats/activity` computes a 26-week GitHub-style heatmap, current/longest daily streaks, and a 12-week chapters/episodes trend.

---

## 04. Bridging FastAPI to AI Engineering (MCP, LangGraph & RAG)

* **`schemas.py` (Pydantic v2):** The exact same `BaseModel` validation pattern used for MCP tool schemas and LangGraph structured outputs.
* **`dependencies.py` (`Depends()`):** Injects authenticated user context cleanly — identical to injecting vector DB or LLM clients into RAG routes.
* **`services/` Layer:** Keeps business logic decoupled from HTTP routers so any workflow (`discover_links_workflow`, `get_personalized_recommendations`, `check_releases_workflow`) can be exposed as an MCP tool directly.