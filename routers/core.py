# ==============================================================================
# MediaVault Pro v6.4 (FastAPI) — Core Static Shell, PWA, Cover Proxy & MAL Auth
# ==============================================================================

import os
import urllib.parse
import httpx
from fastapi import APIRouter, Request, Query
from fastapi.responses import Response, RedirectResponse, FileResponse

import config
import network
from dependencies import get_current_user_optional, render_oauth_popup_result_html
from integrations.oauth import handle_oauth_callback
from security.csrf import get_request_base_url

router = APIRouter(tags=["Core UI & Static Assets"])

ALLOWED_COVER_PROXY_HOSTS = {"uploads.mangadex.org"}

APP_ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">
  <defs>
    <linearGradient id="grad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#4f46e5" />
      <stop offset="100%" stop-color="#9333ea" />
    </linearGradient>
  </defs>
  <rect width="128" height="128" rx="28" fill="url(#grad)" />
  <path d="M34 38h60a6 6 0 0 1 6 6v40a6 6 0 0 1-6 6H34a6 6 0 0 1-6-6V44a6 6 0 0 1 6-6z" fill="#0f172a" opacity="0.85" />
  <path d="M42 50h44M42 62h32M42 74h20" stroke="#f8fafc" stroke-width="6" stroke-linecap="round" />
</svg>"""

PWA_MANIFEST_JSON = """{
  "name": "MediaVault Pro v6.4",
  "short_name": "MediaVault",
  "start_url": "/index.html",
  "scope": "/",
  "display": "standalone",
  "background_color": "#0f172a",
  "theme_color": "#4f46e5",
  "icons": [
    {
      "src": "/icon.svg",
      "sizes": "128x128",
      "type": "image/svg+xml"
    }
  ]
}"""


@router.get("/favicon.ico")
@router.get("/icon.svg")
def serve_app_icon():
    return Response(
        content=APP_ICON_SVG,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/manifest.json")
def serve_manifest():
    return Response(content=PWA_MANIFEST_JSON, media_type="application/manifest+json")


@router.get("/cover-proxy")
def proxy_mangadex_cover(request: Request, url: str = Query(..., min_length=12, max_length=1024)):
    """
    Authenticated, allowlisted image proxy for MangaDex cover art.
    MangaDex blocks direct browser hotlinking (third-party Referer headers) and
    requires backend proxying with a non-spoofed User-Agent.
    """
    user = get_current_user_optional(request)
    if not user:
        return Response(content="Authentication required", status_code=401)

    parsed = urllib.parse.urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or host not in ALLOWED_COVER_PROXY_HOSTS
        or not parsed.path.startswith("/covers/")
        or ".." in parsed.path
    ):
        return Response(content="Unsupported cover host", status_code=400)

    clean_url = f"https://{host}{parsed.path}"
    try:
        with httpx.Client(timeout=10.0, follow_redirects=False) as client:
            resp = client.get(
                clean_url,
                headers={
                    "User-Agent": "MediaVaultPro/6.4 (local-first personal media tracker)",
                    "Accept": "image/avif,image/webp,image/png,image/jpeg,*/*;q=0.8",
                },
            )
        content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
        if resp.status_code != 200 or not content_type.startswith("image/"):
            return Response(content="Cover unavailable", status_code=502)

        return Response(
            content=resp.content,
            media_type=content_type,
            headers={"Cache-Control": "public, max-age=604800"},
        )
    except Exception:
        return Response(content="Cover proxy fetch failed", status_code=502)


@router.get("/sw.js")
def serve_service_worker():
    sw_path = config.resolve_project_path("sw.js")
    if os.path.isfile(sw_path):
        with open(sw_path, "rb") as f:
            content = f.read()
        return Response(
            content=content,
            media_type="application/javascript",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Service-Worker-Allowed": "/",
            },
        )
    return Response(
        content="// Service Worker not found",
        status_code=404,
        media_type="application/javascript",
    )


@router.get("/")
@router.get("/index.html")
def serve_index_or_mal_callback(request: Request):
    # Handle OAuth redirect landing on /index.html?code=... (used by MyAnimeList)
    q_params = request.query_params
    if "code" in q_params or ("error" in q_params and "state" in q_params):
        if "code" not in q_params:
            err = q_params.get("error", "cancelled")
            return RedirectResponse(url=f"/index.html?oauth_error={urllib.parse.quote(err)}")
        user = get_current_user_optional(request)
        try:
            base_url = get_request_base_url(
                request,
                port=network.PORT,
                lan_mode=network.LAN_MODE,
                https_enabled=network.HTTPS_ENABLED,
            )
        except ValueError as host_err:
            return render_oauth_popup_result_html(False, "mal", str(host_err))

        ok, provider, err_msg = handle_oauth_callback(
            code=q_params.get("code", ""),
            state=q_params.get("state", ""),
            provider_hint=None,
            base_url=base_url,
            current_user_id=user["id"] if user else None,
        )
        return render_oauth_popup_result_html(ok, provider, err_msg)

    index_path = config.resolve_project_path("index.html")
    if not os.path.isfile(index_path):
        return Response(content="index.html not found", status_code=404)
    with open(index_path, "rb") as f:
        content = f.read()
    return Response(
        content=content,
        media_type="text/html",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/static/{filename:path}")
def serve_static_files(filename: str):
    safe_dir = config.resolve_project_path("static")
    target = os.path.abspath(os.path.join(safe_dir, filename))
    if not target.startswith(safe_dir) or not os.path.isfile(target):
        return Response(content="Static file not found", status_code=404)
    # Force revalidation on JS, CSS, and HTML partials so edits on disk load immediately
    cache_hdr = "no-cache" if filename.endswith((".js", ".css", ".html")) else "public, max-age=3600"
    return FileResponse(target, headers={"Cache-Control": cache_hdr})