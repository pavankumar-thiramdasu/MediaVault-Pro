# ==============================================================================
# MediaVault Pro v7.0 — Opt-In Two-Pass Auto-Link Finder & SSRF-Safe Link Scanner
# (integrations/link_finder.py)
# ==============================================================================
# Pass 1 (Instant Tracker Links — 0 scraping):
#   - Builds exact URLs for AniList, MAL, MangaBaka, MangaUpdates, MangaDex
#     (including MangaDex cross-links), and Comick from stored IDs / APIs.
# Pass 2 (Polite Rate-Limited Site Probe):
#   - Per-domain concurrency=1 with ~1.5s spacing via httpx.Client.
#   - Verifies matches strictly against item.title + item.altTitles.
#   - Categorizes outcomes into High Confidence, Possible Match, and Blocked
#     (Cloudflare/403 with `Open Manually` fallback).
#   - Caches recent misses/hits in SQLite `link_discovery_cache` (24h TTL).
# Security:
#   - `scan_links_health()` enforces an SSRF guard rejecting loopback, private
#     LAN, link-local, multicast, reserved, and Tailscale CGNAT (100.64.0.0/10)
#     targets on both initial URLs and redirect hops.
# ==============================================================================

import difflib
import html
import ipaddress
import re
import socket
import threading
import time
import urllib.parse
from html.parser import HTMLParser

import httpx

from database import (
    _normalize_title,
    _clean_match_title,
    get_link_discovery_cache,
    set_link_discovery_cache,
    log_error,
)
from integrations.http_client import http_json_request, _resolve_active_token
from integrations.comick import search_comick_titles

_DOMAIN_LOCK_GUARD = threading.Lock()
_DOMAIN_LOCKS = {}
_DOMAIN_LAST_REQ = {}
_DOMAIN_MIN_DELAY_SEC = 1.5

_URL_EXTRACT_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".ts.net", ".home.arpa")

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Mirrors DAILY_SITE_REGISTRY in static/js/site-registry.js (ManhuaUS preserved!)
PROBE_SITE_REGISTRY = [
    # --- Tier 2: Standard Server-Rendered / WordPress-Madara Manga Sites ---
    {
        "id": "harimanga",
        "name": "Harimanga",
        "category": "manga",
        "tier": 2,
        "domains": ["harimanga.co.uk", "harimanga.me", "harimanga.com"],
        "search_template": "https://www.harimanga.co.uk/home?s={q_plus}&post_type=wp-manga",
        "path_hints": ("/manga/",),
    },
    {
        "id": "mangaread",
        "name": "MangaRead",
        "category": "manga",
        "tier": 2,
        "domains": ["mangaread.org"],
        "search_template": "https://www.mangaread.org/?s={q_plus}&post_type=wp-manga",
        "path_hints": ("/manga/",),
    },
    {
        "id": "manhuaus",
        "name": "ManhuaUS",
        "category": "manga",
        "tier": 2,
        "domains": ["manhuaus.com"],
        "search_template": "https://manhuaus.com/?s={q_plus}&post_type=wp-manga",
        "path_hints": ("/manga/",),
    },
    {
        "id": "topmanhua",
        "name": "Topmanhua",
        "category": "manga",
        "tier": 2,
        "domains": ["topmanhua.fan", "topmanhua.com"],
        "search_template": "https://www.topmanhua.fan/?s={q_plus}&post_type=wp-manga",
        "path_hints": ("/manhua/", "/manga/"),
    },
    {
        "id": "arenascan",
        "name": "Arenascan",
        "category": "manga",
        "tier": 2,
        "domains": ["arenascan.com", "arenascans.com"],
        "search_template": "https://arenascan.com/?s={q_plus}",
        "path_hints": ("/manga/",),
    },
    {
        "id": "kingofshojo",
        "name": "Kingofshojo",
        "category": "manga",
        "tier": 2,
        "domains": ["kingofshojo.com"],
        "search_template": "https://kingofshojo.com/?s={q_plus}",
        "path_hints": ("/manga/",),
    },
    {
        "id": "thunderscans",
        "name": "Thunderscans",
        "category": "manga",
        "tier": 2,
        "domains": ["en-thunderscans.com", "thunderscans.com"],
        "search_template": "https://en-thunderscans.com/?s={q_plus}",
        "path_hints": ("/comics/", "/manga/"),
    },
    {
        "id": "mgeko",
        "name": "Mgeko",
        "category": "manga",
        "tier": 2,
        "domains": ["mgeko.cc", "mgeko.com"],
        "search_template": "https://www.mgeko.cc/search/?search={q_plus}",
        "path_hints": ("/manga/",),
    },
    {
        "id": "coffeemanga",
        "name": "CoffeeManga",
        "category": "manga",
        "tier": 2,
        "domains": ["coffeemanga.net", "coffeemanga.io"],
        "search_template": "https://coffeemanga.net/search?q={q_pct}",
        "path_hints": ("/manga/", "/series/"),
    },
    {
        "id": "elftoon",
        "name": "ElfToon",
        "category": "manga",
        "tier": 2,
        "domains": ["elftoon.net"],
        "search_template": "https://elftoon.net/search?q={q_pct}",
        "path_hints": ("/manga/", "/series/"),
    },
    {
        "id": "kaynscans",
        "name": "Kaynscans",
        "category": "manga",
        "tier": 2,
        "domains": ["kaynscans.com"],
        "search_template": "https://kaynscans.com/search?q={q_plus}",
        "path_hints": ("/series/", "/manga/"),
    },
    {
        "id": "mangahub",
        "name": "MangaHub",
        "category": "manga",
        "tier": 2,
        "domains": ["mangahub.io"],
        "search_template": "https://mangahub.io/search?q={q_pct}",
        "path_hints": ("/manga/",),
    },
    # --- Tier 3: Cloudflare / JS-Rendered Manga Sites ---
    {
        "id": "vortexscans",
        "name": "VortexScans",
        "category": "manga",
        "tier": 3,
        "domains": ["vortexscans.org"],
        "search_template": "https://vortexscans.org/series?genre=&searchTerm={q_pct}",
        "path_hints": ("/series/",),
    },
    {
        "id": "asurascans_com",
        "name": "AsuraScans.com",
        "category": "manga",
        "tier": 3,
        "domains": ["asurascans.com", "asuracomic.net"],
        "search_template": "https://asurascans.com/browse?q={q_pct}",
        "path_hints": ("/series/",),
    },
    {
        "id": "asurascans_rip",
        "name": "AsuraScans.rip",
        "category": "manga",
        "tier": 3,
        "domains": ["asurascans.rip"],
        "search_template": "https://asurascans.rip/search/?q={q_pct}",
        "path_hints": ("/manga/", "/series/"),
    },
    {
        "id": "qimanga",
        "name": "Qimanga",
        "category": "manga",
        "tier": 3,
        "domains": ["qimanga.com"],
        "search_template": "https://qimanga.com/browse?q={q_pct}",
        "path_hints": ("/series/",),
    },
    {
        "id": "mangafire",
        "name": "MangaFire",
        "category": "manga",
        "tier": 3,
        "domains": ["mangafire.to"],
        "search_template": "https://mangafire.to/browse?keyword={q_plus}&sort=relevance%3Adesc",
        "path_hints": ("/manga/",),
    },
    {
        "id": "comix_ws",
        "name": "Comix.ws",
        "category": "manga",
        "tier": 3,
        "domains": ["comix.ws"],
        "search_template": "https://comix.ws/browse?q={q_pct}&sort=relevance%3Adesc",
        "path_hints": ("/title/", "/manga/", "/comic/"),
    },
    {
        "id": "comix_to",
        "name": "Comix.to",
        "category": "manga",
        "tier": 3,
        "domains": ["comix.to"],
        "search_template": "https://comix.to/browse?q={q_pct}&sort=relevance%3Adesc",
        "path_hints": ("/title/", "/manga/", "/comic/"),
    },
    {
        "id": "weebcentral",
        "name": "WeebCentral",
        "category": "manga",
        "tier": 3,
        "domains": ["weebcentral.com"],
        "search_template": "https://weebcentral.com/search?display_mode=Full+Display&text={q_plus}&sort=Best+Match&order=Descending",
        "path_hints": ("/series/",),
    },
    # --- Anime Sites ---
    {
        "id": "anix",
        "name": "Anix",
        "category": "anime",
        "tier": 2,
        "domains": ["anix.com.pl"],
        "search_template": "https://anix.com.pl/?s={q_plus}",
        "path_hints": ("/anime/", "/series/", "/watch/"),
    },
    {
        "id": "anidoor",
        "name": "Anidoor",
        "category": "anime",
        "tier": 3,
        "domains": ["anidoor.me"],
        "search_template": "https://anidoor.me/browse/?q={q_pct}",
        "path_hints": ("/anime/", "/watch/", "/series/"),
    },
    {
        "id": "anikage",
        "name": "Anikage",
        "category": "anime",
        "tier": 3,
        "domains": ["anikage.cc"],
        "search_template": "https://anikage.cc/browse?search={q_pct}",
        "path_hints": ("/anime/", "/watch/", "/series/"),
    },
    {
        "id": "animenexus",
        "name": "Anime Nexus",
        "category": "anime",
        "tier": 3,
        "domains": ["anime.nexus"],
        "search_template": "https://anime.nexus/",
        "path_hints": ("/anime/", "/series/"),
    },
]

PROBE_SITES_BY_ID = {s["id"]: s for s in PROBE_SITE_REGISTRY}


def _is_blocked_ip(ip_obj) -> bool:
    """Returns True if the IP is private, loopback, link-local, Tailscale CGNAT, or non-global."""
    if ip_obj.version == 6 and ip_obj.ipv4_mapped is not None:
        return _is_blocked_ip(ip_obj.ipv4_mapped)
    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return True
    if ip_obj.version == 4 and ip_obj in _CGNAT_NETWORK:
        return True
    return False


def is_safe_public_url(url: str) -> tuple:
    """
    SSRF guard for outbound user-supplied URL scanning.
    Rejects non-http(s) schemes, localhost/Tailscale/internal hostnames, and
    any literal or DNS-resolved private, loopback, link-local, or CGNAT (100.64.0.0/10) IP.
    """
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except Exception:
        return False, "Malformed URL"

    if parsed.scheme not in ("http", "https"):
        return False, "Blocked non-HTTP(S) URL scheme"

    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "Missing hostname"

    if host == "localhost" or any(host.endswith(sfx) for sfx in _BLOCKED_HOST_SUFFIXES):
        return False, "Blocked local/internal network host (SSRF guard)"

    # 1. Direct IP literal check (IPv4 or IPv6)
    try:
        ip_lit = ipaddress.ip_address(host.strip("[]"))
        if _is_blocked_ip(ip_lit):
            return False, "Blocked private/local/Tailscale IP address (SSRF guard)"
        return True, ""
    except ValueError:
        pass

    # 2. DNS resolution check for public hostnames (rejects DNS records pointing to private/CGNAT IPs)
    try:
        addr_infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
        for _, _, _, _, sockaddr in addr_infos:
            resolved_ip = ipaddress.ip_address(sockaddr[0])
            if _is_blocked_ip(resolved_ip):
                return False, "Blocked host resolving to private/local/Tailscale network (SSRF guard)"
    except socket.gaierror:
        # Unresolvable domains fall through to httpx (fails cleanly as Unreachable in prod and keeps mocked tests working)
        return True, ""
    except Exception:
        return False, "Blocked invalid network target (SSRF guard)"

    return True, ""


def _get_domain_lock(domain: str) -> threading.Lock:
    with _DOMAIN_LOCK_GUARD:
        if domain not in _DOMAIN_LOCKS:
            _DOMAIN_LOCKS[domain] = threading.Lock()
        return _DOMAIN_LOCKS[domain]


def _wait_for_domain_slot(domain: str, min_delay: float = _DOMAIN_MIN_DELAY_SEC):
    """Enforces concurrency=1 per domain and polite spacing between requests."""
    lock = _get_domain_lock(domain)
    lock.acquire()
    try:
        last_ts = _DOMAIN_LAST_REQ.get(domain, 0.0)
        wait = min_delay - (time.monotonic() - last_ts)
        if wait > 0:
            time.sleep(wait)
        _DOMAIN_LAST_REQ[domain] = time.monotonic()
    except Exception:
        lock.release()
        raise
    return lock


def _bare_host(url: str) -> str:
    try:
        h = (urllib.parse.urlparse(str(url or "")).hostname or "").lower()
        return h[4:] if h.startswith("www.") else h
    except Exception:
        return ""


def _extract_existing_hosts(item: dict) -> set:
    hosts = set()
    for m in _URL_EXTRACT_RE.finditer(str(item.get("links") or "")):
        h = _bare_host(m.group(0))
        if h:
            hosts.add(h)
    return hosts


def _has_domain_in_set(domains: list, existing_hosts: set) -> bool:
    for d in domains:
        d_low = d.lower()
        for h in existing_hosts:
            if h == d_low or h.endswith("." + d_low):
                return True
    return False


def _item_title_variants(item: dict) -> list:
    raw = [item.get("title")] + [
        p.strip() for p in str(item.get("altTitles") or "").split("|") if p and p.strip()
    ]
    out, seen = [], set()
    for t in raw:
        clean = str(t or "").strip()
        if not clean:
            continue
        k = _normalize_title(clean)
        if k and k not in seen:
            seen.add(k)
            out.append(clean)
    return out


def _norm_words(text: str) -> str:
    s = re.sub(r"[^a-z0-9\s]+", " ", str(text or "").lower())
    s = re.sub(r"^(?:the|a|an)\s+", "", s.strip())
    return re.sub(r"\s+", " ", s).strip()


def _score_title_match(item_variants: list, candidate_title: str, candidate_url: str = "") -> tuple:
    cand_texts = [candidate_title]
    if candidate_url:
        try:
            path = urllib.parse.urlparse(candidate_url).path.strip("/")
            slug = path.split("/")[-1] if path else ""
            slug = re.sub(r"^\d+-", "", slug).replace("-", " ").replace("_", " ").strip()
            if slug and len(slug) >= 3:
                cand_texts.append(slug)
        except Exception:
            pass

    item_norms = set()
    for t in item_variants:
        for fn in (_normalize_title, _clean_match_title):
            n = fn(t)
            if len(n) >= 3:
                item_norms.add(n)

    for ct in cand_texts:
        if not ct:
            continue
        for fn in (_normalize_title, _clean_match_title):
            cn = fn(ct)
            if cn and cn in item_norms:
                return "high", 1.0

    item_word_sets = [_norm_words(t) for t in item_variants if len(_norm_words(t)) >= 4]
    best_ratio = 0.0
    for ct in cand_texts:
        cw = _norm_words(ct)
        if len(cw) < 4:
            continue
        cw_tokens = set(cw.split())
        for iw in item_word_sets:
            ratio = difflib.SequenceMatcher(None, iw, cw).ratio()
            if ratio > best_ratio:
                best_ratio = ratio
            iw_tokens = set(iw.split())
            if iw_tokens and cw_tokens:
                jaccard = len(iw_tokens & cw_tokens) / max(1, len(iw_tokens | cw_tokens))
                if jaccard > best_ratio:
                    best_ratio = jaccard

    if best_ratio >= 0.90:
        return "high", round(best_ratio, 3)
    if best_ratio >= 0.70:
        return "possible", round(best_ratio, 3)
    return "none", round(best_ratio, 3)


class _AnchorExtractor(HTMLParser):
    """Lightweight stdlib HTML anchor parser."""

    def __init__(self):
        super().__init__()
        self.anchors = []
        self._in_a = False
        self._cur_href = ""
        self._cur_title = ""
        self._cur_text_parts = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        attr_map = dict(attrs)
        if t == "a" and attr_map.get("href"):
            self._in_a = True
            self._cur_href = attr_map.get("href", "").strip()
            self._cur_title = (attr_map.get("title") or attr_map.get("aria-label") or "").strip()
            self._cur_text_parts = []
        elif self._in_a and t == "img" and not self._cur_title:
            alt = (attr_map.get("alt") or "").strip()
            if alt:
                self._cur_title = alt

    def handle_data(self, data):
        if self._in_a and data:
            self._cur_text_parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._in_a:
            text = " ".join(" ".join(self._cur_text_parts).split()).strip()
            label = text or self._cur_title
            if self._cur_href:
                self.anchors.append((self._cur_href, html.unescape(label)))
            self._in_a = False
            self._cur_href = ""
            self._cur_title = ""
            self._cur_text_parts = []


def _format_search_url(site: dict, query: str) -> str:
    q = str(query or "").strip()
    return site["search_template"].format(
        q_plus=urllib.parse.quote_plus(q),
        q_pct=urllib.parse.quote(q),
    )


def _is_cloudflare_block(status_code: int, body: str) -> bool:
    if status_code in (403, 429, 503):
        return True
    low = (body or "")[:4000].lower()
    markers = (
        "just a moment...",
        "cf-browser-verification",
        "checking your browser before accessing",
        "challenges.cloudflare.com",
        "attention required! | cloudflare",
        "enable javascript and cookies to continue",
    )
    return any(m in low for m in markers)


def _is_series_candidate_url(abs_url: str, site: dict) -> bool:
    parsed = urllib.parse.urlparse(abs_url)
    if parsed.scheme not in ("http", "https"):
        return False
    host = _bare_host(abs_url)
    if not any(host == d or host.endswith("." + d) for d in site["domains"]):
        return False
    path = parsed.path.lower()
    if not path or path in ("/", "/home", "/home/", "/search", "/search/", "/browse", "/browse/"):
        return False
    skip_tokens = (
        "/chapter-", "/chapter/", "/genre/", "/tag/", "/author/", "/artist/",
        "/login", "/register", "/wp-admin", "/feed", "/page/", "/bookmark", "/privacy",
    )
    if any(tok in path for tok in skip_tokens):
        return False
    hints = site.get("path_hints") or ()
    if hints and any(h in path for h in hints):
        return True
    segs = [s for s in path.strip("/").split("/") if s]
    return 1 <= len(segs) <= 2 and len(segs[-1]) >= 4


def _build_pass1_tracker_links(user_id: str, item: dict, existing_hosts: set) -> list:
    results = []
    mtype = str(item.get("type") or "manga").lower()
    al_path = "anime" if mtype == "anime" else "manga"

    def _add(site_id: str, site_name: str, domains: list, url: str):
        if _has_domain_in_set(domains, existing_hosts):
            return
        results.append({
            "site_id": site_id,
            "site_name": site_name,
            "url": url,
            "matched_title": item.get("title", ""),
            "confidence": "high",
            "tier": 1,
            "score": 1.0,
        })
        for d in domains:
            existing_hosts.add(d.lower())

    if item.get("anilistId"):
        _add("anilist", "AniList", ["anilist.co"], f"https://anilist.co/{al_path}/{int(item['anilistId'])}")

    if item.get("malId"):
        _add("myanimelist", "MyAnimeList", ["myanimelist.net"], f"https://myanimelist.net/{al_path}/{int(item['malId'])}")

    mb_id = item.get("mangabakaId") or item.get("mangabaka_id")
    if mb_id and mtype in ("manga", "novel"):
        _add("mangabaka", "MangaBaka", ["mangabaka.org", "mangabaka.dev"], f"https://mangabaka.org/{int(mb_id)}")

    mu_id = item.get("mangaupdatesId") or item.get("mangaupdates_id")
    if mu_id and mtype in ("manga", "novel"):
        _add(
            "mangaupdates",
            "MangaUpdates",
            ["mangaupdates.com", "baka-updates.com"],
            f"https://www.mangaupdates.com/series.html?id={int(mu_id)}",
        )

    if mtype in ("manga", "novel") and not _has_domain_in_set(["mangadex.org"], existing_hosts):
        variants = _item_title_variants(item)
        if variants:
            try:
                qs = urllib.parse.urlencode([("title", variants[0][:80]), ("limit", "5"), ("order[relevance]", "desc")])
                md_res = http_json_request(
                    f"https://api.mangadex.org/manga?{qs}",
                    "GET",
                    user_id=user_id,
                    timeout=8,
                    max_retries=0,
                )
                for md in md_res.get("data") or []:
                    attrs = md.get("attributes") or {}
                    t_map = attrs.get("title") or {}
                    md_titles = list(t_map.values())
                    for a in attrs.get("altTitles") or []:
                        if isinstance(a, dict):
                            md_titles.extend(a.values())
                    best_conf = "none"
                    for mt in md_titles:
                        conf, _ = _score_title_match(variants, str(mt or ""))
                        if conf == "high":
                            best_conf = "high"
                            break
                    if best_conf == "high" and md.get("id"):
                        _add("mangadex", "MangaDex", ["mangadex.org"], f"https://mangadex.org/title/{md['id']}")
                        links_obj = attrs.get("links") or {}
                        if links_obj.get("al") and str(links_obj["al"]).isdigit():
                            _add("anilist", "AniList", ["anilist.co"], f"https://anilist.co/manga/{links_obj['al']}")
                        if links_obj.get("mal") and str(links_obj["mal"]).isdigit():
                            _add("myanimelist", "MyAnimeList", ["myanimelist.net"], f"https://myanimelist.net/manga/{links_obj['mal']}")
                        if links_obj.get("mu") and str(links_obj["mu"]).isdigit():
                            _add(
                                "mangaupdates",
                                "MangaUpdates",
                                ["mangaupdates.com", "baka-updates.com"],
                                f"https://www.mangaupdates.com/series.html?id={links_obj['mu']}",
                            )
                        break
            except Exception:
                pass

    if (
        mtype in ("manga", "novel", "anime")
        and not _has_domain_in_set(["comick.dev", "comick.io"], existing_hosts)
        and _resolve_active_token(user_id, "comick")
    ):
        variants = _item_title_variants(item)
        if variants:
            try:
                hits = search_comick_titles(user_id, variants[0], media_type=mtype, limit=5)
                for h in hits:
                    url = h.get("comick_url") or ""
                    if not url:
                        continue
                    conf, _ = _score_title_match(variants, h.get("title", ""))
                    if conf == "high":
                        _add("comick", "Comick", ["comick.dev", "comick.io"], url)
                        break
            except Exception:
                pass

    return results


def _probe_single_site(site: dict, variants: list) -> dict:
    primary_q = variants[0] if variants else ""
    manual_url = _format_search_url(site, primary_q)

    if "{q_" not in site["search_template"]:
        return {
            "site_id": site["id"],
            "site_name": site["name"],
            "status": "blocked",
            "reason": "Manual search required (no URL query pattern)",
            "manual_url": manual_url,
        }

    domain = site["domains"][0]
    lock = _wait_for_domain_slot(domain)
    try:
        with httpx.Client(headers=_BROWSER_HEADERS, timeout=9.0, follow_redirects=True) as client:
            resp = client.get(manual_url)
            body = resp.text or ""
            if _is_cloudflare_block(resp.status_code, body):
                return {
                    "site_id": site["id"],
                    "site_name": site["name"],
                    "status": "blocked",
                    "reason": f"Cloudflare / Bot Protected (HTTP {resp.status_code})",
                    "manual_url": manual_url,
                }
            if resp.status_code >= 400:
                return {
                    "site_id": site["id"],
                    "site_name": site["name"],
                    "status": "not_found",
                    "reason": f"HTTP {resp.status_code}",
                    "manual_url": manual_url,
                }

            parser = _AnchorExtractor()
            parser.feed(body)

            best_high = None
            best_possible = None
            seen_urls = set()

            for raw_href, anchor_label in parser.anchors:
                abs_url = urllib.parse.urljoin(str(resp.url), raw_href).split("#")[0].strip()
                norm_u = abs_url.rstrip("/").lower()
                if norm_u in seen_urls or not _is_series_candidate_url(abs_url, site):
                    continue
                seen_urls.add(norm_u)

                conf, score = _score_title_match(variants, anchor_label, abs_url)
                if conf == "high":
                    if not best_high or score > best_high["score"]:
                        best_high = {
                            "site_id": site["id"],
                            "site_name": site["name"],
                            "url": abs_url,
                            "matched_title": anchor_label or primary_q,
                            "confidence": "high",
                            "tier": site["tier"],
                            "score": score,
                        }
                elif conf == "possible":
                    if not best_possible or score > best_possible["score"]:
                        best_possible = {
                            "site_id": site["id"],
                            "site_name": site["name"],
                            "url": abs_url,
                            "matched_title": anchor_label or primary_q,
                            "confidence": "possible",
                            "tier": site["tier"],
                            "score": score,
                        }

            if best_high:
                return {"status": "high", **best_high}
            if best_possible:
                return {"status": "possible", **best_possible}

            if site.get("tier") == 3 and len(seen_urls) == 0:
                return {
                    "site_id": site["id"],
                    "site_name": site["name"],
                    "status": "blocked",
                    "reason": "JS-rendered / protected search page",
                    "manual_url": manual_url,
                }

            return {
                "site_id": site["id"],
                "site_name": site["name"],
                "status": "not_found",
                "manual_url": manual_url,
            }
    except httpx.TimeoutException:
        return {
            "site_id": site["id"],
            "site_name": site["name"],
            "status": "blocked",
            "reason": "Request timed out",
            "manual_url": manual_url,
        }
    except Exception as exc:
        log_error("LINK_FINDER_PROBE", f"Probe failed for {site['name']}", str(exc))
        return {
            "site_id": site["id"],
            "site_name": site["name"],
            "status": "blocked",
            "reason": "Site unreachable",
            "manual_url": manual_url,
        }
    finally:
        lock.release()


def get_probeable_sites_for_type(media_type: str) -> list:
    mtype = str(media_type or "manga").lower().strip()
    if mtype == "anime":
        return [s for s in PROBE_SITE_REGISTRY if s["category"] == "anime"]
    if mtype in ("manga", "novel"):
        return [s for s in PROBE_SITE_REGISTRY if s["category"] == "manga"]
    return []


def discover_links_for_item(
    user_id: str,
    item: dict,
    site_ids: list = None,
    include_trackers: bool = True,
    probe_sites: bool = True,
    force_refresh: bool = False,
) -> dict:
    mtype = str(item.get("type") or "manga").lower().strip()
    existing_hosts = _extract_existing_hosts(item)
    variants = _item_title_variants(item)

    high_confidence = []
    possible_matches = []
    blocked = []
    skipped_existing = []
    not_found_count = 0
    cached_hits = 0

    if include_trackers:
        tracker_hits = _build_pass1_tracker_links(user_id, item, existing_hosts)
        high_confidence.extend(tracker_hits)

    if probe_sites and variants:
        all_for_type = get_probeable_sites_for_type(mtype)
        if site_ids:
            wanted = set(str(s).strip().lower() for s in site_ids if s)
            target_sites = [s for s in all_for_type if s["id"] in wanted]
        else:
            target_sites = [s for s in all_for_type if s["tier"] == 2][:8]

        cache_map = {} if force_refresh else get_link_discovery_cache(user_id, item.get("id", ""), ttl_hours=24)
        cache_writes = []

        for site in target_sites:
            if _has_domain_in_set(site["domains"], existing_hosts):
                skipped_existing.append(site["name"])
                continue

            cached = cache_map.get(site["id"])
            if cached and cached.get("status") == "not_found":
                cached_hits += 1
                not_found_count += 1
                continue
            if cached and cached.get("status") == "high" and cached.get("found_url"):
                cached_hits += 1
                high_confidence.append({
                    "site_id": site["id"],
                    "site_name": site["name"],
                    "url": cached["found_url"],
                    "matched_title": variants[0],
                    "confidence": "high",
                    "tier": site["tier"],
                    "score": 1.0,
                    "from_cache": True,
                })
                continue

            outcome = _probe_single_site(site, variants)
            st = outcome.get("status")
            if st == "high":
                high_confidence.append(outcome)
                cache_writes.append({"site_id": site["id"], "status": "high", "found_url": outcome.get("url", "")})
            elif st == "possible":
                possible_matches.append(outcome)
            elif st == "blocked":
                blocked.append(outcome)
            else:
                not_found_count += 1
                cache_writes.append({"site_id": site["id"], "status": "not_found", "found_url": ""})

        if cache_writes:
            set_link_discovery_cache(user_id, item.get("id", ""), cache_writes)

    return {
        "item_id": item.get("id"),
        "title": item.get("title", ""),
        "type": mtype,
        "high_confidence": high_confidence,
        "possible_matches": possible_matches,
        "blocked": blocked,
        "skipped_existing": skipped_existing,
        "not_found_count": not_found_count,
        "cached_hits": cached_hits,
    }


def _safe_health_request(client, start_url: str, max_redirects: int = 3):
    """
    Executes HEAD (falling back to GET on 405/501) while validating every
    redirect target through `is_safe_public_url()` to prevent redirect-based SSRF.
    """
    cur_url = start_url
    for _ in range(max_redirects + 1):
        safe_ok, ssrf_msg = is_safe_public_url(cur_url)
        if not safe_ok:
            return None, ssrf_msg

        resp = client.head(cur_url)
        if resp.status_code in (405, 501):
            resp = client.get(cur_url)

        if resp.status_code in (301, 302, 303, 307, 308):
            hdrs = getattr(resp, "headers", None) or {}
            loc = hdrs.get("location") or hdrs.get("Location")
            if loc:
                cur_url = urllib.parse.urljoin(cur_url, loc)
                continue
        return resp, ""
    return None, "Too many redirects"


def scan_links_health(user_id: str, items: list, max_links: int = 60) -> dict:
    """
    Throttled, SSRF-safe broken-link health scanner across saved vault links.
    Classifies URLs into `ok`, `broken` (404/410/DNS dead), `protected` (403/Cloudflare
    or SSRF-blocked local targets — never auto-deleted), and `timeout`.
    """
    max_links = max(1, min(int(max_links or 60), 150))
    queue = []
    seen = set()

    for it in items or []:
        raw_links = str(it.get("links") or "")
        if not raw_links.strip():
            continue
        for line in raw_links.splitlines():
            m = _URL_EXTRACT_RE.search(line)
            if not m:
                continue
            url = m.group(0).strip()
            if "{next}" in url or "{progress}" in url:
                continue
            key = (str(it.get("id")), url.rstrip("/").lower())
            if key in seen:
                continue
            seen.add(key)
            queue.append({
                "item_id": str(it.get("id")),
                "title": it.get("title", ""),
                "type": it.get("type", "manga"),
                "url": url,
                "domain": _bare_host(url),
            })
            if len(queue) >= max_links:
                break
        if len(queue) >= max_links:
            break

    results = []
    ssrf_blocked = []
    counts = {"ok": 0, "broken": 0, "protected": 0, "timeout": 0}

    with httpx.Client(headers=_BROWSER_HEADERS, timeout=8.0, follow_redirects=False) as client:
        for entry in queue:
            safe_ok, ssrf_msg = is_safe_public_url(entry["url"])
            if not safe_ok:
                counts["protected"] += 1
                row = {
                    **entry,
                    "status": "protected",
                    "http_code": 0,
                    "reason": ssrf_msg,
                    "do_not_auto_delete": True,
                    "ssrf_blocked": True,
                }
                results.append(row)
                ssrf_blocked.append(row)
                continue

            domain = entry["domain"] or "unknown"
            lock = _wait_for_domain_slot(domain, min_delay=0.6)
            status = "ok"
            http_code = 0
            reason = "200 OK"
            was_ssrf = False
            try:
                resp, guard_err = _safe_health_request(client, entry["url"])
                if guard_err:
                    status = "protected"
                    reason = guard_err
                    was_ssrf = "SSRF" in guard_err
                else:
                    http_code = resp.status_code
                    if 200 <= http_code < 400:
                        status = "ok"
                        reason = f"HTTP {http_code} OK"
                    elif http_code in (404, 410):
                        status = "broken"
                        reason = f"HTTP {http_code} Not Found"
                    elif http_code in (403, 429, 503):
                        status = "protected"
                        reason = f"HTTP {http_code} (Cloudflare / Protected — keep link)"
                    elif http_code >= 500:
                        status = "broken"
                        reason = f"HTTP {http_code} Server Error"
                    else:
                        status = "protected"
                        reason = f"HTTP {http_code}"
            except httpx.TimeoutException:
                status = "timeout"
                reason = "Timed out"
            except Exception as exc:
                status = "broken"
                reason = f"Unreachable ({type(exc).__name__})"
            finally:
                lock.release()

            counts[status] += 1
            row = {
                **entry,
                "status": status,
                "http_code": http_code,
                "reason": reason,
                "do_not_auto_delete": status in ("protected", "timeout"),
                "ssrf_blocked": was_ssrf,
            }
            results.append(row)
            if was_ssrf:
                ssrf_blocked.append(row)

    return {
        "scanned": len(results),
        "counts": counts,
        "broken": [r for r in results if r["status"] == "broken"],
        "protected": [r for r in results if r["status"] == "protected"],
        "timeout": [r for r in results if r["status"] == "timeout"],
        "ssrf_blocked": ssrf_blocked,
        "ok_count": counts["ok"],
    }