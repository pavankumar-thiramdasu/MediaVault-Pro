# ==============================================================================
# MediaVault Pro v7.1 — Vault & Catalog Cache Query Repository
# (database/repositories/media/queries.py)
# ==============================================================================

import json
from datetime import datetime, timezone

from database.connection import DB_LOCK, get_db_connection
from database.repositories.media.helpers import (
    _compute_is_hiatus,
    _default_progress_unit,
    _extract_title_variants,
    _normalize_category_and_genres,
    _normalize_title,
    _parse_json_dict,
    _parse_json_list,
    _safe_int,
    _safe_manual_hiatus,
    _safe_optional_int,
)


def get_all_items(user_id: str, shared_only: bool = False, include_archived: bool = True, include_trashed: bool = True):
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            if shared_only:
                cur.execute(
                    "SELECT * FROM media WHERE user_id = ? AND is_shared = 1 AND is_trashed = 0",
                    (user_id,),
                )
            else:
                cur.execute("SELECT * FROM media WHERE user_id = ?", (user_id,))
            rows = cur.fetchall()

    items = []
    for r in rows:
        d = dict(r)
        raw_genres = _parse_json_list(d.get("genres"))
        norm_type, norm_genres = _normalize_category_and_genres(d.get("type"), raw_genres)
        d["type"] = norm_type
        d["genres"] = norm_genres
        d["custom_tags"] = _parse_json_list(d.get("custom_tags"))
        d["provenance"] = _parse_json_dict(d.get("provenance_json"))
        d["mangabakaId"] = _safe_optional_int(d.get("mangabaka_id"))
        d["mangaupdatesId"] = _safe_optional_int(d.get("mangaupdates_id"))
        d["mu_enriched_at"] = d.get("mu_enriched_at") or ""
        d["is_shared"] = bool(d.get("is_shared", 0))
        d["sync_locked"] = bool(d.get("sync_locked", 0))
        d["local_only"] = bool(d.get("local_only", 0))
        d["is_archived"] = bool(d.get("is_archived", 0))
        d["is_trashed"] = bool(d.get("is_trashed", 0))
        d["progress"] = _safe_int(d.get("progress"), 0)
        d["total"] = _safe_int(d.get("total"), 0)
        d["score"] = _safe_int(d.get("score"), 0)
        d["rewatch_count"] = _safe_int(d.get("rewatch_count"), 0)
        d["season_year"] = _safe_int(d.get("season_year"), 0)
        d["notes"] = d.get("notes") or ""
        d["progress_unit"] = str(d.get("progress_unit") or _default_progress_unit(norm_type)).lower().strip()
        d["release_season"] = (d.get("release_season") or "").upper()
        d["manual_hiatus"] = _safe_manual_hiatus(d.get("manual_hiatus"), 0)
        d["is_hiatus"] = _compute_is_hiatus(d.get("release_status") or "", d["manual_hiatus"])
        d["latest_released"] = max(0, _safe_int(d.get("latest_released"), 0))
        d["release_checked_at"] = d.get("release_checked_at") or ""
        d["unread_count"] = max(0, d["latest_released"] - d["progress"]) if d["latest_released"] > d["progress"] else 0
        if not include_archived and d["is_archived"]:
            continue
        if not include_trashed and d["is_trashed"]:
            continue
        items.append(d)
    return items


def upsert_catalog_items(items_list: list):
    if not items_list:
        return 0
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            count = 0
            for it in items_list:
                norm_type, norm_genres = _normalize_category_and_genres(
                    it.get("type", "anime"), _parse_json_list(it.get("genres"))
                )
                mb_id = _safe_optional_int(
                    it.get("mangabakaId") if it.get("mangabakaId") is not None else it.get("mangabaka_id")
                )
                mu_id = _safe_optional_int(
                    it.get("mangaupdatesId") if it.get("mangaupdatesId") is not None else it.get("mangaupdates_id")
                )
                ckey = it.get("catalog_key")
                if not ckey:
                    if it.get("anilistId"):
                        ckey = f"anilist-{norm_type}-{it['anilistId']}"
                    elif it.get("malId"):
                        ckey = f"mal-{norm_type}-{it['malId']}"
                    elif mb_id:
                        ckey = f"mangabaka-{norm_type}-{mb_id}"
                    elif mu_id:
                        ckey = f"mangaupdates-{norm_type}-{mu_id}"
                    elif it.get("simklId"):
                        ckey = f"simkl-{norm_type}-{it['simklId']}"
                    else:
                        ckey = f"cat-{norm_type}-{_normalize_title(it.get('title'))[:40]}"
                next_at = _safe_int(it.get("next_airing_at"), 0)
                airing_day = it.get("airing_day") or ""
                if next_at > 0 and not airing_day:
                    try:
                        airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
                    except Exception:
                        airing_day = ""

                cur.execute(
                    """
                    INSERT OR REPLACE INTO catalog_cache (
                        catalog_key, type, anilistId, malId, simklId, traktId, tmdbId, imdbId, mangabaka_id, mangaupdates_id,
                        title, altTitles, thumbnail, total, genres, description,
                        release_status, next_airing_ep, next_airing_at, airing_day,
                        release_season, season_year, mean_score, relations_json, cached_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ckey,
                        norm_type,
                        _safe_optional_int(it.get("anilistId")),
                        _safe_optional_int(it.get("malId")),
                        _safe_optional_int(it.get("simklId")),
                        _safe_optional_int(it.get("traktId")),
                        _safe_optional_int(it.get("tmdbId")),
                        it.get("imdbId"),
                        mb_id,
                        mu_id,
                        it.get("title", "Untitled"),
                        it.get("altTitles", ""),
                        it.get("thumbnail", ""),
                        _safe_int(it.get("total"), 0),
                        json.dumps(norm_genres),
                        it.get("description", ""),
                        it.get("release_status", ""),
                        _safe_int(it.get("next_airing_ep"), 0),
                        next_at,
                        airing_day,
                        str(it.get("release_season") or "").upper(),
                        _safe_int(it.get("season_year"), 0),
                        _safe_int(it.get("mean_score"), 0),
                        json.dumps(_parse_json_list(it.get("relations"))),
                        now_iso,
                    ),
                )
                count += 1
            conn.commit()
    return count


def search_local_catalog(query_str: str = "", media_type: str = None, limit: int = 24, exclude_user_id: str = None):
    owned_anilist, owned_mal, owned_simkl, owned_mb, owned_mu, owned_titles = set(), set(), set(), set(), set(), set()
    if exclude_user_id:
        user_items = get_all_items(exclude_user_id, include_archived=True, include_trashed=False)
        for ui in user_items:
            if ui.get("anilistId"):
                owned_anilist.add(_safe_int(ui["anilistId"]))
            if ui.get("malId"):
                owned_mal.add(_safe_int(ui["malId"]))
            if ui.get("simklId"):
                owned_simkl.add(_safe_int(ui["simklId"]))
            if ui.get("mangabakaId"):
                owned_mb.add(_safe_int(ui["mangabakaId"]))
            if ui.get("mangaupdatesId"):
                owned_mu.add(_safe_int(ui["mangaupdatesId"]))
            for v in _extract_title_variants(ui):
                owned_titles.add(v)

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            sql = "SELECT * FROM catalog_cache WHERE 1=1"
            params = []
            if media_type and media_type != "all":
                norm_t = "tv" if media_type == "kdrama" else media_type
                sql += " AND type = ?"
                params.append(norm_t)
            if query_str and query_str.strip():
                q_like = f"%{query_str.strip().lower()}%"
                sql += " AND (LOWER(title) LIKE ? OR LOWER(altTitles) LIKE ? OR LOWER(genres) LIKE ?)"
                params.extend([q_like, q_like, q_like])
            sql += " ORDER BY CASE WHEN next_airing_at > 0 THEN 0 ELSE 1 END, mean_score DESC, season_year DESC LIMIT ?"
            params.append(int(limit) * 4 if exclude_user_id else int(limit))
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()

    res = []
    for r in rows:
        d = dict(r)
        d["mangabakaId"] = _safe_optional_int(d.get("mangabaka_id"))
        d["mangaupdatesId"] = _safe_optional_int(d.get("mangaupdates_id"))
        if exclude_user_id:
            if d.get("anilistId") and _safe_int(d["anilistId"]) in owned_anilist:
                continue
            if d.get("malId") and _safe_int(d["malId"]) in owned_mal:
                continue
            if d.get("simklId") and _safe_int(d["simklId"]) in owned_simkl:
                continue
            if d.get("mangabakaId") and _safe_int(d["mangabakaId"]) in owned_mb:
                continue
            if d.get("mangaupdatesId") and _safe_int(d["mangaupdatesId"]) in owned_mu:
                continue
            if _extract_title_variants(d) & owned_titles:
                continue
        d["genres"] = _parse_json_list(d.get("genres"))
        d["relations"] = _parse_json_list(d.get("relations_json"))
        res.append(d)
        if len(res) >= int(limit):
            break
    return res


def get_catalog_stats():
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT type, COUNT(*) FROM catalog_cache GROUP BY type")
            by_type = {r[0]: r[1] for r in cur.fetchall()}
            cur.execute("SELECT MAX(cached_at) FROM catalog_cache")
            last_sync = cur.fetchone()[0]
    return {
        "total": sum(by_type.values()),
        "by_type": by_type,
        "last_sync": last_sync,
    }