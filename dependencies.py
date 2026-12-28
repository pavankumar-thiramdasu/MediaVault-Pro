# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Request Dependencies & Auth Guards
# ==============================================================================
# [STUDY NOTE - FastAPI Dependency Injection]:
# - In FastAPI, `Depends(get_current_user)` and `Depends(require_admin)` replace
#   Flask's `@login_required` and `@admin_required` decorators.
# - This exact `Depends()` pattern is how you inject database sessions, user
#   contexts, and vector-store clients into RAG and LangGraph endpoints.
# ==============================================================================

from typing import Optional
from fastapi import Request, HTTPException, Depends
from fastapi.responses import HTMLResponse

import config
from database import redact_secrets
from security.sessions import get_user_by_session


def get_active_session_token(request: Request) -> str:
    """
    Reads the session token strictly from the HttpOnly 'mv_session' cookie.
    Never accepts session tokens from headers or URL query parameters.
    """
    return (request.cookies.get(config.SESSION_COOKIE_NAME) or "").strip()


def get_client_ip(request: Request) -> str:
    """Extracts the client IP address from the FastAPI Request."""
    if getattr(request, "client", None) and request.client.host:
        return request.client.host
    return "127.0.0.1"


def get_current_user_optional(request: Request) -> Optional[dict]:
    """Returns the authenticated user dict if a valid session cookie is present, or None."""
    if hasattr(request.state, "current_user"):
        return request.state.current_user
    tok = get_active_session_token(request)
    user = get_user_by_session(tok) if tok else None
    request.state.current_user = user
    request.state.session_token = tok
    return user


def get_current_user(request: Request) -> dict:
    """FastAPI dependency that enforces an active authenticated user session."""
    user = get_current_user_optional(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    """FastAPI dependency that enforces Administrator role privileges."""
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin privileges required.")
    return user


def render_oauth_popup_result_html(ok: bool, provider: str, err_msg: str = "") -> HTMLResponse:
    """Renders the self-closing HTML popup page returned after OAuth 2.0 callback completion."""
    if ok:
        html_out = f"""<!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"><title>Authentication Successful</title></head>
        <body style="background:#0f172a; color:#f8fafc; font-family:sans-serif; text-align:center; padding-top:50px;">
            <h2 style="color:#34d399;">✓ Connected {provider.upper()} Successfully!</h2>
            <p style="color:#94a3b8; font-size:13px;">Your personal token has been encrypted and saved to SQLite. Closing window...</p>
            <script>
                if (window.opener) {{
                    window.opener.postMessage({{ type: 'OAUTH_SUCCESS', provider: '{provider}' }}, window.location.origin);
                }}
                setTimeout(() => window.close(), 900);
            </script>
        </body>
        </html>"""
    else:
        safe_err = (
            redact_secrets(err_msg)
            .replace("&", "&")
            .replace("<", "<")
            .replace(">", ">")
        )
        html_out = f"""<!DOCTYPE html>
        <html>
        <head><meta charset="utf-8"><title>Authentication Failed</title></head>
        <body style="background:#0f172a; color:#f8fafc; font-family:sans-serif; text-align:center; padding-top:50px;">
            <h2 style="color:#f87171;">Authentication Failed</h2>
            <p style="color:#cbd5e1; font-size:13px; max-width:480px; margin:12px auto;">{safe_err}</p>
            <script>setTimeout(() => window.close(), 4000);</script>
        </body>
        </html>"""
    return HTMLResponse(content=html_out, status_code=200)