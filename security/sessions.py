# ==============================================================================
# MediaVault Pro v7.1 — Authoritative SQLite Cookie Sessions & Expiry Management
# ==============================================================================
# [STUDY NOTE]:
# - Session cookies (`mv_session`) carry a random token, while SQLite stores
#   only its SHA-256 hex digest (`sessions.token`) so DB copies never expose
#   usable session credentials.
# - Enforces both a 30-minute sliding idle timeout and a 7-day absolute lifetime.
# ==============================================================================

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import config


def hash_session_token(token: str) -> str:
    """Returns the SHA-256 hex digest of a raw session cookie token for DB storage."""
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()


def get_session_idle_seconds() -> int:
    """Computes effective idle timeout in seconds, honoring runtime config overrides."""
    if hasattr(config, "SESSION_IDLE_DAYS") and config.SESSION_IDLE_DAYS != (
        getattr(config, "SESSION_IDLE_SECONDS", 1800) / 86400.0
    ):
        return max(1, int(round(float(config.SESSION_IDLE_DAYS) * 86400)))
    return max(1, int(getattr(config, "SESSION_IDLE_SECONDS", 1800)))


def get_session_absolute_seconds() -> int:
    """Computes effective absolute session lifetime in seconds, honoring runtime config overrides."""
    if hasattr(config, "SESSION_ABSOLUTE_DAYS") and config.SESSION_ABSOLUTE_DAYS != (
        getattr(config, "SESSION_ABSOLUTE_SECONDS", 604800) / 86400.0
    ):
        return max(1, int(round(float(config.SESSION_ABSOLUTE_DAYS) * 86400)))
    return max(1, int(getattr(config, "SESSION_ABSOLUTE_SECONDS", 604800)))


# Internal aliases
_get_session_idle_seconds = get_session_idle_seconds
_get_session_absolute_seconds = get_session_absolute_seconds


def create_session_record(cur, user_id: str, ip_addr: str = "127.0.0.1", user_agent: str = ""):
    """
    Purges expired/idle sessions and inserts a hashed session + CSRF token in SQLite.
    Returns (raw_session_token, csrf_token).
    """
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    idle_cutoff = (now_dt - timedelta(seconds=get_session_idle_seconds())).isoformat()
    cur.execute(
        "DELETE FROM sessions WHERE expires_at < ? OR (last_active_at != '' AND last_active_at < ?)",
        (now_iso, idle_cutoff),
    )

    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_session_token(raw_token)
    csrf_token = secrets.token_urlsafe(32)
    expires = (now_dt + timedelta(seconds=get_session_absolute_seconds())).isoformat()
    cur.execute(
        """
        INSERT INTO sessions (token, csrf_token, user_id, created_at, last_active_at, expires_at, ip_addr, user_agent)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (token_hash, csrf_token, user_id, now_iso, now_iso, expires, ip_addr, str(user_agent or "")[:200]),
    )
    return raw_token, csrf_token


def get_user_by_session(token: str, update_activity: bool = True):
    """
    Authoritative SQLite session validation. Looks up sessions by SHA-256 hash
    and enforces both idle timeout (SESSION_IDLE_SECONDS) and absolute expiration
    (SESSION_ABSOLUTE_SECONDS). Invalid or malformed expiry timestamps cause
    immediate rejection and revocation.
    """
    if not token:
        return None
    from database.connection import DB_LOCK, get_db_connection

    token_hash = hash_session_token(token)
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    idle_cutoff_dt = now_dt - timedelta(seconds=get_session_idle_seconds())

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT u.id, u.username, u.role, u.is_locked, u.share_list,
                       s.csrf_token, s.created_at, s.last_active_at, s.expires_at
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ?
                """,
                (token_hash,),
            )
            row = cur.fetchone()
            if not row:
                return None

            if row["is_locked"]:
                cur.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
                conn.commit()
                return None

            try:
                if not row["expires_at"]:
                    raise ValueError("Missing expires_at")
                exp_dt = datetime.fromisoformat(row["expires_at"])
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt < now_dt:
                    raise ValueError("Session expired")

                if row["last_active_at"]:
                    act_dt = datetime.fromisoformat(row["last_active_at"])
                    if act_dt.tzinfo is None:
                        act_dt = act_dt.replace(tzinfo=timezone.utc)
                    if act_dt < idle_cutoff_dt:
                        raise ValueError("Session idle timeout")
            except Exception:
                cur.execute("DELETE FROM sessions WHERE token = ?", (token_hash,))
                conn.commit()
                return None

            csrf_tok = row["csrf_token"] or ""
            if not csrf_tok:
                csrf_tok = secrets.token_urlsafe(32)
                cur.execute(
                    "UPDATE sessions SET csrf_token = ?, last_active_at = ? WHERE token = ?",
                    (csrf_tok, now_iso, token_hash),
                )
                conn.commit()
            elif update_activity:
                cur.execute(
                    "UPDATE sessions SET last_active_at = ? WHERE token = ?",
                    (now_iso, token_hash),
                )
                conn.commit()

            return {
                "id": row["id"],
                "username": row["username"],
                "role": row["role"],
                "is_locked": bool(row["is_locked"]),
                "share_list": bool(row["share_list"]),
                "csrf_token": csrf_tok,
            }


def revoke_session(token: str):
    if not token:
        return
    from database.connection import DB_LOCK, get_db_connection

    token_hash = hash_session_token(token)
    with DB_LOCK:
        with get_db_connection() as conn:
            conn.execute(
                "DELETE FROM sessions WHERE token = ? OR token = ?",
                (token_hash, token),
            )
            conn.commit()


def revoke_all_user_sessions(user_id: str, except_token: str = None):
    if not user_id:
        return
    from database.connection import DB_LOCK, get_db_connection

    with DB_LOCK:
        with get_db_connection() as conn:
            if except_token:
                except_hash = hash_session_token(except_token)
                conn.execute(
                    "DELETE FROM sessions WHERE user_id = ? AND token != ? AND token != ?",
                    (user_id, except_hash, except_token),
                )
            else:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            conn.commit()


def invalidate_session_cache(user_id: str = None, token: str = None):
    if token:
        revoke_session(token)
    elif user_id:
        revoke_all_user_sessions(user_id)


def set_session_cookie(response, request, token: str, https_enabled: bool = False):
    """Sets the authoritative HttpOnly, SameSite=Lax, and conditional Secure cookie on a FastAPI Response."""
    from security.csrf import extract_hostname, is_https_request

    host_hdr = (request.headers.get("host") or "").strip()
    hostname = extract_hostname(host_hdr)
    secure_flag = is_https_request(request, https_enabled=https_enabled) and hostname not in (
        "localhost",
        "127.0.0.1",
        "[::1]",
    )
    max_age = get_session_absolute_seconds()
    response.set_cookie(
        key=config.SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        httponly=True,
        secure=secure_flag,
        samesite="lax",
        path="/",
    )
    return response


def clear_session_cookie(response):
    """Deletes the session cookie from a FastAPI Response."""
    response.delete_cookie(key=config.SESSION_COOKIE_NAME, path="/", samesite="lax")
    return response