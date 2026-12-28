# ==============================================================================
# MediaVault Pro v6.1 — Persistent OAuth 2.0 PKCE, Dry-Run Sync & Reminder Engine
# ==============================================================================
# [DEV NOTE - Security & Concurrency Upgrades in v6.1]:
# 1. Persistent Single-Use OAuth State: Replaces in-memory dictionaries and
#    global user fallbacks with SQLite-backed create_oauth_state() and
#    consume_oauth_state(), preventing OAuth CSRF and cross-user account binding.
# 2. Strict Callback Session Binding: handle_oauth_callback() fails closed when
#    current_user_id is missing/expired or does not match the state's user_id.
# 3. Validated OAuth Initiation: build_oauth_authorize_url() enforces a valid
#    authenticated user_id and validates base_url scheme/host before state creation.
# 4. Short Database Transactions: All external HTTP/GraphQL calls happen outside
#    SQLite transactions; database locks are held only during fast local writes.
# 5. 5-Category Normalization: Korean dramas from Simkl, Trakt, and TVMaze are
#    classified under 'tv' with 'K-Drama' added to their genres list.
# ==============================================================================

import time
import json
import socket
import base64
import hashlib
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone

from db import (
    get_all_items,
    save_item,
    save_items_batch,
    deduplicate_user_vault,
    get_user_settings,
    update_user_settings,
    get_server_oauth_config,
    upsert_catalog_items,
    search_local_catalog,
    log_security_event,
    log_error,
    add_user_notification,
    get_user_reminder_states,
    create_oauth_state,
    consume_oauth_state,
    _normalize_title,
    DEFAULT_MAL_CLIENT_ID,
)


def http_json_request(
    url,
    method="GET",
    headers=None,
    json_body=None,
    form_body=None,
    user_id="",
    timeout=20,
    max_retries=2,
):
    """
    Resilient HTTP client with automatic HTTP 429 & socket timeout backoff.
    Executes outside database transactions so network latency never blocks SQLite.
    """
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "MediaVaultPro/6.1 (Self-Hosted Local Tracker)",
        **(headers or {}),
    }
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    elif form_body is not None:
        data = urllib.parse.urlencode(form_body).encode("utf-8")
        req_headers["Content-Type"] = "application/x-www-form-urlencoded"

    last_err = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            if e.code in (429, 502, 503, 504) and attempt < max_retries:
                retry_after = e.headers.get("Retry-After") if e.headers else None
                wait_sec = float(retry_after) if (retry_after and str(retry_after).isdigit()) else (2.5 * (attempt + 1))
                time.sleep(min(wait_sec, 8.0))
                last_err = e
                continue
            log_error(
                source=f"HTTP_{e.code}_{method}",
                message=f"Request failed: {method} {url}",
                details=err_body[:1000],
                user_id=user_id,
            )
            raise Exception(f"HTTP {e.code}: {err_body}") from e
        except (socket.timeout, urllib.error.URLError, TimeoutError) as e:
            last_err = e
            if attempt < max_retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            log_error(
                source=f"TIMEOUT_{method}",
                message=f"Network timeout: {method} {url}",
                details=str(e),
                user_id=user_id,
            )
            raise Exception(f"Network timeout on {url}: {e}") from e
        except Exception as e:
            log_error(
                source=f"NET_ERR_{method}",
                message=f"Network error: {method} {url}",
                details=str(e),
                user_id=user_id,
            )
            raise
    raise Exception(f"Request failed after retries: {last_err}")


def get_effective_oauth_creds(user_id, provider):
    """
    Retrieves decrypted OAuth Client ID and Client Secret for the provider.
    """
    srv = get_server_oauth_config()
    usr = get_user_settings(user_id)
    cid_key = f"{provider}_client_id"
    sec_key = f"{provider}_client_secret"

    client_id = usr.get(cid_key) or srv.get(cid_key) or ""
    client_secret = usr.get(sec_key) or srv.get(sec_key) or ""
    if provider == "mal" and not client_id:
        client_id = DEFAULT_MAL_CLIENT_ID
    return client_id.strip(), client_secret.strip()


def _resolve_active_token(user_id, provider, override_token=None):
    db_tok = get_user_settings(user_id).get(f"{provider}_access_token", "").strip()
    ov_tok = (override_token or "").strip()
    return db_tok or ov_tok


# ==============================================================================
# SYNC DRY-RUN DIFF CALCULATOR (PREVIEW BEFORE COMMITTING)
# ==============================================================================
def _compute_pull_dry_run(existing_items, incoming_batch, provider_label):
    by_id = {str(i["id"]): i for i in existing_items}
    to_add, to_update, locked_skipped, unchanged = [], [], [], []

    for inc in incoming_batch:
        loc = by_id.get(str(inc.get("id")))
        if not loc:
            to_add.append({
                "title": inc.get("title"),
                "type": inc.get("type"),
                "status": inc.get("status"),
                "progress": inc.get("progress", 0),
            })
        elif loc.get("sync_locked") or loc.get("local_only"):
            locked_skipped.append({
                "title": loc.get("title"),
                "reason": "Protected by Sync Lock / Local-Only",
            })
        else:
            prog_diff = int(inc.get("progress") or 0) != int(loc.get("progress") or 0)
            st_diff = inc.get("status") != loc.get("status") and not (
                loc.get("status") == "Caught Up" and inc.get("status") in ("Watching", "Reading")
            )
            if prog_diff or st_diff:
                to_update.append({
                    "title": inc.get("title"),
                    "local": f"{loc.get('status')} ({loc.get('progress', 0)})",
                    "remote": f"{inc.get('status')} ({inc.get('progress', 0)})",
                })
            else:
                unchanged.append(inc.get("title"))

    return {
        "dry_run": True,
        "direction": "pull",
        "provider": provider_label,
        "total_remote": len(incoming_batch),
        "to_add_count": len(to_add),
        "to_update_count": len(to_update),
        "locked_skipped_count": len(locked_skipped),
        "unchanged_count": len(unchanged),
        "sample_adds": to_add[:12],
        "sample_updates": to_update[:12],
        "sample_locked": locked_skipped[:8],
    }


def _preserve_caught_up_status(match, mapped_st, remote_prog):
    if not match:
        return mapped_st
    if match.get("status") == "Caught Up" and mapped_st in ("Watching", "Reading"):
        return "Caught Up"
    return mapped_st


# ==============================================================================
# OAUTH 2.0 START & CALLBACK (PERSISTENT SINGLE-USE STATE + VERIFIED PKCE)
# ==============================================================================
def build_oauth_authorize_url(user_id, provider, base_url):
    """
    Builds the provider OAuth 2.0 authorization URL and persists a single-use
    state token + PKCE code_verifier in SQLite bound to user_id and provider.
    """
    clean_uid = str(user_id or "").strip()
    if not clean_uid:
        return None, "Authentication required to start OAuth connection."

    provider = str(provider or "").lower().strip()
    if provider not in ("mal", "anilist", "simkl", "trakt"):
        return None, f"Unsupported OAuth provider: {provider}"

    clean_base = str(base_url or "").strip().rstrip("/")
    parsed_base = urllib.parse.urlparse(clean_base)
    if parsed_base.scheme not in ("http", "https") or not parsed_base.netloc:
        return None, "Invalid server base URL for OAuth redirect."

    client_id, _ = get_effective_oauth_creds(clean_uid, provider)
    if not client_id:
        return None, f"Missing {provider.upper()} Client ID. Ask Admin to set it once in OAuth App Setup."

    if provider == "mal":
        redirect_uri = f"{clean_base}/index.html"
    else:
        redirect_uri = f"{clean_base}/api/oauth/callback/{provider}"

    state, verifier = create_oauth_state(clean_uid, provider, redirect_uri, ttl_seconds=900)

    if provider == "mal":
        # MyAnimeList's v1 OAuth2 server only supports PKCE 'plain' challenge method
        params = {
            "response_type": "code",
            "client_id": client_id,
            "code_challenge_method": "plain",
            "code_challenge": verifier,
            "redirect_uri": redirect_uri,
            "state": state,
        }
        return f"https://myanimelist.net/v1/oauth2/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "anilist":
        # AniList v2 OAuth supports standard Authorization Code + state (no PKCE extension)
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
        }
        return f"https://anilist.co/api/v2/oauth/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "simkl":
        code_challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("utf-8")).digest()
        ).rstrip(b"=").decode("utf-8")

        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "scope": "media:read media:write",
        }
        return f"https://simkl.com/oauth2/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "trakt":
        code_challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode("utf-8")).digest()
        ).rstrip(b"=").decode("utf-8")

        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"https://trakt.tv/oauth/authorize?{urllib.parse.urlencode(params)}", None

    return None, f"Unsupported OAuth provider: {provider}"


def handle_oauth_callback(code, state="", provider_hint=None, base_url="http://localhost:8080", current_user_id=None):
    """
    Validates and atomically consumes the single-use OAuth state token from SQLite,
    strictly enforces that an active authenticated session matches the initiating user,
    and exchanges the authorization code for encrypted OAuth tokens.
    """
    if not code or not str(code).strip():
        return False, (provider_hint or "oauth"), "Missing authorization code."

    clean_curr_uid = str(current_user_id or "").strip()

    state_info, state_err = consume_oauth_state(state, expected_provider=provider_hint)
    if state_err or not state_info:
        log_error(
            "OAUTH_STATE_REJECTED",
            state_err or "Invalid state",
            f"provider_hint={provider_hint}",
            user_id=clean_curr_uid,
        )
        return False, (provider_hint or "oauth"), (state_err or "Invalid or expired OAuth state.")

    user_id = str(state_info.get("user_id") or "").strip()
    provider = state_info["provider"]
    verifier = state_info["verifier"]
    redirect_uri = state_info["redirect_uri"]

    # Fail-closed session check: require an active authenticated session matching the state owner
    if not clean_curr_uid or clean_curr_uid != user_id:
        log_security_event(
            clean_curr_uid or user_id,
            "",
            "OAUTH_USER_MISMATCH_BLOCKED",
            "127.0.0.1",
            f"Expected authenticated user {user_id} for {provider}, got '{clean_curr_uid or 'unauthenticated'}'",
        )
        return False, provider, "OAuth session mismatch or expired login session: please sign in and try again."

    client_id, client_secret = get_effective_oauth_creds(user_id, provider)

    try:
        if provider == "mal":
            form = {
                "client_id": client_id,
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
            }
            if client_secret:
                form["client_secret"] = client_secret
            token_data = http_json_request(
                "https://myanimelist.net/v1/oauth2/token",
                "POST",
                form_body=form,
                user_id=user_id,
            )

        elif provider == "anilist":
            payload = {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            }
            token_data = http_json_request(
                "https://anilist.co/api/v2/oauth/token",
                "POST",
                json_body=payload,
                user_id=user_id,
            )

        elif provider == "simkl":
            payload = {
                "code": code,
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            }
            if client_secret:
                payload["client_secret"] = client_secret
            token_data = http_json_request(
                "https://api.simkl.com/oauth2/token",
                "POST",
                json_body=payload,
                user_id=user_id,
            )

        elif provider == "trakt":
            payload = {
                "code": code,
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            }
            try:
                token_data = http_json_request(
                    "https://api.trakt.tv/oauth/token",
                    "POST",
                    json_body=payload,
                    user_id=user_id,
                )
            except Exception:
                if client_secret:
                    payload["client_secret"] = client_secret
                    token_data = http_json_request(
                        "https://api.trakt.tv/oauth/token",
                        "POST",
                        json_body=payload,
                        user_id=user_id,
                    )
                else:
                    raise

        else:
            return False, provider, "Unknown provider"

        access_token = (token_data.get("access_token") or "").strip()
        if not access_token:
            return False, provider, "No access_token returned from provider."

        to_save = {f"{provider}_access_token": access_token}
        if token_data.get("refresh_token"):
            to_save[f"{provider}_refresh_token"] = token_data["refresh_token"].strip()
        update_user_settings(user_id, to_save)

        log_security_event(user_id, "", f"OAUTH_CONNECTED_{provider.upper()}", "127.0.0.1", "Encrypted token saved")
        add_user_notification(
            user_id,
            f"{provider.upper()} Connected",
            f"Successfully linked your {provider.upper()} account via OAuth.",
            badge="OAUTH",
        )
        return True, provider, None

    except Exception as e:
        log_error(f"OAUTH_{provider.upper()}", "OAuth callback token exchange failed", str(e), user_id=user_id)
        return False, provider, "Failed to exchange OAuth authorization code with provider."


# ==============================================================================
# HELPER: BUILD SEQUEL ALERT JSON FROM ANILIST RELATION EDGES
# ==============================================================================
def _extract_sequel_alert(rel_edges, user_anilist_ids, user_mal_ids, user_norm_titles):
    best_sequel = None
    relations_simple = []

    for edge in rel_edges or []:
        rel_type = edge.get("relationType")
        rnode = edge.get("node") or {}
        if not rnode:
            continue
        t_obj = rnode.get("title") or {}
        rt_title = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or ""
        r_ani_id = rnode.get("id")
        r_mal_id = rnode.get("idMal")
        r_status = rnode.get("status") or ""

        relations_simple.append({
            "relationType": rel_type,
            "id": r_ani_id,
            "idMal": r_mal_id,
            "title": rt_title,
            "status": r_status,
            "season": rnode.get("season") or "",
            "seasonYear": rnode.get("seasonYear"),
        })

        if rel_type == "SEQUEL" and r_status in ("RELEASING", "NOT_YET_RELEASED"):
            r_next = rnode.get("nextAiringEpisode") or {}
            in_vault = (
                (r_ani_id and r_ani_id in user_anilist_ids)
                or (r_mal_id and r_mal_id in user_mal_ids)
                or (_normalize_title(rt_title) in user_norm_titles)
            )
            cand = {
                "anilistId": r_ani_id,
                "malId": r_mal_id,
                "title": rt_title,
                "status": r_status,
                "season": rnode.get("season") or "",
                "seasonYear": rnode.get("seasonYear") or "",
                "nextEp": r_next.get("episode") or 1,
                "airingAt": r_next.get("airingAt") or 0,
                "alreadyInList": bool(in_vault),
            }
            if not best_sequel or (not in_vault and best_sequel.get("alreadyInList")) or r_status == "RELEASING":
                best_sequel = cand

    return (json.dumps(best_sequel) if best_sequel else ""), relations_simple


# ==============================================================================
# ANILIST PULL & PUSH (WITH SEASONAL METADATA, DRY-RUN & SYNC LOCK)
# ==============================================================================
def pull_from_anilist(user_id, override_token=None, dry_run=False):
    token = _resolve_active_token(user_id, "anilist", override_token)
    if not token:
        raise ValueError("Not connected to AniList. Click '1-Click Connect AniList' first.")

    headers = {"Authorization": f"Bearer {token}"}
    viewer_res = http_json_request(
        "https://graphql.anilist.co",
        "POST",
        headers=headers,
        json_body={"query": "query { Viewer { id name } }"},
        user_id=user_id,
    )
    anilist_uid = viewer_res.get("data", {}).get("Viewer", {}).get("id")
    if not anilist_uid:
        raise ValueError("Invalid or expired AniList OAuth token.")

    list_query = """
    query ($userId: Int, $type: MediaType) {
        MediaListCollection(userId: $userId, type: $type) {
            lists {
                entries {
                    status progress repeat score(format: POINT_10) notes
                    media {
                        id idMal format
                        title { english romaji native }
                        coverImage { large }
                        episodes chapters volumes status season seasonYear meanScore genres description
                        nextAiringEpisode { episode airingAt }
                        relations {
                            edges {
                                relationType
                                node {
                                    id idMal type format status season seasonYear
                                    title { english romaji native }
                                    nextAiringEpisode { episode airingAt }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    """
    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    user_anilist_ids = {i.get("anilistId") for i in existing_items if i.get("anilistId")}
    user_mal_ids = {i.get("malId") for i in existing_items if i.get("malId")}
    user_norm_titles = {_normalize_title(i.get("title")) for i in existing_items if i.get("title")}

    raw_collections = {}
    for mtype in ["ANIME", "MANGA"]:
        res = http_json_request(
            "https://graphql.anilist.co",
            "POST",
            headers=headers,
            json_body={"query": list_query, "variables": {"userId": anilist_uid, "type": mtype}},
            user_id=user_id,
        )
        lists = res.get("data", {}).get("MediaListCollection", {}).get("lists", [])
        raw_collections[mtype] = lists
        for lst in lists:
            for e in lst.get("entries", []):
                m = e.get("media") or {}
                if m.get("id"):
                    user_anilist_ids.add(m["id"])
                if m.get("idMal"):
                    user_mal_ids.add(m["idMal"])
                t_obj = m.get("title") or {}
                for cand_t in [t_obj.get("english"), t_obj.get("romaji")]:
                    if cand_t:
                        user_norm_titles.add(_normalize_title(cand_t))

    synced_batch = []
    catalog_batch = []

    for mtype, lists in raw_collections.items():
        for lst in lists:
            for e in lst.get("entries", []):
                m = e.get("media") or {}
                if not m:
                    continue
                media_format = (m.get("format") or "").upper()
                if mtype == "ANIME":
                    item_type = "anime"
                elif media_format == "NOVEL":
                    item_type = "novel"
                else:
                    item_type = "manga"

                t_obj = m.get("title") or {}
                primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or "Untitled"
                match = next(
                    (
                        i for i in existing_items
                        if i.get("anilistId") == m.get("id")
                        or (m.get("idMal") and i.get("malId") == m.get("idMal"))
                        or (i.get("type") in (item_type, "manga", "novel") and i.get("title", "").lower() == primary.lower())
                    ),
                    None,
                )
                if match and match.get("type") == "novel" and mtype == "MANGA":
                    item_type = "novel"

                final_title = match["title"] if (match and match.get("title")) else primary

                alt_set = set()
                if match and match.get("altTitles"):
                    for part in match["altTitles"].split("|"):
                        if part.strip():
                            alt_set.add(part.strip())
                for cand in [t_obj.get("romaji"), t_obj.get("native"), t_obj.get("english")]:
                    if cand and cand.strip() and cand.strip().lower() != final_title.lower():
                        alt_set.add(cand.strip())

                is_reading_type = item_type in ("manga", "novel")
                raw_st = e.get("status", "")
                mapped_st = "Reading" if is_reading_type else "Watching"
                if raw_st == "COMPLETED":
                    mapped_st = "Completed"
                elif raw_st == "PAUSED":
                    mapped_st = "On Hold"
                elif raw_st == "DROPPED":
                    mapped_st = "Dropped"
                elif raw_st == "PLANNING":
                    mapped_st = "Plan to Read" if is_reading_type else "Plan to Watch"

                remote_prog = int(e.get("progress") or 0)
                mapped_st = _preserve_caught_up_status(match, mapped_st, remote_prog)

                next_air = m.get("nextAiringEpisode") or {}
                next_ep = int(next_air.get("episode") or 0)
                next_at = int(next_air.get("airingAt") or 0)
                airing_day = ""
                if next_at > 0:
                    try:
                        airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
                    except Exception:
                        airing_day = ""

                rel_edges = (m.get("relations") or {}).get("edges") or []
                sequel_alert, relations_simple = _extract_sequel_alert(
                    rel_edges, user_anilist_ids, user_mal_ids, user_norm_titles
                )

                remote_score = int(round(float(e.get("score") or 0)))
                local_score = int(match.get("score") or 0) if match else 0
                remote_notes = (e.get("notes") or "").strip()
                local_notes = (match.get("notes") or "").strip() if match else ""
                remote_rewatch = int(e.get("repeat") or 0)
                local_rewatch = int(match.get("rewatch_count") or 0) if match else 0
                total_units = m.get("episodes") if item_type == "anime" else (m.get("chapters") or m.get("volumes"))
                rel_season = str(m.get("season") or (match.get("release_season") if match else "") or "").upper()

                item_payload = {
                    **(match or {}),
                    "id": match["id"] if match else f"anilist-{m['id']}",
                    "anilistId": m["id"],
                    "malId": m.get("idMal") or (match.get("malId") if match else None),
                    "type": item_type,
                    "title": final_title,
                    "altTitles": " | ".join(sorted(alt_set)),
                    "thumbnail": (m.get("coverImage") or {}).get("large") or (match.get("thumbnail", "") if match else ""),
                    "status": mapped_st,
                    "progress": remote_prog,
                    "total": int(total_units or (match.get("total") if match else 0) or 0),
                    "score": remote_score or local_score,
                    "rewatch_count": max(remote_rewatch, local_rewatch),
                    "notes": local_notes or remote_notes,
                    "genres": m.get("genres") or (match.get("genres") if match else []),
                    "description": m.get("description") or (match.get("description", "") if match else ""),
                    "is_shared": bool(match.get("is_shared", False)) if match else False,
                    "release_status": m.get("status") or "",
                    "next_airing_ep": next_ep,
                    "next_airing_at": next_at,
                    "airing_day": airing_day,
                    "release_season": rel_season,
                    "season_year": int(m.get("seasonYear") or (match.get("season_year") if match else 0) or 0),
                    "sequel_alert": sequel_alert,
                }
                synced_batch.append(item_payload)
                catalog_batch.append({
                    **item_payload,
                    "catalog_key": f"anilist-{item_type}-{m['id']}",
                    "mean_score": int(m.get("meanScore") or 0),
                    "relations": relations_simple,
                })

    if dry_run:
        return _compute_pull_dry_run(existing_items, synced_batch, "AniList")

    snap_id = save_items_batch(user_id, synced_batch, source="api", snapshot_label="AniList Pull")
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "AniList Pull Complete",
        f"Synced {len(synced_batch)} titles from AniList (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(synced_batch), "snapshot_id": snap_id}


def push_to_anilist(user_id, items, override_token=None, dry_run=False):
    token = _resolve_active_token(user_id, "anilist", override_token)
    if not token:
        raise ValueError("Not connected to AniList. Click '1-Click Connect AniList' first.")

    headers = {"Authorization": f"Bearer {token}"}
    remote_state = {}

    if len(items) > 1 or dry_run:
        try:
            viewer_res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                headers=headers,
                json_body={"query": "query { Viewer { id } }"},
                user_id=user_id,
            )
            ani_uid = viewer_res.get("data", {}).get("Viewer", {}).get("id")
            if ani_uid:
                q_delta = """
                query ($userId: Int, $type: MediaType) {
                    MediaListCollection(userId: $userId, type: $type) {
                        lists { entries { mediaId status progress score(format: POINT_10) } }
                    }
                }
                """
                for mtype in ["ANIME", "MANGA"]:
                    r_col = http_json_request(
                        "https://graphql.anilist.co",
                        "POST",
                        headers=headers,
                        json_body={"query": q_delta, "variables": {"userId": ani_uid, "type": mtype}},
                        user_id=user_id,
                    )
                    for lst in r_col.get("data", {}).get("MediaListCollection", {}).get("lists", []):
                        for e in lst.get("entries", []):
                            mid = e.get("mediaId")
                            if mid:
                                remote_state[int(mid)] = (
                                    e.get("status", ""),
                                    int(e.get("progress") or 0),
                                    int(round(float(e.get("score") or 0))),
                                )
        except Exception as e:
            log_error("ANILIST_DELTA_PREFETCH", "Could not prefetch AniList state", str(e), user_id=user_id)

    synced, skipped, failed, local_only_skipped = 0, 0, 0, 0
    dry_run_changes = []
    mutation = """
    mutation ($id: Int, $status: MediaListStatus, $progress: Int, $score: Float) {
        SaveMediaListEntry (mediaId: $id, status: $status, progress: $progress, score: $score) { id }
    }
    """

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        mtype = item.get("type", "anime")
        if mtype not in ("anime", "manga", "novel"):
            skipped += 1
            continue

        target_id = item.get("anilistId")
        if not target_id and item.get("title") and not dry_run:
            cat_hits = search_local_catalog(item["title"], mtype, limit=1)
            if cat_hits and cat_hits[0].get("anilistId"):
                target_id = cat_hits[0]["anilistId"]
                item["anilistId"] = target_id
                save_item(user_id, item, source="api")
            else:
                try:
                    s_res = http_json_request(
                        "https://graphql.anilist.co",
                        "POST",
                        json_body={
                            "query": "query ($s: String, $t: MediaType) { Media (search: $s, type: $t) { id } }",
                            "variables": {"s": item["title"][:60], "t": "ANIME" if mtype == "anime" else "MANGA"},
                        },
                        user_id=user_id,
                        timeout=10,
                    )
                    found_id = (s_res.get("data") or {}).get("Media", {}).get("id")
                    if found_id:
                        target_id = found_id
                        item["anilistId"] = target_id
                        save_item(user_id, item, source="api")
                    time.sleep(0.5)
                except Exception:
                    pass

        if not target_id:
            skipped += 1
            continue

        st = item.get("status", "")
        status_enum = "CURRENT"
        if st == "Completed":
            status_enum = "COMPLETED"
        elif st == "On Hold":
            status_enum = "PAUSED"
        elif st == "Dropped":
            status_enum = "DROPPED"
        elif st in ("Plan to Watch", "Plan to Read", "To Review"):
            status_enum = "PLANNING"

        prog = int(item.get("progress") or 0)
        score = int(item.get("score") or 0)

        existing = remote_state.get(int(target_id))
        if existing:
            rem_st, rem_prog, rem_score = existing
            if rem_st == status_enum and rem_prog == prog and (score == 0 or rem_score == score):
                skipped += 1
                continue

        if dry_run:
            synced += 1
            dry_run_changes.append({"title": item.get("title"), "status": status_enum, "progress": prog})
            continue

        try:
            http_json_request(
                "https://graphql.anilist.co",
                "POST",
                headers=headers,
                json_body={
                    "query": mutation,
                    "variables": {
                        "id": int(target_id),
                        "status": status_enum,
                        "progress": prog,
                        "score": float(score),
                    },
                },
                user_id=user_id,
            )
            synced += 1
            time.sleep(0.55)
        except Exception as e:
            failed += 1
            log_error("ANILIST_PUSH_ITEM", f"Failed pushing '{item.get('title')}'", str(e), user_id=user_id)

    if dry_run:
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "AniList",
            "would_sync_count": synced,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": dry_run_changes[:12],
        }

    if len(items) > 1:
        add_user_notification(
            user_id,
            "AniList Push Summary",
            f"Synced {synced} titles. Unchanged/Skipped: {skipped} (Local-only excluded: {local_only_skipped}), Failed: {failed}.",
            badge="SYNC",
        )
    return {"synced": synced, "skipped": skipped, "failed": failed, "local_only_excluded": local_only_skipped}


# ==============================================================================
# MAL CROSS-ENRICHMENT VIA ANILIST PUBLIC GRAPHQL (WITH SEASONAL METADATA)
# ==============================================================================
def _enrich_mal_items_with_anilist(batch_to_save, user_anilist_ids, user_mal_ids, user_norm_titles, user_id=""):
    anime_items = [
        it for it in batch_to_save
        if it.get("type") == "anime"
        and it.get("malId")
        and (not it.get("anilistId") or not it.get("release_season") or it.get("release_status") in ("", "RELEASING", "NOT_YET_RELEASED"))
    ]
    if not anime_items:
        return

    mal_id_list = [int(it["malId"]) for it in anime_items]
    query = """
    query ($malIds: [Int]) {
        Page(page: 1, perPage: 35) {
            media(idMal_in: $malIds, type: ANIME) {
                id idMal status season seasonYear
                nextAiringEpisode { episode airingAt }
                relations {
                    edges {
                        relationType
                        node {
                            id idMal type status season seasonYear
                            title { english romaji native }
                            nextAiringEpisode { episode airingAt }
                        }
                    }
                }
            }
        }
    }
    """
    enrichment_map = {}
    for idx in range(0, len(mal_id_list), 35):
        chunk = mal_id_list[idx:idx + 35]
        try:
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={"query": query, "variables": {"malIds": chunk}},
                user_id=user_id,
                max_retries=2,
            )
            media_nodes = (res.get("data") or {}).get("Page", {}).get("media") or []
            for m in media_nodes:
                if m.get("idMal"):
                    enrichment_map[int(m["idMal"])] = m
            time.sleep(1.0)
        except Exception as e:
            log_error("MAL_ANILIST_ENRICH", "Batch sequel enrichment paused", str(e), user_id=user_id)
            break

    for it in anime_items:
        m = enrichment_map.get(int(it["malId"]))
        if not m:
            continue
        if m.get("id") and not it.get("anilistId"):
            it["anilistId"] = m["id"]
            user_anilist_ids.add(m["id"])
        if m.get("status"):
            it["release_status"] = m["status"]
        if m.get("season") and not it.get("release_season"):
            it["release_season"] = str(m["season"]).upper()
        if m.get("seasonYear") and not it.get("season_year"):
            it["season_year"] = int(m["seasonYear"])
        next_air = m.get("nextAiringEpisode") or {}
        next_ep = int(next_air.get("episode") or 0)
        next_at = int(next_air.get("airingAt") or 0)
        if next_ep > 0:
            it["next_airing_ep"] = next_ep
        if next_at > 0:
            it["next_airing_at"] = next_at
            try:
                it["airing_day"] = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
            except Exception:
                pass
        rel_edges = (m.get("relations") or {}).get("edges") or []
        seq_alert, _ = _extract_sequel_alert(rel_edges, user_anilist_ids, user_mal_ids, user_norm_titles)
        if seq_alert:
            it["sequel_alert"] = seq_alert


# ==============================================================================
# MAL PULL & SMART DELTA PUSH (WITH SEASONAL METADATA, DRY-RUN & SYNC LOCK)
# ==============================================================================
def pull_from_mal(user_id, override_token=None, dry_run=False):
    token = _resolve_active_token(user_id, "mal", override_token)
    if not token:
        raise ValueError("Missing MAL Access Token. Click '1-Click Connect MAL' first.")

    headers = {"Authorization": f"Bearer {token}", "User-Agent": "MediaVaultPro/6.1"}
    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    user_anilist_ids = {i.get("anilistId") for i in existing_items if i.get("anilistId")}
    user_mal_ids = {i.get("malId") for i in existing_items if i.get("malId")}
    user_norm_titles = {_normalize_title(i.get("title")) for i in existing_items if i.get("title")}

    batch_to_save = []
    catalog_batch = []

    for mtype in ["anime", "manga"]:
        endpoint = (
            f"https://api.myanimelist.net/v2/users/@me/{mtype}list?"
            f"fields=list_status,media_type,num_episodes,num_chapters,num_volumes,genres,synopsis,alternative_titles,status,start_season,mean&limit=500"
        )
        res = http_json_request(endpoint, "GET", headers=headers, user_id=user_id)
        for entry in res.get("data", []):
            node = entry.get("node", {})
            st = entry.get("list_status", {})
            mal_id = node.get("id")
            if mal_id:
                user_mal_ids.add(int(mal_id))

            mal_media_type = (node.get("media_type") or "").lower()
            if mtype == "anime":
                item_type = "anime"
            elif mal_media_type in ("light_novel", "novel"):
                item_type = "novel"
            else:
                item_type = "manga"

            raw_title = node.get("title", "Untitled")
            alt_titles_obj = node.get("alternative_titles", {})
            english_title = alt_titles_obj.get("en", "").strip()
            preferred_title = english_title if english_title else raw_title
            user_norm_titles.add(_normalize_title(preferred_title))

            raw_st = st.get("status", "")
            if item_type == "anime":
                status_map = {
                    "watching": "Watching",
                    "completed": "Completed",
                    "on_hold": "On Hold",
                    "dropped": "Dropped",
                    "plan_to_watch": "Plan to Watch",
                }
                vault_status = status_map.get(raw_st, "Watching")
                progress = st.get("num_episodes_watched", 0)
                total = node.get("num_episodes", 0)
            else:
                status_map = {
                    "reading": "Reading",
                    "completed": "Completed",
                    "on_hold": "On Hold",
                    "dropped": "Dropped",
                    "plan_to_read": "Plan to Read",
                }
                vault_status = status_map.get(raw_st, "Reading")
                progress = st.get("num_chapters_read") or st.get("num_volumes_read") or 0
                total = node.get("num_chapters") or node.get("num_volumes") or 0

            alt_list = []
            if english_title and raw_title != english_title:
                alt_list.append(raw_title)
            if alt_titles_obj.get("ja"):
                alt_list.append(alt_titles_obj["ja"])
            alt_list.extend(alt_titles_obj.get("synonyms", []))

            match = next(
                (i for i in existing_items if i.get("malId") == mal_id or i.get("title", "").lower() == preferred_title.lower()),
                None,
            )
            if match and match.get("type") == "novel" and mtype == "manga":
                item_type = "novel"

            vault_status = _preserve_caught_up_status(match, vault_status, progress)
            final_title = match.get("title") if (match and match.get("title")) else preferred_title

            combined_alt = set()
            if match and match.get("altTitles"):
                for t in match.get("altTitles").split("|"):
                    if t.strip():
                        combined_alt.add(t.strip())
            for a in alt_list:
                if a and a.strip() and a.strip().lower() != final_title.lower():
                    combined_alt.add(a.strip())

            mal_air_st = (node.get("status") or "").lower()
            rel_status = "RELEASING" if "currently" in mal_air_st else ("NOT_YET_RELEASED" if "not_yet" in mal_air_st else "FINISHED")
            start_season_obj = node.get("start_season") or {}
            s_year = int(start_season_obj.get("year") or (match.get("season_year") if match else 0) or 0)
            s_season = str(start_season_obj.get("season") or (match.get("release_season") if match else "") or "").upper()
            remote_score = int(st.get("score") or 0)
            local_score = int(match.get("score") or 0) if match else 0

            item_obj = {
                **(match or {}),
                "id": match["id"] if match else f"mal-{item_type}-{mal_id}",
                "type": item_type,
                "malId": mal_id,
                "title": final_title,
                "altTitles": " | ".join(sorted(list(combined_alt))),
                "thumbnail": node.get("main_picture", {}).get("large")
                or node.get("main_picture", {}).get("medium")
                or (match.get("thumbnail", "") if match else ""),
                "status": vault_status,
                "progress": progress,
                "total": total,
                "score": remote_score or local_score,
                "genres": [g["name"] for g in node.get("genres", [])] if not (match and match.get("genres")) else match.get("genres"),
                "description": node.get("synopsis", "") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
                "release_status": match.get("release_status") if (match and match.get("release_status")) else rel_status,
                "release_season": s_season,
                "season_year": s_year,
            }
            batch_to_save.append(item_obj)
            catalog_batch.append({
                **item_obj,
                "catalog_key": f"mal-{item_type}-{mal_id}",
                "mean_score": int(float(node.get("mean") or 0) * 10),
            })

    if not dry_run:
        _enrich_mal_items_with_anilist(batch_to_save, user_anilist_ids, user_mal_ids, user_norm_titles, user_id=user_id)
    else:
        return _compute_pull_dry_run(existing_items, batch_to_save, "MyAnimeList")

    snap_id = save_items_batch(user_id, batch_to_save, source="api", snapshot_label="MAL Pull")
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "MAL Pull Complete",
        f"Imported {len(batch_to_save)} titles from MyAnimeList (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(batch_to_save), "snapshot_id": snap_id}


def push_to_mal(user_id, items, override_token=None, dry_run=False):
    token = _resolve_active_token(user_id, "mal", override_token)
    if not token:
        raise ValueError("Missing MAL Access Token.")

    auth_headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "MediaVaultPro/6.1",
    }
    form_headers = {
        **auth_headers,
        "Content-Type": "application/x-www-form-urlencoded",
    }

    remote_mal_state = {}
    if len(items) > 1 or dry_run:
        for mtype in ["anime", "manga"]:
            try:
                endpoint = f"https://api.myanimelist.net/v2/users/@me/{mtype}list?fields=list_status&limit=1000"
                res = http_json_request(endpoint, "GET", headers=auth_headers, user_id=user_id)
                for entry in res.get("data", []):
                    nid = (entry.get("node") or {}).get("id")
                    lst = entry.get("list_status") or {}
                    if nid:
                        rem_prog = int(lst.get("num_episodes_watched" if mtype == "anime" else "num_chapters_read") or 0)
                        remote_mal_state[(mtype, int(nid))] = (
                            lst.get("status", ""),
                            rem_prog,
                            int(lst.get("score") or 0),
                        )
            except Exception as e:
                log_error("MAL_DELTA_PREFETCH", f"Could not prefetch {mtype} list", str(e), user_id=user_id)

    synced, skipped, failed, local_only_skipped = 0, 0, 0, 0
    dry_run_changes = []

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        raw_type = item.get("type", "anime")
        if raw_type not in ("anime", "manga", "novel"):
            skipped += 1
            continue
        mtype = "anime" if raw_type == "anime" else "manga"
        mal_id = item.get("malId")
        title = item.get("title", "")

        if not mal_id and title and not dry_run:
            local_hits = search_local_catalog(title, raw_type, limit=1)
            if local_hits and local_hits[0].get("malId"):
                mal_id = local_hits[0]["malId"]
                item["malId"] = mal_id
                save_item(user_id, item, source="api")
            else:
                clean_q = title.split(":")[0].strip()[:45]
                q = urllib.parse.quote(clean_q)
                try:
                    s_res = http_json_request(
                        f"https://api.myanimelist.net/v2/{mtype}?q={q}&limit=1",
                        "GET",
                        headers=auth_headers,
                        user_id=user_id,
                        timeout=8,
                        max_retries=1,
                    )
                    nodes = s_res.get("data", [])
                    if nodes:
                        mal_id = nodes[0]["node"]["id"]
                        item["malId"] = mal_id
                        save_item(user_id, item, source="api")
                    time.sleep(0.35)
                except Exception:
                    skipped += 1
                    continue

        if not mal_id:
            skipped += 1
            continue

        st = item.get("status", "")
        prog = int(item.get("progress") or 0)
        score = int(item.get("score") or 0)

        if mtype == "anime":
            mal_st = {
                "Completed": "completed",
                "On Hold": "on_hold",
                "Dropped": "dropped",
                "Plan to Watch": "plan_to_watch",
                "Plan to Read": "plan_to_watch",
                "To Review": "plan_to_watch",
            }.get(st, "watching")
            form = {"status": mal_st, "num_watched_episodes": prog}
        else:
            mal_st = {
                "Completed": "completed",
                "On Hold": "on_hold",
                "Dropped": "dropped",
                "Plan to Read": "plan_to_read",
                "Plan to Watch": "plan_to_read",
                "To Review": "plan_to_read",
            }.get(st, "reading")
            form = {"status": mal_st, "num_chapters_read": prog}

        if 1 <= score <= 10:
            form["score"] = score

        existing_remote = remote_mal_state.get((mtype, int(mal_id)))
        if existing_remote:
            rem_st, rem_prog, rem_score = existing_remote
            if rem_st == mal_st and rem_prog == prog and (score == 0 or rem_score == score):
                skipped += 1
                continue

        if dry_run:
            synced += 1
            dry_run_changes.append({"title": title, "status": mal_st, "progress": prog})
            continue

        url = f"https://api.myanimelist.net/v2/{mtype}/{int(mal_id)}/my_list_status"
        data_encoded = urllib.parse.urlencode(form).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=data_encoded, headers=form_headers, method="PATCH")
            with urllib.request.urlopen(req, timeout=15):
                synced += 1
            time.sleep(0.35)
        except urllib.error.HTTPError as patch_err:
            if patch_err.code in (307, 405, 429):
                time.sleep(0.9)
                try:
                    put_req = urllib.request.Request(url, data=data_encoded, headers=form_headers, method="PUT")
                    with urllib.request.urlopen(put_req, timeout=15):
                        synced += 1
                except Exception as retry_err:
                    failed += 1
                    log_error("MAL_PUSH_ITEM", f"Failed syncing '{title}' (MAL ID {mal_id})", str(retry_err), user_id=user_id)
            else:
                failed += 1
                log_error("MAL_PUSH_HTTP", f"HTTP {patch_err.code} syncing '{title}' (MAL ID {mal_id})", str(patch_err), user_id=user_id)
        except Exception as e:
            failed += 1
            log_error("MAL_PUSH_ERR", f"Error syncing '{title}' (MAL ID {mal_id})", str(e), user_id=user_id)

    if dry_run:
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "MyAnimeList",
            "would_sync_count": synced,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": dry_run_changes[:12],
        }

    if len(items) > 1:
        add_user_notification(
            user_id,
            "MAL Push Summary",
            f"Synced {synced} titles. Unchanged/Skipped: {skipped} (Local-only excluded: {local_only_skipped}), Failed: {failed}.",
            badge="SYNC",
        )
    return {"synced": synced, "skipped": skipped, "failed": failed, "local_only_excluded": local_only_skipped}


# ==============================================================================
# SIMKL PULL & PUSH (5-CATEGORY NORMALIZED: K-DRAMAS ROUTED TO 'tv' + GENRE)
# ==============================================================================
def pull_from_simkl(user_id, override_token=None, dry_run=False):
    token = _resolve_active_token(user_id, "simkl", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "simkl")
    if not token or not client_id:
        raise ValueError("Simkl OAuth not connected.")

    headers = {
        "Authorization": f"Bearer {token}",
        "simkl-api-key": client_id,
    }
    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    batch = []
    catalog_batch = []

    status_map = {
        "watching": "Watching",
        "completed": "Completed",
        "hold": "On Hold",
        "dropped": "Dropped",
        "plantowatch": "Plan to Watch",
    }

    for endpoint_type, key_name in [("anime", "anime"), ("movies", "movies"), ("shows", "shows")]:
        url = f"https://api.simkl.com/sync/all-items/{endpoint_type}?extended=full"
        res = http_json_request(url, "GET", headers=headers, user_id=user_id)
        entries = res.get(key_name) or []

        for entry in entries:
            media_obj = entry.get("show") or entry.get("movie") or entry.get("anime") or {}
            ids = media_obj.get("ids") or {}
            simkl_id = ids.get("simkl")
            if not simkl_id:
                continue

            title = media_obj.get("title", "Untitled")
            country = (media_obj.get("country") or "").upper()
            genres = list(media_obj.get("genres") or [])
            genres_lower = [str(g).lower() for g in genres]

            if endpoint_type == "movies":
                v_type = "movie"
            elif endpoint_type == "anime" or ids.get("mal") or ids.get("anilist") or "anime" in genres_lower or (country in ("JP", "CN") and "animation" in genres_lower):
                v_type = "anime"
            else:
                v_type = "tv"
                if country == "KR" and "K-Drama" not in genres:
                    genres.insert(0, "K-Drama")

            match = next(
                (
                    i for i in existing_items
                    if i.get("simklId") == simkl_id
                    or (ids.get("mal") and i.get("malId") == ids.get("mal"))
                    or i.get("title", "").lower() == title.lower()
                ),
                None,
            )
            if match and match.get("type") in ("anime", "manga", "novel"):
                v_type = match["type"]

            raw_st = (entry.get("status") or "watching").lower()
            v_status = status_map.get(raw_st, "Watching")
            total_eps = int(media_obj.get("total_episodes") or (1 if v_type == "movie" else 0))
            watched_cnt = int(entry.get("watched_episodes_count") or (1 if (v_type == "movie" and v_status == "Completed") else 0))
            v_status = _preserve_caught_up_status(match, v_status, watched_cnt)

            poster_hash = media_obj.get("poster")
            thumb = f"https://simkl.in/posters/{poster_hash}_m.jpg" if poster_hash else ""

            item_payload = {
                **(match or {}),
                "id": match["id"] if match else f"simkl-{v_type}-{simkl_id}",
                "type": v_type,
                "simklId": simkl_id,
                "malId": ids.get("mal") or (match.get("malId") if match else None),
                "tmdbId": ids.get("tmdb") or (match.get("tmdbId") if match else None),
                "imdbId": ids.get("imdb") or (match.get("imdbId") if match else None),
                "title": match["title"] if (match and match.get("title")) else title,
                "altTitles": match.get("altTitles", "") if match else "",
                "thumbnail": thumb or (match.get("thumbnail", "") if match else ""),
                "status": v_status,
                "progress": watched_cnt,
                "total": total_eps,
                "score": int(entry.get("user_rating") or (match.get("score") if match else 0) or 0),
                "genres": genres or (match.get("genres", []) if match else []),
                "description": media_obj.get("overview") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
                "season_year": int(media_obj.get("year") or (match.get("season_year") if match else 0) or 0),
            }
            batch.append(item_payload)
            catalog_batch.append({
                **item_payload,
                "catalog_key": f"simkl-{v_type}-{simkl_id}",
            })

    if dry_run:
        return _compute_pull_dry_run(existing_items, batch, "Simkl")

    snap_id = save_items_batch(user_id, batch, source="api", snapshot_label="Simkl Pull")
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "Simkl Pull Complete",
        f"Synced {len(batch)} titles from Simkl (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(batch), "snapshot_id": snap_id}


def push_to_simkl(user_id, items, override_token=None, dry_run=False):
    token = _resolve_active_token(user_id, "simkl", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "simkl")
    if not token or not client_id:
        raise ValueError("Simkl OAuth not connected.")

    headers = {
        "Authorization": f"Bearer {token}",
        "simkl-api-key": client_id,
        "Content-Type": "application/json",
    }
    simkl_status_map = {
        "Watching": "watching",
        "Reading": "watching",
        "Caught Up": "watching",
        "Completed": "completed",
        "On Hold": "hold",
        "Dropped": "dropped",
        "Plan to Watch": "plantowatch",
        "Plan to Read": "plantowatch",
        "To Review": "plantowatch",
    }
    movie_status_map = {
        "Completed": "completed",
        "Dropped": "dropped",
        "Watching": "plantowatch",
        "On Hold": "plantowatch",
        "Plan to Watch": "plantowatch",
        "To Review": "plantowatch",
    }

    movies_payload, shows_payload, anime_payload = [], [], []
    skipped, local_only_skipped = 0, 0

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        v_type = item.get("type", "anime")
        if v_type in ("manga", "novel"):
            skipped += 1
            continue
        ids = {}
        if item.get("simklId"):
            ids["simkl"] = int(item["simklId"])
        if item.get("imdbId"):
            ids["imdb"] = item["imdbId"]
        if item.get("tmdbId"):
            ids["tmdb"] = int(item["tmdbId"])
        if item.get("malId"):
            ids["mal"] = int(item["malId"])

        to_status = movie_status_map.get(item.get("status"), "plantowatch") if v_type == "movie" else simkl_status_map.get(item.get("status"), "watching")
        obj = {"title": item.get("title"), "to": to_status}
        if ids:
            obj["ids"] = ids

        if v_type == "movie":
            movies_payload.append(obj)
        elif v_type == "anime":
            anime_payload.append(obj)
        else:
            shows_payload.append(obj)

    total_to_sync = len(movies_payload) + len(shows_payload) + len(anime_payload)
    if dry_run:
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "Simkl",
            "would_sync_count": total_to_sync,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": (movies_payload + shows_payload + anime_payload)[:12],
        }

    if total_to_sync == 0:
        return {"synced": 0, "skipped": skipped, "failed": 0, "local_only_excluded": local_only_skipped}

    try:
        http_json_request(
            "https://api.simkl.com/sync/add-to-list",
            "POST",
            headers=headers,
            json_body={"movies": movies_payload, "shows": shows_payload, "anime": anime_payload},
            user_id=user_id,
        )
        if len(items) > 1:
            add_user_notification(
                user_id,
                "Simkl Push Summary",
                f"Synced {total_to_sync} titles. Skipped: {skipped} (Local-only excluded: {local_only_skipped}).",
                badge="SYNC",
            )
        return {"synced": total_to_sync, "skipped": skipped, "failed": 0, "local_only_excluded": local_only_skipped}
    except Exception as e:
        if "403" in str(e):
            raise ValueError(
                "Simkl returned 403 (Insufficient Scope). Click 'Unlink' on Simkl and '1-Click Connect Simkl' once to grant media:write permission!"
            ) from e
        raise


# ==============================================================================
# TRAKT.TV PULL & PUSH (5-CATEGORY NORMALIZED)
# ==============================================================================
def _trakt_request_with_refresh(user_id, url, method="GET", token=None, client_id=None, json_body=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
        "Content-Type": "application/json",
    }
    try:
        return http_json_request(url, method, headers=headers, json_body=json_body, user_id=user_id)
    except Exception as e:
        if "401" in str(e):
            new_tok = refresh_trakt_token(user_id)
            if new_tok:
                headers["Authorization"] = f"Bearer {new_tok}"
                return http_json_request(url, method, headers=headers, json_body=json_body, user_id=user_id)
            raise ValueError(
                "Trakt token is unauthorized or expired. Click 'Unlink' under Trakt and '1-Click Connect Trakt'."
            ) from e
        raise


def refresh_trakt_token(user_id):
    settings = get_user_settings(user_id)
    refresh_tok = settings.get("trakt_refresh_token", "").strip()
    client_id, client_secret = get_effective_oauth_creds(user_id, "trakt")
    if not refresh_tok or not client_id:
        return None
    payload = {
        "refresh_token": refresh_tok,
        "client_id": client_id,
        "grant_type": "refresh_token",
    }
    if client_secret:
        payload["client_secret"] = client_secret
    try:
        token_data = http_json_request("https://api.trakt.tv/oauth/token", "POST", json_body=payload, user_id=user_id)
        new_acc = (token_data.get("access_token") or "").strip()
        if new_acc:
            to_save = {"trakt_access_token": new_acc}
            if token_data.get("refresh_token"):
                to_save["trakt_refresh_token"] = token_data["refresh_token"].strip()
            update_user_settings(user_id, to_save)
            return new_acc
    except Exception as e:
        log_error("TRAKT_REFRESH", "Token refresh failed", str(e), user_id=user_id)
    return None


def _classify_trakt_show_type(media_obj, match=None):
    if match and match.get("type") in ("anime", "manga", "novel"):
        return match["type"]
    country = (media_obj.get("country") or "").lower()
    genres_lower = [str(g).lower() for g in (media_obj.get("genres") or [])]
    if "anime" in genres_lower or "donghua" in genres_lower or (country in ("jp", "cn") and "animation" in genres_lower):
        return "anime"
    return "tv"


def pull_from_trakt(user_id, override_token=None, dry_run=False):
    token = _resolve_active_token(user_id, "trakt", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "trakt")
    if not token or not client_id:
        raise ValueError("Trakt OAuth not connected.")

    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    batch = []

    try:
        watched_shows = _trakt_request_with_refresh(
            user_id,
            "https://api.trakt.tv/sync/watched/shows?extended=full",
            "GET",
            token=token,
            client_id=client_id,
        )
        for entry in watched_shows if isinstance(watched_shows, list) else []:
            show = entry.get("show") or {}
            ids = show.get("ids") or {}
            trakt_id = ids.get("trakt")
            if not trakt_id:
                continue
            title = show.get("title", "Untitled")
            genres = [g.title() for g in (show.get("genres") or [])]
            if (show.get("country") or "").lower() == "kr" and "K-Drama" not in genres:
                genres.insert(0, "K-Drama")
            match = next((i for i in existing_items if i.get("traktId") == trakt_id or i.get("title", "").lower() == title.lower()), None)
            v_type = _classify_trakt_show_type(show, match=match)

            eps_watched = sum(len(s.get("episodes") or []) for s in (entry.get("seasons") or []))
            total_eps = int(show.get("aired_episodes") or 0)
            v_status = "Completed" if (total_eps > 0 and eps_watched >= total_eps) else "Watching"
            v_status = _preserve_caught_up_status(match, v_status, eps_watched)

            batch.append({
                **(match or {}),
                "id": match["id"] if match else f"trakt-{v_type}-{trakt_id}",
                "type": v_type,
                "traktId": trakt_id,
                "tmdbId": ids.get("tmdb") or (match.get("tmdbId") if match else None),
                "imdbId": ids.get("imdb") or (match.get("imdbId") if match else None),
                "title": match["title"] if (match and match.get("title")) else title,
                "altTitles": match.get("altTitles", "") if match else "",
                "thumbnail": match.get("thumbnail", "") if match else "",
                "status": v_status,
                "progress": eps_watched,
                "total": total_eps,
                "genres": genres or (match.get("genres", []) if match else []),
                "description": show.get("overview") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
                "season_year": int(show.get("year") or (match.get("season_year") if match else 0) or 0),
            })
    except Exception as e:
        log_error("TRAKT_PULL_WATCHED", "Failed pulling watched shows", str(e), user_id=user_id)

    try:
        watchlist = _trakt_request_with_refresh(
            user_id,
            "https://api.trakt.tv/sync/watchlist/all?extended=full",
            "GET",
            token=token,
            client_id=client_id,
        )
        for entry in watchlist if isinstance(watchlist, list) else []:
            mtype = entry.get("type")
            media_obj = entry.get("show") or entry.get("movie") or {}
            ids = media_obj.get("ids") or {}
            trakt_id = ids.get("trakt")
            if not trakt_id:
                continue
            title = media_obj.get("title", "Untitled")
            match = next((i for i in existing_items if i.get("traktId") == trakt_id or i.get("title", "").lower() == title.lower()), None)
            v_type = "movie" if mtype == "movie" else _classify_trakt_show_type(media_obj, match=match)
            genres = [g.title() for g in (media_obj.get("genres") or [])]
            if (media_obj.get("country") or "").lower() == "kr" and "K-Drama" not in genres:
                genres.insert(0, "K-Drama")

            if not any(b.get("traktId") == trakt_id for b in batch):
                batch.append({
                    **(match or {}),
                    "id": match["id"] if match else f"trakt-{v_type}-{trakt_id}",
                    "type": v_type,
                    "traktId": trakt_id,
                    "tmdbId": ids.get("tmdb") or (match.get("tmdbId") if match else None),
                    "imdbId": ids.get("imdb") or (match.get("imdbId") if match else None),
                    "title": match["title"] if (match and match.get("title")) else title,
                    "altTitles": match.get("altTitles", "") if match else "",
                    "thumbnail": match.get("thumbnail", "") if match else "",
                    "status": match.get("status") if match else "Plan to Watch",
                    "progress": int(match.get("progress") or 0) if match else 0,
                    "total": int(media_obj.get("aired_episodes") or (match.get("total") if match else 0) or 0),
                    "genres": genres or (match.get("genres", []) if match else []),
                    "description": media_obj.get("overview") or (match.get("description", "") if match else ""),
                    "is_shared": bool(match.get("is_shared", False)) if match else False,
                    "season_year": int(media_obj.get("year") or (match.get("season_year") if match else 0) or 0),
                })
    except Exception as e:
        log_error("TRAKT_PULL_WATCHLIST", "Failed pulling watchlist", str(e), user_id=user_id)

    if dry_run:
        return _compute_pull_dry_run(existing_items, batch, "Trakt.tv")

    snap_id = save_items_batch(user_id, batch, source="api", snapshot_label="Trakt Pull")
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "Trakt Pull Complete",
        f"Synced {len(batch)} titles from Trakt.tv (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(batch), "snapshot_id": snap_id}


def push_to_trakt(user_id, items, override_token=None, dry_run=False):
    token = _resolve_active_token(user_id, "trakt", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "trakt")
    if not token or not client_id:
        raise ValueError("Trakt OAuth not connected.")

    watchlist_movies, watchlist_shows = [], []
    history_movies, history_shows = [], []
    skipped, failed, local_only_skipped = 0, 0, 0

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        v_type = item.get("type", "tv")
        if v_type in ("manga", "novel"):
            skipped += 1
            continue
        ids = {}
        if item.get("traktId"):
            ids["trakt"] = int(item["traktId"])
        if item.get("tmdbId"):
            ids["tmdb"] = int(item["tmdbId"])
        if item.get("imdbId"):
            ids["imdb"] = item["imdbId"]

        entry = {"title": item.get("title")}
        if ids:
            entry["ids"] = ids

        st = item.get("status", "Watching")
        if st in ("Plan to Watch", "Plan to Read", "To Review", "Watching", "Caught Up", "On Hold"):
            (watchlist_movies if v_type == "movie" else watchlist_shows).append(entry)
        elif st == "Completed":
            (history_movies if v_type == "movie" else history_shows).append(entry)
        else:
            skipped += 1

    if dry_run:
        would_sync = len(watchlist_movies) + len(watchlist_shows) + len(history_movies) + len(history_shows)
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "Trakt.tv",
            "would_sync_count": would_sync,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": (watchlist_movies + watchlist_shows + history_movies + history_shows)[:12],
        }

    synced = 0
    if watchlist_movies or watchlist_shows:
        try:
            _trakt_request_with_refresh(
                user_id,
                "https://api.trakt.tv/sync/watchlist",
                "POST",
                token=token,
                client_id=client_id,
                json_body={"movies": watchlist_movies, "shows": watchlist_shows},
            )
            synced += len(watchlist_movies) + len(watchlist_shows)
        except Exception as e:
            failed += len(watchlist_movies) + len(watchlist_shows)
            log_error("TRAKT_PUSH_WATCHLIST", "Failed pushing Trakt watchlist", str(e), user_id=user_id)

    if history_movies or history_shows:
        try:
            _trakt_request_with_refresh(
                user_id,
                "https://api.trakt.tv/sync/history",
                "POST",
                token=_resolve_active_token(user_id, "trakt", override_token),
                client_id=client_id,
                json_body={"movies": history_movies, "shows": history_shows},
            )
            synced += len(history_movies) + len(history_shows)
        except Exception as e:
            failed += len(history_movies) + len(history_shows)
            log_error("TRAKT_PUSH_HISTORY", "Failed pushing Trakt history", str(e), user_id=user_id)

    if len(items) > 1:
        add_user_notification(
            user_id,
            "Trakt Push Summary",
            f"Synced {synced} titles. Skipped: {skipped} (Local-only excluded: {local_only_skipped}), Failed: {failed}.",
            badge="SYNC",
        )
    return {"synced": synced, "skipped": skipped, "failed": failed, "local_only_excluded": local_only_skipped}


# ==============================================================================
# CENTRAL CATALOG PREFETCHER (WITH SEASONAL METADATA & MARVEL/DC SUPERHEROES)
# ==============================================================================
def _prefetch_superhero_movies_and_shows():
    superhero_items = []
    movie_queries = [
        ("Avengers", "Marvel"),
        ("Spider-Man", "Marvel"),
        ("Deadpool", "Marvel"),
        ("Guardians of the Galaxy", "Marvel"),
        ("Batman", "DC"),
        ("Superman", "DC"),
        ("Justice League", "DC"),
        ("Wonder Woman", "DC"),
    ]
    for q_term, universe in movie_queries:
        try:
            url = f"https://itunes.apple.com/search?term={urllib.parse.quote(q_term)}&media=movie&limit=4"
            data = http_json_request(url, "GET", timeout=10, max_retries=1)
            for m in data.get("results", []):
                title = m.get("trackName") or ""
                if not title:
                    continue
                thumb = (m.get("artworkUrl100") or "").replace("100x100bb", "400x600bb")
                p_genre = m.get("primaryGenreName") or "Action"
                year_str = (m.get("releaseDate") or "")[:4]
                superhero_items.append({
                    "catalog_key": f"hero-movie-{_normalize_title(title)[:35]}",
                    "type": "movie",
                    "title": title,
                    "altTitles": f"{universe} • {year_str}".strip(" •"),
                    "thumbnail": thumb,
                    "total": 1,
                    "genres": [p_genre, "Superhero", universe],
                    "description": m.get("longDescription") or m.get("shortDescription") or "",
                    "release_status": "FINISHED",
                    "season_year": int(year_str) if year_str.isdigit() else 0,
                    "mean_score": 82,
                })
            time.sleep(0.25)
        except Exception:
            pass

    tv_queries = [
        ("Daredevil", "Marvel"),
        ("Loki", "Marvel"),
        ("WandaVision", "Marvel"),
        ("Moon Knight", "Marvel"),
        ("X-Men '97", "Marvel"),
        ("The Penguin", "DC"),
        ("Peacemaker", "DC"),
        ("The Flash", "DC"),
        ("Superman & Lois", "DC"),
        ("Smallville", "DC"),
        ("The Boys", "Superhero"),
        ("Invincible", "Superhero"),
    ]
    for q_term, universe in tv_queries:
        try:
            url = f"https://api.tvmaze.com/search/shows?q={urllib.parse.quote(q_term)}"
            data = http_json_request(url, "GET", timeout=10, max_retries=1)
            for row in (data if isinstance(data, list) else [])[:2]:
                show = row.get("show") or {}
                title = show.get("name") or ""
                if not title:
                    continue
                img = (show.get("image") or {}).get("original") or (show.get("image") or {}).get("medium") or ""
                summary = (show.get("summary") or "").replace("<p>", "").replace("</p>", "").replace("<b>", "").replace("</b>", "")
                year_str = (show.get("premiered") or "")[:4]
                genres = list(show.get("genres") or [])
                for tag in ["Superhero", universe]:
                    if tag and tag not in genres:
                        genres.append(tag)
                rating_val = int(float((show.get("rating") or {}).get("average") or 8.0) * 10)
                superhero_items.append({
                    "catalog_key": f"hero-tv-{show.get('id') or _normalize_title(title)[:35]}",
                    "type": "tv",
                    "title": title,
                    "altTitles": f"{universe} • {year_str}".strip(" •"),
                    "thumbnail": img,
                    "total": 0,
                    "genres": genres,
                    "description": summary,
                    "imdbId": (show.get("externals") or {}).get("imdb"),
                    "release_status": "RELEASING" if (show.get("status") or "").lower() == "running" else "FINISHED",
                    "season_year": int(year_str) if year_str.isdigit() else 0,
                    "mean_score": rating_val,
                })
            time.sleep(0.25)
        except Exception:
            pass

    return superhero_items


def prefetch_central_catalog(pages=2):
    query = """
    query ($page: Int, $type: MediaType, $format: MediaFormat, $sort: [MediaSort], $genreIn: [String]) {
        Page(page: $page, perPage: 45) {
            media(type: $type, format: $format, sort: $sort, genre_in: $genreIn, isAdult: false) {
                id idMal format
                title { english romaji native }
                coverImage { large }
                episodes chapters volumes status season seasonYear meanScore genres description
                nextAiringEpisode { episode airingAt }
            }
        }
    }
    """
    preferred_genres = ["Action", "Adventure", "Fantasy", "Comedy", "Romance", "Sci-Fi", "Slice of Life", "Shounen", "Shoujo"]
    catalog_batch = []

    jobs = [
        ("ANIME", None, "anime", ["TRENDING_DESC", "POPULARITY_DESC"], preferred_genres, pages),
        ("MANGA", "MANGA", "manga", ["TRENDING_DESC", "POPULARITY_DESC"], preferred_genres, pages),
        ("MANGA", "NOVEL", "novel", ["POPULARITY_DESC", "SCORE_DESC"], preferred_genres, max(1, pages - 1)),
    ]

    for mtype, mformat, item_type, sort_mode, g_list, max_p in jobs:
        for page_num in range(1, max_p + 1):
            try:
                variables = {"page": page_num, "type": mtype, "sort": sort_mode, "genreIn": g_list}
                if mformat:
                    variables["format"] = mformat
                res = http_json_request(
                    "https://graphql.anilist.co",
                    "POST",
                    json_body={"query": query, "variables": variables},
                )
                media_list = (res.get("data") or {}).get("Page", {}).get("media") or []
                if not media_list:
                    break
                for m in media_list:
                    t_obj = m.get("title") or {}
                    primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or "Untitled"
                    alts = [t for t in [t_obj.get("romaji"), t_obj.get("native"), t_obj.get("english")] if t and t != primary]
                    next_air = m.get("nextAiringEpisode") or {}
                    genres = m.get("genres") or []
                    resolved_type = "novel" if (m.get("format") == "NOVEL" or item_type == "novel") else item_type
                    total_units = m.get("episodes") if resolved_type == "anime" else (m.get("chapters") or m.get("volumes"))

                    catalog_batch.append({
                        "catalog_key": f"anilist-{resolved_type}-{m['id']}",
                        "type": resolved_type,
                        "anilistId": m["id"],
                        "malId": m.get("idMal"),
                        "title": primary,
                        "altTitles": " | ".join(sorted(list(set(alts)))),
                        "thumbnail": (m.get("coverImage") or {}).get("large") or "",
                        "total": int(total_units or 0),
                        "genres": genres,
                        "description": m.get("description") or "",
                        "release_status": m.get("status") or "",
                        "next_airing_ep": int(next_air.get("episode") or 0),
                        "next_airing_at": int(next_air.get("airingAt") or 0),
                        "release_season": str(m.get("season") or "").upper(),
                        "season_year": int(m.get("seasonYear") or 0),
                        "mean_score": int(m.get("meanScore") or 0),
                    })
                time.sleep(0.95)
            except Exception as e:
                log_error("CATALOG_PREFETCH", f"Prefetch warning on {item_type} p.{page_num}", str(e))
                break

    catalog_batch.extend(_prefetch_superhero_movies_and_shows())
    return upsert_catalog_items(catalog_batch)


def search_metadata(user_id, query_str, media_type):
    media_type = "tv" if str(media_type or "").lower() == "kdrama" else str(media_type or "anime").lower()
    local_hits = search_local_catalog(query_str, media_type, limit=8, exclude_user_id=user_id)
    q_enc = urllib.parse.quote(query_str)
    results = list(local_hits)

    user_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    owned_titles = {_normalize_title(i["title"]) for i in user_items if i.get("title")}
    owned_anilist = {int(i["anilistId"]) for i in user_items if i.get("anilistId")}

    if media_type in ("anime", "manga", "novel"):
        try:
            ani_type = "ANIME" if media_type == "anime" else "MANGA"
            ani_q = """
            query ($s: String, $t: MediaType, $f: MediaFormat) {
                Page(page: 1, perPage: 8) {
                    media(search: $s, type: $t, format: $f, isAdult: false) {
                        id idMal format
                        title { english romaji native }
                        coverImage { large }
                        episodes chapters volumes status season seasonYear meanScore genres description
                    }
                }
            }
            """
            vars_q = {"s": query_str, "t": ani_type}
            if media_type == "novel":
                vars_q["f"] = "NOVEL"
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={"query": ani_q, "variables": vars_q},
                user_id=user_id,
            )
            fresh = []
            for m in (res.get("data") or {}).get("Page", {}).get("media") or []:
                t_obj = m.get("title") or {}
                primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or "Untitled"
                alts = [t for t in [t_obj.get("romaji"), t_obj.get("native"), t_obj.get("english")] if t and t != primary]
                r_type = "novel" if (m.get("format") == "NOVEL" or media_type == "novel") else media_type
                item_obj = {
                    "catalog_key": f"anilist-{r_type}-{m['id']}",
                    "type": r_type,
                    "anilistId": m["id"],
                    "malId": m.get("idMal"),
                    "title": primary,
                    "altTitles": " | ".join(sorted(list(set(alts)))),
                    "thumbnail": (m.get("coverImage") or {}).get("large") or "",
                    "total": int((m.get("episodes") if r_type == "anime" else (m.get("chapters") or m.get("volumes"))) or 0),
                    "genres": m.get("genres") or [],
                    "description": m.get("description") or "",
                    "release_status": m.get("status") or "",
                    "release_season": str(m.get("season") or "").upper(),
                    "season_year": int(m.get("seasonYear") or 0),
                    "mean_score": int(m.get("meanScore") or 0),
                }
                fresh.append(item_obj)
            if fresh:
                upsert_catalog_items(fresh)
                for f_it in fresh:
                    if f_it["anilistId"] not in owned_anilist and _normalize_title(f_it["title"]) not in owned_titles:
                        results.append(f_it)
            return results[:18]
        except Exception:
            pass

    simkl_cid, _ = get_effective_oauth_creds(user_id, "simkl")
    if simkl_cid and media_type in ("movie", "tv", "anime"):
        simkl_type = "movies" if media_type == "movie" else ("anime" if media_type == "anime" else "tv")
        try:
            url = f"https://api.simkl.com/search/{simkl_type}?q={q_enc}&extended=full&client_id={simkl_cid}"
            data = http_json_request(url, "GET", user_id=user_id)
            fresh = []
            for item in (data if isinstance(data, list) else [])[:8]:
                ids = item.get("ids") or {}
                poster = item.get("poster")
                fresh.append({
                    "type": media_type,
                    "title": item.get("title") or "Untitled",
                    "altTitles": f"Year: {item.get('year')}" if item.get("year") else "",
                    "thumbnail": f"https://simkl.in/posters/{poster}_m.jpg" if poster else "",
                    "total": int(item.get("ep_count") or (1 if media_type == "movie" else 0)),
                    "genres": [],
                    "description": item.get("overview") or "",
                    "simklId": ids.get("simkl_id") or ids.get("simkl"),
                    "tmdbId": ids.get("tmdb"),
                    "imdbId": ids.get("imdb"),
                    "season_year": int(item.get("year") or 0),
                })
            if fresh:
                upsert_catalog_items(fresh)
                for f_it in fresh:
                    if _normalize_title(f_it["title"]) not in owned_titles:
                        results.append(f_it)
                return results[:18]
        except Exception:
            pass

    if media_type == "movie":
        try:
            url = f"https://itunes.apple.com/search?term={q_enc}&media=movie&limit=6"
            data = http_json_request(url, "GET", user_id=user_id)
            fresh = []
            for m in data.get("results", []):
                thumb = (m.get("artworkUrl100") or "").replace("100x100bb", "400x600bb")
                genre = m.get("primaryGenreName")
                fresh.append({
                    "type": "movie",
                    "title": m.get("trackName") or "Untitled",
                    "altTitles": m.get("releaseDate", "")[:4],
                    "thumbnail": thumb,
                    "total": 1,
                    "genres": [genre] if genre else ["Movie"],
                    "description": m.get("longDescription") or m.get("shortDescription") or "",
                })
            upsert_catalog_items(fresh)
            for f_it in fresh:
                if _normalize_title(f_it["title"]) not in owned_titles:
                    results.append(f_it)
        except Exception:
            pass
    else:
        try:
            url = f"https://api.tvmaze.com/search/shows?q={q_enc}"
            data = http_json_request(url, "GET", user_id=user_id)
            fresh = []
            for row in (data if isinstance(data, list) else [])[:8]:
                show = row.get("show") or {}
                img = (show.get("image") or {}).get("original") or (show.get("image") or {}).get("medium") or ""
                summary = (show.get("summary") or "").replace("<p>", "").replace("</p>", "").replace("<b>", "").replace("</b>", "")
                country = ((show.get("network") or {}).get("country") or {}).get("code") or ""
                genres = list(show.get("genres") or [])
                if country == "KR" and "K-Drama" not in genres:
                    genres.insert(0, "K-Drama")
                fresh.append({
                    "type": "tv",
                    "title": show.get("name") or "Untitled",
                    "altTitles": f"{show.get('premiered', '')[:4]} • {country}".strip(" •"),
                    "thumbnail": img,
                    "total": 16 if country == "KR" else 0,
                    "genres": genres,
                    "description": summary,
                    "imdbId": (show.get("externals") or {}).get("imdb"),
                })
            upsert_catalog_items(fresh)
            for f_it in fresh:
                if _normalize_title(f_it["title"]) not in owned_titles:
                    results.append(f_it)
        except Exception:
            pass

    return results[:18]


# ==============================================================================
# SMART RELEASE CALENDAR, SEQUEL REMINDERS & STALLED-ITEM NUDGES (>60 DAYS)
# ==============================================================================
def _build_external_urls(mtype, anilist_id=None, mal_id=None, title=""):
    media_path = "manga" if mtype in ("manga", "novel") else "anime"
    q_title = urllib.parse.quote(title or "")
    anilist_url = f"https://anilist.co/{media_path}/{anilist_id}" if anilist_id else f"https://anilist.co/search/{media_path}?search={q_title}"
    mal_url = f"https://myanimelist.net/{media_path}/{mal_id}" if mal_id else f"https://myanimelist.net/{media_path}.php?q={q_title}"
    return anilist_url, mal_url


def get_release_calendar_and_alerts(user_id):
    items = get_all_items(user_id, include_archived=False, include_trashed=False)
    all_user_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    reminder_states = get_user_reminder_states(user_id)
    now_ts = int(time.time())
    today_dt = datetime.now()
    days_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Upcoming / TBA"]
    calendar_by_day = {d: [] for d in days_order}
    alerts = []
    seen_alert_keys = set()

    vault_by_anilist = {int(i["anilistId"]): i for i in all_user_items if i.get("anilistId")}
    vault_by_mal = {int(i["malId"]): i for i in all_user_items if i.get("malId")}
    vault_by_title = {_normalize_title(i["title"]): i for i in all_user_items if i.get("title")}

    for item in items:
        next_at = int(item.get("next_airing_at") or 0)
        next_ep = int(item.get("next_airing_ep") or 0)
        rel_st = item.get("release_status") or ""
        st = item.get("status") or ""
        mtype = item.get("type") or "anime"
        prog = int(item.get("progress") or 0)

        # 1. Populate Weekly Release Calendar & Airing Reminders
        if st in ("Watching", "Reading", "Caught Up", "Plan to Watch", "Plan to Read") and (next_at > 0 or rel_st in ("RELEASING", "NOT_YET_RELEASED")):
            day_key = item.get("airing_day") if item.get("airing_day") in calendar_by_day else "Upcoming / TBA"
            calendar_by_day[day_key].append({
                "id": item["id"],
                "title": item["title"],
                "type": mtype,
                "thumbnail": item.get("thumbnail", ""),
                "status": st,
                "progress": prog,
                "total": item.get("total", 0),
                "nextEp": next_ep or (prog + 1),
                "airingAt": next_at,
                "releaseStatus": rel_st,
                "releaseSeason": item.get("release_season") or "",
                "seasonYear": item.get("season_year") or "",
            })

            is_airing_soon = next_at > now_ts and (next_at - now_ts) <= 7 * 86400
            if rel_st == "RELEASING" or is_airing_soon:
                rem_key = f"airing-{item['id']}-ep{next_ep or (prog + 1)}"
                if reminder_states.get(rem_key) != "dismissed" and rem_key not in seen_alert_keys:
                    seen_alert_keys.add(rem_key)
                    ani_url, mal_url = _build_external_urls(mtype, item.get("anilistId"), item.get("malId"), item["title"])

                    if next_at > now_ts:
                        hours_left = max(1, int((next_at - now_ts) // 3600))
                        time_str = f"in {hours_left // 24}d {hours_left % 24}h" if hours_left >= 24 else f"in {hours_left}h"
                        badge_txt = f"Airing • Ep {next_ep} {time_str}"
                        msg_txt = f"Currently airing in your list ({st}) — Ep {next_ep} airs {time_str} ({day_key})."
                    else:
                        badge_txt = "Airing Now • In Your List"
                        msg_txt = f"Currently airing in your list ({st} • Progress: {prog}/{item.get('total') or '?'})."

                    if next_ep > 1 and prog < (next_ep - 1):
                        behind_cnt = (next_ep - 1) - prog
                        msg_txt = f"▶️ {behind_cnt} aired ep(s) ready to watch! " + msg_txt

                    alerts.append({
                        "reminderKey": rem_key,
                        "kind": "airing",
                        "inList": True,
                        "canAdd": False,
                        "isChecked": reminder_states.get(rem_key) == "checked",
                        "itemId": item["id"],
                        "anilistId": item.get("anilistId"),
                        "malId": item.get("malId"),
                        "anilistUrl": ani_url,
                        "malUrl": mal_url,
                        "title": item["title"],
                        "type": mtype,
                        "thumbnail": item.get("thumbnail", ""),
                        "badge": badge_txt,
                        "message": msg_txt,
                        "airingAt": next_at or (now_ts + 86400),
                    })

        # 2. Smart Sequel Detection
        if item.get("sequel_alert"):
            try:
                seq = json.loads(item["sequel_alert"])
                if seq and seq.get("title"):
                    seq_ani_id = int(seq["anilistId"]) if seq.get("anilistId") else None
                    seq_mal_id = int(seq["malId"]) if seq.get("malId") else None
                    seq_norm_title = _normalize_title(seq["title"])
                    seq_status = seq.get("status") or "UPCOMING"
                    seq_next_at = int(seq.get("airingAt") or 0)
                    seq_next_ep = int(seq.get("nextEp") or 1)

                    existing_seq_item = (
                        (vault_by_anilist.get(seq_ani_id) if seq_ani_id else None)
                        or (vault_by_mal.get(seq_mal_id) if seq_mal_id else None)
                        or vault_by_title.get(seq_norm_title)
                    )

                    ani_url, mal_url = _build_external_urls(mtype, seq_ani_id, seq_mal_id, seq["title"])

                    if existing_seq_item:
                        if seq_status == "RELEASING":
                            rem_key = f"airing-{existing_seq_item['id']}-ep{seq_next_ep}"
                            if reminder_states.get(rem_key) != "dismissed" and rem_key not in seen_alert_keys:
                                seen_alert_keys.add(rem_key)
                                alerts.append({
                                    "reminderKey": rem_key,
                                    "kind": "airing",
                                    "inList": True,
                                    "canAdd": False,
                                    "isChecked": reminder_states.get(rem_key) == "checked",
                                    "itemId": existing_seq_item["id"],
                                    "anilistId": seq_ani_id,
                                    "malId": seq_mal_id,
                                    "anilistUrl": ani_url,
                                    "malUrl": mal_url,
                                    "title": existing_seq_item["title"],
                                    "type": mtype,
                                    "thumbnail": existing_seq_item.get("thumbnail") or item.get("thumbnail", ""),
                                    "badge": "New Season Airing • In List",
                                    "message": f"Sequel to '{item['title']}' is currently airing in your list ({existing_seq_item.get('status')})!",
                                    "airingAt": seq_next_at or now_ts,
                                })
                    else:
                        rem_key = f"sequel-{seq_ani_id or seq_mal_id or seq_norm_title}"
                        rem_state = reminder_states.get(rem_key, "")
                        if rem_state != "dismissed" and rem_key not in seen_alert_keys:
                            seen_alert_keys.add(rem_key)
                            is_checked = (rem_state == "checked")
                            status_label = "Airing Now" if seq_status == "RELEASING" else "Upcoming / Announced"
                            if seq_next_at > now_ts:
                                hours_left = max(1, int((seq_next_at - now_ts) // 3600))
                                t_str = f"in {hours_left // 24}d {hours_left % 24}h" if hours_left >= 24 else f"in {hours_left}h"
                                status_label += f" (Ep {seq_next_ep} {t_str})"

                            alerts.append({
                                "reminderKey": rem_key,
                                "kind": "sequel",
                                "inList": False,
                                "canAdd": not is_checked,
                                "isChecked": is_checked,
                                "itemId": item["id"],
                                "parentTitle": item["title"],
                                "anilistId": seq_ani_id,
                                "malId": seq_mal_id,
                                "anilistUrl": ani_url,
                                "malUrl": mal_url,
                                "title": seq["title"],
                                "type": mtype,
                                "thumbnail": item.get("thumbnail", ""),
                                "badge": f"New Season • {'Airing Now' if seq_status == 'RELEASING' else 'Upcoming'}",
                                "message": f"New season for '{item['title']}' is {status_label}! Not in your list yet.",
                                "airingAt": seq_next_at or 9999999999,
                            })
            except Exception as e:
                log_error("SEQUEL_ALERT_PARSE", f"Could not parse sequel_alert for {item.get('id')}", str(e), user_id=user_id)

        # 3. Stalled-Item Nudge Detection (>60 Days Since Last Consumed)
        if st in ("Watching", "Reading") and prog > 0:
            last_date_str = (item.get("last_consumed_at") or item.get("updated_at") or "")[:10]
            if len(last_date_str) == 10:
                try:
                    last_dt = datetime.strptime(last_date_str, "%Y-%m-%d")
                    inactive_days = (today_dt - last_dt).days
                    if inactive_days >= 60:
                        rem_key = f"stalled-{item['id']}-{last_date_str}"
                        if reminder_states.get(rem_key) != "dismissed" and rem_key not in seen_alert_keys:
                            seen_alert_keys.add(rem_key)
                            ani_url, mal_url = _build_external_urls(mtype, item.get("anilistId"), item.get("malId"), item["title"])
                            alerts.append({
                                "reminderKey": rem_key,
                                "kind": "stalled",
                                "inList": True,
                                "canAdd": False,
                                "isChecked": reminder_states.get(rem_key) == "checked",
                                "itemId": item["id"],
                                "anilistUrl": ani_url,
                                "malUrl": mal_url,
                                "title": item["title"],
                                "type": mtype,
                                "thumbnail": item.get("thumbnail", ""),
                                "badge": f"💤 Stalled • {inactive_days}d Inactive",
                                "message": f"Untouched since {last_date_str} (at {prog}/{item.get('total') or '?'}). Want to Snooze/Archive or move to On Hold?",
                                "airingAt": 9999999998,
                            })
                except Exception:
                    pass

    alerts.sort(key=lambda x: (0 if x["kind"] == "sequel" else (1 if x["kind"] == "airing" else 2), x.get("airingAt") or 9999999999))
    return {
        "calendar": calendar_by_day,
        "alerts": alerts[:40],
    }