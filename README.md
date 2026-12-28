# MediaVault Pro v7.0 (FastAPI Modular Edition)

A local-first, self-hosted personal media tracker for **Anime**, **Manga / Manhwa / Manhua**, **Light & Web Novels**, **Movies**, and **TV Shows (including K-Dramas)** built with **FastAPI**, **SQLite WAL**, **Argon2id**, **MultiFernet Encryption at Rest**, **6-Provider OAuth 2.0 PKCE Sync** (AniList, MyAnimeList, Comick.dev, MangaBaka, Simkl, Trakt.tv), and **Mobile Offline PWA Retention with Tailscale Auto-Sync**.

---

## 1. What's New in v7.0

* **Opt-In Two-Pass Auto-Link Finder (`POST /api/items/discover-links`):**
  * **Pass 1 (Zero Scraping):** Auto-builds missing AniList, MAL, MangaBaka, MangaUpdates, MangaDex (with cross-links), and Comick URLs from stored IDs.
  * **Pass 2 (Polite Site Probe):** Rate-limited per-domain probing (concurrency 1, ~1.5s spacing) against selectable sites, verifying matches strictly against `title` + `altTitles` and caching recent misses in SQLite (`link_discovery_cache`).
  * Includes a Detail Modal review drawer (**High Confidence**, **Possible Match**, and **Cloudflare/Blocked** `Open Manually ↗` fallbacks) plus a chunked **Batch Auto-Link Runner** (10 titles at a time) with automatic Undo snapshots.
* **Hiatus Status & High-Contrast Top-Right Card Status Badges:**
  * Every card cover now displays a compact, color-coded status badge in the top-right corner (`HIATUS`, `READING`/`WATCHING`, `CAUGHT UP`, `COMPLETED`, `ON HOLD`, `DROPPED`, `PLAN TO READ`/`WATCH`, `INBOX`).
  * Auto-detects `HIATUS` from **MangaBaka**, **MangaUpdates**, **MangaDex**, **Comick**, and **AniList**, while supporting local manual Hiatus overrides (`manual_hiatus`) in Edit, Detail, and Bulk Edit without corrupting external tracker list statuses.
  * Includes a **`⏸️ Hiatus`** quick filter pill, a **`Hide Hiatus`** toolbar toggle, and Hiatus sort/group modes.
* **Unread / New Chapter Checker & Dedicated `🆕 Unread` Notification Panel:**
  * On-demand (24h cached) release checker (`POST /api/items/check-releases`) querying MangaBaka, MangaDex, MangaUpdates, and AniList to populate `latest_released`.
  * Renders `+N New` badges on cards, adds a **`🆕 Unread / New Chapters`** filter and **`Most Unread Chapters`** sort, and introduces a dedicated **`Unread`** top-bar pill and notification tab completely separate from **Reminders** and **Activity**.
* **1-Click Browser Bookmarklet & Tampermonkey Snippet (`/quick-link`):**
  * Drag-to-bookmark-bar button (plus optional Tampermonkey userscript) that opens a same-origin CSRF-protected popup bridge for Cloudflare-heavy sites (**Qimanga, AsuraScans, MangaFire, Anime Nexus**), fuzzy-matching your entry via Main + Alt titles or adding it to Inbox in 1 click.
* **Bulk Domain Migrator & Broken-Link Health Scanner:**
  * Preview and swap changed site domains across your entire vault in 1 click (with automatic Undo snapshot), and scan saved links to separate dead `404` URLs from `403` Cloudflare-protected sites (never auto-deleting protected links).
* **Unified "Sync All Connected Trackers" + Live Progress Bar & Linked-ID Pill Strip:**
  * Run **"⚡ Smart Delta Push All Connected"** or **"⬇️ Pull All Connected"** sequentially across all connected providers with an animated progress bar and live per-provider checklist.
  * Detail modal displays a clickable **Linked-ID Pill Strip** (`AL`, `MAL`, `MB`, `MU`, `CK`, `SK`, `TK`).
* **Local "For You (8+ Rated)" Discovery Tab:**
  * Zero-auth recommendations inside Central Catalog powered by AniList & MangaBaka public endpoints seeded from your `score >= 8` titles, excluding everything already in your vault and collapsing spin-offs.
* **Reading / Watching Activity Heatmap & Consumption Log:**
  * Logs daily `+1` chapter/episode deltas (including flushed offline Tailscale updates) into `consumption_log` to render a GitHub-style **Activity Heatmap**, current/longest streaks, and 12-week trend inside **Vault Statistics**.
* **Side Tool — Enrich Excel/JSON File Only (Web + CLI):**
  * Enrich external scraped spreadsheets/JSON files via the 7-stage enricher and download the enriched `.xlsx`/`.json` without modifying your live SQLite vault (`POST /api/items/enrich-file` and `python cli.py enrich-file`).
* **Modern Lightweight 3D CSS & Theme Transitions:**
  * Pure GPU-composited card hover lift/sheen, modal spring animations, and smooth Dark/Light mode cross-fades (`prefers-reduced-motion` safe, zero load-time overhead).

---

## 2. Quick Start (Windows Python 3.14+ & Linux)

### Step 1: Install Dependencies
Use `--only-binary=:all:` on Windows with Python 3.14+ so `pip` installs pre-built binary wheels and avoids Rust compilation:

```bash
pip install --only-binary=:all: -r requirements.txt

# Optional: enables automatic 32x32 resizing in scripts/build_site_icons.py
pip install --only-binary=:all: pillow>=11.0.0
```

### Step 2: Run the Server

```bash
# Local-only mode (127.0.0.1:8080, auto-opens browser)
python app.py

# LAN + Tailscale HTTPS mode (opens Windows Firewall & generates SAN TLS cert)
python app.py --lan

# LAN mode + automatic `tailscale serve --bg 8080`
python app.py --lan --tailscale

# Headless / custom port
python app.py --port 8080 --no-browser
```

Interactive OpenAPI docs are available at `http://localhost:8080/docs` (or `https://localhost:8080/docs` in `--lan` mode).

### Step 3: Production Deployment (Ubuntu VM + Tailscale Serve)

```bash
uvicorn asgi:app --host 127.0.0.1 --port 8080 --workers 1
tailscale serve --bg 8080
```

---

## 3. Developer & Maintenance Commands

### Run Automated Pytest Suite (24 Tests)

```bash
python -m pytest tests/ -v
```

### Database, Encryption & File Enricher CLI (`cli.py`)

```bash
python cli.py init-db
python cli.py backup --label manual_cli
python cli.py list-backups
python cli.py rotate-keys
python cli.py export-key --output ./my_master_key.bak
python cli.py restore-key --input ./my_master_key.bak
python cli.py enrich-file --input scraped_list.json --out enriched_list.json
```

### Rebuild Embedded Base64 Site Icons (`static/js/site-icons.js`)

```bash
python scripts/build_site_icons.py
python scripts/build_site_icons.py --fetch anix=https://anix.com.pl
```

### Rebuild Local Tailwind CSS (Optional)

```bash
npm install
npm run build:css
```

---

## 4. Security Summary

* **Passwords:** Argon2id hashing (9–128 characters) with transparent upgrade from legacy PBKDF2 hashes.
* **Encryption at Rest:** MultiFernet (AES-128-CBC + HMAC-SHA256) for OAuth tokens and verified `.db.enc` backups; master key stored outside SQLite in `.mediavault.key` or `MEDIAVAULT_MASTER_KEY`.
* **Sessions & CSRF:** HttpOnly `mv_session` cookie + per-session `X-CSRF-Token` + `X-Requested-With: MediaVault` + strict Origin/Host validation.
* **Bookmarklet Security:** Uses a same-origin `/quick-link` popup bridge so HttpOnly cookies and CSRF protection remain 100% enforced even when triggered from third-party Cloudflare sites.
* **Content Security Policy:** Strict `connect-src` on HTML documents; dedicated worker-only CSP on `/sw.js` to allow offline caching of external cover artwork.