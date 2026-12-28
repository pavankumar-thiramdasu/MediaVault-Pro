# ==============================================================================
# MediaVault Pro v6.2 — Multi-User Vault Sharing & Cloning Service (services/sharing_service.py)
# ==============================================================================
# [STUDY NOTE]:
# - Enforces strict read-only access rules when viewing another user's shared
#   vault, returning HTTP 403 if the target user has not enabled vault sharing.
# ==============================================================================

from database.repositories.media import get_all_items, save_item
from database.repositories.sharing import list_shared_users, update_items_sharing


def get_vault_items_for_viewer(
    viewer_user_id: str,
    requested_owner_id: str = None,
    include_archived: bool = True,
    include_trashed: bool = False,
):
    """
    Returns (ok: bool, items_or_error: list | dict, status_code: int).
    When viewing another user's vault, verifies that the target user has enabled
    sharing and returns only items marked `is_shared = 1` (excluding archived/trashed).
    """
    owner_id = requested_owner_id or viewer_user_id
    if owner_id != viewer_user_id:
        shared_users = list_shared_users(viewer_user_id)
        if not any(u["id"] == owner_id for u in shared_users):
            return False, {"error": "This user has not shared their vault."}, 403
        items = get_all_items(
            owner_id, shared_only=True, include_archived=False, include_trashed=False
        )
        return True, items, 200

    items = get_all_items(
        viewer_user_id,
        shared_only=False,
        include_archived=include_archived,
        include_trashed=include_trashed,
    )
    return True, items, 200


def update_sharing_workflow(user_id: str, data: dict) -> dict:
    update_items_sharing(
        user_id,
        data.get("mode", "single"),
        status_filter=data.get("status"),
        item_id=data.get("item_id"),
        is_shared=bool(data.get("is_shared", False)),
    )
    return {"success": True}


def clone_shared_items_to_vault(user_id: str, items_to_clone: list):
    """
    Copies one or more shared items into the current user's personal vault with
    `is_shared = False` and `is_trashed = False`.
    """
    if not isinstance(items_to_clone, list) or not items_to_clone:
        return False, {"error": "No items provided to copy"}, 400
    for it in items_to_clone:
        if isinstance(it, dict):
            cloned = dict(it)
            cloned["is_shared"] = False
            cloned["is_trashed"] = False
            save_item(user_id, cloned, source="manual")
    return True, {"success": True, "count": len(items_to_clone)}, 200