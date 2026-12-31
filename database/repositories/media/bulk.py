# ==============================================================================
# MediaVault Pro v7.1 — Batch Import, Deduplication & Consistency Repair
# (database/repositories/media/bulk.py)
# ==============================================================================

import secrets

from database.connection import DB_LOCK, get_db_connection
from database.repositories.media.helpers import (
    _build_vault_lookup,
    _extract_title_variants,
    _find_vault_match,
    _merge_alt_titles,
    _merge_links,
    _normalize_category_and_genres,
    _normalize_thumb_url,
    _parse_json_list,
    _register_item_in_lookup,
    _safe_int,
    _safe_manual_hiatus,
    _safe_optional_int,
)
from database.repositories.media.mutations import _upsert_item_cursor, save_items_batch
from database.repositories.media.queries import get_all_items
from database.repositories.notifications import (
    create_undo_snapshot,
    log_activity_change,
)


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