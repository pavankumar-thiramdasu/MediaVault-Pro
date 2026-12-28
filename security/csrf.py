# ==============================================================================
# MediaVault Pro v6.2 — CSRF Verification, Trusted Proxy & Host Header Guard
# ==============================================================================
# [STUDY NOTE]:
# - Protects all state-changing API endpoints (POST/PUT/DELETE/PATCH) with
#   constant-time X-CSRF-Token verification and Origin vs. Host checks.
# - Prevents Host-header spoofing and X-Forwarded-Proto hijacking during OAuth
#   redirects unless the request arrives from an explicitly trusted proxy IP.
# ==============================================================================

import re
import secrets
import urllib.parse

import config
from security.sessions import get_user_by_session

_HOST_RE = re.compile(r"^[a-zA-Z0-9.\-_:\[\]]+$")


def verify_csrf_token(session_token: str, provided_csrf: str) -> bool:
    """Verifies that provided_csrf matches the active session's CSRF token in constant time."""
    if not session_token or not provided_csrf:
        return False
    user = get_user_by_session(session_token, update_activity=False)
    if not user or not user.get("csrf_token"):
        return False
    return secrets.compare_digest(str(user["csrf_token"]), str(provided_csrf))


def extract_hostname(host_header: str) -> str:
    h = str(host_header or "").strip().lower()
    if not h or not _HOST_RE.match(h):
        return ""
    if h.startswith("["):
        end_bracket = h.find("]")
        if end_bracket == -1:
            return ""
        return h[: end_bracket + 1]
    return h.split(":", 1)[0]


def is_trusted_proxy_request(remote_addr: str) -> bool:
    """
    Returns True only when reverse-proxy support is explicitly enabled via
    TRUSTED_PROXY_COUNT > 0 and the immediate peer IP is in TRUSTED_PROXY_IPS.
    """
    proxy_cnt = int(getattr(config, "TRUSTED_PROXY_COUNT", 0) or 0)
    if proxy_cnt <= 0:
        return False
    remote_peer = str(remote_addr or "").strip()
    trusted_ips = getattr(config, "TRUSTED_PROXY_IPS", ("127.0.0.1", "::1"))
    return remote_peer in trusted_ips or "*" in trusted_ips


def is_https_request(request, https_enabled: bool = False) -> bool:
    """
    Determines whether the current FastAPI Request arrived over HTTPS.
    Only trusts X-Forwarded-Proto when received from an explicitly configured
    trusted proxy.
    """
    scheme = str(getattr(request.url, "scheme", "http") or "http").lower()
    if scheme == "https" or https_enabled:
        return True
    client_host = request.client.host if getattr(request, "client", None) else ""
    if is_trusted_proxy_request(client_host):
        forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        if forwarded_proto == "https":
            return True
    return False


def is_allowed_host_header(host_header: str, lan_mode: bool = False) -> bool:
    """
    Validates a Host header against config.ALLOWED_HOSTS, CANONICAL_BASE_URL,
    and (when lan_mode is active) local LAN/Tailscale addresses.
    """
    raw_host = str(host_header or "").strip()
    if not raw_host or not _HOST_RE.match(raw_host):
        return False
    hostname = extract_hostname(raw_host)
    if not hostname:
        return False

    allowed = set(
        h.lower() for h in getattr(config, "ALLOWED_HOSTS", ("localhost", "127.0.0.1", "[::1]"))
    )
    allowed.update({"localhost", "127.0.0.1", "[::1]", "::1", "testserver"})

    canonical = str(getattr(config, "CANONICAL_BASE_URL", "") or "").strip()
    if canonical:
        parsed_c = urllib.parse.urlparse(canonical)
        if parsed_c.netloc:
            allowed.add(parsed_c.netloc.lower())
            allowed.add(extract_hostname(parsed_c.netloc))

    if lan_mode:
        from network import detect_lan_ip, detect_tailscale_ip, detect_tailscale_dns
        for dynamic_host in (detect_lan_ip(), detect_tailscale_ip(), detect_tailscale_dns()):
            if dynamic_host:
                allowed.add(str(dynamic_host).strip().lower())

    return raw_host.lower() in allowed or hostname in allowed


def get_request_base_url(request, port: int = 8080, lan_mode: bool = False, https_enabled: bool = False) -> str:
    """
    Returns the validated canonical base URL for OAuth redirects.
    Uses CANONICAL_BASE_URL when configured; otherwise validates the incoming
    Host header against the strict host allowlist. Raises ValueError if untrusted.
    """
    canonical = str(getattr(config, "CANONICAL_BASE_URL", "") or "").strip().rstrip("/")
    if canonical:
        parsed = urllib.parse.urlparse(canonical)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}"

    host = (request.headers.get("host") or "").strip()
    if not host or host == "testserver":
        return f"http://localhost:{port}"

    if not is_allowed_host_header(host, lan_mode=lan_mode):
        raise ValueError(
            f"Untrusted Host header '{host}'. Add it to MEDIAVAULT_ALLOWED_HOSTS or set MEDIAVAULT_CANONICAL_BASE_URL."
        )

    hostname = extract_hostname(host)
    scheme = (
        "https"
        if (is_https_request(request, https_enabled=https_enabled) and hostname not in ("localhost", "127.0.0.1", "[::1]"))
        else "http"
    )
    return f"{scheme}://{host}"