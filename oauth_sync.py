import time
import json
import base64
import hashlib
import secrets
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
    DEFAULT_MAL_CLIENT_ID,
)

PENDING_OAUTH_STATES = {}
COMPLETED_OAUTH_CODES = {}
FALLBACK_PKCE_VERIFIER = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("utf-8")
LAST_OAUTH_USER_ID = "user-admin"
LAST_OAUTH_PROVIDER = "mal"


def http_json_request(url, method="GET", headers=None, json_body=None, form_body=None):
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "MediaVaultPro/5.0 (Self-Hosted Local Tracker)",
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
        with urllib.request.urlopen(req, timeout=25) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore")
        print(f"\n[HTTP {e.code} Error] {method} {url} -> {err_body}")
        raise Exception(f"HTTP {e.code}: {err_body}") from e


def get_effective_oauth_creds(user_id, provider):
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
# OAUTH START & CALLBACK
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

    if provider == "mal":
        redirect_uri = f"{base_url}/index.html"
    else:
        redirect_uri = f"{base_url}/api/oauth/callback/{provider}"

    PENDING_OAUTH_STATES[state] = {
        "user_id": user_id,
        "provider": provider,
        "verifier": verifier,
        "redirect_uri": redirect_uri,
        "created_at": time.time(),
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


def handle_oauth_callback(code, state="", provider_hint=None, base_url="http://localhost:8080"):
    if code in COMPLETED_OAUTH_CODES:
        cached = COMPLETED_OAUTH_CODES[code]
        if time.time() - cached["ts"] < 60:
            return True, cached["provider"], None

    state_info = PENDING_OAUTH_STATES.get(state)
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
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            }
            if client_secret:
                payload["client_secret"] = client_secret
            token_data = http_json_request("https://api.simkl.com/oauth2/token", "POST", json_body=payload)

        elif provider == "trakt":
            payload = {
                "code": code,
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            }
            try:
                token_data = http_json_request("https://api.trakt.tv/oauth/token", "POST", json_body=payload)
            except Exception:
                if client_secret:
                    payload["client_secret"] = client_secret
                    token_data = http_json_request("https://api.trakt.tv/oauth/token", "POST", json_body=payload)
                else:
                    raise

        else:
            return False, provider, "Unknown provider"

        access_token = (token_data.get("access_token") or "").strip()
        if not access_token:
            return False, provider, f"No access_token returned: {token_data}"

        to_save = {f"{provider}_access_token": access_token}
        if token_data.get("refresh_token"):
            to_save[f"{provider}_refresh_token"] = token_data["refresh_token"].strip()
        update_user_settings(user_id, to_save)

        COMPLETED_OAUTH_CODES[code] = {"provider": provider, "user_id": user_id, "ts": time.time()}
        PENDING_OAUTH_STATES.pop(state, None)
        log_security_event(user_id, "", f"OAUTH_CONNECTED_{provider.upper()}", "127.0.0.1", "Token saved")
        return True, provider, None

    except Exception as e:
        print(f"[{provider.upper()} OAuth Exception] {e}")
        return False, provider, str(e)


# ==============================================================================
# ANILIST PULL
# ==============================================================================
def pull_from_anilist(user_id, override_token=None):
    token = _resolve_active_token(user_id, "anilist", override_token)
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
                        episodes chapters status seasonYear meanScore genres description
                        nextAiringEpisode { episode airingAt }
                        relations {
                            edges {
                                relationType
                                node {
                                    id idMal type status seasonYear
                                    title { english romaji }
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
    existing_items = get_all_items(user_id)
    user_anilist_ids = {i.get("anilistId") for i in existing_items if i.get("anilistId")}
    synced_batch = []
    catalog_batch = []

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
                user_anilist_ids.add(m.get("id"))

        for lst in lists:
            for e in lst.get("entries", []):
                m = e.get("media") or {}
                if not m:
                    continue
                t_obj = m.get("title") or {}
                primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or "Untitled"
                match = next(
                    (
                        i for i in existing_items
                        if i.get("anilistId") == m.get("id")
                        or (m.get("idMal") and i.get("malId") == m.get("idMal"))
                        or (i.get("type") == item_type and i.get("title", "").lower() == primary.lower())
                    ),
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

                next_air = m.get("nextAiringEpisode") or {}
                next_ep = int(next_air.get("episode") or 0)
                next_at = int(next_air.get("airingAt") or 0)
                airing_day = ""
                if next_at > 0:
                    try:
                        airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
                    except Exception:
                        airing_day = ""

                sequel_alert = ""
                rel_edges = (m.get("relations") or {}).get("edges") or []
                relations_simple = []
                for edge in rel_edges:
                    rel_type = edge.get("relationType")
                    rnode = edge.get("node") or {}
                    if not rnode:
                        continue
                    rt_title = (rnode.get("title") or {}).get("english") or (rnode.get("title") or {}).get("romaji") or ""
                    relations_simple.append({
                        "relationType": rel_type,
                        "id": rnode.get("id"),
                        "idMal": rnode.get("idMal"),
                        "title": rt_title,
                        "status": rnode.get("status"),
                        "seasonYear": rnode.get("seasonYear"),
                    })
                    if rel_type == "SEQUEL" and rnode.get("id") not in user_anilist_ids:
                        r_st = rnode.get("status")
                        if r_st in ("RELEASING", "NOT_YET_RELEASED"):
                            r_next = rnode.get("nextAiringEpisode") or {}
                            sequel_alert = json.dumps({
                                "anilistId": rnode.get("id"),
                                "malId": rnode.get("idMal"),
                                "title": rt_title,
                                "status": r_st,
                                "seasonYear": rnode.get("seasonYear") or "",
                                "nextEp": r_next.get("episode") or 1,
                                "airingAt": r_next.get("airingAt") or 0,
                            })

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
                    "progress": int(e.get("progress") or 0),
                    "total": int((m.get("episodes") if item_type == "anime" else m.get("chapters")) or (match.get("total") if match else 0) or 0),
                    "genres": m.get("genres") or (match.get("genres") if match else []),
                    "description": m.get("description") or (match.get("description", "") if match else ""),
                    "is_shared": bool(match.get("is_shared", False)) if match else False,
                    "release_status": m.get("status") or "",
                    "next_airing_ep": next_ep,
                    "next_airing_at": next_at,
                    "airing_day": airing_day,
                    "season_year": int(m.get("seasonYear") or 0),
                    "sequel_alert": sequel_alert,
                }
                synced_batch.append(item_payload)
                catalog_batch.append({
                    **item_payload,
                    "catalog_key": f"anilist-{item_type}-{m['id']}",
                    "mean_score": int(m.get("meanScore") or 0),
                    "relations": relations_simple,
                })

    save_items_batch(user_id, synced_batch)
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    return len(synced_batch)


# ==============================================================================
# MAL PULL & PUSH (FORCED ENGLISH TITLES & SAFE MISSING ITEM SKIPPING)
# ==============================================================================
def pull_from_mal(user_id, override_token=None):
    token = _resolve_active_token(user_id, "mal", override_token)
    if not token:
        raise ValueError("Missing MAL Access Token. Click '1-Click Connect MAL' first.")

    headers = {"Authorization": f"Bearer {token}", "User-Agent": "MediaVaultPro/5.0"}
    existing_items = get_all_items(user_id)
    batch_to_save = []
    catalog_batch = []

    for mtype in ["anime", "manga"]:
        endpoint = (
            f"https://api.myanimelist.net/v2/users/@me/{mtype}list?"
            f"fields=list_status,num_episodes,num_chapters,genres,synopsis,alternative_titles,status,start_season,mean&limit=500"
        )
        res = http_json_request(endpoint, "GET", headers=headers)
        for entry in res.get("data", []):
            node = entry.get("node", {})
            st = entry.get("list_status", {})
            mal_id = node.get("id")
            raw_title = node.get("title", "Untitled")

            alt_titles_obj = node.get("alternative_titles", {})
            english_title = alt_titles_obj.get("en", "").strip()
            preferred_title = english_title if english_title else raw_title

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
            s_year = int((node.get("start_season") or {}).get("year") or (match.get("season_year") if match else 0) or 0)

            item_obj = {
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
                "release_status": match.get("release_status") if (match and match.get("release_status")) else rel_status,
                "season_year": s_year,
            }
            batch_to_save.append(item_obj)
            catalog_batch.append({
                **item_obj,
                "catalog_key": f"mal-{mtype}-{mal_id}",
                "mean_score": int(float(node.get("mean") or 0) * 10),
            })

    save_items_batch(user_id, batch_to_save)
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    return len(batch_to_save)


# def push_to_mal(user_id, items, override_token=None):
#     token = _resolve_active_token(user_id, "mal", override_token)
#     if not token:
#         raise ValueError("Missing MAL Access Token.")

#     headers = {
#         "Authorization": f"Bearer {token}",
#         "User-Agent": "MediaVaultPro/5.0",
#         "Content-Type": "application/x-www-form-urlencoded",
#     }
#     synced = 0
#     for item in items:
#         mtype = item.get("type", "anime")
#         if mtype not in ("anime", "manga"):
#             continue
#         mal_id = item.get("malId")
#         title = item.get("title", "")

#         if not mal_id and title:
#             q = urllib.parse.quote(title[:60])
#             try:
#                 s_res = http_json_request(f"https://api.myanimelist.net/v2/{mtype}?q={q}&limit=1", "GET", headers={"Authorization": f"Bearer {token}", "User-Agent": "MediaVaultPro/5.0"})
#                 nodes = s_res.get("data", [])
#                 if nodes:
#                     mal_id = nodes[0]["node"]["id"]
#                     item["malId"] = mal_id
#                     save_item(user_id, item)
#             except Exception:
#                 pass

#         if not mal_id:
#             print(f"[MAL Push Skip] Skipping '{title}' — No MAL ID found.")
#             continue

#         st = item.get("status", "")
#         prog = int(item.get("progress") or 0)

#         if mtype == "anime":
#             mal_st = {
#                 "Completed": "completed",
#                 "On Hold": "on_hold",
#                 "Dropped": "dropped",
#                 "Plan to Watch": "plan_to_watch",
#                 "Plan to Read": "plan_to_watch",
#             }.get(st, "watching")
#             form = {"status": mal_st, "num_watched_episodes": prog}
#         else:
#             mal_st = {
#                 "Completed": "completed",
#                 "On Hold": "on_hold",
#                 "Dropped": "dropped",
#                 "Plan to Read": "plan_to_read",
#                 "Plan to Watch": "plan_to_read",
#             }.get(st, "reading")
#             form = {"status": mal_st, "num_chapters_read": prog}

#         try:
#             url = f"https://api.myanimelist.net/v2/{mtype}/{mal_id}/my_list_status"
#             data_encoded = urllib.parse.urlencode(form).encode("utf-8")
#             req = urllib.request.Request(url, data=data_encoded, headers=headers, method="PUT")
#             with urllib.request.urlopen(req, timeout=20):
#                 synced += 1
#         except urllib.error.HTTPError as e:
#             print(f"[MAL Push Skip] Skipped '{title}' (MAL ID {mal_id}): HTTP {e.code} (Item likely not present on MAL database).")

#     return synced

# def push_to_mal(user_id, items, override_token=None):
    token = _resolve_active_token(user_id, "mal", override_token)
    if not token:
        raise ValueError("Missing MAL Access Token.")

    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "MediaVaultPro/5.0",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    synced = 0
    for item in items:
        mtype = item.get("type", "anime")
        if mtype not in ("anime", "manga"):
            continue
        mal_id = item.get("malId")
        title = item.get("title", "")

        if not mal_id and title:
            q = urllib.parse.quote(title[:60])
            try:
                s_res = http_json_request(f"https://api.myanimelist.net/v2/{mtype}?q={q}&limit=1", "GET", headers={"Authorization": f"Bearer {token}", "User-Agent": "MediaVaultPro/5.0"})
                nodes = s_res.get("data", [])
                if nodes:
                    mal_id = nodes[0]["node"]["id"]
                    item["malId"] = mal_id
                    save_item(user_id, item)
            except Exception:
                pass

        if not mal_id:
            print(f"[MAL Push Skip] Skipping '{title}' — No MAL ID found.")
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
            form = {"status": mal_st, "num_chapters_read": prog}

        try:
            url = f"https://api.myanimelist.net/v2/{mtype}/{mal_id}/my_list_status"
            data_encoded = urllib.parse.urlencode(form).encode("utf-8")
            
            # Try updating the item status directly (PUT)
            req = urllib.request.Request(url, data=data_encoded, headers=headers, method="PUT")
            try:
                with urllib.request.urlopen(req, timeout=20):
                    synced += 1
            except urllib.error.HTTPError as put_err:
                # If it fails with 307/404 because it's not in the user's list yet, add it first (POST)
                if put_err.code in (307, 404, 400):
                    add_req = urllib.request.Request(url, data=data_encoded, headers=headers, method="POST")
                    with urllib.request.urlopen(add_req, timeout=20):
                        synced += 1
                else:
                    raise put_err
        except Exception as e:
            print(f"[MAL Push Notice] Could not sync '{title}' (MAL ID {mal_id}): {e}")

    return synced

def push_to_mal(user_id, items, override_token=None):
    token = _resolve_active_token(user_id, "mal", override_token)
    if not token:
        raise ValueError("Missing MAL Access Token.")

    headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "MediaVaultPro/5.0",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    synced = 0
    skipped = 0
    
    for item in items:
        mtype = item.get("type", "anime")
        if mtype not in ("anime", "manga"):
            continue
        mal_id = item.get("malId")
        title = item.get("title", "")

        if not mal_id and title:
            q = urllib.parse.quote(title[:60])
            try:
                s_res = http_json_request(f"https://api.myanimelist.net/v2/{mtype}?q={q}&limit=1", "GET", headers={"Authorization": f"Bearer {token}", "User-Agent": "MediaVaultPro/5.0"})
                nodes = s_res.get("data", [])
                if nodes:
                    mal_id = nodes[0]["node"]["id"]
                    item["malId"] = mal_id
                    save_item(user_id, item)
            except Exception:
                pass

        if not mal_id:
            skipped += 1
            print(f"[MAL Push Skip] Skipping '{title}' — No MAL ID found.")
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
            form = {"status": mal_st, "num_chapters_read": prog}

        try:
            url = f"https://api.myanimelist.net/v2/{mtype}/{mal_id}/my_list_status"
            data_encoded = urllib.parse.urlencode(form).encode("utf-8")
            req = urllib.request.Request(url, data=data_encoded, headers=headers, method="PUT")
            try:
                with urllib.request.urlopen(req, timeout=20):
                    synced += 1
            except urllib.error.HTTPError as put_err:
                if put_err.code in (307, 404, 400):
                    add_req = urllib.request.Request(url, data=data_encoded, headers=headers, method="POST")
                    with urllib.request.urlopen(add_req, timeout=20):
                        synced += 1
                else:
                    raise put_err
        except Exception as e:
            skipped += 1
            # print(f"[MAL Push Notice] Skipped '{title}': {e}")
            print(f"[MAL Push Notice] Skipped '{skipped}'")

    print(f"\n========================================")
    print(f"  MAL Push Summary: Pushed {synced} | Skipped {skipped}")
    print(f"========================================\n")
    return synced

# ==============================================================================
# SIMKL PULL & PUSH
# ==============================================================================
def pull_from_simkl(user_id, override_token=None):
    token = _resolve_active_token(user_id, "simkl", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "simkl")
    if not token or not client_id:
        raise ValueError("Simkl OAuth not connected.")

    headers = {
        "Authorization": f"Bearer {token}",
        "simkl-api-key": client_id,
    }
    existing_items = get_all_items(user_id)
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
                "genres": media_obj.get("genres") or (match.get("genres", []) if match else []),
                "description": media_obj.get("overview") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
                "season_year": int(media_obj.get("year") or 0),
            }
            batch.append(item_payload)
            catalog_batch.append({
                **item_payload,
                "catalog_key": f"simkl-{v_type}-{simkl_id}",
            })

    save_items_batch(user_id, batch)
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    return len(batch)


def push_to_simkl(user_id, items, override_token=None):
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
        "Completed": "completed",
        "On Hold": "hold",
        "Dropped": "dropped",
        "Plan to Watch": "plantowatch",
        "Plan to Read": "plantowatch",
    }
    movie_status_map = {
        "Completed": "completed",
        "Dropped": "dropped",
        "Watching": "plantowatch",
        "On Hold": "plantowatch",
        "Plan to Watch": "plantowatch",
    }

    movies_payload = []
    shows_payload = []
    anime_payload = []

    for item in items:
        v_type = item.get("type", "anime")
        if v_type == "manga":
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

        if v_type == "movie":
            to_status = movie_status_map.get(item.get("status"), "plantowatch")
        else:
            to_status = simkl_status_map.get(item.get("status"), "watching")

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

    try:
        http_json_request(
            "https://api.simkl.com/sync/add-to-list",
            "POST",
            headers=headers,
            json_body={"movies": movies_payload, "shows": shows_payload, "anime": anime_payload},
        )
    except Exception as e:
        if "403" in str(e):
            raise ValueError(
                "Simkl returned 403 (Insufficient Scope). Click 'Unlink' on Simkl and '1-Click Connect Simkl' once to grant media:write permission!"
            ) from e
        raise
    return len(movies_payload) + len(shows_payload) + len(anime_payload)


# ==============================================================================
# TRAKT.TV PULL & PUSH (FIXED WATCHLIST & HISTORY)
# ==============================================================================
def _trakt_request_with_refresh(user_id, url, method="GET", token=None, client_id=None, json_body=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
        "Content-Type": "application/json",
    }
    try:
        return http_json_request(url, method, headers=headers, json_body=json_body)
    except Exception as e:
        if "401" in str(e):
            new_tok = refresh_trakt_token(user_id)
            if new_tok:
                headers["Authorization"] = f"Bearer {new_tok}"
                return http_json_request(url, method, headers=headers, json_body=json_body)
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
        token_data = http_json_request("https://api.trakt.tv/oauth/token", "POST", json_body=payload)
        new_acc = (token_data.get("access_token") or "").strip()
        if new_acc:
            to_save = {"trakt_access_token": new_acc}
            if token_data.get("refresh_token"):
                to_save["trakt_refresh_token"] = token_data["refresh_token"].strip()
            update_user_settings(user_id, to_save)
            return new_acc
    except Exception as e:
        print(f"[Trakt Token Refresh Failed] {e}")
    return None


def pull_from_trakt(user_id, override_token=None):
    token = _resolve_active_token(user_id, "trakt", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "trakt")
    if not token or not client_id:
        raise ValueError("Trakt OAuth not connected.")

    existing_items = get_all_items(user_id)
    batch = []

    # 1. Pull Watched Shows & Movies
    try:
        watched_shows = _trakt_request_with_refresh(user_id, "https://api.trakt.tv/sync/watched/shows?extended=full", "GET", token=token, client_id=client_id)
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
    except Exception as e:
        print(f"[Trakt Pull Watched Shows Error] {e}")

    # 2. Pull Watchlist (Plan to Watch)
    try:
        watchlist = _trakt_request_with_refresh(user_id, "https://api.trakt.tv/sync/watchlist/all?extended=full", "GET", token=token, client_id=client_id)
        for entry in watchlist if isinstance(watchlist, list) else []:
            mtype = entry.get("type") # 'show' or 'movie'
            media_obj = entry.get("show") or entry.get("movie") or {}
            ids = media_obj.get("ids") or {}
            trakt_id = ids.get("trakt")
            if not trakt_id:
                continue
            title = media_obj.get("title", "Untitled")
            v_type = "movie" if mtype == "movie" else "tv"

            match = next((i for i in existing_items if i.get("traktId") == trakt_id or i.get("title", "").lower() == title.lower()), None)
            if not any(b["traktId"] == trakt_id for b in batch):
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
                    "status": "Plan to Watch",
                    "progress": 0,
                    "total": int(media_obj.get("aired_episodes") or 0),
                    "genres": [g.title() for g in (media_obj.get("genres") or [])],
                    "description": media_obj.get("overview") or "",
                    "is_shared": False,
                })
    except Exception as e:
        print(f"[Trakt Pull Watchlist Error] {e}")

    save_items_batch(user_id, batch)
    deduplicate_user_vault(user_id)
    return len(batch)


def push_to_trakt(user_id, items, override_token=None):
    token = _resolve_active_token(user_id, "trakt", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "trakt")
    if not token or not client_id:
        raise ValueError("Trakt OAuth not connected.")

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
        if st in ("Plan to Watch", "Plan to Read", "Watching", "On Hold"):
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
            print(f"[Trakt Push Watchlist Skip] {e}")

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
            print(f"[Trakt Push History Skip] {e}")

    return synced


# ==============================================================================
# CENTRAL CATALOG PREFETCHER
# ==============================================================================
def prefetch_central_catalog(pages=3):
    query = """
    query ($page: Int, $type: MediaType, $sort: [MediaSort], $genreIn: [String]) {
        Page(page: $page, perPage: 50) {
            media(type: $type, sort: $sort, genre_in: $genreIn, isAdult: false) {
                id idMal
                title { english romaji native }
                coverImage { large }
                episodes chapters status seasonYear meanScore genres description
                nextAiringEpisode { episode airingAt }
            }
        }
    }
    """
    preferred_genres = ["Action", "Adventure", "Fantasy", "Comedy", "Romance", "Sci-Fi", "Slice of Life", "Shounen", "Shoujo"]
    catalog_batch = []
    
    jobs = [
        ("ANIME", "anime", ["TRENDING_DESC", "POPULARITY_DESC"], preferred_genres, pages),
        ("MANGA", "manga", ["TRENDING_DESC", "POPULARITY_DESC"], preferred_genres, pages),
    ]

    for mtype, item_type, sort_mode, g_list, max_p in jobs:
        for page_num in range(1, max_p + 1):
            try:
                res = http_json_request(
                    "https://graphql.anilist.co",
                    "POST",
                    json_body={"query": query, "variables": {"page": page_num, "type": mtype, "sort": sort_mode, "genreIn": g_list}},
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
                    
                    catalog_batch.append({
                        "catalog_key": f"anilist-{item_type}-{m['id']}",
                        "type": item_type,
                        "anilistId": m["id"],
                        "malId": m.get("idMal"),
                        "title": primary,
                        "altTitles": " | ".join(sorted(list(set(alts)))),
                        "thumbnail": (m.get("coverImage") or {}).get("large") or "",
                        "total": int((m.get("episodes") if item_type == "anime" else m.get("chapters")) or 0),
                        "genres": genres,
                        "description": m.get("description") or "",
                        "release_status": m.get("status") or "",
                        "next_airing_ep": int(next_air.get("episode") or 0),
                        "next_airing_at": int(next_air.get("airingAt") or 0),
                        "season_year": int(m.get("seasonYear") or 0),
                        "mean_score": int(m.get("meanScore") or 0),
                    })
                time.sleep(0.8)
            except Exception as e:
                print(f"[Catalog Prefetch Warning] {e}")
                break

    return upsert_catalog_items(catalog_batch)


def search_metadata(user_id, query_str, media_type):
    local_hits = search_local_catalog(query_str, media_type, limit=8)
    q_enc = urllib.parse.quote(query_str)
    results = list(local_hits)

    simkl_cid, _ = get_effective_oauth_creds(user_id, "simkl")
    if simkl_cid and media_type in ("movie", "tv", "kdrama", "anime"):
        simkl_type = "movies" if media_type == "movie" else ("anime" if media_type == "anime" else "tv")
        try:
            url = f"https://api.simkl.com/search/{simkl_type}?q={q_enc}&extended=full&client_id={simkl_cid}"
            data = http_json_request(url, "GET")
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
                return local_hits + fresh
        except Exception:
            pass

    if media_type == "movie":
        try:
            url = f"https://itunes.apple.com/search?term={q_enc}&media=movie&limit=6"
            data = http_json_request(url, "GET")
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
            results.extend(fresh)
        except Exception:
            pass
    else:
        try:
            url = f"https://api.tvmaze.com/search/shows?q={q_enc}"
            data = http_json_request(url, "GET")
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
                    "type": media_type,
                    "title": show.get("name") or "Untitled",
                    "altTitles": f"{show.get('premiered', '')[:4]} • {country}".strip(" •"),
                    "thumbnail": img,
                    "total": 16 if media_type == "kdrama" else 0,
                    "genres": genres,
                    "description": summary,
                    "imdbId": (show.get("externals") or {}).get("imdb"),
                })
            upsert_catalog_items(fresh)
            results.extend(fresh)
        except Exception:
            pass

    return results

# ==============================================================================
# RELEASE CALENDAR & SEQUEL ALERTS (PASTE AT THE VERY BOTTOM OF oauth_sync.py)
# ==============================================================================
def get_release_calendar_and_alerts(user_id):
    """
    Builds the user's personalized Weekly Release Calendar (for Watching / Plan to Watch)
    and Smart Sequel & Upcoming Release Notifications.
    """
    items = get_all_items(user_id)
    now_ts = int(time.time())
    days_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Upcoming / TBA"]
    calendar_by_day = {d: [] for d in days_order}
    alerts = []

    for item in items:
        next_at = int(item.get("next_airing_at") or 0)
        next_ep = int(item.get("next_airing_ep") or 0)
        rel_st = item.get("release_status") or ""
        st = item.get("status") or ""

        # 1. Populate Weekly Release Calendar for active/planned shows
        if st in ("Watching", "Reading", "Plan to Watch", "Plan to Read") and (next_at > 0 or rel_st in ("RELEASING", "NOT_YET_RELEASED")):
            day_key = item.get("airing_day") if item.get("airing_day") in calendar_by_day else "Upcoming / TBA"
            calendar_by_day[day_key].append({
                "id": item["id"],
                "title": item["title"],
                "type": item["type"],
                "thumbnail": item.get("thumbnail", ""),
                "status": st,
                "progress": item.get("progress", 0),
                "total": item.get("total", 0),
                "nextEp": next_ep or (int(item.get("progress") or 0) + 1),
                "airingAt": next_at,
                "releaseStatus": rel_st,
                "seasonYear": item.get("season_year") or "",
            })

            # If airing within the next 7 days, add an episode release alert
            if next_at > now_ts and (next_at - now_ts) <= 7 * 86400:
                hours_left = max(1, int((next_at - now_ts) // 3600))
                time_str = f"in {hours_left // 24}d {hours_left % 24}h" if hours_left >= 24 else f"in {hours_left}h"
                alerts.append({
                    "kind": "episode",
                    "itemId": item["id"],
                    "title": item["title"],
                    "type": item["type"],
                    "thumbnail": item.get("thumbnail", ""),
                    "badge": f"Ep {next_ep} {time_str}",
                    "message": f"Episode {next_ep} of '{item['title']}' airs {time_str} ({day_key}).",
                    "airingAt": next_at,
                })

        # 2. Check Smart Sequel Alerts
        if item.get("sequel_alert"):
            try:
                seq = json.loads(item["sequel_alert"])
                if seq and seq.get("title"):
                    alerts.append({
                        "kind": "sequel",
                        "itemId": item["id"],
                        "parentTitle": item["title"],
                        "anilistId": seq.get("anilistId"),
                        "malId": seq.get("malId"),
                        "title": seq["title"],
                        "type": item["type"],
                        "thumbnail": item.get("thumbnail", ""),
                        "badge": "New Season / Sequel",
                        "message": f"Sequel to '{item['title']}' ({seq['title']}) is {seq.get('status', 'UPCOMING').replace('_', ' ').title()}!",
                        "airingAt": int(seq.get("airingAt") or 0),
                    })
            except Exception:
                pass

    alerts.sort(key=lambda x: (0 if x["kind"] == "sequel" else 1, x.get("airingAt") or 9999999999))
    return {
        "calendar": calendar_by_day,
        "alerts": alerts[:25],
    }