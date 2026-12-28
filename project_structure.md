# MediaVault Pro v6.0: Project Structure

**Edition:** Flask migration, hardened authentication, encrypted storage, and five-category UI.

> This structure is based on the supplied v6.0 upgrade notes and README. It is not a source-code verification. Some notes are implementation plans, and the README describes later refinements; check your actual release files before publishing claims of completed security work.

## Directory layout

```text
MediaVault_V6.0/
├── app.py                       # Flask application factory, blueprints, server entry
├── config.py                    # Environment settings, master-key and crypto helpers
├── db_security.py               # Auth, Argon2id migration, sessions, CSRF, OAuth state
├── db.py                        # SQLite WAL, schema migration, media and backup layer
├── oauth_sync.py                # Provider OAuth, sync and metadata integration
├── network.py                   # WSGI LAN/Tailscale HTTP/HTTPS transport
├── index.html                   # Five-category shell and responsive toolbar
├── sw.js                        # Versioned static-app-shell service worker
├── requirements.txt            # Python dependencies
├── .env.example                 # Example configuration; no real credentials
├── .gitignore                   # Runtime/secret file exclusions
├── tests/
│   └── test_mediavault.py       # Automated regression/security tests
└── static/
    ├── styles.css               # Theme and custom styling
    ├── app-core.js              # UI, cookie/CSRF API client, filters and admin
    ├── app-sync.js              # OAuth, catalog, dry-run and rollback UI
    ├── app-notifications.js     # Activity and reminder interfaces
    ├── modals-account.html      # Account, first-run setup, OAuth, network
    ├── modals-vault.html        # Media, calendar, stats, catalog and backup
    ├── tailwind-input.css       # Optional local Tailwind source
    ├── tailwind-built.css       # Optional compiled Tailwind stylesheet
    └── vendor/                 # Optional pinned local JS libraries
```

**Runtime-only:** `mediavault.db` (and WAL/SHM files), `.env`, `.mediavault.key`, `backups/`, `logs/`, private certificates and generated archives should not be committed. The supplied notes mention both `.env.example` and `.env.example.txt`; standardize on the filename actually used by your configuration loader.

## Major changes from v5.3

### Flask application architecture

- `app.py` uses a `create_app()` application factory and route Blueprints (authentication, vault, sync, admin and core).
- `network.py` bridges Flask's WSGI application to the existing local/LAN/Tailscale launch modes via `DualProtocolWSGIServer`.
- The upgrade notes retain the `python app.py`, `python app.py --lan`, and Tailscale launch workflows.
- Python dependencies are installed explicitly from `requirements.txt`, rather than at server startup.

### Five categories, with K-Dramas under TV

| Category | Internal key |
|---|---|
| Anime | `anime` |
| Manga & Manhwa | `manga` |
| Light & Web Novels | `novel` |
| Movies | `movie` |
| TV Shows (including K-Dramas) | `tv` |

Existing `kdrama` items are intended to migrate to `tv` while retaining **K-Drama** as a genre. K-Drama remains filterable without a separate sidebar tab.

### Authentication and account security

- First-run administrator creation via `/api/auth/setup` replaces predictable default credentials.
- New passwords use Argon2id; existing PBKDF2 hashes are intended to upgrade after successful login.
- Authentication moves from JavaScript-accessible localStorage tokens to server-managed `mv_session` cookies (`HttpOnly`, `SameSite=Lax`, and `Secure` on HTTPS).
- SQLite sessions are authoritative, with idle/absolute expiration, logout-all and password-change revocation.
- State-changing requests use per-session CSRF tokens and origin checks; frontend code validates external URLs and untrusted content.
- Login throttling uses temporary cooldowns instead of permanent automatic lockouts.

**Password-policy discrepancy:** Early v6.0 notes specify **10–128 characters**; the supplied newer README specifies **9–128 characters**. Confirm the value in `config.py`, the backend validators, and the frontend before publishing one definitive minimum.

### OAuth and encrypted data

- Pending OAuth handshakes move to single-use, expiring SQLite `oauth_states` records, bound to user/provider/redirect URI.
- Provider-specific flows are documented: Simkl/Trakt S256 PKCE, MAL plain challenge, and AniList authorization code with state. Verify these against your provider registrations.
- Tokens and app secrets are intended to be encrypted at rest with Fernet/MultiFernet, with master keys stored outside SQLite.
- Encrypted `.db.enc` backups and key rotation/recovery are described in the README. **Keep historical keys needed to decrypt old backups.**
- Foreign-key checks, indexes, WAL and short write transactions improve database integrity and concurrency.

### PWA, frontend and UI

- `/sw.js` caches versioned static shell assets but must bypass `/api/`, authentication and private data.
- Search has a dedicated full-width row; action controls are separated from search.
- Status tabs and smart filter pills have their own independent horizontally scrollable rows.
- Five-category edit/stats screens replace six-category layouts.
- Pinned/local vendor assets and locally compiled Tailwind CSS are supported by the described build process.

## File responsibilities

| File | Role |
|---|---|
| `config.py` | Central configuration, master-key loading/rotation, encryption helpers |
| `db_security.py` | Password verification/migration, sessions, CSRF, OAuth state, throttling |
| `db.py` | Database schema, K-Drama migration, user/media CRUD, encrypted secrets and backups |
| `oauth_sync.py` | Strict OAuth callback validation, provider sync, five-category mapping |
| `app.py` | Flask routes, auth cookies, CSRF checks, security headers and API responses |
| `network.py` | WSGI transport and local/LAN/Tailscale hosting |
| `sw.js` | Static app-shell caching only |
| `index.html` | First-run setup, toolbar and category navigation |
| `static/app-core.js` | Cookie-authenticated API calls, UI state, filters and account controls |
| `static/app-sync.js` | OAuth popups, catalog rendering, sync previews and rollback |
| `static/app-notifications.js` | Notifications, reminders and safe external links |
| `static/modals-account.html` | Password, sessions, sharing, OAuth and backup controls |
| `static/modals-vault.html` | Media editing, stats, catalog and import dialogs |
| `tests/test_mediavault.py` | Authentication, migration, isolation, OAuth, CSRF and backup tests |

## Verification checklist

- [ ] Back up the existing database and master key before migration.
- [ ] Verify first-run setup is only available when no users exist.
- [ ] Test legacy PBKDF2 login and Argon2id rehash.
- [ ] Test session revocation after password change and logout-all.
- [ ] Verify CSRF rejection and OAuth state single-use behavior.
- [ ] Confirm encrypted token migration and backup recovery with the correct key.
- [ ] Check K-Drama migration preserves every title and its genre.
- [ ] Verify five-category UI, full-width search and independent filter rows.
- [ ] Check the service worker never caches private API responses.
- [ ] Run automated tests on an isolated test database.

See [`README.md`](README.md) for setup and [`MediaVault_Pro_v6_0_Developer_Documentation.md`](MediaVault_Pro_v6_0_Developer_Documentation.md) for the upgrade architecture and security notes.
