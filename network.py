# ==============================================================================
# MediaVault Pro v6.0 — LAN/Tailscale Discovery, TLS & Dual-Protocol WSGI Server
# ==============================================================================

import os
import sys
import ssl
import json
import socket
import ipaddress
import subprocess
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

import config

CERT_FILE = config.resolve_project_path("mediavault.crt")
KEY_FILE = config.resolve_project_path("mediavault.key")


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
    """
    Generates a local self-signed X.509 certificate using the 'cryptography'
    package declared in requirements.txt (or OpenSSL CLI fallback).
    Never installs packages dynamically at runtime.
    """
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
        print(f"[HTTPS Cert Notice] Cryptography cert generation skipped ({e}); checking OpenSSL fallback...")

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


class DualProtocolWSGIRequestHandler(WSGIRequestHandler):
    """
    WSGI adapter handler for Flask that detects whether the underlying socket
    was wrapped in TLS and sets wsgi.url_scheme = 'https' accordingly.
    """
    def get_environ(self):
        env = super().get_environ()
        if isinstance(self.connection, ssl.SSLSocket):
            env["wsgi.url_scheme"] = "https"
            env["HTTPS"] = "on"
        return env

    def log_message(self, format, *args):
        from db import redact_secrets
        safe_line = redact_secrets(format % args)
        print(f"[MediaVault Flask] {self.address_string()} - {safe_line}")


class DualProtocolHTTPServer(ThreadingHTTPServer):
    """Legacy BaseHTTPRequestHandler-compatible dual HTTP/HTTPS server."""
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
        except (ssl.SSLError, ConnectionError, OSError, socket.timeout):
            pass
        except Exception:
            self.handle_error(request, client_address)
        finally:
            self.shutdown_request(request)


class DualProtocolWSGIServer(DualProtocolHTTPServer, WSGIServer):
    """
    Multi-threaded WSGI Server that accepts both HTTP (e.g., localhost:8080)
    and HTTPS (e.g., 192.168.x.x:8080 or 100.x.y.z:8080) on the same port and
    dispatches requests into the Flask WSGI application.
    """
    def __init__(self, server_address, wsgi_app, ssl_context=None):
        super().__init__(server_address, DualProtocolWSGIRequestHandler, ssl_context=ssl_context)
        self.set_app(wsgi_app)