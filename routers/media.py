# ==============================================================================
# MediaVault Pro v7.1 (FastAPI) — Media CRUD, Auto-Link Finder, Releases,
# Unread Feed, Domain Migrator, Link Health, File Enricher, Heatmap,
# Yearly Wrapped, Custom Collections & Rich Details Router
# ==============================================================================

from fastapi import APIRouter, Request, Depends, Body
from fastapi.responses import JSONResponse

from schemas import (
    BulkUpdateRequest,
    ImportBatchRequest,
    EnrichVaultRequest,
    EnrichFileOnlyRequest,
    RestoreFieldRequest,
    ConsistencyCheckRequest,
    NotificationActionRequest,
    ReminderActionRequest,
    UndoRestoreRequest,
    DiscoverLinksRequest,
    ApplyDiscoveredLinksRequest,
    QuickLinkRequest,
    CheckReleasesRequest,
    DomainMigrateRequest,
    CheckLinksHealthRequest,
    CollectionCreateRequest,
    CollectionUpdateRequest,
    CollectionItemToggleRequest,
    ItemCollectionsUpdateRequest,
)
from dependencies import get_current_user
from database import (
    add_user_notification,
    get_user_notifications,
    delete_user_notification,
    clear_user_notifications,
    mark_reminder_action,
    get_activity_history,
    list_undo_snapshots,
    restore_undo_snapshot,
)
from integrations.catalog_search import get_release_calendar_and_alerts
from services.media_service import (
    save_media_payload_workflow,
    delete_media_item_workflow,
    bulk_update_items_workflow,
    import_preview_workflow,
    import_apply_workflow,
    enrich_existing_vault_workflow,
    enrich_file_only_workflow,
    restore_field_workflow,
    consistency_check_workflow,
    list_probe_sites_workflow,
    discover_links_workflow,
    apply_discovered_links_workflow,
    quick_link_bookmarklet_workflow,
    get_unread_items_workflow,
    check_releases_workflow,
    domain_migrate_workflow,
    check_links_health_workflow,
    activity_stats_workflow,
    get_item_rich_details_workflow,
    yearly_wrapped_workflow,
    list_collections_workflow,
    create_collection_workflow,
    update_collection_workflow,
    delete_collection_workflow,
    toggle_collection_item_workflow,
    set_item_collections_workflow,
)
from services.sharing_service import get_vault_items_for_viewer

router = APIRouter(tags=["Media Vault CRUD, Links, Releases, Wrapped & Collections"])


@router.get("/api/items")
def api_get_items(request: Request, user: dict = Depends(get_current_user)):
    q = request.query_params
    owner_id = q.get("owner_id", user["id"])
    include_arch = q.get("include_archived", "true").lower() == "true"
    include_trash = q.get("include_trashed", "false").lower() == "true"

    ok, res, status_code = get_vault_items_for_viewer(
        viewer_user_id=user["id"],
        requested_owner_id=owner_id,
        include_archived=include_arch,
        include_trashed=include_trash,
    )
    if not ok:
        return JSONResponse(res, status_code=status_code)
    return res


@router.post("/api/items")
async def api_save_items(request: Request, user: dict = Depends(get_current_user)):
    try:
        data = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON body"}, status_code=400)

    ok, res, status_code = save_media_payload_workflow(user["id"], data)
    return JSONResponse(res, status_code=status_code)


@router.delete("/api/items/{item_id:path}")
def api_delete_item(item_id: str, request: Request, user: dict = Depends(get_current_user)):
    is_perm = request.query_params.get("permanent", "false").lower() == "true"
    return delete_media_item_workflow(user["id"], item_id, permanent=is_perm)


@router.post("/api/items/bulk")
def api_bulk_items(
    payload: BulkUpdateRequest = Body(default=BulkUpdateRequest()),
    user: dict = Depends(get_current_user),
):
    return bulk_update_items_workflow(user["id"], payload.item_ids, payload.updates)


@router.post("/api/items/import-preview")
def api_import_preview(
    payload: ImportBatchRequest = Body(default=ImportBatchRequest()),
    user: dict = Depends(get_current_user),
):
    return import_preview_workflow(user["id"], payload.items)


@router.post("/api/items/import-apply")
def api_import_apply(
    payload: ImportBatchRequest = Body(default=ImportBatchRequest()),
    user: dict = Depends(get_current_user),
):
    return import_apply_workflow(
        user["id"],
        payload.items,
        conflict_mode=payload.conflict_mode,
        auto_enrich=bool(payload.auto_enrich),
    )


@router.post("/api/items/enrich")
def api_enrich_items(
    payload: EnrichVaultRequest = Body(default=EnrichVaultRequest()),
    user: dict = Depends(get_current_user),
):
    return enrich_existing_vault_workflow(
        user["id"],
        item_ids=payload.item_ids,
        media_type=payload.media_type,
        only_missing=bool(payload.only_missing),
    )


@router.post("/api/items/enrich-file")
def api_enrich_file_only(
    payload: EnrichFileOnlyRequest = Body(default=EnrichFileOnlyRequest()),
    user: dict = Depends(get_current_user),
):
    """Side tool (Option B): enriches an uploaded spreadsheet/JSON without importing into SQLite."""
    res = enrich_file_only_workflow(
        user["id"],
        incoming_items=payload.items,
        only_missing=bool(payload.only_missing),
    )
    if not res.get("success"):
        return JSONResponse(res, status_code=400)
    return res


@router.post("/api/items/restore-field")
def api_restore_field(
    payload: RestoreFieldRequest = Body(default=RestoreFieldRequest()),
    user: dict = Depends(get_current_user),
):
    return restore_field_workflow(user["id"], payload.item_id, payload.field)


@router.post("/api/vault/consistency")
@router.post("/api/items/deduplicate")
def api_vault_consistency(
    payload: ConsistencyCheckRequest = Body(default=ConsistencyCheckRequest()),
    user: dict = Depends(get_current_user),
):
    return consistency_check_workflow(user["id"], auto_repair=bool(payload.auto_repair))


# --- v7.0/v7.1: Auto-Link Finder, Bookmarklet, Releases, Unread, Domain Migrator, Rich Details ---
@router.get("/api/items/probe-sites")
def api_probe_sites(request: Request, user: dict = Depends(get_current_user)):
    mtype = (request.query_params.get("type") or "").strip().lower() or None
    return list_probe_sites_workflow(media_type=mtype)


@router.post("/api/items/discover-links")
def api_discover_links(
    payload: DiscoverLinksRequest = Body(default=DiscoverLinksRequest()),
    user: dict = Depends(get_current_user),
):
    res = discover_links_workflow(
        user_id=user["id"],
        item_id=payload.item_id,
        item_ids=payload.item_ids,
        site_ids=payload.site_ids,
        include_trackers=bool(payload.include_trackers),
        probe_sites=bool(payload.probe_sites),
        force_refresh=bool(payload.force_refresh),
        auto_apply_high_confidence=bool(payload.auto_apply_high_confidence),
    )
    if not res.get("success"):
        return JSONResponse(res, status_code=400)
    return res


@router.post("/api/items/discover-links/apply")
def api_apply_discovered_links(
    payload: ApplyDiscoveredLinksRequest = Body(default=ApplyDiscoveredLinksRequest()),
    user: dict = Depends(get_current_user),
):
    return apply_discovered_links_workflow(
        user_id=user["id"],
        updates=payload.updates,
        snapshot_label=payload.snapshot_label,
    )


@router.post("/api/items/quick-link")
def api_quick_link(
    payload: QuickLinkRequest = Body(default=QuickLinkRequest()),
    user: dict = Depends(get_current_user),
):
    res = quick_link_bookmarklet_workflow(
        user_id=user["id"],
        url=payload.url,
        page_title=payload.page_title,
        item_id=payload.item_id,
        add_to_inbox_if_missing=bool(payload.add_to_inbox_if_missing),
        media_type=payload.media_type,
    )
    if not res.get("success"):
        return JSONResponse(res, status_code=400)
    return res


@router.get("/api/items/unread")
def api_get_unread_items(user: dict = Depends(get_current_user)):
    return get_unread_items_workflow(user["id"])


@router.get("/api/items/{item_id}/rich-details")
def api_get_item_rich_details(item_id: str, request: Request, user: dict = Depends(get_current_user)):
    force = request.query_params.get("force", "false").lower() == "true"
    ok, res, status_code = get_item_rich_details_workflow(user["id"], item_id, force=force)
    return JSONResponse(res, status_code=status_code)


@router.post("/api/items/{item_id}/collections")
def api_set_item_collections(
    item_id: str,
    payload: ItemCollectionsUpdateRequest = Body(default=ItemCollectionsUpdateRequest()),
    user: dict = Depends(get_current_user),
):
    ok, res, status_code = set_item_collections_workflow(
        user["id"], item_id=item_id, collection_ids=payload.collection_ids
    )
    return JSONResponse(res, status_code=status_code)


@router.post("/api/items/check-releases")
def api_check_releases(
    payload: CheckReleasesRequest = Body(default=CheckReleasesRequest()),
    user: dict = Depends(get_current_user),
):
    return check_releases_workflow(
        user_id=user["id"],
        item_ids=payload.item_ids,
        media_type=payload.media_type,
        force=bool(payload.force),
        max_items=int(payload.max_items or 40),
    )


@router.post("/api/items/domain-migrate")
def api_domain_migrate(
    payload: DomainMigrateRequest = Body(default=DomainMigrateRequest()),
    user: dict = Depends(get_current_user),
):
    return domain_migrate_workflow(
        user_id=user["id"],
        old_domain=payload.old_domain,
        new_domain=payload.new_domain,
        apply=bool(payload.apply),
    )


@router.post("/api/items/check-links")
def api_check_links_health(
    payload: CheckLinksHealthRequest = Body(default=CheckLinksHealthRequest()),
    user: dict = Depends(get_current_user),
):
    return check_links_health_workflow(
        user_id=user["id"],
        item_ids=payload.item_ids,
        media_type=payload.media_type,
        max_links=int(payload.max_links or 60),
    )


@router.get("/api/stats/activity")
def api_stats_activity(request: Request, user: dict = Depends(get_current_user)):
    raw_days = request.query_params.get("days", "365")
    try:
        days = int(raw_days)
    except ValueError:
        days = 365
    return activity_stats_workflow(user["id"], days=days)


@router.get("/api/stats/wrapped")
def api_stats_wrapped(request: Request, user: dict = Depends(get_current_user)):
    raw_year = request.query_params.get("year")
    year = None
    if raw_year is not None and str(raw_year).strip():
        try:
            year = int(raw_year)
        except ValueError:
            year = None
    return yearly_wrapped_workflow(user["id"], year=year)


# --- v7.1: Custom Collections Endpoints ---
@router.get("/api/collections")
def api_list_collections(user: dict = Depends(get_current_user)):
    return list_collections_workflow(user["id"])


@router.post("/api/collections")
def api_create_collection(
    payload: CollectionCreateRequest = Body(default=CollectionCreateRequest()),
    user: dict = Depends(get_current_user),
):
    ok, res, status_code = create_collection_workflow(
        user["id"],
        name=payload.name,
        icon=payload.icon,
        color=payload.color,
    )
    return JSONResponse(res, status_code=status_code)


@router.patch("/api/collections/{collection_id}")
def api_update_collection(
    collection_id: str,
    payload: CollectionUpdateRequest = Body(default=CollectionUpdateRequest()),
    user: dict = Depends(get_current_user),
):
    ok, res, status_code = update_collection_workflow(
        user["id"],
        collection_id=collection_id,
        name=payload.name,
        icon=payload.icon,
        color=payload.color,
    )
    return JSONResponse(res, status_code=status_code)


@router.delete("/api/collections/{collection_id}")
def api_delete_collection(collection_id: str, user: dict = Depends(get_current_user)):
    ok, res, status_code = delete_collection_workflow(user["id"], collection_id=collection_id)
    return JSONResponse(res, status_code=status_code)


@router.post("/api/collections/{collection_id}/items")
def api_toggle_collection_item(
    collection_id: str,
    payload: CollectionItemToggleRequest = Body(default=CollectionItemToggleRequest()),
    user: dict = Depends(get_current_user),
):
    ok, res, status_code = toggle_collection_item_workflow(
        user["id"],
        collection_id=collection_id,
        item_id=payload.item_id,
        member=bool(payload.member),
    )
    return JSONResponse(res, status_code=status_code)


@router.get("/api/notifications")
def api_get_notifications(user: dict = Depends(get_current_user)):
    return {"notifications": get_user_notifications(user["id"], limit=50)}


@router.post("/api/notifications")
def api_post_notifications(
    payload: NotificationActionRequest = Body(default=NotificationActionRequest()),
    user: dict = Depends(get_current_user),
):
    action = payload.action or "add"
    if action == "add":
        add_user_notification(
            user["id"],
            title=payload.title or "App Notification",
            message=payload.message or "",
            badge=payload.badge or "INFO",
            thumbnail=payload.thumbnail or "",
        )
    elif action == "delete" and payload.id:
        delete_user_notification(user["id"], payload.id)
    elif action == "clear":
        clear_user_notifications(user["id"])
    return {
        "success": True,
        "notifications": get_user_notifications(user["id"], limit=50),
    }


@router.post("/api/reminders/action")
def api_reminders_action(
    payload: ReminderActionRequest = Body(default=ReminderActionRequest()),
    user: dict = Depends(get_current_user),
):
    rem_key = str(payload.reminder_key or "").strip()
    action = str(payload.action or "checked").strip()
    if rem_key:
        mark_reminder_action(user["id"], rem_key, action=action)
    cal_data = get_release_calendar_and_alerts(user["id"])
    return {"success": True, **cal_data}


@router.get("/api/activity-history")
def api_activity_history(user: dict = Depends(get_current_user)):
    return {"history": get_activity_history(user["id"], limit=50)}


@router.get("/api/undo")
def api_list_undo(user: dict = Depends(get_current_user)):
    return {"snapshots": list_undo_snapshots(user["id"])}


@router.post("/api/undo/restore")
def api_restore_undo(
    payload: UndoRestoreRequest = Body(default=UndoRestoreRequest()),
    user: dict = Depends(get_current_user),
):
    ok, msg = restore_undo_snapshot(user["id"], snapshot_id=payload.snapshot_id)
    return {"success": ok, "message": msg, "snapshots": list_undo_snapshots(user["id"])}