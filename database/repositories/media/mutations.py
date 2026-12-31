# ==============================================================================
# MediaVault Pro v7.1 — Vault Write, Bulk Edit, Restore & Delete Mutations
# (database/repositories/media/mutations.py)
# ==============================================================================

import json
import secrets
from datetime import datetime, timezone

from database.connection import DB_LOCK, get_db_connection
from database.repositories.backups import create_rolling_backup
from database.repositories.media.helpers import (
    _YMD_RE,
    _default_progress_unit,
    _normalize_category_and_genres,
    _parse_json_dict,
    _parse_json_list,
    _safe_int,
    _safe_manual_hiatus,
    _safe_optional_int,
)
from database.repositories.notifications import (
    create_undo_snapshot,
    log_activity_change,
)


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