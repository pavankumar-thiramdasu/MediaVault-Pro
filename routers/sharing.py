# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Selective List Sharing & Vault Clone Router
# ==============================================================================

from fastapi import APIRouter, Depends, Body
from fastapi.responses import JSONResponse

from schemas import ShareItemsRequest, CloneItemsRequest
from dependencies import get_current_user
from services.sharing_service import update_sharing_workflow, clone_shared_items_to_vault

router = APIRouter(tags=["Vault Sharing & Cloning"])


@router.post("/api/items/share")
def api_share_items(
    payload: ShareItemsRequest = Body(default=ShareItemsRequest()),
    user: dict = Depends(get_current_user),
):
    return update_sharing_workflow(user["id"], payload.model_dump())


@router.post("/api/items/clone")
def api_clone_items(
    payload: CloneItemsRequest = Body(default=CloneItemsRequest()),
    user: dict = Depends(get_current_user),
):
    ok, res, status_code = clone_shared_items_to_vault(user["id"], payload.items)
    return JSONResponse(res, status_code=status_code)