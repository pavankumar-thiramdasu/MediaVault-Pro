# ==============================================================================
# MediaVault Pro v6.3 — Comick.dev Library API v1 Pull, Smart Delta Push & Search
# (integrations/comick.py)
# ==============================================================================
# OpenAPI spec: https://api.comick.dev/integrations/v1
# - Automatic 15-minute (900s) access token refresh with rotating refresh tokens
# - Cursor-paginated GET /me/library Pull with non-destructive Main + Alt title match
# - Smart Delta PUT /me/library/{hid} Push (strict LibraryWrite schema)
# - Authenticated GET /titles lookup exposing external_ids (AniList, MAL, etc.)
# ==============================================================================

import base64
import json
import time
import urllib.parse

from database import (
    get_all_items,
    get_user_settings,
    update_user_settings,
    save_items_batch,
    upsert_catalog_items,
    deduplicate_user_vault,
    add_user_notification,
    log_error,
    _normalize_title,
)
from integrations.http_client import (
    http_json_request,
    get_effective_oauth_creds,
    _resolve_active_token,
)
from services.sync_service import compute_pull_dry_run, preserve_caught_up_status

COMICK_API_BASE = "https://api.comick.dev/integrations/v1"
COMICK_TOKEN_URL = "https://comick.dev/api/auth/oauth2/token"
COMICK_RESOURCE = "https://api.comick.dev/integrations/v1"

_PUB_STATUS_MAP = {
    1: "RELEASING",
    2: "FINISHED",
    3: "CANCELLED",
    4: "HIATUS",
}


def _basic_auth_header(client_id: str, client_secret: str) -> str:
    raw = f"{urllib.parse.quote(client_id, safe='')}:{urllib.parse.quote(client_secret, safe='')}"
    b64 = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return f"Basic {b64}"


def _safe_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        num = float(str(val).strip())
        if num != num:
            return default
        return int(num)
    except (ValueError, TypeError):
        return default


def _split_alt_titles(alt_str) -> list:
    if not alt_str:
        return []
    return [part.strip() for part in str(alt_str).split("|") if part and part.strip()]


def _item_all_titles(item: dict) -> list:
    out = []
    seen = set()
    for cand in [item.get("title"), *_split_alt_titles(item.get("altTitles"))]:
        s = str(cand or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _comick_entry_titles(entry: dict) -> list:
    out = []
    seen = set()

    def _add(val):
        s = str(val or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)

    _add(entry.get("title"))
    for t_obj in entry.get("titles") or []:
        if isinstance(t_obj, dict):
            _add(t_obj.get("title"))
        elif isinstance(t_obj, str):
            _add(t_obj)
    return out


def _title_match_keys(titles) -> set:
    keys = set()
    for t in titles or []:
        raw = str(t or "").strip()
        if not raw:
            continue
        norm = _normalize_title(raw)
        if norm and len(norm) >= 2:
            keys.add(norm)
        low = raw.lower()
        if len(low) >= 2:
            keys.add(low)
    return keys


def _is_compatible_type(existing_type: str, comick_media_type: str) -> bool:
    ex = str(existing_type or "").lower()
    cm = str(comick_media_type or "").lower()
    if cm == "anime":
        return ex == "anime"
    if cm == "manga":
        return ex in ("manga", "novel")
    return ex == cm


def _load_comick_hid_map(user_id: str) -> dict:
    raw = (get_user_settings(user_id).get("comick_hid_map") or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _save_comick_hid_map(user_id: str, hid_map: dict) -> None:
    if not isinstance(hid_map, dict):
        return
    try:
        update_user_settings(user_id, {"comick_hid_map": json.dumps(hid_map, separators=(",", ":"))})
    except Exception as e:
        log_error("COMICK_HID_MAP", "Failed saving Comick HID map", str(e), user_id=user_id)


def _refresh_comick_access_token(user_id: str) -> str:
    """Exchanges the stored Comick refresh_token (rotating) for a fresh access_token."""
    settings = get_user_settings(user_id)
    refresh_token = (settings.get("comick_refresh_token") or "").strip()
    if not refresh_token:
        return ""

    client_id, client_secret = get_effective_oauth_creds(user_id, "comick")
    if not client_id:
        return ""

    form = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "resource": COMICK_RESOURCE,
    }
    req_headers = {}
    if client_secret:
        req_headers["Authorization"] = _basic_auth_header(client_id, client_secret)
    else:
        form["client_id"] = client_id

    try:
        token_data = http_json_request(
            COMICK_TOKEN_URL,
            "POST",
            headers=req_headers,
            form_body=form,
            user_id=user_id,
            timeout=15,
            max_retries=1,
        )
        new_access = (token_data.get("access_token") or "").strip()
        if not new_access:
            return ""
        to_save = {"comick_access_token": new_access}
        if token_data.get("refresh_token"):
            to_save["comick_refresh_token"] = token_data["refresh_token"].strip()
        if token_data.get("scope"):
            to_save["comick_scope"] = str(token_data["scope"]).strip()
        update_user_settings(user_id, to_save)
        return new_access
    except Exception as e:
        log_error("COMICK_TOKEN_REFRESH", "Failed refreshing Comick OAuth token", str(e), user_id=user_id)
        return ""


def _comick_api_request(
    user_id: str,
    method: str,
    path: str,
    params: dict = None,
    json_body=None,
    override_token: str = None,
    timeout: int = 20,
    max_retries: int = 2,
):
    """
    Executes an authenticated request against https://api.comick.dev/integrations/v1
    with automatic 401 refresh-and-retry for Comick's 15-minute access tokens.
    """
    token = _resolve_active_token(user_id, "comick", override_token)
    if not token:
        raise ValueError("Not connected to Comick. Click '1-Click Connect Comick' first.")

    url = f"{COMICK_API_BASE}{path}"
    if params:
        clean_params = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean_params:
            url = f"{url}?{urllib.parse.urlencode(clean_params)}"

    try:
        return http_json_request(
            url,
            method=method,
            headers={"Authorization": f"Bearer {token}"},
            json_body=json_body,
            user_id=user_id,
            timeout=timeout,
            max_retries=max_retries,
        )
    except Exception as first_err:
        if "HTTP 401" not in str(first_err) or override_token:
            raise
        refreshed = _refresh_comick_access_token(user_id)
        if not refreshed:
            raise ValueError("Comick session expired. Click '1-Click Connect Comick' to reconnect.") from first_err
        return http_json_request(
            url,
            method=method,
            headers={"Authorization": f"Bearer {refreshed}"},
            json_body=json_body,
            user_id=user_id,
            timeout=timeout,
            max_retries=max_retries,
        )


def _format_comick_title_metadata(t: dict, requested_type: str = "manga") -> dict:
    """Converts a Comick /titles response entry into MediaVault's normalized metadata dict."""
    hid = str(t.get("hid") or "").strip()
    c_type = str(t.get("media_type") or "manga").lower()
    item_type = "anime" if c_type == "anime" else ("novel" if requested_type == "novel" else "manga")

    all_titles = _comick_entry_titles(t)
    primary = (all_titles[0] if all_titles else str(t.get("title") or "")).strip()
    alts = [x for x in all_titles if x.lower() != primary.lower()]

    ext_ids = t.get("external_ids") or {}
    raw_al = str(ext_ids.get("anilist") or "").strip()
    raw_mal = str(ext_ids.get("myanimelist") or "").strip()
    ani_id = int(raw_al) if raw_al.isdigit() else None
    mal_id = int(raw_mal) if raw_mal.isdigit() else None

    pub_status_num = t.get("status") if "status" in t and not isinstance(t.get("status_name"), str) else t.get("publication_status")
    rel_status = _PUB_STATUS_MAP.get(pub_status_num, "")

    # Comick warns that last_released_number is not a reliable final chapter count for ongoing manga.
    if item_type == "anime":
        total_units = _safe_int(t.get("total_units"), 0)
    elif pub_status_num == 2 and t.get("last_released_number"):
        total_units = _safe_int(t.get("last_released_number"), 0)
    else:
        total_units = 0

    return {
        "catalog_key": f"comick-{item_type}-{hid}",
        "comickHid": hid,
        "type": item_type,
        "anilistId": ani_id,
        "malId": mal_id,
        "title": primary,
        "altTitles": " | ".join(sorted(set(alts))[:10]),
        "thumbnail": str(t.get("cover_url") or "").strip(),
        "total": total_units,
        "genres": [],
        "description": str(t.get("description") or "").strip()[:3000],
        "release_status": rel_status,
        "season_year": _safe_int(t.get("year"), 0),
        "mean_score": _safe_int(float(t.get("bayesian_rating") or 0) * 10, 0),
        "comick_url": str(t.get("url") or "").strip(),
    }


def search_comick_titles(user_id: str, query_str: str, media_type: str = "manga", limit: int = 8) -> list:
    """
    Searches Comick's tracker title lookup (`GET /integrations/v1/titles`).
    Returns an empty list silently if the user hasn't linked Comick yet.
    """
    if not user_id or not _resolve_active_token(user_id, "comick"):
        return []
    clean_q = str(query_str or "").strip()[:100]
    if len(clean_q) < 2:
        return []

    req_type = str(media_type or "manga").lower().strip()
    comick_media = "anime" if req_type == "anime" else "manga"
    safe_limit = min(max(int(limit or 8), 1), 20)

    try:
        res = _comick_api_request(
            user_id,
            "GET",
            "/titles",
            params={"q": clean_q, "media_type": comick_media, "limit": safe_limit},
            timeout=12,
            max_retries=1,
        )
        rows = res.get("data") or []
        return [_format_comick_title_metadata(r, requested_type=req_type) for r in rows if r.get("hid")]
    except Exception as e:
        log_error("COMICK_TITLE_SEARCH", f"Comick title search failed for '{clean_q}'", str(e), user_id=user_id)
        return []


def _fetch_full_comick_library(user_id: str, override_token: str = None) -> list:
    """Paginates through GET /integrations/v1/me/library using Comick's opaque cursors."""
    all_entries = []
    cursor = None
    seen_cursors = set()

    while True:
        params = {"limit": 100}
        if cursor:
            params["cursor"] = cursor
        page = _comick_api_request(
            user_id,
            "GET",
            "/me/library",
            params=params,
            override_token=override_token,
            timeout=20,
            max_retries=2,
        )
        entries = page.get("data") or []
        all_entries.extend(entries)

        next_cursor = page.get("next_cursor")
        if not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    return all_entries


def _map_comick_status_to_local(status_int: int, is_reading: bool) -> str:
    if status_int == 2:
        return "Completed"
    if status_int == 3:
        return "On Hold"
    if status_int == 4:
        return "Dropped"
    if status_int == 5:
        return "Plan to Read" if is_reading else "Plan to Watch"
    return "Reading" if is_reading else "Watching"


def _map_local_status_to_comick(status_str: str) -> int:
    st = str(status_str or "").strip()
    if st == "Completed":
        return 2
    if st == "On Hold":
        return 3
    if st == "Dropped":
        return 4
    if st in ("Plan to Watch", "Plan to Read", "To Review"):
        return 5
    return 1


def pull_from_comick(user_id: str, override_token: str = None, dry_run: bool = False):
    remote_entries = _fetch_full_comick_library(user_id, override_token=override_token)
    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    hid_map = _load_comick_hid_map(user_id)
    hid_to_item_id = {str(h): str(iid) for iid, h in hid_map.items() if h}

    existing_by_id = {str(i["id"]): i for i in existing_items}
    existing_keys_by_id = {
        str(i["id"]): _title_match_keys(_item_all_titles(i))
        for i in existing_items
    }

    synced_batch = []
    catalog_batch = []
    updated_hid_map = dict(hid_map)

    for entry in remote_entries:
        hid = str(entry.get("hid") or "").strip()
        if not hid:
            continue

        c_media = str(entry.get("media_type") or "manga").lower()
        item_type = "anime" if c_media == "anime" else "manga"
        remote_titles = _comick_entry_titles(entry)
        primary = (remote_titles[0] if remote_titles else str(entry.get("title") or "Untitled")).strip()
        remote_keys = _title_match_keys(remote_titles)

        # Priority 1: Exact stored HID mapping or comick-{hid} ID
        match = None
        mapped_id = hid_to_item_id.get(hid)
        if mapped_id and mapped_id in existing_by_id:
            match = existing_by_id[mapped_id]
        if not match and f"comick-{hid}" in existing_by_id:
            match = existing_by_id[f"comick-{hid}"]

        # Priority 2: Cross-match local (Main + Alt Titles) <-> Comick titles[]
        if not match and remote_keys:
            match = next(
                (
                    i for i in existing_items
                    if _is_compatible_type(i.get("type"), c_media)
                    and bool(existing_keys_by_id.get(str(i.get("id")), set()) & remote_keys)
                ),
                None,
            )

        if match and match.get("type") == "novel" and c_media == "manga":
            item_type = "novel"

        final_id = match["id"] if match else f"comick-{hid}"
        final_title = match["title"] if (match and match.get("title")) else primary
        updated_hid_map[str(final_id)] = hid

        alt_set = set(_split_alt_titles(match.get("altTitles")) if match else [])
        for cand in remote_titles:
            if cand.lower() != final_title.lower():
                alt_set.add(cand)

        is_reading = item_type in ("manga", "novel")
        mapped_st = _map_comick_status_to_local(_safe_int(entry.get("status"), 1), is_reading)

        # Comick: a null progress object does not imply zero chapters read — preserve local progress if null.
        prog_obj = entry.get("progress")
        if isinstance(prog_obj, dict) and prog_obj.get("number") not in (None, ""):
            remote_prog = max(0, _safe_int(prog_obj.get("number"), 0))
        else:
            remote_prog = _safe_int(match.get("progress"), 0) if match else 0

        mapped_st = preserve_caught_up_status(match, mapped_st, remote_prog)

        raw_rating = entry.get("rating")
        remote_score = _safe_int(round(float(raw_rating)), 0) if raw_rating not in (None, "") else 0
        local_score = _safe_int(match.get("score"), 0) if match else 0

        pub_status = _PUB_STATUS_MAP.get(entry.get("publication_status"), "")
        if item_type == "anime":
            remote_total = _safe_int(entry.get("total_units"), 0)
        elif entry.get("publication_status") == 2 and entry.get("last_released_number"):
            remote_total = _safe_int(entry.get("last_released_number"), 0)
        else:
            remote_total = 0

        progressed_at = str(entry.get("progressed_at") or "").strip()
        last_consumed = progressed_at[:10] if len(progressed_at) >= 10 else (match.get("last_consumed_at", "") if match else "")

        cover_url = str(entry.get("cover_url") or "").strip()
        final_thumb = (match.get("thumbnail", "") if match else "") or cover_url

        item_payload = {
            **(match or {}),
            "id": final_id,
            "type": item_type,
            "title": final_title,
            "altTitles": " | ".join(sorted(alt_set)[:12]),
            "thumbnail": final_thumb,
            "status": mapped_st,
            "progress": remote_prog,
            "total": remote_total or (_safe_int(match.get("total"), 0) if match else 0),
            "score": remote_score or local_score,
            "release_status": pub_status or (match.get("release_status", "") if match else ""),
            "last_consumed_at": last_consumed or None,
            "is_shared": bool(match.get("is_shared", False)) if match else False,
        }
        synced_batch.append(item_payload)

        if cover_url:
            catalog_batch.append({
                **item_payload,
                "catalog_key": f"comick-{item_type}-{hid}",
                "mean_score": _safe_int(float(entry.get("bayesian_rating") or 0) * 10, 0),
            })

    if dry_run:
        return compute_pull_dry_run(existing_items, synced_batch, "Comick")

    snap_id = save_items_batch(user_id, synced_batch, source="api", snapshot_label="Comick Pull")
    _save_comick_hid_map(user_id, updated_hid_map)
    if catalog_batch:
        upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "Comick Pull Complete",
        f"Synced {len(synced_batch)} titles from Comick.dev (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(synced_batch), "snapshot_id": snap_id}


def _resolve_comick_hid_for_item(user_id: str, item: dict, hid_map: dict, remote_by_key: dict) -> str:
    """Resolves a title's opaque Comick HID using stored map, remote library, or /titles search."""
    direct = str(item.get("comickHid") or "").strip()
    if direct:
        return direct

    item_id = str(item.get("id") or "")
    if item_id in hid_map and hid_map[item_id]:
        return str(hid_map[item_id])
    if item_id.startswith("comick-") and len(item_id) > 7:
        return item_id[7:]

    mtype = str(item.get("type") or "manga").lower()
    comick_media = "anime" if mtype == "anime" else "manga"
    item_titles = _item_all_titles(item)
    item_keys = _title_match_keys(item_titles)

    # Check already-prefetched remote library titles first (zero extra API calls)
    for k in item_keys:
        found_hid = remote_by_key.get((comick_media, k))
        if found_hid:
            return found_hid

    # Live lookup via GET /integrations/v1/titles across Main + up to 3 Alt titles
    item_al = str(item.get("anilistId") or "").strip()
    item_mal = str(item.get("malId") or "").strip()

    for cand in item_titles[:4]:
        if len(cand) < 2:
            continue
        try:
            res = _comick_api_request(
                user_id,
                "GET",
                "/titles",
                params={"q": cand[:100], "media_type": comick_media, "limit": 6},
                timeout=12,
                max_retries=1,
            )
            rows = res.get("data") or []
            # Priority 1: Exact external_ids match (AniList or MAL)
            for r in rows:
                ext = r.get("external_ids") or {}
                if item_al and str(ext.get("anilist") or "").strip() == item_al:
                    return str(r.get("hid") or "")
                if item_mal and str(ext.get("myanimelist") or "").strip() == item_mal:
                    return str(r.get("hid") or "")
            # Priority 2: Normalized title overlap across Comick localized titles[]
            for r in rows:
                if _title_match_keys(_comick_entry_titles(r)) & item_keys:
                    return str(r.get("hid") or "")
            time.sleep(0.2)
        except Exception:
            pass

    return ""


def push_to_comick(user_id: str, items: list, override_token: str = None, dry_run: bool = False):
    if not _resolve_active_token(user_id, "comick", override_token):
        raise ValueError("Not connected to Comick. Click '1-Click Connect Comick' first.")

    hid_map = _load_comick_hid_map(user_id)
    hid_map_changed = False

    remote_state = {}
    remote_by_key = {}

    if len(items) > 1 or dry_run:
        try:
            remote_entries = _fetch_full_comick_library(user_id, override_token=override_token)
            for e in remote_entries:
                hid = str(e.get("hid") or "").strip()
                if not hid:
                    continue
                prog_obj = e.get("progress")
                rem_prog = _safe_int(prog_obj.get("number"), 0) if isinstance(prog_obj, dict) else 0
                raw_r = e.get("rating")
                rem_score = _safe_int(round(float(raw_r)), 0) if raw_r not in (None, "") else 0
                remote_state[hid] = (_safe_int(e.get("status"), 1), rem_prog, rem_score)

                c_media = str(e.get("media_type") or "manga").lower()
                for k in _title_match_keys(_comick_entry_titles(e)):
                    remote_by_key.setdefault((c_media, k), hid)
        except Exception as e:
            log_error("COMICK_DELTA_PREFETCH", "Could not prefetch Comick library", str(e), user_id=user_id)

    synced, skipped, failed, local_only_skipped = 0, 0, 0, 0
    dry_run_changes = []

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        mtype = str(item.get("type") or "manga").lower()
        if mtype not in ("anime", "manga", "novel"):
            skipped += 1
            continue

        item_id = str(item.get("id") or "")
        hid = _resolve_comick_hid_for_item(user_id, item, hid_map, remote_by_key) if (not dry_run or item_id in hid_map or item_id.startswith("comick-") or remote_by_key) else ""
        if not hid:
            skipped += 1
            continue

        if item_id and hid_map.get(item_id) != hid:
            hid_map[item_id] = hid
            hid_map_changed = True

        status_int = _map_local_status_to_comick(item.get("status", ""))
        prog = max(0, _safe_int(item.get("progress"), 0))
        score = _safe_int(item.get("score"), 0)

        existing = remote_state.get(hid)
        if existing:
            rem_st, rem_prog, rem_score = existing
            if rem_st == status_int and rem_prog == prog and (score == 0 or rem_score == score):
                skipped += 1
                continue

        if dry_run:
            synced += 1
            dry_run_changes.append({"title": item.get("title"), "status": status_int, "progress": prog})
            continue

        # Strict LibraryWrite schema (additionalProperties: false; rating must be 1-10 or omitted)
        body = {"status": status_int}
        if prog > 0:
            body["progress"] = {"number": str(prog)}
        if 1 <= score <= 10:
            body["rating"] = score

        try:
            _comick_api_request(
                user_id,
                "PUT",
                f"/me/library/{urllib.parse.quote(hid, safe='')}",
                json_body=body,
                override_token=override_token,
                timeout=15,
                max_retries=2,
            )
            synced += 1
            time.sleep(0.25)
        except Exception as e:
            failed += 1
            log_error("COMICK_PUSH_ITEM", f"Failed pushing '{item.get('title')}' (hid={hid})", str(e), user_id=user_id)

    if hid_map_changed and not dry_run:
        _save_comick_hid_map(user_id, hid_map)

    if dry_run:
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "Comick",
            "would_sync_count": synced,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": dry_run_changes[:12],
        }

    if len(items) > 1:
        add_user_notification(
            user_id,
            "Comick Push Summary",
            f"Synced {synced} titles. Unchanged/Skipped: {skipped} (Local-only excluded: {local_only_skipped}), Failed: {failed}.",
            badge="SYNC",
        )
    return {"synced": synced, "skipped": skipped, "failed": failed, "local_only_excluded": local_only_skipped}