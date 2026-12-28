# MediaVault Pro v6.3 (FastAPI Modular Edition)

A local-first, self-hosted personal tracker for **Anime**, **Manga / Manhwa / Manhua**, **Light & Web Novels**, **Movies**, and **TV Shows (including K-Dramas)** built with **FastAPI**, **SQLite WAL**, **Argon2id**, **MultiFernet Encryption at Rest**, **1-Click OAuth 2.0 PKCE Sync** (AniList, MyAnimeList, Simkl, Trakt.tv), and **Mobile Offline PWA Retention with Tailscale Auto-Sync**.

---

## 1. What's New in v6.3

* **Unified 22-Site Registry & Embedded Base64 Icons (`static/js/site-registry.js`, `site-icons.js`):** Supports 18 Manhwa/Manga sites and 4 Anime sites out of the box with zero external icon requests, plus color-coded monogram badges for unlisted domains.
* **Card Tile Direct Links & Smart Chapter Jump:** Right-aligned site icon strip beside `- 0/? +` on grid and list cards (`1–3` links shown directly; `4+` links show `2` icons + a scrollable `+N` hover/tap popover). `progress = 0` always opens the saved main series page; `progress >= 1` jumps directly to `progress + 1` on the 12 predictable Manhwa/Manga sites (and any explicit `{next}` / `{progress}` template).
* **Detail Modal Quicksearch & 1-Click Paste-and-Save:** MAL-Sync-style daily site strip with a **Main / Alternate Title switcher** to launch searches in a new tab and append main series URLs non-destructively into `links` without opening `#edit-modal`.
* **Fan Wiki Quicksearch & `📖 Wiki` Badge:** Search fan wikis by Main/Alt title and save Fandom, wiki.gg, or Wikipedia links directly from the Detail Modal.
* **Info-Only `📺 Anime Adaptation` Banner:** Checks AniList GraphQL `relations` for Manga/Manhwa/Novel entries and displays airing/finished/upcoming adaptation info, cached locally in IndexedDB for offline viewing.
* **Mobile Offline Retention & Non-Destructive Tailscale Auto-Sync (`static/js/offline-store.js`, `sw.js` v6.3.1):** Persists a full vault snapshot in IndexedDB with `navigator.storage.persist()` and caches cover artwork in the Service Worker. When your PC or Tailscale is off, MediaVault opens directly in **Offline Mode** (`Offline • Last synced ...`), queues `+`/`-` chapter changes locally, merges them non-destructively into SQLite on reconnect without wiping local cache, and wipes all offline data immediately on Logout.
* **UI Polish & Auth Hardening:** Compact scrollable description and alternate-title boxes in the Detail Modal, plus CSP-safe show/hide password eye toggles on Login and First-Run Admin setup.

---

## 2. Quick Start (Windows & Linux)

### Step 1: Install Dependencies
Use `--only-binary=:all:` so `pip` installs pre-built binary wheels (recommended on Windows with Python 3.14+ to avoid compiling Rust):

```bash
pip install --only-binary=:all: -r requirements.txt


pip install --only-binary=:all: pillow>=11.0.0

# Local-only mode (127.0.0.1:8080, auto-opens browser)
python app.py

# LAN + Tailscale HTTPS mode (opens Windows Firewall & generates SAN TLS cert)
python app.py --lan

# LAN mode + automatic `tailscale serve --bg 8080`
python app.py --lan --tailscale


# Headless / custom port
python app.py --port 8080 --no-browser



Interactive OpenAPI docs are available at http://localhost:8080/docs (or https://localhost:8080/docs in --lan mode).

Step 3: Production Deployment (Ubuntu VM + Tailscale Serve)


uvicorn asgi:app --host 127.0.0.1 --port 8080 --workers 1
tailscale serve --bg 8080

3. Developer & Maintenance Commands
Rebuild Site Icon Dictionary (static/js/site-icons.js)


# Convert all PNG/WebP/ICO/SVG files in ./icons/ into static/js/site-icons.js
python scripts/build_site_icons.py

# Optional: fetch a site's apple-touch-icon / manifest icon / favicon first
python scripts/build_site_icons.py --fetch anix=[https://anix.com.pl](https://anix.com.pl)


Rebuild Local Tailwind CSS (Optional — Only When Adding New Utility Classes)
Bash

npm install
npm run build:css

Database & Encryption CLI (cli.py)

python cli.py init-db
python cli.py backup --label manual_cli
python cli.py list-backups
python cli.py rotate-keys
python cli.py export-key --output ./my_master_key.bak
python cli.py restore-key --input ./my_master_key.bak

Run Automated Test Suite

python -m pytest tests/ -v


4. Security Summary
Passwords: Argon2id hashing (9–128 characters) with transparent upgrade from legacy PBKDF2 hashes.

Encryption at Rest: MultiFernet (AES-128-CBC + HMAC-SHA256) for OAuth tokens and verified .db.enc backups; master key stored outside SQLite in .mediavault.key (or MEDIAVAULT_MASTER_KEY).

Sessions & CSRF: HttpOnly mv_session cookie + per-session X-CSRF-Token + X-Requested-With: MediaVault + strict Origin/Host validation.

Content Security Policy: Strict connect-src on HTML documents; dedicated worker-only CSP on /sw.js to allow offline caching of external cover artwork.



Replace `package.json`, `requirements.txt`, `ProjectStucture.md`, and `README.md`, then reply **"Start Batch 4B"** for the version-string sync across `app.py`, `cli.py`, `config.py`, and `routers/core.py` (after which we'll generate the downloadable `MediaVault_v6.3_FastAPI_Architecture_and_Study_Guide.docx` in Batch 5).

That .docx (MediaVault_v6.3_Setup_and_Operations_Instructions.docx) captures all of the v6.3 setup, server run modes, Ubuntu VM + Tailscale deployment, build_site_icons.py / Tailwind / cli.py maintenance commands, the offline PWA verification checklist, and the security/CSP summary. (Quick heads-up: in my previous message, the nested bash code fence inside README.md closed the markdown block early, which is why sections 2–4 rendered outside the box—everything in this .docx is also the remainder of your README.md.)Batch 4B — Backend Version Sync (v6.2 → v6.3, 4 Complete Files)All four files below are synced to v6.3 (6.3.0) while keeping every runtime behavior, security check, and your /sw.js cover-cache CSP fix intact:app.py: Updates FastAPI title / version (6.3.0), CLI description, and startup banner while keeping the /sw.js worker-only CSP branch.   cli.py: Updates header and CLI description to v6.3.   config.py: Updates header comment to v6.3.   routers/core.py: Updates header comment to v6.3 and adds "scope": "/" + "MediaVault Pro v6.3" to PWA_MANIFEST_JSON.   

