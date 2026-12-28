import json
import secrets
import base64
import urllib.parse
import urllib.request
import urllib.error

# Concurrent-safe state store: state_token -> {"user_id": str, "provider": str, "verifier": str, "redirect_uri": str}
OAUTH_STATES = {}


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
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}


def build_oauth_authorize_url(provider, user_id, server_cfg, base_url):
    state = secrets.token_urlsafe(24)
    redirect_uri = f"{base_url}/api/oauth/callback/{provider}"
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode("utf-8")

    OAUTH_STATES[state] = {
        "user_id": user_id,
        "provider": provider,
        "verifier": verifier,
        "redirect_uri": redirect_uri,
    }

    if provider == "anilist":
        cid = server_cfg.get("anilist_client_id", "").strip()
        csec = server_cfg.get("anilist_client_secret", "").strip()
        if not cid:
            return None, "Admin has not configured the AniList App Client ID yet."
        # If client_secret is configured, use standard code flow; otherwise implicit token flow
        if csec:
            params = {
                "client_id": cid,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "state": state,
            }
        else:
            params = {"client_id": cid, "response_type": "token"}
        return f"https://anilist.co/api/v2/oauth/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "mal":
        cid = server_cfg.get("mal_client_id", "").strip()
        if not cid:
            return None, "Admin has not configured the MAL Client ID yet."
        params = {
            "response_type": "code",
            "client_id": cid,
            "state": state,
            "redirect_uri": redirect_uri,
            "code_challenge": verifier,
            "code_challenge_method": "plain",
        }
        return f"https://myanimelist.net/v1/oauth2/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "trakt":
        cid = server_cfg.get("trakt_client_id", "").strip()
        if not cid:
            return None, "Admin has not configured the Trakt Client ID yet."
        params = {
            "response_type": "code",
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "state": state,
        }
        return f"https://trakt.tv/oauth/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "simkl":
        cid = server_cfg.get("simkl_client_id", "").strip()
        if not cid:
            return None, "Admin has not configured the Simkl Client ID yet."
        params = {
            "response_type": "code",
            "client_id": cid,
            "redirect_uri": redirect_uri,
            "state": state,
        }
        return f"https://simkl.com/oauth/authorize?{urllib.parse.urlencode(params)}", None

    return None, "Unknown OAuth provider"


def exchange_oauth_code(provider, code, state, server_cfg, fallback_base_url):
    state_info = OAUTH_STATES.pop(state, None) if state else None
    if not state_info:
        return None, None, "Invalid or expired OAuth state. Please try connecting again."

    user_id = state_info["user_id"]
    redirect_uri = state_info.get("redirect_uri") or f"{fallback_base_url}/api/oauth/callback/{provider}"
    verifier = state_info.get("verifier", "")

    try:
        if provider == "anilist":
            payload = {
                "grant_type": "authorization_code",
                "client_id": server_cfg.get("anilist_client_id", "").strip(),
                "client_secret": server_cfg.get("anilist_client_secret", "").strip(),
                "redirect_uri": redirect_uri,
                "code": code,
            }
            token_data = http_json_request("https://anilist.co/api/v2/oauth/token", "POST", json_body=payload)
            access_token = token_data.get("access_token", "")
            acct_name = fetch_account_username("anilist", access_token, server_cfg)
            return user_id, {
                "anilist_access_token": access_token,
                "anilist_refresh_token": token_data.get("refresh_token", ""),
                "anilist_username": acct_name,
            }, None

        if provider == "mal":
            payload = {
                "client_id": server_cfg.get("mal_client_id", "").strip(),
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
            }
            csec = server_cfg.get("mal_client_secret", "").strip()
            if csec:
                payload["client_secret"] = csec
            token_data = http_json_request("https://myanimelist.net/v1/oauth2/token", "POST", form_body=payload)
            access_token = token_data.get("access_token", "")
            acct_name = fetch_account_username("mal", access_token, server_cfg)
            return user_id, {
                "mal_access_token": access_token,
                "mal_refresh_token": token_data.get("refresh_token", ""),
                "mal_username": acct_name,
            }, None

        if provider == "trakt":
            payload = {
                "code": code,
                "client_id": server_cfg.get("trakt_client_id", "").strip(),
                "client_secret": server_cfg.get("trakt_client_secret", "").strip(),
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            }
            token_data = http_json_request("https://api.trakt.tv/oauth/token", "POST", json_body=payload)
            access_token = token_data.get("access_token", "")
            acct_name = fetch_account_username("trakt", access_token, server_cfg)
            return user_id, {
                "trakt_access_token": access_token,
                "trakt_refresh_token": token_data.get("refresh_token", ""),
                "trakt_username": acct_name,
            }, None

        if provider == "simkl":
            payload = {
                "code": code,
                "client_id": server_cfg.get("simkl_client_id", "").strip(),
                "client_secret": server_cfg.get("simkl_client_secret", "").strip(),
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            }
            token_data = http_json_request("https://api.simkl.com/oauth/token", "POST", json_body=payload)
            access_token = token_data.get("access_token", "")
            acct_name = fetch_account_username("simkl", access_token, server_cfg)
            return user_id, {
                "simkl_access_token": access_token,
                "simkl_username": acct_name,
            }, None

    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore")
        return user_id, None, f"{provider.upper()} HTTP {e.code}: {err_msg}"
    except Exception as e:
        return user_id, None, str(e)

    return user_id, None, "Unsupported provider"


def fetch_account_username(provider, token, server_cfg):
    if not token:
        return ""
    try:
        if provider == "anilist":
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                headers={"Authorization": f"Bearer {token}"},
                json_body={"query": "query { Viewer { name } }"},
            )
            return res.get("data", {}).get("Viewer", {}).get("name", "Connected")
        if provider == "mal":
            res = http_json_request(
                "https://api.myanimelist.net/v2/users/@me",
                "GET",
                headers={"Authorization": f"Bearer {token}"},
            )
            return res.get("name", "Connected")
        if provider == "trakt":
            res = http_json_request(
                "https://api.trakt.tv/users/settings",
                "GET",
                headers={
                    "Authorization": f"Bearer {token}",
                    "trakt-api-version": "2",
                    "trakt-api-key": server_cfg.get("trakt_client_id", ""),
                },
            )
            return res.get("user", {}).get("username", "Connected")
        if provider == "simkl":
            res = http_json_request(
                "https://api.simkl.com/users/settings",
                "POST",
                headers={
                    "Authorization": f"Bearer {token}",
                    "simkl-api-key": server_cfg.get("simkl_client_id", ""),
                },
            )
            return res.get("user", {}).get("name", "Connected")
    except Exception:
        return "Connected"
    return "Connected"


# ==============================================================================
# PULL & PUSH FOR SIMKL (Anime, Movies, TV Shows, Korean Dramas)
# ==============================================================================
def pull_from_simkl(token, client_id, existing_items):
    headers = {
        "Authorization": f"Bearer {token}",
        "simkl-api-key": client_id,
    }
    data = http_json_request("https://api.simkl.com/sync/all-items/?extended=full", "GET", headers=headers)
    batch = []

    status_map = {
        "watching": "Watching",
        "completed": "Completed",
        "hold": "On Hold",
        "dropped": "Dropped",
        "plantowatch": "Plan to Watch",
    }

    for section, default_type in [("anime", "anime"), ("shows", "tv"), ("movies", "movie")]:
        entries = data.get(section) or []
        for entry in entries:
            media_obj = entry.get("show") or entry.get("anime") or entry.get("movie") or {}
            ids = media_obj.get("ids") or {}
            simkl_id = ids.get("simkl")
            mal_id = ids.get("mal")
            title = media_obj.get("title") or "Untitled"
            country = str(media_obj.get("country") or "").lower()

            mtype = default_type
            if section == "shows" and country in ("kr", "south korea", "korea"):
                mtype = "kdrama"

            raw_status = str(entry.get("status") or "watching").lower()
            vault_status = status_map.get(raw_status, "Watching")
            progress = int(entry.get("watched_episodes_count") or (1 if (mtype == "movie" and vault_status == "Completed") else 0))
            total = int(entry.get("total_episodes_count") or (1 if mtype == "movie" else 0))

            poster = media_obj.get("poster")
            thumb = f"https://wsrv.nl/?url=https://simkl.in/posters/{poster}_m.jpg" if poster else ""

            match = next(
                (
                    i for i in existing_items
                    if (simkl_id and i.get("simklId") == simkl_id)
                    or (mal_id and i.get("malId") == int(mal_id))
                    or i.get("title", "").lower() == title.lower()
                ),
                None,
            )

            item_obj = {
                **(match or {}),
                "id": match["id"] if match else f"simkl-{mtype}-{simkl_id or secrets.token_hex(3)}",
                "type": mtype,
                "simklId": simkl_id,
                "malId": int(mal_id) if mal_id else (match.get("malId") if match else None),
                "title": match.get("title") if (match and match.get("title")) else title,
                "altTitles": match.get("altTitles", "") if match else "",
                "thumbnail": thumb or (match.get("thumbnail", "") if match else ""),
                "status": vault_status,
                "progress": progress,
                "total": total,
                "genres": media_obj.get("genres") or (match.get("genres", []) if match else []),
                "description": media_obj.get("overview") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
            }
            batch.append(item_obj)

    return batch


def push_to_simkl(token, client_id, items):
    headers = {
        "Authorization": f"Bearer {token}",
        "simkl-api-key": client_id,
    }
    rev_status = {
        "Watching": "watching",
        "Reading": "watching",
        "Completed": "completed",
        "On Hold": "hold",
        "Dropped": "dropped",
        "Plan to Watch": "plantowatch",
        "Plan to Read": "plantowatch",
    }
    movies, shows, anime = [], [], []
    for it in items:
        mtype = it.get("type", "tv")
        if mtype == "manga":
            continue
        to_st = rev_status.get(it.get("status"), "watching")
        obj = {"title": it.get("title"), "to": to_st}
        if it.get("simklId"):
            obj["ids"] = {"simkl": it["simklId"]}
        elif it.get("malId"):
            obj["ids"] = {"mal": it["malId"]}
        if mtype == "movie":
            movies.append(obj)
        elif mtype == "anime":
            anime.append(obj)
        else:
            shows.append(obj)

    payload = {}
    if movies:
        payload["movies"] = movies
    if shows:
        payload["shows"] = shows
    if anime:
        payload["anime"] = anime
    if not payload:
        return 0
    http_json_request("https://api.simkl.com/sync/add-to-list", "POST", headers=headers, json_body=payload)
    return len(movies) + len(shows) + len(anime)


# ==============================================================================
# PULL & PUSH FOR TRAKT.TV (Movies, TV Shows, Korean Dramas)
# ==============================================================================
def pull_from_trakt(token, client_id, existing_items):
    headers = {
        "Authorization": f"Bearer {token}",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
    }
    batch = []

    # 1. Watched Shows & K-Dramas
    watched_shows = http_json_request("https://api.trakt.tv/sync/watched/shows?extended=full", "GET", headers=headers)
    for entry in (watched_shows if isinstance(watched_shows, list) else []):
        show = entry.get("show") or {}
        ids = show.get("ids") or {}
        trakt_id = ids.get("trakt")
        title = show.get("title") or "Untitled"
        country = str(show.get("country") or "").lower()
        language = str(show.get("language") or "").lower()
        mtype = "kdrama" if (country == "kr" or language == "ko") else "tv"

        watched_eps = 0
        for s in entry.get("seasons", []):
            watched_eps += len(s.get("episodes", []))
        total_eps = int(show.get("aired_episodes") or 0)
        vault_status = "Completed" if (total_eps > 0 and watched_eps >= total_eps) else "Watching"

        match = next(
            (i for i in existing_items if (trakt_id and i.get("traktId") == trakt_id) or i.get("title", "").lower() == title.lower()),
            None,
        )
        batch.append({
            **(match or {}),
            "id": match["id"] if match else f"trakt-{mtype}-{trakt_id}",
            "type": mtype,
            "traktId": trakt_id,
            "title": match.get("title") if (match and match.get("title")) else title,
            "altTitles": match.get("altTitles", "") if match else "",
            "thumbnail": match.get("thumbnail", "") if match else "",
            "status": vault_status,
            "progress": watched_eps,
            "total": total_eps,
            "genres": [g.title() for g in (show.get("genres") or [])] or (match.get("genres", []) if match else []),
            "description": show.get("overview") or (match.get("description", "") if match else ""),
            "is_shared": bool(match.get("is_shared", False)) if match else False,
        })

    # 2. Watchlist Shows & Movies
    watchlist = http_json_request("https://api.trakt.tv/sync/watchlist?extended=full", "GET", headers=headers)
    for entry in (watchlist if isinstance(watchlist, list) else []):
        etype = entry.get("type")
        obj = entry.get("show") or entry.get("movie") or {}
        ids = obj.get("ids") or {}
        trakt_id = ids.get("trakt")
        title = obj.get("title") or "Untitled"
        if any(b.get("traktId") == trakt_id for b in batch):
            continue
        country = str(obj.get("country") or "").lower()
        language = str(obj.get("language") or "").lower()
        mtype = "movie" if etype == "movie" else ("kdrama" if (country == "kr" or language == "ko") else "tv")
        match = next(
            (i for i in existing_items if (trakt_id and i.get("traktId") == trakt_id) or i.get("title", "").lower() == title.lower()),
            None,
        )
        batch.append({
            **(match or {}),
            "id": match["id"] if match else f"trakt-{mtype}-{trakt_id}",
            "type": mtype,
            "traktId": trakt_id,
            "title": match.get("title") if (match and match.get("title")) else title,
            "altTitles": match.get("altTitles", "") if match else "",
            "thumbnail": match.get("thumbnail", "") if match else "",
            "status": "Plan to Watch",
            "progress": 0,
            "total": 1 if mtype == "movie" else int(obj.get("aired_episodes") or 0),
            "genres": [g.title() for g in (obj.get("genres") or [])],
            "description": obj.get("overview") or "",
            "is_shared": bool(match.get("is_shared", False)) if match else False,
        })

    # 3. Watched Movies
    watched_movies = http_json_request("https://api.trakt.tv/sync/watched/movies?extended=full", "GET", headers=headers)
    for entry in (watched_movies if isinstance(watched_movies, list) else []):
        mov = entry.get("movie") or {}
        ids = mov.get("ids") or {}
        trakt_id = ids.get("trakt")
        title = mov.get("title") or "Untitled"
        match = next(
            (i for i in existing_items if (trakt_id and i.get("traktId") == trakt_id) or i.get("title", "").lower() == title.lower()),
            None,
        )
        batch.append({
            **(match or {}),
            "id": match["id"] if match else f"trakt-movie-{trakt_id}",
            "type": "movie",
            "traktId": trakt_id,
            "title": match.get("title") if (match and match.get("title")) else title,
            "altTitles": match.get("altTitles", "") if match else "",
            "thumbnail": match.get("thumbnail", "") if match else "",
            "status": "Completed",
            "progress": 1,
            "total": 1,
            "genres": [g.title() for g in (mov.get("genres") or [])],
            "description": mov.get("overview") or "",
            "is_shared": bool(match.get("is_shared", False)) if match else False,
        })

    return batch


def push_to_trakt(token, client_id, items):
    headers = {
        "Authorization": f"Bearer {token}",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
    }
    history_movies, history_shows = [], []
    watchlist_movies, watchlist_shows = [], []

    for it in items:
        mtype = it.get("type", "tv")
        if mtype in ("anime", "manga"):
            continue
        obj = {"title": it.get("title")}
        if it.get("traktId"):
            obj["ids"] = {"trakt": int(it["traktId"])}

        if it.get("status") == "Completed":
            if mtype == "movie":
                history_movies.append(obj)
            else:
                history_shows.append(obj)
        elif it.get("status") == "Plan to Watch":
            if mtype == "movie":
                watchlist_movies.append(obj)
            else:
                watchlist_shows.append(obj)

    synced = 0
    if history_movies or history_shows:
        http_json_request(
            "https://api.trakt.tv/sync/history",
            "POST",
            headers=headers,
            json_body={"movies": history_movies, "shows": history_shows},
        )
        synced += len(history_movies) + len(history_shows)
    if watchlist_movies or watchlist_shows:
        http_json_request(
            "https://api.trakt.tv/sync/watchlist",
            "POST",
            headers=headers,
            json_body={"movies": watchlist_movies, "shows": watchlist_shows},
        )
        synced += len(watchlist_movies) + len(watchlist_shows)
    return synced


# ==============================================================================
# UNIFIED SEARCH FOR MOVIES, K-DRAMAS, TV SHOWS & ANIME (SIMKL + TRAKT)
# ==============================================================================
def search_simkl_or_trakt(query_str, media_type, server_cfg):
    results = []
    q = urllib.parse.quote(query_str)
    simkl_cid = server_cfg.get("simkl_client_id", "").strip()
    trakt_cid = server_cfg.get("trakt_client_id", "").strip()

    simkl_type = "movie" if media_type == "movie" else ("anime" if media_type == "anime" else "tv")
    try:
        url = f"https://api.simkl.com/search/{simkl_type}?q={q}&extended=full"
        if simkl_cid:
            url += f"&client_id={simkl_cid}"
        data = http_json_request(url, "GET")
        for row in (data if isinstance(data, list) else [])[:6]:
            poster = row.get("poster")
            thumb = f"https://wsrv.nl/?url=https://simkl.in/posters/{poster}_m.jpg" if poster else ""
            ids = row.get("ids") or {}
            results.append({
                "source": "Simkl",
                "simklId": ids.get("simkl"),
                "title": row.get("title_en") or row.get("title") or "Untitled",
                "altTitles": row.get("title_romaji") or "",
                "thumbnail": thumb,
                "total": int(row.get("ep_count") or (1 if media_type == "movie" else 0)),
                "genres": [],
                "description": f"Year: {row.get('year', 'N/A')} • Source: Simkl",
            })
    except Exception:
        pass

    if trakt_cid and media_type in ("movie", "tv", "kdrama"):
        t_type = "movie" if media_type == "movie" else "show"
        try:
            data = http_json_request(
                f"https://api.trakt.tv/search/{t_type}?query={q}&extended=full&limit=5",
                "GET",
                headers={"trakt-api-version": "2", "trakt-api-key": trakt_cid},
            )
            for row in (data if isinstance(data, list) else []):
                obj = row.get("movie") or row.get("show") or {}
                ids = obj.get("ids") or {}
                results.append({
                    "source": "Trakt",
                    "traktId": ids.get("trakt"),
                    "title": obj.get("title") or "Untitled",
                    "altTitles": "",
                    "thumbnail": "",
                    "total": 1 if media_type == "movie" else int(obj.get("aired_episodes") or 0),
                    "genres": [g.title() for g in (obj.get("genres") or [])],
                    "description": obj.get("overview") or "",
                })
        except Exception:
            pass

    return results