import os
import sys
import ssl
import glob
import json
import socket
import sqlite3
import secrets
import hashlib
import base64
import argparse
import ipaddress
import threading
import webbrowser
import subprocess
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

# ==============================================================================
# DEVELOPER NOTES & ARCHITECTURE OVERVIEW — MediaVault Pro (app.py)
# ==============================================================================
# 1. CONCURRENCY & DATABASE LOCKING:
#    - Uses ThreadingHTTPServer (DualProtocolHTTPServer) to handle concurrent
#      requests from Laptop and Mobile devices over Tailscale / LAN.
#    - Uses `DB_LOCK = threading.RLock()` (Re-entrant Lock) + SQLite WAL mode
#      (`PRAGMA journal_mode=WAL;`) so nested helper functions never deadlock
#      and concurrent readers/writers never hit "database is locked" errors.
#
# 2. PASSWORD & SESSION SECURITY:
#    - Passwords are NEVER stored in plaintext and NEVER sent to the browser.
#    - Uses `hashlib.pbkdf2_hmac('sha256', password, salt, 100000)` with a
#      unique 16-byte hex salt per user.
#    - Verification uses constant-time `secrets.compare_digest()` to prevent
#      timing side-channel attacks.
#    - Non-admin accounts automatically lock (`is_locked = 1`) after 5 failed
#      login attempts (`MAX_FAILED_LOGINS = 5`).
#    - Every `/api/*` call requires `X-Requested-With: MediaVault` (blocks
#      cross-origin browser CSRF attacks) and `X-Session-Token` (opaque token).
#
# 3. PARTIAL / SELECTIVE LIST SHARING:
#    - New users have `share_list = 0` (unticked / private) by default.
#    - Each row in `media` has an `is_shared INTEGER DEFAULT 0` column.
#    - For another user to see an item in a Shared Vault, BOTH conditions must
#      be met:
#        a) The owner enabled their master switch (`users.share_list = 1`)
#        b) The specific media item is marked shared (`media.is_shared = 1`)
# ==============================================================================

PORT = 8080
LAN_MODE = False
HTTPS_ENABLED = False
CERT_FILE = "mediavault.crt"
KEY_FILE = "mediavault.key"
DB_FILE = "mediavault.db"
BACKUP_DIR = "backups"
MAX_BODY_BYTES = 25 * 1024 * 1024  # 25 MB cap for POST payloads
MAX_FAILED_LOGINS = 5

# Re-entrant lock prevents deadlocks when one DB function calls another DB helper
DB_LOCK = threading.RLock()
PKCE_VERIFIER = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("utf-8")
PENDING_MAL_OAUTH_USER_ID = "user-admin"

DEFAULT_ANILIST_TOKEN = (
    ""
    ""
    ""
)
DEFAULT_MAL_CLIENT_ID = ""


def get_db_connection():
    """
    DEV NOTE: Opens a SQLite connection with Write-Ahead Logging (WAL) and a
    15-second busy timeout so concurrent reads/writes never block each other.
    """
    conn = sqlite3.connect(DB_FILE, timeout=15.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


def hash_password(password, salt=None):
    """
    DEV NOTE: Salted PBKDF2-HMAC-SHA256 (100,000 iterations).
    Never stores or logs the raw password.
    """
    if not salt:
        salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
    return pw_hash, salt


def create_rolling_backup(max_backups=5):
    """
    DEV NOTE: Uses SQLite's online backup API to snapshot `mediavault.db` into
    `./backups/` before bulk imports or API syncs, keeping the latest 5 files.
    """
    if not os.path.exists(DB_FILE):
        return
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
    except Exception as e:
        print(f"[Backup Warning] Could not create rolling backup: {e}")


def init_sqlite_db():
    """
    DEV NOTE: Initializes multi-user SQLite tables and automatically migrates
    older database schemas without losing any existing items or settings.
    - `share_list` defaults to 0 (unticked) for all users.
    - `is_shared` defaults to 0 (private) for each individual media item.
    """
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()

        # 1. Users Table (share_list defaults to 0 -> unticked by default)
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

        # 3. Per-User Settings Table (API keys isolated per user)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT,
                PRIMARY KEY (user_id, key)
            )
        """)

        # Ensure default 'admin' account exists (share_list = 0 by default)
        cur.execute("SELECT id FROM users WHERE id = 'user-admin' OR LOWER(username) = 'admin'")
        admin_row = cur.fetchone()
        if not admin_row:
            pw_hash, salt = hash_password("admin123")
            cur.execute("""
                INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, share_list, created_at)
                VALUES (?, ?, ?, ?, 'admin', 0, 0, 0, ?)
            """, ("user-admin", "admin", pw_hash, salt, datetime.now(timezone.utc).isoformat()))
            admin_id = "user-admin"
            print("[Multi-User Init] Created default admin user -> username: admin | password: admin123")
        else:
            admin_id = admin_row[0]

        # 4. Check & Migrate `media` table to support `user_id` and `is_shared`
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='media'")
        if cur.fetchone():
            cur.execute("PRAGMA table_info(media)")
            cols = [r[1] for r in cur.fetchall()]
            if "user_id" not in cols:
                print("[Migration] Upgrading existing media table to multi-user schema...")
                cur.execute("""
                    CREATE TABLE media_multi (
                        user_id TEXT NOT NULL,
                        id TEXT NOT NULL,
                        type TEXT,
                        anilistId INTEGER,
                        malId INTEGER,
                        title TEXT,
                        altTitles TEXT,
                        thumbnail TEXT,
                        status TEXT,
                        progress INTEGER DEFAULT 0,
                        total INTEGER DEFAULT 0,
                        genres TEXT,
                        links TEXT,
                        description TEXT,
                        is_shared INTEGER DEFAULT 0,
                        PRIMARY KEY (user_id, id)
                    )
                """)
                cur.execute("""
                    INSERT OR IGNORE INTO media_multi (
                        user_id, id, type, anilistId, malId, title, altTitles,
                        thumbnail, status, progress, total, genres, links, description, is_shared
                    )
                    SELECT ?, id, type, anilistId, malId, title, altTitles,
                           thumbnail, status, progress, total, genres, links, description, 0
                    FROM media
                """, (admin_id,))
                cur.execute("DROP TABLE media")
                cur.execute("ALTER TABLE media_multi RENAME TO media")
            elif "is_shared" not in cols:
                print("[Migration] Adding 'is_shared' column to media table for partial list sharing...")
                cur.execute("ALTER TABLE media ADD COLUMN is_shared INTEGER DEFAULT 0")
        else:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS media (
                    user_id TEXT NOT NULL,
                    id TEXT NOT NULL,
                    type TEXT,
                    anilistId INTEGER,
                    malId INTEGER,
                    title TEXT,
                    altTitles TEXT,
                    thumbnail TEXT,
                    status TEXT,
                    progress INTEGER DEFAULT 0,
                    total INTEGER DEFAULT 0,
                    genres TEXT,
                    links TEXT,
                    description TEXT,
                    is_shared INTEGER DEFAULT 0,
                    PRIMARY KEY (user_id, id)
                )
            """)

        # 5. Migrate legacy single-user `settings` table into `user_settings` for admin
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='settings'")
        if cur.fetchone():
            cur.execute("SELECT key, value FROM settings")
            for k, v in cur.fetchall():
                cur.execute(
                    "INSERT OR IGNORE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
                    (admin_id, k, v),
                )

        # Ensure default API keys for admin if not set
        cur.execute(
            "INSERT OR IGNORE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
            (admin_id, "mal_client_id", DEFAULT_MAL_CLIENT_ID),
        )
        cur.execute(
            "INSERT OR IGNORE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
            (admin_id, "anilist_access_token", DEFAULT_ANILIST_TOKEN),
        )

        conn.commit()
        conn.close()


# ==============================================================================
# USER AUTHENTICATION, LOCKING & SHARING QUERIES
# ==============================================================================
def authenticate_user(username, password):
    """
    DEV NOTE: Verifies username & password hash.
    - If account is locked (`is_locked == 1`), denies login immediately.
    - Increments `failed_attempts` on bad password and locks non-admin accounts
      after `MAX_FAILED_LOGINS` (5) attempts.
    - Returns a safe user dictionary (never includes password_hash or salt).
    """
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username.strip(),))
        user = cur.fetchone()
        if not user:
            conn.close()
            return None, "Invalid username or password."

        if user["is_locked"]:
            conn.close()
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
            if lock_now:
                return None, f"Account locked after {MAX_FAILED_LOGINS} failed attempts. Ask admin to unlock."
            remaining = max(1, MAX_FAILED_LOGINS - attempts)
            return None, f"Invalid password ({remaining} attempt(s) left before lock)."

        cur.execute("UPDATE users SET failed_attempts = 0 WHERE id = ?", (user["id"],))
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
        return {"token": token, "user": user_dict}, None


def get_user_by_session(token):
    """
    DEV NOTE: Looks up the active user from the `X-Session-Token` header.
    Selects only public profile fields (`id, username, role, is_locked, share_list`).
    """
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
    """
    DEV NOTE: Returns user list for the Admin panel.
    Explicitly omits `password_hash` and `salt` so credentials never leave the server.
    Includes both total `item_count` and `shared_item_count`.
    """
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
    """
    DEV NOTE: Lists other active users who have opted in to sharing (`share_list = 1`)
    and counts ONLY the items they have marked with `is_shared = 1`.
    """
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
# PER-USER MEDIA & SETTINGS CRUD (WITH PARTIAL SHARING SUPPORT)
# ==============================================================================
def get_all_items(user_id, shared_only=False):
    """
    DEV NOTE: Fetches media items for `user_id`.
    When `shared_only=True` (used when another user views a shared vault),
    only rows with `is_shared = 1` are returned.
    """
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
        try:
            d["genres"] = json.loads(d["genres"]) if d["genres"] else []
        except Exception:
            d["genres"] = []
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
    genres_json = json.dumps(item.get("genres") or [])
    is_shared_val = 1 if item.get("is_shared") else 0
    cur.execute("""
        INSERT OR REPLACE INTO media (
            user_id, id, type, anilistId, malId, title, altTitles,
            thumbnail, status, progress, total, genres, links, description, is_shared
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        str(item.get("id") or f"item-{secrets.token_hex(4)}"),
        item.get("type", "manga"),
        item.get("anilistId"),
        item.get("malId"),
        item.get("title", ""),
        item.get("altTitles", ""),
        item.get("thumbnail", ""),
        item.get("status", "Reading"),
        int(item.get("progress") or 0),
        int(item.get("total") or 0),
        genres_json,
        item.get("links", ""),
        item.get("description", ""),
        is_shared_val,
    ))


def update_items_sharing(user_id, mode, status_filter=None, item_id=None, is_shared=False):
    """
    DEV NOTE: Updates `is_shared` flag on a user's items for selective list sharing:
      - mode == 'single': toggles `is_shared` on one `item_id`
      - mode == 'all': marks all user items `is_shared = 1`
      - mode == 'none': marks all user items `is_shared = 0`
      - mode == 'status': marks all user items matching `status_filter` as `is_shared = 1`
    """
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
    if "mal_client_id" not in res:
        res["mal_client_id"] = DEFAULT_MAL_CLIENT_ID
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


# ==============================================================================
# NETWORK, SSL & TAILSCALE HELPERS
# ==============================================================================
def detect_lan_ip():
    candidates = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip.startswith("127.") or ip.startswith("100.") or ip.startswith("169.254."):
                continue
            candidates.append(ip)
    except Exception:
        pass

    for ip in candidates:
        if ip.startswith("192.168."):
            return ip
    for ip in candidates:
        if ip.startswith("10.") or ip.startswith("172."):
            return ip

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if not ip.startswith("100.") and not ip.startswith("127."):
            return ip
    except Exception:
        pass

    return candidates[0] if candidates else "127.0.0.1"


def detect_tailscale_ip():
    try:
        out = subprocess.check_output(["tailscale", "status", "--json"], stderr=subprocess.DEVNULL, timeout=2)
        data = json.loads(out.decode("utf-8"))
        if data.get("BackendState") == "Running":
            ips = data.get("Self", {}).get("TailscaleIPs", [])
            for ip in ips:
                if ip.startswith("100."):
                    return ip
    except Exception:
        pass

    try:
        out = subprocess.check_output(["tailscale", "ip", "-4"], stderr=subprocess.DEVNULL, timeout=2)
        ip = out.decode("utf-8").strip().splitlines()[0]
        if ip.startswith("100."):
            return ip
    except Exception:
        pass
    return None


def detect_tailscale_dns():
    try:
        out = subprocess.check_output(["tailscale", "status", "--json"], stderr=subprocess.DEVNULL, timeout=2)
        data = json.loads(out.decode("utf-8"))
        if data.get("BackendState") == "Running":
            dns_name = data.get("Self", {}).get("DNSName", "").rstrip(".")
            if dns_name:
                return dns_name
    except Exception:
        pass
    return None


def is_tailscale_serve_active(port):
    try:
        out = subprocess.check_output(["tailscale", "serve", "status", "--json"], stderr=subprocess.DEVNULL, timeout=2)
        raw = out.decode("utf-8").strip()
        if not raw or raw == "{}":
            return False
        data = json.loads(raw)
        dump = json.dumps(data)
        return str(port) in dump or bool(data.get("Web")) or bool(data.get("TCP"))
    except Exception:
        return False


def start_tailscale_serve(port):
    try:
        subprocess.run(
            ["tailscale", "serve", "--bg", str(port)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=8,
        )
        return True, f"tailscale serve --bg {port} is now hosting!"
    except FileNotFoundError:
        return False, "Tailscale CLI not found in PATH."
    except subprocess.CalledProcessError as e:
        err = e.stderr.decode("utf-8", errors="ignore").strip()
        return False, err or "Failed to run tailscale serve."
    except Exception as e:
        return False, str(e)


def stop_tailscale_serve():
    try:
        subprocess.run(
            ["tailscale", "serve", "reset"],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
        )
        return True, "Tailscale Serve stopped."
    except Exception as e:
        return False, str(e)


def ensure_windows_firewall_rule(port):
    if os.name != "nt":
        return
    rule_name = f"MediaVault_LAN_{port}"
    py_rule_name = "MediaVault_Python_Allow"
    try:
        check = subprocess.run(
            ["netsh", "advfirewall", "firewall", "show", "rule", f"name={rule_name}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if check.returncode == 0:
            return

        add_port = subprocess.run(
            [
                "netsh", "advfirewall", "firewall", "add", "rule",
                f"name={rule_name}", "dir=in", "action=allow",
                "protocol=TCP", f"localport={port}", "profile=any",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                "netsh", "advfirewall", "firewall", "add", "rule",
                f"name={py_rule_name}", "dir=in", "action=allow",
                f"program={sys.executable}", "profile=any",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        if add_port.returncode != 0:
            print(f"[Firewall] Requesting one-time Admin permission to open Wi-Fi port {port} in Windows Firewall...")
            cmd_args = (
                f'/c netsh advfirewall firewall add rule name="{rule_name}" dir=in action=allow protocol=TCP localport={port} profile=any '
                f'& netsh advfirewall firewall add rule name="{py_rule_name}" dir=in action=allow program="{sys.executable}" profile=any'
            )
            subprocess.run(
                [
                    "powershell", "-NoProfile", "-Command",
                    f"Start-Process cmd -ArgumentList '{cmd_args}' -Verb RunAs -WindowStyle Hidden -Wait",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=25,
            )
    except Exception as e:
        print(f"[Firewall Warning] Could not auto-configure Windows Firewall: {e}")


def ensure_ssl_certificate(lan_ip, ts_ip, ts_dns):
    ips = ["127.0.0.1"]
    if lan_ip and lan_ip not in ips:
        ips.append(lan_ip)
    if ts_ip and ts_ip not in ips:
        ips.append(ts_ip)

    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
    except ImportError:
        try:
            print("[HTTPS] Installing 'cryptography' library once to generate local SSL certificate...")
            subprocess.run([sys.executable, "-m", "pip", "install", "cryptography", "--quiet"], check=True, timeout=30)
            from cryptography import x509
            from cryptography.x509.oid import NameOID
            from cryptography.hazmat.primitives import hashes, serialization
            from cryptography.hazmat.primitives.asymmetric import rsa
        except Exception:
            x509 = None

    if x509 is not None:
        try:
            key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
            subject = issuer = x509.Name([
                x509.NameAttribute(NameOID.COMMON_NAME, ts_dns or lan_ip or "MediaVault"),
            ])
            san_list = [x509.DNSName("localhost")]
            if ts_dns:
                san_list.append(x509.DNSName(ts_dns))
            for ip_str in ips:
                try:
                    san_list.append(x509.IPAddress(ipaddress.ip_address(ip_str)))
                except Exception:
                    pass

            now = datetime.now(timezone.utc)
            cert = (
                x509.CertificateBuilder()
                .subject_name(subject)
                .issuer_name(issuer)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(days=1))
                .not_valid_after(now + timedelta(days=3650))
                .add_extension(x509.SubjectAlternativeName(san_list), critical=False)
                .sign(key, hashes.SHA256())
            )
            with open(KEY_FILE, "wb") as f:
                f.write(
                    key.private_bytes(
                        encoding=serialization.Encoding.PEM,
                        format=serialization.PrivateFormat.TraditionalOpenSSL,
                        encryption_algorithm=serialization.NoEncryption(),
                    )
                )
            with open(CERT_FILE, "wb") as f:
                f.write(cert.public_bytes(serialization.Encoding.PEM))
            return True
        except Exception as e:
            print(f"[HTTPS Cert Warning] {e}")

    openssl_bins = ["openssl", r"C:\Program Files\Git\usr\bin\openssl.exe"]
    for bin_path in openssl_bins:
        try:
            san_entries = ["DNS:localhost"] + [f"IP:{ip}" for ip in ips]
            if ts_dns:
                san_entries.append(f"DNS:{ts_dns}")
            subprocess.run(
                [
                    bin_path, "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-keyout", KEY_FILE, "-out", CERT_FILE, "-days", "3650",
                    "-subj", "/CN=MediaVault",
                    "-addext", f"subjectAltName={','.join(san_entries)}",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            return True
        except Exception:
            continue

    return os.path.exists(CERT_FILE) and os.path.exists(KEY_FILE)


class DualProtocolHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address, RequestHandlerClass, ssl_context=None):
        super().__init__(server_address, RequestHandlerClass)
        self.ssl_context = ssl_context

    def process_request_thread(self, request, client_address):
        if self.ssl_context is not None:
            try:
                request.settimeout(5.0)
                first_byte = request.recv(1, socket.MSG_PEEK)
                if not first_byte:
                    self.shutdown_request(request)
                    return
                request.settimeout(None)
                if first_byte == b"\x16":
                    request = self.ssl_context.wrap_socket(request, server_side=True)
            except (ssl.SSLError, ConnectionError, OSError, socket.timeout):
                try:
                    request.close()
                except Exception:
                    pass
                return
            except Exception:
                try:
                    request.close()
                except Exception:
                    pass
                return

        try:
            self.finish_request(request, client_address)
        except (ssl.SSLError, ConnectionError, OSError, socket.timeout):
            pass
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)


def mal_api_request(url, method="GET", token="", form_data=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "MediaVaultPro/3.1",
    }
    body = None
    if form_data is not None:
        body = urllib.parse.urlencode(form_data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ==============================================================================
# HTTP REQUEST HANDLER (REST API + STATIC UI)
# ==============================================================================
class MediaVaultHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print(f"[MediaVault] {self.address_string()} - {format % args}")

    def is_authorized_api_call(self):
        return self.headers.get("X-Requested-With") == "MediaVault"

    def get_current_user(self):
        token = self.headers.get("X-Session-Token", "").strip()
        return get_user_by_session(token)

    def send_json(self, data, status=200):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        global PENDING_MAL_OAUTH_USER_ID
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)

        # 1. Handle MyAnimeList OAuth Redirect Callback on /index.html?code=...
        if "code" in query and parsed.path in ["/", "/index.html"]:
            auth_code = query["code"][0]
            target_uid = PENDING_MAL_OAUTH_USER_ID or "user-admin"
            settings = get_user_settings(target_uid)
            client_id = settings.get("mal_client_id", DEFAULT_MAL_CLIENT_ID)
            client_secret = settings.get("mal_client_secret", "")

            token_payload = {
                "client_id": client_id,
                "grant_type": "authorization_code",
                "code": auth_code,
                "code_verifier": PKCE_VERIFIER,
                "redirect_uri": f"http://localhost:{PORT}/index.html",
            }
            if client_secret:
                token_payload["client_secret"] = client_secret

            try:
                body = urllib.parse.urlencode(token_payload).encode("utf-8")
                req = urllib.request.Request(
                    "https://myanimelist.net/v1/oauth2/token",
                    data=body,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    token_data = json.loads(resp.read().decode("utf-8"))
                    if "access_token" in token_data:
                        update_user_settings(target_uid, {"mal_access_token": token_data["access_token"]})
                        self.send_response(302)
                        self.send_header("Location", "/index.html?mal_auth=success")
                        self.end_headers()
                        return
            except urllib.error.HTTPError as e:
                err_msg = e.read().decode("utf-8", errors="ignore")
                print(f"[MAL OAuth Error] {err_msg}")

        # 2. Start 1-Click MAL OAuth (scoped to the user's session token)
        if parsed.path == "/api/mal/oauth-start":
            tok = query.get("session", [""])[0]
            user = get_user_by_session(tok)
            if not user:
                self.send_error(401, "Please log in to MediaVault first")
                return
            PENDING_MAL_OAUTH_USER_ID = user["id"]
            settings = get_user_settings(user["id"])
            client_id = settings.get("mal_client_id", DEFAULT_MAL_CLIENT_ID)
            redirect_uri = urllib.parse.quote(f"http://localhost:{PORT}/index.html")
            auth_url = (
                f"https://myanimelist.net/v1/oauth2/authorize?"
                f"response_type=code&client_id={client_id}&"
                f"code_challenge_method=plain&code_challenge={PKCE_VERIFIER}&"
                f"redirect_uri={redirect_uri}"
            )
            self.send_response(302)
            self.send_header("Location", auth_url)
            self.end_headers()
            return

        # Require custom header on JSON API endpoints
        if parsed.path.startswith("/api/"):
            if not self.is_authorized_api_call():
                self.send_json({"error": "Forbidden: Missing X-Requested-With header"}, 403)
                return

        # 3. API Status & Active User Session Check
        if parsed.path == "/api/status":
            user = self.get_current_user()
            if not user:
                self.send_json({"ok": True, "authenticated": False, "db": DB_FILE})
                return
            self.send_json({
                "ok": True,
                "authenticated": True,
                "db": DB_FILE,
                "user": user,
                "settings": get_user_settings(user["id"]),
                "shared_users": list_shared_users(user["id"]),
            })
            return

        # All endpoints below require a valid authenticated user session
        if parsed.path.startswith("/api/"):
            user = self.get_current_user()
            if not user:
                self.send_json({"error": "Authentication required"}, 401)
                return

            # 4. Network & Tailscale Info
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

            # 5. Get Media Items (Own Full Vault vs Another User's Partial Shared Vault)
            if parsed.path == "/api/items":
                owner_id = query.get("owner_id", [user["id"]])[0]
                if owner_id != user["id"]:
                    shared = list_shared_users(user["id"])
                    if not any(u["id"] == owner_id for u in shared):
                        self.send_json({"error": "This user has not shared their vault."}, 403)
                        return
                    # Return ONLY the items the owner explicitly marked with is_shared = 1
                    self.send_json(get_all_items(owner_id, shared_only=True))
                    return
                self.send_json(get_all_items(user["id"], shared_only=False))
                return

            # 6. List Shared Users & Admin User List
            if parsed.path == "/api/users":
                resp = {
                    "me": user,
                    "shared_users": list_shared_users(user["id"]),
                }
                if user["role"] == "admin":
                    resp["all_users"] = list_all_users_for_admin()
                self.send_json(resp)
                return

        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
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

        # 1. Public Login Endpoint
        if parsed.path == "/api/auth/login":
            username = str(data.get("username") or "").strip()
            password = str(data.get("password") or "")
            if not username or not password:
                self.send_json({"error": "Username and password are required."}, 400)
                return
            auth_res, err = authenticate_user(username, password)
            if err:
                self.send_json({"error": err}, 401)
                return
            uid = auth_res["user"]["id"]
            self.send_json({
                "success": True,
                "token": auth_res["token"],
                "user": auth_res["user"],
                "settings": get_user_settings(uid),
                "shared_users": list_shared_users(uid),
            })
            return

        # 2. Logout / Lock Vault Endpoint
        if parsed.path == "/api/auth/logout":
            tok = self.headers.get("X-Session-Token", "").strip()
            revoke_session(tok)
            self.send_json({"success": True})
            return

        # All endpoints below require an authenticated user session
        user = self.get_current_user()
        if not user:
            self.send_json({"error": "Authentication required"}, 401)
            return

        # 3. User Self-Service Preferences (Toggle Master Share Switch / Change Own Password)
        if parsed.path == "/api/users/preferences":
            with DB_LOCK:
                conn = get_db_connection()
                cur = conn.cursor()
                if "share_list" in data:
                    cur.execute(
                        "UPDATE users SET share_list = ? WHERE id = ?",
                        (1 if data["share_list"] else 0, user["id"]),
                    )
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
                conn.commit()
                conn.close()
            self.send_json({"success": True})
            return

        # 3b. Partial List Sharing Endpoint (Single Item or Bulk Status Selection)
        if parsed.path == "/api/items/share":
            mode = data.get("mode", "single")
            status_filter = data.get("status")
            item_id = data.get("item_id")
            is_shared = bool(data.get("is_shared", False))
            update_items_sharing(user["id"], mode, status_filter=status_filter, item_id=item_id, is_shared=is_shared)
            self.send_json({"success": True})
            return

        # 4. Admin User Management (Create, Lock/Unlock, Reset Password, Delete)
        # DEV NOTE: New users are created with `share_list = 0` (unticked by default).
        if parsed.path == "/api/admin/users":
            if user["role"] != "admin":
                self.send_json({"error": "Admin privileges required."}, 403)
                return
            action = data.get("action")

            if action == "create":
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
                    new_uid = f"user-{secrets.token_hex(4)}"
                    pw_hash, salt = hash_password(pw)
                    # share_list = 0 by default so new users don't share their vault unless they opt in
                    cur.execute("""
                        INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, share_list, created_at)
                        VALUES (?, ?, ?, ?, ?, 0, 0, 0, ?)
                    """, (new_uid, uname, pw_hash, salt, role, datetime.now(timezone.utc).isoformat()))
                    cur.execute(
                        "INSERT OR IGNORE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
                        (new_uid, "mal_client_id", DEFAULT_MAL_CLIENT_ID),
                    )
                    conn.commit()
                    conn.close()

                print(f"[Admin] Created new user '{uname}' (role: {role}, share_list: off)")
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
                    cur.execute(
                        "UPDATE users SET is_locked = ?, failed_attempts = 0 WHERE id = ?",
                        (lock_val, target_id),
                    )
                    if lock_val:
                        cur.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
                    conn.commit()
                    conn.close()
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
                    cur.execute("DELETE FROM sessions WHERE user_id = ?", (target_id,))
                    cur.execute("DELETE FROM users WHERE id = ?", (target_id,))
                    conn.commit()
                    conn.close()
                self.send_json({"success": True, "users": list_all_users_for_admin()})
                return

            self.send_json({"error": "Unknown admin action"}, 400)
            return

        # 5. Save item(s) to current user's SQLite Vault
        if parsed.path == "/api/items":
            if isinstance(data, list):
                save_items_batch(user["id"], data)
                self.send_json({"success": True, "count": len(data)})
            else:
                save_item(user["id"], data)
                print(f"[SQLite Sync] User '{user['username']}' saved '{data.get('title', 'item')}'")
                self.send_json({"success": True, "count": 1})
            return

        # 6. Copy an item (or list of items) from a Shared Vault into current user's Vault
        if parsed.path == "/api/items/clone":
            items_to_clone = data.get("items", [])
            if not isinstance(items_to_clone, list) or not items_to_clone:
                self.send_json({"error": "No items provided to copy"}, 400)
                return
            for it in items_to_clone:
                cloned = dict(it)
                cloned["is_shared"] = False  # Copied items start private in the recipient's vault
                save_item(user["id"], cloned)
            self.send_json({"success": True, "count": len(items_to_clone)})
            return

        # 7. Save per-user API settings to SQLite
        if parsed.path == "/api/settings":
            update_user_settings(user["id"], data)
            self.send_json({"success": True})
            return

        # 8. Start or Stop `tailscale serve --bg <PORT>` (Admin only)
        if parsed.path == "/api/tailscale-serve":
            if user["role"] != "admin":
                self.send_json({"error": "Only administrators can change Tailscale Serve settings."}, 403)
                return
            action = data.get("action", "start")
            if action == "stop":
                ok, msg = stop_tailscale_serve()
            else:
                ok, msg = start_tailscale_serve(PORT)
            self.send_json({
                "success": ok,
                "message": msg,
                "tailscale_serve_active": is_tailscale_serve_active(PORT),
                "tailscale_dns": detect_tailscale_dns(),
                "port": PORT,
            }, 200 if ok else 400)
            return

        # 9. Pull Anime & Manga Lists from MyAnimeList into current user's Vault
        if parsed.path == "/api/mal/pull":
            token = data.get("token") or get_user_settings(user["id"]).get("mal_access_token", "")
            if not token:
                self.send_json({"error": "Missing MAL Access Token for your account"}, 400)
                return

            existing_items = get_all_items(user["id"])
            batch_to_save = []
            try:
                for mtype in ["anime", "manga"]:
                    endpoint = (
                        f"https://api.myanimelist.net/v2/users/@me/{mtype}list?"
                        f"fields=list_status,num_episodes,num_chapters,genres,synopsis,alternative_titles&limit=500"
                    )
                    res = mal_api_request(endpoint, "GET", token)
                    for entry in res.get("data", []):
                        node = entry.get("node", {})
                        st = entry.get("list_status", {})
                        mal_id = node.get("id")
                        mal_title = node.get("title", "Untitled")

                        raw_st = st.get("status", "")
                        if mtype == "anime":
                            status_map = {
                                "watching": "Watching",
                                "completed": "Completed",
                                "on_hold": "On Hold",
                                "dropped": "Dropped",
                                "plan_to_watch": "Plan to Watch",
                            }
                            vault_status = status_map.get(raw_st, "Watching")
                            progress = st.get("num_episodes_watched", 0)
                            total = node.get("num_episodes", 0)
                        else:
                            status_map = {
                                "reading": "Reading",
                                "completed": "Completed",
                                "on_hold": "On Hold",
                                "dropped": "Dropped",
                                "plan_to_read": "Plan to Read",
                            }
                            vault_status = status_map.get(raw_st, "Reading")
                            progress = st.get("num_chapters_read", 0)
                            total = node.get("num_chapters", 0)

                        alt_titles_obj = node.get("alternative_titles", {})
                        alt_list = []
                        if alt_titles_obj.get("en"):
                            alt_list.append(alt_titles_obj["en"])
                        if alt_titles_obj.get("ja"):
                            alt_list.append(alt_titles_obj["ja"])
                        alt_list.extend(alt_titles_obj.get("synonyms", []))

                        match = next(
                            (
                                i for i in existing_items
                                if i.get("malId") == mal_id or i.get("title", "").lower() == mal_title.lower()
                            ),
                            None,
                        )

                        final_title = match.get("title") if (match and match.get("title")) else mal_title

                        combined_alt = set()
                        if match and match.get("altTitles"):
                            for t in match.get("altTitles").split("|"):
                                if t.strip():
                                    combined_alt.add(t.strip())
                        for a in alt_list:
                            if a and a.strip() and a.strip().lower() != final_title.lower():
                                combined_alt.add(a.strip())
                        if mal_title.lower() != final_title.lower():
                            combined_alt.add(mal_title)

                        alt_str = " | ".join(sorted(list(combined_alt)))

                        item_obj = {
                            **(match or {}),
                            "id": match["id"] if match else f"mal-{mtype}-{mal_id}",
                            "type": mtype,
                            "malId": mal_id,
                            "title": final_title,
                            "altTitles": alt_str,
                            "thumbnail": node.get("main_picture", {}).get("large")
                            or node.get("main_picture", {}).get("medium")
                            or (match.get("thumbnail", "") if match else ""),
                            "status": vault_status,
                            "progress": progress,
                            "total": total,
                            "genres": [g["name"] for g in node.get("genres", [])] if not (match and match.get("genres")) else match.get("genres"),
                            "description": node.get("synopsis", "") or (match.get("description", "") if match else ""),
                            "is_shared": bool(match.get("is_shared", False)) if match else False,
                        }
                        batch_to_save.append(item_obj)

                save_items_batch(user["id"], batch_to_save)
                self.send_json({"success": True, "count": len(batch_to_save)})
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="ignore")
                self.send_json({"error": f"MAL API HTTP {e.code}: {err_body}"}, 400)
            except Exception as e:
                self.send_json({"error": str(e)}, 500)
            return

        # 10. Push current user's Items to MyAnimeList
        if parsed.path == "/api/mal/push":
            token = data.get("token") or get_user_settings(user["id"]).get("mal_access_token", "")
            items = data.get("items", [])
            if not token:
                self.send_json({"error": "Missing MAL Access Token for your account"}, 400)
                return

            synced = 0
            try:
                for item in items:
                    mtype = item.get("type", "anime")
                    mal_id = item.get("malId")
                    title = item.get("title", "")

                    if not mal_id and title:
                        q = urllib.parse.quote(title[:60])
                        search_url = f"https://api.myanimelist.net/v2/{mtype}?q={q}&limit=1"
                        s_res = mal_api_request(search_url, "GET", token)
                        nodes = s_res.get("data", [])
                        if nodes:
                            mal_id = nodes[0]["node"]["id"]
                            item["malId"] = mal_id
                            save_item(user["id"], item)

                    if not mal_id:
                        continue

                    st = item.get("status", "")
                    if mtype == "anime":
                        mal_st = "watching"
                        if st == "Completed":
                            mal_st = "completed"
                        elif st == "On Hold":
                            mal_st = "on_hold"
                        elif st == "Dropped":
                            mal_st = "dropped"
                        elif st in ["Plan to Watch", "Plan to Read"]:
                            mal_st = "plan_to_watch"
                        form = {"status": mal_st, "num_watched_episodes": int(item.get("progress") or 0)}
                    else:
                        mal_st = "reading"
                        if st == "Completed":
                            mal_st = "completed"
                        elif st == "On Hold":
                            mal_st = "on_hold"
                        elif st == "Dropped":
                            mal_st = "dropped"
                        elif st in ["Plan to Read", "Plan to Watch"]:
                            mal_st = "plan_to_read"
                        form = {"status": mal_st, "num_read_chapters": int(item.get("progress") or 0)}

                    update_url = f"https://api.myanimelist.net/v2/{mtype}/{mal_id}/my_list_status"
                    mal_api_request(update_url, "PUT", token, form)
                    synced += 1

                self.send_json({"success": True, "synced": synced})
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="ignore")
                self.send_json({"error": f"MAL API HTTP {e.code}: {err_body}"}, 400)
            except Exception as e:
                self.send_json({"error": str(e)}, 500)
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
            delete_item(user["id"], item_id)
            self.send_json({"success": True})
            return
        self.send_error(404, "Not found")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MediaVault Pro - Multi-User SQLite, Wi-Fi HTTPS & Tailscale Server")
    parser.add_argument(
        "--lan",
        action="store_true",
        help="Enable HTTPS serving over same Wi-Fi (https://192.168.x.x:8080) & Tailscale IP (https://100.x.y.z:8080)",
    )
    parser.add_argument(
        "--tailscale",
        action="store_true",
        help="Automatically start 'tailscale serve --bg <port>' for https://<machine>.<tailnet>.ts.net",
    )
    parser.add_argument("--port", type=int, default=8080, help="Port to serve on (default: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open index.html in the default browser")
    args = parser.parse_args()

    PORT = args.port
    LAN_MODE = bool(args.lan)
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
                print(f"[HTTPS Warning] Could not load SSL certificate: {e}")

    if args.tailscale:
        ok, ts_msg = start_tailscale_serve(PORT)
        print(f"[Tailscale Serve] {ts_msg}")

    ts_serve_active = is_tailscale_serve_active(PORT)
    bind_host = "0.0.0.0" if LAN_MODE else "127.0.0.1"
    scheme = "https" if HTTPS_ENABLED else "http"
    local_url = f"http://localhost:{PORT}/index.html"

    print("=" * 72)
    print("  MediaVault Pro - Multi-User Python SQLite Server")
    print("=" * 72)
    print(f"  Local SQLite DB        : {os.path.abspath(DB_FILE)}")
    print("  Default Admin Login    : username: admin | password: admin123")
    print(f"  Laptop Browser URL     : {local_url}  (Auto-opening...)")
    if LAN_MODE:
        print(f"  Same Wi-Fi (--lan)     : {scheme}://{lan_ip}:{PORT}")
        if ts_ip:
            print(f"  Tailscale IP (--lan)   : {scheme}://{ts_ip}:{PORT}")
        else:
            print("  Tailscale IP (--lan)   : Tailscale app not running in background")
    else:
        print("  Wi-Fi / Tailscale IP   : Disabled (Local-Only 127.0.0.1 mode)")
        print("                           -> Run 'python app.py --lan' to enable Wi-Fi & Tailscale IP over HTTPS")

    if ts_serve_active and ts_dns:
        print(f"  Tailscale Serve Domain : https://{ts_dns}  (ACTIVE -> port {PORT})")
    else:
        print(f"  Tailscale Serve Domain : Not hosting (Run 'tailscale serve --bg {PORT}' to enable)")
    print("=" * 72)

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(local_url)).start()

    server = DualProtocolHTTPServer((bind_host, PORT), MediaVaultHandler, ssl_context=ssl_ctx)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()