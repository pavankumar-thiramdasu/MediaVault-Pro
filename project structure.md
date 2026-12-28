# MediaVault Pro: Project Structure

MediaVault Pro is organized into separate backend, networking, synchronization, and frontend modules to make maintenance and upgrades easier.

## What's upgraded

### 1. One-click OAuth for every user

The server administrator configures shared OAuth application credentials once, through the admin interface or supported environment variables. Individual users then select **1-Click Connect** for **AniList**, **MyAnimeList (MAL)**, **Simkl**, or **Trakt**, and authorize access through the provider's official site.

The OAuth callback handles authorization and stores each user's personal access token and refresh token (when issued) in their own `user_settings` records. Users do not need to generate or paste personal API tokens.

The implementation includes PKCE support for applicable providers and flows, including MAL.

### 2. Expanded media library

The library supports five categories:

- **Anime**
- **Manga & Manhwa**
- **Movies**
- **TV Shows**
- **Korean Dramas (K-Dramas)**

The expanded interface includes dedicated tabs and status workflows. Pull, Push, and Auto-Fetch integrations are designed to work with supported content from **AniList**, **MAL**, **Simkl**, and **Trakt**. Availability of specific operations and metadata depends on the provider and content type.

### 3. Backward-compatible database upgrade

The upgrade is intended to preserve existing data and features in `mediavault.db`, including:

- Existing user accounts and PBKDF2 password hashes
- Account lockouts and sessions
- Selective item sharing (`is_shared` and `share_list`)
- Tailscale Serve and LAN HTTPS configurations
- Excel and JSON backup/export workflows

Database schema changes are designed to migrate existing records rather than replace them. **Back up `mediavault.db` before upgrading**, and verify compatibility with your installed version.

## Directory layout

```text
MediaVault_Pro/
├── db.py
├── network.py
├── oauth_sync.py
├── app.py
├── index.html
└── static/
    ├── styles.css
    ├── app-core.js
    └── app-sync.js
```

## Module responsibilities

| File | Purpose |
|---|---|
| `db.py` | SQLite WAL, schema migration, authentication, account locking, and sharing |
| `network.py` | LAN/Tailscale IP handling, SSL certificates, firewall integration, and dual-protocol server support |
| `oauth_sync.py` | OAuth 2.0 authorization and provider Pull, Push, and metadata search |
| `app.py` | HTTP request handling, API routes, and server entry point |
| `index.html` | Main interface markup and dialogs |
| `static/styles.css` | Light/dark themes and custom styles |
| `static/app-core.js` | Core UI, multi-user features, sharing, statistics, and Excel/JSON workflows |
| `static/app-sync.js` | OAuth connection controls, provider synchronization, and metadata Auto-Fetch |

## Why the frontend is split

The `static/` directory separates styling and JavaScript behavior from `index.html`:

- `styles.css` contains presentation and theme rules.
- `app-core.js` handles general application behavior.
- `app-sync.js` handles external account connections and sync features.

This keeps the HTML file smaller and makes individual components easier to maintain.

## Related documentation

See [`MEDIAVAULT_UPGRADE_GUIDE.md`](MEDIAVAULT_UPGRADE_GUIDE.md) for startup instructions, admin OAuth setup, synchronization behavior, and troubleshooting.

> **Implementation note:** This document describes the intended upgraded structure and compatibility based on project notes. It is not a source-code audit or a guarantee that every existing deployment has been tested.
