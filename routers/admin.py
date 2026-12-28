# ==============================================================================
# MediaVault Pro v6.4 (FastAPI) — Admin Controls, Encrypted Backups & Network
# ==============================================================================

import os
from typing import Any, Dict
from fastapi import APIRouter, Request, Depends, Body
from fastapi.responses import Response, JSONResponse

import config
import network
from schemas import (
    TailscaleServeRequest,
    AdminUserActionRequest,
    RestoreBackupRequest,
    AdminErrorLogActionRequest,
)
from dependencies import get_client_ip, get_current_user, require_admin
from database import (
    update_server_oauth_config,
    get_server_oauth_config_public,
    get_security_logs,
    get_error_logs,
    clear_error_logs,
)
from network import (
    detect_lan_ip,
    detect_tailscale_ip,
    detect_tailscale_dns,
    is_tailscale_serve_active,
    start_tailscale_serve,
    stop_tailscale_serve,
)
from services.auth_service import execute_admin_user_action
from services.backup_service import (
    create_admin_backup_workflow,
    prepare_backup_download_workflow,
    restore_backup_workflow,
    rotate_keys_workflow,
)

router = APIRouter(tags=["Admin Controls, Backups & Network"])


@router.get("/api/network-info")
def api_network_info(user: dict = Depends(get_current_user)):
    port = network.PORT
    lan_mode = network.LAN_MODE
    https_enabled = network.HTTPS_ENABLED

    lan_ip = detect_lan_ip() if lan_mode else None
    ts_ip = detect_tailscale_ip() if lan_mode else None
    ts_dns = detect_tailscale_dns()
    ts_serve_on = is_tailscale_serve_active(port)
    scheme = "https" if https_enabled else "http"
    return {
        "port": port,
        "lan_mode": lan_mode,
        "https_enabled": https_enabled,
        "scheme": scheme,
        "db_path": os.path.abspath(config.DB_FILE),
        "lan_ip": lan_ip,
        "lan_url": f"{scheme}://{lan_ip}:{port}" if (lan_mode and lan_ip) else None,
        "tailscale_ip": ts_ip,
        "tailscale_ip_url": f"{scheme}://{ts_ip}:{port}" if (lan_mode and ts_ip) else None,
        "tailscale_dns": ts_dns,
        "tailscale_serve_active": ts_serve_on,
        "tailscale_serve_url": f"https://{ts_dns}" if (ts_serve_on and ts_dns) else None,
    }


@router.post("/api/tailscale-serve")
def api_tailscale_serve(
    payload: TailscaleServeRequest = Body(default=TailscaleServeRequest()),
    admin_user: dict = Depends(require_admin),
):
    port = network.PORT
    action = payload.action or "start"
    ok, msg = stop_tailscale_serve() if action == "stop" else start_tailscale_serve(port)
    return JSONResponse(
        {
            "success": ok,
            "message": msg,
            "tailscale_serve_active": is_tailscale_serve_active(port),
            "tailscale_dns": detect_tailscale_dns(),
            "port": port,
        },
        status_code=(200 if ok else 400),
    )


@router.post("/api/admin/users")
def api_admin_users(
    request: Request,
    payload: AdminUserActionRequest = Body(default=AdminUserActionRequest()),
    admin_user: dict = Depends(require_admin),
):
    ok, res, status_code = execute_admin_user_action(
        admin_user, payload.model_dump(), client_ip=get_client_ip(request)
    )
    if not ok:
        return JSONResponse({"error": res}, status_code=status_code)
    return res


@router.post("/api/admin/oauth-config")
def api_admin_oauth_config(
    data: Dict[str, Any] = Body(default_factory=dict),
    admin_user: dict = Depends(require_admin),
):
    update_server_oauth_config(data)
    srv_cfg_public = get_server_oauth_config_public()
    return {
        "success": True,
        "server_oauth_config": srv_cfg_public,
        "oauth_providers_ready": {
            "mal": bool(srv_cfg_public.get("mal_client_id")),
            "anilist": bool(srv_cfg_public.get("anilist_client_id")),
            "simkl": bool(srv_cfg_public.get("simkl_client_id")),
            "trakt": bool(srv_cfg_public.get("trakt_client_id")),
            "comick": bool(srv_cfg_public.get("comick_client_id")),
            "mangabaka": bool(srv_cfg_public.get("mangabaka_client_id")),
        },
    }


@router.post("/api/admin/rotate-keys")
def api_admin_rotate_keys(request: Request, admin_user: dict = Depends(require_admin)):
    ok, res, status_code = rotate_keys_workflow(admin_user, client_ip=get_client_ip(request))
    return JSONResponse(res, status_code=status_code)


@router.post("/api/admin/backup")
def api_admin_backup(request: Request, admin_user: dict = Depends(require_admin)):
    return create_admin_backup_workflow(admin_user, client_ip=get_client_ip(request))


@router.get("/api/admin/download-backup")
def api_admin_download_backup(request: Request, admin_user: dict = Depends(require_admin)):
    q = request.query_params
    fname = q.get("file", "")
    decrypt_flag = q.get("decrypt", "false").lower() == "true"
    confirm_plain = q.get("confirm_plaintext", "false").lower() == "true"

    ok, data_or_err, dl_name, status_code = prepare_backup_download_workflow(
        fname, decrypt=decrypt_flag, confirm_plaintext=confirm_plain
    )
    if not ok:
        if status_code == 404:
            return Response(content=data_or_err, status_code=404)
        return JSONResponse({"error": data_or_err}, status_code=status_code)

    mime = "application/x-sqlite3" if dl_name.endswith(".db") else "application/octet-stream"
    return Response(
        content=data_or_err,
        status_code=200,
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{dl_name}"',
            "Content-Length": str(len(data_or_err)),
        },
    )


@router.post("/api/admin/restore-backup")
def api_admin_restore_backup(
    request: Request,
    payload: RestoreBackupRequest = Body(default=RestoreBackupRequest()),
    admin_user: dict = Depends(require_admin),
):
    return restore_backup_workflow(
        admin_user, payload.filename or "", client_ip=get_client_ip(request)
    )


@router.get("/api/admin/security-logs")
def api_admin_security_logs(admin_user: dict = Depends(require_admin)):
    return get_security_logs(50)


@router.get("/api/admin/error-logs")
def api_get_admin_error_logs(admin_user: dict = Depends(require_admin)):
    return {"error_logs": get_error_logs(50)}


@router.post("/api/admin/error-logs")
def api_post_admin_error_logs(
    payload: AdminErrorLogActionRequest = Body(default=AdminErrorLogActionRequest()),
    admin_user: dict = Depends(require_admin),
):
    if payload.action == "clear":
        clear_error_logs()
    return {"success": True, "error_logs": get_error_logs(50)}