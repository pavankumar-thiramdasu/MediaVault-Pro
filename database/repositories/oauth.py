# ==============================================================================
# MediaVault Pro v6.3 — OAuth State, User Settings & Server OAuth Config Repo
# ==============================================================================
# [STUDY NOTE]:
# - Manages atomic, single-use OAuth 2.0 `state` tokens and PKCE verifiers in
#   SQLite so OAuth callbacks cannot be replayed or hijacked across users.
# - Automatically encrypts sensitive user tokens and server client secrets at
#   rest using `encrypt_secret()`, and masks secrets in public API responses.
# ==============================================================================

import os
import base64
import secrets
from datetime import datetime, timedelta, timezone

from database.connection import DB_LOCK, get_db_connection
from security.encryption import is_sensitive_key, encrypt_secret, decrypt_secret

DEFAULT_MAL_CLIENT_ID = "REDACTED_MAL_CLIENT_ID"

DEFAULT_SERVER_OAUTH = {
    "mal_client_id": os.getenv("MAL_CLIENT_ID", DEFAULT_MAL_CLIENT_ID),
    "mal_client_secret": os.getenv("MAL_CLIENT_SECRET", ""),
    "anilist_client_id": os.getenv("ANILIST_CLIENT_ID", ""),
    "anilist_client_secret": os.getenv("ANILIST_CLIENT_SECRET", ""),
    "simkl_client_id": os.getenv("SIMKL_CLIENT_ID", ""),
    "simkl_client_secret": os.getenv("SIMKL_CLIENT_SECRET", ""),
    "trakt_client_id": os.getenv("TRAKT_CLIENT_ID", ""),
    "trakt_client_secret": os.getenv("TRAKT_CLIENT_SECRET", ""),
    "comick_client_id": os.getenv("COMICK_CLIENT_ID", ""),
    "comick_client_secret": os.getenv("COMICK_CLIENT_SECRET", ""),
}

# Internal server-only user_settings keys omitted from public /api/status payloads
_INTERNAL_USER_SETTING_KEYS = {"comick_hid_map"}


def create_oauth_state(user_id: str, provider: str, redirect_uri: str, ttl_seconds: int = 900):
    """Persists a single-use OAuth state and PKCE verifier bound to user_id."""
    state = f"{provider}_{secrets.token_urlsafe(24)}"
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("utf-8")
    now_dt = datetime.now(timezone.utc)
    expires_iso = (now_dt + timedelta(seconds=ttl_seconds)).isoformat()

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM oauth_states WHERE expires_at < ? OR used = 1", (now_dt.isoformat(),))
            cur.execute(
                """
                INSERT INTO oauth_states (state, user_id, provider, verifier, redirect_uri, created_at, expires_at, used)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (state, user_id, provider.lower(), verifier, redirect_uri, now_dt.isoformat(), expires_iso),
            )
            conn.commit()
    return state, verifier


def consume_oauth_state(state: str, expected_provider: str = None):
    """
    Atomically validates and marks an OAuth state token as used=1.
    Rejects missing, malformed, expired, reused, or provider-mismatched states.
    """
    clean_state = str(state or "").strip()
    if not clean_state:
        return None, "Missing OAuth state parameter."

    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("BEGIN IMMEDIATE;")
            cur.execute("SELECT * FROM oauth_states WHERE state = ?", (clean_state,))
            row = cur.fetchone()
            if not row:
                conn.rollback()
                return None, "Invalid or unrecognized OAuth state parameter."

            if row["used"]:
                conn.rollback()
                return None, "OAuth state token has already been used."

            try:
                if not row["expires_at"]:
                    raise ValueError("Missing expires_at")
                exp_dt = datetime.fromisoformat(row["expires_at"])
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt < now_dt:
                    raise ValueError("Expired state")
            except Exception:
                cur.execute("DELETE FROM oauth_states WHERE state = ?", (clean_state,))
                conn.commit()
                return None, "OAuth state token has expired or is invalid. Please try connecting again."

            if expected_provider and row["provider"].lower() != expected_provider.lower():
                conn.rollback()
                return None, "OAuth provider mismatch for state parameter."

            cur.execute(
                "UPDATE oauth_states SET used = 1 WHERE state = ? AND used = 0 AND expires_at > ?",
                (clean_state, now_iso),
            )
            if cur.rowcount != 1:
                conn.rollback()
                return None, "OAuth state token has already been consumed."

            conn.commit()
            return {
                "user_id": row["user_id"],
                "provider": row["provider"],
                "verifier": row["verifier"],
                "redirect_uri": row["redirect_uri"],
            }, None


def get_server_oauth_config(include_secrets: bool = True):
    """Retrieves server-wide OAuth client IDs and (optionally decrypted) secrets."""
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT key, value FROM server_oauth_config")
            raw_rows = cur.fetchall()

    res = {}
    for k, v in raw_rows:
        res[k] = decrypt_secret(v) if is_sensitive_key(k) else (v or "")

    for k, v in DEFAULT_SERVER_OAUTH.items():
        if not res.get(k) and v:
            res[k] = v

    if not include_secrets:
        return {
            "mal_client_id": res.get("mal_client_id", ""),
            "mal_has_secret": bool(res.get("mal_client_secret")),
            "anilist_client_id": res.get("anilist_client_id", ""),
            "anilist_has_secret": bool(res.get("anilist_client_secret")),
            "simkl_client_id": res.get("simkl_client_id", ""),
            "simkl_has_secret": bool(res.get("simkl_client_secret")),
            "trakt_client_id": res.get("trakt_client_id", ""),
            "trakt_has_secret": bool(res.get("trakt_client_secret")),
            "comick_client_id": res.get("comick_client_id", ""),
            "comick_has_secret": bool(res.get("comick_client_secret")),
        }
    return res


def get_server_oauth_config_public():
    """Returns client IDs and has_secret flags without exposing decrypted secrets."""
    return get_server_oauth_config(include_secrets=False)


def update_server_oauth_config(data: dict):
    """
    Updates server OAuth client IDs and secrets.
    Blank secret inputs preserve the existing stored secret unless clear_<key> is truthy.
    """
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for k, v in (data or {}).items():
                if k in DEFAULT_SERVER_OAUTH and v is not None:
                    clean_v = str(v).strip()
                    if is_sensitive_key(k):
                        if not clean_v:
                            if data.get(f"clear_{k}"):
                                cur.execute(
                                    "INSERT OR REPLACE INTO server_oauth_config (key, value) VALUES (?, '')",
                                    (k,),
                                )
                            continue
                        stored_v = encrypt_secret(clean_v)
                    else:
                        stored_v = clean_v
                    cur.execute(
                        "INSERT OR REPLACE INTO server_oauth_config (key, value) VALUES (?, ?)",
                        (k, stored_v),
                    )
            conn.commit()


def get_user_settings(user_id: str, include_secrets: bool = True):
    """Retrieves per-user settings and (optionally decrypted) OAuth tokens."""
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT key, value FROM user_settings WHERE user_id = ?", (user_id,))
            raw_rows = cur.fetchall()

    res = {}
    for k, v in raw_rows:
        res[k] = decrypt_secret(v) if is_sensitive_key(k) else (v or "")

    if not include_secrets:
        public_res = {
            k: v
            for k, v in res.items()
            if not is_sensitive_key(k) and k not in _INTERNAL_USER_SETTING_KEYS
        }
        for prov in ("anilist", "mal", "simkl", "trakt", "comick"):
            public_res[f"{prov}_connected"] = bool(res.get(f"{prov}_access_token"))
        return public_res
    return res


def get_user_settings_public(user_id: str):
    """Returns non-sensitive user settings plus boolean <provider>_connected indicators."""
    return get_user_settings(user_id, include_secrets=False)


def update_user_settings(user_id: str, data: dict):
    """Encrypts sensitive tokens at rest and updates user_settings."""
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for k, v in (data or {}).items():
                if v is not None:
                    clean_v = str(v).strip()
                    stored_v = encrypt_secret(clean_v) if (is_sensitive_key(k) and clean_v) else clean_v
                    cur.execute(
                        "INSERT OR REPLACE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
                        (user_id, str(k), stored_v),
                    )
            conn.commit()


def delete_user_setting(user_id: str, key: str):
    with DB_LOCK:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM user_settings WHERE user_id = ? AND key = ?", (user_id, key))
            conn.commit()