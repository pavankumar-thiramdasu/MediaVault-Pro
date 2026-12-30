# MediaVault Pro

A local-first, self-hosted media tracker for anime, manga, manhwa, manhua, light and web novels, movies, and TV shows.

Track your progress, organize your library, and keep connected trackers in sync from one interface.

![MediaVault Pro Library Dashboard](docs/img/dashboard.png)
[![Tests](https://github.com/pavankumar-thiramdasu/MediaVault-Pro/actions/workflows/tests.yml/badge.svg)](https://github.com/pavankumar-thiramdasu/MediaVault-Pro/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Modular-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?logo=sqlite&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## Features

- **Personal library** — Track reading and watching progress, scores, notes, status, and hiatus overrides.
- **Catalog enrichment** — Fill in covers and metadata through a multi-stage enrichment pipeline.
- **Tracker sync** — Connect AniList, MyAnimeList, Comick, MangaBaka, Simkl, and Trakt via OAuth 2.0 PKCE.
- **Offline PWA & remote sync** — Install on mobile or desktop with IndexedDB offline support and Tailscale Serve auto-sync.
- **Discovery & link tools** — Find recommendations (`For You 8+`), auto-discover missing site links, track unread releases, and migrate domains in bulk.
- **Library tools** — Preview imports, undo bulk changes, link pages with a 1-click bookmarklet, and enrich standalone JSON or Excel files.
- **Activity insights** — View consumption history, streaks, and a GitHub-style activity heatmap.

[Explore the full screenshot gallery →](docs/screenshots.md)

## Architecture & Security

- **Stack:** Modular FastAPI backend, Pydantic v2 validation, SQLite in WAL mode, and a vanilla JavaScript + Tailwind CSS PWA frontend.
- **Authentication:** Argon2id password hashing with HttpOnly session cookies, per-session `X-CSRF-Token`, `X-Requested-With`, and strict Origin/Host checks.
- **Encryption at rest:** MultiFernet (AES-128-CBC + HMAC-SHA256) for stored OAuth tokens and encrypted `.db.enc` backups, with master keys stored outside SQLite.
- **Safe web requests:** Strict Content Security Policy (with a dedicated worker CSP for `/sw.js`), same-origin `/quick-link` bookmarklet bridge, request body size limits, and SSRF protection on outbound link probes.

## Quick start

Prerequisites are Python and pip. Windows with Python 3.14+ and Linux are supported.

```bash
git clone [https://github.com/pavankumar-thiramdasu/MediaVault-Pro.git](https://github.com/pavankumar-thiramdasu/MediaVault-Pro.git)
cd MediaVault-Pro
python -m venv .venv
```

Activate the virtual environment:

**Windows PowerShell**

```powershell
.\.venv\Scripts\Activate.ps1
```

**Linux**

```bash
source .venv/bin/activate
```

Install dependencies and start the app:

```bash
python -m pip install --only-binary=:all: -r requirements.txt
python app.py
```

Open [http://localhost:8080](http://localhost:8080) if the browser does not open automatically. Interactive API docs are available at [http://localhost:8080/docs](http://localhost:8080/docs).

## Run modes

| Command | Purpose |
| --- | --- |
| `python app.py` | Local mode (`127.0.0.1:8080`) with browser launch |
| `python app.py --port 8080 --no-browser` | Headless mode |
| `python app.py --lan` | LAN mode with local HTTPS certificate setup |
| `python app.py --lan --tailscale` | LAN mode with automatic Tailscale Serve (`.ts.net`) |

LAN mode may adjust Windows Firewall settings and generate a local certificate. See the operations guide before using it.

For an Ubuntu deployment behind Tailscale Serve:

```bash
uvicorn asgi:app --host 127.0.0.1 --port 8080 --workers 1
tailscale serve --bg 8080
```

## Development

The backend separates API routes, services, database repositories, and tracker integrations, while the browser interface lives in `static/` alongside `index.html`.

```bash
# Run automated test suite (24 tests)
python -m pytest tests/ -v
```

Optional local Tailwind CSS rebuild:

```bash
npm install
npm run build:css
```

## CLI examples

```bash
python cli.py init-db
python cli.py backup --label manual_cli
python cli.py list-backups
python cli.py rotate-keys
python cli.py enrich-file --input scraped_list.json --out enriched_list.json
```

See the setup and operations guide for the full maintenance command reference.

## Documentation

- [Version 7.0 highlights](docs/v7.0-highlights.md)
- [Setup and operations guide](docs/MediaVault_pro_v7.0_Setup_and_Operations_Instructions.md)
- [FastAPI architecture and study guide](docs/MediaVault_pro_v7.0_FastAPI_Architecture_and_Study_Guide.md)
- [Project structure](docs/Project_Structure.md)
- [Screenshot gallery](docs/screenshots.md)
- **Interactive API docs (FastAPI Swagger UI):** Start the app and visit [http://localhost:8080/docs](http://localhost:8080/docs) (`https://localhost:8080/docs` in `--lan` mode)

## Roadmap (v7.1)

- **`Ctrl+K` Command Palette & Saved Smart Lists** — Global keyboard launcher paired with reusable custom filter presets.
- **Per-Title Cadence & Catch-Up Cost** — Release/consumption pacing with estimated time and sessions to catch up.
- **Yearly Wrapped & Custom Collections** — Annual recap powered by `consumption_log` heatmap data alongside manual title collections.