# MediaVault Pro v5.0: Project Structure & Features

MediaVault Pro v5.0 expands the earlier multi-tracker release with a local metadata catalog, smart library filters, release reminders, improved synchronization, and additional user and admin tools.

> **Documentation scope:** This describes the v5.0 feature set from the project upgrade notes. It is not a source-code audit. Some notes describe proposed changes or later batches; verify that each feature is present in the files you publish. The version label **v5.0** is the intended release name, regardless of earlier v1.7 numbering.

## Project layout

```text
MediaVault_Pro/
├── app.py                  # HTTP server, routes, schedulers, notifications
├── db.py                   # SQLite, migrations, auth, sessions, sharing, logs
├── network.py              # LAN, Tailscale, TLS and network hosting (unchanged)
├── oauth_sync.py           # OAuth, sync, catalog, matching and release data
├── index.html              # Main UI, modals and navigation
├── static/
│   ├── styles.css          # Themes, cards, pills and modal styles
│   ├── app-core.js         # Dashboard, filters, alerts and user interactions
│   ├── app-sync.js         # OAuth UI, sync actions and catalog Quick Add
├── logs/
│   └── mediavault.log      # Runtime log, if file logging is enabled
└── mediavault.db           # Local SQLite data (runtime file; do not commit)
```

`qrcode.min.js`, `logs/`, and `mediavault.db` are conditional/runtime entries rather than guaranteed tracked source files. The QR library may instead be loaded by a script tag.

## Core features retained from the earlier release

### Centralized 1-Click OAuth

- Admin-configured app credentials for **AniList**, **MyAnimeList (MAL)**, **Simkl**, and **Trakt**.
- Per-user OAuth approval and personal token storage in `user_settings`.
- OAuth state and PKCE handling for applicable flows.
- Separate authentication popup/tab, with completion messaging back to the vault.
- Personal library Pull and Push operations, subject to each provider's supported API features.

### Five library categories

| Library | Category key |
|---|---|
| Anime | `anime` |
| Manga & Manhwa | `manga` |
| Movies | `movie` |
| TV Shows | `tv` |
| Korean Dramas | `kdrama` |

### Existing data and hosting

The upgrade is intended to preserve user accounts, PBKDF2 password hashes, lockouts, sharing (`is_shared`, `share_list`), sessions, Excel/JSON backup features, and existing `mediavault.db` records through schema migration.

`network.py` remains unchanged according to the upgrade notes. It continues to own LAN IP detection, Tailscale addressing, certificate handling, firewall integration, and HTTP/HTTPS hosting behavior.

## New and expanded in v5.0

### 1. Central Catalog & Quick Add

A shared SQLite `catalog_cache` stores metadata from trending, popular, airing, upcoming, and searched titles where supported.

- **Personal list caching:** AniList, MAL, and Simkl pulls can also populate the shared catalog.
- **Catalog prefetch:** `/api/catalog/prefetch` collects catalog pages into SQLite.
- **Catalog browse/search:** `/api/catalog` exposes cached results for the **Central Catalog & Quick Add** modal.
- **Quick Add:** Adds a selected catalog title to the user's personal vault.
- **Optional scheduled refresh:** A proposed server-side task refreshes the catalog approximately every 24 hours while the server runs.
- **Content filtering:** AniList catalog queries are intended to exclude adult content using `isAdult: false` and prioritize general-interest genres and tags such as Action, Adventure, Fantasy, Romance, Sci-Fi, Slice of Life, and Isekai.

**Catalog vs. vault:** `catalog_cache` is the shared discovery index; the `media` table contains users' saved titles. Cached metadata can be available offline, but live API search, fresh release data, and synchronization still need network access. Cached entries are not a complete mirror of AniList.

### 2. Smart Shelf Filters & genre selection

The dashboard offers contextual filters without changing the selected library category:

- **All:** No smart shelf filter.
- **Airing Now:** Titles marked as releasing.
- **Almost Done:** Titles one or two episodes/chapters from their recorded total.
- **Binge / Favorite:** User-defined tags; additional custom tags can appear as filter pills.
- **Multi-Synced:** Items linked to multiple providers.
- **Up Next / Behind:** Airing titles with episodes that have released beyond the user's progress.

The **Genre Filter Bar** supports selecting multiple genres/themes, removing individual selections, clearing all, and switching between **Match All (AND)** and **Match Any (OR)**. Genre counts reflect the available library data.

### 3. Release Calendar & sequel reminders

- Weekly Monday–Sunday calendar with airing dates, episode numbers, and countdowns.
- AniList relation data used to detect sequels and prequels for titles already in the vault.
- MAL entries may be enriched through cross-provider ID matching to retrieve AniList relations and English titles.
- New-season alerts can offer **Add to Vault**, **View on AniList/MAL**, and **Checked / Dismiss** actions.
- If a sequel is already in the vault, the alert can become an airing reminder instead of an add prompt.
- Dismissed reminders are tracked per user in `dismissed_reminders`.

Two separate notification areas are described:

1. **Release & Season Reminders:** Season announcements and upcoming episodes.
2. **App & Sync Activity Center:** Per-user sync results and other activity, stored in `user_notifications`.

Toast messages and an inline sync-status banner are intended to remain visible while modals are open.

### 4. Cross-provider deduplication

The matching engine compares IDs such as `anilistId`, `malId`, `simklId`, `traktId`, `tmdbId`, and `imdbId` to identify duplicate titles across providers.

A **Deduplicate & Merge Vault** action is intended to combine compatible records while preserving the highest recorded progress and merging tags/genres. **Review and back up data before merging**, especially when titles have different editions, seasons, or provider mappings.

### 5. Sync reliability improvements

- **MAL:** English-first display using `alternative_titles.en` when available; validation of status/progress; delta-based Push that skips unchanged entries and paces updates; error details for failed requests.
- **Simkl:** OAuth scope and token permissions checks; payload grouping into `movies`, `shows`, and `anime`; movie status normalization.
- **Trakt:** Correct authorization/token endpoint configuration; token refresh handling; import from both watchlists and watched history; clearer reporting when no entries are returned.
- **All providers:** Continue processing other items when a particular title is unavailable or rejected, with skip/failure counts rather than silent data loss.

HTTP 307, 400, 401, and 403 responses can have multiple causes. Inspect the actual response and provider requirements instead of assuming a single fix.

### 6. Security, logging & session improvements

- `security_logs`: Admin-visible audit trail for authentication, OAuth linking, and administrative actions.
- `error_logs` and optional `logs/mediavault.log`: Structured, redacted error reporting.
- `SESSION_CACHE`: In-memory lookup for active sessions, with per-user isolation.
- Optional **Idle Auto-Lock** for inactivity.
- Admin tools for inspecting logs and creating manual database backups.

Sensitive values must be redacted from logs; SQLite storage alone does not imply encryption at rest.

### 7. Personal productivity and UI extras

- **Pick For Me / Spin the Wheel:** Randomly choose a planned title.
- **Personal rating:** 1–10 rating field.
- **Episode notes:** Personal notes, including optional playback timestamps.
- **Keyboard shortcuts:** `/` search, `N` add title, `C` calendar, `R` random pick.
- **Hosting modal:** QR codes, active/inactive hosting status cards, and a guide to the three hosting modes.
- **Dark/light themes:** Frontend styling remains separated in `static/styles.css`.

## Module responsibilities in v5.0

| File | Responsibilities |
|---|---|
| `db.py` | SQLite WAL, non-destructive migrations, user auth, sharing, catalog cache, user notifications, dismissals, audit/error logs, rating and notes fields, deduplication storage |
| `network.py` | LAN/Tailscale IPs and DNS, SSL certificates, Windows firewall, HTTP/HTTPS hosting; unchanged in v5.0 notes |
| `oauth_sync.py` | OAuth URL/token flows, AniList/MAL/Simkl/Trakt Pull/Push, metadata search, catalog prefetch, cross-provider matching, sequel and release metadata |
| `app.py` | Server entry point, API routes, catalog/calendar/deduplication/admin endpoints, optional refresh scheduler, callback handling and status responses |
| `index.html` | Dashboard structure, library tabs, catalog, calendar, notification, network and sync modals |
| `static/styles.css` | Themes, responsive layouts, genre pills, cards, notifications and overlays |
| `static/app-core.js` | Main dashboard, smart filters, genre selection, calendar, notifications, random picker, keyboard shortcuts, ratings, notes and status refresh |
| `static/app-sync.js` | Provider Connect, Pull/Push, OAuth popup behavior, catalog search and Quick Add controls |

### Notable API routes

| Route | Purpose |
|---|---|
| `/api/oauth/start` and `/api/oauth/callback` | Begin and finish OAuth authorization |
| `/api/anilist/pull` | Import personal AniList lists |
| `/api/catalog` | Query the central catalog |
| `/api/catalog/prefetch` | Populate the central catalog cache |
| `/api/calendar` | Fetch release calendar/reminder data |
| `/api/items/deduplicate` | Trigger duplicate review/merge workflow |
| `/api/admin/security-logs` | Admin audit-log view |
| `/api/admin/backup` | Admin database snapshot |
| `/api/status` | Refresh connection/application status |

Route availability and request methods should be checked against the actual `app.py` implementation.

## Data model additions mentioned in v5.0

| Table or field | Purpose |
|---|---|
| `catalog_cache` | Shared catalog metadata |
| `security_logs` | Security/admin audit records |
| `error_logs` | Sanitized application errors |
| `user_notifications` | Per-user app and sync activity |
| `dismissed_reminders` | Per-user dismissed sequel/airing alerts |
| `custom_tags` | User labels for filter pills |
| `score`, `notes` | Personal rating and episode notes |
| Airing schedule fields | Release date, episode and reminder calculations |
| Cross-provider ID fields | Match titles across providers |

The precise table/column layout depends on the installed `db.py`; some labels above describe logical fields rather than guaranteed column names.

## Start and verify

From the project directory:

```powershell
python app.py
```

For the app's LAN mode:

```powershell
python app.py --lan
```

Then open the local URL printed by the server (the project notes use `http://localhost:8080/index.html`). Sign in, connect your providers, and verify the new catalog, filters, calendar, and notifications.

### Release checklist

- [ ] Back up `mediavault.db` before upgrading or deduplicating.
- [ ] Confirm the database migration preserves existing users and saved media.
- [ ] Verify OAuth connection, refresh, Pull, and Push for each provider.
- [ ] Verify cached catalog searches and Quick Add separately from live API searches.
- [ ] Check smart filters, AND/OR genre matching, and custom tag behavior.
- [ ] Check sequel detection, dismissals, release calendar, and per-user notifications.
- [ ] Confirm logs redact credentials and admin routes enforce authorization.
- [ ] Check QR/hosting UI in both normal and `--lan` modes.
- [ ] Exclude `mediavault.db`, logs, secrets, tokens, and certificates/private keys from Git.

## Related documentation

See [`MEDIAVAULT_UPGRADE_GUIDE.md`](MEDIAVAULT_UPGRADE_GUIDE.md) for the earlier quick-start, OAuth setup, and troubleshooting reference. This v5.0 structure document is the overview of the expanded feature set.
