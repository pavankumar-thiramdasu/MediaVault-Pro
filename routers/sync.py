# ==============================================================================
# MediaVault Pro v6.4 (FastAPI) — OAuth 2.0 Handshakes & Provider Sync Router
# ==============================================================================

import urllib.parse
from fastapi import APIRouter, Request, Depends, Body
from fastapi.responses import JSONResponse, RedirectResponse

import network
from schemas import OAuthStartRequest, OAuthDisconnectRequest, ProviderSyncRequest
from dependencies import (
    get_current_user_optional,
    get_current_user,
    render_oauth_popup_result_html,
)
from database import delete_user_setting, get_user_settings_public
from integrations.oauth import (
    build_oauth_authorize_url,
    handle_oauth_callback,
    revoke_oauth_provider_tokens,
)
from security.csrf import get_request_base_url
from services.sync_service import execute_provider_sync

router = APIRouter(tags=["OAuth 2.0 & External Provider Sync"])


@router.post("/api/oauth/start")
@router.post("/api/mal/oauth-start")
def api_oauth_start(
    request: Request,
    payload: OAuthStartRequest = Body(default=OAuthStartRequest()),
    user: dict = Depends(get_current_user),
):
    provider = str(
        payload.provider or request.query_params.get("provider") or "mal"
    ).lower().strip()
    try:
        base_url = get_request_base_url(
            request,
            port=network.PORT,
            lan_mode=network.LAN_MODE,
            https_enabled=network.HTTPS_ENABLED,
        )
    except ValueError as host_err:
        return JSONResponse({"success": False, "error": str(host_err)}, status_code=400)

    auth_url, err = build_oauth_authorize_url(user["id"], provider, base_url)
    if err or not auth_url:
        return JSONResponse(
            {"success": False, "error": err or "OAuth configuration missing"},
            status_code=400,
        )
    return {"success": True, "provider": provider, "auth_url": auth_url}


@router.get("/api/oauth/callback/{provider}")
def api_oauth_callback(provider: str, request: Request):
    q = request.query_params
    if "code" not in q:
        err = q.get("error", "cancelled")
        return RedirectResponse(url=f"/index.html?oauth_error={urllib.parse.quote(err)}")

    user = get_current_user_optional(request)
    try:
        base_url = get_request_base_url(
            request,
            port=network.PORT,
            lan_mode=network.LAN_MODE,
            https_enabled=network.HTTPS_ENABLED,
        )
    except ValueError as host_err:
        return render_oauth_popup_result_html(False, provider.lower().strip(), str(host_err))

    ok, prov, err_msg = handle_oauth_callback(
        code=q.get("code", ""),
        state=q.get("state", ""),
        provider_hint=provider.lower().strip(),
        base_url=base_url,
        current_user_id=user["id"] if user else None,
    )
    return render_oauth_popup_result_html(ok, prov, err_msg)


@router.post("/api/oauth/disconnect")
def api_oauth_disconnect(
    payload: OAuthDisconnectRequest = Body(default=OAuthDisconnectRequest()),
    user: dict = Depends(get_current_user),
):
    provider = str(payload.provider or "").lower().strip()
    if provider in ("mal", "anilist", "simkl", "trakt", "comick", "mangabaka"):
        revoke_oauth_provider_tokens(user["id"], provider)
        delete_user_setting(user["id"], f"{provider}_access_token")
        delete_user_setting(user["id"], f"{provider}_refresh_token")
        if provider == "comick":
            delete_user_setting(user["id"], "comick_scope")
            delete_user_setting(user["id"], "comick_username")
        elif provider == "mangabaka":
            delete_user_setting(user["id"], "mangabaka_scope")
            delete_user_setting(user["id"], "mangabaka_username")
    return {"success": True, "settings": get_user_settings_public(user["id"])}


def _register_provider_sync_route(provider_name: str, direction_name: str):
    def _endpoint(
        payload: ProviderSyncRequest = Body(default=ProviderSyncRequest()),
        user: dict = Depends(get_current_user),
    ):
        ok, res, status_code = execute_provider_sync(
            user_id=user["id"],
            provider=provider_name,
            direction=direction_name,
            items=payload.items,
            dry_run=bool(payload.dry_run),
        )
        return JSONResponse(res, status_code=status_code)

    _endpoint.__name__ = f"api_sync_{provider_name}_{direction_name}"
    router.add_api_route(
        f"/api/{provider_name}/{direction_name}",
        _endpoint,
        methods=["POST"],
        name=f"api_sync_{provider_name}_{direction_name}",
    )


for _prov in ("anilist", "mal", "simkl", "trakt", "comick", "mangabaka"):
    for _dir in ("pull", "push"):
        _register_provider_sync_route(_prov, _dir)