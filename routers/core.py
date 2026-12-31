# ==============================================================================
# MediaVault Pro v7.1 (FastAPI) — Core Static Shell, PWA, Cover Proxy,
# 1-Click Bookmarklet Bridge (/quick-link) & MAL OAuth Callback
# ==============================================================================

import html
import json
import os
import urllib.parse
import httpx
from fastapi import APIRouter, Request, Query
from fastapi.responses import Response, RedirectResponse, FileResponse, HTMLResponse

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
  "name": "MediaVault Pro v7.1",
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


def _safe_json_for_script(obj) -> str:
    return json.dumps(obj).replace("</", "<\\/")


def _is_valid_http_url(url: str) -> bool:
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
        return parsed.scheme in ("http", "https") and bool(parsed.netloc)
    except Exception:
        return False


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


@router.get("/quick-link")
def serve_quick_link_popup(request: Request):
    """
    Same-origin 1-Click Browser Bookmarklet popup bridge.
    Works across Cloudflare & strict-CSP sites while keeping HttpOnly cookies,
    CSRF protection, and explicit user confirmation intact before writing.
    """
    raw_url = (request.query_params.get("url") or "").strip()
    raw_title = (request.query_params.get("title") or "").strip()
    user = get_current_user_optional(request)

    if not user:
        return HTMLResponse(
            content="""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>MediaVault Quick-Link</title></head>
<body style="margin:0;background:#0b0f19;color:#f1f5f9;font-family:system-ui,sans-serif;display:flex;align-items:center;justify-content:center;min-height:100vh;padding:20px;box-sizing:border-box;">
  <div style="max-width:420px;width:100%;background:#0f172a;border:1px solid #1e293b;border-radius:16px;padding:24px;text-align:center;">
    <h2 style="margin:0 0 8px;font-size:18px;color:#f8fafc;">🔒 Sign In to MediaVault First</h2>
    <p style="margin:0 0 18px;font-size:13px;color:#94a3b8;">Your MediaVault session is locked. Unlock your vault once, then click the bookmarklet again.</p>
    <a href="/index.html" target="_blank" style="display:inline-block;padding:10px 18px;background:#4f46e5;color:#fff;border-radius:10px;text-decoration:none;font-size:13px;font-weight:700;">Open MediaVault ↗</a>
  </div>
</body>
</html>""",
            status_code=200,
        )

    valid_url = _is_valid_http_url(raw_url)
    boot_data = {
        "url": raw_url if valid_url else "",
        "page_title": raw_title,
        "valid_url": valid_url,
        "csrf": user.get("csrf_token", ""),
        "username": user.get("username", ""),
    }

    safe_url_disp = html.escape(raw_url[:160] or "(missing URL)")
    safe_title_disp = html.escape(raw_title[:160] or "Active Tab")
    initial_status_cls = "status" if valid_url else "status err"
    initial_status_msg = (
        "Review this page and click Save Link to match or add it to your vault."
        if valid_url
        else "Invalid URL: only http:// and https:// links can be saved."
    )
    confirm_btn_html = (
        '<button id="ql-confirm-btn" type="button" class="btn btn-primary">Match &amp; Save Link</button>'
        if valid_url
        else ""
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Send to MediaVault Pro</title>
<style>
  body {{ margin:0; background:#0b0f19; color:#f1f5f9; font-family:system-ui,-apple-system,sans-serif; padding:18px; box-sizing:border-box; }}
  .card {{ max-width:480px; margin:0 auto; background:#0f172a; border:1px solid #1e293b; border-radius:16px; padding:18px; box-shadow:0 16px 40px rgba(0,0,0,0.45); }}
  .badge {{ display:inline-block; font-size:10px; font-weight:700; text-transform:uppercase; padding:3px 8px; border-radius:999px; background:rgba(79,70,229,0.22); color:#a5b4fc; border:1px solid rgba(99,102,241,0.4); }}
  .title {{ font-size:15px; font-weight:700; margin:10px 0 4px; color:#fff; }}
  .url {{ font-size:11px; color:#94a3b8; font-family:ui-monospace,monospace; word-break:break-all; margin:0 0 14px; }}
  .status {{ font-size:13px; padding:10px 12px; border-radius:10px; background:#020617; border:1px solid #1e293b; margin-bottom:12px; }}
  .ok {{ border-color:rgba(16,185,129,0.45); color:#34d399; background:rgba(16,185,129,0.1); }}
  .err {{ border-color:rgba(244,63,94,0.45); color:#fda4af; background:rgba(244,63,94,0.1); }}
  .cand {{ display:flex; align-items:center; justify-content:space-between; gap:10px; padding:9px 10px; border-radius:10px; background:#020617; border:1px solid #1e293b; margin-bottom:8px; }}
  .btn {{ cursor:pointer; border:none; border-radius:9px; padding:7px 12px; font-size:12px; font-weight:700; }}
  .btn:disabled {{ opacity:0.6; cursor:not-allowed; }}
  .btn-primary {{ background:#4f46e5; color:#fff; }}
  .btn-emerald {{ background:#059669; color:#fff; }}
  .btn-ghost {{ background:#1e293b; color:#cbd5e1; }}
  .row {{ display:flex; gap:8px; flex-wrap:wrap; margin-top:12px; }}
</style>
</head>
<body>
  <div class="card">
    <span class="badge">MediaVault v7.1 • Quick-Link</span>
    <div class="title">{safe_title_disp}</div>
    <div class="url">{safe_url_disp}</div>
    <div id="ql-status" class="{initial_status_cls}">{initial_status_msg}</div>
    <div id="ql-candidates"></div>
    <div id="ql-actions" class="row">
      {confirm_btn_html}
      <button id="ql-cancel-btn" type="button" class="btn btn-ghost">Cancel</button>
    </div>
  </div>
<script>
const BOOT = {_safe_json_for_script(boot_data)};
const statusEl = document.getElementById('ql-status');
const candsEl = document.getElementById('ql-candidates');
const actionsEl = document.getElementById('ql-actions');

function esc(s) {{
  return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}}

function bindCloseButtons(root) {{
  (root || document).querySelectorAll('[data-close-window]').forEach((btn) => {{
    btn.addEventListener('click', () => window.close());
  }});
}}

async function sendQuickLink(extraPayload) {{
  if (!BOOT.valid_url || !BOOT.url) {{
    statusEl.className = 'status err';
    statusEl.textContent = 'Invalid URL: only http:// and https:// links can be saved.';
    return;
  }}
  statusEl.className = 'status';
  statusEl.textContent = 'Saving link to MediaVault...';
  try {{
    const res = await fetch('/api/items/quick-link', {{
      method: 'POST',
      credentials: 'same-origin',
      headers: {{
        'Content-Type': 'application/json',
        'X-Requested-With': 'MediaVault',
        'X-CSRF-Token': BOOT.csrf
      }},
      body: JSON.stringify(Object.assign({{ url: BOOT.url, page_title: BOOT.page_title }}, extraPayload || {{}}))
    }});
    const data = await res.json();
    if (!res.ok || !data.success) {{
      statusEl.className = 'status err';
      statusEl.textContent = data.error || 'Could not save link.';
      return;
    }}
    if (data.matched) {{
      candsEl.innerHTML = '';
      actionsEl.innerHTML = '<button type="button" class="btn btn-ghost" data-close-window="1">Close Window</button>';
      bindCloseButtons(actionsEl);
      statusEl.className = 'status ok';
      if (data.action === 'added_to_inbox') {{
        statusEl.textContent = '📥 Added "' + data.item.title + '" to your Inbox (To Review) with ' + data.label + ' link!';
      }} else if (data.already_present) {{
        statusEl.textContent = '✓ Already linked on "' + data.item.title + '" (' + data.label + ').';
      }} else {{
        statusEl.textContent = '✓ Linked ' + data.label + ' onto "' + data.item.title + '"!';
      }}
      setTimeout(() => window.close(), 1500);
      return;
    }}
    statusEl.className = 'status';
    statusEl.textContent = 'No exact auto-match for "' + (data.cleaned_title || BOOT.page_title) + '". Pick an entry or add to Inbox:';
    const list = data.candidates || [];
    candsEl.innerHTML = list.map((c) => (
      '<div class="cand">' +
        '<div><div style="font-size:12px;font-weight:700;color:#fff;">' + esc(c.title) + '</div>' +
        '<div style="font-size:10px;color:#94a3b8;">' + esc(c.type) + ' • ' + esc(c.status) + ' • Ch/Ep ' + (c.progress || 0) + '</div></div>' +
        '<button type="button" class="btn btn-primary" data-pick-id="' + esc(c.id) + '">Link Here</button>' +
      '</div>'
    )).join('');
    candsEl.querySelectorAll('[data-pick-id]').forEach((b) => {{
      b.addEventListener('click', () => sendQuickLink({{ item_id: b.getAttribute('data-pick-id') }}));
    }});
    actionsEl.innerHTML =
      '<button id="ql-add-inbox" type="button" class="btn btn-emerald">📥 Add "' + esc(data.cleaned_title || 'Title') + '" to Inbox</button>' +
      '<button type="button" class="btn btn-ghost" data-close-window="1">Cancel</button>';
    document.getElementById('ql-add-inbox').addEventListener('click', () => {{
      sendQuickLink({{ add_to_inbox_if_missing: true, media_type: data.inferred_type || 'manga' }});
    }});
    bindCloseButtons(actionsEl);
  }} catch (err) {{
    statusEl.className = 'status err';
    statusEl.textContent = 'Network error communicating with MediaVault.';
  }}
}}

const confirmBtn = document.getElementById('ql-confirm-btn');
if (confirmBtn) {{
  confirmBtn.addEventListener('click', () => {{
    confirmBtn.disabled = true;
    sendQuickLink();
  }});
}}
const cancelBtn = document.getElementById('ql-cancel-btn');
if (cancelBtn) {{
  cancelBtn.addEventListener('click', () => window.close());
}}
</script>
</body>
</html>"""
    return HTMLResponse(content=html_doc, status_code=200)


@router.get("/cover-proxy")
def proxy_mangadex_cover(request: Request, url: str = Query(..., min_length=12, max_length=1024)):
    """
    Authenticated, allowlisted image proxy for MangaDex cover art.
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
                    "User-Agent": "MediaVaultPro/7.1 (local-first personal media tracker)",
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
    safe_dir = os.path.abspath(config.resolve_project_path("static"))
    target = os.path.abspath(os.path.join(safe_dir, filename))
    try:
        inside_safe_dir = os.path.commonpath([safe_dir, target]) == safe_dir
    except ValueError:
        inside_safe_dir = False
    if not inside_safe_dir or not os.path.isfile(target):
        return Response(content="Static file not found", status_code=404)
    cache_hdr = "no-cache" if filename.endswith((".js", ".css", ".html")) else "public, max-age=3600"
    return FileResponse(target, headers={"Cache-Control": cache_hdr})