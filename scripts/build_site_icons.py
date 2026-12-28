#!/usr/bin/env python3
"""
MediaVault Pro — Site Icon Base64 Dictionary Generator
------------------------------------------------------
Converts local PNG / WebP / ICO / SVG files in ./icons/ into static/js/site-icons.js.
Optionally fetches a site's apple-touch-icon / manifest icon / favicon via --fetch.

Usage:
    python scripts/build_site_icons.py
    python scripts/build_site_icons.py --icons-dir ./icons --out ./static/js/site-icons.js
    python scripts/build_site_icons.py --fetch anix=https://anix.com.pl
"""

import argparse
import base64
import io
import json
import os
import re
import sys
import urllib.parse
import urllib.request

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

KEY_ALIASES = {
    "anilist": "anilist",
    "arenascans": "arenascan",
    "arenascan": "arenascan",
    "asurascans": "asurascans",
    "coffemanga": "coffeemanga",
    "coffeemanga": "coffeemanga",
    "comick": "comick",
    "comix": "comix",
    "elftoon": "elftoon",
    "harimanga": "harimanga",
    "kaynscans": "kaynscans",
    "kingofshojo": "kingofshojo",
    "mangadex": "mangadex",
    "mangafire": "mangafire",
    "mangahub": "mangahub",
    "mangaread": "mangaread",
    "manhuaus": "manhuaus",
    "mgeko": "mgeko",
    "myanimelist": "myanimelist",
    "qimanga": "qimanga",
    "thunderscans": "thunderscans",
    "topmanhua": "topmanhua",
    "vortexscans": "vortexscans",
    "weebcentral": "weebcentral",
    "anidoor": "anidoor",
    "anikage": "anikage",
    "animenexus": "animenexus",
    "anix": "anix",
}

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
}


def normalize_key(filename: str) -> str:
    stem = os.path.splitext(os.path.basename(filename))[0].lower()
    stem = re.sub(r"[^a-z0-9]+", "", stem)
    return KEY_ALIASES.get(stem, stem)


def encode_image_bytes(raw: bytes, ext: str, max_px: int = 32) -> str:
    ext = ext.lower().lstrip(".")
    if ext == "svg":
        return "data:image/svg+xml;base64," + base64.b64encode(raw).decode("ascii")

    if HAS_PIL:
        try:
            with Image.open(io.BytesIO(raw)) as im:
                w, h = im.size
                if w > max_px or h > max_px:
                    im = im.convert("RGBA")
                    im.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
                    buf = io.BytesIO()
                    im.save(buf, format="PNG", optimize=True)
                    raw = buf.getvalue()
                    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
                fmt = (im.format or "PNG").lower()
                mime = (
                    "image/webp" if fmt == "webp"
                    else ("image/x-icon" if fmt == "ico"
                    else ("image/jpeg" if fmt in ("jpg", "jpeg") else "image/png"))
                )
                return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
        except Exception as exc:
            print(f"[WARN] PIL inspection skipped ({exc}); using raw bytes.")

    mime_map = {
        "png": "image/png",
        "webp": "image/webp",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "ico": "image/x-icon",
    }
    mime = mime_map.get(ext, "image/png")
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def fetch_url(url: str, timeout: int = 12) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(), resp.headers.get("Content-Type", "")


def discover_and_save_icon(key: str, site_url: str, icons_dir: str) -> bool:
    """Attempts to download apple-touch-icon, manifest.json icon, or /favicon.ico."""
    os.makedirs(icons_dir, exist_ok=True)
    candidates = []
    try:
        html_bytes, _ = fetch_url(site_url)
        html = html_bytes.decode("utf-8", errors="ignore")

        for tag in re.findall(r"<link\b[^>]*>", html, flags=re.I):
            rel_m = re.search(r'rel=["\']([^"\']+)["\']', tag, flags=re.I)
            href_m = re.search(r'href=["\']([^"\']+)["\']', tag, flags=re.I)
            if not rel_m or not href_m:
                continue
            rel = rel_m.group(1).lower()
            href = urllib.parse.urljoin(site_url, href_m.group(1).strip())
            if "apple-touch-icon" in rel:
                candidates.insert(0, href)
            elif "icon" in rel:
                candidates.append(href)
            elif "manifest" in rel:
                try:
                    m_bytes, _ = fetch_url(href)
                    manifest = json.loads(m_bytes.decode("utf-8", errors="ignore"))
                    for ic in manifest.get("icons", []):
                        src = ic.get("src")
                        if src:
                            candidates.insert(0, urllib.parse.urljoin(href, src))
                except Exception:
                    pass
    except Exception as exc:
        print(f"[WARN] Could not inspect HTML for {site_url}: {exc}")

    parsed = urllib.parse.urlparse(site_url)
    candidates.append(f"{parsed.scheme}://{parsed.netloc}/favicon.ico")

    for url in candidates:
        try:
            data, ctype = fetch_url(url)
            if not data or len(data) < 64:
                continue
            ext = "svg" if "svg" in ctype or url.lower().endswith(".svg") else "png"
            out_path = os.path.join(icons_dir, f"{key}.{ext}")
            if ext != "svg" and HAS_PIL:
                with Image.open(io.BytesIO(data)) as im:
                    im = im.convert("RGBA")
                    im.thumbnail((32, 32), Image.Resampling.LANCZOS)
                    im.save(out_path, format="PNG", optimize=True)
            else:
                with open(out_path, "wb") as f:
                    f.write(data)
            print(f"[OK] Saved {key} icon from {url} -> {out_path}")
            return True
        except Exception:
            continue

    print(f"[MISS] Could not auto-download icon for {key} ({site_url}).")
    return False


def load_existing_entries(out_path: str) -> dict:
    """Preserves inline SVG icons (like animenexus/anix) that may not exist as files."""
    if not os.path.exists(out_path):
        return {}
    with open(out_path, "r", encoding="utf-8") as f:
        text = f.read()
    return dict(re.findall(r"^\s*([a-z0-9_]+)\s*:\s*'(data:[^']+)'", text, flags=re.M))


def build_js(icons_dir: str, out_path: str, max_px: int = 32) -> None:
    entries = load_existing_entries(out_path)
    if os.path.isdir(icons_dir):
        for fname in sorted(os.listdir(icons_dir)):
            full = os.path.join(icons_dir, fname)
            if not os.path.isfile(full):
                continue
            ext = os.path.splitext(fname)[1].lower().lstrip(".")
            if ext not in {"png", "webp", "svg", "ico", "jpg", "jpeg"}:
                continue
            key = normalize_key(fname)
            with open(full, "rb") as f:
                raw = f.read()
            entries[key] = encode_image_bytes(raw, ext, max_px=max_px)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    lines = [
        "// ============================================================================",
        "// MediaVault Pro — Embedded Base64 Site Icons (static/js/site-icons.js)",
        "// Generated by scripts/build_site_icons.py — Zero external requests, offline-safe.",
        "// ============================================================================",
        "",
        "window.SITE_ICONS = {",
    ]
    for k in sorted(entries.keys()):
        lines.append(f"    {k}: '{entries[k]}',")
    lines.append("};")
    lines.append("")

    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))

    total_kb = os.path.getsize(out_path) / 1024.0
    print(f"[DONE] Wrote {len(entries)} icons to {out_path} ({total_kb:.1f} KB)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build static/js/site-icons.js from local icons.")
    parser.add_argument("--icons-dir", default="icons", help="Directory containing source icons (default: icons)")
    parser.add_argument("--out", default=os.path.join("static", "js", "site-icons.js"), help="Output JS file path")
    parser.add_argument("--max-px", type=int, default=32, help="Max icon dimension in pixels (default: 32)")
    parser.add_argument("--fetch", nargs="*", default=[], help="Optional key=https://site.tld pairs to fetch first")
    args = parser.parse_args()

    for spec in args.fetch:
        if "=" in spec:
            k, u = spec.split("=", 1)
            discover_and_save_icon(k.strip().lower(), u.strip(), args.icons_dir)

    build_js(args.icons_dir, args.out, max_px=args.max_px)
    return 0


if __name__ == "__main__":
    sys.exit(main())