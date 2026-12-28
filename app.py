import os
import sys
import ssl
import glob
import json
import socket
import sqlite3
import secrets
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
# MediaVault Pro - Local Python Web Server + SQLite DB + MAL Proxy + Tailscale
# ==============================================================================
# Modes:
#   1. python app.py
#      -> Local-Only Mode (127.0.0.1:8080). Not exposed to Wi-Fi or Tailscale IP.
#   2. python app.py --lan
#      -> Wi-Fi & Tailscale IP Mode (0.0.0.0:8080) over HTTPS:
#         - Same Wi-Fi  : https://<wifi-ip>:8080
#         - Tailscale IP: https://REDACTED_TAILSCALE_IP:8080 (when Tailscale app is running)
#   3. tailscale serve --bg 8080  (or python app.py --tailscale)
#      -> Tailscale MagicDNS HTTPS: https://your-device.tailnet.ts.net
# ==============================================================================

PORT = 8080
LAN_MODE = False
HTTPS_ENABLED = False
CERT_FILE = "mediavault.crt"
KEY_FILE = "mediavault.key"
DB_FILE = "mediavault.db"
BACKUP_DIR = "backups"
MAX_BODY_BYTES = 25 * 1024 * 1024  # 25 MB cap for POST payloads
DB_LOCK = threading.Lock()
PKCE_VERIFIER = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("utf-8")

DEFAULT_ANILIST_TOKEN = (
    ""
    ""
    ""
)
DEFAULT_MAL_CLIENT_ID = ""


def get_db_connection():
    """Returns a SQLite connection configured with WAL mode and busy timeout for concurrency."""
    conn = sqlite3.connect(DB_FILE, timeout=15.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


def create_rolling_backup(max_backups=5):
    """Creates a safe SQLite backup in ./backups before large batch operations."""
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
    """Creates the SQLite database tables for media items and API settings."""
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS media (
                id TEXT PRIMARY KEY,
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
                description TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        cur.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            ("mal_client_id", DEFAULT_MAL_CLIENT_ID),
        )
        cur.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            ("anilist_access_token", DEFAULT_ANILIST_TOKEN),
        )
        conn.commit()
        conn.close()


def get_all_items():
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM media")
        rows = cur.fetchall()
        conn.close()
    items = []
    for r in rows:
        d = dict(r)
        try:
            d["genres"] = json.loads(d["genres"]) if d["genres"] else []
        except Exception:
            d["genres"] = []
        items.append(d)
    return items


def save_item(item):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        _upsert_item_cursor(cur, item)
        conn.commit()
        conn.close()


def save_items_batch(items):
    """Saves a batch of items (e.g., from AniList or MAL sync) in a single fast SQLite transaction."""
    if not items:
        return
    with DB_LOCK:
        create_rolling_backup()
        conn = get_db_connection()
        cur = conn.cursor()
        for item in items:
            _upsert_item_cursor(cur, item)
        conn.commit()
        conn.close()
    print(f"[SQLite Batch Sync] Saved {len(items)} item(s) into {DB_FILE}")


def _upsert_item_cursor(cur, item):
    genres_json = json.dumps(item.get("genres") or [])
    cur.execute("""
        INSERT OR REPLACE INTO media (
            id, type, anilistId, malId, title, altTitles,
            thumbnail, status, progress, total, genres, links, description
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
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
    ))


def delete_item(item_id):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM media WHERE id = ?", (item_id,))
        conn.commit()
        conn.close()


def get_settings():
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("SELECT key, value FROM settings")
        res = {k: v for k, v in cur.fetchall()}
        conn.close()
    return res


def update_settings(data):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        for k, v in data.items():
            if v is not None:
                cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, str(v)))
        conn.commit()
        conn.close()


def detect_lan_ip():
    """Finds the laptop's real Wi-Fi / LAN IPv4 (192.168.x.x / 10.x.x.x), ignoring Tailscale 100.x.y.z."""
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
    """Detects Tailscale VPN IPv4 (e.g. REDACTED_TAILSCALE_IP) ONLY if Tailscale is currently running."""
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
    """Detects Tailscale MagicDNS hostname (e.g. your-device.tailnet.ts.net)."""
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
    """Checks if `tailscale serve` is actively hosting the given port right now."""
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
    """Runs `tailscale serve --bg <port>` to expose the local server on your Tailnet domain."""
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
    """Stops `tailscale serve` background hosting."""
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
    """Ensures Windows Firewall allows incoming Wi-Fi (192.168.x.x) & Tailscale connections on port & python.exe."""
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
    """Generates a local SSL certificate (mediavault.crt & mediavault.key) for HTTPS over Wi-Fi & Tailscale IP."""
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
    """
    Accepts BOTH HTTPS (TLS) and HTTP connections on the exact same port.
    Performs TLS detection and handshake inside each worker thread so the main accept
    loop never blocks and aborted self-signed cert probes never raise WinError 10038.
    """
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
    """Performs a server-side HTTP request to MyAnimeList API (no CORS restrictions)."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "MediaVaultPro/2.0",
    }
    body = None
    if form_data is not None:
        body = urllib.parse.urlencode(form_data).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


class MediaVaultHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print(f"[MediaVault] {self.address_string()} - {format % args}")

    def is_authorized_api_call(self):
        """
        Ensures /api/* calls come from the same-origin MediaVault UI via custom header.
        Blocks cross-origin websites from reading tokens or triggering state changes.
        """
        return self.headers.get("X-Requested-With") == "MediaVault"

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

        # 1. Handle MyAnimeList OAuth Redirect Callback on /index.html?code=...
        if "code" in query and parsed.path in ["/", "/index.html"]:
            auth_code = query["code"][0]
            settings = get_settings()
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
                        update_settings({"mal_access_token": token_data["access_token"]})
                        self.send_response(302)
                        self.send_header("Location", "/index.html?mal_auth=success")
                        self.end_headers()
                        return
            except urllib.error.HTTPError as e:
                err_msg = e.read().decode("utf-8", errors="ignore")
                print(f"[MAL OAuth Error] {err_msg}")

        # 2. Start 1-Click MAL OAuth (Top-level navigation)
        if parsed.path == "/api/mal/oauth-start":
            settings = get_settings()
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

        # Require custom header on JSON API endpoints to block cross-site reads
        if parsed.path.startswith("/api/"):
            if not self.is_authorized_api_call():
                self.send_json({"error": "Forbidden: Missing X-Requested-With header"}, 403)
                return

        # 3. API Status & Settings
        if parsed.path == "/api/status":
            self.send_json({"ok": True, "db": DB_FILE, "settings": get_settings()})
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

        # 5. Get All SQLite Media Items
        if parsed.path == "/api/items":
            self.send_json(get_all_items())
            return

        # 5b. Quietly handle favicon.ico
        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return

        # 6. Serve index.html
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

        # Save item(s) to SQLite
        if parsed.path == "/api/items":
            if isinstance(data, list):
                save_items_batch(data)
                self.send_json({"success": True, "count": len(data)})
            else:
                save_item(data)
                print(f"[SQLite Sync] Saved '{data.get('title', 'item')}' to {DB_FILE}")
                self.send_json({"success": True, "count": 1})
            return

        # Save settings to SQLite
        if parsed.path == "/api/settings":
            update_settings(data)
            self.send_json({"success": True})
            return

        # Start or Stop `tailscale serve --bg <PORT>` from the Web UI
        if parsed.path == "/api/tailscale-serve":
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

        # Pull Anime & Manga Lists from MyAnimeList (Server-side Proxy with Batch Transaction)
        if parsed.path == "/api/mal/pull":
            token = data.get("token") or get_settings().get("mal_access_token", "")
            if not token:
                self.send_json({"error": "Missing MAL Access Token"}, 400)
                return

            existing_items = get_all_items()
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
                        }
                        batch_to_save.append(item_obj)

                save_items_batch(batch_to_save)
                self.send_json({"success": True, "count": len(batch_to_save)})
            except urllib.error.HTTPError as e:
                err_body = e.read().decode("utf-8", errors="ignore")
                self.send_json({"error": f"MAL API HTTP {e.code}: {err_body}"}, 400)
            except Exception as e:
                self.send_json({"error": str(e)}, 500)
            return

        # Push Items to MyAnimeList (Server-side Proxy)
        if parsed.path == "/api/mal/push":
            token = data.get("token") or get_settings().get("mal_access_token", "")
            items = data.get("items", [])
            if not token:
                self.send_json({"error": "Missing MAL Access Token"}, 400)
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
                            save_item(item)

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

        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/items/"):
            item_id = urllib.parse.unquote(parsed.path.split("/api/items/")[1])
            delete_item(item_id)
            self.send_json({"success": True})
            return
        self.send_error(404, "Not found")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MediaVault Pro - Local SQLite, Wi-Fi HTTPS & Tailscale Server")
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
    print("  MediaVault Pro - Python SQLite Server (WAL Mode + CSRF Protected)")
    print("=" * 72)
    print(f"  Local SQLite DB        : {os.path.abspath(DB_FILE)}")
    print(f"  Rolling Backups Folder : {os.path.abspath(BACKUP_DIR)}")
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