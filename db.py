# ==============================================================================
# MediaVault Pro v5.3 — Complete Multi-User SQLite Layer, Undo, Provenance & Health
# ==============================================================================
# [DEV NOTE - Architecture]:
# This file is your Data Access Layer (DAL). In v5.3, it enforces data safety:
#   1. Per-Title Sync Ownership (sync_locked / local_only) & Field Provenance.
#   2. Optimistic Undo Snapshots (undo_snapshots) for instant 1-click rollback.
#   3. Activity & Change History (activity_history) recording who changed what.
#   4. Backup Verification (PRAGMA integrity_check) & Safe Restore.
#   5. Configurable Progress Units, Seasonal Sorting, Archive/Snooze & Soft Trash.
# ==============================================================================

import os
import re
import glob
import json
import time
import shutil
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

# In-Memory Session Cache (5-minute TTL, strictly isolated per token/user)
SESSION_CACHE = {}
SESSION_CACHE_TTL = 300  # seconds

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
        if os.path.exists(ERROR_LOG_FILE):
            open(ERROR_LOG_FILE, "w", encoding="utf-8").close()
    except Exception:
        pass


# ==============================================================================
# CORE SQLITE CONNECTION, VERIFIED BACKUPS & RESTORE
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


def verify_sqlite_file(db_path):
    """
    [DEV NOTE - Backup Integrity Verification]:
    Runs SQLite's built-in 'PRAGMA integrity_check' on a backup file to verify
    that no pages or indices are corrupted before listing or restoring it.
    """
    if not os.path.isfile(db_path):
        return False, "File does not exist"
    try:
        conn = sqlite3.connect(db_path, timeout=5.0)
        cur = conn.cursor()
        cur.execute("PRAGMA integrity_check;")
        res = cur.fetchone()
        conn.close()
        ok = bool(res and res[0] == "ok")
        return ok, (res[0] if res else "Unknown")
    except Exception as e:
        return False, str(e)


def create_rolling_backup(max_backups=8, label="auto"):
    """Snapshots mediavault.db into ./backups/ and verifies integrity."""
    if not os.path.exists(DB_FILE):
        return None
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        safe_label = re.sub(r"[^a-zA-Z0-9_-]", "", str(label))[:16] or "auto"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = os.path.join(BACKUP_DIR, f"mediavault_{stamp}_{safe_label}.db")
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


def list_verified_backups():
    """Returns all backup snapshots in ./backups/ with file size and integrity status."""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    files = sorted(glob.glob(os.path.join(BACKUP_DIR, "mediavault_*.db")), reverse=True)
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
            "integrity": status_msg,
        })
    return out


def restore_backup_file(backup_filename):
    """
    Safely restores a verified backup from ./backups/ after taking a pre-restore
    safety snapshot of the current database first.
    """
    safe_name = os.path.basename(str(backup_filename or ""))
    target_path = os.path.join(BACKUP_DIR, safe_name)
    if not safe_name.startswith("mediavault_") or not os.path.isfile(target_path):
        return False, "Backup file not found."

    ok, msg = verify_sqlite_file(target_path)
    if not ok:
        return False, f"Backup failed integrity check: {msg}"

    with DB_LOCK:
        try:
            create_rolling_backup(max_backups=10, label="prerestore")
            src_conn = sqlite3.connect(target_path)
            with get_db_connection() as dst_conn:
                src_conn.backup(dst_conn)
            src_conn.close()
            # Run init_sqlite_db() in case the older backup needs v5.3 column migrations
            init_sqlite_db()
            SESSION_CACHE.clear()
            return True, f"Successfully restored {safe_name} (pre-restore safety backup created)."
        except Exception as e:
            log_error("DB_RESTORE", f"Failed restoring {safe_name}", str(e))
            return False, str(e)


# ==============================================================================
# DATABASE INITIALIZATION & NON-DESTRUCTIVE v5.3 SCHEMA MIGRATION
# ==============================================================================
def init_sqlite_db():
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

        # 3. Per-User Settings Table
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

        # Ensure at least one 'admin' role account exists
        cur.execute("SELECT id FROM users WHERE role = 'admin' OR id = 'user-admin' LIMIT 1")
        if not cur.fetchone():
            pw_hash, salt = hash_password("admin123")
            cur.execute("""
                INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, share_list, created_at)
                VALUES (?, ?, ?, ?, 'admin', 0, 0, 0, ?)
            """, ("user-admin", "admin", pw_hash, salt, datetime.now(timezone.utc).isoformat()))
            print("[Multi-User Init] Created initial admin user -> username: admin | password: admin123")

        # 5. Media Table & Non-Destructive Schema Migrations (v5.3 Complete Fields)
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
                progress_unit TEXT DEFAULT '',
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
                release_season TEXT DEFAULT '',
                season_year INTEGER DEFAULT 0,
                sequel_alert TEXT DEFAULT '',
                rewatch_count INTEGER DEFAULT 0,
                started_at TEXT DEFAULT '',
                completed_at TEXT DEFAULT '',
                last_consumed_at TEXT DEFAULT '',
                drop_reason TEXT DEFAULT '',
                adaptation_note TEXT DEFAULT '',
                source_credit TEXT DEFAULT '',
                sync_locked INTEGER DEFAULT 0,
                local_only INTEGER DEFAULT 0,
                is_archived INTEGER DEFAULT 0,
                is_trashed INTEGER DEFAULT 0,
                provenance_json TEXT DEFAULT '{}',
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
            ("progress_unit", "TEXT DEFAULT ''"),
            ("score", "INTEGER DEFAULT 0"),
            ("notes", "TEXT DEFAULT ''"),
            ("custom_tags", "TEXT DEFAULT '[]'"),
            ("release_status", "TEXT DEFAULT ''"),
            ("next_airing_ep", "INTEGER DEFAULT 0"),
            ("next_airing_at", "INTEGER DEFAULT 0"),
            ("airing_day", "TEXT DEFAULT ''"),
            ("release_season", "TEXT DEFAULT ''"),
            ("season_year", "INTEGER DEFAULT 0"),
            ("sequel_alert", "TEXT DEFAULT ''"),
            ("rewatch_count", "INTEGER DEFAULT 0"),
            ("started_at", "TEXT DEFAULT ''"),
            ("completed_at", "TEXT DEFAULT ''"),
            ("last_consumed_at", "TEXT DEFAULT ''"),
            ("drop_reason", "TEXT DEFAULT ''"),
            ("adaptation_note", "TEXT DEFAULT ''"),
            ("source_credit", "TEXT DEFAULT ''"),
            ("sync_locked", "INTEGER DEFAULT 0"),
            ("local_only", "INTEGER DEFAULT 0"),
            ("is_archived", "INTEGER DEFAULT 0"),
            ("is_trashed", "INTEGER DEFAULT 0"),
            ("provenance_json", "TEXT DEFAULT '{}'"),
            ("updated_at", "TEXT DEFAULT ''"),
        ]
        for col_name, col_type in new_columns:
            if col_name not in existing_cols:
                cur.execute(f"ALTER TABLE media ADD COLUMN {col_name} {col_type}")

        # 6. Centralized Local Metadata Catalog Table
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
                release_season TEXT DEFAULT '',
                season_year INTEGER DEFAULT 0,
                mean_score INTEGER DEFAULT 0,
                relations_json TEXT DEFAULT '[]',
                cached_at TEXT
            )
        """)
        cur.execute("PRAGMA table_info(catalog_cache)")
        cat_cols = [r[1] for r in cur.fetchall()]
        if "release_season" not in cat_cols:
            cur.execute("ALTER TABLE catalog_cache ADD COLUMN release_season TEXT DEFAULT ''")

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

        # 8. Redacted Application Error Logs Table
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

        # 11. Per-User Activity & Change History Log Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS activity_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                action TEXT NOT NULL,
                item_id TEXT DEFAULT '',
                item_title TEXT DEFAULT '',
                details TEXT DEFAULT ''
            )
        """)

        # 12. Per-User Undo & Sync Rollback Snapshots Table
        cur.execute("""
            CREATE TABLE IF NOT EXISTS undo_snapshots (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                label TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

        conn.commit()
        conn.close()


# ==============================================================================
# ACTIVITY CHANGE HISTORY & INSTANT UNDO / SYNC ROLLBACK SNAPSHOTS
# ==============================================================================
def log_activity_change(user_id, action, item_id="", item_title="", details=""):
    """Records status, progress, rating, sync, bulk, or restore events per user."""
    if not user_id:
        return
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO activity_history (user_id, timestamp, action, item_id, item_title, details)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, now_str, str(action)[:60], str(item_id or ""), str(item_title or "")[:140], str(details or "")[:400]))
            cur.execute("""
                DELETE FROM activity_history
                WHERE user_id = ? AND id NOT IN (
                    SELECT id FROM activity_history WHERE user_id = ? ORDER BY id DESC LIMIT 200
                )
            """, (user_id, user_id))
            conn.commit()
            conn.close()
        except Exception:
            pass


def get_activity_history(user_id, limit=60):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT id, timestamp, action, item_id, item_title, details
            FROM activity_history
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT ?
        """, (user_id, int(limit)))
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows


def create_undo_snapshot(user_id, label="Pre-Change Snapshot", item_ids=None):
    """
    [DEV NOTE - Batch & Sync Rollback]:
    Saves a JSON snapshot of the user's vault (or affected subset of items) into
    undo_snapshots before executing a Sync Pull, Import, Bulk Edit, or Delete.
    Returns snapshot_id so the UI Toast or Sync Modal can roll it back in 1 click!
    """
    if not user_id:
        return None
    snap_id = f"snap-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    all_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    if item_ids:
        id_set = set(str(x) for x in item_ids)
        subset = [i for i in all_items if str(i.get("id")) in id_set]
        mode = "subset"
    else:
        subset = all_items
        mode = "full"

    payload = json.dumps({"mode": mode, "items": subset})
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO undo_snapshots (id, user_id, label, snapshot_json, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (snap_id, user_id, str(label)[:100], payload, now_str))
            cur.execute("""
                DELETE FROM undo_snapshots
                WHERE user_id = ? AND id NOT IN (
                    SELECT id FROM undo_snapshots WHERE user_id = ? ORDER BY created_at DESC LIMIT 15
                )
            """, (user_id, user_id))
            conn.commit()
            conn.close()
            return snap_id
        except Exception as e:
            log_error("UNDO_SNAP", "Failed creating undo snapshot", str(e), user_id=user_id)
            return None


def list_undo_snapshots(user_id):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("""
            SELECT id, label, created_at
            FROM undo_snapshots
            WHERE user_id = ?
            ORDER BY created_at DESC
            LIMIT 10
        """, (user_id,))
        rows = [dict(r) for r in cur.fetchall()]
        conn.close()
    return rows


def restore_undo_snapshot(user_id, snapshot_id=None):
    """Restores the specified (or most recent) undo snapshot for user_id."""
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        if snapshot_id:
            cur.execute("SELECT * FROM undo_snapshots WHERE user_id = ? AND id = ?", (user_id, snapshot_id))
        else:
            cur.execute("SELECT * FROM undo_snapshots WHERE user_id = ? ORDER BY created_at DESC LIMIT 1", (user_id,))
        row = cur.fetchone()
        if not row:
            conn.close()
            return False, "No undo snapshot found."

        try:
            data = json.loads(row["snapshot_json"])
            mode = data.get("mode", "subset")
            snap_items = data.get("items", [])
            if mode == "full":
                cur.execute("DELETE FROM media WHERE user_id = ?", (user_id,))
            for it in snap_items:
                _upsert_item_cursor(cur, user_id, it, source="restore")
            cur.execute("DELETE FROM undo_snapshots WHERE id = ?", (row["id"],))
            conn.commit()
            conn.close()
            log_activity_change(user_id, "ROLLBACK_RESTORED", "", row["label"], f"Restored {len(snap_items)} item(s)")
            return True, f"Rolled back '{row['label']}' ({len(snap_items)} item(s) restored)."
        except Exception as e:
            conn.close()
            log_error("UNDO_RESTORE", "Failed restoring snapshot", str(e), user_id=user_id)
            return False, str(e)


# ==============================================================================
# PER-USER APP NOTIFICATIONS & SEASON REMINDER STATE
# ==============================================================================
def add_user_notification(user_id, title, message, badge="SYNC", thumbnail=""):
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
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_notifications WHERE user_id = ? AND id = ?", (user_id, notif_id))
        conn.commit()
        conn.close()


def clear_user_notifications(user_id):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_notifications WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()


def mark_reminder_action(user_id, reminder_key, action="checked"):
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
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT reminder_key, action FROM dismissed_reminders WHERE user_id = ?", (user_id,))
        res = {r[0]: r[1] for r in cur.fetchall()}
        conn.close()
    return res


# ==============================================================================
# SECURITY AUDIT LOGGING & SERVER OAUTH CONFIG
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
                   COALESCE(SUM(CASE WHEN m.is_shared = 1 AND m.is_trashed = 0 THEN 1 ELSE 0 END), 0) AS shared_item_count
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


# ==============================================================================
# PER-USER MEDIA CRUD, PROVENANCE, SYNC LOCK & ATOMIC BULK OPERATIONS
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


def _parse_json_dict(raw_val):
    if isinstance(raw_val, dict):
        return raw_val
    if not raw_val:
        return {}
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _default_progress_unit(mtype):
    if mtype == "novel":
        return "chapters"
    if mtype == "manga":
        return "chapters"
    return "episodes"


def get_all_items(user_id, shared_only=False, include_archived=True, include_trashed=True):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        if shared_only:
            cur.execute("SELECT * FROM media WHERE user_id = ? AND is_shared = 1 AND is_trashed = 0", (user_id,))
        else:
            cur.execute("SELECT * FROM media WHERE user_id = ?", (user_id,))
        rows = cur.fetchall()
        conn.close()

    items = []
    for r in rows:
        d = dict(r)
        d["genres"] = _parse_json_list(d.get("genres"))
        d["custom_tags"] = _parse_json_list(d.get("custom_tags"))
        d["provenance"] = _parse_json_dict(d.get("provenance_json"))
        d["is_shared"] = bool(d.get("is_shared", 0))
        d["sync_locked"] = bool(d.get("sync_locked", 0))
        d["local_only"] = bool(d.get("local_only", 0))
        d["is_archived"] = bool(d.get("is_archived", 0))
        d["is_trashed"] = bool(d.get("is_trashed", 0))
        d["score"] = int(d.get("score") or 0)
        d["rewatch_count"] = int(d.get("rewatch_count") or 0)
        d["notes"] = d.get("notes") or ""
        d["progress_unit"] = d.get("progress_unit") or _default_progress_unit(d.get("type"))
        d["release_season"] = (d.get("release_season") or "").upper()
        if not include_archived and d["is_archived"]:
            continue
        if not include_trashed and d["is_trashed"]:
            continue
        items.append(d)
    return items


def save_item(user_id, item, source="manual"):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        _upsert_item_cursor(cur, user_id, item, source=source)
        conn.commit()
        conn.close()


def save_items_batch(user_id, items, source="api", snapshot_label="Pre-Sync Snapshot"):
    if not items:
        return None
    snap_id = create_undo_snapshot(user_id, label=snapshot_label)
    with DB_LOCK:
        create_rolling_backup(label=source)
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        for item in items:
            _upsert_item_cursor(cur, user_id, item, source=source)
        conn.commit()
        conn.close()
    log_activity_change(user_id, f"BATCH_SAVE_{source.upper()}", "", f"{len(items)} items", f"Snapshot: {snap_id}")
    return snap_id


def _upsert_item_cursor(cur, user_id, item, source="manual"):
    """
    [DEV NOTE - Per-Title Sync Ownership & Field Provenance]:
    1. Checks if the item already exists in SQLite.
    2. If source == 'api' and existing row has sync_locked=1 or local_only=1,
       user-owned fields (title, status, progress, score, notes, tags) are protected!
    3. Automatically stamps started_at, completed_at, and last_consumed_at when
       progress or status advances.
    4. Tracks field provenance (manual vs api + date) in provenance_json.
    """
    item_id = str(item.get("id") or f"item-{secrets.token_hex(4)}")
    cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
    existing_row = cur.fetchone()
    existing = dict(existing_row) if existing_row else {}

    now_iso = datetime.now(timezone.utc).isoformat()
    today_ymd = datetime.now().strftime("%Y-%m-%d")

    is_locked = bool(existing.get("sync_locked") or existing.get("local_only")) if existing else False
    if "sync_locked" in item and source == "manual":
        is_locked = bool(item.get("sync_locked"))
    local_only_val = 1 if (item.get("local_only") if source == "manual" else existing.get("local_only", 0)) else 0
    sync_locked_val = 1 if (item.get("sync_locked") if source == "manual" else existing.get("sync_locked", 0)) else 0

    # Protect locked items during external API pulls
    if source == "api" and existing and is_locked:
        for protected_key in ["title", "type", "status", "progress", "score", "notes", "custom_tags", "progress_unit", "is_archived", "is_trashed"]:
            if existing.get(protected_key) not in (None, ""):
                item[protected_key] = existing[protected_key]

    mtype = item.get("type") or existing.get("type") or "anime"
    status = item.get("status") or existing.get("status") or ("Reading" if mtype in ("manga", "novel") else "Watching")
    prog = int(item.get("progress") if item.get("progress") is not None else (existing.get("progress") or 0))
    tot = int(item.get("total") if item.get("total") is not None else (existing.get("total") or 0))
    score = int(item.get("score") if item.get("score") is not None else (existing.get("score") or 0))
    rewatch_cnt = int(item.get("rewatch_count") if item.get("rewatch_count") is not None else (existing.get("rewatch_count") or 0))
    prog_unit = item.get("progress_unit") or existing.get("progress_unit") or _default_progress_unit(mtype)

    # Auto-stamp started_at, completed_at, and last_consumed_at
    started_at = item.get("started_at") if item.get("started_at") is not None else (existing.get("started_at") or "")
    completed_at = item.get("completed_at") if item.get("completed_at") is not None else (existing.get("completed_at") or "")
    last_consumed = item.get("last_consumed_at") if item.get("last_consumed_at") is not None else (existing.get("last_consumed_at") or "")

    old_prog = int(existing.get("progress") or 0) if existing else 0
    old_status = existing.get("status") or ""

    if status in ("Watching", "Reading", "Caught Up") and not started_at and prog > 0:
        started_at = today_ymd
    if status == "Completed" and not completed_at:
        completed_at = today_ymd
    if prog > old_prog or (status != old_status and status in ("Watching", "Reading", "Caught Up", "Completed")):
        last_consumed = today_ymd
    elif not last_consumed and existing.get("updated_at"):
        last_consumed = str(existing["updated_at"])[:10]

    # Provenance tracking
    prov = _parse_json_dict(existing.get("provenance_json"))
    for tracked_field in ["title", "status", "progress", "score", "notes", "thumbnail", "description"]:
        new_v = item.get(tracked_field)
        old_v = existing.get(tracked_field)
        if new_v is not None and str(new_v) != str(old_v or ""):
            prov[tracked_field] = {"source": source, "at": today_ymd}

    genres_json = json.dumps(_parse_json_list(item.get("genres") if "genres" in item else existing.get("genres")))
    tags_json = json.dumps(_parse_json_list(item.get("custom_tags") if "custom_tags" in item else existing.get("custom_tags")))
    is_shared_val = 1 if (item.get("is_shared") if "is_shared" in item else existing.get("is_shared", 0)) else 0
    is_archived_val = 1 if (item.get("is_archived") if "is_archived" in item else existing.get("is_archived", 0)) else 0
    is_trashed_val = 1 if (item.get("is_trashed") if "is_trashed" in item else existing.get("is_trashed", 0)) else 0

    next_ep = int(item.get("next_airing_ep") if item.get("next_airing_ep") is not None else (existing.get("next_airing_ep") or 0))
    next_at = int(item.get("next_airing_at") if item.get("next_airing_at") is not None else (existing.get("next_airing_at") or 0))
    airing_day = item.get("airing_day") or existing.get("airing_day") or ""
    if next_at > 0 and not airing_day:
        try:
            airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
        except Exception:
            airing_day = ""

    rel_season = str(item.get("release_season") or existing.get("release_season") or "").upper().strip()
    s_year = int(item.get("season_year") if item.get("season_year") is not None else (existing.get("season_year") or 0))

    cur.execute("""
        INSERT OR REPLACE INTO media (
            user_id, id, type, anilistId, malId, simklId, traktId, tmdbId, imdbId,
            title, altTitles, thumbnail, status, progress, total, progress_unit, score, notes,
            genres, custom_tags, links, description, is_shared,
            release_status, next_airing_ep, next_airing_at, airing_day, release_season, season_year, sequel_alert,
            rewatch_count, started_at, completed_at, last_consumed_at, drop_reason, adaptation_note, source_credit,
            sync_locked, local_only, is_archived, is_trashed, provenance_json, updated_at
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?
        )
    """, (
        user_id,
        item_id,
        mtype,
        int(item["anilistId"]) if item.get("anilistId") else (existing.get("anilistId") if existing else None),
        int(item["malId"]) if item.get("malId") else (existing.get("malId") if existing else None),
        int(item["simklId"]) if item.get("simklId") else (existing.get("simklId") if existing else None),
        int(item["traktId"]) if item.get("traktId") else (existing.get("traktId") if existing else None),
        int(item["tmdbId"]) if item.get("tmdbId") else (existing.get("tmdbId") if existing else None),
        str(item["imdbId"]).strip() if item.get("imdbId") else (existing.get("imdbId") if existing else None),
        item.get("title") if item.get("title") is not None else existing.get("title", ""),
        item.get("altTitles") if item.get("altTitles") is not None else existing.get("altTitles", ""),
        item.get("thumbnail") if item.get("thumbnail") is not None else existing.get("thumbnail", ""),
        status,
        prog,
        tot,
        prog_unit,
        score,
        str(item.get("notes") if item.get("notes") is not None else existing.get("notes", "")),
        genres_json,
        tags_json,
        item.get("links") if item.get("links") is not None else existing.get("links", ""),
        item.get("description") if item.get("description") is not None else existing.get("description", ""),
        is_shared_val,
        item.get("release_status") or existing.get("release_status") or "",
        next_ep,
        next_at,
        airing_day,
        rel_season,
        s_year,
        item.get("sequel_alert") if item.get("sequel_alert") is not None else existing.get("sequel_alert", ""),
        rewatch_cnt,
        started_at,
        completed_at,
        last_consumed,
        str(item.get("drop_reason") if item.get("drop_reason") is not None else existing.get("drop_reason", "")),
        str(item.get("adaptation_note") if item.get("adaptation_note") is not None else existing.get("adaptation_note", "")),
        str(item.get("source_credit") if item.get("source_credit") is not None else existing.get("source_credit", "")),
        sync_locked_val,
        local_only_val,
        is_archived_val,
        is_trashed_val,
        json.dumps(prov),
        now_iso,
    ))


def atomic_bulk_update(user_id, item_ids, updates_dict):
    """
    [DEV NOTE - Transactional Bulk Edit with Batch Undo]:
    Takes an automatic undo snapshot of the selected items first, then applies
    status, tag, archive, trash, or sync_locked changes inside a single transaction.
    """
    if not user_id or not item_ids or not isinstance(updates_dict, dict):
        return 0, None
    snap_id = create_undo_snapshot(user_id, label=f"Bulk Edit ({len(item_ids)} items)", item_ids=item_ids)
    updated_count = 0
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        for iid in item_ids:
            cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, str(iid)))
            row = cur.fetchone()
            if not row:
                continue
            merged = dict(row)
            merged["genres"] = _parse_json_list(merged.get("genres"))
            merged["custom_tags"] = _parse_json_list(merged.get("custom_tags"))
            if "add_tag" in updates_dict and updates_dict["add_tag"]:
                tag_str = str(updates_dict["add_tag"]).strip()
                if tag_str and tag_str not in merged["custom_tags"]:
                    merged["custom_tags"].append(tag_str)
            for k in ["status", "type", "is_shared", "is_archived", "is_trashed", "sync_locked", "local_only", "progress_unit"]:
                if k in updates_dict:
                    merged[k] = updates_dict[k]
            _upsert_item_cursor(cur, user_id, merged, source="manual")
            updated_count += 1
        conn.commit()
        conn.close()
    log_activity_change(user_id, "BULK_UPDATE", "", f"{updated_count} items", json.dumps(updates_dict))
    return updated_count, snap_id


def reset_field_to_catalog_default(user_id, item_id, field_name):
    """
    [DEV NOTE - Field Provenance Restoration]:
    Restores an individual field (title, thumbnail, description, total, genres)
    back to the cached API value stored in catalog_cache.
    """
    allowed_fields = {"title", "thumbnail", "description", "total", "genres"}
    if field_name not in allowed_fields:
        return False, f"Field '{field_name}' cannot be restored."

    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, str(item_id)))
        row = cur.fetchone()
        if not row:
            conn.close()
            return False, "Item not found in vault."
        item = dict(row)

        cat_row = None
        if item.get("anilistId"):
            cur.execute("SELECT * FROM catalog_cache WHERE anilistId = ? LIMIT 1", (int(item["anilistId"]),))
            cat_row = cur.fetchone()
        if not cat_row and item.get("malId"):
            cur.execute("SELECT * FROM catalog_cache WHERE malId = ? LIMIT 1", (int(item["malId"]),))
            cat_row = cur.fetchone()
        if not cat_row:
            conn.close()
            return False, "No cached API record found for this entry."

        cat = dict(cat_row)
        item[field_name] = _parse_json_list(cat.get("genres")) if field_name == "genres" else cat.get(field_name)
        item["genres"] = _parse_json_list(item.get("genres"))
        item["custom_tags"] = _parse_json_list(item.get("custom_tags"))
        _upsert_item_cursor(cur, user_id, item, source="api_restore")
        conn.commit()
        conn.close()
    return True, f"Restored '{field_name}' from cached API metadata."


def delete_item(user_id, item_id, permanent=False):
    """
    [DEV NOTE - Soft Delete Trash vs. Permanent Delete]:
    By default, deleting an item moves it to Trash (is_trashed = 1) and creates
    an undo snapshot. If it is already in Trash (or permanent=True), it deletes the row.
    """
    snap_id = create_undo_snapshot(user_id, label="Delete Item", item_ids=[item_id])
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT title, is_trashed FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
        row = cur.fetchone()
        if not row:
            conn.close()
            return snap_id
        if permanent or row["is_trashed"]:
            cur.execute("DELETE FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
            action_lbl = "PERMANENT_DELETE"
        else:
            cur.execute("UPDATE media SET is_trashed = 1, updated_at = ? WHERE user_id = ? AND id = ?",
                        (datetime.now(timezone.utc).isoformat(), user_id, item_id))
            action_lbl = "MOVED_TO_TRASH"
        conn.commit()
        conn.close()
    log_activity_change(user_id, action_lbl, item_id, row["title"], f"Snapshot: {snap_id}")
    return snap_id


# ==============================================================================
# IMPORT PREVIEW, CONFLICT RESOLUTION & LIBRARY CONSISTENCY CHECKER
# ==============================================================================
def preview_import_batch(user_id, incoming_items):
    """
    [DEV NOTE - Import Preview & Conflict Detection]:
    Analyzes an uploaded JSON/Excel list before writing to SQLite. Categorizes rows into:
      - added: brand new titles not in your vault
      - updated: existing titles where progress/status changed (no personal note/score conflict)
      - conflicts: existing titles where incoming data would overwrite your non-empty local notes or score
      - unchanged: identical entries
    """
    existing = get_all_items(user_id, include_archived=True, include_trashed=True)
    by_id = {str(i["id"]): i for i in existing}
    by_norm = {(i.get("type", "anime"), _normalize_title(i.get("title"))): i for i in existing if i.get("title")}

    added, updated, conflicts, unchanged = [], [], [], []
    for inc in incoming_items or []:
        if not isinstance(inc, dict) or not inc.get("title"):
            continue
        inc_type = (inc.get("type") or "anime").lower()
        match = by_id.get(str(inc.get("id"))) or by_norm.get((inc_type, _normalize_title(inc.get("title"))))
        if not match:
            added.append({"title": inc.get("title"), "type": inc_type, "status": inc.get("status", "Plan to Watch")})
        else:
            has_local_notes = bool(match.get("notes") and inc.get("notes") is not None and str(inc.get("notes")).strip() != str(match.get("notes")).strip())
            has_local_score = bool(int(match.get("score") or 0) > 0 and int(inc.get("score") or 0) > 0 and int(inc.get("score")) != int(match.get("score")))
            if has_local_notes or has_local_score or match.get("sync_locked"):
                conflicts.append({
                    "id": match["id"],
                    "title": match["title"],
                    "local_score": match.get("score", 0),
                    "incoming_score": inc.get("score", 0),
                    "local_notes": match.get("notes", ""),
                    "incoming_notes": inc.get("notes", ""),
                })
            elif int(inc.get("progress") or 0) != int(match.get("progress") or 0) or inc.get("status") != match.get("status"):
                updated.append({"id": match["id"], "title": match["title"], "from_prog": match.get("progress", 0), "to_prog": inc.get("progress", 0)})
            else:
                unchanged.append(match["title"])

    return {
        "added_count": len(added),
        "updated_count": len(updated),
        "conflict_count": len(conflicts),
        "unchanged_count": len(unchanged),
        "sample_added": added[:10],
        "sample_conflicts": conflicts[:10],
    }


def apply_import_batch(user_id, incoming_items, conflict_mode="preserve_local"):
    """
    Applies an imported batch with an automatic Undo Snapshot.
    conflict_mode:
      - 'preserve_local': never overwrites existing non-empty local notes or scores (Default)
      - 'overwrite': incoming file values overwrite local values
      - 'skip_existing': only imports brand-new titles
    """
    existing = get_all_items(user_id, include_archived=True, include_trashed=True)
    by_id = {str(i["id"]): i for i in existing}
    by_norm = {(i.get("type", "anime"), _normalize_title(i.get("title"))): i for i in existing if i.get("title")}

    to_write = []
    for inc in incoming_items or []:
        if not isinstance(inc, dict) or not inc.get("title"):
            continue
        inc_type = (inc.get("type") or "anime").lower()
        match = by_id.get(str(inc.get("id"))) or by_norm.get((inc_type, _normalize_title(inc.get("title"))))
        if not match:
            to_write.append(inc)
        else:
            if conflict_mode == "skip_existing":
                continue
            merged = dict(match)
            merged.update(inc)
            merged["id"] = match["id"]
            if conflict_mode == "preserve_local" or match.get("sync_locked"):
                if match.get("notes"):
                    merged["notes"] = match["notes"]
                if int(match.get("score") or 0) > 0:
                    merged["score"] = match["score"]
            to_write.append(merged)

    snap_id = save_items_batch(user_id, to_write, source="import", snapshot_label="File Import")
    return {"imported": len(to_write), "snapshot_id": snap_id}


def deduplicate_user_vault(user_id):
    res = run_library_consistency_check(user_id, auto_repair=True)
    return res.get("total_repairs", 0)


def run_library_consistency_check(user_id, auto_repair=True):
    """
    [DEV NOTE - Library Health & Consistency Checker]:
    Scans the user's vault for:
      1. Misclassified Anime sitting in TV Shows.
      2. Progress exceeding Total (e.g., 15 / 12) or Completed items with 0 progress.
      3. Duplicate entries across providers (AniList, MAL, Simkl, Trakt).
      4. Missing covers or external IDs.
    If auto_repair=True, takes an undo snapshot and fixes issues transactionally.
    """
    items = get_all_items(user_id, include_archived=True, include_trashed=True)
    if not items:
        return {"total_repairs": 0, "merged_duplicates": 0, "repaired_types": 0, "fixed_progress": 0, "missing_covers": 0}

    repaired_types = 0
    fixed_progress = 0
    missing_covers = 0

    for item in items:
        if not item.get("thumbnail"):
            missing_covers += 1
        genres_lower = [str(g).lower() for g in (item.get("genres") or [])]
        if item.get("type") == "tv" and (
            item.get("anilistId") or item.get("malId") or "anime" in genres_lower or "donghua" in genres_lower
        ):
            if auto_repair:
                item["type"] = "anime"
            repaired_types += 1

        prog = int(item.get("progress") or 0)
        tot = int(item.get("total") or 0)
        if tot > 0 and prog > tot:
            if auto_repair:
                item["progress"] = tot
            fixed_progress += 1
        elif item.get("status") == "Completed" and tot > 0 and prog == 0:
            if auto_repair:
                item["progress"] = tot
            fixed_progress += 1

    merged_list = []
    removed_ids = []

    for item in items:
        norm_t = _normalize_title(item.get("title"))
        match = None
        for cand in merged_list:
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
            for k in ["anilistId", "malId", "simklId", "traktId", "tmdbId", "imdbId", "thumbnail", "description", "links", "release_status", "airing_day", "release_season", "sequel_alert", "notes", "adaptation_note", "drop_reason"]:
                if not match.get(k) and item.get(k):
                    match[k] = item[k]
            match["progress"] = max(int(match.get("progress") or 0), int(item.get("progress") or 0))
            match["total"] = max(int(match.get("total") or 0), int(item.get("total") or 0))
            match["score"] = max(int(match.get("score") or 0), int(item.get("score") or 0))
            match["rewatch_count"] = max(int(match.get("rewatch_count") or 0), int(item.get("rewatch_count") or 0))
            match["next_airing_ep"] = item.get("next_airing_ep") or match.get("next_airing_ep") or 0
            match["next_airing_at"] = item.get("next_airing_at") or match.get("next_airing_at") or 0
            match["season_year"] = item.get("season_year") or match.get("season_year") or 0
            match["is_shared"] = bool(match.get("is_shared") or item.get("is_shared"))
            match["sync_locked"] = bool(match.get("sync_locked") or item.get("sync_locked"))

            alts = set(
                [p.strip() for p in (match.get("altTitles") or "").split("|") if p.strip()]
                + [p.strip() for p in (item.get("altTitles") or "").split("|") if p.strip()]
            )
            if item.get("title") and item["title"].lower() != match.get("title", "").lower():
                alts.add(item["title"])
            match["altTitles"] = " | ".join(sorted(alts))
            match["genres"] = sorted(list(set((match.get("genres") or []) + (item.get("genres") or []))))
            match["custom_tags"] = sorted(list(set((match.get("custom_tags") or []) + (item.get("custom_tags") or []))))

    total_repairs = len(removed_ids) + repaired_types + fixed_progress
    snap_id = None
    if auto_repair and total_repairs > 0:
        snap_id = create_undo_snapshot(user_id, label="Pre-Consistency Repair")
        with DB_LOCK:
            conn = get_db_connection()
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            for rid in removed_ids:
                cur.execute("DELETE FROM media WHERE user_id = ? AND id = ?", (user_id, rid))
            for m in merged_list:
                _upsert_item_cursor(cur, user_id, m, source="repair")
            conn.commit()
            conn.close()
        log_activity_change(user_id, "CONSISTENCY_REPAIR", "", f"{total_repairs} fixes", f"Merged={len(removed_ids)}, Types={repaired_types}, Prog={fixed_progress}")

    return {
        "total_repairs": total_repairs,
        "merged_duplicates": len(removed_ids),
        "repaired_types": repaired_types,
        "fixed_progress": fixed_progress,
        "missing_covers": missing_covers,
        "snapshot_id": snap_id,
    }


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
# CENTRALIZED LOCAL METADATA CATALOG CACHE (WITH SEASONAL METADATA)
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
                    release_season, season_year, mean_score, relations_json, cached_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                str(it.get("release_season") or "").upper(),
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
    owned_anilist, owned_mal, owned_simkl, owned_titles = set(), set(), set(), set()
    if exclude_user_id:
        user_items = get_all_items(exclude_user_id, include_archived=True, include_trashed=False)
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