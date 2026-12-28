# MediaVault Pro v5.2: Quick Start & Upgrade Guide

MediaVault Pro v5.2 adds a sixth Novels library, modular HTML dialogs, server-side sync pushes, resilient API retries, improved categorization, and account/catalog enhancements. This guide is based on the supplied v5.2 developer documentation; verify against your installed code.

## 1. Before upgrading

**Back up `mediavault.db` using a SQLite-consistent backup method before replacing files.** Do not delete the database to troubleshoot sync issues: it may contain your users, library, tokens, and preferences.

The v5.2 source layout is:

```text
MediaVault_Pro/
├── app.py
├── db.py
├── oauth_sync.py
├── network.py                 # Unchanged
├── index.html
└── static/
    ├── styles.css             # Unchanged
    ├── app-core.js
    ├── app-sync.js
    ├── app-notifications.js
    ├── modals-account.html     # New HTML partial
    └── modals-vault.html       # New HTML partial
```

Keep all these files from the **same release**. The two modal partials must be served from `/static/` and loaded before the UI initializes.

## 2. Start MediaVault

From PowerShell in the project directory:

```powershell
python app.py
```

For LAN and Tailscale IP access:

```powershell
python app.py --lan
```

For the documented combined LAN and Tailscale Serve setup, if configured:

```powershell
python app.py --lan --tailscale
```

Open the address shown by the server (the documentation uses `http://localhost:8080/index.html`). Network hosting and HTTPS require the appropriate firewall, certificate and Tailscale setup.

## 3. Admin: configure shared OAuth applications

1. Sign in as an administrator.
2. Open **1-Click OAuth & Sync**.
3. Enter app-level Client IDs and, where needed, Client Secrets for **AniList, MAL, Simkl and Trakt**.
4. Save the server credentials.
5. Configure matching redirect URIs in the providers' developer portals.

Each user then clicks **1-Click Connect** and approves access for their **own** provider account. Shared app credentials are not shared personal tokens. Protect `mediavault.db` and never commit tokens or secrets.

## 4. First-run v5.2 checks

1. Open the dashboard and verify the **Novels** tab appears alongside Anime, Manga & Manhwa, Movies, TV Shows, and K-Dramas.
2. Open **Central Catalog & Quick Add** and run **Prefetch Central Catalog** to populate available novels and superhero titles.
3. Confirm previously added titles disappear from **your** catalog results, without affecting other users.
4. If older imports were categorized as TV instead of Anime, back up the database and run **Deduplicate & Repair**. Review the results.
5. Test **By Franchise / Series** grouping and the **Superhero** smart filter.
6. Change a card's progress with +/- and verify the local update and delayed provider sync.
7. Check **Account & List Sharing** and **Change My Username**; admin privileges should remain attached to the account.
8. Verify the browser favicon and mobile home-screen icon metadata.

## 5. What's changed in v5.2

### Novels and improved classification

- **Light & Web Novels** use the new `novel` category.
- AniList `NOVEL` and MAL `light_novel` / `novel` formats should route to Novels.
- Simkl/Trakt imports should not overwrite existing anime, manga or novel categories with `tv`.
- The deduplication workflow can repair certain incorrectly classified animated series.

### More reliable background sync

- AniList push now uses `/api/anilist/push` on the Python backend.
- Push operations for AniList, MAL, Simkl and Trakt are designed to continue after browser refresh/closure **while the server remains running**.
- Results are written to the per-user **App & Sync Activity Center** (`user_notifications`).
- HTTP 429 and transient timeout handling uses retry/backoff; missing MAL IDs are searched locally in `catalog_cache` first.

### Faster catalog and easier discovery

- Prefetch includes Light Novels and Marvel/DC superhero movies/TV metadata from supported sources.
- A **Superhero** smart filter is available.
- The Central Catalog hides titles already owned by the signed-in user.

### Modular frontend

- `index.html` is now the small application shell.
- `static/modals-account.html` and `static/modals-vault.html` hold the dialogs.
- `static/app-core.js` loads these HTML partials before accessing modal elements.
- `static/app-notifications.js` continues to manage separate release reminders and activity notifications.

### Account and progress improvements

- **Change My Username** can rename an account without removing its role.
- Standard users see **Account & List Sharing**, not an admin-only heading.
- +/- progress changes can auto-sync after a **four-second debounce**.
- **By Franchise / Series** groups related seasons and parts.
- `/icon.svg`, `/favicon.ico`, and `/manifest.json` provide app icon/install metadata.

## 6. Troubleshooting

### Modals do not open after upgrading

- Verify both `static/modals-account.html` and `static/modals-vault.html` exist.
- Confirm the server returns them from `/static/` rather than a 404 page.
- Check the browser console for `loadHtmlPartials()` errors.
- Confirm partial loading finishes before other UI initialization.

### AniList HTTP 429 Too Many Requests

- Inspect rate-limit responses and `Retry-After` headers.
- Confirm the retry/backoff path is active and requests are not being sent in uncontrolled bursts.
- Avoid repeatedly starting the same bulk sync while an earlier one is running.

### MAL search times out or push skips items

- Confirm missing MAL IDs are checked in `catalog_cache` first.
- Review synced/skipped/failed counts in the Activity Center.
- Inspect redacted error logs and verify remote IDs, status values and progress.
- Do not assume every 307/400 response is caused by rate limiting.

### Sync stops or shows no completion message

- Confirm the server process remains running. Browser-independent does **not** mean server-restart-proof.
- Check whether the backend accepted the push request and wrote a per-user notification.
- Verify the correct provider is connected and its token is valid.

### Anime appears in TV Shows

- Confirm the item's provider IDs and existing category.
- Back up the database, run **Deduplicate & Repair**, and review the changed items.
- Verify category protection in Simkl/Trakt pull logic.

### Novels or superhero titles do not appear

- Run catalog prefetch and check its status/errors.
- Confirm the source has matching titles and the local cache is populated.
- Remember that owned titles may be hidden from the current user's catalog results.

### Username changes or admin controls fail

- Check `/api/users/preferences` and the server's authorization checks.
- Confirm the user still has the correct role after renaming.
- Verify that standard users cannot access admin-only API routes.

### Favicon or home-screen icon is missing

- Check `/icon.svg`, `/favicon.ico`, and `/manifest.json` responses.
- Refresh cached browser assets or remove and recreate the home-screen shortcut.
- A manifest alone does not provide offline app support.

## 7. Security and release checklist

- [ ] Back up SQLite data and verify old accounts and media after migration.
- [ ] Keep `mediavault.db`, `backups/`, `logs/`, tokens, secrets and certificate keys out of Git.
- [ ] Confirm all 11 source files are deployed together.
- [ ] Test per-user isolation for tokens, catalog owned-title filtering, and notifications.
- [ ] Test each provider's Connect, Pull and Push operations.
- [ ] Check retry behavior and avoid accidental duplicate updates.
- [ ] Confirm category repair does not merge unrelated seasons/editions.
- [ ] Test modal loading, icons, username changes and progress debounce.
- [ ] Confirm admin-only endpoints and redacted logs remain protected.

## Related documentation

- [`project_structure.md`](project_structure.md): v5.2 architecture and feature map.
- [`MediaVault_Pro_v5_2_Developer_Documentation.md`](MediaVault_Pro_v5_2_Developer_Documentation.md): Detailed developer documentation and React roadmap.
