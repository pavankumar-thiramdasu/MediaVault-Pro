# ==============================================================================
# MediaVault Pro v6.4 — MangaBaka API v1 Full Tracker (integrations/mangabaka.py)
# ==============================================================================
# - Scope: Full Manga / Manhwa / Manhua / Light & Web Novel tracker (skips anime).
# - API base: https://api.mangabaka.org/v1 (~60 req/min rate limit).
# - OAuth2 PKCE (S256) with automatic 401 refresh-token rotation.
# - Completion safeguard: Never pushes `completed` for an ongoing/uncompleted series.
# ==============================================================================

import base64
import threading
import time
import urllib.parse

from database import (
    get_all_items,
    get_user_settings,
    update_user_settings,
    save_item,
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

MANGABAKA_API_BASE = "https://api.mangabaka.org/v1"
MANGABAKA_AUTHORIZE_URL = "https://mangabaka.org/auth/oauth2/authorize"
MANGABAKA_TOKEN_URL = "https://mangabaka.org/auth/oauth2/token"

# ~60 req/min budget -> space calls at least 1.05s apart across threads
_MB_RATE_LOCK = threading.Lock()
_MB_LAST_REQ_TS = 0.0
_MB_MIN_INTERVAL_SEC = 1.05

_TRACKED_LOCAL_TYPES = ("manga", "novel")

_MB_PUB_STATUS_MAP = {
    "releasing": "RELEASING",
    "ongoing": "RELEASING",
    "completed": "FINISHED",
    "finished": "FINISHED",
    "hiatus": "HIATUS",
    "cancelled": "CANCELLED",
    "canceled": "CANCELLED",
    "upcoming": "NOT_YET_RELEASED",
    "not_yet_released": "NOT_YET_RELEASED",
}

_CONFIRMED_COMPLETED_PUB_STATUSES = {"FINISHED", "COMPLETED"}


def _mb_rate_limit_wait() -> None:
    global _MB_LAST_REQ_TS
    with _MB_RATE_LOCK:
        now = time.monotonic()
        wait = _MB_MIN_INTERVAL_SEC - (now - _MB_LAST_REQ_TS)
        if wait > 0:
            time.sleep(wait)
        _MB_LAST_REQ_TS = time.monotonic()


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
    out, seen = [], set()
    for cand in [item.get("title"), *_split_alt_titles(item.get("altTitles"))]:
        s = str(cand or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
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


def _extract_series_titles(series: dict) -> list:
    out, seen = [], set()

    def _add(val):
        s = str(val or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)

    _add(series.get("title"))
    _add(series.get("romanized_title"))
    _add(series.get("native_title"))

    sec = series.get("secondary_titles") or {}
    if isinstance(sec, dict):
        for lang_entries in sec.values():
            if isinstance(lang_entries, list):
                for entry in lang_entries:
                    if isinstance(entry, dict):
                        _add(entry.get("title"))
                    elif isinstance(entry, str):
                        _add(entry)
    elif isinstance(sec, list):
        for entry in sec:
            if isinstance(entry, dict):
                _add(entry.get("title"))
            elif isinstance(entry, str):
                _add(entry)
    return out


def _extract_series_cover(series: dict) -> str:
    cover = series.get("cover")
    if isinstance(cover, str):
        return cover.strip()
    if isinstance(cover, dict):
        for size_key in ("x350", "x250", "raw", "x150"):
            bucket = cover.get(size_key)
            if isinstance(bucket, dict):
                url = bucket.get("x1") or bucket.get("x2") or bucket.get("url")
                if url:
                    return str(url).strip()
            elif isinstance(bucket, str) and bucket.strip():
                return bucket.strip()
    return str(series.get("cover_url") or "").strip()


def _extract_source_ids(series: dict) -> dict:
    src = series.get("source") or {}
    out = {"anilistId": None, "malId": None, "mangaupdatesId": None}
    if not isinstance(src, dict):
        return out

    def _pull_id(node):
        if isinstance(node, dict):
            return node.get("id")
        return node

    al = _pull_id(src.get("anilist"))
    mal = _pull_id(src.get("my_anime_list"))
    mu = _pull_id(src.get("manga_updates"))

    if al is not None and str(al).isdigit():
        out["anilistId"] = int(al)
    if mal is not None and str(mal).isdigit():
        out["malId"] = int(mal)
    if mu is not None and str(mu).isdigit():
        out["mangaupdatesId"] = int(mu)
    return out


def _normalize_mb_pub_status(raw_status) -> str:
    s = str(raw_status or "").strip().lower()
    return _MB_PUB_STATUS_MAP.get(s, s.upper() if s else "")


def _infer_local_type(series: dict, fallback_type: str = "manga") -> str:
    raw_t = str(series.get("type") or "").strip().lower()
    if raw_t == "novel":
        return "novel"
    if fallback_type == "novel":
        return "novel"
    return "manga"


def _format_mangabaka_series(series: dict, fallback_type: str = "manga") -> dict:
    mb_id = _safe_int(series.get("id"), 0)
    if not mb_id:
        return {}
    item_type = _infer_local_type(series, fallback_type=fallback_type)
    all_titles = _extract_series_titles(series)
    primary = all_titles[0] if all_titles else str(series.get("title") or "Untitled").strip()
    alts = [t for t in all_titles if t.lower() != primary.lower()]
    ext = _extract_source_ids(series)
    rel_status = _normalize_mb_pub_status(series.get("status"))
    genres = [str(g).strip() for g in (series.get("genres") or []) if g and str(g).strip()]
    rating_val = series.get("rating")
    mean_score = _safe_int(round(float(rating_val)), 0) if rating_val not in (None, "") else 0

    return {
        "catalog_key": f"mangabaka-{item_type}-{mb_id}",
        "type": item_type,
        "mangabakaId": mb_id,
        "anilistId": ext["anilistId"],
        "malId": ext["malId"],
        "mangaupdatesId": ext["mangaupdatesId"],
        "title": primary,
        "altTitles": " | ".join(sorted(set(alts))[:12]),
        "thumbnail": _extract_series_cover(series),
        "total": _safe_int(series.get("total_chapter"), 0),
        "genres": genres[:10],
        "description": str(series.get("description") or "").strip()[:3000],
        "release_status": rel_status,
        "season_year": _safe_int(series.get("year"), 0),
        "mean_score": mean_score,
    }


def _refresh_mangabaka_access_token(user_id: str) -> str:
    """Exchanges the stored MangaBaka refresh_token for a new access_token."""
    settings = get_user_settings(user_id)
    refresh_token = (settings.get("mangabaka_refresh_token") or "").strip()
    if not refresh_token:
        return ""

    client_id, client_secret = get_effective_oauth_creds(user_id, "mangabaka")
    if not client_id:
        return ""

    form = {
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }
    req_headers = {}
    if client_secret:
        req_headers["Authorization"] = _basic_auth_header(client_id, client_secret)
    else:
        form["client_id"] = client_id

    try:
        _mb_rate_limit_wait()
        token_data = http_json_request(
            MANGABAKA_TOKEN_URL,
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
        to_save = {"mangabaka_access_token": new_access}
        if token_data.get("refresh_token"):
            to_save["mangabaka_refresh_token"] = token_data["refresh_token"].strip()
        update_user_settings(user_id, to_save)
        return new_access
    except Exception as e:
        log_error("MANGABAKA_TOKEN_REFRESH", "Failed refreshing MangaBaka OAuth token", str(e), user_id=user_id)
        return ""


def _mangabaka_api_request(
    user_id: str,
    method: str,
    path: str,
    params: dict = None,
    json_body=None,
    override_token: str = None,
    require_auth: bool = True,
    timeout: int = 20,
    max_retries: int = 2,
):
    """Rate-limited MangaBaka API v1 client with automatic 401 refresh-and-retry."""
    headers = {}
    token = ""
    if require_auth:
        token = _resolve_active_token(user_id, "mangabaka", override_token)
        if not token:
            raise ValueError("Not connected to MangaBaka. Click '1-Click Connect MangaBaka' first.")
        headers["Authorization"] = f"Bearer {token}"

    url = f"{MANGABAKA_API_BASE}{path}"
    if params:
        clean = {k: v for k, v in params.items() if v is not None and v != ""}
        if clean:
            url = f"{url}?{urllib.parse.urlencode(clean)}"

    _mb_rate_limit_wait()
    try:
        return http_json_request(
            url,
            method=method,
            headers=headers,
            json_body=json_body,
            user_id=user_id,
            timeout=timeout,
            max_retries=max_retries,
        )
    except Exception as first_err:
        if not require_auth or "HTTP 401" not in str(first_err) or override_token:
            raise
        refreshed = _refresh_mangabaka_access_token(user_id)
        if not refreshed:
            raise ValueError("MangaBaka session expired. Click '1-Click Connect MangaBaka' to reconnect.") from first_err
        headers["Authorization"] = f"Bearer {refreshed}"
        _mb_rate_limit_wait()
        return http_json_request(
            url,
            method=method,
            headers=headers,
            json_body=json_body,
            user_id=user_id,
            timeout=timeout,
            max_retries=max_retries,
        )


def search_mangabaka_series(query_str: str, media_type: str = "manga", limit: int = 5, user_id: str = "") -> list:
    """Public MangaBaka series search (no OAuth required) for metadata enrichment & matching."""
    mtype = str(media_type or "manga").lower().strip()
    if mtype not in _TRACKED_LOCAL_TYPES:
        return []
    clean_q = str(query_str or "").strip()[:100]
    if len(clean_q) < 2:
        return []

    try:
        res = _mangabaka_api_request(
            user_id,
            "GET",
            "/series/search",
            params={"q": clean_q, "limit": min(max(int(limit or 5), 1), 20)},
            require_auth=False,
            timeout=15,
            max_retries=1,
        )
        rows = res.get("data") or []
        return [
            fmt for fmt in (_format_mangabaka_series(r, fallback_type=mtype) for r in rows if isinstance(r, dict))
            if fmt.get("mangabakaId")
        ]
    except Exception as e:
        log_error("MANGABAKA_SEARCH", f"MangaBaka search failed for '{clean_q}'", str(e), user_id=user_id)
        return []


def lookup_mangabaka_by_source(source_name: str, foreign_id, media_type: str = "manga", user_id: str = "") -> dict:
    """Resolves a series directly via /v1/source/{anilist|my-anime-list|manga-updates}/{id}."""
    if not foreign_id or str(media_type or "manga").lower() not in _TRACKED_LOCAL_TYPES:
        return {}
    safe_src = urllib.parse.quote(str(source_name).strip(), safe="")
    safe_fid = urllib.parse.quote(str(foreign_id).strip(), safe="")
    try:
        res = _mangabaka_api_request(
            user_id,
            "GET",
            f"/source/{safe_src}/{safe_fid}",
            require_auth=False,
            timeout=12,
            max_retries=1,
        )
        data = res.get("data")
        series = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else None)
        return _format_mangabaka_series(series, fallback_type=media_type) if series else {}
    except Exception:
        return {}


def _map_mb_state_to_local(state_str: str) -> str:
    s = str(state_str or "").strip().lower()
    if s == "completed":
        return "Completed"
    if s in ("paused", "on_hold"):
        return "On Hold"
    if s == "dropped":
        return "Dropped"
    if s in ("plan_to_read", "considering", "planning"):
        return "Plan to Read"
    return "Reading"


def _safe_mangabaka_push_state(item: dict, remote_pub_status: str = "") -> tuple:
    """
    Maps MediaVault status -> MangaBaka library state with a strict Completion Safeguard:
    NEVER auto-marks an ongoing / uncompleted series as `completed` on push unless its
    publication status is explicitly confirmed as completed/finished.
    Returns (state_str, safeguarded_bool).
    """
    st = str(item.get("status") or "").strip()
    if st == "On Hold":
        return "paused", False
    if st == "Dropped":
        return "dropped", False
    if st in ("Plan to Read", "Plan to Watch", "To Review"):
        return "plan_to_read", False

    if st == "Completed":
        effective_pub = _normalize_mb_pub_status(remote_pub_status) or _normalize_mb_pub_status(item.get("release_status"))
        if effective_pub in _CONFIRMED_COMPLETED_PUB_STATUSES:
            return "completed", False
        # Ongoing, hiatus, upcoming, or unverified publication status -> keep as `reading`
        return "reading", True

    return "reading", False


def _fetch_full_mangabaka_library(user_id: str, override_token: str = None) -> list:
    """Paginates GET /v1/my/library safely under the 60 req/min rate limit."""
    all_rows = []
    page = 1
    while page <= 50:
        res = _mangabaka_api_request(
            user_id,
            "GET",
            "/my/library",
            params={"page": page, "limit": 100},
            override_token=override_token,
            require_auth=True,
            timeout=20,
            max_retries=2,
        )
        rows = res.get("data") or []
        if not rows:
            break
        all_rows.extend(rows)

        pagination = res.get("pagination") or {}
        has_next = bool(pagination.get("next")) or (
            _safe_int(pagination.get("page"), page) < _safe_int(pagination.get("total_pages"), 1)
        )
        if not has_next and len(rows) < 100:
            break
        if not has_next and pagination:
            break
        page += 1
    return all_rows


def pull_from_mangabaka(user_id: str, override_token: str = None, dry_run: bool = False):
    remote_rows = _fetch_full_mangabaka_library(user_id, override_token=override_token)
    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)

    existing_keys_by_id = {
        str(i["id"]): _title_match_keys(_item_all_titles(i))
        for i in existing_items
    }

    synced_batch = []
    catalog_batch = []

    for row in remote_rows:
        if not isinstance(row, dict):
            continue
        series = row.get("Series") or row.get("series") or {}
        entry = row.get("entry") if isinstance(row.get("entry"), dict) else row
        mb_id = _safe_int(row.get("series_id") or entry.get("series_id") or series.get("id"), 0)
        if not mb_id:
            continue

        item_type = _infer_local_type(series, fallback_type="manga")
        ext_ids = _extract_source_ids(series)
        remote_titles = _extract_series_titles(series)
        primary = (remote_titles[0] if remote_titles else f"MangaBaka #{mb_id}").strip()
        remote_keys = _title_match_keys(remote_titles)

        # Priority 1: Exact ID match (mangabakaId, anilistId, malId, mangaupdatesId)
        match = next(
            (
                i for i in existing_items
                if i.get("type") in _TRACKED_LOCAL_TYPES and (
                    _safe_int(i.get("mangabakaId"), 0) == mb_id
                    or (ext_ids["anilistId"] and _safe_int(i.get("anilistId"), 0) == ext_ids["anilistId"])
                    or (ext_ids["malId"] and _safe_int(i.get("malId"), 0) == ext_ids["malId"])
                    or (ext_ids["mangaupdatesId"] and _safe_int(i.get("mangaupdatesId"), 0) == ext_ids["mangaupdatesId"])
                )
            ),
            None,
        )
        # Priority 2: Cross-match Main + Alt titles
        if not match and remote_keys:
            match = next(
                (
                    i for i in existing_items
                    if i.get("type") in _TRACKED_LOCAL_TYPES
                    and bool(existing_keys_by_id.get(str(i["id"]), set()) & remote_keys)
                ),
                None,
            )

        if match and match.get("type") == "novel":
            item_type = "novel"

        final_title = match["title"] if (match and match.get("title")) else primary
        alt_set = set(_split_alt_titles(match.get("altTitles")) if match else [])
        for cand in remote_titles:
            if cand.lower() != final_title.lower():
                alt_set.add(cand)

        remote_prog_raw = entry.get("progress_chapter")
        remote_prog = max(0, _safe_int(remote_prog_raw, 0)) if remote_prog_raw not in (None, "") else (
            _safe_int(match.get("progress"), 0) if match else 0
        )
        mapped_st = _map_mb_state_to_local(entry.get("state") or entry.get("status"))
        mapped_st = preserve_caught_up_status(match, mapped_st, remote_prog)

        raw_rating = entry.get("rating")
        remote_score = 0
        if raw_rating not in (None, ""):
            r_num = float(raw_rating)
            # MangaBaka ratings can be 0-100 or 0-10; normalize cleanly to MediaVault's 0-10 scale
            remote_score = min(10, max(0, int(round(r_num / 10.0)) if r_num > 10 else int(round(r_num))))
        local_score = _safe_int(match.get("score"), 0) if match else 0

        rel_status = _normalize_mb_pub_status(series.get("status"))
        remote_total = _safe_int(series.get("total_chapter"), 0)
        cover_url = _extract_series_cover(series)
        remote_notes = str(entry.get("note") or "").strip()
        local_notes = str(match.get("notes") or "").strip() if match else ""
        remote_genres = [str(g).strip() for g in (series.get("genres") or []) if g and str(g).strip()]

        item_payload = {
            **(match or {}),
            "id": match["id"] if match else f"mangabaka-{mb_id}",
            "type": item_type,
            "mangabakaId": mb_id,
            "anilistId": ext_ids["anilistId"] or (match.get("anilistId") if match else None),
            "malId": ext_ids["malId"] or (match.get("malId") if match else None),
            "mangaupdatesId": ext_ids["mangaupdatesId"] or (match.get("mangaupdatesId") if match else None),
            "title": final_title,
            "altTitles": " | ".join(sorted(alt_set)[:12]),
            "thumbnail": (match.get("thumbnail", "") if match else "") or cover_url,
            "status": mapped_st,
            "progress": remote_prog,
            "total": remote_total or (_safe_int(match.get("total"), 0) if match else 0),
            "score": remote_score or local_score,
            "notes": local_notes or remote_notes,
            "genres": (match.get("genres") if (match and match.get("genres")) else remote_genres),
            "description": (match.get("description", "") if match else "") or str(series.get("description") or "").strip()[:3000],
            "release_status": rel_status or (match.get("release_status", "") if match else ""),
            "season_year": _safe_int(series.get("year"), 0) or (_safe_int(match.get("season_year"), 0) if match else 0),
            "is_shared": bool(match.get("is_shared", False)) if match else False,
        }
        synced_batch.append(item_payload)

        if cover_url or remote_titles:
            catalog_batch.append({
                **item_payload,
                "catalog_key": f"mangabaka-{item_type}-{mb_id}",
                "mean_score": _safe_int(series.get("rating"), 0),
            })

    if dry_run:
        return compute_pull_dry_run(existing_items, synced_batch, "MangaBaka")

    snap_id = save_items_batch(user_id, synced_batch, source="api", snapshot_label="MangaBaka Pull")
    if catalog_batch:
        upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "MangaBaka Pull Complete",
        f"Synced {len(synced_batch)} manga/novel titles from MangaBaka (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(synced_batch), "snapshot_id": snap_id}


def _resolve_mangabaka_id_for_item(user_id: str, item: dict, remote_by_key: dict) -> tuple:
    """
    Resolves (mangabaka_id, pub_status) via stored ID -> foreign ID endpoints
    -> remote library title cache -> /v1/series/search across Main + Alt titles.
    """
    direct = _safe_int(item.get("mangabakaId") or item.get("mangabaka_id"), 0)
    if direct > 0:
        return direct, str(item.get("release_status") or "")

    mtype = str(item.get("type") or "manga").lower()
    item_titles = _item_all_titles(item)
    item_keys = _title_match_keys(item_titles)

    for k in item_keys:
        hit = remote_by_key.get(k)
        if hit:
            return hit[0], hit[1]

    for src_slug, id_key in (
        ("anilist", "anilistId"),
        ("my-anime-list", "malId"),
        ("manga-updates", "mangaupdatesId"),
    ):
        fid = item.get(id_key)
        if fid:
            meta = lookup_mangabaka_by_source(src_slug, fid, media_type=mtype, user_id=user_id)
            if meta.get("mangabakaId"):
                return int(meta["mangabakaId"]), meta.get("release_status", "")

    for cand in item_titles[:3]:
        hits = search_mangabaka_series(cand, media_type=mtype, limit=5, user_id=user_id)
        for h in hits:
            if _title_match_keys(_item_all_titles(h)) & item_keys:
                return int(h["mangabakaId"]), h.get("release_status", "")

    return 0, ""


def push_to_mangabaka(user_id: str, items: list, override_token: str = None, dry_run: bool = False):
    if not _resolve_active_token(user_id, "mangabaka", override_token):
        raise ValueError("Not connected to MangaBaka. Click '1-Click Connect MangaBaka' first.")

    remote_state = {}      # mb_id -> (state, progress_chapter, score_10, pub_status)
    remote_by_key = {}     # norm_title -> (mb_id, pub_status)

    if len(items) > 1 or dry_run:
        try:
            for row in _fetch_full_mangabaka_library(user_id, override_token=override_token):
                series = row.get("Series") or row.get("series") or {}
                entry = row.get("entry") if isinstance(row.get("entry"), dict) else row
                mb_id = _safe_int(row.get("series_id") or entry.get("series_id") or series.get("id"), 0)
                if not mb_id:
                    continue
                pub_st = _normalize_mb_pub_status(series.get("status"))
                rem_st = str(entry.get("state") or entry.get("status") or "").strip().lower()
                rem_prog = _safe_int(entry.get("progress_chapter"), 0)
                raw_r = entry.get("rating")
                rem_score = 0
                if raw_r not in (None, ""):
                    rn = float(raw_r)
                    rem_score = min(10, max(0, int(round(rn / 10.0)) if rn > 10 else int(round(rn))))
                remote_state[mb_id] = (rem_st, rem_prog, rem_score, pub_st)
                for k in _title_match_keys(_extract_series_titles(series)):
                    remote_by_key.setdefault(k, (mb_id, pub_st))
        except Exception as e:
            log_error("MANGABAKA_DELTA_PREFETCH", "Could not prefetch MangaBaka library", str(e), user_id=user_id)

    synced, skipped, failed, local_only_skipped, completion_safeguarded = 0, 0, 0, 0, 0
    dry_run_changes = []

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        mtype = str(item.get("type") or "").lower().strip()
        if mtype not in _TRACKED_LOCAL_TYPES:
            # Strictly skip anime, movie, tv
            skipped += 1
            continue

        mb_id = _safe_int(item.get("mangabakaId") or item.get("mangabaka_id"), 0)
        resolved_pub = ""
        if mb_id <= 0 and not dry_run:
            mb_id, resolved_pub = _resolve_mangabaka_id_for_item(user_id, item, remote_by_key)
            if mb_id > 0:
                item["mangabakaId"] = mb_id
                if resolved_pub and not item.get("release_status"):
                    item["release_status"] = resolved_pub
                save_item(user_id, item, source="api")
        elif mb_id <= 0 and dry_run:
            for k in _title_match_keys(_item_all_titles(item)):
                if k in remote_by_key:
                    mb_id, resolved_pub = remote_by_key[k]
                    break

        if mb_id <= 0:
            skipped += 1
            continue

        existing_remote = remote_state.get(mb_id)
        remote_pub = (existing_remote[3] if existing_remote else "") or resolved_pub

        # If local status is Completed and publication status is still unknown, verify via /v1/series/{id}
        if str(item.get("status") or "") == "Completed" and not remote_pub and not item.get("release_status") and not dry_run:
            try:
                s_res = _mangabaka_api_request(
                    user_id, "GET", f"/series/{mb_id}", require_auth=False, timeout=12, max_retries=1
                )
                s_data = s_res.get("data") or {}
                remote_pub = _normalize_mb_pub_status(s_data.get("status"))
            except Exception:
                remote_pub = ""

        mb_state, safeguarded = _safe_mangabaka_push_state(item, remote_pub_status=remote_pub)
        if safeguarded:
            completion_safeguarded += 1

        prog = max(0, _safe_int(item.get("progress"), 0))
        score = max(0, min(10, _safe_int(item.get("score"), 0)))

        if existing_remote:
            rem_st, rem_prog, rem_score, _ = existing_remote
            if rem_st == mb_state and rem_prog == prog and (score == 0 or rem_score == score):
                skipped += 1
                continue

        if dry_run:
            synced += 1
            dry_run_changes.append({
                "title": item.get("title"),
                "status": mb_state,
                "progress": prog,
                "completion_safeguarded": safeguarded,
            })
            continue

        payload = {
            "state": mb_state,
            "progress_chapter": prog,
        }
        if 1 <= score <= 10:
            payload["rating"] = score * 10  # MangaBaka 0-100 rating scale
        if item.get("notes"):
            payload["note"] = str(item["notes"]).strip()[:1000]

        method = "PATCH" if existing_remote else "POST"
        try:
            _mangabaka_api_request(
                user_id,
                method,
                f"/my/library/{mb_id}",
                json_body=payload,
                override_token=override_token,
                require_auth=True,
                timeout=15,
                max_retries=2,
            )
            synced += 1
        except Exception as push_err:
            # If POST returned 409 (already in library) or PATCH returned 404 (not in library), flip method once
            err_str = str(push_err)
            alt_method = "PATCH" if ("409" in err_str and method == "POST") else ("POST" if ("404" in err_str and method == "PATCH") else None)
            if alt_method:
                try:
                    _mangabaka_api_request(
                        user_id,
                        alt_method,
                        f"/my/library/{mb_id}",
                        json_body=payload,
                        override_token=override_token,
                        require_auth=True,
                        timeout=15,
                        max_retries=1,
                    )
                    synced += 1
                    continue
                except Exception as retry_err:
                    push_err = retry_err
            failed += 1
            log_error("MANGABAKA_PUSH_ITEM", f"Failed pushing '{item.get('title')}' (mb_id={mb_id})", str(push_err), user_id=user_id)

    if dry_run:
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "MangaBaka",
            "would_sync_count": synced,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "completion_safeguarded": completion_safeguarded,
            "sample_changes": dry_run_changes[:12],
        }

    if len(items) > 1:
        extra = f", Ongoing-completion safeguarded: {completion_safeguarded}" if completion_safeguarded else ""
        add_user_notification(
            user_id,
            "MangaBaka Push Summary",
            f"Synced {synced} titles. Unchanged/Skipped: {skipped} (Local-only excluded: {local_only_skipped}{extra}), Failed: {failed}.",
            badge="SYNC",
        )
    return {
        "synced": synced,
        "skipped": skipped,
        "failed": failed,
        "local_only_excluded": local_only_skipped,
        "completion_safeguarded": completion_safeguarded,
    }