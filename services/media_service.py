# ==============================================================================
# MediaVault Pro v6.2 — Media Vault Business Workflow Service (services/media_service.py)
# ==============================================================================
# [STUDY NOTE]:
# - Provides clean workflow functions for saving single or batch media items,
#   bulk updates, import previews/applies, field provenance resets, and library
#   consistency checks.
# - Ready to be called by both FastAPI routers and future MCP / LangGraph tools.
# ==============================================================================
# ==============================================================================
# MediaVault Pro v6.2 — Media Vault Business Workflow Service (services/media_service.py)
# ==============================================================================

from database.repositories.media import (
    get_all_items,
    save_item,
    save_items_batch,
    delete_item,
    atomic_bulk_update,
    preview_import_batch,
    apply_import_batch,
    reset_field_to_catalog_default,
    run_library_consistency_check,
)
from database.repositories.notifications import add_user_notification
from integrations.enrichment import enrich_items_metadata


def save_media_payload_workflow(user_id: str, payload):
    if isinstance(payload, list):
        save_items_batch(user_id, payload, source="manual", snapshot_label="Batch Item Save")
        return True, {"success": True, "count": len(payload)}, 200
    if isinstance(payload, dict):
        save_item(user_id, payload, source="manual")
        return True, {"success": True, "count": 1}, 200
    return False, {"error": "Invalid item payload"}, 400


def delete_media_item_workflow(user_id: str, item_id: str, permanent: bool = False) -> dict:
    snap_id = delete_item(user_id, item_id, permanent=permanent)
    return {"success": True, "snapshot_id": snap_id}


def bulk_update_items_workflow(user_id: str, item_ids: list, updates: dict) -> dict:
    updated_cnt, snap_id = atomic_bulk_update(user_id, item_ids, updates)
    return {"success": True, "updated_count": updated_cnt, "snapshot_id": snap_id}


def import_preview_workflow(user_id: str, incoming_items: list) -> dict:
    preview_res = preview_import_batch(user_id, incoming_items)
    return {"success": True, **preview_res}


def import_apply_workflow(
    user_id: str,
    incoming_items: list,
    conflict_mode: str = "preserve_local",
    auto_enrich: bool = True,
) -> dict:
    items_to_import = incoming_items or []
    enrich_stats = {
        "enriched": 0,
        "from_cache": 0,
        "from_anilist": 0,
        "from_mangadex": 0,
        "from_mal": 0,
        "unmatched": 0,
    }

    if auto_enrich and items_to_import:
        items_to_import, enrich_stats = enrich_items_metadata(
            user_id, items_to_import, only_missing=True
        )

    apply_res = apply_import_batch(user_id, items_to_import, conflict_mode=conflict_mode)
    if enrich_stats["enriched"] > 0:
        add_user_notification(
            user_id,
            "Auto-Enriched Imported Titles",
            (
                f"Fetched covers & metadata for {enrich_stats['enriched']} title(s) "
                f"(AniList: {enrich_stats['from_anilist']}, MangaDex: {enrich_stats['from_mangadex']}, "
                f"MAL: {enrich_stats['from_mal']}, Cache: {enrich_stats['from_cache']})."
            ),
            badge="IMPORT",
        )
    return {"success": True, **apply_res, "enrichment": enrich_stats}


def enrich_existing_vault_workflow(
    user_id: str,
    item_ids: list = None,
    media_type: str = None,
    only_missing: bool = True,
) -> dict:
    all_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    targets = []
    id_set = set(str(x) for x in item_ids) if item_ids else None

    for it in all_items:
        if id_set and str(it["id"]) not in id_set:
            continue
        if media_type and media_type != "all" and it.get("type") != media_type:
            continue
        if it.get("type") not in ("anime", "manga", "novel"):
            continue
        if only_missing and it.get("thumbnail") and it.get("description"):
            continue
        targets.append(it)

    if not targets:
        return {
            "success": True,
            "checked": 0,
            "enriched": 0,
            "unmatched": 0,
            "message": "All titles in this category already have covers and descriptions.",
        }

    enriched_items, stats = enrich_items_metadata(user_id, targets, only_missing=only_missing)
    snap_id = None
    if stats["enriched"] > 0:
        snap_id = save_items_batch(
            user_id,
            enriched_items,
            source="api",
            snapshot_label="Auto-Enrich Missing Metadata",
        )
        add_user_notification(
            user_id,
            "Vault Metadata Enriched",
            (
                f"Filled covers & metadata for {stats['enriched']}/{len(targets)} title(s) "
                f"(AniList: {stats['from_anilist']}, MangaDex: {stats['from_mangadex']}, MAL: {stats['from_mal']})."
            ),
            badge="CATALOG",
        )

    msg = (
        f"Auto-filled {stats['enriched']}/{len(targets)} title(s) "
        f"(AniList: {stats['from_anilist']}, MangaDex: {stats['from_mangadex']}, MAL: {stats['from_mal']}, Unmatched: {stats['unmatched']})."
        if stats["enriched"] > 0
        else f"Checked {len(targets)} title(s) missing covers, but 0 matched on AniList, MangaDex, or MAL."
    )
    return {
        "success": True,
        "checked": len(targets),
        "snapshot_id": snap_id,
        "message": msg,
        **stats,
    }


def restore_field_workflow(user_id: str, item_id: str, field_name: str) -> dict:
    ok, msg = reset_field_to_catalog_default(user_id, item_id, field_name)
    return {"success": ok, "message": msg}


def consistency_check_workflow(user_id: str, auto_repair: bool = True) -> dict:
    report = run_library_consistency_check(user_id, auto_repair=auto_repair)
    return {"success": True, "merged": report.get("total_repairs", 0), **report}