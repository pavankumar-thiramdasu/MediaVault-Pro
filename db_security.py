# ==============================================================================
# MediaVault Pro v6.1 — Database Security, Auth, Cookie Sessions, OAuth State & Backups
# ==============================================================================

import os
import re
import glob
import json
import time
import base64
import sqlite3
import secrets
import tempfile
import threading
import traceback
from datetime import datetime, timedelta, timezone

import config
from config import (
    DB_FILE,
    BACKUP_DIR,
    LOG_DIR,
    SESSION_IDLE_SECONDS,
    SESSION_ABSOLUTE_SECONDS,
    SESSION_IDLE_DAYS,
    SESSION_ABSOLUTE_DAYS,
    ENC_PREFIX,
    LEGACY_DEFAULT_PASSWORDS,
    EncryptionKeyError,
    encrypt_secret,
    decrypt_secret,
    rotate_secret_ciphertext,
    rotate_encrypted_bytes,
    encrypt_bytes,
    decrypt_bytes,
    validate_password_strength,
    hash_password_argon2id,
    hash_password_legacy_pbkdf2,
    verify_and_check_upgrade_password,
)

ERROR_LOG_FILE = os.path.join(LOG_DIR, "mediavault_errors.log")
MAX_THROTTLE_ATTEMPTS = 5
THROTTLE_BASE_SECONDS = 30  # Exponential backoff base after 5 failed attempts

DB_LOCK = threading.RLock()
SESSION_CACHE = {}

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
}

_SENSITIVE_SETTING_KEYS = {
    "mal_access_token",
    "mal_refresh_token",
    "anilist_access_token",
    "anilist_refresh_token",
    "simkl_access_token",
    "simkl_refresh_token",
    "trakt_access_token",
    "trakt_refresh_token",
    "mal_client_secret",
    "anilist_client_secret",
    "simkl_client_secret",
    "trakt_client_secret",
}


def _is_sensitive_key(key_name: str) -> bool:
    k = str(key_name or "").lower()
    return k in _SENSITIVE_SETTING_KEYS or "token" in k or "secret" in k or "password" in k


def _get_session_idle_seconds() -> int:
    """Computes effective idle timeout in seconds, honoring runtime config overrides."""
    if hasattr(config, "SESSION_IDLE_DAYS") and config.SESSION_IDLE_DAYS != (
        getattr(config, "SESSION_IDLE_SECONDS", 1800) / 86400.0
    ):
        return max(1, int(round(float(config.SESSION_IDLE_DAYS) * 86400)))
    return max(1, int(getattr(config, "SESSION_IDLE_SECONDS", 1800)))


def _get_session_absolute_seconds() -> int:
    """Computes effective absolute session lifetime in seconds, honoring runtime config overrides."""
    if hasattr(config, "SESSION_ABSOLUTE_DAYS") and config.SESSION_ABSOLUTE_DAYS != (
        getattr(config, "SESSION_ABSOLUTE_SECONDS", 604800) / 86400.0
    ):
        return max(1, int(round(float(config.SESSION_ABSOLUTE_DAYS) * 86400)))
    return max(1, int(getattr(config, "SESSION_ABSOLUTE_SECONDS", 604800)))


# ==============================================================================
# CORE SQLITE WAL CONNECTION (WITH FOREIGN KEY ENFORCEMENT)
# ==============================================================================
def get_db_connection(db_path: str = None): # type: ignore
    """
    Opens a SQLite connection with WAL mode, 15s busy timeout, and foreign keys enabled.
    """
    target = config.resolve_project_path(db_path or config.DB_FILE)
    conn = sqlite3.connect(target, timeout=15.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def hash_password(password: str, salt: str = None):
    """
    Hashes a password using Argon2id. Returns (argon2_phc_hash, "").
    Retains the 2-tuple return signature for full backward compatibility.
    """
    return hash_password_argon2id(password), ""


# ==============================================================================
# SECRET REDACTION & SILENT STRUCTURED ERROR LOGGING
# ==============================================================================
_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(
        r'("(?:access_token|refresh_token|client_secret|password|new_password|token|secret|csrf_token)"\s*:\s*")[^"]+(")',
        re.IGNORECASE,
    ),
    re.compile(
        r"((?:access_token|refresh_token|client_secret|password|session|code|state)=)[^&\s]+",
        re.IGNORECASE,
    ),
    re.compile(r"(mv_session=)[^;\s]+", re.IGNORECASE),
    re.compile(r"(enc:v1:)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
]


def redact_secrets(text) -> str:
    """Strips OAuth tokens, cookies, passwords, encrypted blobs, and secrets from logs."""
    if not text:
        return ""
    cleaned = str(text)
    cleaned = _SECRET_PATTERNS[0].sub(r"\1[REDACTED_TOKEN]", cleaned)
    cleaned = _SECRET_PATTERNS[1].sub(r"\1[REDACTED]\2", cleaned)
    cleaned = _SECRET_PATTERNS[2].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[3].sub(r"\1[REDACTED_COOKIE]", cleaned)
    cleaned = _SECRET_PATTERNS[4].sub(r"\1[REDACTED_CIPHER]", cleaned)
    return cleaned


def log_error(source, message, details="", user_id=""):
    safe_source = redact_secrets(source)[:120]
    safe_msg = redact_secrets(message)[:500]
    safe_details = redact_secrets(details or traceback.format_exc())[:2000]
    if "NoneType: None" in safe_details:
        safe_details = ""
    now_iso = datetime.now(timezone.utc).isoformat()

    try:
        log_dir = config.resolve_project_path(config.LOG_DIR)
        os.makedirs(log_dir, exist_ok=True)
        err_file = os.path.join(log_dir, "mediavault_errors.log")
        with open(err_file, "a", encoding="utf-8") as f:
            f.write(f"[{now_iso}] [{safe_source}] (user={user_id or 'system'}) {safe_msg}\n")
            if safe_details:
                f.write(f"    Details: {safe_details.strip()}\n")
    except Exception:
        pass

    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO error_logs (timestamp, user_id, source, message, details)
                VALUES (?, ?, ?, ?, ?)
            """, (now_iso, user_id or "", safe_source, safe_msg, safe_details))
            cur.execute("""
                DELETE FROM error_logs WHERE id NOT IN (
                    SELECT id FROM error_logs ORDER BY id DESC LIMIT 300
                )
            """)
            conn.commit()
            conn.close()
        except Exception:
            pass


def get_error_logs(limit=50):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM error_logs ORDER BY id DESC LIMIT ?", (int(limit),))
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows


def clear_error_logs():
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM error_logs")
        conn.commit()
        conn.close()
    try:
        log_dir = config.resolve_project_path(config.LOG_DIR)
        err_file = os.path.join(log_dir, "mediavault_errors.log")
        if os.path.exists(err_file):
            open(err_file, "w", encoding="utf-8").close()
    except Exception:
        pass


def log_security_event(user_id, username, action, ip_addr="127.0.0.1", details=""):
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO security_logs (timestamp, user_id, username, action, ip_addr, details)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (
                datetime.now(timezone.utc).isoformat(),
                user_id or "",
                username or "",
                action,
                ip_addr,
                redact_secrets(details),
            ))
            cur.execute("""
                DELETE FROM security_logs WHERE id NOT IN (
                    SELECT id FROM security_logs ORDER BY id DESC LIMIT 500
                )
            """)
            conn.commit()
            conn.close()
        except Exception:
            pass


def get_security_logs(limit=40):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM security_logs ORDER BY id DESC LIMIT ?", (int(limit),))
        rows = [dict(r) for r in cur.fetchall()]
        now_iso = datetime.now(timezone.utc).isoformat()
        cur.execute("SELECT COUNT(*) FROM sessions WHERE expires_at > ?", (now_iso,))
        active_sessions = cur.fetchone()[0]
        conn.close()
    return {
        "logs": rows,
        "active_sessions": active_sessions,
        "cached_sessions": active_sessions,
    }


# ==============================================================================
# VERIFIED & ENCRYPTED SQLITE BACKUPS (.db and .db.enc)
# ==============================================================================
def verify_sqlite_file(db_path: str):
    """
    Verifies a SQLite backup file (.db or encrypted .db.enc) using PRAGMA integrity_check.
    """
    if not db_path or not os.path.isfile(db_path):
        return False, "File does not exist"
    temp_dec_path = None
    try:
        check_path = db_path
        if db_path.endswith(".enc"):
            with open(db_path, "rb") as ef:
                dec_bytes = decrypt_bytes(ef.read())
            fd, temp_dec_path = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            with open(temp_dec_path, "wb") as tf:
                tf.write(dec_bytes)
            check_path = temp_dec_path

        if os.path.getsize(check_path) == 0:
            return False, "Empty SQLite file"

        conn = sqlite3.connect(check_path, timeout=5.0)
        cur = conn.cursor()
        cur.execute("PRAGMA integrity_check;")
        res = cur.fetchone()
        conn.close()
        ok = bool(res and res[0] == "ok")
        return ok, (res[0] if res else "Unknown")
    except Exception as e:
        return False, str(e)
    finally:
        if temp_dec_path and os.path.exists(temp_dec_path):
            try:
                os.remove(temp_dec_path)
            except OSError:
                pass


def create_rolling_backup(max_backups=8, label="auto", encrypt=True):
    """
    Snapshots mediavault.db using SQLite's online backup API, encrypts the backup
    at rest (.db.enc) when encrypt=True, and verifies the resulting backup file's
    decryption and SQLite integrity before returning its path.
    Guarantees cleanup of temporary plaintext .db files even if encryption or
    verification fails.
    """
    target_db = config.resolve_project_path(config.DB_FILE)
    backup_dir = config.resolve_project_path(config.BACKUP_DIR)
    if not os.path.isfile(target_db) or os.path.getsize(target_db) == 0:
        return None
    raw_path = None
    final_path = None
    try:
        os.makedirs(backup_dir, exist_ok=True)
        safe_label = re.sub(r"[^a-zA-Z0-9_-]", "", str(label))[:16] or "auto"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
        raw_filename = f"mediavault_{stamp}_{safe_label}.db"
        raw_path = os.path.join(backup_dir, raw_filename)

        with get_db_connection(target_db) as src_conn:
            dst_conn = sqlite3.connect(raw_path)
            try:
                with dst_conn:
                    src_conn.backup(dst_conn)
            finally:
                dst_conn.close()

        if encrypt:
            enc_path = raw_path + ".enc"
            try:
                with open(raw_path, "rb") as rf:
                    enc_data = encrypt_bytes(rf.read())
                with open(enc_path, "wb") as ef:
                    ef.write(enc_data)
                    ef.flush()
                    os.fsync(ef.fileno())
            finally:
                if raw_path and os.path.exists(raw_path):
                    try:
                        os.remove(raw_path)
                    except OSError:
                        pass
            final_path = enc_path
        else:
            final_path = raw_path

        # Mandatory post-backup verification before declaring success
        ok_verify, verify_msg = verify_sqlite_file(final_path)
        if not ok_verify:
            if final_path and os.path.exists(final_path):
                try:
                    os.remove(final_path)
                except OSError:
                    pass
            log_error("DB_BACKUP", "Generated backup failed integrity verification", verify_msg)
            return None

        backups = sorted(
            glob.glob(os.path.join(backup_dir, "mediavault_*.db"))
            + glob.glob(os.path.join(backup_dir, "mediavault_*.db.enc"))
        )
        while len(backups) > max_backups:
            oldest = backups.pop(0)
            if os.path.abspath(oldest) == os.path.abspath(final_path):
                continue
            try:
                os.remove(oldest)
            except OSError:
                pass
        return os.path.abspath(final_path)
    except Exception as e:
        for p in (raw_path, final_path):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        log_error("DB_BACKUP", "Could not create rolling backup", str(e))
        return None


def list_verified_backups():
    backup_dir = config.resolve_project_path(config.BACKUP_DIR)
    os.makedirs(backup_dir, exist_ok=True)
    files = sorted(
        glob.glob(os.path.join(backup_dir, "mediavault_*.db"))
        + glob.glob(os.path.join(backup_dir, "mediavault_*.db.enc")),
        reverse=True,
    )
    out = []
    for fpath in files:
        fname = os.path.basename(fpath)
        size_kb = round(os.path.getsize(fpath) / 1024.0, 1)
        mtime = datetime.fromtimestamp(os.path.getmtime(fpath)).strftime("%Y-%m-%d %H:%M:%S")
        ok, status_msg = verify_sqlite_file(fpath)
        out.append({
            "filename": fname,
            "size_kb": size_kb,
            "created_at": mtime,
            "verified": ok,
            "encrypted": fname.endswith(".enc"),
            "integrity": status_msg,
        })
    return out


def get_backup_bytes_for_download(backup_filename: str, decrypt_for_download: bool = False):
    """
    Returns (bytes_data, download_filename) for a backup in ./backups/.
    Encrypted download (.db.enc) is the default (decrypt_for_download=False).
    When decrypt_for_download=True, decrypts the archive or raises EncryptionKeyError.
    """
    backup_dir = config.resolve_project_path(config.BACKUP_DIR)
    safe_name = os.path.basename(str(backup_filename or ""))
    fpath = os.path.join(backup_dir, safe_name)
    if not safe_name.startswith("mediavault_") or not os.path.isfile(fpath):
        return None, None
    with open(fpath, "rb") as bf:
        raw = bf.read()
    if safe_name.endswith(".enc") and decrypt_for_download:
        dec = decrypt_bytes(raw)
        return dec, safe_name[:-4]
    return raw, safe_name


def restore_backup_file(backup_filename: str):
    """
    Restores either a plaintext .db or an encrypted .db.enc snapshot from ./backups/
    after verifying integrity and saving a verified pre-restore safety backup first.
    """
    backup_dir = config.resolve_project_path(config.BACKUP_DIR)
    safe_name = os.path.basename(str(backup_filename or ""))
    target_path = os.path.join(backup_dir, safe_name)
    if not safe_name.startswith("mediavault_") or not os.path.isfile(target_path):
        return False, "Backup file not found."

    ok, msg = verify_sqlite_file(target_path)
    if not ok:
        return False, f"Backup failed integrity check: {msg}"

    temp_dec_path = None
    with DB_LOCK:
        try:
            target_db = config.resolve_project_path(config.DB_FILE)
            if os.path.isfile(target_db) and os.path.getsize(target_db) > 0:
                pre_bak = create_rolling_backup(max_backups=10, label="prerestore", encrypt=True)
                if not pre_bak:
                    return False, "Refusing to restore because the pre-restore safety backup failed."

            src_db_path = target_path
            if target_path.endswith(".enc"):
                with open(target_path, "rb") as ef:
                    dec_bytes = decrypt_bytes(ef.read())
                fd, temp_dec_path = tempfile.mkstemp(suffix=".db")
                os.close(fd)
                with open(temp_dec_path, "wb") as tf:
                    tf.write(dec_bytes)
                src_db_path = temp_dec_path

            src_conn = sqlite3.connect(src_db_path)
            with get_db_connection(target_db) as dst_conn:
                dst_conn.execute("PRAGMA foreign_keys=OFF;")
                src_conn.backup(dst_conn)
                dst_conn.execute("PRAGMA foreign_keys=ON;")
            src_conn.close()

            from db import init_sqlite_db
            init_sqlite_db()
            return True, f"Successfully restored {safe_name} (pre-restore safety backup verified)."
        except Exception as e:
            log_error("DB_RESTORE", f"Failed restoring {safe_name}", str(e))
            return False, str(e)
        finally:
            if temp_dec_path and os.path.exists(temp_dec_path):
                try:
                    os.remove(temp_dec_path)
                except OSError:
                    pass


# ==============================================================================
# FIRST-RUN SETUP, ARGON2ID AUTH, THROTTLING & AUTHORITATIVE SESSIONS
# ==============================================================================
def is_first_run_setup_required() -> bool:
    """Returns True if no user accounts exist in SQLite yet."""
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        try:
            cur.execute("SELECT COUNT(*) FROM users")
            cnt = cur.fetchone()[0]
        except Exception:
            cnt = 0
        conn.close()
    return cnt == 0


def create_first_admin_user(username: str, password: str, ip_addr: str = "127.0.0.1"):
    """
    Creates the initial administrator account during first-time setup.
    Automatically rejects requests once any user account exists.
    """
    uname = str(username or "").strip()
    if not uname or len(uname) < 2 or len(uname) > 50:
        return None, "Username must be between 2 and 50 characters."
    ok_pw, pw_err = validate_password_strength(password)
    if not ok_pw:
        return None, pw_err

    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM users")
        if cur.fetchone()[0] > 0:
            conn.close()
            return None, "First-time setup is already completed and disabled."

        uid = "user-admin"
        pw_hash = hash_password_argon2id(password)
        now_iso = datetime.now(timezone.utc).isoformat()
        cur.execute("""
            INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, locked_until, share_list, created_at)
            VALUES (?, ?, ?, '', 'admin', 0, 0, '', 0, ?)
        """, (uid, uname, pw_hash, now_iso))
        conn.commit()
        conn.close()

    log_security_event(uid, uname, "FIRST_ADMIN_SETUP", ip_addr, "Initial administrator created")
    return authenticate_user(uname, password, ip_addr=ip_addr)


def _check_and_update_throttle(cur, key: str, now_ts: float, success: bool):
    cur.execute("SELECT attempts, locked_until_ts FROM login_throttles WHERE throttle_key = ?", (key,))
    row = cur.fetchone()
    if success:
        if row:
            cur.execute("DELETE FROM login_throttles WHERE throttle_key = ?", (key,))
        return True, 0

    attempts = (int(row[0]) if row else 0) + 1
    locked_until_ts = float(row[1]) if row else 0.0
    if attempts >= MAX_THROTTLE_ATTEMPTS:
        exponent = min(attempts - MAX_THROTTLE_ATTEMPTS, 5)
        wait_seconds = THROTTLE_BASE_SECONDS * (2 ** exponent)
        locked_until_ts = now_ts + wait_seconds
    cur.execute("""
        INSERT OR REPLACE INTO login_throttles (throttle_key, attempts, locked_until_ts, updated_at)
        VALUES (?, ?, ?, ?)
    """, (key, attempts, locked_until_ts, datetime.now(timezone.utc).isoformat()))
    rem_wait = max(0, int(locked_until_ts - now_ts))
    return (rem_wait == 0), rem_wait


def _is_throttled(cur, key: str, now_ts: float):
    cur.execute("SELECT locked_until_ts FROM login_throttles WHERE throttle_key = ?", (key,))
    row = cur.fetchone()
    if not row:
        return False, 0
    until_ts = float(row[0] or 0.0)
    if until_ts > now_ts:
        return True, max(1, int(until_ts - now_ts))
    return False, 0


def authenticate_user(username: str, password: str, ip_addr: str = "127.0.0.1", user_agent: str = ""):
    uname_clean = str(username or "").strip()
    now_ts = time.time()
    ip_key = f"ip:{ip_addr}"
    acct_key = f"acct:{uname_clean.lower()}"

    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        throttled_ip, wait_ip = _is_throttled(cur, ip_key, now_ts)
        throttled_acct, wait_acct = _is_throttled(cur, acct_key, now_ts)
        if throttled_ip or throttled_acct:
            conn.close()
            wait_sec = max(wait_ip, wait_acct)
            log_security_event("", uname_clean, "LOGIN_THROTTLED", ip_addr, f"Cooldown {wait_sec}s")
            return None, f"Too many login attempts. Please wait {wait_sec} seconds before trying again."

        cur.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (uname_clean,))
        user = cur.fetchone()
        if not user:
            _check_and_update_throttle(cur, ip_key, now_ts, success=False)
            _check_and_update_throttle(cur, acct_key, now_ts, success=False)
            conn.commit()
            conn.close()
            log_security_event("", uname_clean, "LOGIN_FAILED", ip_addr, "Unknown username")
            return None, "Invalid username or password."

        if user["is_locked"]:
            conn.close()
            log_security_event(user["id"], user["username"], "LOGIN_BLOCKED_ADMIN_LOCK", ip_addr, "Account locked by admin")
            return None, "This account has been locked by an administrator."

        is_valid, needs_rehash = verify_and_check_upgrade_password(
            password, user["password_hash"], user["salt"] or ""
        )
        if not is_valid:
            attempts = int(user["failed_attempts"] or 0) + 1
            cur.execute("UPDATE users SET failed_attempts = ? WHERE id = ?", (attempts, user["id"]))
            _, wait_a = _check_and_update_throttle(cur, acct_key, now_ts, success=False)
            _, wait_i = _check_and_update_throttle(cur, ip_key, now_ts, success=False)
            conn.commit()
            conn.close()
            log_security_event(user["id"], user["username"], "LOGIN_FAILED", ip_addr, f"Attempt {attempts}")
            wait_total = max(wait_a, wait_i)
            if wait_total > 0:
                return None, f"Too many failed attempts. Please wait {wait_total} seconds before retrying."
            return None, "Invalid username or password."

        _check_and_update_throttle(cur, acct_key, now_ts, success=True)
        _check_and_update_throttle(cur, ip_key, now_ts, success=True)

        # Transparently upgrade legacy PBKDF2 hash to Argon2id on login
        if needs_rehash:
            new_argon_hash = hash_password_argon2id(password)
            cur.execute(
                "UPDATE users SET password_hash = ?, salt = '', failed_attempts = 0, locked_until = '' WHERE id = ?",
                (new_argon_hash, user["id"]),
            )
            log_security_event(user["id"], user["username"], "PASSWORD_HASH_UPGRADED_ARGON2ID", ip_addr)
        else:
            cur.execute("UPDATE users SET failed_attempts = 0, locked_until = '' WHERE id = ?", (user["id"],))

        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()
        idle_cutoff = (now_dt - timedelta(seconds=_get_session_idle_seconds())).isoformat()
        cur.execute(
            "DELETE FROM sessions WHERE expires_at < ? OR (last_active_at != '' AND last_active_at < ?)",
            (now_iso, idle_cutoff),
        )

        token = secrets.token_urlsafe(32)
        csrf_token = secrets.token_urlsafe(32)
        expires = (now_dt + timedelta(seconds=_get_session_absolute_seconds())).isoformat()
        cur.execute("""
            INSERT INTO sessions (token, csrf_token, user_id, created_at, last_active_at, expires_at, ip_addr, user_agent)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (token, csrf_token, user["id"], now_iso, now_iso, expires, ip_addr, str(user_agent or "")[:200]))
        conn.commit()

        user_dict = {
            "id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "is_locked": bool(user["is_locked"]),
            "share_list": bool(user["share_list"]),
            "password_change_required": False,
        }
        conn.close()

    log_security_event(user_dict["id"], user_dict["username"], "LOGIN_SUCCESS", ip_addr, "Session created")
    return {"token": token, "csrf_token": csrf_token, "user": user_dict}, None


def get_user_by_session(token: str, update_activity: bool = True):
    """
    Authoritative SQLite session validation. Enforces both idle timeout
    (SESSION_IDLE_SECONDS) and absolute expiration (SESSION_ABSOLUTE_SECONDS).
    Invalid or malformed expiry timestamps cause immediate rejection and revocation.
    """
    if not token:
        return None
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    idle_cutoff_dt = now_dt - timedelta(seconds=_get_session_idle_seconds())

    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT u.id, u.username, u.role, u.is_locked, u.share_list,
                   s.csrf_token, s.created_at, s.last_active_at, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
        """, (token,))
        row = cur.fetchone()
        if not row:
            conn.close()
            return None

        if row["is_locked"]:
            cur.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
            conn.commit()
            conn.close()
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
            cur.execute("DELETE FROM sessions WHERE token = ?", (token,))
            conn.commit()
            conn.close()
            return None

        csrf_tok = row["csrf_token"] or ""
        if not csrf_tok:
            csrf_tok = secrets.token_urlsafe(32)
            cur.execute("UPDATE sessions SET csrf_token = ?, last_active_at = ? WHERE token = ?", (csrf_tok, now_iso, token))
            conn.commit()
        elif update_activity:
            cur.execute("UPDATE sessions SET last_active_at = ? WHERE token = ?", (now_iso, token))
            conn.commit()

        res = {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "is_locked": bool(row["is_locked"]),
            "share_list": bool(row["share_list"]),
            "csrf_token": csrf_tok,
        }
        conn.close()
        return res


def verify_csrf_token(session_token: str, provided_csrf: str) -> bool:
    """Verifies that provided_csrf matches the active session's CSRF token."""
    if not session_token or not provided_csrf:
        return False
    user = get_user_by_session(session_token, update_activity=False)
    if not user or not user.get("csrf_token"):
        return False
    return secrets.compare_digest(str(user["csrf_token"]), str(provided_csrf))


def revoke_session(token: str):
    if not token:
        return
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        conn.close()


def revoke_all_user_sessions(user_id: str, except_token: str = None):
    if not user_id:
        return
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        if except_token:
            cur.execute("DELETE FROM sessions WHERE user_id = ? AND token != ?", (user_id, except_token))
        else:
            cur.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()


def invalidate_session_cache(user_id: str = None, token: str = None):
    if token:
        revoke_session(token)
    elif user_id:
        revoke_all_user_sessions(user_id)


# ==============================================================================
# PERSISTENT SINGLE-USE OAUTH STATE MANAGEMENT (ATOMIC MULTI-WORKER SAFE)
# ==============================================================================
def create_oauth_state(user_id: str, provider: str, redirect_uri: str, ttl_seconds: int = 900):
    state = f"{provider}_{secrets.token_urlsafe(24)}"
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("utf-8")
    now_dt = datetime.now(timezone.utc)
    expires_iso = (now_dt + timedelta(seconds=ttl_seconds)).isoformat()

    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM oauth_states WHERE expires_at < ? OR used = 1", (now_dt.isoformat(),))
        cur.execute("""
            INSERT INTO oauth_states (state, user_id, provider, verifier, redirect_uri, created_at, expires_at, used)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0)
        """, (state, user_id, provider.lower(), verifier, redirect_uri, now_dt.isoformat(), expires_iso))
        conn.commit()
        conn.close()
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
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("BEGIN IMMEDIATE;")
        cur.execute("SELECT * FROM oauth_states WHERE state = ?", (clean_state,))
        row = cur.fetchone()
        if not row:
            conn.rollback()
            conn.close()
            return None, "Invalid or unrecognized OAuth state parameter."

        if row["used"]:
            conn.rollback()
            conn.close()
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
            conn.close()
            return None, "OAuth state token has expired or is invalid. Please try connecting again."

        if expected_provider and row["provider"].lower() != expected_provider.lower():
            conn.rollback()
            conn.close()
            return None, "OAuth provider mismatch for state parameter."

        cur.execute(
            "UPDATE oauth_states SET used = 1 WHERE state = ? AND used = 0 AND expires_at > ?",
            (clean_state, now_iso),
        )
        if cur.rowcount != 1:
            conn.rollback()
            conn.close()
            return None, "OAuth state token has already been consumed."

        conn.commit()
        info = {
            "user_id": row["user_id"],
            "provider": row["provider"],
            "verifier": row["verifier"],
            "redirect_uri": row["redirect_uri"],
        }
        conn.close()
        return info, None


# ==============================================================================
# ENCRYPTED USER SETTINGS & SERVER OAUTH CREDENTIALS AT REST (WITH SECRET MASKING)
# ==============================================================================
def get_server_oauth_config(include_secrets: bool = True):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM server_oauth_config")
        raw_rows = cur.fetchall()
        conn.close()

    res = {}
    for k, v in raw_rows:
        res[k] = decrypt_secret(v) if _is_sensitive_key(k) else (v or "")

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
        conn = get_db_connection()
        cur = conn.cursor()
        for k, v in (data or {}).items():
            if k in DEFAULT_SERVER_OAUTH and v is not None:
                clean_v = str(v).strip()
                if _is_sensitive_key(k):
                    if not clean_v:
                        if data.get(f"clear_{k}"):
                            cur.execute("INSERT OR REPLACE INTO server_oauth_config (key, value) VALUES (?, '')", (k,))
                        continue
                    stored_v = encrypt_secret(clean_v)
                else:
                    stored_v = clean_v
                cur.execute(
                    "INSERT OR REPLACE INTO server_oauth_config (key, value) VALUES (?, ?)",
                    (k, stored_v),
                )
        conn.commit()
        conn.close()


def get_user_settings(user_id: str, include_secrets: bool = True):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM user_settings WHERE user_id = ?", (user_id,))
        raw_rows = cur.fetchall()
        conn.close()

    res = {}
    for k, v in raw_rows:
        res[k] = decrypt_secret(v) if _is_sensitive_key(k) else (v or "")

    if not include_secrets:
        public_res = {k: v for k, v in res.items() if not _is_sensitive_key(k)}
        for prov in ("anilist", "mal", "simkl", "trakt"):
            public_res[f"{prov}_connected"] = bool(res.get(f"{prov}_access_token"))
        return public_res
    return res


def get_user_settings_public(user_id: str):
    """Returns non-sensitive user settings plus boolean <provider>_connected indicators."""
    return get_user_settings(user_id, include_secrets=False)


def update_user_settings(user_id: str, data: dict):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        for k, v in (data or {}).items():
            if v is not None:
                clean_v = str(v).strip()
                stored_v = encrypt_secret(clean_v) if (_is_sensitive_key(k) and clean_v) else clean_v
                cur.execute(
                    "INSERT OR REPLACE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
                    (user_id, str(k), stored_v),
                )
        conn.commit()
        conn.close()


def delete_user_setting(user_id: str, key: str):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_settings WHERE user_id = ? AND key = ?", (user_id, key))
        conn.commit()
        conn.close()


def rotate_all_encrypted_db_secrets(include_backups: bool = True):
    """
    Re-encrypts all enc:v1: secrets in user_settings and server_oauth_config
    under the current primary key using MultiFernet.rotate(), and also re-encrypts
    retained encrypted backup files (mediavault_*.db.enc) in BACKUP_DIR so older
    backups remain recoverable after key rotation.
    """
    rotated_count = 0
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT user_id, key, value FROM user_settings")
        for uid, k, v in cur.fetchall():
            if v and _is_sensitive_key(k):
                new_cipher = rotate_secret_ciphertext(v)
                cur.execute(
                    "UPDATE user_settings SET value = ? WHERE user_id = ? AND key = ?",
                    (new_cipher, uid, k),
                )
                rotated_count += 1

        cur.execute("SELECT key, value FROM server_oauth_config")
        for k, v in cur.fetchall():
            if v and _is_sensitive_key(k):
                new_cipher = rotate_secret_ciphertext(k_val := v)
                cur.execute(
                    "UPDATE server_oauth_config SET value = ? WHERE key = ?",
                    (new_cipher, k),
                )
                rotated_count += 1
        conn.commit()
        conn.close()


        if include_backups:
                backup_dir = config.resolve_project_path(config.BACKUP_DIR)
                if os.path.isdir(backup_dir):
                    for enc_fpath in sorted(glob.glob(os.path.join(backup_dir, "mediavault_*.db.enc"))):
                        # Must end with .enc so verify_sqlite_file() decrypts before PRAGMA integrity_check
                        tmp_fpath = enc_fpath + ".rot_tmp.enc"
                        try:
                            with open(enc_fpath, "rb") as bf:
                                raw_enc = bf.read()
                            rotated_enc = rotate_encrypted_bytes(raw_enc)
                            with open(tmp_fpath, "wb") as tf:
                                tf.write(rotated_enc)
                                tf.flush()
                                os.fsync(tf.fileno())
                            ok, msg = verify_sqlite_file(tmp_fpath)
                            if not ok:
                                raise EncryptionKeyError(
                                    f"Rotated backup '{os.path.basename(enc_fpath)}' failed verification: {msg}"
                                )
                            os.replace(tmp_fpath, enc_fpath)
                            rotated_count += 1
                        finally:
                            if os.path.exists(tmp_fpath):
                                try:
                                    os.remove(tmp_fpath)
                                except OSError:
                                    pass
    return rotated_count


def list_all_users_for_admin():
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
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
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows


def list_shared_users(exclude_user_id: str):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT u.id, u.username,
                   COALESCE(SUM(CASE WHEN m.is_shared = 1 AND m.is_trashed = 0 THEN 1 ELSE 0 END), 0) AS item_count
            FROM users u
            LEFT JOIN media m ON m.user_id = u.id
            WHERE u.share_list = 1 AND u.is_locked = 0 AND u.id != ?
            GROUP BY u.id
            ORDER BY u.username ASC
        """, (exclude_user_id,))
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows