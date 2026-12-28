# MediaVault Pro v5.3: Quick Start & Upgrade Guide

This guide covers upgrading from v5.2, starting MediaVault, and using the v5.3 tracking, sync protection, preview, undo and backup features.

> Based on the supplied v5.3 developer documentation and changelog. Validate the actual implementation before deploying it to a public server. Security/hosting ideas in `new.md` are future proposals, not completed v5.3 changes.

## 1. Back up before upgrading

**Do not delete `mediavault.db`.** It can contain users, OAuth tokens, media, preferences and history.

1. Stop the server.
2. Create a SQLite-consistent backup and keep a copy outside the project directory.
3. Replace the v5.2 source files with a matching v5.3 set.
4. Restart and confirm the schema migration preserves existing users and library records.
5. Verify that all modal partials load and old OAuth connections still work.

## 2. Required files

```text
MediaVaultPro/
├── app.py
├── db.py
├── oauth_sync.py
├── network.py
├── index.html
└── static/
    ├── styles.css
    ├── app-core.js
    ├── app-sync.js
    ├── app-notifications.js
    ├── modals-account.html
    └── modals-vault.html
```

`mediavault.db`, `backups/`, `logs/` and private certificates are runtime/private data and should not be committed to Git.

## 3. Start MediaVault

In PowerShell from the project folder:

```powershell
python app.py
```

For LAN/Tailscale IP access:

```powershell
python app.py --lan
```

For configured Tailscale Serve mode, use the launch options supported by your installed `app.py`/`network.py`. Open the address printed by the server; the developer notes use port `8080`.

## 4. Connect providers

1. Sign in and open **1-Click OAuth & Sync**.
2. An administrator configures shared app Client IDs/Secrets for AniList, MAL, Simkl and Trakt once.
3. Each user chooses **1-Click Connect** and approves their own provider account.
4. Check the Connected badge and run a small Pull or Push test.
5. Review completion summaries in the per-user **App & Sync Activity Center**.

Never commit provider credentials, access tokens or your database to Git.

## 5. New v5.3 workflows

### Seasonal sorting and grouping

Use the **Sort** menu for **Season & Year** (newest/oldest), score, progress or last consumed. Use **Group by Release Season** to group Winter/Spring/Summer/Fall titles by year. Season data is populated from supported AniList/MAL metadata where available.

### Sync Lock and Local Only

- Enable **Sync Lock** on an item to protect local fields such as title, status, progress, score and notes during provider pulls.
- Enable **Local Only** to keep an item out of external pushes and protect its local fields from remote changes.
- Use the provenance view to see manual/API field origins and optionally restore cached API defaults.

**Important:** Check that automatic background sync respects these flags too.

### Preview sync before writing

1. Open **1-Click OAuth & Sync**.
2. Choose **Dry-Run Pull** or **Dry-Run Push** for a provider.
3. Review expected Added, Updated, Skipped and Protected counts.
4. Run the actual sync only when the preview looks correct.
5. Use the saved pre-sync snapshot and **Undo/Rollback** option if a supported operation needs reversing.

Dry-run is a preview, not a substitute for backups. A snapshot can only restore data if the relevant undo record is still available and valid.

### Import with conflict resolution

1. Open the import/backup area.
2. Select a JSON, Excel or CSV file.
3. Review New, Updated, Conflicted and Unchanged counts.
4. For conflicts, choose to preserve local notes/scores, overwrite, or skip as appropriate.
5. Apply the import and keep its undo snapshot until results are verified.

### Advanced progress tracking

- Choose progress units per title: **episodes, chapters, volumes, pages, minutes or %**.
- Mark a title **Caught Up** without treating it as fully completed.
- Use **Start Rewatch/Reread** to reset progress and increment the rewatch count while retaining notes and ratings.
- Record start/completion dates, last consumed time, drop reasons and adaptation checkpoints where useful.

### Organize and recover items

- **To Review:** Capture recommendations before adding them to your main list.
- **Snoozed/Archive:** Remove paused titles from the active dashboard without deleting them.
- **Trash:** Soft-delete and restore items instead of immediately erasing them.
- **Bulk Edit:** Select multiple entries to change status/tags, Sync Lock, archive or trash, with a supported Undo action.

### Reminders, privacy and statistics

- Stalled reminders flag active Watching/Reading entries untouched for **more than 60 days**, with Snooze/On Hold actions.
- **Guest Mode** hides private UI details such as notes/scores; it does not grant secure guest access by itself.
- Write `||spoiler text||` in supported notes to blur it until revealed.
- Shortcuts: `/` search, `N` new entry, `G` guest mode, `Esc` close.
- Statistics include episodes, chapters, estimated time and rating distribution.

## 6. Troubleshooting

### Season sorting looks wrong

- Check `release_season` and `season_year` on the affected item.
- Refresh metadata from AniList/MAL if the provider has season information.
- Confirm season/year ordering rather than alphabetical sorting of season names.

### A provider overwrote a local edit

- Confirm **Sync Lock** was enabled before the pull.
- Check whether the field was edited manually and whether provenance was saved.
- Review the dry-run preview and activity history before trying a rollback.
- Verify background sync follows the same lock rules as manual pulls.

### A Local Only item was pushed externally

- Stop further pushes for that provider and inspect `local_only` on the item.
- Check the backend push path and automatic sync path for filtering.
- Do not assume hiding an item in the UI prevents a server-side push.

### Undo or rollback is unavailable

- Check whether a snapshot was created for that operation and still exists in `undo_snapshots`.
- Review the Activity History and error logs.
- Restore from a verified database backup if undo is not possible, using a test restore first.

### Import shows unexpected conflicts

- Compare provider IDs, titles, status, progress, ratings and notes.
- Prefer preserving local personal notes/scores until the imported values are reviewed.
- Use a preview before applying large imports.

### A title disappeared from the dashboard

- Check **Snoozed/Archive**, **Trash**, **To Review**, status filters and Guest Mode.
- Check whether a bulk action or deduplication changed its category.
- Inspect Activity History and Undo snapshots.

### A modal fails to open

- Confirm both `static/modals-account.html` and `static/modals-vault.html` load successfully.
- Inspect the browser console for partial-loader errors.
- Make sure HTML partial loading finishes before UI initialization.

### Backup restore fails

- Confirm the backup is a valid SQLite snapshot and passes integrity checks.
- Verify the server can read the backup and write to the database directory.
- Take a separate safety backup before restoring over an existing vault.

## 7. Release verification checklist

- [ ] Existing accounts, sharing, sessions, OAuth connections and media survive migration.
- [ ] Seasonal sorting/grouping works for all four seasons and across years.
- [ ] Sync Lock and Local Only protect data in manual and automatic sync.
- [ ] Dry-run previews make no database changes.
- [ ] Rollback, import conflict resolution and bulk undo work with test records.
- [ ] Archive/Trash restore and rewatch reset preserve intended personal data.
- [ ] Guest Mode, spoiler blur, shortcuts and statistics behave as documented.
- [ ] Stalled nudges respect last-consumed timestamps and per-user state.
- [ ] Backups pass integrity checks and a test restore succeeds.
- [ ] Logs redact secrets; admin-only routes remain protected.
- [ ] Private database, backup, log and key files are ignored by Git.

## Related documents

- [`project_structure.md`](project_structure.md): v5.3 architecture and features.
- [`MediaVault_Pro_v5_3_Complete_Documentation.md`](MediaVault_Pro_v5_3_Complete_Documentation.md): Developer technology stack and React roadmap.

## Future security/hosting roadmap (not v5.3 functionality)

The supplied future-work notes propose stronger first-run admin setup, strict OAuth state checks, session revocation, Argon2id, XSS auditing, Linux deployment with Flask/Gunicorn/Nginx, pinned/local frontend assets and a service worker. Treat these as **planned improvements**, not security guarantees for this release.
