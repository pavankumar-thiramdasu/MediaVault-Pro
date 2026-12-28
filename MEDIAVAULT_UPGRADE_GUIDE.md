# MediaVault Pro Upgrade Guide

A practical quick start, feature overview, and troubleshooting reference for the centralized OAuth and multi-library upgrade.

## Quick start

### 1. Check the project files

Your application folder should include:

```text
MediaVault/
├── app.py
├── db.py
├── network.py
├── oauth_sync.py
├── index.html
└── static/
    ├── styles.css
    ├── app-core.js
    └── app-sync.js
```

### 2. Start MediaVault

```bash
python app.py
```

For the application's LAN mode (including the documented Wi-Fi / Tailscale HTTPS setup):

```bash
python app.py --lan
```

> LAN availability and HTTPS depend on how networking and certificates are configured in your installation. Do not expose the server publicly without appropriate access controls.

### 3. Configure shared OAuth applications (admin only)

1. Sign in as an administrator.
2. Open **1-Click OAuth & Sync** in the sidebar (some versions call this **OAuth & API Hub**).
3. Find **Admin One-Time OAuth App Setup**.
4. Enter the developer **Client ID** and, where required, **Client Secret** for AniList, MyAnimeList (MAL), Simkl, and Trakt.
5. Select **Save Server OAuth App Credentials**.
6. Make sure each provider's developer application has the correct callback/redirect URL configured for your server.

Do not commit real client secrets, tokens, or `mediavault.db` to Git.

### 4. Connect a personal account (each user)

1. Open **1-Click OAuth & Sync**.
2. Select **Connect** for AniList, MAL, Simkl, or Trakt.
3. Approve access on the provider's authorization page.
4. Return to MediaVault and check the connection status.
5. Run a **Pull** to import supported library data; use **Push** to send supported local changes back to a provider.

**Important:** Connecting a provider authorizes access to *that user's account*. Shared app credentials do not mean users share personal OAuth tokens.

## What's changed

### Centralized OAuth 2.0

Previously, users had to supply their own API credentials or tokens. In the upgraded design, the admin configures provider application credentials once, and users authorize their own accounts with a Connect button.

- **Shared application credentials:** The notes refer to a `server_oauth_config` table in `mediavault.db`; another section calls it `app_settings`. Treat the actual schema in your `db.py` as authoritative.
- **Per-user tokens:** Access and refresh tokens, where issued, are associated with individual users in `user_settings`.
- **OAuth endpoints:** `/api/oauth/start` begins authorization; `/api/oauth/callback` handles the return and token exchange.
- **State and PKCE:** The flow is designed to track OAuth state and PKCE verifiers where required.
- **AniList:** The notes describe authorization-code and implicit-grant support. Use the flow supported by your current provider configuration and implementation.
- **MAL default Client ID:** The notes mention a `DEFAULT_MAL_CLIENT_ID` fallback in `db.py` and `index.html`, but do not provide its value. Verify that it exists and is valid in your version; do not assume MAL works without configuration.

**Security note:** SQLite storage alone does not guarantee that secrets are encrypted at rest. Protect the database file with operating-system permissions, backups, and appropriate secret-management practices. Confirm whether your implementation encrypts sensitive values.

### Five library categories

The upgraded navigation and statistics cover:

| Library | Internal category |
|---|---|
| Anime | `anime` |
| Manga & Manhwa | `manga` |
| Movies | `movie` |
| TV Shows | `tv` |
| Korean Dramas | `kdrama` |

The proposed automatic database migration adds `simklId`, `traktId`, `imdbId`, and `tmdbId` to the media records while retaining existing entries. Back up `mediavault.db` before upgrading.

### Sync integrations

**Simkl**
- Pull: `/api/simkl/pull`
- Push: `/api/simkl/push`
- Remote endpoints noted: [`/sync/all-items/`](https://api.simkl.com/sync/all-items/) and [`/sync/add-to-list`](https://api.simkl.com/sync/add-to-list)
- Intended coverage: anime, movies, TV shows, and Korean dramas. K-drama classification may use country or language metadata.

**Trakt**
- Pull: `/api/trakt/pull`
- Push: `/api/trakt/push`
- Remote endpoints noted: [`/sync/history`](https://api.trakt.tv/sync/history) and [`/sync/watchlist`](https://api.trakt.tv/sync/watchlist)
- Intended coverage: watched history and watchlists for supported movies and series, including anime and K-dramas where mappings are available.

**Metadata search**
- `/api/metadata/search` is intended to search AniList for anime/manga and Simkl, Trakt, TVMaze, and Apple iTunes for movies/series.
- Possible fields include posters, episode counts, genres, and descriptions. Completeness depends on provider coverage and matching quality.

> Sync is not necessarily a perfect two-way mirror. Review category mappings, statuses, duplicates, and provider IDs before large pushes. Keep a database backup.

## OAuth experience: new tab or popup

The desired flow keeps the main vault open while authorization happens separately:

1. `static/app-sync.js`: `startOAuthLogin` opens the authorization URL in a new tab or popup rather than navigating the main tab with `window.location.href`.
2. `app.py`: After successful callback handling, return a small completion page that notifies the original vault window and attempts to close itself.
3. `static/app-core.js`: Listen for the completion message and refresh connection status so the connected badge updates.

**Implementation checks:**
- Use `window.open` from a direct user click to reduce popup blocking.
- Validate message origins and expected provider/state before trusting `postMessage` events.
- Do not include access tokens or client secrets in messages to the main window.
- A script-opened window can usually close itself; a manually opened tab may not. Provide a visible **Return to MediaVault** link as fallback.
- Display authorization failures without falsely marking a provider connected.

The supplied notes did not include the promised replacement code snippets, so this section documents the required behavior rather than pretending to provide tested drop-in patches.

## Troubleshooting

### Trakt: authorization or PKCE error

**Symptom:** Authorization fails with a complaint about a missing `code_challenge` or PKCE.

**Check `oauth_sync.py`:**
- In `build_oauth_authorize_url`, generate a PKCE verifier/challenge for the applicable Trakt flow and include `code_challenge` and `code_challenge_method` in the authorization request.
- Preserve the verifier securely against the user's OAuth state.
- In `handle_oauth_callback`, use the returned authorization `code` and matching `code_verifier` during token exchange.
- Do **not** reference `code` while building the initial authorization URL: the provider has not returned it yet.

Confirm the current Trakt requirements against its developer documentation and your registered app type.

### Simkl: wrong authorization page or redirect loop

**Symptom:** Simkl says to use its OAuth 2.0 authorization page, or authorization loops.

**Check `oauth_sync.py`:**
- Authorization endpoint: `https://simkl.com/oauth2/authorize`
- Token endpoint: `https://api.simkl.com/oauth2/token`
- Ensure redirect URI and client configuration match the registered application.
- If the selected flow requires PKCE, include the challenge at authorization and the corresponding verifier at token exchange.

Do not assume every Simkl application or flow has identical PKCE requirements without checking the provider's current documentation.

### Trakt pull/push: HTTP 401 Unauthorized

**Possible causes:** Missing, expired, revoked, or wrong-user token; incomplete OAuth connection; or incorrect request headers.

**Checks:**
1. Reconnect the user's Trakt account if the token is invalid.
2. Verify that requests carry the correct bearer token, API key, and required API version header.
3. For JSON requests, set `Content-Type: application/json` where appropriate.
4. Review server logs without logging full credentials or tokens.

A 401 does not, by itself, prove that `Content-Type` is the problem.

### MAL push: HTTP 400 Bad Request

**Possible causes:** Unsupported status value, invalid progress, or other rejected parameters.

**Checks in `push_to_mal`:**
- Normalize statuses to provider-accepted lowercase values.
- Anime statuses: `watching`, `completed`, `on_hold`, `dropped`, `plan_to_watch`.
- Manga statuses: `reading`, `completed`, `on_hold`, `dropped`, `plan_to_read`.
- Check progress against known episode/chapter totals. If a total is reliable, prevent sending values above it; do not silently overwrite local progress without warning.
- Inspect the provider's response body for the exact validation error.

### Simkl push: HTTP 400 Bad Request

**Possible cause:** Items are placed in the wrong category arrays in the payload.

**Check `push_to_simkl`:**
- Movies belong in `movies`.
- TV shows and K-dramas belong in `shows`.
- Anime belongs in `anime`.
- Verify required provider IDs and payload structure before sending.
- Inspect the response body to distinguish categorization errors from other validation failures.

### Connected badge does not update

- Check whether the callback completed successfully.
- Check browser popup blocking and whether the new tab was allowed to close.
- Verify the completion message is sent to the correct origin and received by `static/app-core.js`.
- Reload the vault or reopen the sync panel to confirm the persisted connection state.

## Files involved in the upgrade

| File | Responsibility |
|---|---|
| `db.py` | Database schema, migration, shared app credentials, per-user settings |
| `network.py` | Network/LAN-related functionality |
| `oauth_sync.py` | OAuth URL creation, callback/token exchange, provider sync logic |
| `app.py` | Server routes, OAuth callback responses, API endpoints |
| `index.html` | Navigation, setup UI, library panels |
| `static/styles.css` | Styling |
| `static/app-core.js` | Main vault UI and connection-status refresh |
| `static/app-sync.js` | OAuth launch and sync controls |

## Upgrade safety checklist

- [ ] Back up `mediavault.db` before schema changes or bulk sync.
- [ ] Confirm the installed files and actual database table names.
- [ ] Register correct OAuth callback URLs with each provider.
- [ ] Store secrets only in protected server-side configuration/storage.
- [ ] Test each provider's Connect, callback, Pull, and Push separately.
- [ ] Confirm one user's tokens are not accessible to another user.
- [ ] Test popup blocked, authorization denied, expired token, and failed callback cases.
- [ ] Inspect sample sync results before pushing the whole library.
- [ ] Keep credentials, tokens, and the database out of Git.

## Summary

MediaVault Pro's upgrade is designed to centralize provider app setup while keeping each user's authorization separate, add movies/TV/K-dramas alongside anime/manga, and support multi-provider metadata and sync. The main implementation areas to verify are OAuth callback handling, PKCE, provider endpoint URLs, payload categorization, and per-user token isolation.
