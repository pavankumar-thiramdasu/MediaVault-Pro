# MediaVault Pro v5.3: Project Structure & Features

**Release:** v5.3, Feature-Complete Edition  
**Architecture:** Local-first Python 3 HTTP/HTTPS, SQLite WAL, modular HTML/JavaScript, OAuth 2.0 and PKCE.

MediaVault Pro v5.3 builds on v5.2's six-category library, modular HTML, backend sync, catalog, and notifications. The main additions are **seasonal organization, per-title sync ownership, dry-run previews, rollback, import conflict handling, advanced tracking, archive/trash, and safer backups**.

> Based on the supplied v5.3 developer documentation and changelog, not an audit of deployed source files. Future production-hosting/security proposals in `new.md` are not presented as completed v5.3 features.

## Project tree

```text
MediaVaultPro/
├── app.py                         # HTTP routes, sync, bulk, import, backups
├── db.py                          # SQLite WAL, migrations, snapshots, history
├── oauth_sync.py                  # OAuth, providers, seasonal data, sync policy
├── network.py                     # Local/LAN/Tailscale HTTP/HTTPS
├── index.html                     # Main shell, toolbar, bulk action bar
└── static/
    ├── styles.css                 # Themes and responsive styles
    ├── app-core.js                # Dashboard, filters, progress, undo, stats
    ├── app-sync.js                # Sync previews, rollback and provenance UI
    ├── app-notifications.js       # Season and stalled reminders, activity
    ├── modals-account.html        # Account, OAuth, network, backup dialogs
    └── modals-vault.html          # Editor, calendar, catalog, import, stats
```

**Runtime storage:** `mediavault.db`, `backups/`, and `logs/` are generated or managed at runtime. Icon and manifest URLs (`/icon.svg`, `/favicon.ico`, `/manifest.json`) may be served by `app.py`; do not assume they are separate repository files.

## Six library categories

| Category | Key |
|---|---|
| Anime | `anime` |
| Manga & Manhwa | `manga` |
| Light & Web Novels | `novel` |
| Movies | `movie` |
| TV Shows | `tv` |
| Korean Dramas | `kdrama` |

Marvel/DC titles are discoverable through the superhero catalog/filter, not a seventh category.

## What's new in v5.3

### Seasonal metadata, sorting and grouping

- Store `release_season` (`WINTER`, `SPRING`, `SUMMER`, `FALL`) and `season_year` from available AniList/MAL data.
- Sort by season/year newest or oldest; group cards by release season.
- Other sort options include score, progress, last consumed/updated and title.

### Per-title sync ownership and provenance

- **Sync Lock (`sync_locked`):** Protect local title, status, progress, score and notes from remote pull overwrites.
- **Local Only (`local_only`):** Exclude an entry from external pushes and protect it from remote pull changes.
- **Field provenance (`provenance_json`):** Record whether values came from manual edits or APIs and provide a reset-to-cached-defaults action.
- Apply these policies to manual sync, background sync and bulk operations consistently.

### Safe sync, imports and rollback

- **Dry-Run Pull/Push:** Preview additions, updates and protected/skipped items before applying changes.
- **Undo snapshots (`undo_snapshots`):** Save pre-change state for sync, import, bulk edit and other supported operations.
- **Import preview:** Classify new, updated, conflicted and unchanged records from JSON/Excel/CSV; choose preserve, overwrite or skip for conflicts.
- **Atomic bulk actions:** Change statuses/tags, Sync Lock, archive or trash selected entries with a single undoable operation.
- **Verified backups:** Use SQLite-consistent snapshots and integrity checks before download/restore; take a safety backup before restoration.

### Advanced tracking and library management

- Per-item `progress_unit`: episodes, chapters, volumes, pages, minutes or percent.
- **Caught Up** status, `rewatch_count`, rewatch/reread reset wizard, dates and drop/adaptation notes.
- **To Review** capture inbox, **Snoozed/Archive**, and recoverable **Trash** (soft delete).
- Optimistic progress/edit UI with **Undo** toasts; activity history records changes.
- Stalled reminders for active titles untouched for more than 60 days, with Snooze/On Hold actions.

### Privacy and usability

- **Guest Mode** hides personal notes/scores in the UI; it is not a substitute for server-side access control.
- Spoiler notes using `||spoiler text||` reveal on click.
- Keyboard shortcuts: `/` search, `N` new entry, `G` guest mode, `Esc` close.
- Expanded statistics: episodes, chapters, estimated watch/read hours and 1–10 rating distribution.

## Retained from v5.2 and earlier

- One-click per-user AniList, MAL, Simkl and Trakt OAuth; backend-driven pushes and activity summaries.
- Rate-limit/timeout retry, MAL delta push and MAL-to-AniList sequel enrichment.
- Central Catalog & Quick Add, superhero discovery, owned-title filtering, and anime/TV classification repair.
- Sequel/release reminders, separate Activity Center, custom tags, genre AND/OR filtering, franchise grouping.
- Account sharing, username changes, session caching, redacted error logging, and LAN/Tailscale hosting.
- Three-file HTML layout (`index.html` plus two modal partials) and three JavaScript modules.

## Module responsibilities

| File | Responsibilities |
|---|---|
| `db.py` | Schema migration, media fields, activity history, undo snapshots, transactions, integrity checks and backups |
| `oauth_sync.py` | Seasonal metadata, OAuth, provider Pull/Push, sync lock/local-only rules, dry-run, stalled alerts |
| `app.py` | API routes for import preview, bulk edits, undo, consistency checks, history, backups and sync |
| `network.py` | Local/LAN/Tailscale networking, certificates and hosting |
| `index.html` | Shell, seasonal sort/group controls, inbox, guest toggle, bulk action bar |
| `static/app-core.js` | Tracking UI, sorting/grouping, progress units, rewatch, archive/trash, optimistic undo, stats |
| `static/app-sync.js` | Dry-run preview, rollback, import conflict and provenance controls |
| `static/app-notifications.js` | Release/sequel reminders, stalled nudges, activity messages |
| `static/modals-account.html` | OAuth preview/rollback, accounts, notifications, backups |
| `static/modals-vault.html` | Editor, import conflicts, history, catalog, calendar, statistics |
| `static/styles.css` | Visual styles and themes |

## Data model additions

| Table/field | Purpose |
|---|---|
| `media.release_season`, `media.season_year` | Seasonal organization |
| `media.progress_unit`, `media.rewatch_count` | Custom tracking and rewatches |
| `media.started_at`, `completed_at`, `last_consumed_at` | Consumption timeline |
| `media.drop_reason`, `adaptation_note` | Personal tracking context |
| `media.sync_locked`, `local_only`, `provenance_json` | Sync ownership and field sources |
| `media.is_archived`, `is_trashed` | Snooze/archive and recoverable deletion |
| `activity_history` | User action audit/history |
| `undo_snapshots` | Pre-change rollback data |

Existing tables include `users`, `sessions`, `user_settings`, `server_oauth_config`, `media`, `catalog_cache`, `user_notifications`, `dismissed_reminders`, `security_logs`, and `error_logs`. Exact schema is defined by the installed `db.py`.

## API areas described in the v5.3 notes

- Provider pull/push endpoints with `dry_run` preview support.
- `/api/items/import`: import preview and conflict resolution.
- `/api/items/bulk`: transactional bulk actions.
- `/api/undo` or `/api/undo/restore`: undo snapshots (verify exact route).
- `/api/vault/consistency`: library health/repair.
- `/api/admin/backups`: verified snapshot list/download/restore.
- Existing `/api/notifications`, `/api/reminders/action`, `/api/catalog`, `/api/calendar` and OAuth routes.

Check request methods, authorization and payloads in `app.py` before building integrations.

## Startup and upgrade checks

```powershell
python app.py
# LAN mode
python app.py --lan
```

1. Back up the SQLite database before replacing files.
2. Deploy all 11 source files together and verify HTML partial loading.
3. Confirm migrations preserve accounts, OAuth settings, and existing media.
4. Test seasonal sorting, sync locks, local-only behavior and dry-run previews.
5. Verify rollback and restore using **test data**, not the only copy of a live vault.
6. Test import conflicts, atomic bulk actions, archive/trash recovery and guest mode.
7. Verify per-user isolation, permissions, and secret redaction.
8. Keep databases, backups, logs, tokens and certificate keys out of Git.

## Related documentation

- [`MEDIAVAULT_UPGRADE_GUIDE.md`](MEDIAVAULT_UPGRADE_GUIDE.md): v5.3 quick start and troubleshooting.
- [`MediaVault_Pro_v5_3_Complete_Documentation.md`](MediaVault_Pro_v5_3_Complete_Documentation.md): Full v5.3 technology and architecture reference.

### Future work, not claimed as v5.3 implementation

The supplied `new.md` separately proposes first-run admin setup, stricter OAuth state/session handling, stronger password hashing, XSS auditing, Linux production deployment with Flask/Gunicorn/Nginx, local Tailwind builds and a service worker. These are **future security/hosting recommendations**, not verified features of this release.
