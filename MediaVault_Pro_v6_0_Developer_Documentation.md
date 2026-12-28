# MediaVault Pro v6.0: Developer Documentation

**Scope:** Architecture, migration from v5.3, security design, data protection, frontend changes, and verification plan.

This document consolidates the supplied v6.0 upgrade notes (`new 1.md`), folder structure and README. It is not a record of executed tests or a source-code audit. Claims about protections should be verified against the actual v6.0 implementation before production deployment.

## 1. Architecture overview

| Layer | v6.0 design |
|---|---|
| Web application | Flask `create_app()` with auth, vault, sync, admin and core Blueprints |
| Transport | `DualProtocolWSGIServer` for documented local/LAN/Tailscale modes |
| Data | SQLite WAL, foreign keys, indexes, short write transactions |
| Security services | `db_security.py` for password migration, sessions, CSRF, OAuth state and throttling |
| Configuration | `config.py`, environment variables and external Fernet master key |
| Integrations | AniList, MyAnimeList, Simkl, Trakt and metadata sources via `oauth_sync.py` |
| Frontend | `index.html`, two HTML modal partials, three JS modules, custom CSS |
| PWA | Versioned `sw.js` static-shell cache, app icon and manifest |
| Tests | `tests/test_mediavault.py` against isolated temporary databases |

## 2. Flask migration

The older `BaseHTTPRequestHandler` route dispatcher is replaced by Flask's application factory and Blueprints. Existing API URLs and JSON contracts are intended to remain stable for the vanilla-JavaScript frontend. `network.py` bridges WSGI requests to the local/dual-protocol transport.

For future Linux production deployment, a separate Gunicorn/reverse-proxy setup may be appropriate; the custom local server should not automatically be described as production hardened.

## 3. Authentication changes

### Passwords and first-run setup

- New accounts use Argon2id via `argon2-cffi`.
- Existing PBKDF2-HMAC-SHA256 hashes are verified and intended to be upgraded on successful login.
- A fresh installation uses `/api/auth/setup` to create the first administrator; the predictable default account is removed.
- Legacy accounts and their media should be preserved through migration.

**Resolve before release:** The early upgrade notes specify a **10–128** character password policy, while the newer README specifies **9–128**. Align `config.py`, API validation, frontend fields and tests with the chosen value.

### Cookies and sessions

- The server sets an `mv_session` cookie with `HttpOnly` and `SameSite=Lax`, and `Secure` for HTTPS requests.
- Session validity is checked against SQLite, with documented 7-day idle and 30-day absolute expiry limits.
- Login rotates sessions; logout-all and password changes revoke persisted sessions.
- JavaScript should not read or store authentication tokens in `localStorage` or URL query parameters.

### CSRF, XSS and throttling

- State-changing API calls validate `X-CSRF-Token`, `X-Requested-With`, and origin/referer where applicable.
- Dynamic HTML and external URLs require safe rendering/validation, including rejecting `javascript:` and `data:` link schemes where inappropriate.
- Account/IP throttling should use temporary cooldowns rather than permanent automated account lockout.

## 4. OAuth state and provider flows

Pending authorization requests are persisted in SQLite `oauth_states`, bound to state, user, provider, redirect URI, verifier, expiry and single-use status. Unknown, expired or reused state must fail without falling back to a global last-user value.

The supplied design describes:

- **Simkl and Trakt:** S256 PKCE.
- **MAL:** Provider-specific plain PKCE challenge and cryptographic verifier.
- **AniList:** Authorization-code flow with state and server-side client secret.

Verify current provider requirements and callback configuration before deployment. Do not log authorization codes, verifiers, access tokens or refresh tokens.

## 5. Encryption and backup design

- OAuth tokens and app client secrets are intended to be encrypted with Fernet (`enc:v1:` storage marker).
- A master key is stored outside SQLite in `.mediavault.key` or supplied through `MEDIAVAULT_MASTER_KEY`.
- MultiFernet supports key rotation; old keys may remain necessary to read historical encrypted `.db.enc` archives.
- The documented fail-safe behavior refuses to silently create a replacement key when encrypted data exists but the correct key is missing.
- Encrypted backup/restore must be tested separately from the live database.

### Operational precautions

1. Back up the SQLite database and encryption key separately before upgrading.
2. Do not commit `.env`, keys, database files, WAL files, backups or logs.
3. Test recovery using a copy and verify integrity before restoring live data.
4. Do not discard previous encryption keys until historical archives have been re-encrypted or retired.

## 6. SQLite migration

The v6.0 notes describe a pre-migration encrypted snapshot, `PRAGMA foreign_keys=ON`, performance indexes, and foreign-key/integrity checks. Existing user-scoped tables may require rebuilds to add constraints without losing rows.

### Category migration

The separate `kdrama` category is merged into `tv`, preserving **K-Drama** in genres. The five sidebar categories become Anime, Manga, Novels, Movies and TV Shows.

### Existing feature preservation

The design retains personal libraries, selective sharing, multi-provider sync, catalog cache, release reminders, activity notifications, undo snapshots, import previews, archive/trash and other v5.3 tracking features.

## 7. Frontend and PWA

- The search input receives its own full-width toolbar row.
- Status tabs and smart filter pills occupy separate scrollable rows.
- The first-run setup form appears when `/api/status` reports `setup_required`.
- Frontend API calls use cookie credentials and CSRF headers rather than localStorage session tokens.
- `sw.js` caches versioned static app-shell resources, never private API responses or non-GET requests.
- The notes describe optional locally compiled Tailwind and pinned vendor libraries.

A service worker can help the static interface load offline; it does **not** automatically make provider synchronization or uncached personal data available offline.

## 8. Project files

See [`project_structure.md`](project_structure.md) for the full tree. New or materially changed files include `config.py`, `db_security.py`, `requirements.txt`, `.env.example`, `.gitignore`, `sw.js`, `tests/test_mediavault.py`, and updated backend/frontend modules.

## 9. Verification matrix

| Test area | Expected behavior |
|---|---|
| First-run admin | Setup allowed only before the first user exists |
| Password migration | Legacy PBKDF2 login succeeds and hash upgrades |
| Session revocation | Password change/logout-all invalidates SQLite sessions |
| CSRF | Missing/invalid token rejects state-changing requests |
| Isolation | Users cannot read another user's vault, tokens or notifications |
| OAuth state | Wrong, expired or reused state is rejected |
| Encrypted secrets | Stored values are encrypted; missing key fails safely |
| Database migration | User/media counts preserved; K-Drama genre retained |
| Backup/restore | Encrypted archive decrypts and passes integrity checks |
| Service worker | Static shell cached; private API never cached |
| UI | Five categories, full-width search and separate filter rows |

The supplied files do not include executed test output. Run the actual test suite and record results before describing v6.0 as fully verified.

## 10. Documentation links

- [`README.md`](README.md): Installation, setup, key recovery and troubleshooting.
- [`project_structure.md`](project_structure.md): Modules and v6.0 feature map.

## Open release decisions

- **Password minimum:** 9 vs 10 characters in the supplied notes.
- **Environment template:** `.env.example` vs `.env.example.txt`.
- **Security claims:** Confirm cookie flags, CSRF middleware, state validation, encryption migration and recovery against source and tests.
- **Deployment:** Document the Windows/local WSGI workflow separately from any future Linux production stack.
