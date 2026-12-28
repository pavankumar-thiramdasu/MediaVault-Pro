# MediaVault Pro v5.1: Quick Start & Upgrade Guide

This guide covers starting MediaVault Pro v5.1, connecting provider accounts, using the updated reminder and activity features, and diagnosing common synchronization problems.

> Based on the supplied v5.1 developer documentation and upgrade notes. Verify file names, routes, and actual behavior against the code in your release. v5.2 plans mentioned elsewhere are not part of this guide.

## 1. Required files

```text
MediaVault_Pro/
├── app.py
├── db.py
├── network.py
├── oauth_sync.py
├── index.html
└── static/
    ├── styles.css
    ├── app-core.js
    ├── app-sync.js
    └── app-notifications.js  # New in v5.1
```

The SQLite database (`mediavault.db`), `logs/`, and `backups/` are runtime data. Do not commit them to a public repository.

## 2. Back up before upgrading

1. Stop the server.
2. Make a backup of `mediavault.db` using the application's backup tool or a SQLite-consistent backup method.
3. Keep the backup somewhere outside your repository.
4. Install the v5.1 source files together, especially the new `static/app-notifications.js`.
5. Restart and confirm existing accounts, media, sharing settings, and provider connections are still present.

**Do not delete `mediavault.db` to fix sync problems.** Deleting it can erase accounts, saved media, sessions, tokens, and settings. Do not rely on default admin credentials after a reset.

## 3. Start the server

From PowerShell in the project directory:

```powershell
python app.py
```

For LAN/Tailscale IP hosting:

```powershell
python app.py --lan
```

For the documented Tailscale Serve mode, if installed and configured:

```powershell
python app.py --tailscale
```

The v5.1 developer document uses `http://localhost:8080/index.html` for local access. Follow the actual URL printed by your server. Do not expose an admin-capable server to untrusted networks without suitable protections.

## 4. Configure one-click OAuth (admin)

1. Sign in as an administrator.
2. Open **1-Click OAuth & Sync** (also described in older versions as **OAuth & API Hub**).
3. Find **Admin One-Time OAuth App Setup**.
4. Enter the application Client ID and, where needed, Client Secret for **AniList**, **MyAnimeList (MAL)**, **Simkl**, and **Trakt**.
5. Save the server credentials.
6. Register the correct redirect/callback URL in each provider's developer settings.

The app-level credentials are shared; each user authorizes their **own** provider account. Per-user tokens are stored in `user_settings`. Shared app credentials are described as stored in `server_oauth_config`.

> Protect the SQLite database with appropriate filesystem permissions and backups. Storing credentials in SQLite does not by itself mean they are encrypted at rest.

## 5. Connect and sync a user account

1. Open **1-Click OAuth & Sync**.
2. Select **1-Click Connect** for a provider.
3. Approve access in the provider's authorization window.
4. Return to the vault and check the Connected badge.
5. Use **Pull** to import supported items and **Push** to send supported local changes.
6. Watch the **Live Sync Status Banner** and the **App & Sync Activity Center** for results.

The OAuth window is intended to notify the main vault on completion. If a popup cannot close automatically, return to the original tab and refresh its connection status.

## 6. What's new in v5.1

### Smarter sequel and airing reminders

The calendar-bell area checks whether a new season is already in your vault:

- **Not in vault:** **Add to List**, **View AniList**, **View MAL**, **Checked**, and **Dismiss** actions.
- **Checked:** Removes the Add button while keeping the reminder visible.
- **Dismiss:** Hides the reminder for your account.
- **Already in vault and airing:** Shows an **Airing Now in Your List** reminder rather than suggesting another copy.

MAL-imported anime can be enriched using AniList relations for sequel information, English titles, and episode countdowns where data is available.

### Two notification areas

- **Release & Season Reminders:** New seasons, airing episodes, and Up Next/Behind information.
- **App & Sync Activity Center:** Per-user application and synchronization summaries, stored in `user_notifications`.

The new `static/app-notifications.js` handles these separate interfaces. Toasts and a live sync banner are designed to stay visible over open modals.

### MAL Smart Delta Push

v5.1 compares your local list with MAL before pushing, skips unchanged items, and paces updates for changed items. Results can be reported as **synced**, **skipped**, and **failed**. This reduces redundant requests but does not guarantee immunity from provider rate limits or validation errors.

### Session and error-log improvements

- Active session lookups are cached in `SESSION_CACHE` with a documented 5-minute TTL.
- Session cache invalidation is intended for logout, account locks, password changes, and relevant administrative updates.
- Sensitive values are redacted from backend/access logs.
- Admins can inspect and clear sanitized errors using the **Admin Error Logs** interface backed by `/api/admin/error-logs`.

### Other library features

The v5.1 release continues to describe five media categories, Central Catalog & Quick Add, smart genre/tag filters, a weekly release calendar, ratings (1–10), personal episode notes, deduplication, and multi-provider metadata search.

## 7. Troubleshooting

### OAuth popup completes but Connected badge stays unchanged

- Check whether the callback succeeded.
- Return to the vault and refresh its connection status.
- Check popup blockers and browser console errors.
- Ensure callback messages validate the sender origin and do not expose tokens.

### Trakt HTTP 401 Unauthorized

- Confirm that the correct user's Trakt token exists and is valid.
- Verify bearer token, API key, API version, and required headers.
- Reconnect the account if the token was revoked or cannot be refreshed.
- Inspect the response body rather than assuming the error is caused by one header.

### Simkl HTTP 400 or 403

- For 400, check payload IDs and the category arrays: `movies`, `shows`, and `anime`.
- For 403, inspect token permissions/scopes and whether the operation is allowed for the connected account.
- Verify provider authorization/token endpoint settings against current provider documentation.

### MAL HTTP 307, 400, or timeout

- Check the returned response and error body.
- Confirm valid MAL status enums and progress values.
- Verify that English display titles do not replace the provider IDs used for updates.
- Confirm the v5.1 delta-push path skips unchanged items and paces modified requests.
- Investigate rate limiting, redirects, and network timeouts separately; HTTP 307 alone does not prove a rate-limit problem.

### Sequel alert incorrectly asks to add an owned season

- Confirm the sequel is in the current user's vault.
- Check AniList/MAL IDs and normalized-title matching.
- Refresh enrichment data if the provider mapping is missing.
- Use **Checked** to keep the reminder but hide the Add action, or **Dismiss** to hide it entirely.

### No sync activity or reminders appear

- Confirm `static/app-notifications.js` loads without errors.
- Verify that `user_notifications` and `dismissed_reminders` migrated successfully.
- Check `/api/notifications`, `/api/reminders/action`, and the calendar endpoint in the server logs.
- Ensure each user sees only their own notifications and reminder states.

### Redacted error log missing

- Check that `logs/` is writable by the server process.
- Confirm `error_logs` exists and `log_error()` is called for handled failures.
- Verify admin permissions for `/api/admin/error-logs`.
- Never disable redaction just to debug a token-related problem.

## 8. Upgrade verification checklist

- [ ] Existing users, passwords, sessions, media and sharing survive the migration.
- [ ] `app-notifications.js` is present and loaded.
- [ ] Each provider can connect, Pull and Push where supported.
- [ ] MAL delta push reports meaningful synced/skipped/failed counts.
- [ ] Checked and Dismissed season actions persist separately for each user.
- [ ] Activity Center messages do not appear in the Release Reminders drawer.
- [ ] Toasts and live sync status are visible while the sync modal is open.
- [ ] Session cache is invalidated after sensitive account changes.
- [ ] Error logs are redacted and admin-only.
- [ ] Database, logs, backups, secrets, and private keys are excluded from Git.

## Related documents

- [`project_structure.md`](project_structure.md): v5.1 project layout and feature map.
- `MediaVault_Pro_v5_1_Developer_Documentation.docx`: Detailed developer architecture and React migration notes (upload unchanged).

**Version note:** The accompanying `notes 1.md` includes later **v5.2** ideas such as a sixth Novels category and split HTML modal files. Those are intentionally not documented as released v5.1 functionality here.
