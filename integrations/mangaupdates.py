# ==============================================================================
# MediaVault Pro v6.4 — MangaUpdates API v1 Metadata-Only Enricher
# (integrations/mangaupdates.py)
# ==============================================================================
# - Strictly metadata enrichment fallback (NO user account login or list sync).
# - API base: https://api.mangaupdates.com/v1 (no API key required).
# - Polite spacing (>= 1.1s between requests) + local SQLite caching via
#   `mangaupdates_id` and `mu_enriched_at`.
# ==============================================================================

import html
import re
import threading
import time
from datetime import datetime, timedelta, timezone

from database import log_error, _normalize_title
from integrations.http_client import http_json_request

MANGAUPDATES_API_BASE = "https://api.mangaupdates.com/v1"
MU_EXCLUDED_GENRES = ["Hentai", "Doujinshi"]
MU_CACHE_TTL_DAYS = 14

_MU_RATE_LOCK = threading.Lock()
_MU_LAST_REQ_TS = 0.0
_MU_MIN_INTERVAL_SEC = 1.15

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _mu_rate_limit_wait() -> None:
    global _MU_LAST_REQ_TS
    with _MU_RATE_LOCK:
        now = time.monotonic()
        wait = _MU_MIN_INTERVAL_SEC - (now - _MU_LAST_REQ_TS)
        if wait > 0:
            time.sleep(wait)
        _MU_LAST_REQ_TS = time.monotonic()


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


def _clean_text(text) -> str:
    if not text:
        return ""
    return _HTML_TAG_RE.sub("", html.unescape(str(text))).strip()


def _is_mu_cache_fresh(mu_enriched_at: str, ttl_days: int = MU_CACHE_TTL_DAYS) -> bool:
    raw = str(mu_enriched_at or "").strip()
    if not raw:
        return False
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt) < timedelta(days=ttl_days)
    except Exception:
        return False


def _format_anime_adaptation(anime_obj) -> str:
    """Formats MangaUpdates `anime` block into MediaVault's `adaptation_note` badge field."""
    if not isinstance(anime_obj, dict):
        return ""
    start = _clean_text(anime_obj.get("start"))
    end = _clean_text(anime_obj.get("end"))
    parts = []
    if start:
        parts.append(f"Starts: {start}")
    if end:
        parts.append(f"Ends: {end}")
    if parts:
        return f"Anime Adaptation ({' · '.join(parts)})"
    return ""


def _parse_mu_series_detail(detail: dict, media_type: str = "manga") -> dict:
    """Maps GET /v1/series/{series_id} payload to MediaVault's enrichment metadata dict."""
    if not isinstance(detail, dict):
        return {}
    series_id = _safe_int(detail.get("series_id"), 0)
    if not series_id:
        return {}

    primary = _clean_text(detail.get("title")) or "Untitled"

    # Associated aliases -> altTitles for stronger cross-site deduplication
    alt_set = set()
    for assoc in detail.get("associated") or []:
        if isinstance(assoc, dict):
            alias = _clean_text(assoc.get("title"))
            if alias and alias.lower() != primary.lower():
                alt_set.add(alias)

    img_url_obj = ((detail.get("image") or {}).get("url")) or {}
    cover = str(img_url_obj.get("original") or img_url_obj.get("thumb") or "").strip()

    year_str = str(detail.get("year") or "").strip()[:4]
    season_year = int(year_str) if year_str.isdigit() else 0

    completed_flag = detail.get("completed")
    raw_status_txt = str(detail.get("status") or "").lower()
    if completed_flag is True:
        rel_status = "FINISHED"
    elif "hiatus" in raw_status_txt:
        rel_status = "HIATUS"
    elif "cancelled" in raw_status_txt or "canceled" in raw_status_txt or "discontinued" in raw_status_txt:
        rel_status = "CANCELLED"
    elif completed_flag is False:
        rel_status = "RELEASING"
    else:
        rel_status = ""

    # Combine official genres + top-voted categories (non-adult)
    genres = []
    seen_g = set()
    for g_obj in detail.get("genres") or []:
        g_name = _clean_text(g_obj.get("genre") if isinstance(g_obj, dict) else g_obj)
        if g_name and g_name.lower() not in seen_g and g_name not in MU_EXCLUDED_GENRES:
            seen_g.add(g_name.lower())
            genres.append(g_name)

    categories = sorted(
        [c for c in (detail.get("categories") or []) if isinstance(c, dict) and c.get("category")],
        key=lambda c: _safe_int(c.get("votes"), 0),
        reverse=True,
    )
    for cat in categories[:4]:
        c_name = _clean_text(cat.get("category"))
        if c_name and c_name.lower() not in seen_g:
            seen_g.add(c_name.lower())
            genres.append(c_name)

    mu_type = str(detail.get("type") or "").strip().lower()
    resolved_type = "novel" if ("novel" in mu_type or media_type == "novel") else "manga"
    adaptation_note = _format_anime_adaptation(detail.get("anime"))

    return {
        "catalog_key": f"mangaupdates-{resolved_type}-{series_id}",
        "type": resolved_type,
        "mangaupdatesId": series_id,
        "mu_enriched_at": datetime.now(timezone.utc).isoformat(),
        "title": primary,
        "altTitles": " | ".join(sorted(alt_set)[:16]),
        "thumbnail": cover,
        "total": 0,
        "genres": genres[:10],
        "description": _clean_text(detail.get("description"))[:3000],
        "release_status": rel_status,
        "season_year": season_year,
        "adaptation_note": adaptation_note,
        "source_credit": "MangaUpdates",
        "mean_score": _safe_int(round(float(detail.get("bayesian_rating") or 0) * 10), 0),
    }


def fetch_mangaupdates_series(series_id: int, media_type: str = "manga", user_id: str = "") -> dict:
    """Fetches full metadata from GET /v1/series/{series_id}."""
    sid = _safe_int(series_id, 0)
    if sid <= 0:
        return {}
    try:
        _mu_rate_limit_wait()
        detail = http_json_request(
            f"{MANGAUPDATES_API_BASE}/series/{sid}",
            "GET",
            user_id=user_id,
            timeout=15,
            max_retries=1,
        )
        return _parse_mu_series_detail(detail, media_type=media_type)
    except Exception as e:
        log_error("MANGAUPDATES_DETAIL", f"MangaUpdates detail fetch failed for series_id={sid}", str(e), user_id=user_id)
        return {}


def search_mangaupdates_series(query_str: str, media_type: str = "manga", limit: int = 5, user_id: str = "") -> list:
    """Searches MangaUpdates via POST /v1/series/search excluding Hentai & Doujinshi."""
    mtype = str(media_type or "manga").lower().strip()
    if mtype not in ("manga", "novel"):
        return []
    clean_q = str(query_str or "").strip()[:100]
    if len(clean_q) < 2:
        return []

    payload = {
        "search": clean_q,
        "page": 1,
        "perpage": min(max(int(limit or 5), 1), 10),
        "exclude_genre": MU_EXCLUDED_GENRES,
    }
    try:
        _mu_rate_limit_wait()
        res = http_json_request(
            f"{MANGAUPDATES_API_BASE}/series/search",
            "POST",
            json_body=payload,
            user_id=user_id,
            timeout=15,
            max_retries=1,
        )
        out = []
        for row in res.get("results") or []:
            rec = row.get("record") if isinstance(row.get("record"), dict) else row
            if not isinstance(rec, dict) or not rec.get("series_id"):
                continue
            parsed = _parse_mu_series_detail(rec, media_type=mtype)
            if parsed:
                out.append(parsed)
        return out
    except Exception as e:
        log_error("MANGAUPDATES_SEARCH", f"MangaUpdates search failed for '{clean_q}'", str(e), user_id=user_id)
        return []


def lookup_mangaupdates_metadata(item: dict, user_id: str = "", force: bool = False) -> dict:
    """
    Metadata-only enrichment lookup for a single manga/novel item.
    - Respects `mu_enriched_at` cache window unless `force=True`.
    - Uses stored `mangaupdatesId` directly when available, otherwise searches
      Main + Alternate titles and fetches GET /v1/series/{series_id} for full
      `associated` aliases, `anime` adaptation details, and original cover URL.
    """
    mtype = str(item.get("type") or "manga").lower().strip()
    if mtype not in ("manga", "novel"):
        return {}

    if not force and _is_mu_cache_fresh(item.get("mu_enriched_at")):
        return {}

    existing_mu_id = _safe_int(item.get("mangaupdatesId") or item.get("mangaupdates_id"), 0)
    if existing_mu_id > 0:
        return fetch_mangaupdates_series(existing_mu_id, media_type=mtype, user_id=user_id)

    raw_cands = [item.get("title")] + [p.strip() for p in str(item.get("altTitles") or "").split("|") if p.strip()]
    candidates, seen_norm = [], set()
    item_norm_keys = set()
    for raw in raw_cands:
        clean = str(raw or "").strip()[:80]
        norm = _normalize_title(clean)
        if norm and len(norm) >= 2:
            item_norm_keys.add(norm)
            if norm not in seen_norm:
                seen_norm.add(norm)
                candidates.append(clean)

    best_sid = 0
    for cand in candidates[:3]:
        hits = search_mangaupdates_series(cand, media_type=mtype, limit=5, user_id=user_id)
        if not hits:
            continue
        # Prefer exact normalized title match; fall back to top relevance hit on primary query
        exact = next((h for h in hits if _normalize_title(h.get("title")) in item_norm_keys), None)
        chosen = exact or hits[0]
        if chosen and chosen.get("mangaupdatesId"):
            best_sid = int(chosen["mangaupdatesId"])
            break

    if best_sid > 0:
        return fetch_mangaupdates_series(best_sid, media_type=mtype, user_id=user_id)
    return {}