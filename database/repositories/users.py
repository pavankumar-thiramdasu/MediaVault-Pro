# ==============================================================================
# MediaVault Pro v6.2 — Users & Authentication Repository (database/repositories/users.py)
# ==============================================================================
# [STUDY NOTE]:
# - Handles user account creation, first-run administrator setup, login password
#   verification (with transparent PBKDF2 -> Argon2id upgrades), and admin user
#   management queries[cite: 2, 6].
# ==============================================================================

import time
import secrets
from datetime import datetime, timezone

from database.connection import DB_LOCK, get_db_connection
from database.repositories.backups import log_security_event
from security.passwords import (
    validate_password_strength,
    hash_password_argon2id,
    verify_and_check_upgrade_password,
)
from security.rate_limit import is_throttled, check_and_update_throttle
from security.sessions import create_session_record


def is_first_run_setup_required() -> bool:
    """Returns True if no user accounts exist in SQLite yet[cite: 6]."""
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            try:
                cur.execute("SELECT COUNT(*) FROM users")
                cnt = cur.fetchone()[0]
            except Exception:
                cnt = 0
    return cnt == 0


def create_first_admin_user(username: str, password: str, ip_addr: str = "127.0.0.1"):
    """
    Creates the initial administrator account during first-time setup.
    Automatically rejects requests once any user account exists[cite: 6].
    """
    uname = str(username or "").strip()
    if not uname or len(uname) < 2 or len(uname) > 50:
        return None, "Username must be between 2 and 50 characters."
    ok_pw, pw_err = validate_password_strength(password)
    if not ok_pw:
        return None, pw_err

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM users")
            if cur.fetchone()[0] > 0:
                return None, "First-time setup is already completed and disabled."

            uid = "user-admin"
            pw_hash = hash_password_argon2id(password)
            now_iso = datetime.now(timezone.utc).isoformat()
            cur.execute(
                """
                INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, locked_until, share_list, created_at)
                VALUES (?, ?, ?, '', 'admin', 0, 0, '', 0, ?)
                """,
                (uid, uname, pw_hash, now_iso),
            )
            conn.commit()

    log_security_event(uid, uname, "FIRST_ADMIN_SETUP", ip_addr, "Initial administrator created")
    return authenticate_user(uname, password, ip_addr=ip_addr)


def authenticate_user(username: str, password: str, ip_addr: str = "127.0.0.1", user_agent: str = ""):
    """
    Authenticates a user with brute-force throttling, upgrades legacy PBKDF2
    hashes to Argon2id on login, and creates an authoritative SQLite session[cite: 6].
    """
    uname_clean = str(username or "").strip()
    now_ts = time.time()
    ip_key = f"ip:{ip_addr}"
    acct_key = f"acct:{uname_clean.lower()}"

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()

            throttled_ip, wait_ip = is_throttled(cur, ip_key, now_ts)
            throttled_acct, wait_acct = is_throttled(cur, acct_key, now_ts)
            if throttled_ip or throttled_acct:
                wait_sec = max(wait_ip, wait_acct)
                log_security_event("", uname_clean, "LOGIN_THROTTLED", ip_addr, f"Cooldown {wait_sec}s")
                return None, f"Too many login attempts. Please wait {wait_sec} seconds before trying again."

            cur.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (uname_clean,))
            user = cur.fetchone()
            if not user:
                check_and_update_throttle(cur, ip_key, now_ts, success=False)
                check_and_update_throttle(cur, acct_key, now_ts, success=False)
                conn.commit()
                log_security_event("", uname_clean, "LOGIN_FAILED", ip_addr, "Unknown username")
                return None, "Invalid username or password."

            if user["is_locked"]:
                log_security_event(user["id"], user["username"], "LOGIN_BLOCKED_ADMIN_LOCK", ip_addr, "Account locked by admin")
                return None, "This account has been locked by an administrator."

            is_valid, needs_rehash = verify_and_check_upgrade_password(
                password, user["password_hash"], user["salt"] or ""
            )
            if not is_valid:
                attempts = int(user["failed_attempts"] or 0) + 1
                cur.execute("UPDATE users SET failed_attempts = ? WHERE id = ?", (attempts, user["id"]))
                _, wait_a = check_and_update_throttle(cur, acct_key, now_ts, success=False)
                _, wait_i = check_and_update_throttle(cur, ip_key, now_ts, success=False)
                conn.commit()
                log_security_event(user["id"], user["username"], "LOGIN_FAILED", ip_addr, f"Attempt {attempts}")
                wait_total = max(wait_a, wait_i)
                if wait_total > 0:
                    return None, f"Too many failed attempts. Please wait {wait_total} seconds before retrying."
                return None, "Invalid username or password."

            check_and_update_throttle(cur, acct_key, now_ts, success=True)
            check_and_update_throttle(cur, ip_key, now_ts, success=True)

            if needs_rehash:
                new_argon_hash = hash_password_argon2id(password)
                cur.execute(
                    "UPDATE users SET password_hash = ?, salt = '', failed_attempts = 0, locked_until = '' WHERE id = ?",
                    (new_argon_hash, user["id"]),
                )
                log_security_event(user["id"], user["username"], "PASSWORD_HASH_UPGRADED_ARGON2ID", ip_addr)
            else:
                cur.execute("UPDATE users SET failed_attempts = 0, locked_until = '' WHERE id = ?", (user["id"],))

            token, csrf_token = create_session_record(cur, user["id"], ip_addr=ip_addr, user_agent=user_agent)
            conn.commit()

            user_dict = {
                "id": user["id"],
                "username": user["username"],
                "role": user["role"],
                "is_locked": bool(user["is_locked"]),
                "share_list": bool(user["share_list"]),
                "password_change_required": False,
            }

    log_security_event(user_dict["id"], user_dict["username"], "LOGIN_SUCCESS", ip_addr, "Session created")
    return {"token": token, "csrf_token": csrf_token, "user": user_dict}, None


def list_all_users_for_admin():
    """Returns all users along with total and shared item counts for the Admin panel[cite: 6]."""
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT u.id, u.username, u.role, u.is_locked, u.failed_attempts, u.share_list, u.created_at,
                       COUNT(m.id) AS item_count,
                       COALESCE(SUM(CASE WHEN m.is_shared = 1 AND m.is_trashed = 0 THEN 1 ELSE 0 END), 0) AS shared_item_count
                FROM users u
                LEFT JOIN media m ON m.user_id = u.id
                GROUP BY u.id
                ORDER BY u.created_at ASC
            """)
            return [dict(r) for r in cur.fetchall()]