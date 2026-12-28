# MediaVault Pro v6.0

A self-hosted, multi-user media tracker for **Anime, Manga & Manhwa, Light & Web Novels, Movies, and TV Shows (including K-Dramas)**.

v6.0 transitions the backend to Flask and focuses on account security, encrypted local storage, reliable OAuth, a more usable dashboard, and a static-shell PWA service worker. The project retains the earlier library, catalog, sync, notification, backup and tracking workflows.

> **Release note:** This README consolidates the supplied v6.0 upgrade plan and later README notes. The actual source code and test results were not provided for verification. Check your deployed implementation before treating security claims as tested guarantees.

## Quick start

### 1. Install requirements

Use Python 3 and a virtual environment if possible:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On Linux, activate with `source .venv/bin/activate` instead.

### 2. Configure secrets

```powershell
Copy-Item .env.example .env
```

Edit `.env` according to `config.py`. The notes also mention `.env.example.txt`; use whichever template actually exists in your release. Never commit `.env` or `.mediavault.key`.

**Master key:** The documented design stores a Fernet key in `.mediavault.key` or `MEDIAVAULT_MASTER_KEY`. Keep a secure, separate backup of the key. If encrypted data already exists and the key is missing, do not generate a new key and overwrite the old configuration: encrypted tokens and backups may become unreadable.

### 3. Start the server

```powershell
python app.py
```

For LAN access:

```powershell
python app.py --lan
```

For Tailscale Serve, use the launch mode supported by your installed `app.py` and Tailscale configuration (the upgrade notes describe `--lan --tailscale`). Follow the URL printed by the server.

### 4. Create the first administrator

On a **fresh database with no users**, the v6.0 design displays a **First-Time Administrator Setup** form. Create your own username and strong password; there should be no built-in `admin/admin123` account.

Existing v5.x accounts are intended to remain available. Successful login can migrate their password hashes from PBKDF2 to Argon2id.

**Password minimum needs verification:** The initial upgrade plan says **10 characters**; the newer supplied README says **9 characters**. Follow the effective policy in your running backend and keep frontend validation consistent.

## Project layout

See [`project_structure.md`](project_structure.md). Key files include `app.py`, `config.py`, `db_security.py`, `db.py`, `oauth_sync.py`, `network.py`, `sw.js`, `requirements.txt`, `index.html`, the `static/` frontend modules, and `tests/test_mediavault.py`.

## What's new in v6.0

### Flask and modular backend

- Flask application factory (`create_app()`) and Blueprints replace manual `BaseHTTPRequestHandler` route dispatch.
- `DualProtocolWSGIServer` preserves the documented local/LAN/Tailscale workflow.
- Explicit dependency installation replaces runtime package installation.

### Stronger authentication and sessions

- Argon2id password hashing with legacy PBKDF2 verification and rehash on login.
- First-run admin setup instead of predictable default credentials.
- `HttpOnly`, `SameSite=Lax` session cookies, with `Secure` on HTTPS.
- SQLite-backed sessions, idle/absolute expiry, logout-all and password-change revocation.
- CSRF token plus origin validation for state-changing requests.
- Temporary account/IP login throttling and manual admin lock controls.

### OAuth and encrypted storage

- Expiring, single-use OAuth states stored in SQLite, without global fallback user selection.
- Provider-specific authorization handling for AniList, MAL, Simkl and Trakt.
- Fernet encryption for personal OAuth tokens, server app secrets and encrypted database backups.
- External master-key storage, recovery and MultiFernet rotation support.

### Five-category dashboard

- Anime, Manga & Manhwa, Novels, Movies and TV Shows.
- K-Dramas move under **TV Shows**, with **K-Drama** retained as a genre.
- Dedicated full-width search row.
- Separate scrollable rows for status tabs and smart filter pills.

### Frontend and PWA

- A versioned service worker (`sw.js`) caches static shell assets but must not cache private API data.
- Safer handling of dynamic URLs and catalog content.
- Support for local Tailwind builds and pinned frontend vendor libraries.

## Master-key backup and recovery

The supplied README documents these helper commands. **Confirm the functions exist in your installed `config.py` before using them.** Store backups securely, outside the public web root.

```powershell
python -c "import config; print(config.export_master_key_backup('backups/master_key.backup'))"
python -c "import config; config.restore_master_key_from_backup('backups/master_key.backup')"
```

For rotation, the notes describe a new `MEDIAVAULT_MASTER_KEY`, previous keys in `MEDIAVAULT_PREVIOUS_KEYS`, and:

```powershell
python -c "import db_security; print('Rotated rows:', db_security.rotate_all_encrypted_db_secrets())"
```

**Do not discard old keys** while historical `.db.enc` backups still require them. Test recovery on an isolated copy before rotating production secrets.

## Local CSS and vendor assets

The supplied build example for Windows is:

```powershell
.\tailwindcss-windows-x64.exe -i .\static\tailwind-input.css -o .\static\tailwind-built.css --minify
```

The notes mention local `static/vendor/` copies of SheetJS, Lucide and QRCode.js. Verify each asset's actual version, license and source before redistributing it. A service worker and manifest alone do not guarantee full offline data synchronization.

## Database migration

The intended startup migration:

1. Creates a pre-upgrade encrypted snapshot before schema changes.
2. Migrates `kdrama` records to `tv` while retaining a K-Drama genre label.
3. Encrypts existing plaintext OAuth tokens and app secrets.
4. Enables SQLite foreign-key enforcement and adds indexes.
5. Runs foreign-key/integrity checks and preserves existing users and media.

**Back up the database and master key first.** Verify the migration using a copy before deploying it against your only vault.

## Run tests

Run against isolated temporary databases, not your personal vault:

```powershell
pytest tests/test_mediavault.py -v
```

Or, if the suite supports `unittest` discovery:

```powershell
python -m unittest discover -s tests -v
```

Important checks: first-run setup, legacy password upgrade, session revocation, CSRF, multi-user isolation, single-use OAuth state, K-Drama migration, encrypted backup/restore, and no API caching by the service worker.

## Troubleshooting

- **First-run setup missing:** Confirm the database truly has zero users; setup should not reappear after an account exists.
- **Old account cannot sign in:** Check the legacy PBKDF2 verification/migration path and password policy without deleting the database.
- **Session survives password change:** Verify persistent SQLite session rows are revoked, not merely removed from an in-memory cache.
- **OAuth callback rejected:** Check the exact state, provider, user binding, expiry and redirect URI. Unknown states must fail closed.
- **Encrypted tokens cannot decrypt:** Restore the correct master key; do not replace it with a newly generated key.
- **K-Drama titles missing:** Look in TV Shows and filter by the K-Drama genre.
- **Offline app behaves unexpectedly:** Check the service-worker scope and confirm private `/api/` responses are never cached.
- **Modal or toolbar issues:** Verify both HTML partials load and the frontend files match the v6.0 release.

## Security and deployment notes

- Keep `mediavault.db`, WAL/SHM files, `.env`, `.mediavault.key`, logs, backups and private certificates out of Git.
- Restrict filesystem permissions and protect backup/key storage.
- Review cookie security, CSRF, XSS sanitization and multi-user authorization in tests before exposing the app to others.
- The custom Windows/LAN server is not automatically equivalent to a hardened Linux production deployment.

## Documentation

- [`project_structure.md`](project_structure.md): v6.0 architecture and file responsibilities.
- [`MediaVault_Pro_v6_0_Developer_Documentation.md`](MediaVault_Pro_v6_0_Developer_Documentation.md): Technical migration and verification reference.
