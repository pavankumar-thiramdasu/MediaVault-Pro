# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Media CRUD, Bulk Edit, Import, Undo & Alerts
# ==============================================================================

from fastapi import APIRouter, Request, Depends, Body
from fastapi.responses import JSONResponse
from schemas import EnrichVaultRequest
from services.media_service import enrich_existing_vault_workflow

from schemas import (
    BulkUpdateRequest,
    ImportBatchRequest,
    RestoreFieldRequest,
    ConsistencyCheckRequest,
    NotificationActionRequest,
    ReminderActionRequest,
    UndoRestoreRequest,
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
    restore_field_workflow,
    consistency_check_workflow,
)
from services.sharing_service import get_vault_items_for_viewer

router = APIRouter(tags=["Media Vault CRUD & Undo"])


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


# @router.post("/api/items/import-apply")
# def api_import_apply(
#     payload: ImportBatchRequest = Body(default=ImportBatchRequest()),
#     user: dict = Depends(get_current_user),
# ):
#     return import_apply_workflow(user["id"], payload.items, conflict_mode=payload.conflict_mode)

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