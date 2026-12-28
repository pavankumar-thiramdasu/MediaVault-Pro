# ==============================================================================
# MediaVault Pro v6.2 — Resilient HTTP/JSON Client & Credential Resolver
# ==============================================================================
# [STUDY NOTE]:
# - Centralizes all outbound REST and GraphQL HTTP requests with automatic
#   HTTP 429/502/503/504 retry backoff and socket timeout handling.
# - Always executes outside SQLite transactions so slow external APIs never lock
#   your local database.
# ==============================================================================

import time
import json
import socket
import urllib.parse
import urllib.request
import urllib.error

from database import (
    DEFAULT_MAL_CLIENT_ID,
    get_server_oauth_config,
    get_user_settings,
    log_error,
)


def http_json_request(
    url: str,
    method: str = "GET",
    headers: dict = None,
    json_body=None,
    form_body: dict = None,
    user_id: str = "",
    timeout: int = 20,
    max_retries: int = 2,
):
    """
    Resilient HTTP client with automatic HTTP 429 & socket timeout backoff.
    Executes outside database transactions so network latency never blocks SQLite.
    """
    req_headers = {
        "Accept": "application/json",
        "User-Agent": "MediaVaultPro/6.2 (Self-Hosted Local Tracker)",
        **(headers or {}),
    }
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    elif form_body is not None:
        data = urllib.parse.urlencode(form_body).encode("utf-8")
        req_headers["Content-Type"] = "application/x-www-form-urlencoded"

    last_err = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="ignore")
            if e.code in (429, 502, 503, 504) and attempt < max_retries:
                retry_after = e.headers.get("Retry-After") if e.headers else None
                wait_sec = (
                    float(retry_after)
                    if (retry_after and str(retry_after).isdigit())
                    else (2.5 * (attempt + 1))
                )
                time.sleep(min(wait_sec, 8.0))
                last_err = e
                continue
            log_error(
                source=f"HTTP_{e.code}_{method}",
                message=f"Request failed: {method} {url}",
                details=err_body[:1000],
                user_id=user_id,
            )
            raise Exception(f"HTTP {e.code}: {err_body}") from e
        except (socket.timeout, urllib.error.URLError, TimeoutError) as e:
            last_err = e
            if attempt < max_retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            log_error(
                source=f"TIMEOUT_{method}",
                message=f"Network timeout: {method} {url}",
                details=str(e),
                user_id=user_id,
            )
            raise Exception(f"Network timeout on {url}: {e}") from e
        except Exception as e:
            log_error(
                source=f"NET_ERR_{method}",
                message=f"Network error: {method} {url}",
                details=str(e),
                user_id=user_id,
            )
            raise
    raise Exception(f"Request failed after retries: {last_err}")


def get_effective_oauth_creds(user_id: str, provider: str):
    """
    Retrieves decrypted OAuth Client ID and Client Secret for the provider.
    Checks per-user overrides first, falling back to server-wide OAuth config.
    """
    srv = get_server_oauth_config()
    usr = get_user_settings(user_id)
    cid_key = f"{provider}_client_id"
    sec_key = f"{provider}_client_secret"

    client_id = usr.get(cid_key) or srv.get(cid_key) or ""
    client_secret = usr.get(sec_key) or srv.get(sec_key) or ""
    if provider == "mal" and not client_id:
        client_id = DEFAULT_MAL_CLIENT_ID
    return client_id.strip(), client_secret.strip()


def _resolve_active_token(user_id: str, provider: str, override_token: str = None) -> str:
    """Retrieves the user's decrypted OAuth access_token from SQLite."""
    db_tok = get_user_settings(user_id).get(f"{provider}_access_token", "").strip()
    ov_tok = (override_token or "").strip()
    return db_tok or ov_tok