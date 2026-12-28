# ==============================================================================
# MediaVault Pro v5.2 — Multi-User SQLite Database, Session Cache & Error Logger
# ==============================================================================
# [DEV NOTE - Architecture]:
# In a full-stack web app (and when you later upgrade the frontend to React),
# this file is your "Data Access Layer" (DAL). Neither the UI nor the HTTP router
# writes raw SQL directly; instead, they call clean helper functions here.
# ==============================================================================

import os
import re
import glob
import json
import time
import sqlite3
import secrets
import hashlib
import threading
import traceback
from datetime import datetime, timedelta, timezone

DB_FILE = "mediavault.db"
BACKUP_DIR = "backups"
LOG_DIR = "logs"
ERROR_LOG_FILE = os.path.join(LOG_DIR, "mediavault_errors.log")
MAX_FAILED_LOGINS = 5

# Re-entrant lock prevents deadlocks when one DB function calls another DB helper
DB_LOCK = threading.RLock()

# [DEV NOTE - In-Memory Session Cache]:
# Caches validated session tokens in RAM for 5 minutes (300s), strictly keyed
# by token and isolated per user.
SESSION_CACHE = {}
SESSION_CACHE_TTL = 300  # seconds

DEFAULT_MAL_CLIENT_ID = "REDACTED_MAL_CLIENT_ID"

# Default App-Level OAuth Config (Admin can update these once in the UI for all users)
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


# ==============================================================================
# SECRET REDACTION & SILENT ERROR LOGGING (NO CONSOLE KEY LEAKS)
# ==============================================================================
_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r'("(?:access_token|refresh_token|client_secret|password|token|secret)"\s*:\s*")[^"]+(")', re.IGNORECASE),
    re.compile(r"((?:access_token|refresh_token|client_secret|password|session)=)[^&\s]+", re.IGNORECASE),
]


def redact_secrets(text):
    """Strips OAuth tokens, passwords, and API secrets from any log string."""
    if not text:
        return ""
    cleaned = str(text)
    cleaned = _SECRET_PATTERNS[0].sub(r"\1[REDACTED_TOKEN]", cleaned)
    cleaned = _SECRET_PATTERNS[1].sub(r"\1[REDACTED]\2", cleaned)
    cleaned = _SECRET_PATTERNS[2].sub(r"\1[REDACTED]", cleaned)
    return cleaned


def log_error(source, message, details="", user_id=""):
    """
    Silently records errors to ./logs/mediavault_errors.log and the SQLite
    error_logs table with automatic secret redaction, avoiding console dumps.
    """
    safe_source = redact_secrets(source)[:120]
    safe_msg = redact_secrets(message)[:500]
    safe_details = redact_secrets(details or traceback.format_exc())[:2000]
    if "NoneType: None" in safe_details:
        safe_details = ""
    now_iso = datetime.now(timezone.utc).isoformat()

    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(ERROR_LOG_FILE, "a", encoding="utf-8") as f:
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
    """Returns recent redacted application error logs for the Admin panel."""
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM error_logs ORDER BY id DESC LIMIT ?", (int(limit),))
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows


def clear_error_logs():
    """Clears stored error logs from SQLite and truncates the log file."""
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM error_logs")
        conn.commit()
        conn.close()
    try:
        if os.path.exists(ERROR_LOG_FILE):
            open(ERROR_LOG_FILE, "w", encoding="utf-8").close()
    except Exception:
        pass


# ==============================================================================
# CORE SQLITE CONNECTION & ROLLING BACKUPS
# ==============================================================================
def get_db_connection():
    """Opens a SQLite connection with WAL mode and a 15-second busy timeout."""
    conn = sqlite3.connect(DB_FILE, timeout=15.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


def hash_password(password, salt=None):
    """Salted PBKDF2-HMAC-SHA256 (100,000 iterations)."""
    if not salt:
        salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000
    ).hex()
    return pw_hash, salt


def create_rolling_backup(max_backups=5):
    """Snapshots mediavault.db into ./backups/ keeping the latest N files."""
    if not os.path.exists(DB_FILE):
        return None
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = os.path.join(BACKUP_DIR, f"mediavault_{stamp}.db")
        with get_db_connection() as src_conn:
            dst_conn = sqlite3.connect(backup_path)
            with dst_conn:
                src_conn.backup(dst_conn)
            dst_conn.close()

        backups = sorted(glob.glob(os.path.join(BACKUP_DIR, "mediavault_*.db")))
        while len(backups) > max_backups:
            oldest = backups.pop(0)
            try:
                os.remove(oldest)
            except OSError:
                pass
        return os.path.abspath(backup_path)
    except Exception as e:
        log_error("DB_BACKUP", "Could not create rolling backup", str(e))
        return None


def init_sqlite_db():
    """
    Initializes multi-user SQLite tables and non-destructively migrates existing
    databases. Checks if ANY admin role exists before creating default 'admin',
    so renaming your admin username persists cleanly across restarts.
    """
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()

        # 1. Users Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                salt TEXT NOT NULL,
                role TEXT DEFAULT 'user',
                is_locked INTEGER DEFAULT 0,
                failed_attempts INTEGER DEFAULT 0,
                share_list INTEGER DEFAULT 0,
                created_at TEXT
            )
        """)

        # 2. Sessions Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
        """)

        # 3. Per-User Settings Table (Stores each user's OAuth tokens & preferences)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT,
                PRIMARY KEY (user_id, key)
            )
        """)

        # 4. Server-Wide OAuth App Config Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS server_oauth_config (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        for k, v in DEFAULT_SERVER_OAUTH.items():
            cur.execute(
                "INSERT OR IGNORE INTO server_oauth_config (key, value) VALUES (?, ?)",
                (k, v),
            )

        # Ensure at least one 'admin' role account exists (allows renaming 'admin' to your own name!)
        cur.execute("SELECT id FROM users WHERE role = 'admin' OR id = 'user-admin' LIMIT 1")
        admin_row = cur.fetchone()
        if not admin_row:
            pw_hash, salt = hash_password("admin123")
            cur.execute("""
                INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, share_list, created_at)
                VALUES (?, ?, ?, ?, 'admin', 0, 0, 0, ?)
            """, ("user-admin", "admin", pw_hash, salt, datetime.now(timezone.utc).isoformat()))
            print("[Multi-User Init] Created initial admin user -> username: admin | password: admin123")

        # 5. Media Table & Non-Destructive Schema Migrations
        cur.execute("""
            CREATE TABLE IF NOT EXISTS media (
                user_id TEXT NOT NULL,
                id TEXT NOT NULL,
                type TEXT,
                anilistId INTEGER,
                malId INTEGER,
                simklId INTEGER,
                traktId INTEGER,
                tmdbId INTEGER,
                imdbId TEXT,
                title TEXT,
                altTitles TEXT,
                thumbnail TEXT,
                status TEXT,
                progress INTEGER DEFAULT 0,
                total INTEGER DEFAULT 0,
                score INTEGER DEFAULT 0,
                notes TEXT DEFAULT '',
                genres TEXT,
                custom_tags TEXT,
                links TEXT,
                description TEXT,
                is_shared INTEGER DEFAULT 0,
                release_status TEXT DEFAULT '',
                next_airing_ep INTEGER DEFAULT 0,
                next_airing_at INTEGER DEFAULT 0,
                airing_day TEXT DEFAULT '',
                season_year INTEGER DEFAULT 0,
                sequel_alert TEXT DEFAULT '',
                updated_at TEXT DEFAULT '',
                PRIMARY KEY (user_id, id)
            )
        """)

        cur.execute("PRAGMA table_info(media)")
        existing_cols = [r[1] for r in cur.fetchall()]
        new_columns = [
            ("is_shared", "INTEGER DEFAULT 0"),
            ("simklId", "INTEGER"),
            ("traktId", "INTEGER"),
            ("tmdbId", "INTEGER"),
            ("imdbId", "TEXT"),
            ("score", "INTEGER DEFAULT 0"),
            ("notes", "TEXT DEFAULT ''"),
            ("custom_tags", "TEXT DEFAULT '[]'"),
            ("release_status", "TEXT DEFAULT ''"),
            ("next_airing_ep", "INTEGER DEFAULT 0"),
            ("next_airing_at", "INTEGER DEFAULT 0"),
            ("airing_day", "TEXT DEFAULT ''"),
            ("season_year", "INTEGER DEFAULT 0"),
            ("sequel_alert", "TEXT DEFAULT ''"),
            ("updated_at", "TEXT DEFAULT ''"),
        ]
        for col_name, col_type in new_columns:
            if col_name not in existing_cols:
                cur.execute(f"ALTER TABLE media ADD COLUMN {col_name} {col_type}")

        # 6. Centralized Local Metadata Catalog Table (Shared Across All Users)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS catalog_cache (
                catalog_key TEXT PRIMARY KEY,
                type TEXT,
                anilistId INTEGER,
                malId INTEGER,
                simklId INTEGER,
                traktId INTEGER,
                tmdbId INTEGER,
                imdbId TEXT,
                title TEXT,
                altTitles TEXT,
                thumbnail TEXT,
                total INTEGER DEFAULT 0,
                genres TEXT,
                description TEXT,
                release_status TEXT DEFAULT '',
                next_airing_ep INTEGER DEFAULT 0,
                next_airing_at INTEGER DEFAULT 0,
                airing_day TEXT DEFAULT '',
                season_year INTEGER DEFAULT 0,
                mean_score INTEGER DEFAULT 0,
                relations_json TEXT DEFAULT '[]',
                cached_at TEXT
            )
        """)

        # 7. Security & Audit Logs Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS security_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                user_id TEXT,
                username TEXT,
                action TEXT NOT NULL,
                ip_addr TEXT,
                details TEXT
            )
        """)

        # 8. Redacted Application Error Logs Table (Replaces Console Dumps)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS error_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                user_id TEXT,
                source TEXT NOT NULL,
                message TEXT NOT NULL,
                details TEXT
            )
        """)

        # 9. Per-User Perishable App & Sync Notifications Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_notifications (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                badge TEXT DEFAULT 'SYNC',
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                thumbnail TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)

        # 10. Per-User Checked / Dismissed Season Reminders Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS dismissed_reminders (
                user_id TEXT NOT NULL,
                reminder_key TEXT NOT NULL,
                action TEXT DEFAULT 'checked',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, reminder_key)
            )
        """)

        conn.commit()
        conn.close()


# ==============================================================================
# PER-USER APP NOTIFICATIONS & SEASON REMINDER STATE
# ==============================================================================
def add_user_notification(user_id, title, message, badge="SYNC", thumbnail=""):
    """Adds a perishable system/sync notification to a specific user's inbox."""
    if not user_id or not title:
        return None
    notif_id = f"notif-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO user_notifications (id, user_id, badge, title, message, thumbnail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (notif_id, user_id, str(badge).upper(), str(title), str(message), str(thumbnail or ""), now_str))
            cur.execute("""
                DELETE FROM user_notifications
                WHERE user_id = ? AND id NOT IN (
                    SELECT id FROM user_notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 100
                )
            """, (user_id, user_id))
            conn.commit()
            conn.close()
        except Exception as e:
            log_error("USER_NOTIF", "Failed to save notification", str(e), user_id=user_id)
    return notif_id


def get_user_notifications(user_id, limit=50):
    """Returns perishable app/sync notifications strictly for the logged-in user."""
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT id, badge, title, message, thumbnail, created_at AS timestamp
            FROM user_notifications
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT ?
        """, (user_id, int(limit)))
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows


def delete_user_notification(user_id, notif_id):
    """Deletes a single app notification belonging to user_id."""
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_notifications WHERE user_id = ? AND id = ?", (user_id, notif_id))
        conn.commit()
        conn.close()


def clear_user_notifications(user_id):
    """Clears all perishable app notifications for user_id."""
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_notifications WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()


def mark_reminder_action(user_id, reminder_key, action="checked"):
    """
    Records that a user either 'checked' (viewed online / acknowledged, removing
    the +Add button) or 'dismissed' (closed completely) a season reminder.
    """
    if not user_id or not reminder_key:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        if action == "reset":
            cur.execute("DELETE FROM dismissed_reminders WHERE user_id = ? AND reminder_key = ?", (user_id, reminder_key))
        else:
            cur.execute("""
                INSERT OR REPLACE INTO dismissed_reminders (user_id, reminder_key, action, updated_at)
                VALUES (?, ?, ?, ?)
            """, (user_id, str(reminder_key), str(action), now_iso))
        conn.commit()
        conn.close()


def get_user_reminder_states(user_id):
    """Returns a dict { reminder_key: action } ('checked' or 'dismissed') for user_id."""
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT reminder_key, action FROM dismissed_reminders WHERE user_id = ?", (user_id,))
        res = {r[0]: r[1] for r in cur.fetchall()}
        conn.close()
    return res


# ==============================================================================
# SECURITY AUDIT LOGGING
# ==============================================================================
def log_security_event(user_id, username, action, ip_addr="127.0.0.1", details=""):
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO security_logs (timestamp, user_id, username, action, ip_addr, details)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (datetime.now(timezone.utc).isoformat(), user_id or "", username or "", action, ip_addr, redact_secrets(details)))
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
        cur.execute("SELECT COUNT(*) FROM sessions")
        active_sessions = cur.fetchone()[0]
        conn.close()
    return {
        "logs": rows,
        "active_sessions": active_sessions,
        "cached_sessions": len(SESSION_CACHE),
    }


# ==============================================================================
# SERVER-LEVEL OAUTH APP CREDENTIALS (SHARED BY ALL USERS)
# ==============================================================================
def get_server_oauth_config():
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM server_oauth_config")
        res = {k: v for k, v in cur.fetchall()}
        conn.close()
    for k, v in DEFAULT_SERVER_OAUTH.items():
        if not res.get(k) and v:
            res[k] = v
    return res


def update_server_oauth_config(data):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        for k, v in data.items():
            if k in DEFAULT_SERVER_OAUTH and v is not None:
                cur.execute(
                    "INSERT OR REPLACE INTO server_oauth_config (key, value) VALUES (?, ?)",
                    (k, str(v).strip()),
                )
        conn.commit()
        conn.close()


# ==============================================================================
# USER AUTHENTICATION, IN-MEMORY SESSION CACHING & SHARING QUERIES
# ==============================================================================
def invalidate_session_cache(user_id=None, token=None):
    """Purges a specific token or all tokens for a given user_id from RAM cache."""
    with DB_LOCK:
        if token:
            SESSION_CACHE.pop(token, None)
        if user_id:
            to_remove = [t for t, v in SESSION_CACHE.items() if v.get("user", {}).get("id") == user_id]
            for t in to_remove:
                SESSION_CACHE.pop(t, None)


def authenticate_user(username, password, ip_addr="127.0.0.1"):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username.strip(),))
        user = cur.fetchone()
        if not user:
            conn.close()
            log_security_event("", username, "LOGIN_FAILED", ip_addr, "Unknown username")
            return None, "Invalid username or password."

        if user["is_locked"]:
            conn.close()
            log_security_event(user["id"], user["username"], "LOGIN_BLOCKED_LOCKED", ip_addr, "Account locked")
            return None, "This account is locked. Please contact an administrator to unlock it."

        pw_hash, _ = hash_password(password, user["salt"])
        if not secrets.compare_digest(pw_hash, user["password_hash"]):
            attempts = int(user["failed_attempts"] or 0) + 1
            lock_now = 1 if (attempts >= MAX_FAILED_LOGINS and user["role"] != "admin") else int(user["is_locked"])
            cur.execute(
                "UPDATE users SET failed_attempts = ?, is_locked = ? WHERE id = ?",
                (attempts, lock_now, user["id"]),
            )
            conn.commit()
            conn.close()
            log_security_event(user["id"], user["username"], "LOGIN_FAILED", ip_addr, f"Attempt {attempts}")
            if lock_now:
                invalidate_session_cache(user_id=user["id"])
                return None, f"Account locked after {MAX_FAILED_LOGINS} failed attempts. Ask admin to unlock."
            remaining = max(1, MAX_FAILED_LOGINS - attempts)
            return None, f"Invalid password ({remaining} attempt(s) left before lock)."

        cur.execute("UPDATE users SET failed_attempts = 0 WHERE id = ?", (user["id"],))
        now_iso = datetime.now(timezone.utc).isoformat()
        cur.execute("DELETE FROM sessions WHERE expires_at < ?", (now_iso,))

        token = secrets.token_urlsafe(32)
        expires = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        cur.execute(
            "INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)",
            (token, user["id"], expires),
        )
        conn.commit()
        user_dict = {
            "id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "is_locked": bool(user["is_locked"]),
            "share_list": bool(user["share_list"]),
        }
        conn.close()

        SESSION_CACHE[token] = {
            "user": dict(user_dict),
            "expires_at": expires,
            "cached_at": time.time(),
        }
        log_security_event(user_dict["id"], user_dict["username"], "LOGIN_SUCCESS", ip_addr, "Session started & cached")
        return {"token": token, "user": user_dict}, None


def get_user_by_session(token):
    """
    Resolves an X-Session-Token to a user object. Checks the thread-safe
    in-memory SESSION_CACHE first before falling back to SQLite.
    """
    if not token:
        return None

    now_ts = time.time()
    with DB_LOCK:
        cached = SESSION_CACHE.get(token)
        if cached and (now_ts - cached.get("cached_at", 0)) < SESSION_CACHE_TTL:
            return dict(cached["user"])

        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT u.id, u.username, u.role, u.is_locked, u.share_list, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
        """, (token,))
        row = cur.fetchone()
        if not row:
            conn.close()
            SESSION_CACHE.pop(token, None)
            return None
        if row["is_locked"]:
            cur.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
            conn.commit()
            conn.close()
            invalidate_session_cache(user_id=row["id"])
            return None
        try:
            if datetime.fromisoformat(row["expires_at"]) < datetime.now(timezone.utc):
                cur.execute("DELETE FROM sessions WHERE token = ?", (token,))
                conn.commit()
                conn.close()
                SESSION_CACHE.pop(token, None)
                return None
        except Exception:
            pass
        res = {
            "id": row["id"],
            "username": row["username"],
            "role": row["role"],
            "is_locked": bool(row["is_locked"]),
            "share_list": bool(row["share_list"]),
        }
        conn.close()
        SESSION_CACHE[token] = {
            "user": dict(res),
            "expires_at": row["expires_at"],
            "cached_at": now_ts,
        }
        return res


def revoke_session(token):
    if not token:
        return
    with DB_LOCK:
        SESSION_CACHE.pop(token, None)
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        conn.close()


def list_all_users_for_admin():
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT u.id, u.username, u.role, u.is_locked, u.failed_attempts, u.share_list, u.created_at,
                   COUNT(m.id) AS item_count,
                   COALESCE(SUM(CASE WHEN m.is_shared = 1 THEN 1 ELSE 0 END), 0) AS shared_item_count
            FROM users u
            LEFT JOIN media m ON m.user_id = u.id
            GROUP BY u.id
            ORDER BY u.created_at ASC
        """)
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows


def list_shared_users(exclude_user_id):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT u.id, u.username,
                   COALESCE(SUM(CASE WHEN m.is_shared = 1 THEN 1 ELSE 0 END), 0) AS item_count
            FROM users u
            LEFT JOIN media m ON m.user_id = u.id
            WHERE u.share_list = 1 AND u.is_locked = 0 AND u.id != ?
            GROUP BY u.id
            ORDER BY u.username ASC
        """, (exclude_user_id,))
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows


# ==============================================================================
# PER-USER MEDIA, AUTO-REPAIR DEDUPLICATION & SETTINGS CRUD
# ==============================================================================
def _normalize_title(title):
    if not title:
        return ""
    return re.sub(r"[^a-z0-9]+", "", str(title).lower())


def _parse_json_list(raw_val):
    if isinstance(raw_val, list):
        return raw_val
    if not raw_val:
        return []
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def get_all_items(user_id, shared_only=False):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        if shared_only:
            cur.execute("SELECT * FROM media WHERE user_id = ? AND is_shared = 1", (user_id,))
        else:
            cur.execute("SELECT * FROM media WHERE user_id = ?", (user_id,))
        rows = cur.fetchall()
        conn.close()
    items = []
    for r in rows:
        d = dict(r)
        d["genres"] = _parse_json_list(d.get("genres"))
        d["custom_tags"] = _parse_json_list(d.get("custom_tags"))
        d["is_shared"] = bool(d.get("is_shared", 0))
        d["score"] = int(d.get("score") or 0)
        d["notes"] = d.get("notes") or ""
        items.append(d)
    return items


def save_item(user_id, item):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        _upsert_item_cursor(cur, user_id, item)
        conn.commit()
        conn.close()


def save_items_batch(user_id, items):
    if not items:
        return
    with DB_LOCK:
        create_rolling_backup()
        conn = get_db_connection()
        cur = conn.cursor()
        for item in items:
            _upsert_item_cursor(cur, user_id, item)
        conn.commit()
        conn.close()


def _upsert_item_cursor(cur, user_id, item):
    genres_json = json.dumps(_parse_json_list(item.get("genres")))
    tags_json = json.dumps(_parse_json_list(item.get("custom_tags")))
    is_shared_val = 1 if item.get("is_shared") else 0
    now_iso = datetime.now(timezone.utc).isoformat()

    next_ep = int(item.get("next_airing_ep") or 0)
    next_at = int(item.get("next_airing_at") or 0)
    airing_day = item.get("airing_day") or ""
    if next_at > 0 and not airing_day:
        try:
            airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
        except Exception:
            airing_day = ""

    cur.execute("""
        INSERT OR REPLACE INTO media (
            user_id, id, type, anilistId, malId, simklId, traktId, tmdbId, imdbId,
            title, altTitles, thumbnail, status, progress, total, score, notes,
            genres, custom_tags, links, description, is_shared,
            release_status, next_airing_ep, next_airing_at, airing_day, season_year, sequel_alert, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        str(item.get("id") or f"item-{secrets.token_hex(4)}"),
        item.get("type", "manga"),
        int(item["anilistId"]) if item.get("anilistId") else None,
        int(item["malId"]) if item.get("malId") else None,
        int(item["simklId"]) if item.get("simklId") else None,
        int(item["traktId"]) if item.get("traktId") else None,
        int(item["tmdbId"]) if item.get("tmdbId") else None,
        str(item["imdbId"]).strip() if item.get("imdbId") else None,
        item.get("title", ""),
        item.get("altTitles", ""),
        item.get("thumbnail", ""),
        item.get("status", "Reading"),
        int(item.get("progress") or 0),
        int(item.get("total") or 0),
        int(item.get("score") or 0),
        str(item.get("notes") or ""),
        genres_json,
        tags_json,
        item.get("links", ""),
        item.get("description", ""),
        is_shared_val,
        item.get("release_status") or "",
        next_ep,
        next_at,
        airing_day,
        int(item.get("season_year") or 0),
        item.get("sequel_alert") or "",
        now_iso,
    ))


def deduplicate_user_vault(user_id):
    """
    [DEV NOTE - Cross-Provider Deduplication & Misclassified Anime Auto-Repair]:
    1. Automatically repairs any 'tv' item that has an anilistId, malId, or 'Anime'
       genre back into the 'anime' category.
    2. Merges duplicate items across providers (AniList, MAL, Simkl, Trakt).
    """
    items = get_all_items(user_id)
    if not items:
        return 0

    repaired_count = 0
    for item in items:
        genres_lower = [str(g).lower() for g in (item.get("genres") or [])]
        if item.get("type") == "tv" and (
            item.get("anilistId")
            or item.get("malId")
            or "anime" in genres_lower
            or "donghua" in genres_lower
        ):
            item["type"] = "anime"
            repaired_count += 1

    merged_list = []
    removed_ids = []

    for item in items:
        norm_t = _normalize_title(item.get("title"))
        match = None
        for cand in merged_list:
            # Allow merging if types match OR if one was 'anime' and the other was 'tv' with a matching ID/title
            compatible_types = (cand.get("type") == item.get("type")) or (
                {cand.get("type"), item.get("type")} == {"anime", "tv"}
            )
            if not compatible_types:
                continue
            same_id = (
                (item.get("anilistId") and cand.get("anilistId") == item.get("anilistId"))
                or (item.get("malId") and cand.get("malId") == item.get("malId"))
                or (item.get("simklId") and cand.get("simklId") == item.get("simklId"))
                or (item.get("traktId") and cand.get("traktId") == item.get("traktId"))
                or (item.get("tmdbId") and cand.get("tmdbId") == item.get("tmdbId"))
                or (item.get("imdbId") and cand.get("imdbId") == item.get("imdbId"))
            )
            same_title = bool(norm_t and norm_t == _normalize_title(cand.get("title")) and cand.get("type") == item.get("type"))
            if same_id or same_title:
                match = cand
                break

        if not match:
            merged_list.append(dict(item))
        else:
            removed_ids.append(item["id"])
            if item.get("type") == "anime" and match.get("type") == "tv":
                match["type"] = "anime"
            for k in ["anilistId", "malId", "simklId", "traktId", "tmdbId", "imdbId", "thumbnail", "description", "links", "release_status", "airing_day", "sequel_alert", "notes"]:
                if not match.get(k) and item.get(k):
                    match[k] = item[k]
            match["progress"] = max(int(match.get("progress") or 0), int(item.get("progress") or 0))
            match["total"] = max(int(match.get("total") or 0), int(item.get("total") or 0))
            match["score"] = max(int(match.get("score") or 0), int(item.get("score") or 0))
            match["next_airing_ep"] = item.get("next_airing_ep") or match.get("next_airing_ep") or 0
            match["next_airing_at"] = item.get("next_airing_at") or match.get("next_airing_at") or 0
            match["season_year"] = item.get("season_year") or match.get("season_year") or 0
            match["is_shared"] = bool(match.get("is_shared") or item.get("is_shared"))

            alts = set(
                [p.strip() for p in (match.get("altTitles") or "").split("|") if p.strip()]
                + [p.strip() for p in (item.get("altTitles") or "").split("|") if p.strip()]
            )
            if item.get("title") and item["title"].lower() != match.get("title", "").lower():
                alts.add(item["title"])
            match["altTitles"] = " | ".join(sorted(alts))

            match["genres"] = sorted(list(set((match.get("genres") or []) + (item.get("genres") or []))))
            match["custom_tags"] = sorted(list(set((match.get("custom_tags") or []) + (item.get("custom_tags") or []))))

    if not removed_ids and repaired_count == 0:
        return 0

    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        for rid in removed_ids:
            cur.execute("DELETE FROM media WHERE user_id = ? AND id = ?", (user_id, rid))
        for m in merged_list:
            _upsert_item_cursor(cur, user_id, m)
        conn.commit()
        conn.close()

    return len(removed_ids) + repaired_count


def update_items_sharing(user_id, mode, status_filter=None, item_id=None, is_shared=False):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        if mode == "single" and item_id:
            cur.execute(
                "UPDATE media SET is_shared = ? WHERE user_id = ? AND id = ?",
                (1 if is_shared else 0, user_id, item_id),
            )
        elif mode == "all":
            cur.execute("UPDATE media SET is_shared = 1 WHERE user_id = ?", (user_id,))
        elif mode == "none":
            cur.execute("UPDATE media SET is_shared = 0 WHERE user_id = ?", (user_id,))
        elif mode == "status" and status_filter:
            cur.execute(
                "UPDATE media SET is_shared = 1 WHERE user_id = ? AND status = ?",
                (user_id, status_filter),
            )
        conn.commit()
        conn.close()


def delete_item(user_id, item_id):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
        conn.commit()
        conn.close()


def get_user_settings(user_id):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM user_settings WHERE user_id = ?", (user_id,))
        res = {k: v for k, v in cur.fetchall()}
        conn.close()
    return res


def update_user_settings(user_id, data):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        for k, v in data.items():
            if v is not None:
                cur.execute(
                    "INSERT OR REPLACE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
                    (user_id, str(k), str(v)),
                )
        conn.commit()
        conn.close()


def delete_user_setting(user_id, key):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_settings WHERE user_id = ? AND key = ?", (user_id, key))
        conn.commit()
        conn.close()


# ==============================================================================
# CENTRALIZED LOCAL METADATA CATALOG CACHE (WITH PER-USER OWNED FILTERING)
# ==============================================================================
def upsert_catalog_items(items_list):
    if not items_list:
        return 0
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        count = 0
        for it in items_list:
            ckey = it.get("catalog_key")
            if not ckey:
                if it.get("anilistId"):
                    ckey = f"anilist-{it.get('type', 'anime')}-{it['anilistId']}"
                elif it.get("malId"):
                    ckey = f"mal-{it.get('type', 'anime')}-{it['malId']}"
                elif it.get("simklId"):
                    ckey = f"simkl-{it.get('type', 'movie')}-{it['simklId']}"
                else:
                    ckey = f"cat-{it.get('type', 'anime')}-{_normalize_title(it.get('title'))[:40]}"
            next_at = int(it.get("next_airing_at") or 0)
            airing_day = it.get("airing_day") or ""
            if next_at > 0 and not airing_day:
                try:
                    airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
                except Exception:
                    airing_day = ""

            cur.execute("""
                INSERT OR REPLACE INTO catalog_cache (
                    catalog_key, type, anilistId, malId, simklId, traktId, tmdbId, imdbId,
                    title, altTitles, thumbnail, total, genres, description,
                    release_status, next_airing_ep, next_airing_at, airing_day,
                    season_year, mean_score, relations_json, cached_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ckey,
                it.get("type", "anime"),
                int(it["anilistId"]) if it.get("anilistId") else None,
                int(it["malId"]) if it.get("malId") else None,
                int(it["simklId"]) if it.get("simklId") else None,
                int(it["traktId"]) if it.get("traktId") else None,
                int(it["tmdbId"]) if it.get("tmdbId") else None,
                it.get("imdbId"),
                it.get("title", "Untitled"),
                it.get("altTitles", ""),
                it.get("thumbnail", ""),
                int(it.get("total") or 0),
                json.dumps(_parse_json_list(it.get("genres"))),
                it.get("description", ""),
                it.get("release_status", ""),
                int(it.get("next_airing_ep") or 0),
                next_at,
                airing_day,
                int(it.get("season_year") or 0),
                int(it.get("mean_score") or 0),
                json.dumps(_parse_json_list(it.get("relations"))),
                now_iso,
            ))
            count += 1
        conn.commit()
        conn.close()
    return count


def search_local_catalog(query_str="", media_type=None, limit=24, exclude_user_id=None):
    """
    [DEV NOTE - Per-User Owned Item Filtering in Central Catalog]:
    Searches the shared catalog_cache table. When exclude_user_id is provided,
    any title already present in that user's personal vault (matched by ID or
    normalized title) is automatically hidden from their Quick Add results,
    while still remaining visible to other users!
    """
    owned_anilist, owned_mal, owned_simkl, owned_titles = set(), set(), set(), set()
    if exclude_user_id:
        user_items = get_all_items(exclude_user_id)
        for ui in user_items:
            if ui.get("anilistId"):
                owned_anilist.add(int(ui["anilistId"]))
            if ui.get("malId"):
                owned_mal.add(int(ui["malId"]))
            if ui.get("simklId"):
                owned_simkl.add(int(ui["simklId"]))
            if ui.get("title"):
                owned_titles.add(_normalize_title(ui["title"]))

    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        sql = "SELECT * FROM catalog_cache WHERE 1=1"
        params = []
        if media_type and media_type != "all":
            sql += " AND type = ?"
            params.append(media_type)
        if query_str and query_str.strip():
            q_like = f"%{query_str.strip().lower()}%"
            sql += " AND (LOWER(title) LIKE ? OR LOWER(altTitles) LIKE ? OR LOWER(genres) LIKE ?)"
            params.extend([q_like, q_like, q_like])
        sql += " ORDER BY CASE WHEN next_airing_at > 0 THEN 0 ELSE 1 END, mean_score DESC, season_year DESC LIMIT ?"
        # Fetch extra rows so filtering out owned titles still fills the requested limit
        params.append(int(limit) * 4 if exclude_user_id else int(limit))
        cur.execute(sql, tuple(params))
        rows = cur.fetchall()
        conn.close()

    res = []
    for r in rows:
        d = dict(r)
        if exclude_user_id:
            if d.get("anilistId") and int(d["anilistId"]) in owned_anilist:
                continue
            if d.get("malId") and int(d["malId"]) in owned_mal:
                continue
            if d.get("simklId") and int(d["simklId"]) in owned_simkl:
                continue
            if d.get("title") and _normalize_title(d["title"]) in owned_titles:
                continue
        d["genres"] = _parse_json_list(d.get("genres"))
        d["relations"] = _parse_json_list(d.get("relations_json"))
        res.append(d)
        if len(res) >= int(limit):
            break
    return res


def get_catalog_stats():
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT type, COUNT(*) FROM catalog_cache GROUP BY type")
        by_type = {r[0]: r[1] for r in cur.fetchall()}
        cur.execute("SELECT MAX(cached_at) FROM catalog_cache")
        last_sync = cur.fetchone()[0]
        conn.close()
    return {
        "total": sum(by_type.values()),
        "by_type": by_type,
        "last_sync": last_sync,
    }