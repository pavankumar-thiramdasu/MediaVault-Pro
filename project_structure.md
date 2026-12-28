# MediaVault Pro v5.1: Project Structure & Features

**Release:** v5.1, Modular Full-Stack Edition  
**Stack:** Python 3 HTTP/HTTPS server, SQLite WAL, modular vanilla JavaScript, Tailwind CSS  
**Documentation:** [Upgrade & Quick Start Guide](MEDIAVAULT_UPGRADE_GUIDE.md) | `MediaVault_Pro_v5_1_Developer_Documentation.docx`

MediaVault Pro v5.1 builds on the v5.0 multi-provider library and catalog with stronger per-user notifications, smarter sequel reminders, improved MAL synchronization, session caching, and redacted error logging.

> This is a documentation update based on the supplied v5.1 developer document and upgrade notes, not an independent source-code verification. The notes also discuss **v5.2 plans** (novels, split HTML partials, backend AniList push); those are **not** listed as v5.1 features here.

## Project tree

```text
MediaVault_Pro/
├── app.py                         # HTTP/HTTPS request handler, API routes, scheduler
├── db.py                          # SQLite WAL, migrations, auth, sessions, logging
├── network.py                     # LAN, Tailscale, certificates, firewall, hosting
├── oauth_sync.py                  # OAuth, sync, catalog, sequel/airing intelligence
├── index.html                     # App shell, sidebar, modals, notification buttons
├── static/
│   ├── styles.css                 # Dark/light themes and visual styling
│   ├── app-core.js                # Main UI, users, library, filters, admin tools
│   ├── app-sync.js                # OAuth popup, sync actions, catalog search
│   └── app-notifications.js       # Release reminders and app activity center (NEW)
├── logs/
│   └── mediavault_errors.log      # Redacted error log (generated at runtime)
├── backups/                       # Database backups (generated at runtime)
└── mediavault.db                  # SQLite database (generated at runtime)
```

`logs/`, `backups/`, and `mediavault.db` are runtime data, not files to commit. `network.py` and `static/styles.css` are unchanged in the v5.1 batch notes.

## Features carried forward from v5.0

- **One-click OAuth:** Admin configures shared app credentials; each user connects their own AniList, MyAnimeList (MAL), Simkl, and Trakt account. Personal tokens belong to the user, not the server's shared account.
- **Five library categories:** Anime (`anime`), Manga & Manhwa (`manga`), Movies (`movie`), TV Shows (`tv`), Korean Dramas (`kdrama`).
- **Central Catalog & Quick Add:** Shared `catalog_cache`, prefetch/search, and local catalog discovery.
- **Smart Shelf Filters:** Airing, Almost Done, custom tags, and multi-genre AND/OR filtering.
- **Release Calendar:** Weekly airing schedule and episode countdowns.
- **Cross-provider matching:** IDs from AniList, MAL, Simkl, Trakt, IMDb, and TMDb help identify the same media across services.
- **Library tools:** Ratings, notes, selective sharing, Excel/JSON backups, random picker, keyboard shortcuts, and hosting-mode cards where enabled.
- **Network modes:** Local-only, LAN/Tailscale IP, and Tailscale Serve, managed by `network.py`.

## What's new or refined in v5.1

### 1. Smart Sequel & Airing Reminder Engine

The reminder engine checks whether a sequel is already in the current user's vault before suggesting it.

- **Sequel not owned:** Show **Add to List**, **View AniList**, **View MAL**, **Checked**, and **Dismiss** actions.
- **Checked:** Keep the reminder visible but remove the Add action.
- **Dismissed:** Hide the reminder for that user.
- **Sequel already owned and airing:** Replace the Add prompt with an **Airing Now in Your List** reminder.
- **Up Next / Behind:** Highlight airing titles with released episodes beyond the user's tracked progress.

Reminder state is stored per user in `dismissed_reminders`.

### 2. MAL-to-AniList cross-enrichment

`oauth_sync.py` uses MAL IDs to query AniList relation and airing information in batches. This is intended to enrich MAL-imported titles with English display titles, sequel links, and episode countdowns when matching information is available.

### 3. Two separate notification systems

| UI area | Purpose | Persistence |
|---|---|---|
| **Release & Season Reminders** (calendar bell) | New seasons and airing episodes | Reminder state in `dismissed_reminders` |
| **App & Sync Activity Center** (inbox) | Per-user sync results and application activity | `user_notifications` |

`static/app-notifications.js` is the new dedicated frontend module for counters, reminder actions, and activity messages. The UI also keeps toast notifications above modal overlays and shows a **Live Sync Status Banner** inside the sync modal.

### 4. Smarter MAL Delta Push

Instead of blindly updating every item, `push_to_mal` compares the remote MAL list against the local vault, skips unchanged entries, and sends paced updates for changed items. The v5.1 developer document describes a **0.35-second delay** between changed-item requests and structured **synced / skipped / failed** counts.

This reduces unnecessary requests; it does not guarantee that every HTTP 307 or other provider error is eliminated.

### 5. Session cache and redacted error logging

- `SESSION_CACHE` stores active session lookups in memory with a documented **5-minute TTL**.
- Invalidation is intended for logout, account lock, password changes, and relevant admin/user changes.
- `log_error()` and `redact_secrets()` are used to prevent bearer tokens, secrets, and sensitive query strings from appearing in routine logs.
- Errors are stored in `error_logs` and `logs/mediavault_errors.log`.
- Admins can view and clear redacted error records through `/api/admin/error-logs`.

### 6. Personal rating and episode notes

The `media` records include a **1–10 score** and personal **notes**, including optional timestamps such as `Paused at 14:20`.

## File responsibilities

| File | Role |
|---|---|
| `app.py` | HTTP/HTTPS routing, anti-CSRF checks, API handlers, notification/reminder actions, admin error-log endpoints, background catalog refresh |
| `db.py` | SQLite WAL and migrations, PBKDF2 auth, `SESSION_CACHE`, per-user notification/reminder persistence, `log_error()` |
| `oauth_sync.py` | OAuth 2.0/PKCE, AniList/MAL/Simkl/Trakt Pull/Push, MAL delta push, AniList relation enrichment, sequel calendar and catalog logic |
| `network.py` | IP/Tailscale discovery, SSL certificate and firewall helpers, dual-protocol hosting; unchanged in v5.1 |
| `index.html` | Main dashboard markup, navigation, modals, two top-bar notification controls |
| `static/styles.css` | Dark/light themes, responsive styling, scrolling and animation; unchanged in v5.1 notes |
| `static/app-core.js` | Auth, users, sharing, cards, stats, smart/genre filters, main UI state |
| `static/app-sync.js` | OAuth popup handlers, sync controls, catalog search and live sync banner |
| `static/app-notifications.js` | Release reminder drawer, Activity Center, counters, Checked/Dismiss actions |

## SQLite overview

| Table | Role |
|---|---|
| `users` | User accounts, password hashes, roles, lockout/sharing state |
| `sessions` | Persistent sessions, accelerated by `SESSION_CACHE` |
| `user_settings` | Per-user provider access/refresh tokens and settings |
| `server_oauth_config` | Shared admin-configured provider client credentials |
| `media` | Per-user library, provider IDs, progress, genres, `score`, `notes`, tags and release fields |
| `catalog_cache` | Shared searchable metadata catalog |
| `user_notifications` | Per-user sync/app activity messages |
| `dismissed_reminders` | Per-user Checked/Dismissed reminder state |
| `security_logs` | Security and admin audit trail |
| `error_logs` | Sanitized application errors |

The developer document describes SQLite WAL, a re-entrant database lock, and automatic backups before certain batch writes. Verify those protections in your installed `db.py`.

## Notable API endpoints

| Endpoint | Purpose |
|---|---|
| `/api/oauth/start`, `/api/oauth/callback` | OAuth authorization flow |
| `/api/anilist/pull` | Pull personal AniList lists |
| `/api/catalog`, `/api/catalog/prefetch` | Browse and populate local catalog |
| `/api/calendar` | Release schedule and sequel alerts |
| `/api/notifications` | List/manage per-user activity notifications |
| `/api/reminders/action` | Persist Checked or Dismiss reminder actions |
| `/api/admin/error-logs` | Admin-only redacted error log viewer/clear |
| `/api/items/deduplicate` | Cross-provider duplicate workflow |
| `/api/status` | Refresh connection/application status |

Request methods and exact response fields depend on the deployed backend.

## Hosting modes

```powershell
python app.py              # Local-only HTTP
python app.py --lan        # LAN / Tailscale IP hosting
python app.py --tailscale  # Tailscale Serve mode, if configured
```

The v5.1 developer document describes port **8080** and a Tailscale Serve HTTPS domain. LAN HTTPS may use a self-signed certificate, so browser trust behavior differs from Tailscale Serve. Confirm firewall, certificates, and access permissions before enabling network access.

## Release checklist

- [ ] Back up `mediavault.db` before upgrading.
- [ ] Confirm migrations add `user_notifications`, `dismissed_reminders`, `error_logs`, `score`, and `notes` without deleting user data.
- [ ] Verify `static/app-notifications.js` is loaded by `index.html` in the correct order.
- [ ] Test Checked vs Dismissed reminder behavior for two separate users.
- [ ] Test MAL delta push and review synced/skipped/failed counts.
- [ ] Test activity notifications while the sync modal is open.
- [ ] Verify session invalidation after logout, lock and password changes.
- [ ] Confirm error logs and HTTP access logs do not expose tokens or OAuth codes.
- [ ] Restrict admin log routes and keep database, backups, logs, and private keys out of Git.

## Documentation

- [`MEDIAVAULT_UPGRADE_GUIDE.md`](MEDIAVAULT_UPGRADE_GUIDE.md): Startup, OAuth setup, and troubleshooting for v5.1.
- `MediaVault_Pro_v5_1_Developer_Documentation.docx`: Full developer architecture, schema and React migration notes. Keep this file unchanged if uploading it to Git.

> **Version boundary:** The supplied notes also contain a later **v5.2** roadmap for novels, Marvel/DC catalog, backend AniList pushes, and HTML modal partials. Those features are intentionally excluded from this v5.1 structure document.
