# MediaVault Pro

A local-first, self-hosted media tracker for anime, manga, manhwa, manhua, light and web novels, movies, and TV shows.

Track your progress, organize your library, and keep connected trackers in sync from one clean, offline-capable interface.

![MediaVault Pro Library Dashboard](docs/img/dashboard.png)
[![Tests](https://github.com/pavankumar-thiramdasu/MediaVault-Pro/actions/workflows/tests.yml/badge.svg)](https://github.com/pavankumar-thiramdasu/MediaVault-Pro/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Modular-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?logo=sqlite&logoColor=white)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## Features

- **Focused library & `Today` view** — Quiet header (`Search` + `Ctrl+K`, single notification bell, `+ Add`), collapsible `Filters` panel with `Manga / Manhwa / Manhua` format pills, and a dedicated **Today** dashboard with per-title cadence & catch-up estimates, unread releases, airing today, and sequel alerts.
- **Command Palette, Smart Lists & Custom Collections** — Press `Ctrl+K` to jump to any title, increment `+1`, apply reusable filter presets, or trigger actions; organize titles across categories into SQLite-backed **Custom Collections**.
- **Sleek 6-tab Detail Modal & Rich Metadata** — Unified tracker + date header, progressive `+ Add` form, `<br>`-cleaned bottom synopsis, tucked `malSync::` notes in Provenance, and lazy-loaded SQLite-cached **Characters**, **Staff / Authors**, **Country**, and **Community Stats** (AniList + Jikan/MAL fallback).
- **Tracker sync & enrichment** — 7-stage metadata enricher and 6-provider OAuth 2.0 PKCE sync (**AniList**, **MyAnimeList**, **Comick.dev**, **MangaBaka**, **Simkl**, **Trakt.tv**) with unified Sync All and live progress checklist.
- **Offline PWA & remote sync** — Install on mobile or desktop with IndexedDB snapshots, conflict-safe offline progress queue, and Tailscale Serve auto-sync.
- **Discovery, link & library tools** — `For You (8+)` recommendations, 2-pass Auto-Link Finder, 1-click confirmed `/quick-link` bookmarklet, bulk domain migrator, broken-link health scanner, standalone file enricher, and 1-click Undo snapshots.
- **Activity Heatmap & Yearly Wrapped** — Track daily reading/watching streaks, 12-week trends, and an annual **Yearly Wrapped** recap powered by `consumption_log`.

[Explore the full screenshot gallery →](docs/screenshots.md)

## Architecture & Security

- **Stack:** Modular FastAPI backend, Pydantic v2 strict validation, SQLite in WAL mode with `ON DELETE CASCADE`, and a zero-inline-JS Vanilla JavaScript + Tailwind CSS PWA frontend.
- **Authentication & Sessions:** Argon2id password hashing, SHA-256 hashed session tokens stored at rest in SQLite, HttpOnly `mv_session` cookies, loopback/one-time-token first-run LAN setup guard, per-session `X-CSRF-Token`, `X-Requested-With`, and strict Origin/Host checks.
- **Encryption at rest:** MultiFernet (AES-128-CBC + HMAC-SHA256) for stored OAuth tokens and verified `.db.enc` backups, with master keys stored outside SQLite.
- **Hardened Web Surface:** Strict `script-src 'self'` Content Security Policy on the main application (zero inline `onclick` handlers), explicit Save confirmation + `http`/`https` validation on `/quick-link`, `os.path.commonpath` static traversal guard, allowlisted `/api/settings`, request body size limits, and SSRF protection on outbound probes.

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
| `python app.py --lan` | LAN mode with local HTTPS certificate setup (prints a one-time setup key on fresh installs) |
| `python app.py --lan --tailscale` | LAN mode with automatic Tailscale Serve (`.ts.net`) |

LAN mode may adjust Windows Firewall settings and generate a local certificate. See the operations guide before using it.

For an Ubuntu deployment behind Tailscale Serve:

```bash
uvicorn asgi:app --host 127.0.0.1 --port 8080 --workers 1
tailscale serve --bg 8080
```

## Development

The backend separates API routes, services, modular database repositories, and tracker integrations, while the browser interface lives in `static/` alongside `index.html`.

```bash
# Run automated test suite (31 tests)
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

- [Version 7.1 highlights](docs/v7.1-highlights.md)
- [Setup and operations guide](docs/MediaVault_pro_v7.1_Setup_and_Operations_Instructions.md)
- [FastAPI architecture and study guide](docs/MediaVault_pro_v7.1_FastAPI_Architecture_and_Study_Guide.md)
- [Project structure](docs/Project_Structure.md)
- [Screenshot gallery](docs/screenshots.md)
- **Interactive API docs (FastAPI Swagger UI):** Start the app and visit [http://localhost:8080/docs](http://localhost:8080/docs) (`https://localhost:8080/docs` in `--lan` mode)