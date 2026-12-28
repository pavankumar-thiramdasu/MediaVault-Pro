# ==============================================================================
# MediaVault Pro v6.1 — Flask Application Factory, Security Middleware & Router
# ==============================================================================
# [DEV NOTE - Flask Architecture & Windows Compatibility]:
# 1. Application Factory (`create_app(test_config)`): Creates and configures the
#    Flask app, isolates per-app test configuration without mutating global
#    defaults across instances, registers modular Blueprints, and attaches
#    security middleware.
# 2. Cookie + CSRF Security: Uses strictly HttpOnly, SameSite=Lax, and conditional
#    Secure cookies ('mv_session') paired with per-session 'X-CSRF-Token'
#    validation. Never exposes session tokens in JSON responses, headers, or URLs.
# 3. OAuth Credential Protection: Never returns decrypted user OAuth tokens or
#    server OAuth client secrets to the browser; initiates OAuth via CSRF-protected
#    POST and requires an authenticated matching user session on callback.
# ==============================================================================

import os
import re
import ssl
import json
import secrets
import argparse
import threading
import webbrowser
import urllib.parse
from functools import wraps

from flask import (
    Flask,
    Blueprint,
    request,
    jsonify,
    make_response,
    redirect,
    send_from_directory,
    Response,
    g,
    current_app,
)
from werkzeug.middleware.proxy_fix import ProxyFix

import config
from config import (
    PORT as DEFAULT_PORT,
    DB_FILE,
    BACKUP_DIR,
    SESSION_COOKIE_NAME,
    MAX_BODY_BYTES,
    validate_password_strength,
    hash_password_argon2id,
)
from db import (
    init_sqlite_db,
    is_first_run_setup_required,
    create_first_admin_user,
    authenticate_user,
    get_user_by_session,
    verify_csrf_token,
    revoke_session,
    revoke_all_user_sessions,
    list_all_users_for_admin,
    list_shared_users,
    get_all_items,
    save_item,
    save_items_batch,
    update_items_sharing,
    delete_item,
    get_user_settings,
    get_user_settings_public,
    update_user_settings,
    delete_user_setting,
    get_server_oauth_config,
    get_server_oauth_config_public,
    update_server_oauth_config,
    rotate_all_encrypted_db_secrets,
    search_local_catalog,
    get_catalog_stats,
    create_rolling_backup,
    list_verified_backups,
    get_backup_bytes_for_download,
    restore_backup_file,
    get_security_logs,
    log_security_event,
    log_error,
    get_error_logs,
    clear_error_logs,
    redact_secrets,
    add_user_notification,
    get_user_notifications,
    delete_user_notification,
    clear_user_notifications,
    mark_reminder_action,
    get_activity_history,
    list_undo_snapshots,
    restore_undo_snapshot,
    atomic_bulk_update,
    reset_field_to_catalog_default,
    preview_import_batch,
    apply_import_batch,
    run_library_consistency_check,
    DB_LOCK,
    get_db_connection,
)
from network import (
    CERT_FILE,
    KEY_FILE,
    detect_lan_ip,
    detect_tailscale_ip,
    detect_tailscale_dns,
    is_tailscale_serve_active,
    start_tailscale_serve,
    stop_tailscale_serve,
    ensure_windows_firewall_rule,
    ensure_ssl_certificate,
    DualProtocolWSGIServer,
)
from oauth_sync import (
    build_oauth_authorize_url,
    handle_oauth_callback,
    pull_from_anilist,
    push_to_anilist,
    pull_from_mal,
    push_to_mal,
    pull_from_simkl,
    push_to_simkl,
    pull_from_trakt,
    push_to_trakt,
    search_metadata,
    prefetch_central_catalog,
    get_release_calendar_and_alerts,
)

PORT = DEFAULT_PORT
LAN_MODE = False
HTTPS_ENABLED = False

# Snapshot baseline configuration at import time so create_app(test_config)
# never permanently mutates global config state across app instances.
_CONFIG_KEYS = (
    "DB_FILE",
    "BACKUP_DIR",
    "LOG_DIR",
    "KEY_STORAGE_FILE",
    "SESSION_IDLE_SECONDS",
    "SESSION_ABSOLUTE_SECONDS",
    "SESSION_IDLE_DAYS",
    "SESSION_ABSOLUTE_DAYS",
    "TRUSTED_PROXY_COUNT",
    "TRUSTED_PROXY_IPS",
    "CANONICAL_BASE_URL",
    "ALLOWED_HOSTS",
)
_BASELINE_CONFIG = {k: getattr(config, k) for k in _CONFIG_KEYS if hasattr(config, k)}


def _apply_config_mapping(cfg_map: dict):
    for k, v in cfg_map.items():
        setattr(config, k, v)


def restore_baseline_config():
    """Restores module-level config attributes to their initial baseline values."""
    _apply_config_mapping(_BASELINE_CONFIG)


# Vector App Icon SVG (MediaVault Emblem)
APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">
  <defs>
    <linearGradient id="grad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#4f46e5" />
      <stop offset="100%" stop-color="#9333ea" />
    </linearGradient>
  </defs>
  <rect width="128" height="128" rx="28" fill="url(#grad)" />
  <path d="M34 38h60a6 6 0 0 1 6 6v40a6 6 0 0 1-6 6H34a6 6 0 0 1-6-6V44a6 6 0 0 1 6-6z" fill="#0f172a" opacity="0.85" />
  <path d="M42 50h44M42 62h32M42 74h20" stroke="#f8fafc" stroke-width="6" stroke-linecap="round" />
</svg>"""

PWA_MANIFEST_JSON = """{
  "name": "MediaVault Pro",
  "short_name": "MediaVault",
  "start_url": "/index.html",
  "display": "standalone",
  "background_color": "#0f172a",
  "theme_color": "#4f46e5",
  "icons": [
    {
      "src": "/icon.svg",
      "sizes": "128x128",
      "type": "image/svg+xml"
    }
  ]
}"""


# ==============================================================================
# REQUEST HELPERS, TRUSTED PROXY & HOST VALIDATION, SECURITY DECORATORS
# ==============================================================================
_HOST_RE = re.compile(r"^[a-zA-Z0-9.\-_:\[\]]+$")


def get_active_session_token() -> str:
    """
    Reads the session token strictly from the HttpOnly 'mv_session' cookie.
    Never accepts session tokens from headers or URL query parameters.
    """
    return request.cookies.get(SESSION_COOKIE_NAME, "").strip()


def get_current_user():
    if hasattr(g, "current_user"):
        return g.current_user
    tok = get_active_session_token()
    g.current_user = get_user_by_session(tok) if tok else None
    g.session_token = tok
    return g.current_user


def _is_trusted_proxy_request() -> bool:
    """
    Returns True only when reverse-proxy support is explicitly enabled via
    TRUSTED_PROXY_COUNT > 0 and the immediate peer IP is in TRUSTED_PROXY_IPS.
    """
    proxy_cnt = int(getattr(config, "TRUSTED_PROXY_COUNT", 0) or 0)
    if proxy_cnt <= 0:
        return False
    remote_peer = str(request.environ.get("REMOTE_ADDR") or request.remote_addr or "").strip()
    trusted_ips = getattr(config, "TRUSTED_PROXY_IPS", ("127.0.0.1", "::1"))
    return remote_peer in trusted_ips or "*" in trusted_ips


def is_https_request() -> bool:
    """
    Determines whether the current request arrived over HTTPS.
    Only trusts X-Forwarded-Proto when received from an explicitly configured
    trusted proxy.
    """
    if request.is_secure or HTTPS_ENABLED:
        return True
    if _is_trusted_proxy_request():
        forwarded_proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
        if forwarded_proto == "https":
            return True
    return False


def _extract_hostname(host_header: str) -> str:
    h = str(host_header or "").strip().lower()
    if not h or not _HOST_RE.match(h):
        return ""
    if h.startswith("["):
        end_bracket = h.find("]")
        if end_bracket == -1:
            return ""
        return h[: end_bracket + 1]
    return h.split(":", 1)[0]


def is_allowed_host_header(host_header: str) -> bool:
    """
    Validates a Host header against config.ALLOWED_HOSTS, CANONICAL_BASE_URL,
    and (when LAN_MODE is active) local LAN/Tailscale addresses.
    """
    raw_host = str(host_header or "").strip()
    if not raw_host or not _HOST_RE.match(raw_host):
        return False
    hostname = _extract_hostname(raw_host)
    if not hostname:
        return False

    allowed = set(
        h.lower() for h in getattr(config, "ALLOWED_HOSTS", ("localhost", "127.0.0.1", "[::1]"))
    )
    allowed.update({"localhost", "127.0.0.1", "[::1]", "::1"})

    canonical = str(getattr(config, "CANONICAL_BASE_URL", "") or "").strip()
    if canonical:
        parsed_c = urllib.parse.urlparse(canonical)
        if parsed_c.netloc:
            allowed.add(parsed_c.netloc.lower())
            allowed.add(_extract_hostname(parsed_c.netloc))

    if LAN_MODE:
        for dynamic_host in (detect_lan_ip(), detect_tailscale_ip(), detect_tailscale_dns()):
            if dynamic_host:
                allowed.add(str(dynamic_host).strip().lower())

    return raw_host.lower() in allowed or hostname in allowed


def get_request_base_url() -> str:
    """
    Returns the validated canonical base URL for OAuth redirects.
    Uses CANONICAL_BASE_URL when configured; otherwise validates the incoming
    Host header against the strict host allowlist. Raises ValueError if the
    Host header is untrusted.
    """
    canonical = str(getattr(config, "CANONICAL_BASE_URL", "") or "").strip().rstrip("/")
    if canonical:
        parsed = urllib.parse.urlparse(canonical)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"

    host = (request.headers.get("Host") or "").strip()
    if not host:
        return f"http://localhost:{PORT}"

    if not is_allowed_host_header(host):
        raise ValueError(
            f"Untrusted Host header '{host}'. Add it to MEDIAVAULT_ALLOWED_HOSTS or set MEDIAVAULT_CANONICAL_BASE_URL."
        )

    hostname = _extract_hostname(host)
    scheme = "https" if (is_https_request() and hostname not in ("localhost", "127.0.0.1", "[::1]")) else "http"
    return f"{scheme}://{host}"


def set_session_cookie(response, token: str):
    """Sets the authoritative HttpOnly, SameSite=Lax, and conditional Secure cookie."""
    host_hdr = (request.headers.get("Host") or "").strip()
    hostname = _extract_hostname(host_hdr)
    secure_flag = is_https_request() and hostname not in ("localhost", "127.0.0.1", "[::1]")
    max_age = int(getattr(config, "SESSION_ABSOLUTE_SECONDS", 604800))
    response.set_cookie(
        SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        secure=secure_flag,
        samesite="Lax",
        path="/",
    )
    return response


def clear_session_cookie(response):
    response.delete_cookie(SESSION_COOKIE_NAME, path="/", samesite="Lax")
    return response


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({"error": "Authentication required"}), 401
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        user = get_current_user()
        if not user:
            return jsonify({"error": "Authentication required"}), 401
        if user.get("role") != "admin":
            return jsonify({"error": "Admin privileges required."}), 403
        return f(*args, **kwargs)
    return decorated


def _render_oauth_popup_result_html(ok: bool, provider: str, err_msg: str = "") -> Response:
    if ok:
        html_out = f"""<!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"><title>Authentication Successful</title></head>
        <body style="background:#0f172a; color:#f8fafc; font-family:sans-serif; text-align:center; padding-top:50px;">
            <h2 style="color:#34d399;">✓ Connected {provider.upper()} Successfully!</h2>
            <p style="color:#94a3b8; font-size:13px;">Your personal token has been encrypted and saved to SQLite. Closing window...</p>
            <script>
                if (window.opener) {{
                    window.opener.postMessage({{ type: 'OAUTH_SUCCESS', provider: '{provider}' }}, window.location.origin);
                }}
                setTimeout(() => window.close(), 900);
            </script>
        </body>
        </html>"""
    else:
        safe_err = (
            redact_secrets(err_msg)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        html_out = f"""<!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"><title>Authentication Failed</title></head>
        <body style="background:#0f172a; color:#f8fafc; font-family:sans-serif; text-align:center; padding-top:50px;">
            <h2 style="color:#f87171;">Authentication Failed</h2>
            <p style="color:#cbd5e1; font-size:13px; max-width:480px; margin:12px auto;">{safe_err}</p>
            <script>setTimeout(() => window.close(), 4000);</script>
        </body>
        </html>"""
    return Response(html_out, status=200, mimetype="text/html")


# ==============================================================================
# BLUEPRINT 1: STATIC SHELL, PWA SERVICE WORKER & OAUTH CALLBACK LANDING
# ==============================================================================
core_bp = Blueprint("core", __name__)


@core_bp.route("/favicon.ico", methods=["GET"])
@core_bp.route("/icon.svg", methods=["GET"])
def serve_app_icon():
    resp = Response(APP_ICON_SVG, status=200, mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@core_bp.route("/manifest.json", methods=["GET"])
def serve_manifest():
    return Response(PWA_MANIFEST_JSON, status=200, mimetype="application/manifest+json")


@core_bp.route("/sw.js", methods=["GET"])
def serve_service_worker():
    sw_path = config.resolve_project_path("sw.js")
    if os.path.isfile(sw_path):
        with open(sw_path, "rb") as f:
            content = f.read()
        resp = Response(content, status=200, mimetype="application/javascript")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["Service-Worker-Allowed"] = "/"
        return resp
    return Response("// Service Worker not found", status=404, mimetype="application/javascript")


@core_bp.route("/", methods=["GET"])
@core_bp.route("/index.html", methods=["GET"])
def serve_index_or_mal_callback():
    # Handle OAuth redirect landing on /index.html?code=... (used by MyAnimeList)
    if "code" in request.args or ("error" in request.args and "state" in request.args):
        if "code" not in request.args:
            err = request.args.get("error", "cancelled")
            return redirect(f"/index.html?oauth_error={urllib.parse.quote(err)}")
        user = get_current_user()
        try:
            base_url = get_request_base_url()
        except ValueError as host_err:
            return _render_oauth_popup_result_html(False, "mal", str(host_err))
        ok, provider, err_msg = handle_oauth_callback(
            code=request.args.get("code", ""),
            state=request.args.get("state", ""),
            provider_hint=None,
            base_url=base_url,
            current_user_id=user["id"] if user else None,
        )
        return _render_oauth_popup_result_html(ok, provider, err_msg)

    index_path = config.resolve_project_path("index.html")
    if not os.path.isfile(index_path):
        return Response("index.html not found", status=404)
    with open(index_path, "rb") as f:
        content = f.read()
    return Response(content, status=200, mimetype="text/html")


@core_bp.route("/static/<path:filename>", methods=["GET"])
def serve_static_files(filename):
    safe_dir = config.resolve_project_path("static")
    target = os.path.abspath(os.path.join(safe_dir, filename))
    if not target.startswith(safe_dir) or not os.path.isfile(target):
        return Response("Static file not found", status=404)
    return send_from_directory(safe_dir, filename)


# ==============================================================================
# BLUEPRINT 2: AUTHENTICATION, FIRST-RUN SETUP, SESSIONS & PREFERENCES
# ==============================================================================
auth_bp = Blueprint("auth", __name__)


def _build_authenticated_status_payload(user):
    srv_cfg_public = get_server_oauth_config_public()
    payload = {
        "ok": True,
        "authenticated": True,
        "setup_required": False,
        "csrf_token": user.get("csrf_token", ""),
        "db": config.DB_FILE,
        "user": user,
        "settings": get_user_settings_public(user["id"]),
        "shared_users": list_shared_users(user["id"]),
        "catalog_stats": get_catalog_stats(),
        "notifications": get_user_notifications(user["id"], limit=50),
        "undo_snapshots": list_undo_snapshots(user["id"]),
        "oauth_providers_ready": {
            "mal": bool(srv_cfg_public.get("mal_client_id")),
            "anilist": bool(srv_cfg_public.get("anilist_client_id")),
            "simkl": bool(srv_cfg_public.get("simkl_client_id")),
            "trakt": bool(srv_cfg_public.get("trakt_client_id")),
        },
    }
    if user.get("role") == "admin":
        payload["server_oauth_config"] = srv_cfg_public
    return payload


@auth_bp.route("/api/status", methods=["GET"])
def api_status():
    setup_req = is_first_run_setup_required()
    user = get_current_user()
    if not user:
        return jsonify({
            "ok": True,
            "authenticated": False,
            "setup_required": setup_req,
            "db": config.DB_FILE,
        })
    return jsonify(_build_authenticated_status_payload(user))


@auth_bp.route("/api/auth/setup", methods=["POST"])
def api_first_run_setup():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username") or "").strip()
    password = str(data.get("password") or "")
    client_ip = request.remote_addr or "127.0.0.1"

    auth_res, err = create_first_admin_user(username, password, ip_addr=client_ip)
    if err or not auth_res:
        status_code = 403 if "already completed" in str(err) else 400
        return jsonify({"error": err or "Setup failed"}), status_code

    user_obj = auth_res["user"]
    user_obj["csrf_token"] = auth_res["csrf_token"]
    payload = _build_authenticated_status_payload(user_obj)
    payload["success"] = True
    resp = make_response(jsonify(payload), 200)
    return set_session_cookie(resp, auth_res["token"])


@auth_bp.route("/api/auth/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username") or "").strip()
    password = str(data.get("password") or "")
    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    client_ip = request.remote_addr or "127.0.0.1"
    ua = request.headers.get("User-Agent", "")
    auth_res, err = authenticate_user(username, password, ip_addr=client_ip, user_agent=ua)
    if err or not auth_res:
        status_code = 429 if "wait" in str(err).lower() else 401
        return jsonify({"error": err or "Authentication failed"}), status_code

    user_obj = auth_res["user"]
    user_obj["csrf_token"] = auth_res["csrf_token"]
    payload = _build_authenticated_status_payload(user_obj)
    payload["success"] = True
    resp = make_response(jsonify(payload), 200)
    return set_session_cookie(resp, auth_res["token"])


@auth_bp.route("/api/auth/logout", methods=["POST"])
def api_logout():
    tok = get_active_session_token()
    if tok:
        revoke_session(tok)
    resp = make_response(jsonify({"success": True}), 200)
    return clear_session_cookie(resp)


@auth_bp.route("/api/auth/logout-all", methods=["POST"])
@login_required
def api_logout_all_devices():
    user = get_current_user()
    revoke_all_user_sessions(user["id"])
    log_security_event(user["id"], user["username"], "LOGOUT_ALL_DEVICES", request.remote_addr or "127.0.0.1")
    resp = make_response(jsonify({"success": True, "message": "Signed out of all devices."}), 200)
    return clear_session_cookie(resp)


@auth_bp.route("/api/users", methods=["GET"])
@login_required
def api_get_users():
    user = get_current_user()
    resp = {
        "me": user,
        "shared_users": list_shared_users(user["id"]),
    }
    if user["role"] == "admin":
        resp["all_users"] = list_all_users_for_admin()
        resp["security"] = get_security_logs(35)
        resp["error_logs"] = get_error_logs(35)
        resp["verified_backups"] = list_verified_backups()
    return jsonify(resp)


@auth_bp.route("/api/users/preferences", methods=["POST"])
@login_required
def api_update_user_preferences():
    user = get_current_user()
    current_tok = get_active_session_token()
    data = request.get_json(silent=True) or {}
    client_ip = request.remote_addr or "127.0.0.1"
    password_changed = False

    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        if "share_list" in data:
            cur.execute(
                "UPDATE users SET share_list = ? WHERE id = ?",
                (1 if data["share_list"] else 0, user["id"]),
            )
        if data.get("new_username"):
            new_uname = str(data["new_username"]).strip()
            if len(new_uname) < 2 or len(new_uname) > 50:
                conn.close()
                return jsonify({"error": "Username must be between 2 and 50 characters."}), 400
            if new_uname.lower() != user["username"].lower():
                cur.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (new_uname,))
                if cur.fetchone():
                    conn.close()
                    return jsonify({"error": f"Username '{new_uname}' is already taken."}), 400
                cur.execute("UPDATE users SET username = ? WHERE id = ?", (new_uname, user["id"]))
                log_security_event(user["id"], new_uname, "USERNAME_CHANGED", client_ip, f"Renamed from {user['username']}")

        if data.get("new_password"):
            new_pw = str(data["new_password"])
            ok_pw, pw_err = validate_password_strength(new_pw)
            if not ok_pw:
                conn.close()
                return jsonify({"error": pw_err}), 400
            pw_hash = hash_password_argon2id(new_pw)
            cur.execute(
                "UPDATE users SET password_hash = ?, salt = '' WHERE id = ?",
                (pw_hash, user["id"]),
            )
            password_changed = True
            log_security_event(user["id"], user["username"], "PASSWORD_CHANGED", client_ip, "Argon2id hash updated; other sessions revoked")
        conn.commit()
        conn.close()

    if password_changed:
        revoke_all_user_sessions(user["id"], except_token=current_tok)

    fresh_user = get_user_by_session(current_tok, update_activity=False)
    return jsonify({"success": True, "user": fresh_user})


@auth_bp.route("/api/settings", methods=["POST"])
@login_required
def api_save_user_settings():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    update_user_settings(user["id"], data)
    return jsonify({"success": True, "settings": get_user_settings_public(user["id"])})


# ==============================================================================
# BLUEPRINT 3: VAULT ITEMS, SHARING, BULK EDIT, IMPORT, UNDO & NOTIFICATIONS
# ==============================================================================
vault_bp = Blueprint("vault", __name__)


@vault_bp.route("/api/items", methods=["GET", "POST"])
@login_required
def api_items():
    user = get_current_user()
    if request.method == "GET":
        owner_id = request.args.get("owner_id", user["id"])
        include_arch = request.args.get("include_archived", "true").lower() == "true"
        include_trash = request.args.get("include_trashed", "false").lower() == "true"
        if owner_id != user["id"]:
            shared = list_shared_users(user["id"])
            if not any(u["id"] == owner_id for u in shared):
                return jsonify({"error": "This user has not shared their vault."}), 403
            return jsonify(get_all_items(owner_id, shared_only=True, include_archived=False, include_trashed=False))
        return jsonify(get_all_items(user["id"], shared_only=False, include_archived=include_arch, include_trashed=include_trash))

    data = request.get_json(silent=True)
    if data is None:
        return jsonify({"error": "Invalid JSON body"}), 400
    if isinstance(data, list):
        save_items_batch(user["id"], data, source="manual", snapshot_label="Batch Item Save")
        return jsonify({"success": True, "count": len(data)})
    elif isinstance(data, dict):
        save_item(user["id"], data, source="manual")
        return jsonify({"success": True, "count": 1})
    return jsonify({"error": "Invalid item payload"}), 400


@vault_bp.route("/api/items/<path:item_id>", methods=["DELETE"])
@login_required
def api_delete_item(item_id):
    user = get_current_user()
    is_perm = request.args.get("permanent", "false").lower() == "true"
    snap_id = delete_item(user["id"], item_id, permanent=is_perm)
    return jsonify({"success": True, "snapshot_id": snap_id})


@vault_bp.route("/api/items/share", methods=["POST"])
@login_required
def api_share_items():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    update_items_sharing(
        user["id"],
        data.get("mode", "single"),
        status_filter=data.get("status"),
        item_id=data.get("item_id"),
        is_shared=bool(data.get("is_shared", False)),
    )
    return jsonify({"success": True})


@vault_bp.route("/api/items/clone", methods=["POST"])
@login_required
def api_clone_items():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    items_to_clone = data.get("items", [])
    if not isinstance(items_to_clone, list) or not items_to_clone:
        return jsonify({"error": "No items provided to copy"}), 400
    for it in items_to_clone:
        if isinstance(it, dict):
            cloned = dict(it)
            cloned["is_shared"] = False
            cloned["is_trashed"] = False
            save_item(user["id"], cloned, source="manual")
    return jsonify({"success": True, "count": len(items_to_clone)})


@vault_bp.route("/api/items/bulk", methods=["POST"])
@login_required
def api_bulk_items():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    ids_list = data.get("item_ids", [])
    upd_dict = data.get("updates", {})
    updated_cnt, snap_id = atomic_bulk_update(user["id"], ids_list, upd_dict)
    return jsonify({"success": True, "updated_count": updated_cnt, "snapshot_id": snap_id})


@vault_bp.route("/api/items/import-preview", methods=["POST"])
@login_required
def api_import_preview():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    items_incoming = data.get("items", [])
    preview_res = preview_import_batch(user["id"], items_incoming)
    return jsonify({"success": True, **preview_res})


@vault_bp.route("/api/items/import-apply", methods=["POST"])
@login_required
def api_import_apply():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    items_incoming = data.get("items", [])
    c_mode = data.get("conflict_mode", "preserve_local")
    apply_res = apply_import_batch(user["id"], items_incoming, conflict_mode=c_mode)
    return jsonify({"success": True, **apply_res})


@vault_bp.route("/api/items/restore-field", methods=["POST"])
@login_required
def api_restore_field():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    ok, msg = reset_field_to_catalog_default(user["id"], data.get("item_id"), data.get("field"))
    return jsonify({"success": ok, "message": msg})


@vault_bp.route("/api/vault/consistency", methods=["POST"])
@vault_bp.route("/api/items/deduplicate", methods=["POST"])
@login_required
def api_vault_consistency():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    auto_fix = bool(data.get("auto_repair", True))
    report = run_library_consistency_check(user["id"], auto_repair=auto_fix)
    return jsonify({"success": True, "merged": report.get("total_repairs", 0), **report})


@vault_bp.route("/api/notifications", methods=["GET", "POST"])
@login_required
def api_notifications():
    user = get_current_user()
    if request.method == "GET":
        return jsonify({"notifications": get_user_notifications(user["id"], limit=50)})
    data = request.get_json(silent=True) or {}
    action = data.get("action", "add")
    if action == "add":
        add_user_notification(
            user["id"],
            title=data.get("title", "App Notification"),
            message=data.get("message", ""),
            badge=data.get("badge", "INFO"),
            thumbnail=data.get("thumbnail", ""),
        )
    elif action == "delete" and data.get("id"):
        delete_user_notification(user["id"], data["id"])
    elif action == "clear":
        clear_user_notifications(user["id"])
    return jsonify({
        "success": True,
        "notifications": get_user_notifications(user["id"], limit=50),
    })


@vault_bp.route("/api/calendar", methods=["GET"])
@login_required
def api_calendar():
    user = get_current_user()
    return jsonify(get_release_calendar_and_alerts(user["id"]))


@vault_bp.route("/api/reminders/action", methods=["POST"])
@login_required
def api_reminders_action():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    rem_key = str(data.get("reminder_key") or "").strip()
    action = str(data.get("action") or "checked").strip()
    if rem_key:
        mark_reminder_action(user["id"], rem_key, action=action)
    cal_data = get_release_calendar_and_alerts(user["id"])
    return jsonify({"success": True, **cal_data})


@vault_bp.route("/api/activity-history", methods=["GET"])
@login_required
def api_activity_history():
    user = get_current_user()
    return jsonify({"history": get_activity_history(user["id"], limit=50)})


@vault_bp.route("/api/undo", methods=["GET"])
@login_required
def api_list_undo():
    user = get_current_user()
    return jsonify({"snapshots": list_undo_snapshots(user["id"])})


@vault_bp.route("/api/undo/restore", methods=["POST"])
@login_required
def api_restore_undo():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    ok, msg = restore_undo_snapshot(user["id"], snapshot_id=data.get("snapshot_id"))
    return jsonify({"success": ok, "message": msg, "snapshots": list_undo_snapshots(user["id"])})


# ==============================================================================
# BLUEPRINT 4: OAUTH 2.0 HANDSHAKES, PROVIDER SYNC & CENTRAL CATALOG
# ==============================================================================
sync_bp = Blueprint("sync", __name__)


@sync_bp.route("/api/oauth/start", methods=["POST"])
@sync_bp.route("/api/mal/oauth-start", methods=["POST"])
@login_required
def api_oauth_start():
    """
    Authenticated, CSRF-protected POST endpoint to initiate an OAuth 2.0 flow.
    Validates the canonical base URL / Host allowlist before constructing the
    redirect URI.
    """
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    provider = str(data.get("provider") or request.args.get("provider") or "mal").lower().strip()
    try:
        base_url = get_request_base_url()
    except ValueError as host_err:
        return jsonify({"success": False, "error": str(host_err)}), 400

    auth_url, err = build_oauth_authorize_url(user["id"], provider, base_url)
    if err or not auth_url:
        return jsonify({"success": False, "error": err or "OAuth configuration missing"}), 400
    return jsonify({"success": True, "provider": provider, "auth_url": auth_url})


@sync_bp.route("/api/oauth/callback/<provider>", methods=["GET"])
def api_oauth_callback(provider):
    if "code" not in request.args:
        err = request.args.get("error", "cancelled")
        return redirect(f"/index.html?oauth_error={urllib.parse.quote(err)}")

    user = get_current_user()
    try:
        base_url = get_request_base_url()
    except ValueError as host_err:
        return _render_oauth_popup_result_html(False, provider.lower().strip(), str(host_err))

    ok, prov, err_msg = handle_oauth_callback(
        code=request.args.get("code", ""),
        state=request.args.get("state", ""),
        provider_hint=provider.lower().strip(),
        base_url=base_url,
        current_user_id=user["id"] if user else None,
    )
    return _render_oauth_popup_result_html(ok, prov, err_msg)


@sync_bp.route("/api/oauth/disconnect", methods=["POST"])
@login_required
def api_oauth_disconnect():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    provider = str(data.get("provider") or "").lower()
    if provider in ("mal", "anilist", "simkl", "trakt"):
        delete_user_setting(user["id"], f"{provider}_access_token")
        delete_user_setting(user["id"], f"{provider}_refresh_token")
    return jsonify({"success": True, "settings": get_user_settings_public(user["id"])})


@sync_bp.route("/api/search", methods=["GET"])
@login_required
def api_search():
    user = get_current_user()
    q_str = request.args.get("q", "").strip()
    m_type = request.args.get("type", "movie").strip().lower()
    if not q_str:
        return jsonify(search_local_catalog("", m_type, limit=16, exclude_user_id=user["id"]))
    return jsonify(search_metadata(user["id"], q_str, m_type))


@sync_bp.route("/api/catalog", methods=["GET"])
@login_required
def api_catalog():
    user = get_current_user()
    q_str = request.args.get("q", "").strip()
    m_type = request.args.get("type", "all").strip().lower()
    return jsonify({
        "items": search_local_catalog(q_str, m_type, limit=36, exclude_user_id=user["id"]),
        "stats": get_catalog_stats(),
    })


@sync_bp.route("/api/catalog/prefetch", methods=["POST"])
@login_required
def api_catalog_prefetch():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    pages = int(data.get("pages") or 2)
    count = prefetch_central_catalog(pages=min(max(pages, 1), 3))
    add_user_notification(
        user["id"],
        "Catalog Prefetch Complete",
        f"Cached {count} titles (Anime, Manga, Novels & Superheroes) into central SQLite catalog.",
        badge="CATALOG",
    )
    return jsonify({"success": True, "cached": count, "stats": get_catalog_stats()})


@sync_bp.route("/api/<provider>/<direction>", methods=["POST"])
@login_required
def api_provider_sync(provider, direction):
    user = get_current_user()
    provider = provider.lower().strip()
    direction = direction.lower().strip()
    if provider not in ("anilist", "mal", "simkl", "trakt") or direction not in ("pull", "push"):
        return jsonify({"error": "Endpoint not found"}), 404

    data = request.get_json(silent=True) or {}
    is_dry = bool(data.get("dry_run", False))
    # Always retrieve the user's encrypted OAuth token on the backend (never from request body)
    tok = None

    try:
        if provider == "anilist":
            res = pull_from_anilist(user["id"], tok, dry_run=is_dry) if direction == "pull" else push_to_anilist(user["id"], data.get("items", []), tok, dry_run=is_dry)
        elif provider == "mal":
            res = pull_from_mal(user["id"], tok, dry_run=is_dry) if direction == "pull" else push_to_mal(user["id"], data.get("items", []), tok, dry_run=is_dry)
        elif provider == "simkl":
            res = pull_from_simkl(user["id"], tok, dry_run=is_dry) if direction == "pull" else push_to_simkl(user["id"], data.get("items", []), tok, dry_run=is_dry)
        else:
            res = pull_from_trakt(user["id"], tok, dry_run=is_dry) if direction == "pull" else push_to_trakt(user["id"], data.get("items", []), tok, dry_run=is_dry)
        return jsonify({"success": True, **res})
    except Exception as e:
        log_error("API_SYNC_ENDPOINT", f"Error on /api/{provider}/{direction}", str(e), user_id=user["id"])
        return jsonify({"error": redact_secrets(str(e))}), 400


# ==============================================================================
# BLUEPRINT 5: ADMIN CONTROLS, ENCRYPTED BACKUPS & NETWORK / TAILSCALE
# ==============================================================================
admin_bp = Blueprint("admin", __name__)


@admin_bp.route("/api/network-info", methods=["GET"])
@login_required
def api_network_info():
    lan_ip = detect_lan_ip() if LAN_MODE else None
    ts_ip = detect_tailscale_ip() if LAN_MODE else None
    ts_dns = detect_tailscale_dns()
    ts_serve_on = is_tailscale_serve_active(PORT)
    scheme = "https" if HTTPS_ENABLED else "http"
    return jsonify({
        "port": PORT,
        "lan_mode": LAN_MODE,
        "https_enabled": HTTPS_ENABLED,
        "scheme": scheme,
        "db_path": os.path.abspath(config.DB_FILE),
        "lan_ip": lan_ip,
        "lan_url": f"{scheme}://{lan_ip}:{PORT}" if (LAN_MODE and lan_ip) else None,
        "tailscale_ip": ts_ip,
        "tailscale_ip_url": f"{scheme}://{ts_ip}:{PORT}" if (LAN_MODE and ts_ip) else None,
        "tailscale_dns": ts_dns,
        "tailscale_serve_active": ts_serve_on,
        "tailscale_serve_url": f"https://{ts_dns}" if (ts_serve_on and ts_dns) else None,
    })


@admin_bp.route("/api/tailscale-serve", methods=["POST"])
@admin_required
def api_tailscale_serve():
    data = request.get_json(silent=True) or {}
    action = data.get("action", "start")
    ok, msg = stop_tailscale_serve() if action == "stop" else start_tailscale_serve(PORT)
    return jsonify({
        "success": ok,
        "message": msg,
        "tailscale_serve_active": is_tailscale_serve_active(PORT),
        "tailscale_dns": detect_tailscale_dns(),
        "port": PORT,
    }), (200 if ok else 400)


@admin_bp.route("/api/admin/users", methods=["POST"])
@admin_required
def api_admin_users():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    action = data.get("action")
    client_ip = request.remote_addr or "127.0.0.1"

    if action == "create":
        from datetime import datetime, timezone
        uname = str(data.get("username") or "").strip()
        pw = str(data.get("password") or "")
        role = "admin" if data.get("role") == "admin" else "user"
        if not uname or len(uname) < 2 or len(uname) > 50:
            return jsonify({"error": "Username must be between 2 and 50 characters."}), 400
        ok_pw, pw_err = validate_password_strength(pw)
        if not ok_pw:
            return jsonify({"error": pw_err}), 400

        with DB_LOCK:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (uname,))
            if cur.fetchone():
                conn.close()
                return jsonify({"error": f"Username '{uname}' already exists."}), 400
            new_uid = f"user-{secrets.token_hex(4)}"
            pw_hash = hash_password_argon2id(pw)
            cur.execute("""
                INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, locked_until, share_list, created_at)
                VALUES (?, ?, ?, '', ?, 0, 0, '', 0, ?)
            """, (new_uid, uname, pw_hash, role, datetime.now(timezone.utc).isoformat()))
            conn.commit()
            conn.close()
        log_security_event(user["id"], user["username"], "ADMIN_CREATED_USER", client_ip, f"Created {uname}")
        return jsonify({"success": True, "users": list_all_users_for_admin()})

    target_id = data.get("user_id")
    if not target_id:
        return jsonify({"error": "Missing user_id"}), 400

    if action == "toggle_lock":
        if target_id == user["id"]:
            return jsonify({"error": "You cannot lock your own admin account."}), 400
        lock_val = 1 if data.get("is_locked") else 0
        with DB_LOCK:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("UPDATE users SET is_locked = ?, failed_attempts = 0, locked_until = '' WHERE id = ?", (lock_val, target_id))
            if lock_val:
                cur.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
            conn.commit()
            conn.close()
        log_security_event(user["id"], user["username"], "ADMIN_TOGGLE_LOCK", client_ip, f"Target {target_id} lock={lock_val}")
        return jsonify({"success": True, "users": list_all_users_for_admin()})

    if action == "reset_password":
        new_pw = str(data.get("new_password") or "")
        ok_pw, pw_err = validate_password_strength(new_pw)
        if not ok_pw:
            return jsonify({"error": pw_err}), 400
        pw_hash = hash_password_argon2id(new_pw)
        with DB_LOCK:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute(
                "UPDATE users SET password_hash = ?, salt = '', is_locked = 0, failed_attempts = 0, locked_until = '' WHERE id = ?",
                (pw_hash, target_id),
            )
            cur.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
            conn.commit()
            conn.close()
        log_security_event(user["id"], user["username"], "ADMIN_RESET_PASSWORD", client_ip, f"Target {target_id} (all sessions revoked)")
        return jsonify({"success": True, "users": list_all_users_for_admin()})

    if action == "delete":
        if target_id == user["id"]:
            return jsonify({"error": "You cannot delete your own active admin account."}), 400
        with DB_LOCK:
            conn = get_db_connection()
            cur = conn.cursor()
            # With ON DELETE CASCADE enforced, deleting from users cascades to child tables,
            # while explicit deletes remain safe for defense in depth.
            cur.execute("DELETE FROM users WHERE id = ?", (target_id,))
            conn.commit()
            conn.close()
        log_security_event(user["id"], user["username"], "ADMIN_DELETED_USER", client_ip, f"Deleted {target_id}")
        return jsonify({"success": True, "users": list_all_users_for_admin()})

    return jsonify({"error": "Unknown admin action"}), 400


@admin_bp.route("/api/admin/oauth-config", methods=["POST"])
@admin_required
def api_admin_oauth_config():
    data = request.get_json(silent=True) or {}
    update_server_oauth_config(data)
    srv_cfg_public = get_server_oauth_config_public()
    return jsonify({
        "success": True,
        "server_oauth_config": srv_cfg_public,
        "oauth_providers_ready": {
            "mal": bool(srv_cfg_public.get("mal_client_id")),
            "anilist": bool(srv_cfg_public.get("anilist_client_id")),
            "simkl": bool(srv_cfg_public.get("simkl_client_id")),
            "trakt": bool(srv_cfg_public.get("trakt_client_id")),
        },
    })


@admin_bp.route("/api/admin/rotate-keys", methods=["POST"])
@admin_required
def api_admin_rotate_keys():
    user = get_current_user()
    try:
        rotated = rotate_all_encrypted_db_secrets(include_backups=True)
        log_security_event(
            user["id"],
            user["username"],
            "ADMIN_KEY_ROTATION",
            request.remote_addr or "127.0.0.1",
            f"Rotated {rotated} secret/backup items",
        )
        return jsonify({"success": True, "rotated_count": rotated})
    except Exception as e:
        return jsonify({"error": redact_secrets(str(e))}), 400


@admin_bp.route("/api/admin/backup", methods=["POST"])
@admin_required
def api_admin_backup():
    user = get_current_user()
    bpath = create_rolling_backup(max_backups=10, label="manual", encrypt=True)
    log_security_event(user["id"], user["username"], "ADMIN_DB_SNAPSHOT", request.remote_addr or "127.0.0.1", str(bpath))
    return jsonify({"success": bool(bpath), "backup_path": bpath})


@admin_bp.route("/api/admin/download-backup", methods=["GET"])
@admin_required
def api_admin_download_backup():
    fname = request.args.get("file", "")
    decrypt_flag = request.args.get("decrypt", "false").lower() == "true"
    confirm_plain = request.args.get("confirm_plaintext", "false").lower() == "true"
    if decrypt_flag and not confirm_plain:
        return jsonify({
            "error": "Downloading a decrypted SQLite backup requires explicit confirmation (confirm_plaintext=true)."
        }), 400
    try:
        bdata, dl_name = get_backup_bytes_for_download(fname, decrypt_for_download=decrypt_flag)
    except Exception as e:
        return jsonify({"error": redact_secrets(str(e))}), 400
    if bdata is None:
        return Response("Backup file not found", status=404)
    mime = "application/x-sqlite3" if dl_name.endswith(".db") else "application/octet-stream"
    resp = Response(bdata, status=200, mimetype=mime)
    resp.headers["Content-Disposition"] = f'attachment; filename="{dl_name}"'
    resp.headers["Content-Length"] = str(len(bdata))
    return resp


@admin_bp.route("/api/admin/restore-backup", methods=["POST"])
@admin_required
def api_admin_restore_backup():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    fname = data.get("filename")
    ok, msg = restore_backup_file(fname)
    log_security_event(user["id"], user["username"], "ADMIN_RESTORE_BACKUP", request.remote_addr or "127.0.0.1", f"Restored {fname}")
    return jsonify({"success": ok, "message": msg})


@admin_bp.route("/api/admin/security-logs", methods=["GET"])
@admin_required
def api_admin_security_logs():
    return jsonify(get_security_logs(50))


@admin_bp.route("/api/admin/error-logs", methods=["GET", "POST"])
@admin_required
def api_admin_error_logs():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        if data.get("action") == "clear":
            clear_error_logs()
        return jsonify({"success": True, "error_logs": get_error_logs(50)})
    return jsonify({"error_logs": get_error_logs(50)})


# ==============================================================================
# FLASK APPLICATION FACTORY & SECURITY MIDDLEWARE
# ==============================================================================
def create_app(test_config: dict = None) -> Flask:
    """
    Creates a configured Flask application instance.
    Always resets config to _BASELINE_CONFIG before applying test_config so
    test configurations never leak into subsequent application instances, and
    binds each app's runtime config per request.
    """
    restore_baseline_config()

    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = MAX_BODY_BYTES

    runtime_cfg = dict(_BASELINE_CONFIG)
    if test_config:
        app.config.update(test_config)
        for path_key in ("DB_FILE", "BACKUP_DIR", "LOG_DIR", "KEY_STORAGE_FILE"):
            if path_key in test_config:
                runtime_cfg[path_key] = config.resolve_project_path(test_config[path_key])
        for val_key in (
            "SESSION_IDLE_SECONDS",
            "SESSION_ABSOLUTE_SECONDS",
            "SESSION_IDLE_DAYS",
            "SESSION_ABSOLUTE_DAYS",
            "TRUSTED_PROXY_COUNT",
            "TRUSTED_PROXY_IPS",
            "CANONICAL_BASE_URL",
            "ALLOWED_HOSTS",
        ):
            if val_key in test_config:
                runtime_cfg[val_key] = test_config[val_key]

    app.config["MV_RUNTIME_CONFIG"] = runtime_cfg
    _apply_config_mapping(runtime_cfg)

    proxy_cnt = int(runtime_cfg.get("TRUSTED_PROXY_COUNT") or 0)
    if proxy_cnt > 0:
        app.wsgi_app = ProxyFix(
            app.wsgi_app, x_for=proxy_cnt, x_proto=proxy_cnt, x_host=proxy_cnt, x_port=proxy_cnt
        )

    init_sqlite_db()

    @app.before_request
    def bind_app_runtime_config_and_enforce_csrf():
        # Ensure this app instance's isolated config is active for the request
        _apply_config_mapping(current_app.config.get("MV_RUNTIME_CONFIG", _BASELINE_CONFIG))

        path = request.path
        if not path.startswith("/api/"):
            return None

        # Only the OAuth provider GET callback is navigated to directly by external redirect
        if path.startswith("/api/oauth/callback/"):
            return None

        # 1. Require custom anti-CSRF header on all JSON/API calls
        if request.headers.get("X-Requested-With") != "MediaVault":
            return jsonify({"error": "Forbidden: Missing X-Requested-With header"}), 403

        # 2. On state-changing requests, verify Origin (if present) and CSRF token
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            origin = request.headers.get("Origin")
            host = request.headers.get("Host")
            if origin and host:
                parsed_origin = urllib.parse.urlparse(origin)
                if parsed_origin.netloc and parsed_origin.netloc != host:
                    return jsonify({"error": "Forbidden: Cross-Origin request rejected"}), 403

            # Public initial endpoints before a session exists
            if path in ("/api/auth/login", "/api/auth/setup"):
                return None

            tok = get_active_session_token()
            if not tok:
                return jsonify({"error": "Authentication required"}), 401

            # Verify per-session CSRF token
            csrf_hdr = request.headers.get("X-CSRF-Token", "").strip()
            if not verify_csrf_token(tok, csrf_hdr):
                return jsonify({"error": "Forbidden: Invalid or missing CSRF token"}), 403

        return None

    @app.after_request
    def apply_security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"

        img_src = "'self' data: https: blob:" if is_https_request() else "'self' data: https: http: blob:"
        csp = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; "
            "font-src 'self' data:; "
            f"img-src {img_src}; "
            "connect-src 'self' https://graphql.anilist.co https://api.myanimelist.net https://api.simkl.com https://api.trakt.tv https://itunes.apple.com https://api.tvmaze.com; "
            "frame-ancestors 'self';"
        )
        response.headers["Content-Security-Policy"] = csp
        if is_https_request():
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    app.restore_global_config = restore_baseline_config

    app.register_blueprint(core_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(vault_bp)
    app.register_blueprint(sync_bp)
    app.register_blueprint(admin_bp)
    return app


def background_catalog_sync_loop():
    """Background daemon that refreshes the local AniList catalog cache every 24 hours."""
    while True:
        try:
            prefetch_central_catalog(pages=2)
        except Exception as e:
            log_error("BG_CATALOG_SYNC", "Scheduled 24h catalog prefetch error", str(e))
        threading.Event().wait(86400)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MediaVault Pro v6.1 - Flask, Argon2id, Cookie/CSRF & Multi-User Server")
    parser.add_argument("--lan", action="store_true", help="Enable HTTPS serving over Wi-Fi & Tailscale IP")
    parser.add_argument("--tailscale", action="store_true", help="Automatically start 'tailscale serve --bg <port>'")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Port to serve on (default: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open index.html")
    args = parser.parse_args()

    PORT = args.port
    LAN_MODE = bool(args.lan)
    os.makedirs(config.resolve_project_path("static"), exist_ok=True)
    os.makedirs(config.LOG_DIR, exist_ok=True)
    os.makedirs(config.BACKUP_DIR, exist_ok=True)

    flask_app = create_app()

    lan_ip = detect_lan_ip()
    ts_ip = detect_tailscale_ip()
    ts_dns = detect_tailscale_dns()

    ssl_ctx = None
    if LAN_MODE:
        ensure_windows_firewall_rule(PORT)
        if ensure_ssl_certificate(lan_ip, ts_ip, ts_dns):
            try:
                ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                ssl_ctx.load_cert_chain(certfile=CERT_FILE, keyfile=KEY_FILE)
                HTTPS_ENABLED = True
            except Exception as e:
                log_error("SSL_INIT", "Could not load SSL certificate", str(e))

    if args.tailscale:
        ok, ts_msg = start_tailscale_serve(PORT)
        print(f"[Tailscale Serve] {ts_msg}")

    bind_host = "0.0.0.0" if LAN_MODE else "127.0.0.1"
    local_url = f"http://localhost:{PORT}/index.html"

    print("=" * 76)
    print("  MediaVault Pro v6.1 — Flask, Argon2id, Cookie/CSRF & Encrypted SQLite")
    print("=" * 76)
    print(f"  Local SQLite DB        : {os.path.abspath(config.DB_FILE)}")
    print(f"  Encrypted Backups Dir  : {os.path.abspath(config.BACKUP_DIR)}")
    print("  Redacted Error Logs    : ./logs/mediavault_errors.log (and Admin UI)")
    print(f"  Laptop Browser URL     : {local_url}")
    print("=" * 76)

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(local_url)).start()

    server = DualProtocolWSGIServer((bind_host, PORT), flask_app, ssl_context=ssl_ctx)

    # Start background prefetch daemon thread 5 seconds after server boot
    threading.Timer(5.0, lambda: threading.Thread(target=background_catalog_sync_loop, daemon=True).start()).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()