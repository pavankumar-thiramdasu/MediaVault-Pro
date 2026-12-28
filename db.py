import os
import re
import glob
import json
import sqlite3
import secrets
import hashlib
import threading
from datetime import datetime, timedelta, timezone

DB_FILE = "mediavault.db"
BACKUP_DIR = "backups"
MAX_FAILED_LOGINS = 5

# Re-entrant lock prevents deadlocks when one DB function calls another DB helper
DB_LOCK = threading.RLock()

DEFAULT_MAL_CLIENT_ID = ""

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
    """Snapshots mediavault.db into ./backups/ keeping the latest 5 files."""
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
        print(f"[Backup Warning] Could not create rolling backup: {e}")
        return None


def init_sqlite_db():
    """
    Initializes multi-user SQLite tables and migrates existing schemas
    to support Catalog Caching, Release Calendars, Custom Tags, Deduplication, and Security Logs.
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

        # Ensure default 'admin' account exists
        cur.execute("SELECT id FROM users WHERE id = 'user-admin' OR LOWER(username) = 'admin'")
        admin_row = cur.fetchone()
        if not admin_row:
            pw_hash, salt = hash_password("admin123")
            cur.execute("""
                INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, share_list, created_at)
                VALUES (?, ?, ?, ?, 'admin', 0, 0, 0, ?)
            """, ("user-admin", "admin", pw_hash, salt, datetime.now(timezone.utc).isoformat()))
            print("[Multi-User Init] Created default admin user -> username: admin | password: admin123")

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
                print(f"[Migration] Adding '{col_name}' column to media table...")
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

        conn.commit()
        conn.close()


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
            """, (datetime.now(timezone.utc).isoformat(), user_id or "", username or "", action, ip_addr, details))
            # Keep latest 500 log entries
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
    return {"logs": rows, "active_sessions": active_sessions}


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
# USER AUTHENTICATION, LOCKING & SHARING QUERIES
# ==============================================================================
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
                return None, f"Account locked after {MAX_FAILED_LOGINS} failed attempts. Ask admin to unlock."
            remaining = max(1, MAX_FAILED_LOGINS - attempts)
            return None, f"Invalid password ({remaining} attempt(s) left before lock)."

        cur.execute("UPDATE users SET failed_attempts = 0 WHERE id = ?", (user["id"],))
        # Clean up expired sessions opportunistically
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
        log_security_event(user_dict["id"], user_dict["username"], "LOGIN_SUCCESS", ip_addr, "Session started")
        return {"token": token, "user": user_dict}, None


def get_user_by_session(token):
    if not token:
        return None
    with DB_LOCK:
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
            return None
        if row["is_locked"]:
            cur.execute("DELETE FROM sessions WHERE user_id = ?", (row["id"],))
            conn.commit()
            conn.close()
            return None
        try:
            if datetime.fromisoformat(row["expires_at"]) < datetime.now(timezone.utc):
                cur.execute("DELETE FROM sessions WHERE token = ?", (token,))
                conn.commit()
                conn.close()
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
        return res


def revoke_session(token):
    if not token:
        return
    with DB_LOCK:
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
# PER-USER MEDIA, DEDUPLICATION & SETTINGS CRUD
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
    print(f"[SQLite Batch Sync] User '{user_id}' saved {len(items)} item(s) into {DB_FILE}")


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
            title, altTitles, thumbnail, status, progress, total,
            genres, custom_tags, links, description, is_shared,
            release_status, next_airing_ep, next_airing_at, airing_day, season_year, sequel_alert, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
    Cross-Provider ID Deduplication & Unified Vault Reconciliation:
    Merges duplicate items that share anilistId, malId, simklId, traktId, tmdbId, imdbId,
    or normalized title within the same media category.
    """
    items = get_all_items(user_id)
    if len(items) < 2:
        return 0

    merged_list = []
    removed_ids = []

    for item in items:
        norm_t = _normalize_title(item.get("title"))
        match = None
        for cand in merged_list:
            if cand.get("type") != item.get("type"):
                continue
            same_id = (
                (item.get("anilistId") and cand.get("anilistId") == item.get("anilistId"))
                or (item.get("malId") and cand.get("malId") == item.get("malId"))
                or (item.get("simklId") and cand.get("simklId") == item.get("simklId"))
                or (item.get("traktId") and cand.get("traktId") == item.get("traktId"))
                or (item.get("tmdbId") and cand.get("tmdbId") == item.get("tmdbId"))
                or (item.get("imdbId") and cand.get("imdbId") == item.get("imdbId"))
            )
            same_title = bool(norm_t and norm_t == _normalize_title(cand.get("title")))
            if same_id or same_title:
                match = cand
                break

        if not match:
            merged_list.append(dict(item))
        else:
            removed_ids.append(item["id"])
            for k in ["anilistId", "malId", "simklId", "traktId", "tmdbId", "imdbId", "thumbnail", "description", "links", "release_status", "airing_day", "sequel_alert"]:
                if not match.get(k) and item.get(k):
                    match[k] = item[k]
            match["progress"] = max(int(match.get("progress") or 0), int(item.get("progress") or 0))
            match["total"] = max(int(match.get("total") or 0), int(item.get("total") or 0))
            match["next_airing_ep"] = item.get("next_airing_ep") or match.get("next_airing_ep") or 0
            match["next_airing_at"] = item.get("next_airing_at") or match.get("next_airing_at") or 0
            match["season_year"] = item.get("season_year") or match.get("season_year") or 0
            match["is_shared"] = bool(match.get("is_shared") or item.get("is_shared"))

            # Merge altTitles
            alts = set(
                [p.strip() for p in (match.get("altTitles") or "").split("|") if p.strip()]
                + [p.strip() for p in (item.get("altTitles") or "").split("|") if p.strip()]
            )
            if item.get("title") and item["title"].lower() != match.get("title", "").lower():
                alts.add(item["title"])
            match["altTitles"] = " | ".join(sorted(alts))

            # Merge genres & custom_tags
            match["genres"] = sorted(list(set((match.get("genres") or []) + (item.get("genres") or []))))
            match["custom_tags"] = sorted(list(set((match.get("custom_tags") or []) + (item.get("custom_tags") or []))))

    if not removed_ids:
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

    return len(removed_ids)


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
# CENTRALIZED LOCAL METADATA CATALOG CACHE (ZERO RATE-LIMITING)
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


def search_local_catalog(query_str="", media_type=None, limit=24):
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
        params.append(int(limit))
        cur.execute(sql, tuple(params))
        rows = cur.fetchall()
        conn.close()

    res = []
    for r in rows:
        d = dict(r)
        d["genres"] = _parse_json_list(d.get("genres"))
        d["relations"] = _parse_json_list(d.get("relations_json"))
        res.append(d)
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