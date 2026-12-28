# MediaVault Pro v6.1: Project Structure

MediaVault Pro v6.1 builds on the Flask-based v6.0 release with safer database migrations, tighter OAuth session binding, stronger deployment configuration, local-only frontend assets, and an additional defense-in-depth hardening pass.

> **Scope:** Compiled from the supplied v6.1 change notes and architecture guide. These documents describe changes across multiple batches, including planned final regression tests. The actual application source and test results were not supplied for independent verification.

## Project tree

```text
MediaVault_V6.1/
├── app.py                       # Flask factory, Blueprints, CSRF, CSP, routes
├── wsgi.py                      # Optional Gunicorn WSGI entry point
├── config.py                    # Runtime config, data paths, key lifecycle
├── db_security.py               # Passwords, sessions, OAuth state, backups
├── db_migrations.py             # Schema migration and FK rebuilds (new split)
├── db.py                        # Vault CRUD, catalog, imports, history, undo
├── oauth_sync.py                # Provider OAuth and sync, strict callback checks
├── network.py                   # Windows/LAN/Tailscale WSGI transport
├── index.html                   # Five-category shell, first-run setup
├── sw.js                        # Scoped static-shell service worker
├── requirements.txt            # Pinned Python dependencies
├── .env.example                 # Configuration template
├── .gitignore                   # Exclude secrets, runtime data and backups
├── package.json                # Optional local Tailwind build tooling
├── tailwind.config.js          # Optional Tailwind build configuration
├── tests/
│   └── test_mediavault.py       # Regression/security test suite
└── static/
    ├── styles.css               # Dark/light themes and modal visibility
    ├── tailwind-built.css       # Locally compiled utility CSS
    ├── app-core.js              # Cookie/CSRF client, UI, delegated events
    ├── app-sync.js              # OAuth, sync and catalog UI
    ├── app-notifications.js     # Activity and reminders, delegated actions
    ├── modals-account.html      # Account, OAuth, network and backup modals
    ├── modals-vault.html        # Media, calendar, stats and catalog modals
    └── vendor/
        ├── lucide.min.js
        ├── xlsx.full.min.js
        └── qrcode.min.js
```

Some build files are mentioned as proposed deliverables rather than verified repository contents. Runtime files such as `mediavault.db`, `-wal`, `-shm`, `.mediavault.key`, `.setup_token`, `.env`, `backups/` and `logs/` must not be committed.

## Key v6.1 changes

### Database, configuration and backup safety

- Extracted migration and foreign-key rebuild logic into `db_migrations.py`, keeping `db.py` focused on vault operations.
- Fail-closed master-key inspection: unreadable/locked encrypted databases must not trigger generation of a replacement key.
- Pre-migration encrypted backup is mandatory and verified before schema modifications; migration aborts on failure.
- Foreign-key checks validate `ON DELETE CASCADE` and preserve legacy/custom columns during table rebuilds.
- Database connections are closed in `finally` blocks, including on exceptions.
- Runtime paths can resolve under `MEDIAVAULT_DATA_DIR`, with explicit overrides respected.
- Configuration is intended to be app-context-aware rather than shared mutable globals.
- Restrictive file/directory permissions are applied to SQLite, WAL/SHM, keys, backups, logs and temporary decrypted verification files.
- Backup-key rotation is intended to re-encrypt and verify historical `.db.enc` archives.

### Sessions, first-run setup and account protection

- Default session limits described in the v6.1 notes: **30-minute idle** and **7-day absolute** expiration.
- First-admin creation requires a local, single-use `.setup_token` rather than only checking that the user table is empty.
- Sensitive actions use step-up password reauthentication with a **five-minute** window; password change explicitly requires the current password.
- Per-account throttling remains strict (noted as **5 attempts**) while the shared-IP threshold is higher (**25 attempts**) to reduce accidental household-wide lockouts.
- Sensitive network information and physical database paths are removed from ordinary status responses or restricted to administrators.

### OAuth, proxy and browser security

- OAuth callbacks require an active session whose user ID exactly matches the user bound to the consumed single-use OAuth state.
- OAuth initiation validates the user and base URL; Host and reverse-proxy headers are validated against configured trust settings.
- Optional `wsgi.py` supports a future Gunicorn deployment while retaining the Windows launcher.
- CSP is tightened to `script-src 'self'`; inline event handlers must be removed throughout HTML and dynamically rendered JS, not just `index.html`.
- OAuth popup completion moves to an external `/oauth-popup.js` endpoint.
- URL sanitization and same-origin checks are applied to external links and popup messages.
- QR codes use a local library rather than an external QR-generation service.
- Service-worker cache cleanup is scoped to `mediavault-shell-` cache names only.

### Frontend and usability

- Uses local compiled Tailwind CSS and pinned local vendor scripts rather than development CDN fallbacks.
- Retains five media categories, full-width search, and independent status/filter rows from v6.0.
- Declarative `data-action` event delegation replaces inline `onclick`, `onsubmit` and related attributes.
- Modal close buttons and backdrop clicks are intended to work consistently; `.hidden` visibility and light-theme contrast receive fixes.

## Module responsibilities

| Module | Responsibility |
|---|---|
| `config.py` | Data-dir paths, current-app config, encryption key checks, permissions, proxy settings |
| `db_security.py` | First-run token, reauthentication, sessions, throttling, encryption and backups |
| `db_migrations.py` | Pre-migration backups, foreign-key rebuilds and integrity checks |
| `db.py` | Media CRUD, imports, snapshots, notifications, catalog and compatibility exports |
| `app.py` | Flask routes, step-up checks, CSRF/CSP, host validation and admin permissions |
| `oauth_sync.py` | OAuth state/session validation, provider requests and sync |
| `wsgi.py` | Optional production WSGI application entry point |
| `network.py` | Local/LAN/Tailscale server transport |
| `sw.js` | Versioned static-shell cache with scoped cleanup |
| `static/app-core.js` | Main UI, local QR generation, sanitization and delegated events |
| `static/app-sync.js` | Provider OAuth, catalog and sync UI |
| `static/app-notifications.js` | Reminders, notifications and delegated card actions |
| `static/styles.css` | Dark/light themes, contrast and modal display rules |

## Verification checklist

- [ ] Fresh admin setup requires a valid single-use setup token.
- [ ] Password changes and destructive admin operations enforce reauthentication.
- [ ] Sessions expire at configured idle/absolute limits.
- [ ] Existing encrypted databases never silently receive a replacement master key.
- [ ] Backup failure aborts migration; foreign-key checks pass.
- [ ] OAuth callbacks reject missing, mismatched or expired sessions.
- [ ] Untrusted Host and proxy headers cannot change OAuth redirect origins.
- [ ] No inline event handlers remain under strict CSP; all modal actions work.
- [ ] No QR request reaches an external QR service.
- [ ] Service-worker cleanup leaves unrelated caches untouched.
- [ ] Light theme and modal close/backdrop behavior work on desktop/mobile.
- [ ] Automated tests run on an isolated database and results are recorded.

See [`DOCS_ARCHITECTURE.md`](DOCS_ARCHITECTURE.md) for the technical walkthrough and [`CHANGELOG.md`](CHANGELOG.md) for release notes. The existing `README.md` remains the primary setup guide.
