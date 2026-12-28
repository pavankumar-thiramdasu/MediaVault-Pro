import hashlib
import json
import base64
import secrets
import urllib.parse
import urllib.request
import urllib.error

from db import (
    get_all_items,
    save_item,
    save_items_batch,
    get_user_settings,
    update_user_settings,
    get_server_oauth_config,
    DEFAULT_MAL_CLIENT_ID,
)

# Tracks active OAuth states -> { state_str: { user_id, provider, verifier, redirect_uri } }
PENDING_OAUTH_STATES = {}
FALLBACK_PKCE_VERIFIER = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("utf-8")
LAST_OAUTH_USER_ID = "user-admin"
LAST_OAUTH_PROVIDER = "mal"

def http_json_request(url, method="GET", headers=None, json_body=None, form_body=None):
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "MediaVaultPro/4.0",
        **(headers or {}),
    }
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    elif form_body is not None:
        data = urllib.parse.urlencode(form_body).encode("utf-8")
        req_headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        print(f"\n========== TRAKT ERROR ==========")
        print(f"URL: {url}")
        print(f"Status: {e.code}")
        print(f"Headers sent: {dict(req.headers)}")
        print(f"Response body: {err_body}")
        print(f"=================================\n")
        raise Exception(f"Trakt HTTP {e.code}: {err_body}") from e


def get_effective_oauth_creds(user_id, provider):
    """
    Uses Server-Wide Admin OAuth App credentials by default so regular users
    never have to create API keys, while allowing per-user overrides if set.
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


# ==============================================================================
# 1-CLICK OAUTH START & CALLBACK EXCHANGE (ANILIST, MAL, SIMKL, TRAKT)
# ==============================================================================
def build_oauth_authorize_url(user_id, provider, base_url):
    global LAST_OAUTH_USER_ID, LAST_OAUTH_PROVIDER
    LAST_OAUTH_USER_ID = user_id
    LAST_OAUTH_PROVIDER = provider

    client_id, _ = get_effective_oauth_creds(user_id, provider)
    if not client_id:
        return None, f"Missing {provider.upper()} Client ID. Ask Admin to set it once in OAuth App Setup."

    state = f"{provider}_{secrets.token_urlsafe(16)}"
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("utf-8")

    # Use /index.html for MAL compatibility with existing registered Redirect URIs,
    # and /api/oauth/callback/<provider> for AniList, Simkl, and Trakt
    if provider == "mal":
        redirect_uri = f"{base_url}/index.html"
    else:
        redirect_uri = f"{base_url}/api/oauth/callback/{provider}"

    PENDING_OAUTH_STATES[state] = {
        "user_id": user_id,
        "provider": provider,
        "verifier": verifier,
        "redirect_uri": redirect_uri,
    }

    if provider == "mal":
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
            "scope": "public",  # Ensure scope is passed if required by your Simkl app settings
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
        return f"https://auth.trakt.tv/oauth/authorize?{urllib.parse.urlencode(params)}", None
    
    return None, f"Unsupported OAuth provider: {provider}"


def handle_oauth_callback(code, state="", provider_hint=None, base_url="http://localhost:8080"):
    """Exchanges the temporary OAuth `code` for the user's personal `access_token`."""
    state_info = PENDING_OAUTH_STATES.pop(state, None)
    if state_info:
        user_id = state_info["user_id"]
        provider = state_info["provider"]
        verifier = state_info["verifier"]
        redirect_uri = state_info["redirect_uri"]
    else:
        user_id = LAST_OAUTH_USER_ID or "user-admin"
        provider = provider_hint or LAST_OAUTH_PROVIDER or "mal"
        verifier = FALLBACK_PKCE_VERIFIER
        redirect_uri = f"{base_url}/index.html" if provider == "mal" else f"{base_url}/api/oauth/callback/{provider}"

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
            token_data = http_json_request("https://myanimelist.net/v1/oauth2/token", "POST", form_body=form)

        elif provider == "anilist":
            payload = {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            }
            token_data = http_json_request("https://anilist.co/api/v2/oauth/token", "POST", json_body=payload)

        elif provider == "simkl":
            payload = {
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            }
            token_data = http_json_request("https://api.simkl.com/oauth2/token", "POST", json_body=payload)

        elif provider == "trakt":
            payload = {
                "code": code,
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            }
            token_data = http_json_request("https://auth.trakt.tv/oauth/token", "POST", json_body=payload)

        else:
            return False, provider, "Unknown provider"

        access_token = token_data.get("access_token")
        if not access_token:
            return False, provider, f"No access_token returned: {token_data}"

        to_save = {f"{provider}_access_token": access_token}
        if token_data.get("refresh_token"):
            to_save[f"{provider}_refresh_token"] = token_data["refresh_token"]
        update_user_settings(user_id, to_save)
        return True, provider, None

    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore")
        print(f"[{provider.upper()} OAuth Error] HTTP {e.code}: {err_msg}")
        return False, provider, f"HTTP {e.code}: {err_msg}"
    except Exception as e:
        print(f"[{provider.upper()} OAuth Exception] {e}")
        return False, provider, str(e)


# ==============================================================================
# ANILIST BACKEND PULL & PUSH
# ==============================================================================
def pull_from_anilist(user_id, override_token=None):
    token = override_token or get_user_settings(user_id).get("anilist_access_token", "")
    if not token:
        raise ValueError("Not connected to AniList. Click '1-Click Connect AniList' first.")

    headers = {"Authorization": f"Bearer {token}"}
    viewer_res = http_json_request(
        "https://graphql.anilist.co",
        "POST",
        headers=headers,
        json_body={"query": "query { Viewer { id name } }"},
    )
    anilist_uid = viewer_res.get("data", {}).get("Viewer", {}).get("id")
    if not anilist_uid:
        raise ValueError("Invalid or expired AniList OAuth token.")

    list_query = """
    query ($userId: Int, $type: MediaType) {
        MediaListCollection(userId: $userId, type: $type) {
            lists {
                entries {
                    status progress
                    media {
                        id idMal
                        title { english romaji native }
                        coverImage { large }
                        episodes chapters status genres description
                    }
                }
            }
        }
    }
    """
    existing_items = get_all_items(user_id)
    synced_batch = []

    for mtype in ["ANIME", "MANGA"]:
        res = http_json_request(
            "https://graphql.anilist.co",
            "POST",
            headers=headers,
            json_body={"query": list_query, "variables": {"userId": anilist_uid, "type": mtype}},
        )
        lists = res.get("data", {}).get("MediaListCollection", {}).get("lists", [])
        item_type = "anime" if mtype == "ANIME" else "manga"

        for lst in lists:
            for e in lst.get("entries", []):
                m = e.get("media") or {}
                if not m:
                    continue
                t_obj = m.get("title") or {}
                primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or "Untitled"
                match = next(
                    (i for i in existing_items if i.get("anilistId") == m.get("id") or (m.get("idMal") and i.get("malId") == m.get("idMal"))),
                    None,
                )
                final_title = match["title"] if (match and match.get("title")) else primary

                alt_set = set()
                if match and match.get("altTitles"):
                    for part in match["altTitles"].split("|"):
                        if part.strip():
                            alt_set.add(part.strip())
                for cand in [t_obj.get("romaji"), t_obj.get("native"), t_obj.get("english")]:
                    if cand and cand.strip() and cand.strip().lower() != final_title.lower():
                        alt_set.add(cand.strip())

                raw_st = e.get("status", "")
                mapped_st = "Watching" if item_type == "anime" else "Reading"
                if raw_st == "COMPLETED":
                    mapped_st = "Completed"
                elif raw_st == "PAUSED":
                    mapped_st = "On Hold"
                elif raw_st == "DROPPED":
                    mapped_st = "Dropped"
                elif raw_st == "PLANNING":
                    mapped_st = "Plan to Watch" if item_type == "anime" else "Plan to Read"

                synced_batch.append({
                    **(match or {}),
                    "id": match["id"] if match else f"anilist-{m['id']}",
                    "anilistId": m["id"],
                    "malId": m.get("idMal") or (match.get("malId") if match else None),
                    "type": item_type,
                    "title": final_title,
                    "altTitles": " | ".join(sorted(alt_set)),
                    "thumbnail": (m.get("coverImage") or {}).get("large") or (match.get("thumbnail", "") if match else ""),
                    "status": mapped_st,
                    "progress": int(e.get("progress") or 0),
                    "total": int((m.get("episodes") if item_type == "anime" else m.get("chapters")) or (match.get("total") if match else 0) or 0),
                    "genres": m.get("genres") or (match.get("genres") if match else []),
                    "description": m.get("description") or (match.get("description", "") if match else ""),
                    "is_shared": bool(match.get("is_shared", False)) if match else False,
                })

    save_items_batch(user_id, synced_batch)
    return len(synced_batch)


# ==============================================================================
# MYANIMELIST (MAL) PULL & PUSH
# ==============================================================================
def pull_from_mal(user_id, override_token=None):
    token = override_token or get_user_settings(user_id).get("mal_access_token", "")
    if not token:
        raise ValueError("Missing MAL Access Token. Click '1-Click Connect MAL' first.")

    headers = {"Authorization": f"Bearer {token}"}
    existing_items = get_all_items(user_id)
    batch_to_save = []

    for mtype in ["anime", "manga"]:
        endpoint = (
            f"https://api.myanimelist.net/v2/users/@me/{mtype}list?"
            f"fields=list_status,num_episodes,num_chapters,genres,synopsis,alternative_titles&limit=500"
        )
        res = http_json_request(endpoint, "GET", headers=headers)
        for entry in res.get("data", []):
            node = entry.get("node", {})
            st = entry.get("list_status", {})
            mal_id = node.get("id")
            mal_title = node.get("title", "Untitled")

            raw_st = st.get("status", "")
            if mtype == "anime":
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
                progress = st.get("num_chapters_read", 0)
                total = node.get("num_chapters", 0)

            alt_titles_obj = node.get("alternative_titles", {})
            alt_list = []
            if alt_titles_obj.get("en"):
                alt_list.append(alt_titles_obj["en"])
            if alt_titles_obj.get("ja"):
                alt_list.append(alt_titles_obj["ja"])
            alt_list.extend(alt_titles_obj.get("synonyms", []))

            match = next(
                (i for i in existing_items if i.get("malId") == mal_id or i.get("title", "").lower() == mal_title.lower()),
                None,
            )
            final_title = match.get("title") if (match and match.get("title")) else mal_title

            combined_alt = set()
            if match and match.get("altTitles"):
                for t in match.get("altTitles").split("|"):
                    if t.strip():
                        combined_alt.add(t.strip())
            for a in alt_list:
                if a and a.strip() and a.strip().lower() != final_title.lower():
                    combined_alt.add(a.strip())
            if mal_title.lower() != final_title.lower():
                combined_alt.add(mal_title)

            batch_to_save.append({
                **(match or {}),
                "id": match["id"] if match else f"mal-{mtype}-{mal_id}",
                "type": mtype,
                "malId": mal_id,
                "title": final_title,
                "altTitles": " | ".join(sorted(list(combined_alt))),
                "thumbnail": node.get("main_picture", {}).get("large")
                or node.get("main_picture", {}).get("medium")
                or (match.get("thumbnail", "") if match else ""),
                "status": vault_status,
                "progress": progress,
                "total": total,
                "genres": [g["name"] for g in node.get("genres", [])] if not (match and match.get("genres")) else match.get("genres"),
                "description": node.get("synopsis", "") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
            })

    save_items_batch(user_id, batch_to_save)
    return len(batch_to_save)

def push_to_mal(user_id, items, override_token=None):
    token = override_token or get_user_settings(user_id).get("mal_access_token", "")
    if not token:
        raise ValueError("Missing MAL Access Token.")

    headers = {"Authorization": f"Bearer {token}"}
    synced = 0
    for item in items:
        mtype = item.get("type", "anime")
        if mtype not in ("anime", "manga"):
            continue
        mal_id = item.get("malId")
        title = item.get("title", "")

        if not mal_id and title:
            q = urllib.parse.quote(title[:60])
            s_res = http_json_request(f"https://api.myanimelist.net/v2/{mtype}?q={q}&limit=1", "GET", headers=headers)
            nodes = s_res.get("data", [])
            if nodes:
                mal_id = nodes[0]["node"]["id"]
                item["malId"] = mal_id
                save_item(user_id, item)

        if not mal_id:
            continue

        st = item.get("status", "")
        prog = int(item.get("progress") or 0)

        if mtype == "anime":
            mal_st = {
                "Completed": "completed",
                "On Hold": "on_hold",
                "Dropped": "dropped",
                "Plan to Watch": "plan_to_watch",
                "Plan to Read": "plan_to_watch",
            }.get(st, "watching")
            form = {"status": mal_st, "num_watched_episodes": prog}
        else:
            mal_st = {
                "Completed": "completed",
                "On Hold": "on_hold",
                "Dropped": "dropped",
                "Plan to Read": "plan_to_read",
                "Plan to Watch": "plan_to_read",
            }.get(st, "reading")
            # MAL manga endpoint strictly uses 'num_chapters_read'
            form = {"status": mal_st, "num_chapters_read": prog}

        http_json_request(
            f"https://api.myanimelist.net/v2/{mtype}/{mal_id}/my_list_status",
            "PUT",
            headers=headers,
            form_body=form,
        )
        synced += 1
    return synced

# ==============================================================================
# SIMKL PULL & PUSH (ANIME, MOVIES, TV SHOWS & KOREAN DRAMAS)
# ==============================================================================

def pull_from_simkl(user_id, override_token=None):
    token = override_token or get_user_settings(user_id).get("simkl_access_token", "")
    client_id, _ = get_effective_oauth_creds(user_id, "simkl")
    if not token or not client_id:
        raise ValueError("Simkl OAuth not connected. Connect Simkl in OAuth Sync modal first.")

    headers = {
        "Authorization": f"Bearer {token}",
        "simkl-api-key": client_id,
    }
    existing_items = get_all_items(user_id)
    batch = []

    status_map = {
        "watching": "Watching",
        "completed": "Completed",
        "hold": "On Hold",
        "dropped": "Dropped",
        "plantowatch": "Plan to Watch",
    }

    for endpoint_type, key_name in [("anime", "anime"), ("movies", "movies"), ("shows", "shows")]:
        url = f"https://api.simkl.com/sync/all-items/{endpoint_type}?extended=full"
        res = http_json_request(url, "GET", headers=headers)
        entries = res.get(key_name) or []

        for entry in entries:
            media_obj = entry.get("show") or entry.get("movie") or entry.get("anime") or {}
            ids = media_obj.get("ids") or {}
            simkl_id = ids.get("simkl")
            if not simkl_id:
                continue

            title = media_obj.get("title", "Untitled")
            country = (media_obj.get("country") or "").upper()

            if endpoint_type == "movies":
                v_type = "movie"
            elif endpoint_type == "anime":
                v_type = "anime"
            else:
                v_type = "kdrama" if country == "KR" else "tv"

            raw_st = (entry.get("status") or "watching").lower()
            v_status = status_map.get(raw_st, "Watching")
            total_eps = int(media_obj.get("total_episodes") or (1 if v_type == "movie" else 0))
            watched_cnt = int(entry.get("watched_episodes_count") or (1 if (v_type == "movie" and v_status == "Completed") else 0))

            poster_hash = media_obj.get("poster")
            thumb = f"https://simkl.in/posters/{poster_hash}_m.jpg" if poster_hash else ""

            match = next(
                (i for i in existing_items if i.get("simklId") == simkl_id or (i.get("type") == v_type and i.get("title", "").lower() == title.lower())),
                None,
            )

            batch.append({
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
                "genres": media_obj.get("genres") or (match.get("genres", []) if match else []),
                "description": media_obj.get("overview") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
            })

    save_items_batch(user_id, batch)
    return len(batch)

def push_to_simkl(user_id, items, override_token=None):
    token = override_token or get_user_settings(user_id).get("simkl_access_token", "")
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
        "Completed": "completed",
        "On Hold": "hold",
        "Dropped": "dropped",
        "Plan to Watch": "plantowatch",
        "Plan to Read": "plantowatch",
    }

    movies_payload = []
    shows_payload = []
    anime_payload = []

    for item in items:
        v_type = item.get("type", "anime")
        to_status = simkl_status_map.get(item.get("status"), "watching")
        ids = {}
        if item.get("simklId"):
            ids["simkl"] = int(item["simklId"])
        if item.get("imdbId"):
            ids["imdb"] = item["imdbId"]
        if item.get("tmdbId"):
            ids["tmdb"] = int(item["tmdbId"])
        if item.get("malId"):
            ids["mal"] = int(item["malId"])

        obj = {"title": item.get("title"), "to": to_status}
        if ids:
            obj["ids"] = ids

        if v_type == "movie":
            movies_payload.append(obj)
        elif v_type == "anime":
            anime_payload.append(obj)
        else:
            shows_payload.append(obj)

    if not movies_payload and not shows_payload and not anime_payload:
        return 0

    http_json_request(
        "https://api.simkl.com/sync/add-to-list",
        "POST",
        headers=headers,
        json_body={"movies": movies_payload, "shows": shows_payload, "anime": anime_payload},
    )
    return len(movies_payload) + len(shows_payload) + len(anime_payload)


# ==============================================================================
# TRAKT.TV PULL & PUSH (MOVIES, TV SHOWS & KOREAN DRAMAS)
# ==============================================================================

def pull_from_trakt(user_id, override_token=None):
    token = override_token or get_user_settings(user_id).get("trakt_access_token", "")
    client_id, _ = get_effective_oauth_creds(user_id, "trakt")
    if not token or not client_id:
        raise ValueError("Trakt OAuth not connected.")

    # Trakt strictly requires trakt-api-version: 2 and trakt-api-key headers
    headers = {
        "Authorization": f"Bearer {token}",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
        "Content-Type": "application/json",
    }
    
    # Ensure it hits api.trakt.tv (production)
    existing_items = get_all_items(user_id)
    batch = []

    watched_shows = http_json_request("https://api.trakt.tv/sync/watched/shows?extended=full", "GET", headers=headers)
    for entry in watched_shows if isinstance(watched_shows, list) else []:
        show = entry.get("show") or {}
        ids = show.get("ids") or {}
        trakt_id = ids.get("trakt")
        if not trakt_id:
            continue
        title = show.get("title", "Untitled")
        country = (show.get("country") or "").lower()
        genres = [g.title() for g in (show.get("genres") or [])]
        v_type = "anime" if "Anime" in genres else ("kdrama" if country == "kr" else "tv")

        eps_watched = 0
        for s in entry.get("seasons") or []:
            eps_watched += len(s.get("episodes") or [])
        total_eps = int(show.get("aired_episodes") or 0)
        v_status = "Completed" if (total_eps > 0 and eps_watched >= total_eps) else "Watching"

        match = next((i for i in existing_items if i.get("traktId") == trakt_id or i.get("title", "").lower() == title.lower()), None)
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
        })

    watched_movies = http_json_request("https://api.trakt.tv/sync/watched/movies?extended=full", "GET", headers=headers)
    for entry in watched_movies if isinstance(watched_movies, list) else []:
        movie = entry.get("movie") or {}
        ids = movie.get("ids") or {}
        trakt_id = ids.get("trakt")
        if not trakt_id:
            continue
        title = movie.get("title", "Untitled")
        genres = [g.title() for g in (movie.get("genres") or [])]
        match = next((i for i in existing_items if i.get("traktId") == trakt_id or i.get("title", "").lower() == title.lower()), None)
        batch.append({
            **(match or {}),
            "id": match["id"] if match else f"trakt-movie-{trakt_id}",
            "type": "movie",
            "traktId": trakt_id,
            "tmdbId": ids.get("tmdb") or (match.get("tmdbId") if match else None),
            "imdbId": ids.get("imdb") or (match.get("imdbId") if match else None),
            "title": match["title"] if (match and match.get("title")) else title,
            "altTitles": match.get("altTitles", "") if match else "",
            "thumbnail": match.get("thumbnail", "") if match else "",
            "status": "Completed",
            "progress": 1,
            "total": 1,
            "genres": genres or (match.get("genres", []) if match else []),
            "description": movie.get("overview") or (match.get("description", "") if match else ""),
            "is_shared": bool(match.get("is_shared", False)) if match else False,
        })

    save_items_batch(user_id, batch)
    return len(batch)


def push_to_trakt(user_id, items, override_token=None):
    token = override_token or get_user_settings(user_id).get("trakt_access_token", "")
    client_id, _ = get_effective_oauth_creds(user_id, "trakt")
    if not token or not client_id:
        raise ValueError("Trakt OAuth not connected.")

    headers = {
        "Authorization": f"Bearer {token}",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
        "Content-Type": "application/json",
    }
    watchlist_movies, watchlist_shows = [], []
    history_movies, history_shows = [], []

    for item in items:
        v_type = item.get("type", "tv")
        if v_type == "manga":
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
        if st in ("Plan to Watch", "Plan to Read"):
            if v_type == "movie":
                watchlist_movies.append(entry)
            else:
                watchlist_shows.append(entry)
        elif st == "Completed":
            if v_type == "movie":
                history_movies.append(entry)
            else:
                history_shows.append(entry)

    synced = 0
    if watchlist_movies or watchlist_shows:
        http_json_request(
            "https://api.trakt.tv/sync/watchlist",
            "POST",
            headers=headers,
            json_body={"movies": watchlist_movies, "shows": watchlist_shows},
        )
        synced += len(watchlist_movies) + len(watchlist_shows)

    if history_movies or history_shows:
        http_json_request(
            "https://api.trakt.tv/sync/history",
            "POST",
            headers=headers,
            json_body={"movies": history_movies, "shows": history_shows},
        )
        synced += len(history_movies) + len(history_shows)

    return synced


# ==============================================================================
# UNIFIED METADATA AUTO-FETCH SEARCH (ANIME, MANGA, MOVIES, TV & K-DRAMA)
# ==============================================================================
def search_metadata(user_id, query_str, media_type):
    """
    Searches Simkl (if Client ID is configured) and public TVMaze/iTunes APIs
    for Movies, TV Shows, and K-Dramas so Auto-Fetch works out of the box.
    """
    q_enc = urllib.parse.quote(query_str)
    results = []

    simkl_cid, _ = get_effective_oauth_creds(user_id, "simkl")
    if simkl_cid and media_type in ("movie", "tv", "kdrama", "anime"):
        simkl_type = "movies" if media_type == "movie" else ("anime" if media_type == "anime" else "tv")
        try:
            url = f"https://api.simkl.com/search/{simkl_type}?q={q_enc}&extended=full&client_id={simkl_cid}"
            data = http_json_request(url, "GET")
            for item in (data if isinstance(data, list) else [])[:8]:
                ids = item.get("ids") or {}
                poster = item.get("poster")
                results.append({
                    "title": item.get("title") or "Untitled",
                    "altTitles": f"Year: {item.get('year')}" if item.get("year") else "",
                    "thumbnail": f"https://simkl.in/posters/{poster}_m.jpg" if poster else "",
                    "total": int(item.get("ep_count") or (1 if media_type == "movie" else 0)),
                    "genres": [],
                    "description": item.get("overview") or "",
                    "simklId": ids.get("simkl_id") or ids.get("simkl"),
                    "tmdbId": ids.get("tmdb"),
                    "imdbId": ids.get("imdb"),
                })
            if results:
                return results
        except Exception:
            pass

    # Out-of-the-box fallback for Movies (iTunes Search API) & TV/K-Dramas (TVMaze API)
    if media_type == "movie":
        try:
            url = f"https://itunes.apple.com/search?term={q_enc}&media=movie&limit=6"
            data = http_json_request(url, "GET")
            for m in data.get("results", []):
                thumb = (m.get("artworkUrl100") or "").replace("100x100bb", "400x600bb")
                genre = m.get("primaryGenreName")
                results.append({
                    "title": m.get("trackName") or "Untitled",
                    "altTitles": m.get("releaseDate", "")[:4],
                    "thumbnail": thumb,
                    "total": 1,
                    "genres": [genre] if genre else ["Movie"],
                    "description": m.get("longDescription") or m.get("shortDescription") or "",
                })
        except Exception:
            pass
    else:
        try:
            url = f"https://api.tvmaze.com/search/shows?q={q_enc}"
            data = http_json_request(url, "GET")
            for row in (data if isinstance(data, list) else [])[:8]:
                show = row.get("show") or {}
                img = (show.get("image") or {}).get("original") or (show.get("image") or {}).get("medium") or ""
                summary = (show.get("summary") or "").replace("<p>", "").replace("</p>", "").replace("<b>", "").replace("</b>", "")
                country = ((show.get("network") or {}).get("country") or {}).get("code") or ""
                genres = list(show.get("genres") or [])
                if country == "KR" and "K-Drama" not in genres:
                    genres.insert(0, "K-Drama")
                results.append({
                    "title": show.get("name") or "Untitled",
                    "altTitles": f"{show.get('premiered', '')[:4]} • {country}".strip(" •"),
                    "thumbnail": img,
                    "total": 16 if media_type == "kdrama" else 0,
                    "genres": genres,
                    "description": summary,
                    "imdbId": (show.get("externals") or {}).get("imdb"),
                })
        except Exception:
            pass

    return results