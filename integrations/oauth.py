# ==============================================================================
# MediaVault Pro v6.4 — OAuth 2.0 PKCE Authorize URL Builder & Callback Handler
# ==============================================================================

import base64
import hashlib
import urllib.parse

from database import (
    create_oauth_state,
    consume_oauth_state,
    get_user_settings,
    update_user_settings,
    log_security_event,
    log_error,
    add_user_notification,
)
from integrations.http_client import http_json_request, get_effective_oauth_creds

COMICK_AUTHORIZE_URL = "https://comick.dev/api/auth/oauth2/authorize"
COMICK_TOKEN_URL = "https://comick.dev/api/auth/oauth2/token"
COMICK_REVOKE_URL = "https://comick.dev/api/auth/oauth2/revoke"
COMICK_RESOURCE = "https://api.comick.dev/integrations/v1"
COMICK_SCOPES = "library:read library:write offline_access"

MANGABAKA_AUTHORIZE_URL = "https://mangabaka.org/auth/oauth2/authorize"
MANGABAKA_TOKEN_URL = "https://mangabaka.org/auth/oauth2/token"
MANGABAKA_SCOPES = "openid library.read library.write offline_access"


def _build_basic_auth_header(client_id: str, client_secret: str) -> str:
    raw = f"{urllib.parse.quote(client_id, safe='')}:{urllib.parse.quote(client_secret, safe='')}"
    b64 = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return f"Basic {b64}"


def build_oauth_authorize_url(user_id: str, provider: str, base_url: str):
    """
    Builds the provider OAuth 2.0 authorization URL and persists a single-use
    state token + PKCE code_verifier in SQLite bound to user_id and provider.
    """
    clean_uid = str(user_id or "").strip()
    if not clean_uid:
        return None, "Authentication required to start OAuth connection."

    provider = str(provider or "").lower().strip()
    if provider not in ("mal", "anilist", "simkl", "trakt", "comick", "mangabaka"):
        return None, f"Unsupported OAuth provider: {provider}"

    clean_base = str(base_url or "").strip().rstrip("/")
    parsed_base = urllib.parse.urlparse(clean_base)
    if parsed_base.scheme not in ("http", "https") or not parsed_base.netloc:
        return None, "Invalid server base URL for OAuth redirect."

    client_id, _ = get_effective_oauth_creds(clean_uid, provider)
    if not client_id:
        return None, f"Missing {provider.upper()} Client ID. Ask Admin to set it once in OAuth App Setup."

    if provider == "mal":
        redirect_uri = f"{clean_base}/index.html"
    else:
        redirect_uri = f"{clean_base}/api/oauth/callback/{provider}"

    ttl = 600 if provider in ("comick", "mangabaka") else 900
    state, verifier = create_oauth_state(clean_uid, provider, redirect_uri, ttl_seconds=ttl)

    if provider == "mal":
        params = {
            "response_type": "code",
            "client_id": client_id,
            "code_challenge_method": "plain",
            "code_challenge": verifier,
            "redirect_uri": redirect_uri,
            "state": state,
        }
        return f"https://myanimelist.net/v1/oauth2/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "anilist":
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
        }
        return f"https://anilist.co/api/v2/oauth/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "simkl":
        code_challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("utf-8")).digest())
            .rstrip(b"=")
            .decode("utf-8")
        )
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "scope": "media:read media:write",
        }
        return f"https://simkl.com/oauth2/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "trakt":
        code_challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("utf-8")).digest())
            .rstrip(b"=")
            .decode("utf-8")
        )
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"https://trakt.tv/oauth/authorize?{urllib.parse.urlencode(params)}", None

    if provider == "comick":
        code_challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("utf-8")).digest())
            .rstrip(b"=")
            .decode("utf-8")
        )
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": COMICK_SCOPES,
            "resource": COMICK_RESOURCE,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{COMICK_AUTHORIZE_URL}?{urllib.parse.urlencode(params)}", None

    if provider == "mangabaka":
        code_challenge = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("utf-8")).digest())
            .rstrip(b"=")
            .decode("utf-8")
        )
        params = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": MANGABAKA_SCOPES,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }
        return f"{MANGABAKA_AUTHORIZE_URL}?{urllib.parse.urlencode(params)}", None

    return None, f"Unsupported OAuth provider: {provider}"


def handle_oauth_callback(
    code: str,
    state: str = "",
    provider_hint: str = None,
    base_url: str = "http://localhost:8080",
    current_user_id: str = None,
):
    """
    Validates and atomically consumes the single-use OAuth state token from SQLite,
    strictly enforces that an active authenticated session matches the initiating user,
    and exchanges the authorization code for encrypted OAuth tokens.
    """
    if not code or not str(code).strip():
        return False, (provider_hint or "oauth"), "Missing authorization code."

    clean_curr_uid = str(current_user_id or "").strip()

    state_info, state_err = consume_oauth_state(state, expected_provider=provider_hint)
    if state_err or not state_info:
        log_error(
            "OAUTH_STATE_REJECTED",
            state_err or "Invalid state",
            f"provider_hint={provider_hint}",
            user_id=clean_curr_uid,
        )
        return False, (provider_hint or "oauth"), (state_err or "Invalid or expired OAuth state.")

    user_id = str(state_info.get("user_id") or "").strip()
    provider = state_info["provider"]
    verifier = state_info["verifier"]
    redirect_uri = state_info["redirect_uri"]

    # Fail-closed session check: require an active authenticated session matching the state owner
    if not clean_curr_uid or clean_curr_uid != user_id:
        log_security_event(
            clean_curr_uid or user_id,
            "",
            "OAUTH_USER_MISMATCH_BLOCKED",
            "127.0.0.1",
            f"Expected authenticated user {user_id} for {provider}, got '{clean_curr_uid or 'unauthenticated'}'",
        )
        return False, provider, "OAuth session mismatch or expired login session: please sign in and try again."

    client_id, client_secret = get_effective_oauth_creds(user_id, provider)

    try:
        if provider == "mal":
            form = {
                "client_id": client_id,
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": verifier,
                "redirect_uri": redirect_uri,
            }
            if client_secret:
                form["client_secret"] = client_secret
            token_data = http_json_request(
                "https://myanimelist.net/v1/oauth2/token",
                "POST",
                form_body=form,
                user_id=user_id,
            )

        elif provider == "anilist":
            payload = {
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
                "code": code,
            }
            token_data = http_json_request(
                "https://anilist.co/api/v2/oauth/token",
                "POST",
                json_body=payload,
                user_id=user_id,
            )

        elif provider == "simkl":
            payload = {
                "code": code,
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            }
            if client_secret:
                payload["client_secret"] = client_secret
            token_data = http_json_request(
                "https://api.simkl.com/oauth2/token",
                "POST",
                json_body=payload,
                user_id=user_id,
            )

        elif provider == "trakt":
            payload = {
                "code": code,
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            }
            try:
                token_data = http_json_request(
                    "https://api.trakt.tv/oauth/token",
                    "POST",
                    json_body=payload,
                    user_id=user_id,
                )
            except Exception:
                if client_secret:
                    payload["client_secret"] = client_secret
                    token_data = http_json_request(
                        "https://api.trakt.tv/oauth/token",
                        "POST",
                        json_body=payload,
                        user_id=user_id,
                    )
                else:
                    raise

        elif provider == "comick":
            form = {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
                "resource": COMICK_RESOURCE,
            }
            req_headers = {}
            if client_secret:
                req_headers["Authorization"] = _build_basic_auth_header(client_id, client_secret)
            else:
                form["client_id"] = client_id
            token_data = http_json_request(
                COMICK_TOKEN_URL,
                "POST",
                headers=req_headers,
                form_body=form,
                user_id=user_id,
            )

        elif provider == "mangabaka":
            form = {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            }
            req_headers = {}
            if client_secret:
                req_headers["Authorization"] = _build_basic_auth_header(client_id, client_secret)
            else:
                form["client_id"] = client_id
            token_data = http_json_request(
                MANGABAKA_TOKEN_URL,
                "POST",
                headers=req_headers,
                form_body=form,
                user_id=user_id,
            )

        else:
            return False, provider, "Unknown provider"

        access_token = (token_data.get("access_token") or "").strip()
        if not access_token:
            return False, provider, "No access_token returned from provider."

        to_save = {f"{provider}_access_token": access_token}
        if token_data.get("refresh_token"):
            to_save[f"{provider}_refresh_token"] = token_data["refresh_token"].strip()
        if token_data.get("scope"):
            to_save[f"{provider}_scope"] = str(token_data["scope"]).strip()

        if provider == "comick":
            try:
                me_data = http_json_request(
                    f"{COMICK_RESOURCE}/me",
                    "GET",
                    headers={"Authorization": f"Bearer {access_token}"},
                    user_id=user_id,
                    timeout=10,
                    max_retries=1,
                )
                if me_data and me_data.get("username"):
                    to_save["comick_username"] = str(me_data["username"]).strip()
            except Exception:
                pass

        update_user_settings(user_id, to_save)

        log_security_event(user_id, "", f"OAUTH_CONNECTED_{provider.upper()}", "127.0.0.1", "Encrypted token saved")
        add_user_notification(
            user_id,
            f"{provider.upper()} Connected",
            f"Successfully linked your {provider.upper()} account via OAuth.",
            badge="OAUTH",
        )
        return True, provider, None

    except Exception as e:
        log_error(f"OAUTH_{provider.upper()}", "OAuth callback token exchange failed", str(e), user_id=user_id)
        return False, provider, "Failed to exchange OAuth authorization code with provider."


def revoke_oauth_provider_tokens(user_id: str, provider: str) -> None:
    """Best-effort remote token revocation for providers that expose a revocation endpoint."""
    prov = str(provider or "").lower().strip()
    if prov != "comick":
        return

    settings = get_user_settings(user_id)
    client_id, client_secret = get_effective_oauth_creds(user_id, "comick")
    req_headers = {}
    if client_id and client_secret:
        req_headers["Authorization"] = _build_basic_auth_header(client_id, client_secret)

    for key in ("comick_refresh_token", "comick_access_token"):
        tok = (settings.get(key) or "").strip()
        if not tok:
            continue
        form = {"token": tok}
        if not client_secret and client_id:
            form["client_id"] = client_id
        try:
            http_json_request(
                COMICK_REVOKE_URL,
                "POST",
                headers=req_headers,
                form_body=form,
                user_id=user_id,
                timeout=8,
                max_retries=0,
            )
        except Exception:
            pass