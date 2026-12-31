# ==============================================================================
# MediaVault Pro v7.1 (FastAPI) — Application Factory, Middleware & Server Runner
# ==============================================================================

import os
import argparse
import secrets
import threading
import webbrowser
import urllib.parse
from fastapi import FastAPI, Request, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import uvicorn
import config
from config import (
    PORT as DEFAULT_PORT,
    _BASELINE_CONFIG,
    apply_config_mapping,
    restore_baseline_config,
)
import network
from network import (
    CERT_FILE,
    KEY_FILE,
    detect_lan_ip,
    detect_tailscale_ip,
    detect_tailscale_dns,
    start_tailscale_serve,
    ensure_windows_firewall_rule,
    ensure_ssl_certificate,
)
from database import init_sqlite_db, is_first_run_setup_required, log_error
from dependencies import get_active_session_token
from integrations.catalog_search import prefetch_central_catalog
from routers import ALL_ROUTERS
from security.csrf import verify_csrf_token, is_https_request


def create_app(test_config: dict = None) -> FastAPI:
    """
    Creates and configures the FastAPI application instance.
    Resets config to _BASELINE_CONFIG before applying test_config so tests
    remain 100% isolated.
    """
    restore_baseline_config()

    app = FastAPI(
        title="MediaVault Pro v7.1",
        description="Local-First Media Tracker with Auto-Link Finder, Hiatus/Unread Tracking, Bookmarklet, Heatmap, Argon2id, MultiFernet & Tailscale Offline PWA",
        version="7.1.0",
    )

    runtime_cfg = dict(_BASELINE_CONFIG)
    if test_config:
        for path_key in ("DB_FILE", "BACKUP_DIR", "LOG_DIR", "KEY_STORAGE_FILE"):
            if path_key in test_config:
                runtime_cfg[path_key] = config.resolve_project_path(test_config[path_key])
        for val_key in (
            "SESSION_IDLE_SECONDS",
            "SESSION_ABSOLUTE_SECONDS",
            "SESSION_IDLE_DAYS",
            "SESSION_ABSOLUTE_DAYS",
            "TRUSTED_PROXY_COUNT",
            "TRUSTED_PROXY_IPS",
            "CANONICAL_BASE_URL",
            "ALLOWED_HOSTS",
        ):
            if val_key in test_config:
                runtime_cfg[val_key] = test_config[val_key]

    app.state.mv_runtime_config = runtime_cfg
    app.state.mv_setup_token = ""
    apply_config_mapping(runtime_cfg)

    init_sqlite_db()

    @app.exception_handler(HTTPException)
    async def custom_http_exception_handler(request: Request, exc: HTTPException):
        return JSONResponse(
            {"error": str(exc.detail), "detail": str(exc.detail)},
            status_code=exc.status_code,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        safe_errors = []
        for err in exc.errors():
            item = dict(err)
            if isinstance(item.get("ctx"), dict):
                item["ctx"] = {
                    k: (str(v) if isinstance(v, BaseException) else v)
                    for k, v in item["ctx"].items()
                }
            safe_errors.append(item)
        return JSONResponse(
            {"error": "Invalid request payload", "detail": jsonable_encoder(safe_errors)},
            status_code=400,
        )

    @app.middleware("http")
    async def security_and_csrf_middleware(request: Request, call_next):
        apply_config_mapping(getattr(request.app.state, "mv_runtime_config", _BASELINE_CONFIG))

        # 0. Enforce MAX_BODY_BYTES (default 25 MB) before parsing request bodies
        raw_cl = request.headers.get("content-length")
        if raw_cl is not None:
            try:
                content_len = int(raw_cl)
            except ValueError:
                return JSONResponse({"error": "Invalid Content-Length header"}, status_code=400)
            max_bytes = int(getattr(config, "MAX_BODY_BYTES", 25 * 1024 * 1024))
            if content_len < 0:
                return JSONResponse({"error": "Invalid Content-Length header"}, status_code=400)
            if content_len > max_bytes:
                max_mb = max(1, max_bytes // (1024 * 1024))
                return JSONResponse(
                    {"error": f"Request payload too large (limit: {max_mb} MB)"},
                    status_code=413,
                )

        path = request.url.path
        if path.startswith("/api/") and not path.startswith("/api/oauth/callback/"):
            if request.headers.get("x-requested-with") != "MediaVault":
                return JSONResponse(
                    {"error": "Forbidden: Missing X-Requested-With header"},
                    status_code=403,
                )

            if request.method in ("POST", "PUT", "DELETE", "PATCH"):
                origin = request.headers.get("origin")
                host = request.headers.get("host")
                if origin and host:
                    parsed_origin = urllib.parse.urlparse(origin)
                    if parsed_origin.netloc and parsed_origin.netloc != host:
                        return JSONResponse(
                            {"error": "Forbidden: Cross-Origin request rejected"},
                            status_code=403,
                        )

                if path not in ("/api/auth/login", "/api/auth/setup"):
                    tok = get_active_session_token(request)
                    if not tok:
                        return JSONResponse(
                            {"error": "Authentication required"},
                            status_code=401,
                        )
                    csrf_hdr = (request.headers.get("x-csrf-token") or "").strip()
                    if not verify_csrf_token(tok, csrf_hdr):
                        return JSONResponse(
                            {"error": "Forbidden: Invalid or missing CSRF token"},
                            status_code=403,
                        )

        response = await call_next(request)

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"

        https_req = is_https_request(request, https_enabled=network.HTTPS_ENABLED)
        img_src = "'self' data: https: blob:" if https_req else "'self' data: https: http: blob:"

        if path.startswith(("/docs", "/redoc", "/openapi.json")):
            csp = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
                "font-src 'self' data: https://cdn.jsdelivr.net https://fonts.gstatic.com; "
                f"img-src {img_src} https://fastapi.tiangolo.com https://cdn.jsdelivr.net; "
                "worker-src 'self' blob:; "
                "connect-src 'self';"
            )
        elif path == "/sw.js":
            sw_connect_src = "'self' https:" if https_req else "'self' https: http:"
            csp = (
                "default-src 'self'; "
                "script-src 'self'; "
                f"connect-src {sw_connect_src};"
            )
            response.headers["Cache-Control"] = "no-cache"
        elif path == "/quick-link" or path.startswith("/api/oauth/callback/"):
            csp = (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; "
                "font-src 'self' data:; "
                f"img-src {img_src}; "
                "connect-src 'self'; "
                "frame-ancestors 'self';"
            )
        else:
            csp = (
                "default-src 'self'; "
                "script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; "
                "font-src 'self' data:; "
                f"img-src {img_src}; "
                "connect-src 'self' https://graphql.anilist.co https://api.myanimelist.net https://api.simkl.com https://api.trakt.tv https://itunes.apple.com https://api.tvmaze.com; "
                "frame-ancestors 'self';"
            )
        response.headers["Content-Security-Policy"] = csp
        if https_req:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    for rtr in ALL_ROUTERS:
        app.include_router(rtr)

    app.restore_global_config = restore_baseline_config
    return app


def background_catalog_sync_loop():
    """Background daemon that refreshes the local AniList catalog cache every 24 hours."""
    while True:
        try:
            prefetch_central_catalog(pages=2)
        except Exception as e:
            log_error("BG_CATALOG_SYNC", "Scheduled 24h catalog prefetch error", str(e))
        threading.Event().wait(86400)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="MediaVault Pro v7.1 — FastAPI, Argon2id, Cookie/CSRF & Multi-User Server"
    )
    parser.add_argument("--lan", action="store_true", help="Enable HTTPS serving over Wi-Fi & Tailscale IP")
    parser.add_argument("--tailscale", action="store_true", help="Automatically start 'tailscale serve --bg <port>'")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Port to serve on (default: 8080)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open index.html")
    args = parser.parse_args()

    network.PORT = args.port
    network.LAN_MODE = bool(args.lan)

    os.makedirs(config.resolve_project_path("static"), exist_ok=True)
    os.makedirs(config.LOG_DIR, exist_ok=True)
    os.makedirs(config.BACKUP_DIR, exist_ok=True)

    fastapi_app = create_app()

    if network.LAN_MODE and is_first_run_setup_required():
        env_setup_tok = (os.getenv("MEDIAVAULT_SETUP_TOKEN") or "").strip()
        fastapi_app.state.mv_setup_token = env_setup_tok or secrets.token_urlsafe(18)

    lan_ip = detect_lan_ip()
    ts_ip = detect_tailscale_ip()
    ts_dns = detect_tailscale_dns()

    ssl_keyfile = None
    ssl_certfile = None
    if network.LAN_MODE:
        ensure_windows_firewall_rule(network.PORT)
        if ensure_ssl_certificate(lan_ip, ts_ip, ts_dns):
            ssl_certfile = CERT_FILE
            ssl_keyfile = KEY_FILE
            network.HTTPS_ENABLED = True

    if args.tailscale:
        ok, ts_msg = start_tailscale_serve(network.PORT)
        print(f"[Tailscale Serve] {ts_msg}")

    bind_host = "0.0.0.0" if network.LAN_MODE else "127.0.0.1"
    scheme = "https" if network.HTTPS_ENABLED else "http"
    local_url = f"{scheme}://localhost:{network.PORT}/index.html"

    print("=" * 76)
    print("  MediaVault Pro v7.1 — FastAPI, Argon2id, Cookie/CSRF & Encrypted SQLite")
    print("=" * 76)
    print(f"  Local SQLite DB        : {os.path.abspath(config.DB_FILE)}")
    print(f"  Encrypted Backups Dir  : {os.path.abspath(config.BACKUP_DIR)}")
    print("  Redacted Error Logs    : ./logs/mediavault_errors.log (and Admin UI)")
    print(f"  Laptop Browser URL     : {local_url}")
    print(f"  Interactive API Docs   : {scheme}://localhost:{network.PORT}/docs")
    if getattr(fastapi_app.state, "mv_setup_token", ""):
        print(f"  One-Time LAN Setup Key : {fastapi_app.state.mv_setup_token}")
    print("=" * 76)

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(local_url)).start()

    threading.Timer(
        5.0,
        lambda: threading.Thread(target=background_catalog_sync_loop, daemon=True).start(),
    ).start()

    uvicorn.run(
        fastapi_app,
        host=bind_host,
        port=network.PORT,
        ssl_keyfile=ssl_keyfile,
        ssl_certfile=ssl_certfile,
        log_level="info",
    )