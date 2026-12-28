import os
import sys
import json
import socket
import sqlite3
import secrets
import base64
import argparse
import threading
import webbrowser
import subprocess
import urllib.parse
import urllib.request
import urllib.error
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

# ==============================================================================
# MediaVault Pro - Local Python Web Server + SQLite DB + MAL Proxy + Tailscale
# ==============================================================================
# Features:
# 1. Zero external dependencies required (uses Python's built-in standard library!)
# 2. Local SQLite Database ('mediavault.db') for permanent offline storage.
# 3. Server-side MyAnimeList (MAL) API Proxy (solves browser CORS errors 100%).
# 4. Built-in 1-Click MAL OAuth 2.0 handler on http://localhost:8080/index.html.
# 5. Binds to 0.0.0.0:8080 so you can access your vault on Mobile / Tablet via
#    same Wi-Fi or Tailscale VPN (automatically detects your Tailscale IP!).
#
# Usage:
#   python app.py
# ==============================================================================

PORT = 8080
DB_FILE = "mediavault.db"
PKCE_VERIFIER = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("utf-8")


def init_sqlite_db():
    """Creates the SQLite database tables for media items and API settings."""
    conn = sqlite3.connect(DB_FILE)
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
    # Set default MAL Client ID if not already stored
    cur.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        ("mal_client_id", ""),
    )
    conn.commit()
    conn.close()


def get_all_items():
    conn = sqlite3.connect(DB_FILE)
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
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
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
    conn.commit()
    conn.close()


def delete_item(item_id):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("DELETE FROM media WHERE id = ?", (item_id,))
    conn.commit()
    conn.close()


def get_settings():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("SELECT key, value FROM settings")
    res = {k: v for k, v in cur.fetchall()}
    conn.close()
    return res


def update_settings(data):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    for k, v in data.items():
        if v is not None:
            cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, str(v)))
    conn.commit()
    conn.close()


def detect_lan_ip():
    """Finds the laptop's local Wi-Fi / LAN IPv4 address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def detect_tailscale_ip():
    """Detects Tailscale VPN IPv4 (100.x.y.z) via CLI or network interfaces."""
    try:
        out = subprocess.check_output(["tailscale", "ip", "-4"], stderr=subprocess.DEVNULL, timeout=2)
        ip = out.decode("utf-8").strip().splitlines()[0]
        if ip.startswith("100."):
            return ip
    except Exception:
        pass

    # Fallback: scan host interfaces for Tailscale 100.x.y.z address
    try:
        hostname = socket.gethostname()
        for addr in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = addr[4][0]
            if ip.startswith("100."):
                return ip
    except Exception:
        pass
    return None


def detect_tailscale_dns():
    """Detects Tailscale MagicDNS hostname (e.g. laptop.tailxxxx.ts.net) if available."""
    try:
        out = subprocess.check_output(["tailscale", "status", "--json"], stderr=subprocess.DEVNULL, timeout=2)
        data = json.loads(out.decode("utf-8"))
        dns_name = data.get("Self", {}).get("DNSName", "").rstrip(".")
        if dns_name:
            return dns_name
    except Exception:
        pass
    return None


def start_tailscale_serve(port):
    """Runs `tailscale serve --bg <port>` to expose the local server on your Tailnet."""
    try:
        subprocess.run(
            ["tailscale", "serve", "--bg", str(port)],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=8,
        )
        return True, f"tailscale serve --bg {port} enabled!"
    except FileNotFoundError:
        return False, "Tailscale CLI not found in PATH."
    except subprocess.CalledProcessError as e:
        err = e.stderr.decode("utf-8", errors="ignore").strip()
        return False, err or "Failed to run tailscale serve."
    except Exception as e:
        return False, str(e)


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
        # Clean console logging
        print(f"[MediaVault] {self.address_string()} - {format % args}")

    def send_json(self, data, status=200):
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(parsed.query)

        # 1. Handle MyAnimeList OAuth Redirect Callback on /index.html?code=...
        if "code" in query and parsed.path in ["/", "/index.html"]:
            auth_code = query["code"][0]
            settings = get_settings()
            client_id = settings.get("mal_client_id", "")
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

        # 2. Start 1-Click MAL OAuth
        if parsed.path == "/api/mal/oauth-start":
            settings = get_settings()
            client_id = settings.get("mal_client_id", "")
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

        # 3. API Status & Settings
        if parsed.path == "/api/status":
            self.send_json({"ok": True, "db": DB_FILE, "settings": get_settings()})
            return

        # 4. Network & Tailscale Info
        if parsed.path == "/api/network-info":
            self.send_json({
                "port": PORT,
                "db_path": os.path.abspath(DB_FILE),
                "lan_ip": detect_lan_ip(),
                "tailscale_ip": detect_tailscale_ip(),
                "tailscale_dns": detect_tailscale_dns(),
            })
            return

        # 5. Get All SQLite Media Items
        if parsed.path == "/api/items":
            self.send_json(get_all_items())
            return

        # 6. Serve index.html
        if parsed.path in ["/", "/index.html"]:
            try:
                with open("index.html", "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
            except FileNotFoundError:
                self.send_error(404, "index.html not found in current folder")
            return

        self.send_error(404, "Not Found")

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        data = json.loads(raw_body)

        # Save item(s) to SQLite
        if parsed.path == "/api/items":
            if isinstance(data, list):
                for item in data:
                    save_item(item)
            else:
                save_item(data)
            self.send_json({"success": True})
            return

        # Save settings to SQLite
        if parsed.path == "/api/settings":
            update_settings(data)
            self.send_json({"success": True})
            return

        # Enable `tailscale serve --bg <PORT>` from the Web UI
        if parsed.path == "/api/tailscale-serve":
            ok, msg = start_tailscale_serve(PORT)
            self.send_json({
                "success": ok,
                "message": msg,
                "tailscale_dns": detect_tailscale_dns(),
                "port": PORT,
            }, 200 if ok else 400)
            return

        # Pull Anime & Manga Lists from MyAnimeList (Server-side Proxy)
        if parsed.path == "/api/mal/pull":
            token = data.get("token") or get_settings().get("mal_access_token", "")
            if not token:
                self.send_json({"error": "Missing MAL Access Token"}, 400)
                return

            existing_items = get_all_items()
            count = 0
            try:
                # Pull both Anime and Manga from MAL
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
                        title = node.get("title", "Untitled")

                        # Map MAL status to Vault status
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
                        alt_str = " | ".join(dict.fromkeys([a for a in alt_list if a and a != title]))

                        match = next(
                            (
                                i for i in existing_items
                                if i.get("malId") == mal_id or i.get("title", "").lower() == title.lower()
                            ),
                            None,
                        )

                        item_obj = {
                            **(match or {}),
                            "id": match["id"] if match else f"mal-{mtype}-{mal_id}",
                            "type": mtype,
                            "malId": mal_id,
                            "title": title,
                            "altTitles": alt_str or (match.get("altTitles", "") if match else ""),
                            "thumbnail": node.get("main_picture", {}).get("large")
                            or node.get("main_picture", {}).get("medium")
                            or (match.get("thumbnail", "") if match else ""),
                            "status": vault_status,
                            "progress": progress,
                            "total": total,
                            "genres": [g["name"] for g in node.get("genres", [])],
                            "description": node.get("synopsis", ""),
                        }
                        save_item(item_obj)
                        count += 1

                self.send_json({"success": True, "count": count})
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

                    # Automatically resolve MAL ID if missing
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
                        if st == "Completed": mal_st = "completed"
                        elif st == "On Hold": mal_st = "on_hold"
                        elif st == "Dropped": mal_st = "dropped"
                        elif st in ["Plan to Watch", "Plan to Read"]: mal_st = "plan_to_watch"
                        form = {"status": mal_st, "num_watched_episodes": int(item.get("progress") or 0)}
                    else:
                        mal_st = "reading"
                        if st == "Completed": mal_st = "completed"
                        elif st == "On Hold": mal_st = "on_hold"
                        elif st == "Dropped": mal_st = "dropped"
                        elif st in ["Plan to Read", "Plan to Watch"]: mal_st = "plan_to_read"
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
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/items/"):
            item_id = urllib.parse.unquote(parsed.path.split("/api/items/")[1])
            delete_item(item_id)
            self.send_json({"success": True})
            return
        self.send_error(404, "Not found")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MediaVault Pro - Local SQLite, LAN & Tailscale Server")
    parser.add_argument("--lan", action="store_true", help="Serve on 0.0.0.0 for Local Wi-Fi & Tailscale (enabled by default)")
    parser.add_argument("--tailscale", action="store_true", help="Automatically run 'tailscale serve --bg <port>' on startup")
    parser.add_argument("--port", type=int, default=8080, help="Port to serve on (default: 8080 to match MAL OAuth redirect)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open index.html in the default browser")
    args = parser.parse_args()

    PORT = args.port
    init_sqlite_db()
    lan_ip = detect_lan_ip()
    ts_ip = detect_tailscale_ip()
    ts_dns = detect_tailscale_dns()

    if args.tailscale:
        ok, ts_msg = start_tailscale_serve(PORT)
        print(f"[Tailscale Serve] {ts_msg}")

    local_url = f"http://localhost:{PORT}/index.html"

    print("=" * 68)
    print("  MediaVault Pro - Python SQLite, Wi-Fi & Tailscale Server Running!")
    print("=" * 68)
    print(f"  Local SQLite DB     : {os.path.abspath(DB_FILE)}")
    print(f"  Laptop Browser URL  : {local_url}  (Auto-opening...)")
    print(f"  Same Wi-Fi (LAN)    : http://{lan_ip}:{PORT}")
    if ts_ip:
        print(f"  Tailscale Direct IP : http://{ts_ip}:{PORT}  (Works immediately!)")
    if ts_dns:
        print(f"  Tailscale Serve URL : https://{ts_dns}  (via: tailscale serve --bg {PORT})")
    else:
        print(f"  Tailscale Serve Cmd : tailscale serve --bg {PORT}  (or run: python app.py --tailscale)")
    print("=" * 68)

    # Automatically open index.html in the default desktop browser
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(local_url)).start()

    server = ThreadingHTTPServer(("0.0.0.0", PORT), MediaVaultHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.server_close()