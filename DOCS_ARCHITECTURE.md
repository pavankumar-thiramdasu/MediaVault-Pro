# MediaVault Pro v6.1: Developer & Security Architecture

This guide traces the v6.1 design from a browser action through Flask authorization to SQLite, and explains the hardening changes relative to v6.0.

> **Evidence boundary:** This is compiled from the supplied architecture and change notes. No live code audit or test run was performed for this documentation update. Validate exact function names and behavior against your repository.

## 1. Request lifecycle

When a signed-in user increments progress:

1. **Browser:** `static/app-core.js` updates the card optimistically and debounces saving.
2. **API client:** `apiFetch()` sends a same-origin request with the `mv_session` HttpOnly cookie, `X-Requested-With: MediaVault`, and the session's `X-CSRF-Token` on state-changing operations.
3. **Flask:** `app.py` validates the session, idle/absolute expiry, origin and CSRF token before routing.
4. **Data layer:** `db.py` saves the item in a short SQLite WAL transaction, retaining manual-field provenance and respecting the user's vault scope.
5. **UI:** The response updates the card and may expose an Undo action backed by an undo snapshot.

The architecture notes describe a roughly **350 ms** progress-save debounce and a short-lived Undo toast. Verify timing constants in the frontend.

## 2. Security layers

### Passwords and sessions

- Argon2id for new passwords, with legacy PBKDF2 verification and rehash on successful login.
- SQLite-backed sessions, HttpOnly cookies and CSRF headers rather than localStorage authentication tokens.
- v6.1 default expiry: **30 minutes idle**, **7 days absolute**.
- Password changes revoke sessions and require the current password.
- A five-minute step-up reauthentication window covers sensitive admin operations, with explicit password verification for password changes.

### First-run administrator

The first-admin setup flow requires a random, one-time `.setup_token` held in a restricted local file. The token is provided through the local terminal/setup form and consumed after the first admin is created. Checking only `users == 0` is not sufficient when LAN access is enabled.

### OAuth account linking

- `oauth_states` stores user/provider/redirect URI/verifier and expiry.
- State is consumed atomically and may not be reused.
- The callback must have an authenticated session **matching the state-bound user** before code exchange.
- Provider-specific OAuth/PKCE settings remain subject to each provider's current requirements.
- Untrusted Host or proxy headers must not control callback URLs.

### Encryption and backups

- Fernet/MultiFernet protects stored OAuth secrets and encrypted backups.
- Master keys live outside SQLite; missing keys must not be silently replaced.
- Database read/lock/corruption errors during encrypted-value inspection fail closed.
- A verified encrypted snapshot is required before migration; failure aborts changes.
- Rotation must preserve access to historical encrypted backup archives.

### Browser and network protections

- CSP aims for `script-src 'self'` without `unsafe-inline`.
- Inline handlers are replaced with `data-action` attributes and delegated listeners across the shell, modals and dynamic cards.
- OAuth popup completion uses an external script.
- External URLs and popup messages are validated before use.
- QR generation uses a local library; private LAN/Tailscale addresses are not sent to an external QR service.
- `sw.js` deletes only obsolete caches with the `mediavault-shell-` prefix and never caches private API responses.

## 3. Database migration and configuration

`db_migrations.py` contains schema definitions and foreign-key rebuild logic; `db.py` handles media CRUD, catalog, import/export and undo operations. A migration should:

1. Determine whether schema changes are needed.
2. Create and verify an encrypted backup before touching existing tables.
3. Preserve custom/legacy columns when rebuilding tables.
4. Verify foreign keys reference the correct user and use `ON DELETE CASCADE` where intended.
5. Run integrity/foreign-key checks and close all connections on errors.

Runtime paths should honor `MEDIAVAULT_DATA_DIR` and explicit overrides. App-specific settings belong in Flask application context, not mutable module globals shared between tests or workers.

## 4. Module map

| File | Focus |
|---|---|
| `config.py` | Environment settings, key lifecycle, data paths, filesystem permissions |
| `db_security.py` | Users, sessions, setup token, reauth, OAuth state, encrypted backups |
| `db_migrations.py` | Schema migration and foreign-key verification |
| `db.py` | Media, catalog, imports, undo, activity and compatibility exports |
| `app.py` | Flask routing, cookies, CSRF/CSP, proxy/Host checks, admin endpoints |
| `oauth_sync.py` | Provider OAuth, strict session matching, API sync |
| `wsgi.py` | Optional Gunicorn application entry |
| `static/app-core.js` | UI, delegated actions, sanitization and local QR rendering |
| `static/app-sync.js` | Provider sync and catalog UI |
| `static/app-notifications.js` | Reminder/activity rendering and delegated actions |
| `static/styles.css` | Theme contrast and modal visibility |

## 5. UI regression areas

- Modal backdrop and close buttons should dismiss the correct dialog without accidentally closing on content clicks.
- Light theme needs sufficient contrast for pastel text, hover states and translucent backgrounds.
- Status tabs and smart pills remain on separate scrollable rows.
- No inline handlers should remain if CSP blocks inline scripts.

## 6. Test checklist

- [ ] Setup token required, single-use and removed after admin creation.
- [ ] Step-up reauth enforced for destructive/admin operations.
- [ ] Account and shared-IP throttling behave independently.
- [ ] No filesystem path disclosure from status/network endpoints.
- [ ] Permission checks cover SQLite/WAL/SHM, backups, logs and keys.
- [ ] App config does not leak across multiple test app instances.
- [ ] OAuth callback rejects unauthenticated/mismatched sessions.
- [ ] Migration aborts on backup verification failure.
- [ ] CSP works with all modal and dynamic controls.
- [ ] QR library failure does not trigger external network requests.
- [ ] Service-worker cleanup leaves unrelated app caches untouched.
- [ ] Light mode and modal dismissal work on desktop/mobile.

See [`project_structure.md`](project_structure.md) and [`CHANGELOG.md`](CHANGELOG.md). The already-updated `README.md` remains the setup guide.
