# MediaVault Pro v6.3: Setup & Operations Guide

Installation, run modes, maintenance, offline verification and security checklist.

## 1. What's New in MediaVault Pro v6.3
- **Unified 22-Site Registry & Embedded Base64 Icons:** static/js/site-registry.js and static/js/site-icons.js cover 18 Manhwa/Manga sites and 4 Anime sites with zero external icon requests, plus color-coded monogram badges for unlisted domains.

- **Card Tile Direct Links & Smart Chapter Jump:** Compact right-aligned icon strip beside - 0/? + on grid and list cards (1–3 links render directly; 4+ render 2 icons plus a scrollable +N hover/tap popover). Progress = 0 always opens the main series page; Progress \>= 1 jumps directly to chapter = progress + 1 on the 12 predictable Manhwa/Manga sites or any explicit {next} / {progress} template.

- **Detail Modal Quicksearch & 1-Click Paste-and-Save:** MAL-Sync-style daily site strip with a Main / Alternate Title switcher to launch searches in a new tab and append main series URLs non-destructively into links without opening \#edit-modal.

- **Fan Wiki Quicksearch & Manual Link:** Search fan wikis by active Main/Alternate title and save Fandom, wiki.gg, or Wikipedia URLs with automatic Wiki badge styling.

- **Info-Only Anime Adaptation Banner:** Checks AniList GraphQL relations for Manga, Manhwa, and Novel entries and shows airing/finished/upcoming status, year, and episode count, cached in IndexedDB for offline viewing.

- **Mobile Offline Retention & Tailscale Auto-Sync:** static/js/offline-store.js persists a full vault snapshot in IndexedDB (MediaVaultOffline_v63) with navigator.storage.persist(), while sw.js (v6.3.1) caches the app shell and external cover artwork. Offline +/- chapter changes queue locally and merge non-destructively into SQLite on reconnect without wiping local cache; Logout wipes all offline data immediately.

- **UI Polish & Auth Ergonomics:** Compact scrollable description and alternate-title boxes inside the Detail Modal header, plus CSP-safe show/hide password eye toggles on Login and First-Run Admin setup.

## 2. Quick Start (Windows Python 3.14 & Linux)
**Step 1: Install Dependencies**

Always use --only-binary=:all: on Windows with Python 3.14+ so pip installs pre-built binary wheels and avoids Rust compilation.

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th># Core FastAPI + SQLite + Security dependencies<br />
pip install --only-binary=:all: -r requirements.txt<br />
<br />
# Optional: enables automatic 32x32 resizing in scripts/build_site_icons.py<br />
pip install --only-binary=:all: pillow&gt;=11.0.0</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

**Step 2: Run the Server**

| **Command** | **Mode & Behavior** |
|----|----|
| **python app.py** | Local-only mode on 127.0.0.1:8080; auto-opens index.html in your default browser. |
| **python app.py --lan** | LAN + Tailscale HTTPS mode (0.0.0.0:8080); opens Windows Firewall rule and generates SAN TLS cert. |
| **python app.py --lan --tailscale** | Enables LAN/HTTPS mode and automatically starts 'tailscale serve --bg 8080'. |
| **python app.py --port 8080 --no-browser** | Starts server on a custom port without auto-launching a browser window. |

Interactive OpenAPI documentation is served at http://localhost:8080/docs (or https://localhost:8080/docs when running with --lan).

**Step 3: Production Deployment (Ubuntu VM + Tailscale Serve)**

Bind Uvicorn to localhost (127.0.0.1:8080) and expose MediaVault privately over valid Tailscale .ts.net HTTPS certificates:

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th>uvicorn asgi:app --host 127.0.0.1 --port 8080 --workers 1<br />
tailscale serve --bg 8080</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

## 3. Developer & Maintenance Commands
**Rebuild Embedded Base64 Site Icons (static/js/site-icons.js)**

Converts local PNG, WebP, ICO, and SVG files in ./icons/ into static/js/site-icons.js while preserving existing inline SVG entries (such as Anime Nexus):

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th># Build from local ./icons/ folder (auto-resizes oversized banners to 32x32 if Pillow is installed)<br />
python scripts/build_site_icons.py<br />
<br />
# Optional: download a site's apple-touch-icon / manifest icon / favicon before rebuilding<br />
python scripts/build_site_icons.py --fetch anix=https://anix.com.pl</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

**Rebuild Local Tailwind CSS (Optional)**

Only required if you add new Tailwind utility classes to index.html or modal partials:

<table>
<colgroup>
<col style="width: 100%" />
</colgroup>
<thead>
<tr>
<th>npm install<br />
npm run build:css<br />
# Or watch for live edits:<br />
npm run watch:css</th>
</tr>
</thead>
<tbody>
</tbody>
</table>

**Database & Encryption Maintenance CLI (cli.py)**

| **CLI Command** | **Purpose** |
|----|----|
| **python cli.py init-db** | Initialize SQLite WAL database and verify schema migrations. |
| **python cli.py backup --label manual_cli** | Create a verified, MultiFernet-encrypted (.db.enc) rolling backup. |
| **python cli.py list-backups** | List all backups in ./backups/ and show PRAGMA integrity verification status. |
| **python cli.py rotate-keys** | Re-encrypt all stored OAuth secrets and .db.enc backups under MEDIAVAULT_MASTER_KEY. |
| **python cli.py export-key --output ./my_master_key.bak** | Export a backup copy of the master encryption key. |
| **python cli.py restore-key --input ./my_master_key.bak** | Restore and verify the master encryption key from a backup file. |

**Run Automated Pytest Suite**

| python -m pytest tests/ -v |
|----------------------------|

## 4. Mobile Offline PWA & Tailscale Verification Checklist
| **Step** | **Test Action** | **Expected Result** |
|----|----|----|
| **1. Cache Warm-Up** | Open MediaVault while online and hard-reload twice (Ctrl+Shift+R on desktop; pull-to-refresh twice on phone). | sw.js (v6.3.1) is active, IndexedDB MediaVaultOffline_v63 contains meta + snapshot, and mediavault-covers-v6.3.1 stores cover images. |
| **2. Offline Launch** | Stop python app.py or toggle Tailscale OFF on your phone, then close and reopen the PWA. | Within ~4 seconds, vault opens directly in Offline Mode showing the amber 'Offline • Last synced ...' pill and cached covers (no login redirect). |
| **3. Offline +/- Queue** | Tap + or - on any manga/anime card while offline. | Progress updates immediately, site chapter-jump URL advances to Ch. N+1, and the pill updates with '1 pending change'. |
| **4. Non-Destructive Sync** | Restart python app.py or toggle Tailscale ON, then tap 'Retry Sync' (or wait for auto-sync). | Server items are fetched first, queued progress is merged safely (preserving PC edits to links/notes/score), and local IndexedDB refreshes without wiping. |
| **5. Logout Wipe** | Click 'Sign Out / Lock Vault' from the sidebar. | All MediaVaultOffline_v63 stores and mediavault-covers-v6.3.1 cover cache clear immediately. |

## 5. Security & Content Security Policy (CSP) Summary
| **Layer** | **Implementation Details** |
|----|----|
| **Passwords** | Argon2id hashing (9–128 characters) with transparent auto-upgrade from legacy PBKDF2 hashes on login. |
| **Encryption at Rest** | MultiFernet (AES-128-CBC + HMAC-SHA256) for OAuth tokens and verified .db.enc backups; master key stored outside SQLite in .mediavault.key or MEDIAVAULT_MASTER_KEY. |
| **Sessions & CSRF** | HttpOnly SameSite=Lax mv_session cookie + per-session X-CSRF-Token + X-Requested-With: MediaVault + strict Origin/Host validation. |
| **Document CSP** | Strict connect-src allowlist ('self', AniList, MAL, Simkl, Trakt, iTunes, TVMaze) and img-src supporting data: and blob:. |
| **Service Worker CSP (/sw.js)** | Dedicated worker-only CSP allowing connect-src 'self' https: (and http: on local HTTP) with Cache-Control: no-cache so sw.js can fetch and cache external cover artwork without relaxing main-page CSP. |
