# ==============================================================================
# MediaVault Pro v7.0 — On-Demand New Chapter / Episode Release Checker
# (integrations/release_checker.py)
# ==============================================================================
# Checks clean JSON APIs ONLY (zero scraping):
#   - Anime: AniList Public GraphQL (batched by anilistId / malId)
#   - Manga / Manhwa / Novels: MangaBaka v1 -> MangaDex API -> MangaUpdates v1
# Caches per-item check timestamps (`release_checked_at`, 24h TTL unless forced)
# and also refreshes `release_status` (auto-detecting HIATUS / FINISHED).
# ==============================================================================

import re
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

from database import _normalize_title, log_error
from integrations.http_client import http_json_request
from integrations.mangabaka import (
    _mangabaka_api_request,
    _normalize_mb_pub_status,
    lookup_mangabaka_by_source,
)
from integrations.mangaupdates import fetch_mangaupdates_series

RELEASE_CACHE_TTL_HOURS = 24

_MU_CHAPTER_RE = re.compile(r"(?:ch\.?|chapter[s]?)\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
_NUM_RE = re.compile(r"^\s*(\d+)")


def _safe_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        num = float(str(val).strip())
        if num != num:
            return default
        return max(0, int(num))
    except (ValueError, TypeError):
        return default


def _is_check_fresh(checked_at: str, ttl_hours: int = RELEASE_CACHE_TTL_HOURS) -> bool:
    raw = str(checked_at or "").strip()
    if not raw:
        return False
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt) < timedelta(hours=ttl_hours)
    except Exception:
        return False


def _batch_check_anime_anilist(anime_items: list, user_id: str = "") -> dict:
    """
    Batches up to 30 anime items per AniList GraphQL query to retrieve the
    latest aired episode (`nextAiringEpisode.episode - 1` or `episodes`) and
    live publication `status` (RELEASING / FINISHED / HIATUS).
    Returns dict keyed by item_id -> {"latest": int, "release_status": str, "next_airing_ep": int, "next_airing_at": int}.
    """
    out = {}
    by_al = {int(i["anilistId"]): i for i in anime_items if _safe_int(i.get("anilistId")) > 0}
    by_mal = {int(i["malId"]): i for i in anime_items if not _safe_int(i.get("anilistId")) and _safe_int(i.get("malId")) > 0}

    query_al = """
    query ($ids: [Int]) {
        Page(page: 1, perPage: 30) {
            media(id_in: $ids, type: ANIME) {
                id idMal status episodes
                nextAiringEpisode { episode airingAt }
            }
        }
    }
    """
    query_mal = """
    query ($malIds: [Int]) {
        Page(page: 1, perPage: 30) {
            media(idMal_in: $malIds, type: ANIME) {
                id idMal status episodes
                nextAiringEpisode { episode airingAt }
            }
        }
    }
    """

    def _apply_node(item: dict, node: dict):
        next_air = node.get("nextAiringEpisode") or {}
        next_ep = _safe_int(next_air.get("episode"), 0)
        next_at = _safe_int(next_air.get("airingAt"), 0)
        total_eps = _safe_int(node.get("episodes"), 0)
        rel_st = str(node.get("status") or "").upper()

        latest = 0
        if next_ep > 1:
            latest = next_ep - 1
        elif rel_st == "FINISHED" and total_eps > 0:
            latest = total_eps

        out[str(item["id"])] = {
            "latest": latest,
            "release_status": rel_st,
            "next_airing_ep": next_ep,
            "next_airing_at": next_at,
            "total": total_eps,
            "source": "AniList",
        }

    al_ids = list(by_al.keys())
    for start in range(0, len(al_ids), 30):
        chunk = al_ids[start:start + 30]
        try:
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={"query": query_al, "variables": {"ids": chunk}},
                user_id=user_id,
                timeout=15,
                max_retries=1,
            )
            for node in (res.get("data") or {}).get("Page", {}).get("media") or []:
                item = by_al.get(_safe_int(node.get("id")))
                if item:
                    _apply_node(item, node)
            if start + 30 < len(al_ids):
                time.sleep(0.8)
        except Exception as exc:
            log_error("RELEASE_CHECK_ANILIST", "AniList anime release batch failed", str(exc), user_id=user_id)

    mal_ids = list(by_mal.keys())
    for start in range(0, len(mal_ids), 30):
        chunk = mal_ids[start:start + 30]
        try:
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={"query": query_mal, "variables": {"malIds": chunk}},
                user_id=user_id,
                timeout=15,
                max_retries=1,
            )
            for node in (res.get("data") or {}).get("Page", {}).get("media") or []:
                item = by_mal.get(_safe_int(node.get("idMal")))
                if item:
                    _apply_node(item, node)
            if start + 30 < len(mal_ids):
                time.sleep(0.8)
        except Exception as exc:
            log_error("RELEASE_CHECK_ANILIST_MAL", "AniList MAL-ID release batch failed", str(exc), user_id=user_id)

    return out


def _check_manga_via_mangabaka(item: dict, user_id: str = "") -> dict:
    """Queries MangaBaka v1 public API for latest released chapter & hiatus status."""
    mb_id = _safe_int(item.get("mangabakaId") or item.get("mangabaka_id"), 0)
    series = None
    try:
        if mb_id > 0:
            res = _mangabaka_api_request(
                user_id, "GET", f"/series/{mb_id}", require_auth=False, timeout=12, max_retries=1
            )
            series = res.get("data") if isinstance(res, dict) else None
        else:
            for src_slug, id_key in (("anilist", "anilistId"), ("my-anime-list", "malId")):
                if item.get(id_key):
                    meta = lookup_mangabaka_by_source(src_slug, item[id_key], media_type=item.get("type", "manga"), user_id=user_id)
                    if meta.get("mangabakaId"):
                        return {
                            "latest": _safe_int(meta.get("total"), 0),
                            "release_status": meta.get("release_status", ""),
                            "mangabakaId": meta.get("mangabakaId"),
                            "source": "MangaBaka",
                        }
    except Exception:
        series = None

    if not isinstance(series, dict):
        return {}

    latest = max(
        _safe_int(series.get("latest_chapter"), 0),
        _safe_int(series.get("total_chapter"), 0),
    )
    rel_st = _normalize_mb_pub_status(series.get("status"))
    return {
        "latest": latest,
        "release_status": rel_st,
        "mangabakaId": _safe_int(series.get("id"), mb_id) or None,
        "source": "MangaBaka",
    }


def _check_manga_via_mangadex(item: dict, user_id: str = "") -> dict:
    """Queries MangaDex public REST API for latest released chapter & hiatus status."""
    title = str(item.get("title") or "").strip()
    if not title:
        return {}
    norm_target = _normalize_title(title)
    try:
        qs = urllib.parse.urlencode([("title", title[:80]), ("limit", "5"), ("order[relevance]", "desc")])
        res = http_json_request(
            f"https://api.mangadex.org/manga?{qs}",
            "GET",
            user_id=user_id,
            timeout=10,
            max_retries=0,
        )
        chosen = None
        for md in res.get("data") or []:
            attrs = md.get("attributes") or {}
            titles = list((attrs.get("title") or {}).values())
            for alt in attrs.get("altTitles") or []:
                if isinstance(alt, dict):
                    titles.extend(alt.values())
            if any(_normalize_title(t) == norm_target for t in titles if t):
                chosen = md
                break
        if not chosen:
            return {}

        md_id = chosen.get("id")
        attrs = chosen.get("attributes") or {}
        raw_st = str(attrs.get("status") or "").lower()
        rel_st = (
            "HIATUS" if raw_st == "hiatus"
            else ("FINISHED" if raw_st == "completed"
            else ("CANCELLED" if raw_st == "cancelled"
            else ("RELEASING" if raw_st == "ongoing" else "")))
        )
        latest = _safe_int(attrs.get("lastChapter"), 0)

        # If ongoing MangaDex entries leave lastChapter blank, query aggregate max chapter
        if latest == 0 and md_id:
            try:
                agg = http_json_request(
                    f"https://api.mangadex.org/manga/{md_id}/aggregate?translatedLanguage[]=en",
                    "GET",
                    user_id=user_id,
                    timeout=8,
                    max_retries=0,
                )
                max_ch = 0
                for vol_obj in (agg.get("volumes") or {}).values():
                    if not isinstance(vol_obj, dict):
                        continue
                    for ch_key in (vol_obj.get("chapters") or {}).keys():
                        m = _NUM_RE.match(str(ch_key))
                        if m:
                            max_ch = max(max_ch, int(m.group(1)))
                latest = max_ch
            except Exception:
                pass

        return {
            "latest": latest,
            "release_status": rel_st,
            "source": "MangaDex",
        }
    except Exception:
        return {}


def _check_manga_via_mangaupdates(item: dict, user_id: str = "") -> dict:
    """Queries MangaUpdates API v1 using stored mangaupdatesId for latest chapter & hiatus."""
    mu_id = _safe_int(item.get("mangaupdatesId") or item.get("mangaupdates_id"), 0)
    if mu_id <= 0:
        return {}
    try:
        raw = http_json_request(
            f"https://api.mangaupdates.com/v1/series/{mu_id}",
            "GET",
            user_id=user_id,
            timeout=12,
            max_retries=0,
        )
        if not isinstance(raw, dict):
            return {}
        latest = _safe_int(raw.get("latest_chapter"), 0)
        if latest == 0 and raw.get("status"):
            m = _MU_CHAPTER_RE.search(str(raw["status"]))
            if m:
                latest = _safe_int(m.group(1), 0)
        parsed = fetch_mangaupdates_series(mu_id, media_type=item.get("type", "manga"), user_id=user_id) if latest == 0 else {}
        rel_st = parsed.get("release_status") or ""
        if not rel_st:
            raw_st = str(raw.get("status") or "").lower()
            if raw.get("completed") is True:
                rel_st = "FINISHED"
            elif "hiatus" in raw_st:
                rel_st = "HIATUS"
            elif raw.get("completed") is False:
                rel_st = "RELEASING"
        return {
            "latest": latest,
            "release_status": rel_st,
            "source": "MangaUpdates",
        }
    except Exception:
        return {}


def check_latest_releases(
    user_id: str,
    items: list,
    force: bool = False,
    max_items: int = 40,
) -> tuple:
    """
    Checks latest released chapters/episodes across clean APIs for eligible items.
    Returns (updated_items_list, summary_dict).
    """
    max_items = max(1, min(int(max_items or 40), 100))
    now_iso = datetime.now(timezone.utc).isoformat()

    eligible = []
    skipped_cached = 0

    for it in items or []:
        if it.get("is_trashed") or it.get("is_archived"):
            continue
        mtype = str(it.get("type") or "").lower()
        if mtype not in ("anime", "manga", "novel"):
            continue
        if it.get("status") in ("Completed", "Dropped"):
            continue
        if not force and _is_check_fresh(it.get("release_checked_at")):
            skipped_cached += 1
            continue
        eligible.append(dict(it))
        if len(eligible) >= max_items:
            break

    if not eligible:
        return [], {
            "checked": 0,
            "updated": 0,
            "with_unread": 0,
            "skipped_cached": skipped_cached,
            "hiatus_detected": 0,
        }

    anime_list = [i for i in eligible if i.get("type") == "anime"]
    manga_list = [i for i in eligible if i.get("type") in ("manga", "novel")]

    updated_items = []
    hiatus_detected = 0

    # 1. Batch check Anime via AniList
    if anime_list:
        ani_map = _batch_check_anime_anilist(anime_list, user_id=user_id)
        for it in anime_list:
            hit = ani_map.get(str(it["id"])) or {}
            it["release_checked_at"] = now_iso
            if hit.get("latest", 0) > _safe_int(it.get("latest_released"), 0):
                it["latest_released"] = hit["latest"]
            elif hit.get("latest", 0) > 0 and _safe_int(it.get("latest_released"), 0) == 0:
                it["latest_released"] = hit["latest"]
            if hit.get("next_airing_ep"):
                it["next_airing_ep"] = hit["next_airing_ep"]
            if hit.get("next_airing_at"):
                it["next_airing_at"] = hit["next_airing_at"]
            if hit.get("release_status"):
                if hit["release_status"] == "HIATUS" and it.get("release_status") != "HIATUS":
                    hiatus_detected += 1
                it["release_status"] = hit["release_status"]
            updated_items.append(it)

    # 2. Check Manga / Manhwa / Novels via MangaBaka -> MangaDex -> MangaUpdates
    for it in manga_list:
        best_latest = _safe_int(it.get("latest_released"), 0)
        best_rel = str(it.get("release_status") or "")

        for checker in (_check_manga_via_mangabaka, _check_manga_via_mangadex, _check_manga_via_mangaupdates):
            res = checker(it, user_id=user_id)
            if not res:
                continue
            if res.get("mangabakaId") and not it.get("mangabakaId"):
                it["mangabakaId"] = res["mangabakaId"]
            if res.get("latest", 0) > best_latest:
                best_latest = res["latest"]
            if res.get("release_status"):
                if res["release_status"] == "HIATUS" and best_rel != "HIATUS":
                    hiatus_detected += 1
                best_rel = res["release_status"]
            if best_latest > _safe_int(it.get("progress"), 0) and best_rel:
                break

        it["latest_released"] = best_latest
        if best_rel:
            it["release_status"] = best_rel
        it["release_checked_at"] = now_iso
        updated_items.append(it)

    with_unread = sum(
        1 for it in updated_items
        if _safe_int(it.get("latest_released"), 0) > _safe_int(it.get("progress"), 0)
    )

    return updated_items, {
        "checked": len(updated_items),
        "updated": len(updated_items),
        "with_unread": with_unread,
        "skipped_cached": skipped_cached,
        "hiatus_detected": hiatus_detected,
    }