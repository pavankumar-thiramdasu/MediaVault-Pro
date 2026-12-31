# ==============================================================================
# MediaVault Pro v7.0 — Media Vault CRUD, Hiatus, Unread Releases, Heatmap,
# Domain Migrator & Link Discovery Cache Repository (database/repositories/media.py)
# ==============================================================================

import re
import json
import secrets
import urllib.parse
from datetime import datetime, timedelta, timezone

from database.connection import DB_LOCK, get_db_connection
from database.repositories.backups import create_rolling_backup
from database.repositories.notifications import (
    log_activity_change,
    create_undo_snapshot,
)

_MATCH_SUFFIX_RE = re.compile(
    r"\s*(?:\((?:manhwa|manhua|manga|novel|webtoon|official|colored|raw)\)|\[(?:official|raw|manhwa|manhua)\])\s*$",
    re.IGNORECASE,
)
_URL_EXTRACT_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_GENERIC_TITLE_STOPWORDS = {
    "none", "null", "unknown", "untitled", "manga", "manhwa", "manhua", "anime", "novel",
}
_EXT_ID_KEYS = (
    "anilistId",
    "malId",
    "simklId",
    "traktId",
    "tmdbId",
    "imdbId",
    "mangabakaId",
    "mangaupdatesId",
)


def _normalize_title(title) -> str:
    if not title:
        return ""
    return re.sub(r"[^a-z0-9]+", "", str(title).lower())


def _clean_match_title(title) -> str:
    """Normalizes title after stripping site tags like '(Manhwa)' for cross-site matching."""
    if not title:
        return ""
    stripped = _MATCH_SUFFIX_RE.sub("", str(title).strip()).strip()
    return _normalize_title(stripped)


def _safe_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        num = float(val)
        if num != num:
            return default
        return int(num)
    except (ValueError, TypeError):
        return default


def _safe_optional_int(val, fallback=None):
    if val is None or val == "":
        return fallback
    try:
        num = float(val)
        if num != num:
            return fallback
        return int(num)
    except (ValueError, TypeError):
        return fallback


def _safe_manual_hiatus(val, fallback: int = 0) -> int:
    """Normalizes manual_hiatus: -1 (forced off), 0 (auto), 1 (forced on)."""
    if val is None or val == "":
        return fallback
    if isinstance(val, bool):
        return 1 if val else 0
    num = _safe_int(val, fallback)
    if num > 0:
        return 1
    if num < 0:
        return -1
    return 0


def _compute_is_hiatus(release_status: str, manual_hiatus: int) -> bool:
    if manual_hiatus == 1:
        return True
    if manual_hiatus == -1:
        return False
    return str(release_status or "").strip().upper() == "HIATUS"


def _get_ext_id_val(item: dict, id_key: str):
    if not isinstance(item, dict):
        return None
    val = item.get(id_key)
    if val in (None, ""):
        if id_key == "mangabakaId":
            val = item.get("mangabaka_id")
        elif id_key == "mangaupdatesId":
            val = item.get("mangaupdates_id")
    return val if val not in (None, "") else None


def _normalize_thumb_url(url) -> str:
    raw = str(url or "").strip().lower()
    if not raw or "placehold.co" in raw:
        return ""
    return raw


def _merge_links(existing_links: str, incoming_links: str) -> str:
    """
    Appends new reading/streaming links without disturbing existing links.
    Deduplicates by normalized URL (ignoring trailing slashes and casing).
    """
    merged_lines = []
    seen_keys = set()

    for raw_block in (existing_links or "", incoming_links or ""):
        for line in str(raw_block).splitlines():
            clean_line = line.strip()
            if not clean_line:
                continue
            url_match = _URL_EXTRACT_RE.search(clean_line)
            dedupe_key = (
                url_match.group(0).rstrip("/").lower()
                if url_match
                else clean_line.lower()
            )
            if dedupe_key not in seen_keys:
                seen_keys.add(dedupe_key)
                merged_lines.append(clean_line)

    return "\n".join(merged_lines)


def _merge_alt_titles(primary_title: str, *alt_sources) -> str:
    """Unions alternate title strings (separated by '|') and extra titles without duplicating primary_title."""
    primary_lower = str(primary_title or "").strip().lower()
    alts = set()
    for src in alt_sources:
        if not src:
            continue
        for part in str(src).split("|"):
            clean = part.strip()
            if clean and clean.lower() != primary_lower:
                alts.add(clean)
    return " | ".join(sorted(alts))


def _extract_title_variants(item: dict) -> set:
    """
    Returns cleaned, normalized variants of an item's main title and altTitles.
    Ignores very short (<4 chars), numeric-only, or generic strings to prevent false merges.
    """
    variants = set()
    raw_candidates = [item.get("title")] + str(item.get("altTitles") or "").split("|")
    for raw in raw_candidates:
        if not raw:
            continue
        for v in (_normalize_title(raw), _clean_match_title(raw)):
            if len(v) >= 4 and not v.isdigit() and v not in _GENERIC_TITLE_STOPWORDS:
                variants.add(v)
    return variants


def _register_item_in_lookup(item: dict, mtype: str, by_id: dict, by_ext_id: dict, by_norm: dict, by_thumb: dict):
    """Registers an item across all lookup indexes so subsequent rows in the same batch match it too."""
    by_id[str(item["id"])] = item
    for id_key in _EXT_ID_KEYS:
        val = _get_ext_id_val(item, id_key)
        if val is not None:
            by_ext_id.setdefault((mtype, id_key, str(val)), item)
    for v in _extract_title_variants(item):
        by_norm.setdefault((mtype, v), item)
    norm_thumb = _normalize_thumb_url(item.get("thumbnail"))
    if norm_thumb:
        by_thumb.setdefault((mtype, norm_thumb), item)


def _build_vault_lookup(existing_items: list):
    """Builds multi-key lookup maps by id, external IDs, main/alt titles, and cover URL."""
    by_id, by_ext_id, by_norm, by_thumb = {}, {}, {}, {}
    for item in existing_items:
        mtype = item.get("type", "anime")
        _register_item_in_lookup(item, mtype, by_id, by_ext_id, by_norm, by_thumb)
    return by_id, by_ext_id, by_norm, by_thumb


def _find_vault_match(inc: dict, inc_type: str, by_id: dict, by_ext_id: dict, by_norm: dict, by_thumb: dict):
    """Matches an incoming item against the vault via ID, external IDs, main/alt title overlap, or identical cover."""
    match = by_id.get(str(inc.get("id")))
    if match:
        return match
    for id_key in _EXT_ID_KEYS:
        val = _get_ext_id_val(inc, id_key)
        if val is not None:
            match = by_ext_id.get((inc_type, id_key, str(val)))
            if match:
                return match
    for v in _extract_title_variants(inc):
        match = by_norm.get((inc_type, v))
        if match:
            return match
    norm_thumb = _normalize_thumb_url(inc.get("thumbnail"))
    if norm_thumb:
        match = by_thumb.get((inc_type, norm_thumb))
        if match:
            return match
    return None


def _parse_json_list(raw_val) -> list:
    if isinstance(raw_val, list):
        return raw_val
    if not raw_val:
        return []
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _parse_json_dict(raw_val) -> dict:
    if isinstance(raw_val, dict):
        return raw_val
    if not raw_val:
        return {}
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _default_progress_unit(mtype: str) -> str:
    if mtype in ("novel", "manga"):
        return "chapters"
    return "episodes"


def _normalize_category_and_genres(mtype: str, genres_list: list):
    """
    Normalizes any legacy 'kdrama' category into 'tv' while adding 'K-Drama'
    to its genres list so K-Dramas appear seamlessly inside TV Shows.
    """
    clean_type = str(mtype or "anime").lower().strip()
    g_out = list(genres_list or [])
    if clean_type == "kdrama":
        clean_type = "tv"
        if "K-Drama" not in g_out:
            g_out.insert(0, "K-Drama")
    if clean_type not in ("anime", "manga", "novel", "movie", "tv"):
        clean_type = "anime"
    return clean_type, g_out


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


def save_item(user_id: str, item: dict, source: str = "manual"):
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            _upsert_item_cursor(cur, user_id, item, source=source)
            conn.commit()


def save_items_batch(user_id: str, items: list, source: str = "api", snapshot_label: str = "Pre-Sync Snapshot"):
    if not items:
        return None
    snap_id = create_undo_snapshot(user_id, label=snapshot_label)
    with DB_LOCK:
        create_rolling_backup(label=source, encrypt=True)
        with get_db_connection() as conn:
            cur = conn.cursor()
            for item in items:
                _upsert_item_cursor(cur, user_id, item, source=source)
            conn.commit()
    log_activity_change(user_id, f"BATCH_SAVE_{source.upper()}", "", f"{len(items)} items", f"Snapshot: {snap_id}")
    return snap_id


def _record_consumption_delta(cur, user_id: str, log_date: str, media_type: str, delta: int):
    """Records positive daily progress increments in `consumption_log` for the Activity Heatmap."""
    if not user_id or delta <= 0:
        return
    clean_date = str(log_date or "").strip()[:10]
    if not _YMD_RE.match(clean_date):
        clean_date = datetime.now().strftime("%Y-%m-%d")
    clean_type = str(media_type or "anime").lower().strip()
    cur.execute(
        """
        INSERT INTO consumption_log (user_id, log_date, media_type, units_added)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id, log_date, media_type)
        DO UPDATE SET units_added = units_added + excluded.units_added
        """,
        (user_id, clean_date, clean_type, int(delta)),
    )


def _upsert_item_cursor(cur, user_id: str, item: dict, source: str = "manual"):
    item = dict(item or {})
    item_id = str(item.get("id") or f"item-{secrets.token_hex(4)}")
    cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
    existing_row = cur.fetchone()
    existing = dict(existing_row) if existing_row else {}

    now_iso = datetime.now(timezone.utc).isoformat()
    today_ymd = datetime.now().strftime("%Y-%m-%d")

    is_locked = bool(existing.get("sync_locked") or existing.get("local_only")) if existing else False
    if "sync_locked" in item and source == "manual":
        is_locked = bool(item.get("sync_locked"))
    local_only_val = 1 if (item.get("local_only") if source == "manual" else existing.get("local_only", 0)) else 0
    sync_locked_val = 1 if (item.get("sync_locked") if source == "manual" else existing.get("sync_locked", 0)) else 0

    if source == "api" and existing and is_locked:
        for protected_key in [
            "title", "type", "status", "progress", "score", "notes",
            "custom_tags", "progress_unit", "is_archived", "is_trashed", "manual_hiatus",
        ]:
            if existing.get(protected_key) not in (None, ""):
                item[protected_key] = existing[protected_key]

    raw_type = item.get("type") or existing.get("type") or "anime"
    raw_genres = _parse_json_list(item.get("genres") if "genres" in item else existing.get("genres"))
    mtype, norm_genres = _normalize_category_and_genres(raw_type, raw_genres)

    status = item.get("status") or existing.get("status") or ("Reading" if mtype in ("manga", "novel") else "Watching")
    prog = max(0, _safe_int(item.get("progress"), _safe_int(existing.get("progress"), 0)))
    tot = max(0, _safe_int(item.get("total"), _safe_int(existing.get("total"), 0)))
    score = max(0, min(10, _safe_int(item.get("score"), _safe_int(existing.get("score"), 0))))
    rewatch_cnt = max(0, _safe_int(item.get("rewatch_count"), _safe_int(existing.get("rewatch_count"), 0)))
    prog_unit = str(item.get("progress_unit") or existing.get("progress_unit") or _default_progress_unit(mtype)).lower().strip()
    started_at = item.get("started_at") if item.get("started_at") is not None else (existing.get("started_at") or "")
    completed_at = item.get("completed_at") if item.get("completed_at") is not None else (existing.get("completed_at") or "")
    last_consumed = item.get("last_consumed_at") if item.get("last_consumed_at") is not None else (existing.get("last_consumed_at") or "")

    old_prog = _safe_int(existing.get("progress"), 0) if existing else 0
    old_status = existing.get("status") or ""

    if status in ("Watching", "Reading", "Caught Up") and not started_at and prog > 0:
        started_at = today_ymd
    if status == "Completed" and not completed_at:
        completed_at = today_ymd
    if prog > old_prog or (status != old_status and status in ("Watching", "Reading", "Caught Up", "Completed")):
        if not (last_consumed and _YMD_RE.match(str(last_consumed)[:10])):
            last_consumed = today_ymd
    elif not last_consumed and existing.get("updated_at"):
        last_consumed = str(existing["updated_at"])[:10]

    # Log daily progress increments for Activity Heatmap (manual +/- & flushed offline Tailscale updates)
    if source == "manual" and existing and prog > old_prog:
        delta = prog - old_prog
        if 0 < delta <= 500:
            log_date = str(item.get("last_consumed_at") or today_ymd)[:10]
            _record_consumption_delta(cur, user_id, log_date, mtype, delta)

    prov = _parse_json_dict(existing.get("provenance_json"))
    for tracked_field in ["title", "status", "progress", "score", "notes", "thumbnail", "description"]:
        new_v = item.get(tracked_field)
        old_v = existing.get(tracked_field)
        if new_v is not None and str(new_v) != str(old_v or ""):
            prov[tracked_field] = {"source": source, "at": today_ymd}

    genres_json = json.dumps(norm_genres)
    tags_json = json.dumps(_parse_json_list(item.get("custom_tags") if "custom_tags" in item else existing.get("custom_tags")))
    is_shared_val = 1 if (item.get("is_shared") if "is_shared" in item else existing.get("is_shared", 0)) else 0
    is_archived_val = 1 if (item.get("is_archived") if "is_archived" in item else existing.get("is_archived", 0)) else 0
    is_trashed_val = 1 if (item.get("is_trashed") if "is_trashed" in item else existing.get("is_trashed", 0)) else 0

    next_ep = _safe_int(item.get("next_airing_ep"), _safe_int(existing.get("next_airing_ep"), 0))
    next_at = _safe_int(item.get("next_airing_at"), _safe_int(existing.get("next_airing_at"), 0))
    airing_day = item.get("airing_day") or existing.get("airing_day") or ""
    if next_at > 0 and not airing_day:
        try:
            airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
        except Exception:
            airing_day = ""

    rel_season = str(item.get("release_season") or existing.get("release_season") or "").upper().strip()
    s_year = _safe_int(item.get("season_year"), _safe_int(existing.get("season_year"), 0))

    raw_mb_id = item.get("mangabakaId") if item.get("mangabakaId") is not None else item.get("mangabaka_id")
    raw_mu_id = item.get("mangaupdatesId") if item.get("mangaupdatesId") is not None else item.get("mangaupdates_id")
    mu_enriched_at = str(
        item.get("mu_enriched_at") if item.get("mu_enriched_at") is not None else (existing.get("mu_enriched_at") or "")
    )

    manual_hiatus_val = (
        _safe_manual_hiatus(item.get("manual_hiatus"), 0)
        if "manual_hiatus" in item and item.get("manual_hiatus") is not None
        else _safe_manual_hiatus(existing.get("manual_hiatus"), 0)
    )
    latest_released_val = max(
        0,
        _safe_int(
            item.get("latest_released") if item.get("latest_released") is not None else existing.get("latest_released"),
            0,
        ),
    )
    release_checked_at_val = str(
        item.get("release_checked_at")
        if item.get("release_checked_at") is not None
        else (existing.get("release_checked_at") or "")
    )

    cur.execute(
        """
        INSERT OR REPLACE INTO media (
            user_id, id, type, anilistId, malId, simklId, traktId, tmdbId, imdbId, mangabaka_id, mangaupdates_id,
            title, altTitles, thumbnail, status, progress, total, progress_unit, score, notes,
            genres, custom_tags, links, description, is_shared,
            release_status, manual_hiatus, latest_released, release_checked_at,
            next_airing_ep, next_airing_at, airing_day, release_season, season_year, sequel_alert,
            rewatch_count, started_at, completed_at, last_consumed_at, drop_reason, adaptation_note, source_credit,
            sync_locked, local_only, is_archived, is_trashed, provenance_json, mu_enriched_at, updated_at
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?
        )
        """,
        (
            user_id,
            item_id,
            mtype,
            _safe_optional_int(item.get("anilistId"), existing.get("anilistId") if existing else None),
            _safe_optional_int(item.get("malId"), existing.get("malId") if existing else None),
            _safe_optional_int(item.get("simklId"), existing.get("simklId") if existing else None),
            _safe_optional_int(item.get("traktId"), existing.get("traktId") if existing else None),
            _safe_optional_int(item.get("tmdbId"), existing.get("tmdbId") if existing else None),
            str(item["imdbId"]).strip() if item.get("imdbId") else (existing.get("imdbId") if existing else None),
            _safe_optional_int(raw_mb_id, existing.get("mangabaka_id") if existing else None),
            _safe_optional_int(raw_mu_id, existing.get("mangaupdates_id") if existing else None),
            str(item.get("title") if item.get("title") is not None else existing.get("title", ""))[:300],
            str(item.get("altTitles") if item.get("altTitles") is not None else existing.get("altTitles", ""))[:500],
            str(item.get("thumbnail") if item.get("thumbnail") is not None else existing.get("thumbnail", ""))[:600],
            status,
            prog,
            tot,
            prog_unit,
            score,
            str(item.get("notes") if item.get("notes") is not None else existing.get("notes", ""))[:2000],
            genres_json,
            tags_json,
            str(item.get("links") if item.get("links") is not None else existing.get("links", ""))[:2000],
            str(item.get("description") if item.get("description") is not None else existing.get("description", ""))[:5000],
            is_shared_val,
            item.get("release_status") or existing.get("release_status") or "",
            manual_hiatus_val,
            latest_released_val,
            release_checked_at_val,
            next_ep,
            next_at,
            airing_day,
            rel_season,
            s_year,
            item.get("sequel_alert") if item.get("sequel_alert") is not None else existing.get("sequel_alert", ""),
            rewatch_cnt,
            started_at,
            completed_at,
            last_consumed,
            str(item.get("drop_reason") if item.get("drop_reason") is not None else existing.get("drop_reason", "")),
            str(item.get("adaptation_note") if item.get("adaptation_note") is not None else existing.get("adaptation_note", "")),
            str(item.get("source_credit") if item.get("source_credit") is not None else existing.get("source_credit", "")),
            sync_locked_val,
            local_only_val,
            is_archived_val,
            is_trashed_val,
            json.dumps(prov),
            mu_enriched_at,
            now_iso,
        ),
    )


def atomic_bulk_update(user_id: str, item_ids: list, updates_dict: dict):
    if not user_id or not item_ids or not isinstance(updates_dict, dict):
        return 0, None
    snap_id = create_undo_snapshot(user_id, label=f"Bulk Edit ({len(item_ids)} items)", item_ids=item_ids)
    updated_count = 0
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for iid in item_ids:
                cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, str(iid)))
                row = cur.fetchone()
                if not row:
                    continue
                merged = dict(row)
                merged["genres"] = _parse_json_list(merged.get("genres"))
                merged["custom_tags"] = _parse_json_list(merged.get("custom_tags"))
                if "add_tag" in updates_dict and updates_dict["add_tag"]:
                    tag_str = str(updates_dict["add_tag"]).strip()
                    if tag_str and tag_str not in merged["custom_tags"]:
                        merged["custom_tags"].append(tag_str)
                for k in [
                    "status", "type", "is_shared", "is_archived", "is_trashed",
                    "sync_locked", "local_only", "progress_unit", "manual_hiatus",
                ]:
                    if k in updates_dict:
                        merged[k] = updates_dict[k]
                _upsert_item_cursor(cur, user_id, merged, source="manual")
                updated_count += 1
            conn.commit()
    log_activity_change(user_id, "BULK_UPDATE", "", f"{updated_count} items", json.dumps(updates_dict))
    return updated_count, snap_id


def reset_field_to_catalog_default(user_id: str, item_id: str, field_name: str):
    allowed_fields = {"title", "thumbnail", "description", "total", "genres"}
    if field_name not in allowed_fields:
        return False, f"Field '{field_name}' cannot be restored."

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, str(item_id)))
            row = cur.fetchone()
            if not row:
                return False, "Item not found in vault."
            item = dict(row)

            cat_row = None
            if item.get("anilistId"):
                cur.execute("SELECT * FROM catalog_cache WHERE anilistId = ? LIMIT 1", (_safe_int(item["anilistId"]),))
                cat_row = cur.fetchone()
            if not cat_row and item.get("malId"):
                cur.execute("SELECT * FROM catalog_cache WHERE malId = ? LIMIT 1", (_safe_int(item["malId"]),))
                cat_row = cur.fetchone()
            if not cat_row and item.get("mangabaka_id"):
                cur.execute("SELECT * FROM catalog_cache WHERE mangabaka_id = ? LIMIT 1", (_safe_int(item["mangabaka_id"]),))
                cat_row = cur.fetchone()
            if not cat_row:
                return False, "No cached API record found for this entry."

            cat = dict(cat_row)
            item[field_name] = _parse_json_list(cat.get("genres")) if field_name == "genres" else cat.get(field_name)
            item["genres"] = _parse_json_list(item.get("genres"))
            item["custom_tags"] = _parse_json_list(item.get("custom_tags"))
            _upsert_item_cursor(cur, user_id, item, source="api_restore")
            conn.commit()
    return True, f"Restored '{field_name}' from cached API metadata."


def delete_item(user_id: str, item_id: str, permanent: bool = False):
    snap_id = create_undo_snapshot(user_id, label="Delete Item", item_ids=[item_id])
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT title, is_trashed FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
            row = cur.fetchone()
            if not row:
                return snap_id
            if permanent or row["is_trashed"]:
                cur.execute("DELETE FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
                action_lbl = "PERMANENT_DELETE"
            else:
                cur.execute(
                    "UPDATE media SET is_trashed = 1, updated_at = ? WHERE user_id = ? AND id = ?",
                    (datetime.now(timezone.utc).isoformat(), user_id, item_id),
                )
                action_lbl = "MOVED_TO_TRASH"
            conn.commit()
    log_activity_change(user_id, action_lbl, item_id, row["title"], f"Snapshot: {snap_id}")
    return snap_id


def preview_import_batch(user_id: str, incoming_items: list):
    existing = get_all_items(user_id, include_archived=True, include_trashed=True)
    by_id, by_ext_id, by_norm, by_thumb = _build_vault_lookup(existing)

    added, updated, conflicts, unchanged = [], [], [], []
    for inc in incoming_items or []:
        if not isinstance(inc, dict) or not inc.get("title"):
            continue
        inc_type, _ = _normalize_category_and_genres(inc.get("type"), inc.get("genres"))
        match = _find_vault_match(inc, inc_type, by_id, by_ext_id, by_norm, by_thumb)
        if not match:
            added.append({"title": inc.get("title"), "type": inc_type, "status": inc.get("status", "Plan to Watch")})
        else:
            merged_links = _merge_links(match.get("links", ""), inc.get("links", ""))
            has_new_links = merged_links != (match.get("links") or "").strip()
            inc_prog = _safe_int(inc.get("progress"), 0)
            loc_prog = _safe_int(match.get("progress"), 0)
            has_higher_prog = inc_prog > loc_prog

            has_local_notes = bool(
                match.get("notes")
                and inc.get("notes") is not None
                and str(inc.get("notes")).strip() != ""
                and str(inc.get("notes")).strip() != str(match.get("notes")).strip()
            )
            has_local_score = bool(
                _safe_int(match.get("score"), 0) > 0
                and _safe_int(inc.get("score"), 0) > 0
                and _safe_int(inc.get("score"), 0) != _safe_int(match.get("score"), 0)
            )
            if has_local_notes or has_local_score or match.get("sync_locked"):
                conflicts.append({
                    "id": match["id"],
                    "title": match["title"],
                    "local_score": match.get("score", 0),
                    "incoming_score": inc.get("score", 0),
                    "local_notes": match.get("notes", ""),
                    "incoming_notes": inc.get("notes", ""),
                })
            elif has_new_links or has_higher_prog or (inc.get("status") and inc.get("status") != match.get("status")):
                updated.append({
                    "id": match["id"],
                    "title": match["title"],
                    "from_prog": loc_prog,
                    "to_prog": max(loc_prog, inc_prog),
                    "new_links": has_new_links,
                })
            else:
                unchanged.append(match["title"])

    return {
        "added_count": len(added),
        "updated_count": len(updated),
        "conflict_count": len(conflicts),
        "unchanged_count": len(unchanged),
        "sample_added": added[:10],
        "sample_conflicts": conflicts[:10],
    }


def apply_import_batch(user_id: str, incoming_items: list, conflict_mode: str = "preserve_local"):
    existing = get_all_items(user_id, include_archived=True, include_trashed=True)
    by_id, by_ext_id, by_norm, by_thumb = _build_vault_lookup(existing)

    pending_by_id = {}
    for inc in incoming_items or []:
        if not isinstance(inc, dict) or not inc.get("title"):
            continue
        inc_type, norm_g = _normalize_category_and_genres(inc.get("type"), _parse_json_list(inc.get("genres")))
        inc = dict(inc)
        inc["type"] = inc_type
        inc["genres"] = norm_g
        if inc.get("mangabakaId") is None and inc.get("mangabaka_id") is not None:
            inc["mangabakaId"] = _safe_optional_int(inc.get("mangabaka_id"))
        if inc.get("mangaupdatesId") is None and inc.get("mangaupdates_id") is not None:
            inc["mangaupdatesId"] = _safe_optional_int(inc.get("mangaupdates_id"))
        if not inc.get("id"):
            inc["id"] = f"imp-{secrets.token_hex(4)}"

        match = _find_vault_match(inc, inc_type, by_id, by_ext_id, by_norm, by_thumb)
        if not match:
            pending_by_id[str(inc["id"])] = inc
            _register_item_in_lookup(inc, inc_type, by_id, by_ext_id, by_norm, by_thumb)
        else:
            if conflict_mode == "skip_existing" and str(match["id"]) not in pending_by_id:
                continue

            merged = dict(pending_by_id.get(str(match["id"]), match))

            if inc.get("links"):
                merged["links"] = _merge_links(merged.get("links", ""), inc.get("links", ""))

            loc_prog = _safe_int(merged.get("progress"), 0)
            inc_prog = _safe_int(inc.get("progress"), 0)
            if conflict_mode == "overwrite" and inc_prog > 0:
                merged["progress"] = inc_prog
            else:
                merged["progress"] = max(loc_prog, inc_prog)

            merged["total"] = max(_safe_int(merged.get("total"), 0), _safe_int(inc.get("total"), 0))
            merged["latest_released"] = max(
                _safe_int(merged.get("latest_released"), 0), _safe_int(inc.get("latest_released"), 0)
            )

            merged["altTitles"] = _merge_alt_titles(
                merged.get("title", ""),
                merged.get("altTitles", ""),
                inc.get("altTitles", ""),
                inc.get("title", ""),
            )
            merged["genres"] = sorted(set((merged.get("genres") or []) + (norm_g or [])))
            merged["custom_tags"] = sorted(
                set((merged.get("custom_tags") or []) + _parse_json_list(inc.get("custom_tags")))
            )

            fill_only_if_empty = [
                "anilistId", "malId", "simklId", "traktId", "tmdbId", "imdbId",
                "mangabakaId", "mangaupdatesId", "mu_enriched_at",
                "thumbnail", "description", "release_status", "release_season",
                "season_year", "adaptation_note", "source_credit", "drop_reason",
            ]
            for k in fill_only_if_empty:
                inc_val = inc.get(k)
                if inc_val in (None, "", 0, []):
                    continue
                if conflict_mode == "overwrite" or merged.get(k) in (None, "", 0, []):
                    merged[k] = inc_val

            if conflict_mode == "overwrite" and not merged.get("sync_locked"):
                if inc.get("status"):
                    merged["status"] = inc["status"]
                if _safe_int(inc.get("score"), 0) > 0:
                    merged["score"] = _safe_int(inc.get("score"), 0)
                if inc.get("notes"):
                    merged["notes"] = inc["notes"]
                if inc.get("manual_hiatus") is not None:
                    merged["manual_hiatus"] = _safe_manual_hiatus(inc.get("manual_hiatus"), 0)
            else:
                if not merged.get("status") and inc.get("status"):
                    merged["status"] = inc["status"]
                if _safe_int(merged.get("score"), 0) == 0 and _safe_int(inc.get("score"), 0) > 0:
                    merged["score"] = _safe_int(inc.get("score"), 0)
                if not merged.get("notes") and inc.get("notes"):
                    merged["notes"] = inc["notes"]
                if _safe_manual_hiatus(merged.get("manual_hiatus"), 0) == 0 and inc.get("manual_hiatus") not in (None, 0):
                    merged["manual_hiatus"] = _safe_manual_hiatus(inc.get("manual_hiatus"), 0)

            merged["id"] = match["id"]
            pending_by_id[str(merged["id"])] = merged
            _register_item_in_lookup(merged, inc_type, by_id, by_ext_id, by_norm, by_thumb)

    to_write = list(pending_by_id.values())
    snap_id = save_items_batch(user_id, to_write, source="import", snapshot_label="File Import")
    return {"imported": len(to_write), "snapshot_id": snap_id}


def deduplicate_user_vault(user_id: str):
    res = run_library_consistency_check(user_id, auto_repair=True)
    return res.get("total_repairs", 0)


def run_library_consistency_check(user_id: str, auto_repair: bool = True):
    items = get_all_items(user_id, include_archived=True, include_trashed=True)
    if not items:
        return {
            "total_repairs": 0,
            "merged_duplicates": 0,
            "repaired_types": 0,
            "fixed_progress": 0,
            "missing_covers": 0,
        }

    repaired_types = 0
    fixed_progress = 0
    missing_covers = 0

    for item in items:
        if not item.get("thumbnail"):
            missing_covers += 1
        genres_lower = [str(g).lower() for g in (item.get("genres") or [])]
        if item.get("type") == "tv" and (
            item.get("anilistId") or item.get("malId") or "anime" in genres_lower or "donghua" in genres_lower
        ):
            if auto_repair:
                item["type"] = "anime"
            repaired_types += 1

        prog = _safe_int(item.get("progress"), 0)
        tot = _safe_int(item.get("total"), 0)
        if tot > 0 and prog > tot:
            if auto_repair:
                item["progress"] = tot
            fixed_progress += 1
        elif item.get("status") == "Completed" and tot > 0 and prog == 0:
            if auto_repair:
                item["progress"] = tot
            fixed_progress += 1

    items.sort(
        key=lambda x: (
            0 if x.get("is_trashed") else 1,
            1 if _safe_int(x.get("score"), 0) > 0 else 0,
            _safe_int(x.get("progress"), 0),
            1 if str(x.get("notes") or "").strip() else 0,
            1 if (x.get("anilistId") or x.get("malId") or x.get("mangabakaId")) else 0,
            1 if str(x.get("links") or "").strip() else 0,
        ),
        reverse=True,
    )

    merged_list = []
    merged_variants_list = []
    removed_ids = []

    for item in items:
        item_variants = _extract_title_variants(item)
        item_thumb = _normalize_thumb_url(item.get("thumbnail"))

        match = None
        match_idx = -1
        for idx, cand in enumerate(merged_list):
            compatible_types = (cand.get("type") == item.get("type")) or (
                {cand.get("type"), item.get("type")} == {"anime", "tv"}
            )
            if not compatible_types:
                continue

            same_id = (
                (item.get("anilistId") and cand.get("anilistId") == item.get("anilistId"))
                or (item.get("malId") and cand.get("malId") == item.get("malId"))
                or (item.get("mangabakaId") and cand.get("mangabakaId") == item.get("mangabakaId"))
                or (item.get("mangaupdatesId") and cand.get("mangaupdatesId") == item.get("mangaupdatesId"))
                or (item.get("simklId") and cand.get("simklId") == item.get("simklId"))
                or (item.get("traktId") and cand.get("traktId") == item.get("traktId"))
                or (item.get("tmdbId") and cand.get("tmdbId") == item.get("tmdbId"))
                or (item.get("imdbId") and cand.get("imdbId") == item.get("imdbId"))
            )
            same_title_or_alt = bool(
                cand.get("type") == item.get("type")
                and item_variants
                and (item_variants & merged_variants_list[idx])
            )
            cand_thumb = _normalize_thumb_url(cand.get("thumbnail"))
            same_cover = bool(
                cand.get("type") == item.get("type")
                and item_thumb
                and item_thumb == cand_thumb
            )

            if same_id or same_title_or_alt or same_cover:
                match = cand
                match_idx = idx
                break

        if not match:
            merged_list.append(dict(item))
            merged_variants_list.append(set(item_variants))
        else:
            removed_ids.append(item["id"])
            merged_variants_list[match_idx].update(item_variants)
            if item.get("type") == "anime" and match.get("type") == "tv":
                match["type"] = "anime"
            for k in [
                "anilistId", "malId", "mangabakaId", "mangaupdatesId", "mu_enriched_at",
                "simklId", "traktId", "tmdbId", "imdbId",
                "thumbnail", "description", "release_status", "airing_day",
                "release_season", "sequel_alert", "notes", "adaptation_note",
                "source_credit", "drop_reason", "release_checked_at",
            ]:
                if not match.get(k) and item.get(k):
                    match[k] = item[k]
            match["links"] = _merge_links(match.get("links", ""), item.get("links", ""))
            match["progress"] = max(_safe_int(match.get("progress"), 0), _safe_int(item.get("progress"), 0))
            match["total"] = max(_safe_int(match.get("total"), 0), _safe_int(item.get("total"), 0))
            match["latest_released"] = max(
                _safe_int(match.get("latest_released"), 0), _safe_int(item.get("latest_released"), 0)
            )
            if _safe_manual_hiatus(match.get("manual_hiatus"), 0) == 0:
                match["manual_hiatus"] = _safe_manual_hiatus(item.get("manual_hiatus"), 0)
            match["score"] = max(_safe_int(match.get("score"), 0), _safe_int(item.get("score"), 0))
            match["rewatch_count"] = max(_safe_int(match.get("rewatch_count"), 0), _safe_int(item.get("rewatch_count"), 0))
            match["next_airing_ep"] = item.get("next_airing_ep") or match.get("next_airing_ep") or 0
            match["next_airing_at"] = item.get("next_airing_at") or match.get("next_airing_at") or 0
            match["season_year"] = item.get("season_year") or match.get("season_year") or 0
            match["is_shared"] = bool(match.get("is_shared") or item.get("is_shared"))
            match["sync_locked"] = bool(match.get("sync_locked") or item.get("sync_locked"))
            match["is_trashed"] = bool(match.get("is_trashed") and item.get("is_trashed"))

            match["altTitles"] = _merge_alt_titles(
                match.get("title", ""),
                match.get("altTitles", ""),
                item.get("altTitles", ""),
                item.get("title", ""),
            )
            match["genres"] = sorted(list(set((match.get("genres") or []) + (item.get("genres") or []))))
            match["custom_tags"] = sorted(list(set((match.get("custom_tags") or []) + (item.get("custom_tags") or []))))

    total_repairs = len(removed_ids) + repaired_types + fixed_progress
    snap_id = None
    if auto_repair and total_repairs > 0:
        snap_id = create_undo_snapshot(user_id, label="Pre-Consistency Repair")
        with DB_LOCK:
            with get_db_connection() as conn:
                cur = conn.cursor()
                for rid in removed_ids:
                    cur.execute("DELETE FROM media WHERE user_id = ? AND id = ?", (user_id, rid))
                for m in merged_list:
                    _upsert_item_cursor(cur, user_id, m, source="repair")
                conn.commit()
        log_activity_change(
            user_id,
            "CONSISTENCY_REPAIR",
            "",
            f"{total_repairs} fixes",
            f"Merged={len(removed_ids)}, Types={repaired_types}, Prog={fixed_progress}",
        )

    return {
        "total_repairs": total_repairs,
        "merged_duplicates": len(removed_ids),
        "repaired_types": repaired_types,
        "fixed_progress": fixed_progress,
        "missing_covers": missing_covers,
        "snapshot_id": snap_id,
    }


# ==============================================================================
# v7.0: NON-DESTRUCTIVE LINK APPEND, DOMAIN MIGRATOR, LINK CACHE & ACTIVITY LOG
# ==============================================================================

def append_links_to_items(user_id: str, updates: list, snapshot_label: str = "Auto-Link Finder") -> dict:
    """
    Non-destructively merges new links onto one or more items via `_merge_links()`,
    creating an Undo snapshot first.
    `updates`: list of {"item_id": str, "links": str}
    """
    if not user_id or not updates:
        return {"updated": 0, "snapshot_id": None}

    item_ids = [str(u.get("item_id")) for u in updates if u.get("item_id") and u.get("links")]
    if not item_ids:
        return {"updated": 0, "snapshot_id": None}

    snap_id = create_undo_snapshot(user_id, label=snapshot_label, item_ids=item_ids)
    updated_count = 0
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for u in updates:
                iid = str(u.get("item_id") or "")
                new_links = str(u.get("links") or "").strip()
                if not iid or not new_links:
                    continue
                cur.execute("SELECT links FROM media WHERE user_id = ? AND id = ?", (user_id, iid))
                row = cur.fetchone()
                if not row:
                    continue
                existing_links = row["links"] or ""
                merged = _merge_links(existing_links, new_links)
                if merged != existing_links.strip():
                    cur.execute(
                        "UPDATE media SET links = ?, updated_at = ? WHERE user_id = ? AND id = ?",
                        (merged[:2000], datetime.now(timezone.utc).isoformat(), user_id, iid),
                    )
                    updated_count += 1
            conn.commit()

    if updated_count > 0:
        log_activity_change(
            user_id,
            "AUTO_LINKS_ADDED",
            "",
            f"{updated_count} item(s)",
            f"Snapshot: {snap_id}",
        )
    return {"updated": updated_count, "snapshot_id": snap_id}


def _normalize_domain_input(domain_str: str) -> str:
    raw = str(domain_str or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        try:
            raw = urllib.parse.urlparse(raw).hostname or raw
        except Exception:
            pass
    raw = raw.split("/", 1)[0].split(":", 1)[0].strip()
    if raw.startswith("www."):
        raw = raw[4:]
    return raw


def _replace_domain_in_links(raw_links: str, old_domain: str, new_domain: str) -> tuple:
    """Rewrites matching hostnames in a multi-line links block without altering paths or labels."""
    if not raw_links or not old_domain or not new_domain:
        return raw_links or "", 0

    changed_urls = 0
    out_lines = []

    def _swap_url(match_obj):
        nonlocal changed_urls
        url = match_obj.group(0)
        try:
            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").lower()
            bare = host[4:] if host.startswith("www.") else host
            if bare == old_domain:
                prefix = "www." if host.startswith("www.") and not new_domain.startswith("www.") else ""
                port_part = f":{parsed.port}" if parsed.port else ""
                new_netloc = f"{prefix}{new_domain}{port_part}"
                changed_urls += 1
                return urllib.parse.urlunparse((
                    parsed.scheme,
                    new_netloc,
                    parsed.path,
                    parsed.params,
                    parsed.query,
                    parsed.fragment,
                ))
        except Exception:
            pass
        return url

    for line in str(raw_links).splitlines():
        out_lines.append(_URL_EXTRACT_RE.sub(_swap_url, line))

    return "\n".join(out_lines), changed_urls


def preview_domain_migration(user_id: str, old_domain: str, new_domain: str) -> dict:
    old_d = _normalize_domain_input(old_domain)
    new_d = _normalize_domain_input(new_domain)
    if not old_d or not new_d:
        return {"old_domain": old_d, "new_domain": new_d, "affected_items": 0, "replaced_urls": 0, "samples": []}

    items = get_all_items(user_id, include_archived=True, include_trashed=False)
    affected = []
    total_urls = 0
    for it in items:
        raw_links = it.get("links") or ""
        if not raw_links:
            continue
        new_links, cnt = _replace_domain_in_links(raw_links, old_d, new_d)
        if cnt > 0:
            total_urls += cnt
            affected.append({
                "id": it["id"],
                "title": it.get("title", ""),
                "replaced_urls": cnt,
                "preview_links": new_links.splitlines()[:3],
            })

    return {
        "old_domain": old_d,
        "new_domain": new_d,
        "affected_items": len(affected),
        "replaced_urls": total_urls,
        "samples": affected[:15],
    }


def apply_domain_migration(user_id: str, old_domain: str, new_domain: str) -> dict:
    old_d = _normalize_domain_input(old_domain)
    new_d = _normalize_domain_input(new_domain)
    if not old_d or not new_d or old_d == new_d:
        return {"old_domain": old_d, "new_domain": new_d, "updated_items": 0, "replaced_urls": 0, "snapshot_id": None}

    items = get_all_items(user_id, include_archived=True, include_trashed=False)
    to_update = []
    total_urls = 0
    for it in items:
        raw_links = it.get("links") or ""
        if not raw_links:
            continue
        new_links, cnt = _replace_domain_in_links(raw_links, old_d, new_d)
        if cnt > 0:
            to_update.append((str(it["id"]), _merge_links("", new_links)))
            total_urls += cnt

    if not to_update:
        return {"old_domain": old_d, "new_domain": new_d, "updated_items": 0, "replaced_urls": 0, "snapshot_id": None}

    snap_id = create_undo_snapshot(
        user_id,
        label=f"Domain Swap: {old_d} -> {new_d}",
        item_ids=[iid for iid, _ in to_update],
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for iid, new_links in to_update:
                cur.execute(
                    "UPDATE media SET links = ?, updated_at = ? WHERE user_id = ? AND id = ?",
                    (new_links[:2000], now_iso, user_id, iid),
                )
            conn.commit()

    log_activity_change(
        user_id,
        "DOMAIN_MIGRATION",
        "",
        f"{old_d} -> {new_d}",
        f"Updated {len(to_update)} items ({total_urls} URLs) | Snapshot: {snap_id}",
    )
    return {
        "old_domain": old_d,
        "new_domain": new_d,
        "updated_items": len(to_update),
        "replaced_urls": total_urls,
        "snapshot_id": snap_id,
    }


def get_link_discovery_cache(user_id: str, item_id: str, ttl_hours: int = 24) -> dict:
    """Returns fresh cached site probe outcomes for an item keyed by site_id."""
    if not user_id or not item_id:
        return {}
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=ttl_hours)).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT site_id, status, found_url, checked_at
                FROM link_discovery_cache
                WHERE user_id = ? AND item_id = ? AND checked_at >= ?
                """,
                (user_id, str(item_id), cutoff_iso),
            )
            rows = cur.fetchall()
    return {r["site_id"]: dict(r) for r in rows}


def set_link_discovery_cache(user_id: str, item_id: str, entries: list) -> None:
    if not user_id or not item_id or not entries:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for e in entries:
                site_id = str(e.get("site_id") or "").strip()
                status = str(e.get("status") or "").strip()
                if not site_id or not status:
                    continue
                cur.execute(
                    """
                    INSERT OR REPLACE INTO link_discovery_cache
                        (user_id, item_id, site_id, status, found_url, checked_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, str(item_id), site_id, status, str(e.get("found_url") or "")[:600], now_iso),
                )
            conn.commit()


def get_consumption_activity(user_id: str, days: int = 365) -> dict:
    """
    Aggregates `consumption_log` into a GitHub-style daily activity heatmap,
    current/longest daily streaks, and 12-week chapter/episode trends.
    """
    days = max(30, min(int(days or 365), 730))
    today = datetime.now().date()
    start_date = today - timedelta(days=days - 1)
    start_iso = start_date.strftime("%Y-%m-%d")

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT log_date, media_type, units_added
                FROM consumption_log
                WHERE user_id = ? AND log_date >= ?
                ORDER BY log_date ASC
                """,
                (user_id, start_iso),
            )
            rows = cur.fetchall()

    daily_totals = {}
    daily_breakdown = {}
    total_units = 0
    chapters_total = 0
    episodes_total = 0

    for r in rows:
        d_str = str(r["log_date"])[:10]
        mtype = str(r["media_type"] or "anime").lower()
        units = max(0, _safe_int(r["units_added"], 0))
        if units <= 0:
            continue
        daily_totals[d_str] = daily_totals.get(d_str, 0) + units
        b = daily_breakdown.setdefault(d_str, {"chapters": 0, "episodes": 0})
        if mtype in ("manga", "novel"):
            b["chapters"] += units
            chapters_total += units
        else:
            b["episodes"] += units
            episodes_total += units
        total_units += units

    # Compute current & longest daily streaks across all logged days
    active_dates = sorted(daily_totals.keys())
    longest_streak = 0
    run_streak = 0
    prev_date = None
    for d_str in active_dates:
        try:
            cur_d = datetime.strptime(d_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if prev_date is not None and (cur_d - prev_date).days == 1:
            run_streak += 1
        else:
            run_streak = 1
        if run_streak > longest_streak:
            longest_streak = run_streak
        prev_date = cur_d

    current_streak = 0
    check_d = today
    if check_d.strftime("%Y-%m-%d") not in daily_totals:
        check_d = today - timedelta(days=1)
    while check_d.strftime("%Y-%m-%d") in daily_totals:
        current_streak += 1
        check_d -= timedelta(days=1)

    # 12-week trend (Monday-aligned buckets)
    weekly_trend = []
    for w_idx in range(11, -1, -1):
        w_end = today - timedelta(days=w_idx * 7)
        w_start = w_end - timedelta(days=6)
        w_ch = 0
        w_ep = 0
        cursor_d = w_start
        while cursor_d <= w_end:
            ds = cursor_d.strftime("%Y-%m-%d")
            bd = daily_breakdown.get(ds)
            if bd:
                w_ch += bd["chapters"]
                w_ep += bd["episodes"]
            cursor_d += timedelta(days=1)
        weekly_trend.append({
            "label": w_start.strftime("%b %d"),
            "start": w_start.strftime("%Y-%m-%d"),
            "end": w_end.strftime("%Y-%m-%d"),
            "chapters": w_ch,
            "episodes": w_ep,
            "total": w_ch + w_ep,
        })

    return {
        "days": days,
        "start_date": start_iso,
        "end_date": today.strftime("%Y-%m-%d"),
        "daily": [
            {
                "date": d,
                "total": daily_totals[d],
                "chapters": daily_breakdown[d]["chapters"],
                "episodes": daily_breakdown[d]["episodes"],
            }
            for d in active_dates
        ],
        "active_days": len(active_dates),
        "total_units": total_units,
        "chapters_total": chapters_total,
        "episodes_total": episodes_total,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "weekly_trend": weekly_trend,
    }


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
                mb_id = _safe_optional_int(it.get("mangabakaId") if it.get("mangabakaId") is not None else it.get("mangabaka_id"))
                mu_id = _safe_optional_int(it.get("mangaupdatesId") if it.get("mangaupdatesId") is not None else it.get("mangaupdates_id"))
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