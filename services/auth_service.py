# ==============================================================================
# MediaVault Pro v6.2 — Authentication & User Management Service (services/auth_service.py)
# ==============================================================================
# [STUDY NOTE]:
# - Orchestrates multi-step user workflows (status payload assembly, self-service
#   username/password updates with automatic session revocation, and admin user
#   actions) so `routers/auth.py` and `routers/admin.py` stay thin and readable.
# ==============================================================================

import secrets
from datetime import datetime, timezone

import config
from database.connection import DB_LOCK, get_db_connection
from database.repositories.users import list_all_users_for_admin
from database.repositories.oauth import (
    get_server_oauth_config_public,
    get_user_settings_public,
)
from database.repositories.sharing import list_shared_users
from database.repositories.media import get_catalog_stats
from database.repositories.notifications import (
    get_user_notifications,
    list_undo_snapshots,
)
from database.repositories.backups import log_security_event
from security.passwords import validate_password_strength, hash_password_argon2id
from security.sessions import get_user_by_session, revoke_all_user_sessions


def build_authenticated_status_payload(user: dict) -> dict:
    """Assembles the initial `/api/status` and login response payload without exposing secrets."""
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


def update_user_preferences_workflow(
    user: dict,
    current_token: str,
    data: dict,
    client_ip: str = "127.0.0.1",
):
    """
    Handles self-service sharing toggle, username rename, and Argon2id password
    change (revoking all other sessions when the password changes).
    Returns (ok: bool, result_or_error: dict | str, status_code: int).
    """
    password_changed = False

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            if "share_list" in data and data["share_list"] is not None:
                cur.execute(
                    "UPDATE users SET share_list = ? WHERE id = ?",
                    (1 if data["share_list"] else 0, user["id"]),
                )
            if data.get("new_username"):
                new_uname = str(data["new_username"]).strip()
                if len(new_uname) < 2 or len(new_uname) > 50:
                    return False, "Username must be between 2 and 50 characters.", 400
                if new_uname.lower() != user["username"].lower():
                    cur.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (new_uname,))
                    if cur.fetchone():
                        return False, f"Username '{new_uname}' is already taken.", 400
                    cur.execute("UPDATE users SET username = ? WHERE id = ?", (new_uname, user["id"]))
                    log_security_event(
                        user["id"], new_uname, "USERNAME_CHANGED", client_ip, f"Renamed from {user['username']}"
                    )

            if data.get("new_password"):
                new_pw = str(data["new_password"])
                ok_pw, pw_err = validate_password_strength(new_pw)
                if not ok_pw:
                    return False, pw_err, 400
                pw_hash = hash_password_argon2id(new_pw)
                cur.execute(
                    "UPDATE users SET password_hash = ?, salt = '' WHERE id = ?",
                    (pw_hash, user["id"]),
                )
                password_changed = True
                log_security_event(
                    user["id"],
                    user["username"],
                    "PASSWORD_CHANGED",
                    client_ip,
                    "Argon2id hash updated; other sessions revoked",
                )
            conn.commit()

    if password_changed:
        revoke_all_user_sessions(user["id"], except_token=current_token)

    fresh_user = get_user_by_session(current_token, update_activity=False)
    return True, {"success": True, "user": fresh_user}, 200


def execute_admin_user_action(admin_user: dict, data: dict, client_ip: str = "127.0.0.1"):
    """
    Executes admin user management actions: create, toggle_lock, reset_password, or delete.
    Returns (ok: bool, payload_or_error: dict | str, status_code: int).
    """
    action = data.get("action")

    if action == "create":
        uname = str(data.get("username") or "").strip()
        pw = str(data.get("password") or "")
        role = "admin" if data.get("role") == "admin" else "user"
        if not uname or len(uname) < 2 or len(uname) > 50:
            return False, "Username must be between 2 and 50 characters.", 400
        ok_pw, pw_err = validate_password_strength(pw)
        if not ok_pw:
            return False, pw_err, 400

        with DB_LOCK:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (uname,))
                if cur.fetchone():
                    return False, f"Username '{uname}' already exists.", 400
                new_uid = f"user-{secrets.token_hex(4)}"
                pw_hash = hash_password_argon2id(pw)
                cur.execute(
                    """
                    INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, locked_until, share_list, created_at)
                    VALUES (?, ?, ?, '', ?, 0, 0, '', 0, ?)
                    """,
                    (new_uid, uname, pw_hash, role, datetime.now(timezone.utc).isoformat()),
                )
                conn.commit()
        log_security_event(admin_user["id"], admin_user["username"], "ADMIN_CREATED_USER", client_ip, f"Created {uname}")
        return True, {"success": True, "users": list_all_users_for_admin()}, 200

    target_id = data.get("user_id")
    if not target_id:
        return False, "Missing user_id", 400

    if action == "toggle_lock":
        if target_id == admin_user["id"]:
            return False, "You cannot lock your own admin account.", 400
        lock_val = 1 if data.get("is_locked") else 0
        with DB_LOCK:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    "UPDATE users SET is_locked = ?, failed_attempts = 0, locked_until = '' WHERE id = ?",
                    (lock_val, target_id),
                )
                if lock_val:
                    cur.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
                conn.commit()
        log_security_event(
            admin_user["id"], admin_user["username"], "ADMIN_TOGGLE_LOCK", client_ip, f"Target {target_id} lock={lock_val}"
        )
        return True, {"success": True, "users": list_all_users_for_admin()}, 200

    if action == "reset_password":
        new_pw = str(data.get("new_password") or "")
        ok_pw, pw_err = validate_password_strength(new_pw)
        if not ok_pw:
            return False, pw_err, 400
        pw_hash = hash_password_argon2id(new_pw)
        with DB_LOCK:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    "UPDATE users SET password_hash = ?, salt = '', is_locked = 0, failed_attempts = 0, locked_until = '' WHERE id = ?",
                    (pw_hash, target_id),
                )
                cur.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
                conn.commit()
        log_security_event(
            admin_user["id"],
            admin_user["username"],
            "ADMIN_RESET_PASSWORD",
            client_ip,
            f"Target {target_id} (all sessions revoked)",
        )
        return True, {"success": True, "users": list_all_users_for_admin()}, 200

    if action == "delete":
        if target_id == admin_user["id"]:
            return False, "You cannot delete your own active admin account.", 400
        with DB_LOCK:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute("DELETE FROM users WHERE id = ?", (target_id,))
                conn.commit()
        log_security_event(
            admin_user["id"], admin_user["username"], "ADMIN_DELETED_USER", client_ip, f"Deleted {target_id}"
        )
        return True, {"success": True, "users": list_all_users_for_admin()}, 200

    return False, "Unknown admin action", 400