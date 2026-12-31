[← Back to README](../README.md)

# MediaVault Pro v7.1 — FastAPI Architecture, Security & Study Guide

**Release v7.1.0 • Windows (Python 3.14+) & Ubuntu Linux VM • Local-First Non-Destructive Workflows**

---

## 01. Architecture Overview & Why FastAPI Scales Cleanly

MediaVault Pro v7.1 is a self-hosted, local-first personal media tracker for **Anime**, **Manga / Manhwa / Manhua**, **Light & Web Novels**, **Movies**, and **TV Shows (including K-Dramas)**.

1. **Asynchronous ASGI Server (`Uvicorn`):** Maintains persistent HTTP/1.1 Keep-Alive connections instead of opening a new socket per asset.
2. **Rust-Backed Validation (`Pydantic v2`):** Every API request is validated by compiled Rust (`pydantic-core`), including strict allowlist enforcement (`extra="forbid"`) on `/api/settings`.
3. **Zero Lock Contention (`SQLite WAL`):** `_AutoClosingSQLiteConnection` enables Write-Ahead Logging and `PRAGMA foreign_keys=ON` on every connection, closing file handles immediately on exit to prevent Windows `[WinError 32]` locks.
4. **Hardened Local-First Offline PWA (`sw.js` v7.1 + `offline-store.js`):** Combines strict `script-src 'self'` CSP, IndexedDB (`MediaVaultOffline_v63`) with conflict-safe delta/direct offline progress merging, `navigator.storage.persist()`, and a Network-First Service Worker (3.5s Tailscale timeout) + Cache-First Cover Artwork worker.

---

## 02. Complete Modular Directory & File Map (v7.1)

| Layer / Folder | File Path | Primary Responsibility |
| --- | --- | --- |
| **Root Entry & Config** | `app.py`, `asgi.py`, `cli.py`, `config.py`, `schemas.py`, `dependencies.py`, `network.py` | FastAPI factory, strict CSP/CSRF middleware, Pydantic v2 schemas, `Depends()` auth guards, CLI maintenance + `enrich-file`, and LAN/Tailscale TLS helpers. |
| **Security (`security/`)** | `passwords.py`, `encryption.py`, `rate_limit.py`, `sessions.py`, `csrf.py` | Argon2id hashing, MultiFernet encryption/key rotation, brute-force throttling, SHA-256 hashed `mv_session` cookies, and constant-time CSRF/Host checks. |
| **Database (`database/`)** | `connection.py`, `migrations.py`, `repositories/media/*.py`, `repositories/*.py` | Auto-closing WAL connections, idempotent v7.1 migrations (`media_rich_details`, `collections`, `collection_items`, `consumption_log`, `link_discovery_cache`), and modular repositories. |
| **Services (`services/`)** | `auth_service.py`, `media_service.py`, `sync_service.py`, `backup_service.py`, `sharing_service.py` | Business workflows: CRUD, Auto-Link Finder, Bookmarklet, Releases, Rich Details cache, Yearly Wrapped, Custom Collections, Domain Migrator, Link Health, File Enricher, and 6-provider sync. |
| **Integrations (`integrations/`)** | `http_client.py`, `oauth.py`, `anilist.py`, `mal.py`, `comick.py`, `mangabaka.py`, `mangaupdates.py`, `simkl.py`, `trakt.py`, `catalog_search.py`, `enrichment.py`, `link_finder.py`, `release_checker.py`, `recommendations.py` | Dedicated module per external API/pipeline: 6 OAuth trackers, 7-stage metadata enricher, AniList + Jikan lazy rich details, 2-pass Auto-Link Finder, Release Checker, and "For You (8+)" Recommendations. |
| **Routers (`routers/`)** | `core.py`, `auth.py`, `media.py`, `catalog.py`, `sync.py`, `sharing.py`, `admin.py` | 7 modular `APIRouter` files mapping HTTP endpoints (including confirmed `/quick-link`, `/cover-proxy`, `/api/items/{id}/rich-details`, `/api/stats/wrapped`, and `/api/collections`). |
| **Frontend (`static/`)** | `index.html`, `sw.js`, `styles.css`, `modals-account.html`, `modals-vault.html`, `static/js/*.js` | 18 CSP-safe Vanilla JS modules (zero inline handlers) + locally compiled Tailwind CSS + subtle reduced-motion-safe transitions. |
| **Tests (`tests/`)** | `conftest.py` + 9 `test_*.py` modules | 31 automated Pytest tests covering auth, security hardening, migrations, backups, sync, OAuth, sharing, v7.0 tools, and v7.1 features. |

---

## 03. v7.1 Architecture Deep Dive

### 3.1 Modular Media Repository Package (`database/repositories/media/`)
* Split into 8 focused single-responsibility modules: `helpers.py` (pure normalizers/link-merge), `queries.py`, `mutations.py`, `bulk.py`, `links.py`, `analytics.py`, `rich_details.py`, and `collections.py`.
* `__init__.py` re-exports all public and internal symbols so services, routers, and tests import cleanly without circular dependencies.

### 3.2 Lazy-Loaded SQLite-Cached Rich Metadata (`media_rich_details`)
* Bulk tracker pulls remain lightweight and rate-limit friendly, while opening a title's Detail Modal triggers `GET /api/items/{id}/rich-details`.
* Queries AniList GraphQL (`id` → `idMal` → verified title search) with a Jikan/MAL v4 fallback to populate **Author**, **Artist / Studio**, **Country**, **Adaptation**, **Characters**, **Staff**, and **Community Stats**.
* Results are cached in `media_rich_details` (`ON DELETE CASCADE`) with a 7-day TTL and automatic stale-cache fallback when offline.

### 3.3 Yearly Wrapped & Consumption Log (`consumption_log`)
* Positive manual progress increments (including flushed offline Tailscale updates) accumulate in `consumption_log(user_id, log_date, media_type, units_added)`.
* `GET /api/stats/activity` drives the 26-week heatmap and streaks, while `GET /api/stats/wrapped?year=YYYY` aggregates 12-month pacing, busiest day/month, longest yearly streak, completed milestones, top genres, and standout 8+ titles.

### 3.4 Custom Collections & Offline-Safe Smart Lists
* **Custom Collections (`collections` + `collection_items`):** Stored in SQLite with `ON DELETE CASCADE` on both `user_id` and `collection_id`, exposed via `/api/collections` and `/api/items/{id}/collections`, and mirrored in `localStorage` for offline filtering.
* **Saved Smart Lists & `Ctrl+K` Command Palette (`palette-smartlists.js`):** Keyboard-driven command launcher searching all 5 libraries (with inline `+1`), saved filter presets, and app commands under strict CSP.

### 3.5 Dedicated `Today` View & Cadence / Catch-Up Cost (`today.js`)
* Computes per-title release cadence (`Weekly`, `⏸️ Hiatus`, or personal reading/watching pace) and catch-up estimates (unread/remaining count → estimated sittings & time) strictly from local vault data—working instantly both online and offline.

### 3.6 Security Hardening Highlights
* **Session Token Hashing (`security/sessions.py`):** Stores `SHA-256(token)` in SQLite rather than raw bearer cookies.
* **Strict CSP (`app.py`):** Main app routes enforce `script-src 'self'` with zero inline event handlers; `'unsafe-inline'` is isolated strictly to `/quick-link`, `/api/oauth/callback/*`, and Swagger `/docs`.
* **First-Run LAN Guard (`routers/auth.py`, `app.py`):** Loopback-only by default; `--lan` prints a one-time setup token to the console on fresh installs.

---

## 04. Bridging FastAPI to AI Engineering (MCP, LangGraph & RAG)

* **`schemas.py` (Pydantic v2):** The exact same `BaseModel` + `extra="forbid"` validation pattern used for MCP tool schemas and LangGraph structured outputs.
* **`dependencies.py` (`Depends()`):** Injects authenticated user context cleanly — identical to injecting vector DB or LLM clients into RAG routes.
* **`services/` Layer:** Keeps business logic decoupled from HTTP routers so any workflow (`discover_links_workflow`, `get_item_rich_details_workflow`, `yearly_wrapped_workflow`, `get_personalized_recommendations`) can be exposed as an MCP tool directly.