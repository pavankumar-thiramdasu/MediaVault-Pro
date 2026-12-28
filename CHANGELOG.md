# MediaVault Pro Changelog

## v6.1: Security, reliability and UI hardening

This release follows v6.0's Flask, Argon2id, cookie-session, encrypted-storage and five-category migration. The supplied change notes cover several implementation batches and a final test plan; confirm the shipped files and test results before labeling every item verified.

### Configuration and database

- Split schema migrations from `db.py` into `db_migrations.py`.
- Fail-closed encrypted-database inspection to avoid accidental key replacement.
- Mandatory verified encrypted backup before schema migrations; abort on failure.
- Stronger `ON DELETE CASCADE` foreign-key validation and preservation of legacy columns.
- SQLite connection cleanup on exceptions.
- `MEDIAVAULT_DATA_DIR`-aware runtime paths and app-context configuration isolation.
- Restrictive permissions for databases, WAL/SHM, backups, logs, keys and temporary files.
- Encrypted archive re-encryption/verification during key rotation.

### Authentication and authorization

- Session defaults changed to 30-minute idle and 7-day absolute expiry.
- One-time first-admin setup token stored outside the database and consumed on setup.
- Step-up password reauthentication for password changes and sensitive administrative operations.
- Separate account/IP throttling thresholds (5 per account, 25 per shared IP in the notes).
- Restricted network information and removed physical database paths from public responses.

### OAuth and web security

- Strict active-session binding for OAuth callbacks and validated OAuth base URLs.
- Trusted proxy and Host allowlist configuration; optional `wsgi.py` for Gunicorn.
- Tighter `script-src 'self'` CSP, external OAuth popup script, and declarative frontend event handling.
- Same-origin `postMessage` checks and safe external URL handling.
- Local-only QR generation, local CSS/vendor assets and removal of duplicate frontend scripts.
- Scoped service-worker cache deletion using the `mediavault-shell-` prefix.

### UI fixes

- Modal close buttons and backdrop clicks use delegated handlers.
- Improved light-theme contrast and consistent hidden-modal styling.
- Retained five-category navigation, full-width search and separate scrollable status/filter rows.

### Testing

- Expanded regression coverage described for first-run setup, step-up reauth, migrations, OAuth session binding, backup failure, multi-user isolation, proxy validation and CSP.
- **Verification status:** No executed test report or application source was attached to this documentation request; tests are not claimed as passing here.

## v6.0: Flask and encrypted-storage migration

- Flask application factory/Blueprint routing.
- Argon2id and legacy PBKDF2 migration, first-run admin setup.
- HttpOnly cookie sessions, CSRF checks, persistent OAuth state.
- Fernet-encrypted secrets/backups and key rotation support.
- K-Dramas merged into TV Shows as a genre, five-category interface.
- Static-shell service worker and local vendor asset support.

## v5.3: Advanced library tracking

- Seasonal sorting/grouping, configurable progress units, rewatch tracking.
- Sync Lock/Local Only, provenance, dry-run previews, rollback snapshots.
- Import conflict resolution, bulk edit, archive/trash and stalled reminders.

## v5.2 and earlier

- Six-category library (before v6.0 K-Drama merge), Light/Web Novels, superhero catalog.
- Backend provider pushes, API retries, franchise grouping and modular HTML partials.
- Centralized OAuth for AniList, MAL, Simkl and Trakt, local catalog and per-user notifications.
