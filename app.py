# ==============================================================================
# MediaVault Pro v5.3 — HTTP/HTTPS API Router & Multi-User Application Server
# ==============================================================================
# [DEV NOTE - API Router Architecture]:
# Handles all backend routing, JSON parsing, anti-CSRF validation, and session
# resolution. In v5.3, new endpoints support Dry-Run Previews, Import Conflict
# Resolution, Atomic Bulk Edits, Library Consistency Repairs, and Backup Restore.
# ==============================================================================

import os
import ssl
import json
import argparse
import threading
import webbrowser
import urllib.parse
from http.server import BaseHTTPRequestHandler

from db import (
    DB_FILE,
    BACKUP_DIR,
    init_sqlite_db,
    hash_password,
    authenticate_user,
    get_user_by_session,
    revoke_session,
    invalidate_session_cache,
    list_all_users_for_admin,
    list_shared_users,
    get_all_items,
    save_item,
    save_items_batch,
    update_items_sharing,
    delete_item,
    get_user_settings,
    update_user_settings,
    delete_user_setting,
    get_server_oauth_config,
    update_server_oauth_config,
    search_local_catalog,
    get_catalog_stats,
    create_rolling_backup,
    list_verified_backups,
    restore_backup_file,
    verify_sqlite_file,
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
    create_undo_snapshot,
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
    DualProtocolHTTPServer,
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

PORT = 8080
LAN_MODE = False
HTTPS_ENABLED = False
MAX_BODY_BYTES = 25 * 1024 * 1024  # 25 MB cap for POST payloads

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


class MediaVaultHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        safe_line = redact_secrets(format % args)
        print(f"[MediaVault] {self.address_string()} - {safe_line}")

    def is_authorized_api_call(self):
        return self.headers.get("X-Requested-With") == "MediaVault"

    def get_current_user(self):
        token = self.headers.get("X-Session-Token", "").strip()
        return get_user_by_session(token)

    def get_request_base_url(self):
        host = self.headers.get("Host") or f"localhost:{PORT}"
        proto_header = self.headers.get("X-Forwarded-Proto")
        scheme = "https" if (proto_header == "https" or (HTTPS_ENABLED and not host.startswith("localhost"))) else "http"
        return f"{scheme}://{host}"

    def send_json(self, data, status=200):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    # ==========================================================================
    # HTTP GET ROUTES (Read Data, Backups, OAuth Redirects & Static Assets)
    # ==========================================================================
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)

        # 1. Custom App Icon / Favicon / PWA Manifest Endpoints
        if parsed.path in ["/favicon.ico", "/icon.svg"]:
            self.send_response(200)
            self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self.wfile.write(APP_ICON_SVG.encode("utf-8"))
            return

        if parsed.path == "/manifest.json":
            self.send_response(200)
            self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.end_headers()
            self.wfile.write(PWA_MANIFEST_JSON.encode("utf-8"))
            return

        # 2. Download Backup File Endpoint (/api/admin/download-backup?file=...)
        if parsed.path == "/api/admin/download-backup":
            token = self.headers.get("X-Session-Token", "").strip()
            user = get_user_by_session(token)
            if not user or user["role"] != "admin":
                self.send_error(403, "Admin privileges required")
                return
            fname = query.get("file", [""])[0]
            safe_name = os.path.basename(fname)
            fpath = os.path.join(BACKUP_DIR, safe_name)
            if not safe_name.startswith("mediavault_") or not os.path.isfile(fpath):
                self.send_error(404, "Backup file not found")
                return
            with open(fpath, "rb") as bf:
                bdata = bf.read()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-sqlite3")
            self.send_header("Content-Disposition", f'attachment; filename="{safe_name}"')
            self.send_header("Content-Length", str(len(bdata)))
            self.end_headers()
            self.wfile.write(bdata)
            return

        # 3. Handle OAuth Redirect Callbacks
        if parsed.path.startswith("/api/oauth/callback/") or ("code" in query and parsed.path in ["/", "/index.html"]):
            if "code" not in query:
                err = query.get("error", ["cancelled"])[0]
                self.send_response(302)
                self.send_header("Location", f"/index.html?oauth_error={urllib.parse.quote(err)}")
                self.end_headers()
                return

            auth_code = query["code"][0]
            state = query.get("state", [""])[0]
            provider_hint = None
            if parsed.path.startswith("/api/oauth/callback/"):
                provider_hint = parsed.path.split("/api/oauth/callback/")[1].strip("/")

            ok, provider, err_msg = handle_oauth_callback(
                code=auth_code,
                state=state,
                provider_hint=provider_hint,
                base_url=self.get_request_base_url(),
            )

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()

            if ok:
                html_out = f"""
                <html>
                <head><title>Authentication Successful</title></head>
                <body style="background:#0f172a; color:#f8fafc; font-family:sans-serif; text-align:center; padding-top:50px;">
                    <h2 style="color:#34d399;">✓ Connected {provider.upper()} Successfully!</h2>
                    <p style="color:#94a3b8; font-size:13px;">Your personal token has been saved to SQLite. Closing window...</p>
                    <script>
                        if (window.opener) {{
                            window.opener.postMessage({{ type: 'OAUTH_SUCCESS', provider: '{provider}' }}, '*');
                        }}
                        setTimeout(() => window.close(), 900);
                    </script>
                </body>
                </html>
                """
            else:
                safe_err_html = redact_secrets(err_msg)
                html_out = f"""
                <html>
                <head><title>Authentication Failed</title></head>
                <body style="background:#0f172a; color:#f8fafc; font-family:sans-serif; text-align:center; padding-top:50px;">
                    <h2 style="color:#f87171;">Authentication Failed</h2>
                    <p style="color:#cbd5e1; font-size:13px; max-width:480px; margin:12px auto;">{safe_err_html}</p>
                    <script>setTimeout(() => window.close(), 4000);</script>
                </body>
                </html>
                """
            self.wfile.write(html_out.encode("utf-8"))
            return

        # 4. Start 1-Click OAuth Flow
        if parsed.path in ["/api/oauth/start", "/api/mal/oauth-start"]:
            tok = query.get("session", [""])[0]
            user = get_user_by_session(tok)
            if not user:
                self.send_error(401, "Please log in to MediaVault first")
                return
            provider = query.get("provider", ["mal"])[0].lower()
            auth_url, err = build_oauth_authorize_url(user["id"], provider, self.get_request_base_url())
            if err or not auth_url:
                self.send_response(302)
                self.send_header("Location", f"/index.html?oauth_error={urllib.parse.quote(err or 'OAuth config missing')}")
                self.end_headers()
                return
            self.send_response(302)
            self.send_header("Location", auth_url)
            self.end_headers()
            return

        if parsed.path.startswith("/api/"):
            if not self.is_authorized_api_call():
                self.send_json({"error": "Forbidden: Missing X-Requested-With header"}, 403)
                return

        # 5. API Status & Active User Session Check
        if parsed.path == "/api/status":
            user = self.get_current_user()
            if not user:
                self.send_json({"ok": True, "authenticated": False, "db": DB_FILE})
                return
            srv_cfg = get_server_oauth_config()
            resp_payload = {
                "ok": True,
                "authenticated": True,
                "db": DB_FILE,
                "user": user,
                "settings": get_user_settings(user["id"]),
                "shared_users": list_shared_users(user["id"]),
                "catalog_stats": get_catalog_stats(),
                "notifications": get_user_notifications(user["id"], limit=50),
                "undo_snapshots": list_undo_snapshots(user["id"]),
                "oauth_providers_ready": {
                    "mal": bool(srv_cfg.get("mal_client_id")),
                    "anilist": bool(srv_cfg.get("anilist_client_id")),
                    "simkl": bool(srv_cfg.get("simkl_client_id")),
                    "trakt": bool(srv_cfg.get("trakt_client_id")),
                },
            }
            if user["role"] == "admin":
                resp_payload["server_oauth_config"] = srv_cfg
            self.send_json(resp_payload)
            return

        if parsed.path.startswith("/api/"):
            user = self.get_current_user()
            if not user:
                self.send_json({"error": "Authentication required"}, 401)
                return

            if parsed.path == "/api/network-info":
                lan_ip = detect_lan_ip() if LAN_MODE else None
                ts_ip = detect_tailscale_ip() if LAN_MODE else None
                ts_dns = detect_tailscale_dns()
                ts_serve_on = is_tailscale_serve_active(PORT)
                scheme = "https" if HTTPS_ENABLED else "http"
                self.send_json({
                    "port": PORT,
                    "lan_mode": LAN_MODE,
                    "https_enabled": HTTPS_ENABLED,
                    "scheme": scheme,
                    "db_path": os.path.abspath(DB_FILE),
                    "lan_ip": lan_ip,
                    "lan_url": f"{scheme}://{lan_ip}:{PORT}" if (LAN_MODE and lan_ip) else None,
                    "tailscale_ip": ts_ip,
                    "tailscale_ip_url": f"{scheme}://{ts_ip}:{PORT}" if (LAN_MODE and ts_ip) else None,
                    "tailscale_dns": ts_dns,
                    "tailscale_serve_active": ts_serve_on,
                    "tailscale_serve_url": f"https://{ts_dns}" if (ts_serve_on and ts_dns) else None,
                })
                return

            if parsed.path == "/api/items":
                owner_id = query.get("owner_id", [user["id"]])[0]
                include_arch = query.get("include_archived", ["true"])[0].lower() == "true"
                include_trash = query.get("include_trashed", ["false"])[0].lower() == "true"
                if owner_id != user["id"]:
                    shared = list_shared_users(user["id"])
                    if not any(u["id"] == owner_id for u in shared):
                        self.send_json({"error": "This user has not shared their vault."}, 403)
                        return
                    self.send_json(get_all_items(owner_id, shared_only=True, include_archived=include_arch, include_trashed=include_trash))
                    return
                self.send_json(get_all_items(user["id"], shared_only=False, include_archived=include_arch, include_trashed=include_trash))
                return

            if parsed.path == "/api/users":
                resp = {
                    "me": user,
                    "shared_users": list_shared_users(user["id"]),
                }
                if user["role"] == "admin":
                    resp["all_users"] = list_all_users_for_admin()
                    resp["security"] = get_security_logs(35)
                    resp["error_logs"] = get_error_logs(35)
                    resp["verified_backups"] = list_verified_backups()
                self.send_json(resp)
                return

            if parsed.path == "/api/search":
                q_str = query.get("q", [""])[0].strip()
                m_type = query.get("type", ["movie"])[0].strip().lower()
                if not q_str:
                    self.send_json(search_local_catalog("", m_type, limit=16, exclude_user_id=user["id"]))
                    return
                self.send_json(search_metadata(user["id"], q_str, m_type))
                return

            if parsed.path == "/api/catalog":
                q_str = query.get("q", [""])[0].strip()
                m_type = query.get("type", ["all"])[0].strip().lower()
                self.send_json({
                    "items": search_local_catalog(q_str, m_type, limit=36, exclude_user_id=user["id"]),
                    "stats": get_catalog_stats(),
                })
                return

            if parsed.path == "/api/calendar":
                self.send_json(get_release_calendar_and_alerts(user["id"]))
                return

            if parsed.path == "/api/notifications":
                self.send_json({
                    "notifications": get_user_notifications(user["id"], limit=50)
                })
                return

            if parsed.path == "/api/activity-history":
                self.send_json({"history": get_activity_history(user["id"], limit=50)})
                return

            if parsed.path == "/api/undo":
                self.send_json({"snapshots": list_undo_snapshots(user["id"])})
                return

            if parsed.path == "/api/admin/security-logs":
                if user["role"] != "admin":
                    self.send_json({"error": "Admin privileges required."}, 403)
                    return
                self.send_json(get_security_logs(50))
                return

            if parsed.path == "/api/admin/error-logs":
                if user["role"] != "admin":
                    self.send_json({"error": "Admin privileges required."}, 403)
                    return
                self.send_json({"error_logs": get_error_logs(50)})
                return

        # Serve static CSS & JS files from ./static/
        if parsed.path.startswith("/static/"):
            rel_path = parsed.path.lstrip("/")
            safe_path = os.path.normpath(rel_path)
            if not safe_path.startswith("static") or not os.path.isfile(safe_path):
                self.send_error(404, "Static file not found")
                return
            mime = "text/plain; charset=utf-8"
            if safe_path.endswith(".css"):
                mime = "text/css; charset=utf-8"
            elif safe_path.endswith(".js"):
                mime = "application/javascript; charset=utf-8"
            with open(safe_path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(content)
            return

        if parsed.path in ["/", "/index.html"]:
            try:
                with open("index.html", "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(content)
            except FileNotFoundError:
                self.send_error(404, "index.html not found in current folder")
            return

        self.send_error(404, "Not Found")

    # ==========================================================================
    # HTTP POST ROUTES (Mutations, Dry-Run Sync, Undo, Import & Admin Controls)
    # ==========================================================================
    def do_POST(self):
        if not self.is_authorized_api_call():
            self.send_json({"error": "Forbidden: Missing X-Requested-With header"}, 403)
            return

        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_BODY_BYTES:
            self.send_json({"error": "Payload too large"}, 413)
            return

        raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        try:
            data = json.loads(raw_body)
        except json.JSONDecodeError:
            self.send_json({"error": "Invalid JSON body"}, 400)
            return

        client_ip = self.client_address[0] if self.client_address else "127.0.0.1"

        # 1. Public Login
        if parsed.path == "/api/auth/login":
            username = str(data.get("username") or "").strip()
            password = str(data.get("password") or "")
            if not username or not password:
                self.send_json({"error": "Username and password are required."}, 400)
                return
            auth_res, err = authenticate_user(username, password, ip_addr=client_ip)
            if err:
                self.send_json({"error": err}, 401)
                return
            uid = auth_res["user"]["id"]
            srv_cfg = get_server_oauth_config()
            resp = {
                "success": True,
                "token": auth_res["token"],
                "user": auth_res["user"],
                "settings": get_user_settings(uid),
                "shared_users": list_shared_users(uid),
                "catalog_stats": get_catalog_stats(),
                "notifications": get_user_notifications(uid, limit=50),
                "undo_snapshots": list_undo_snapshots(uid),
                "oauth_providers_ready": {
                    "mal": bool(srv_cfg.get("mal_client_id")),
                    "anilist": bool(srv_cfg.get("anilist_client_id")),
                    "simkl": bool(srv_cfg.get("simkl_client_id")),
                    "trakt": bool(srv_cfg.get("trakt_client_id")),
                },
            }
            if auth_res["user"]["role"] == "admin":
                resp["server_oauth_config"] = srv_cfg
            self.send_json(resp)
            return

        # 2. Logout
        if parsed.path == "/api/auth/logout":
            tok = self.headers.get("X-Session-Token", "").strip()
            revoke_session(tok)
            self.send_json({"success": True})
            return

        user = self.get_current_user()
        if not user:
            self.send_json({"error": "Authentication required"}, 401)
            return

        # 3. User Preferences (Username renaming, password/PIN & sharing)
        if parsed.path == "/api/users/preferences":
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
                    if new_uname and new_uname.lower() != user["username"].lower():
                        cur.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (new_uname,))
                        if cur.fetchone():
                            conn.close()
                            self.send_json({"error": f"Username '{new_uname}' is already taken."}, 400)
                            return
                        cur.execute("UPDATE users SET username = ? WHERE id = ?", (new_uname, user["id"]))
                        log_security_event(user["id"], new_uname, "USERNAME_CHANGED", client_ip, f"Renamed from {user['username']}")
                if data.get("new_password"):
                    new_pw = str(data["new_password"])
                    if len(new_pw) < 3:
                        conn.close()
                        self.send_json({"error": "Password/PIN must be at least 3 characters."}, 400)
                        return
                    pw_hash, salt = hash_password(new_pw)
                    cur.execute(
                        "UPDATE users SET password_hash = ?, salt = ? WHERE id = ?",
                        (pw_hash, salt, user["id"]),
                    )
                    log_security_event(user["id"], user["username"], "PASSWORD_CHANGED", client_ip)
                conn.commit()
                conn.close()
            invalidate_session_cache(user_id=user["id"])
            fresh_user = get_user_by_session(self.headers.get("X-Session-Token", "").strip())
            self.send_json({"success": True, "user": fresh_user})
            return

        # 4. Per-User Perishable App Notifications
        if parsed.path == "/api/notifications":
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
            self.send_json({
                "success": True,
                "notifications": get_user_notifications(user["id"], limit=50),
            })
            return

        # 5. Season & Airing Reminder Actions
        if parsed.path == "/api/reminders/action":
            rem_key = str(data.get("reminder_key") or "").strip()
            action = str(data.get("action") or "checked").strip()
            if rem_key:
                mark_reminder_action(user["id"], rem_key, action=action)
            cal_data = get_release_calendar_and_alerts(user["id"])
            self.send_json({"success": True, **cal_data})
            return

        # 6. Import Preview & Conflict Resolution
        if parsed.path == "/api/items/import-preview":
            items_incoming = data.get("items", [])
            preview_res = preview_import_batch(user["id"], items_incoming)
            self.send_json({"success": True, **preview_res})
            return

        if parsed.path == "/api/items/import-apply":
            items_incoming = data.get("items", [])
            c_mode = data.get("conflict_mode", "preserve_local")
            apply_res = apply_import_batch(user["id"], items_incoming, conflict_mode=c_mode)
            self.send_json({"success": True, **apply_res})
            return

        # 7. Atomic Bulk Edit & Batch Undo
        if parsed.path == "/api/items/bulk":
            ids_list = data.get("item_ids", [])
            upd_dict = data.get("updates", {})
            updated_cnt, snap_id = atomic_bulk_update(user["id"], ids_list, upd_dict)
            self.send_json({"success": True, "updated_count": updated_cnt, "snapshot_id": snap_id})
            return

        if parsed.path == "/api/undo/restore":
            snap_id = data.get("snapshot_id")
            ok, msg = restore_undo_snapshot(user["id"], snapshot_id=snap_id)
            self.send_json({"success": ok, "message": msg, "snapshots": list_undo_snapshots(user["id"])})
            return

        # 8. Library Health & Consistency Repair
        if parsed.path == "/api/vault/consistency":
            auto_fix = bool(data.get("auto_repair", True))
            report = run_library_consistency_check(user["id"], auto_repair=auto_fix)
            self.send_json({"success": True, **report})
            return

        # 9. Field Provenance Restoration (Reset field to API default)
        if parsed.path == "/api/items/restore-field":
            iid = data.get("item_id")
            fname = data.get("field")
            ok, msg = reset_field_to_catalog_default(user["id"], iid, fname)
            self.send_json({"success": ok, "message": msg})
            return

        # 10. Admin Backup Restore Endpoint
        if parsed.path == "/api/admin/restore-backup":
            if user["role"] != "admin":
                self.send_json({"error": "Admin privileges required."}, 403)
                return
            fname = data.get("filename")
            ok, msg = restore_backup_file(fname)
            log_security_event(user["id"], user["username"], "ADMIN_RESTORE_BACKUP", client_ip, f"Restored {fname}")
            self.send_json({"success": ok, "message": msg})
            return

        # 11. Admin Error Logs Management
        if parsed.path == "/api/admin/error-logs":
            if user["role"] != "admin":
                self.send_json({"error": "Admin privileges required."}, 403)
                return
            if data.get("action") == "clear":
                clear_error_logs()
            self.send_json({"success": True, "error_logs": get_error_logs(50)})
            return

        # 12. Selective Sharing
        if parsed.path == "/api/items/share":
            update_items_sharing(
                user["id"],
                data.get("mode", "single"),
                status_filter=data.get("status"),
                item_id=data.get("item_id"),
                is_shared=bool(data.get("is_shared", False)),
            )
            self.send_json({"success": True})
            return

        # 13. Prefetch Central Catalog
        if parsed.path == "/api/catalog/prefetch":
            pages = int(data.get("pages") or 2)
            count = prefetch_central_catalog(pages=min(max(pages, 1), 3))
            add_user_notification(
                user["id"],
                "Catalog Prefetch Complete",
                f"Cached {count} titles (Anime, Manga, Novels & Superheroes) into central SQLite catalog.",
                badge="CATALOG",
            )
            self.send_json({"success": True, "cached": count, "stats": get_catalog_stats()})
            return

        # 14. Admin Database Snapshot Backup
        if parsed.path == "/api/admin/backup":
            if user["role"] != "admin":
                self.send_json({"error": "Admin privileges required."}, 403)
                return
            bpath = create_rolling_backup(max_backups=10, label="manual")
            log_security_event(user["id"], user["username"], "ADMIN_DB_SNAPSHOT", client_ip, str(bpath))
            self.send_json({"success": bool(bpath), "backup_path": bpath})
            return

        # 15. Admin User Management
        if parsed.path == "/api/admin/users":
            if user["role"] != "admin":
                self.send_json({"error": "Admin privileges required."}, 403)
                return
            action = data.get("action")

            if action == "create":
                import secrets as _sec
                from datetime import datetime, timezone
                uname = str(data.get("username") or "").strip()
                pw = str(data.get("password") or "")
                role = "admin" if data.get("role") == "admin" else "user"
                if not uname or len(pw) < 3:
                    self.send_json({"error": "Username and password (min 3 chars) required."}, 400)
                    return
                with DB_LOCK:
                    conn = get_db_connection()
                    cur = conn.cursor()
                    cur.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (uname,))
                    if cur.fetchone():
                        conn.close()
                        self.send_json({"error": f"Username '{uname}' already exists."}, 400)
                        return
                    new_uid = f"user-{_sec.token_hex(4)}"
                    pw_hash, salt = hash_password(pw)
                    cur.execute("""
                        INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, share_list, created_at)
                        VALUES (?, ?, ?, ?, ?, 0, 0, 0, ?)
                    """, (new_uid, uname, pw_hash, salt, role, datetime.now(timezone.utc).isoformat()))
                    conn.commit()
                    conn.close()
                log_security_event(user["id"], user["username"], "ADMIN_CREATED_USER", client_ip, f"Created {uname}")
                self.send_json({"success": True, "users": list_all_users_for_admin()})
                return

            target_id = data.get("user_id")
            if not target_id:
                self.send_json({"error": "Missing user_id"}, 400)
                return

            if action == "toggle_lock":
                if target_id == user["id"]:
                    self.send_json({"error": "You cannot lock your own admin account."}, 400)
                    return
                lock_val = 1 if data.get("is_locked") else 0
                with DB_LOCK:
                    conn = get_db_connection()
                    cur = conn.cursor()
                    cur.execute("UPDATE users SET is_locked = ?, failed_attempts = 0 WHERE id = ?", (lock_val, target_id))
                    if lock_val:
                        cur.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
                    conn.commit()
                    conn.close()
                invalidate_session_cache(user_id=target_id)
                log_security_event(user["id"], user["username"], "ADMIN_TOGGLE_LOCK", client_ip, f"Target {target_id} lock={lock_val}")
                self.send_json({"success": True, "users": list_all_users_for_admin()})
                return

            if action == "reset_password":
                new_pw = str(data.get("new_password") or "")
                if len(new_pw) < 3:
                    self.send_json({"error": "New password must be at least 3 characters."}, 400)
                    return
                pw_hash, salt = hash_password(new_pw)
                with DB_LOCK:
                    conn = get_db_connection()
                    cur = conn.cursor()
                    cur.execute(
                        "UPDATE users SET password_hash = ?, salt = ?, is_locked = 0, failed_attempts = 0 WHERE id = ?",
                        (pw_hash, salt, target_id),
                    )
                    conn.commit()
                    conn.close()
                invalidate_session_cache(user_id=target_id)
                log_security_event(user["id"], user["username"], "ADMIN_RESET_PASSWORD", client_ip, f"Target {target_id}")
                self.send_json({"success": True, "users": list_all_users_for_admin()})
                return

            if action == "delete":
                if target_id == user["id"]:
                    self.send_json({"error": "You cannot delete your own active admin account."}, 400)
                    return
                with DB_LOCK:
                    conn = get_db_connection()
                    cur = conn.cursor()
                    cur.execute("DELETE FROM media WHERE user_id = ?", (target_id,))
                    cur.execute("DELETE FROM user_settings WHERE user_id = ?", (target_id,))
                    cur.execute("DELETE FROM user_notifications WHERE user_id = ?", (target_id,))
                    cur.execute("DELETE FROM dismissed_reminders WHERE user_id = ?", (target_id,))
                    cur.execute("DELETE FROM activity_history WHERE user_id = ?", (target_id,))
                    cur.execute("DELETE FROM undo_snapshots WHERE user_id = ?", (target_id,))
                    cur.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
                    cur.execute("DELETE FROM users WHERE id = ?", (target_id,))
                    conn.commit()
                    conn.close()
                invalidate_session_cache(user_id=target_id)
                log_security_event(user["id"], user["username"], "ADMIN_DELETED_USER", client_ip, f"Deleted {target_id}")
                self.send_json({"success": True, "users": list_all_users_for_admin()})
                return

        # 16. Admin Server-Wide OAuth App Credentials Setup
        if parsed.path == "/api/admin/oauth-config":
            if user["role"] != "admin":
                self.send_json({"error": "Only Admin can update Server OAuth App Credentials."}, 403)
                return
            update_server_oauth_config(data)
            srv_cfg = get_server_oauth_config()
            self.send_json({
                "success": True,
                "server_oauth_config": srv_cfg,
                "oauth_providers_ready": {
                    "mal": bool(srv_cfg.get("mal_client_id")),
                    "anilist": bool(srv_cfg.get("anilist_client_id")),
                    "simkl": bool(srv_cfg.get("simkl_client_id")),
                    "trakt": bool(srv_cfg.get("trakt_client_id")),
                },
            })
            return

        # 17. Disconnect OAuth Token
        if parsed.path == "/api/oauth/disconnect":
            provider = str(data.get("provider") or "").lower()
            if provider in ("mal", "anilist", "simkl", "trakt"):
                delete_user_setting(user["id"], f"{provider}_access_token")
                delete_user_setting(user["id"], f"{provider}_refresh_token")
            self.send_json({"success": True, "settings": get_user_settings(user["id"])})
            return

        # 18. Save Media Items
        if parsed.path == "/api/items":
            if isinstance(data, list):
                save_items_batch(user["id"], data, source="manual", snapshot_label="Batch Item Save")
                self.send_json({"success": True, "count": len(data)})
            else:
                save_item(user["id"], data, source="manual")
                self.send_json({"success": True, "count": 1})
            return

        # 19. Clone Shared Items
        if parsed.path == "/api/items/clone":
            items_to_clone = data.get("items", [])
            if not isinstance(items_to_clone, list) or not items_to_clone:
                self.send_json({"error": "No items provided to copy"}, 400)
                return
            for it in items_to_clone:
                cloned = dict(it)
                cloned["is_shared"] = False
                save_item(user["id"], cloned, source="manual")
            self.send_json({"success": True, "count": len(items_to_clone)})
            return

        # 20. Save Per-User Settings
        if parsed.path == "/api/settings":
            update_user_settings(user["id"], data)
            self.send_json({"success": True, "settings": get_user_settings(user["id"])})
            return

        # 21. Tailscale Serve Control
        if parsed.path == "/api/tailscale-serve":
            if user["role"] != "admin":
                self.send_json({"error": "Only administrators can change Tailscale Serve settings."}, 403)
                return
            action = data.get("action", "start")
            ok, msg = stop_tailscale_serve() if action == "stop" else start_tailscale_serve(PORT)
            self.send_json({
                "success": ok,
                "message": msg,
                "tailscale_serve_active": is_tailscale_serve_active(PORT),
                "tailscale_dns": detect_tailscale_dns(),
                "port": PORT,
            }, 200 if ok else 400)
            return

        # 22. Provider Pull & Push Endpoints (Supports dry_run=True & sync locks)
        try:
            is_dry = bool(data.get("dry_run", False))

            if parsed.path == "/api/anilist/pull":
                res_out = pull_from_anilist(user["id"], data.get("token"), dry_run=is_dry)
                self.send_json({"success": True, **res_out})
                return

            if parsed.path == "/api/anilist/push":
                res_metrics = push_to_anilist(user["id"], data.get("items", []), data.get("token"), dry_run=is_dry)
                self.send_json({"success": True, **res_metrics})
                return

            if parsed.path == "/api/mal/pull":
                res_out = pull_from_mal(user["id"], data.get("token"), dry_run=is_dry)
                self.send_json({"success": True, **res_out})
                return

            if parsed.path == "/api/mal/push":
                res_metrics = push_to_mal(user["id"], data.get("items", []), data.get("token"), dry_run=is_dry)
                self.send_json({"success": True, **res_metrics})
                return

            if parsed.path == "/api/simkl/pull":
                res_out = pull_from_simkl(user["id"], data.get("token"), dry_run=is_dry)
                self.send_json({"success": True, **res_out})
                return

            if parsed.path == "/api/simkl/push":
                res_metrics = push_to_simkl(user["id"], data.get("items", []), data.get("token"), dry_run=is_dry)
                self.send_json({"success": True, **res_metrics})
                return

            if parsed.path == "/api/trakt/pull":
                res_out = pull_from_trakt(user["id"], data.get("token"), dry_run=is_dry)
                self.send_json({"success": True, **res_out})
                return

            if parsed.path == "/api/trakt/push":
                res_metrics = push_to_trakt(user["id"], data.get("items", []), data.get("token"), dry_run=is_dry)
                self.send_json({"success": True, **res_metrics})
                return

        except Exception as e:
            log_error("API_SYNC_ENDPOINT", f"Error on {parsed.path}", str(e), user_id=user["id"])
            self.send_json({"error": redact_secrets(str(e))}, 400)
            return

        self.send_error(404, "Endpoint not found")

    def do_DELETE(self):
        if not self.is_authorized_api_call():
            self.send_json({"error": "Forbidden: Missing X-Requested-With header"}, 403)
            return
        user = self.get_current_user()
        if not user:
            self.send_json({"error": "Authentication required"}, 401)
            return
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/items/"):
            item_id = urllib.parse.unquote(parsed.path.split("/api/items/")[1])
            is_perm = urllib.parse.parse_qs(parsed.query).get("permanent", ["false"])[0].lower() == "true"
            snap_id = delete_item(user["id"], item_id, permanent=is_perm)
            self.send_json({"success": True, "snapshot_id": snap_id})
            return
        self.send_error(404, "Not found")


def background_catalog_sync_loop():
    """Background daemon that refreshes the local AniList catalog cache every 24 hours."""
    while True:
        try:
            prefetch_central_catalog(pages=2)
        except Exception as e:
            log_error("BG_CATALOG_SYNC", "Scheduled 24h catalog prefetch error", str(e))
        threading.Event().wait(86400)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MediaVault Pro v5.3 - Multi-User SQLite, Dry-Run Sync, Undo & Health Server")
    parser.add_argument("--lan", action="store_true", help="Enable HTTPS serving over Wi-Fi & Tailscale IP")
    parser.add_argument("--tailscale", action="store_true", help="Automatically start 'tailscale serve --bg <port>'")
    parser.add_argument("--port", type=int, default=8080, help="Port to serve on (default: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open index.html")
    args = parser.parse_args()

    PORT = args.port
    LAN_MODE = bool(args.lan)
    os.makedirs("static", exist_ok=True)
    os.makedirs("logs", exist_ok=True)
    init_sqlite_db()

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

    print("=" * 74)
    print("  MediaVault Pro v5.3 - Dry-Run Sync, Undo Snapshots & Health Server")
    print("=" * 74)
    print(f"  Local SQLite DB        : {os.path.abspath(DB_FILE)}")
    print("  Redacted Error Logs    : ./logs/mediavault_errors.log (and Admin UI)")
    print("  Default Admin Login    : username: admin | password: admin123")
    print(f"  Laptop Browser URL     : {local_url}")
    print("=" * 74)

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(local_url)).start()

    server = DualProtocolHTTPServer((bind_host, PORT), MediaVaultHandler, ssl_context=ssl_ctx)

    # Start background prefetch daemon thread 5 seconds after server boot
    threading.Timer(5.0, lambda: threading.Thread(target=background_catalog_sync_loop, daemon=True).start()).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()