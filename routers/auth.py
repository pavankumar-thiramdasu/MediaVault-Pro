# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Auth, Setup, Sessions & Preferences Router
# ==============================================================================

from typing import Any, Dict
from fastapi import APIRouter, Request, Depends, Body
from fastapi.responses import JSONResponse

import config
import network
from schemas import AuthCredentialsRequest, UserPreferencesRequest
from dependencies import (
    get_active_session_token,
    get_client_ip,
    get_current_user_optional,
    get_current_user,
)
from database import (
    is_first_run_setup_required,
    create_first_admin_user,
    authenticate_user,
    list_all_users_for_admin,
    list_shared_users,
    get_security_logs,
    get_error_logs,
    list_verified_backups,
    log_security_event,
    update_user_settings,
    get_user_settings_public,
)
from security.sessions import (
    revoke_session,
    revoke_all_user_sessions,
    set_session_cookie,
    clear_session_cookie,
)
from services.auth_service import (
    build_authenticated_status_payload,
    update_user_preferences_workflow,
)

router = APIRouter(tags=["Authentication & User Preferences"])


@router.get("/api/status")
def api_status(request: Request):
    setup_req = is_first_run_setup_required()
    user = get_current_user_optional(request)
    if not user:
        return {
            "ok": True,
            "authenticated": False,
            "setup_required": setup_req,
            "db": config.DB_FILE,
        }
    return build_authenticated_status_payload(user)


@router.post("/api/auth/setup")
def api_first_run_setup(
    request: Request,
    payload: AuthCredentialsRequest = Body(default=AuthCredentialsRequest()),
):
    username = str(payload.username or "").strip()
    password = str(payload.password or "")
    client_ip = get_client_ip(request)

    auth_res, err = create_first_admin_user(username, password, ip_addr=client_ip)
    if err or not auth_res:
        status_code = 403 if "already completed" in str(err) else 400
        return JSONResponse({"error": err or "Setup failed"}, status_code=status_code)

    user_obj = auth_res["user"]
    user_obj["csrf_token"] = auth_res["csrf_token"]
    resp_data = build_authenticated_status_payload(user_obj)
    resp_data["success"] = True
    response = JSONResponse(resp_data, status_code=200)
    return set_session_cookie(
        response, request, auth_res["token"], https_enabled=network.HTTPS_ENABLED
    )


@router.post("/api/auth/login")
def api_login(
    request: Request,
    payload: AuthCredentialsRequest = Body(default=AuthCredentialsRequest()),
):
    username = str(payload.username or "").strip()
    password = str(payload.password or "")
    if not username or not password:
        return JSONResponse({"error": "Username and password are required."}, status_code=400)

    client_ip = get_client_ip(request)
    ua = request.headers.get("user-agent", "")
    auth_res, err = authenticate_user(username, password, ip_addr=client_ip, user_agent=ua)
    if err or not auth_res:
        status_code = 429 if "wait" in str(err).lower() else 401
        return JSONResponse({"error": err or "Authentication failed"}, status_code=status_code)

    user_obj = auth_res["user"]
    user_obj["csrf_token"] = auth_res["csrf_token"]
    resp_data = build_authenticated_status_payload(user_obj)
    resp_data["success"] = True
    response = JSONResponse(resp_data, status_code=200)
    return set_session_cookie(
        response, request, auth_res["token"], https_enabled=network.HTTPS_ENABLED
    )


@router.post("/api/auth/logout")
def api_logout(request: Request):
    tok = get_active_session_token(request)
    if tok:
        revoke_session(tok)
    response = JSONResponse({"success": True}, status_code=200)
    return clear_session_cookie(response)


@router.post("/api/auth/logout-all")
def api_logout_all_devices(request: Request, user: dict = Depends(get_current_user)):
    revoke_all_user_sessions(user["id"])
    log_security_event(user["id"], user["username"], "LOGOUT_ALL_DEVICES", get_client_ip(request))
    response = JSONResponse(
        {"success": True, "message": "Signed out of all devices."}, status_code=200
    )
    return clear_session_cookie(response)


@router.get("/api/users")
def api_get_users(user: dict = Depends(get_current_user)):
    resp = {
        "me": user,
        "shared_users": list_shared_users(user["id"]),
    }
    if user["role"] == "admin":
        resp["all_users"] = list_all_users_for_admin()
        resp["security"] = get_security_logs(35)
        resp["error_logs"] = get_error_logs(35)
        resp["verified_backups"] = list_verified_backups()
    return resp


@router.post("/api/users/preferences")
def api_update_user_preferences(
    request: Request,
    payload: UserPreferencesRequest = Body(default=UserPreferencesRequest()),
    user: dict = Depends(get_current_user),
):
    current_tok = get_active_session_token(request)
    data = payload.model_dump(exclude_unset=True)
    ok, res, status_code = update_user_preferences_workflow(
        user, current_tok, data, client_ip=get_client_ip(request)
    )
    if not ok:
        return JSONResponse({"error": res}, status_code=status_code)
    return res


@router.post("/api/settings")
def api_save_user_settings(
    data: Dict[str, Any] = Body(default_factory=dict),
    user: dict = Depends(get_current_user),
):
    update_user_settings(user["id"], data)
    return {"success": True, "settings": get_user_settings_public(user["id"])}