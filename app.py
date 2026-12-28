import os
import sys
import ssl
import glob
import json
import socket
import sqlite3
import secrets
import hashlib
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

from oauth_sync import (
    build_oauth_authorize_url,
    exchange_oauth_code,
    fetch_account_username,
    pull_from_simkl,
    push_to_simkl,
    pull_from_trakt,
    push_to_trakt,
    search_simkl_or_trakt,
)

PORT = 8080
LAN_MODE = False
HTTPS_ENABLED = False
CERT_FILE = "mediavault.crt"
KEY_FILE = "mediavault.key"
DB_FILE = "mediavault.db"
BACKUP_DIR = "backups"
MAX_BODY_BYTES = 25 * 1024 * 1024
MAX_FAILED_LOGINS = 5

DB_LOCK = threading.RLock()

DEFAULT_ANILIST_TOKEN = (
    ""
    ""
    ""
)
DEFAULT_MAL_CLIENT_ID = ""
DEFAULT_ANILIST_CLIENT_ID = "REDACTED_ANILIST_ID"


def get_db_connection():
    conn = sqlite3.connect(DB_FILE, timeout=15.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


def hash_password(password, salt=None):
    if not salt:
        salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000).hex()
    return pw_hash, salt


def create_rolling_backup(max_backups=5):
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
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()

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

        cur.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT,
                PRIMARY KEY (user_id, key)
            )
        """)

        # Global App-Level OAuth Credentials (Configured once by Admin, used by all users)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS server_oauth_config (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        defaults_oauth = {
            "anilist_client_id": os.getenv("ANILIST_CLIENT_ID", DEFAULT_ANILIST_CLIENT_ID),
            "anilist_client_secret": os.getenv("ANILIST_CLIENT_SECRET", ""),
            "mal_client_id": os.getenv("MAL_CLIENT_ID", DEFAULT_MAL_CLIENT_ID),
            "mal_client_secret": os.getenv("MAL_CLIENT_SECRET", ""),
            "trakt_client_id": os.getenv("TRAKT_CLIENT_ID", ""),
            "trakt_client_secret": os.getenv("TRAKT_CLIENT_SECRET", ""),
            "simkl_client_id": os.getenv("SIMKL_CLIENT_ID", ""),
            "simkl_client_secret": os.getenv("SIMKL_CLIENT_SECRET", ""),
        }
        for k, v in defaults_oauth.items():
            cur.execute("INSERT OR IGNORE INTO server_oauth_config (key, value) VALUES (?, ?)", (k, v))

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

        cur.execute("""
            CREATE TABLE IF NOT EXISTS media (
                user_id TEXT NOT NULL,
                id TEXT NOT NULL,
                type TEXT,
                anilistId INTEGER,
                malId INTEGER,
                traktId INTEGER,
                simklId INTEGER,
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

        cur.execute("PRAGMA table_info(media)")
        cols = [r[1] for r in cur.fetchall()]
        if "is_shared" not in cols:
            cur.execute("ALTER TABLE media ADD COLUMN is_shared INTEGER DEFAULT 0")
        if "traktId" not in cols:
            cur.execute("ALTER TABLE media ADD COLUMN traktId INTEGER")
        if "simklId" not in cols:
            cur.execute("ALTER TABLE media ADD COLUMN simklId INTEGER")

        cur.execute(
            "INSERT OR IGNORE INTO user_settings (user_id, key, value) VALUES (?, ?, ?)",
            (admin_id, "anilist_access_token", DEFAULT_ANILIST_TOKEN),
        )

        conn.commit()
        conn.close()


def get_server_oauth_config():
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM server_oauth_config")
        res = {k: v for k, v in cur.fetchall()}
        conn.close()
    return res


def update_server_oauth_config(data):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        for k, v in data.items():
            if v is not None:
                cur.execute("INSERT OR REPLACE INTO server_oauth_config (key, value) VALUES (?, ?)", (str(k), str(v)))
        conn.commit()
        conn.close()


def authenticate_user(username, password):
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
        cur.execute("INSERT INTO sessions (token, user_id, expires_at) VALUES (?, ?, ?)", (token, user["id"], expires))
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


def _upsert_item_cursor(cur, user_id, item):
    genres_json = json.dumps(item.get("genres") or [])
    is_shared_val = 1 if item.get("is_shared") else 0
    cur.execute("""
        INSERT OR REPLACE INTO media (
            user_id, id, type, anilistId, malId, traktId, simklId, title, altTitles,
            thumbnail, status, progress, total, genres, links, description, is_shared
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        str(item.get("id") or f"item-{secrets.token_hex(4)}"),
        item.get("type", "manga"),
        item.get("anilistId"),
        item.get("malId"),
        item.get("traktId"),
        item.get("simklId"),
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
            cur.execute("UPDATE media SET is_shared = 1 WHERE user_id = ? AND status = ?", (user_id, status_filter))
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


# ==============================================================================
# NETWORK, SSL & TAILSCALE HELPERS
# ==============================================================================
def detect_lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if not ip.startswith("100.") and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return "127.0.0.1"


def detect_tailscale_ip():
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
            return data.get("Self", {}).get("DNSName", "").rstrip(".") or None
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
        return str(port) in json.dumps(data) or bool(data.get("Web")) or bool(data.get("TCP"))
    except Exception:
        return False


def start_tailscale_serve(port):
    try:
        subprocess.run(["tailscale", "serve", "--bg", str(port)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=8)
        return True, f"tailscale serve --bg {port} is now hosting!"
    except Exception as e:
        return False, str(e)


def stop_tailscale_serve():
    try:
        subprocess.run(["tailscale", "serve", "reset"], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
        return True, "Tailscale Serve stopped."
    except Exception as e:
        return False, str(e)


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
            except Exception:
                try:
                    request.close()
                except Exception:
                    pass
                return
        try:
            self.finish_request(request, client_address)
        except Exception:
            pass
        finally:
            self.shutdown_request(request)


def mal_api_request(url, method="GET", token="", form_data=None):
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "MediaVaultPro/4.0",
    }
    body = None
    if form_data is not None:
        body = urllib.parse.urlencode(form_data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ==============================================================================
# HTTP REQUEST HANDLER
# ==============================================================================
class MediaVaultHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print(f"[MediaVault] {self.address_string()} - {format % args}")

    def is_authorized_api_call(self):
        return self.headers.get("X-Requested-With") == "MediaVault"

    def get_current_user(self):
        token = self.headers.get("X-Session-Token", "").strip()
        return get_user_by_session(token)

    def get_base_url(self):
        host = self.headers.get("Host", f"localhost:{PORT}")
        return f"http://{host}"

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
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)

        # 1. Unified 1-Click OAuth Start: /api/oauth/start/<provider>?session=<token>
        if parsed.path.startswith("/api/oauth/start/"):
            provider = parsed.path.split("/api/oauth/start/")[1].strip("/")
            tok = query.get("session", [""])[0]
            user = get_user_by_session(tok)
            if not user:
                self.send_error(401, "Please log in to MediaVault first")
                return
            server_cfg = get_server_oauth_config()
            auth_url, err = build_oauth_authorize_url(provider, user["id"], server_cfg, self.get_base_url())
            if err:
                self.send_response(302)
                self.send_header("Location", f"/index.html?oauth_error={urllib.parse.quote(err)}")
                self.end_headers()
                return
            self.send_response(302)
            self.send_header("Location", auth_url)
            self.end_headers()
            return

        # 2. Unified OAuth Callback: /api/oauth/callback/<provider>
        if parsed.path.startswith("/api/oauth/callback/"):
            provider = parsed.path.split("/api/oauth/callback/")[1].strip("/")
            code = query.get("code", [""])[0]
            state = query.get("state", [""])[0]
            if not code:
                err_msg = query.get("error_description", query.get("error", ["Authorization cancelled"]))[0]
                self.send_response(302)
                self.send_header("Location", f"/index.html?oauth_error={urllib.parse.quote(err_msg)}")
                self.end_headers()
                return
            server_cfg = get_server_oauth_config()
            user_id, new_settings, err = exchange_oauth_code(provider, code, state, server_cfg, self.get_base_url())
            if err or not new_settings:
                self.send_response(302)
                self.send_header("Location", f"/index.html?oauth_error={urllib.parse.quote(err or 'OAuth failed')}")
                self.end_headers()
                return
            update_user_settings(user_id, new_settings)
            self.send_response(302)
            self.send_header("Location", f"/index.html?oauth_success={provider}")
            self.end_headers()
            return

        if parsed.path.startswith("/api/"):
            if not self.is_authorized_api_call():
                self.send_json({"error": "Forbidden: Missing X-Requested-With header"}, 403)
                return

        if parsed.path == "/api/status":
            user = self.get_current_user()
            if not user:
                self.send_json({"ok": True, "authenticated": False, "db": DB_FILE})
                return
            resp_data = {
                "ok": True,
                "authenticated": True,
                "db": DB_FILE,
                "user": user,
                "settings": get_user_settings(user["id"]),
                "shared_users": list_shared_users(user["id"]),
            }
            if user["role"] == "admin":
                resp_data["server_oauth_config"] = get_server_oauth_config()
            self.send_json(resp_data)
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
                if owner_id != user["id"]:
                    shared = list_shared_users(user["id"])
                    if not any(u["id"] == owner_id for u in shared):
                        self.send_json({"error": "This user has not shared their vault."}, 403)
                        return
                    self.send_json(get_all_items(owner_id, shared_only=True))
                    return
                self.send_json(get_all_items(user["id"], shared_only=False))
                return

            if parsed.path == "/api/users":
                resp = {"me": user, "shared_users": list_shared_users(user["id"])}
                if user["role"] == "admin":
                    resp["all_users"] = list_all_users_for_admin()
                self.send_json(resp)
                return

            if parsed.path == "/api/search/multi":
                q = query.get("q", [""])[0].strip()
                mtype = query.get("type", ["tv"])[0].strip()
                results = search_simkl_or_trakt(q, mtype, get_server_oauth_config())
                self.send_json({"results": results})
                return

        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        # Serve Modular Static Files (index.html, styles.css, app_core.js, app_sync.js)
        static_map = {
            "/": ("index.html", "text/html; charset=utf-8"),
            "/index.html": ("index.html", "text/html; charset=utf-8"),
            "/styles.css": ("styles.css", "text/css; charset=utf-8"),
            "/app_core.js": ("app_core.js", "application/javascript; charset=utf-8"),
            "/app_sync.js": ("app_sync.js", "application/javascript; charset=utf-8"),
        }
        if parsed.path in static_map:
            fname, mime = static_map[parsed.path]
            try:
                with open(fname, "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(content)
            except FileNotFoundError:
                self.send_error(404, f"{fname} not found in current folder")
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
            resp_payload = {
                "success": True,
                "token": auth_res["token"],
                "user": auth_res["user"],
                "settings": get_user_settings(uid),
                "shared_users": list_shared_users(uid),
            }
            if auth_res["user"]["role"] == "admin":
                resp_payload["server_oauth_config"] = get_server_oauth_config()
            self.send_json(resp_payload)
            return

        if parsed.path == "/api/auth/logout":
            tok = self.headers.get("X-Session-Token", "").strip()
            revoke_session(tok)
            self.send_json({"success": True})
            return

        user = self.get_current_user()
        if not user:
            self.send_json({"error": "Authentication required"}, 401)
            return

        if parsed.path == "/api/admin/oauth-config":
            if user["role"] != "admin":
                self.send_json({"error": "Admin privileges required."}, 403)
                return
            update_server_oauth_config(data)
            self.send_json({"success": True, "server_oauth_config": get_server_oauth_config()})
            return

        if parsed.path == "/api/oauth/disconnect":
            prov = str(data.get("provider") or "").lower()
            clear_map = {
                "anilist": {"anilist_access_token": "", "anilist_refresh_token": "", "anilist_username": ""},
                "mal": {"mal_access_token": "", "mal_refresh_token": "", "mal_username": ""},
                "trakt": {"trakt_access_token": "", "trakt_refresh_token": "", "trakt_username": ""},
                "simkl": {"simkl_access_token": "", "simkl_username": ""},
            }
            if prov in clear_map:
                update_user_settings(user["id"], clear_map[prov])
            self.send_json({"success": True, "settings": get_user_settings(user["id"])})
            return

        if parsed.path == "/api/users/preferences":
            with DB_LOCK:
                conn = get_db_connection()
                cur = conn.cursor()
                if "share_list" in data:
                    cur.execute("UPDATE users SET share_list = ? WHERE id = ?", (1 if data["share_list"] else 0, user["id"]))
                if data.get("new_password"):
                    new_pw = str(data["new_password"])
                    if len(new_pw) < 3:
                        conn.close()
                        self.send_json({"error": "Password/PIN must be at least 3 characters."}, 400)
                        return
                    pw_hash, salt = hash_password(new_pw)
                    cur.execute("UPDATE users SET password_hash = ?, salt = ? WHERE id = ?", (pw_hash, salt, user["id"]))
                conn.commit()
                conn.close()
            self.send_json({"success": True})
            return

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
                    cur.execute("""
                        INSERT INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, share_list, created_at)
                        VALUES (?, ?, ?, ?, ?, 0, 0, 0, ?)
                    """, (new_uid, uname, pw_hash, salt, role, datetime.now(timezone.utc).isoformat()))
                    conn.commit()
                    conn.close()
                self.send_json({"success": True, "users": list_all_users_for_admin()})
                return

            target_id = data.get("user_id")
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

        if parsed.path == "/api/items":
            if isinstance(data, list):
                save_items_batch(user["id"], data)
                self.send_json({"success": True, "count": len(data)})
            else:
                save_item(user["id"], data)
                self.send_json({"success": True, "count": 1})
            return

        if parsed.path == "/api/items/clone":
            items_to_clone = data.get("items", [])
            for it in items_to_clone:
                cloned = dict(it)
                cloned["is_shared"] = False
                save_item(user["id"], cloned)
            self.send_json({"success": True, "count": len(items_to_clone)})
            return

        if parsed.path == "/api/settings":
            if "anilist_access_token" in data and data["anilist_access_token"]:
                data["anilist_username"] = fetch_account_username("anilist", data["anilist_access_token"], get_server_oauth_config())
            update_user_settings(user["id"], data)
            self.send_json({"success": True, "settings": get_user_settings(user["id"])})
            return

        if parsed.path == "/api/tailscale-serve":
            if user["role"] != "admin":
                self.send_json({"error": "Only administrators can change Tailscale Serve settings."}, 403)
                return
            action = data.get("action", "start")
            ok, msg = stop_tailscale_serve() if action == "stop" else start_tailscale_serve(PORT)
            self.send_json({"success": ok, "message": msg}, 200 if ok else 400)
            return

        # Pull from MyAnimeList
        if parsed.path == "/api/mal/pull":
            token = data.get("token") or get_user_settings(user["id"]).get("mal_access_token", "")
            if not token:
                self.send_json({"error": "Connect your MyAnimeList account via OAuth first"}, 400)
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
                            status_map = {"watching": "Watching", "completed": "Completed", "on_hold": "On Hold", "dropped": "Dropped", "plan_to_watch": "Plan to Watch"}
                            vault_status = status_map.get(raw_st, "Watching")
                            progress = st.get("num_episodes_watched", 0)
                            total = node.get("num_episodes", 0)
                        else:
                            status_map = {"reading": "Reading", "completed": "Completed", "on_hold": "On Hold", "dropped": "Dropped", "plan_to_read": "Plan to Read"}
                            vault_status = status_map.get(raw_st, "Reading")
                            progress = st.get("num_chapters_read", 0)
                            total = node.get("num_chapters", 0)

                        match = next((i for i in existing_items if i.get("malId") == mal_id or i.get("title", "").lower() == mal_title.lower()), None)
                        final_title = match.get("title") if (match and match.get("title")) else mal_title
                        batch_to_save.append({
                            **(match or {}),
                            "id": match["id"] if match else f"mal-{mtype}-{mal_id}",
                            "type": mtype,
                            "malId": mal_id,
                            "title": final_title,
                            "altTitles": match.get("altTitles", "") if match else "",
                            "thumbnail": node.get("main_picture", {}).get("large") or node.get("main_picture", {}).get("medium") or "",
                            "status": vault_status,
                            "progress": progress,
                            "total": total,
                            "genres": [g["name"] for g in node.get("genres", [])],
                            "description": node.get("synopsis", ""),
                            "is_shared": bool(match.get("is_shared", False)) if match else False,
                        })
                save_items_batch(user["id"], batch_to_save)
                self.send_json({"success": True, "count": len(batch_to_save)})
            except Exception as e:
                self.send_json({"error": str(e)}, 400)
            return

        # Push to MyAnimeList
        if parsed.path == "/api/mal/push":
            token = data.get("token") or get_user_settings(user["id"]).get("mal_access_token", "")
            items = data.get("items", [])
            if not token:
                self.send_json({"error": "Connect your MyAnimeList account via OAuth first"}, 400)
                return
            synced = 0
            try:
                for item in items:
                    mtype = item.get("type", "anime")
                    if mtype not in ("anime", "manga"):
                        continue
                    mal_id = item.get("malId")
                    if not mal_id:
                        continue
                    st = item.get("status", "")
                    if mtype == "anime":
                        mal_st = {"Completed": "completed", "On Hold": "on_hold", "Dropped": "dropped", "Plan to Watch": "plan_to_watch"}.get(st, "watching")
                        form = {"status": mal_st, "num_watched_episodes": int(item.get("progress") or 0)}
                    else:
                        mal_st = {"Completed": "completed", "On Hold": "on_hold", "Dropped": "dropped", "Plan to Read": "plan_to_read"}.get(st, "reading")
                        form = {"status": mal_st, "num_read_chapters": int(item.get("progress") or 0)}
                    mal_api_request(f"https://api.myanimelist.net/v2/{mtype}/{mal_id}/my_list_status", "PUT", token, form)
                    synced += 1
                self.send_json({"success": True, "synced": synced})
            except Exception as e:
                self.send_json({"error": str(e)}, 400)
            return

        # Pull & Push for Simkl (Anime, K-Drama, TV Shows, Movies)
        if parsed.path == "/api/simkl/pull":
            uset = get_user_settings(user["id"])
            scfg = get_server_oauth_config()
            token = uset.get("simkl_access_token", "")
            if not token:
                self.send_json({"error": "Connect your Simkl account via 1-Click OAuth first"}, 400)
                return
            try:
                batch = pull_from_simkl(token, scfg.get("simkl_client_id", ""), get_all_items(user["id"]))
                save_items_batch(user["id"], batch)
                self.send_json({"success": True, "count": len(batch)})
            except Exception as e:
                self.send_json({"error": str(e)}, 400)
            return

        if parsed.path == "/api/simkl/push":
            uset = get_user_settings(user["id"])
            scfg = get_server_oauth_config()
            token = uset.get("simkl_access_token", "")
            if not token:
                self.send_json({"error": "Connect your Simkl account via 1-Click OAuth first"}, 400)
                return
            try:
                synced = push_to_simkl(token, scfg.get("simkl_client_id", ""), data.get("items", []))
                self.send_json({"success": True, "synced": synced})
            except Exception as e:
                self.send_json({"error": str(e)}, 400)
            return

        # Pull & Push for Trakt.tv (Movies, TV Shows, K-Dramas)
        if parsed.path == "/api/trakt/pull":
            uset = get_user_settings(user["id"])
            scfg = get_server_oauth_config()
            token = uset.get("trakt_access_token", "")
            if not token:
                self.send_json({"error": "Connect your Trakt.tv account via 1-Click OAuth first"}, 400)
                return
            try:
                batch = pull_from_trakt(token, scfg.get("trakt_client_id", ""), get_all_items(user["id"]))
                save_items_batch(user["id"], batch)
                self.send_json({"success": True, "count": len(batch)})
            except Exception as e:
                self.send_json({"error": str(e)}, 400)
            return

        if parsed.path == "/api/trakt/push":
            uset = get_user_settings(user["id"])
            scfg = get_server_oauth_config()
            token = uset.get("trakt_access_token", "")
            if not token:
                self.send_json({"error": "Connect your Trakt.tv account via 1-Click OAuth first"}, 400)
                return
            try:
                synced = push_to_trakt(token, scfg.get("trakt_client_id", ""), data.get("items", []))
                self.send_json({"success": True, "synced": synced})
            except Exception as e:
                self.send_json({"error": str(e)}, 400)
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
    parser = argparse.ArgumentParser(description="MediaVault Pro - Multi-User OAuth2 SQLite Server")
    parser.add_argument("--lan", action="store_true", help="Enable LAN & Tailscale IP mode")
    parser.add_argument("--tailscale", action="store_true", help="Start tailscale serve --bg")
    parser.add_argument("--port", type=int, default=8080, help="Port to serve on (default: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")
    args = parser.parse_args()

    PORT = args.port
    LAN_MODE = bool(args.lan)
    init_sqlite_db()

    if args.tailscale:
        start_tailscale_serve(PORT)

    bind_host = "0.0.0.0" if LAN_MODE else "127.0.0.1"
    local_url = f"http://localhost:{PORT}/index.html"
    print("=" * 72)
    print(f"  MediaVault Pro Running -> {local_url}")
    print("  Default Admin Login    -> username: admin | password: admin123")
    print("=" * 72)

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(local_url)).start()

    server = DualProtocolHTTPServer((bind_host, PORT), MediaVaultHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()