# ==============================================================================
# MediaVault Pro v7.1 — Media Vault Business Workflow Service (services/media_service.py)
# ==============================================================================
# Orchestrates CRUD, multi-source enrichment, file-only enrichment (Option B),
# Auto-Link Finder, 1-Click Bookmarklet Quick-Link, Release Checker, Unread
# list, Bulk Domain Migration, Broken-Link Health Scanner, Activity Heatmap,
# Yearly Wrapped, Custom Collections & Lazy-Loaded Rich Media Details.
# ==============================================================================

import difflib
import re
import secrets
import urllib.parse

from database.repositories.media import (
    get_all_items,
    save_item,
    save_items_batch,
    delete_item,
    atomic_bulk_update,
    preview_import_batch,
    apply_import_batch,
    reset_field_to_catalog_default,
    run_library_consistency_check,
    append_links_to_items,
    preview_domain_migration,
    apply_domain_migration,
    get_consumption_activity,
    get_yearly_wrapped,
    get_rich_details_cache,
    set_rich_details_cache,
    list_collections,
    create_collection,
    update_collection,
    delete_collection,
    set_collection_item_membership,
    set_item_collections,
    _normalize_title,
    _clean_match_title,
    _extract_title_variants,
    _safe_int,
)
from database.repositories.notifications import add_user_notification
from integrations.enrichment import enrich_items_metadata
from integrations.link_finder import (
    PROBE_SITE_REGISTRY,
    discover_links_for_item,
    get_probeable_sites_for_type,
    scan_links_health,
)
from integrations.release_checker import check_latest_releases

_PAGE_TITLE_NOISE_RE = re.compile(
    r"(?:\s*[-–—|•:]\s*(?:chapter|ch\.?|ep\.?|episode)\s*\d+.*$|"
    r"\s*[-–—|•]\s*(?:read\s+online|free\s+manga|manga\s+online|manhwa|manhua|manga|anime|"
    r"asura\s*scans?|qimanga|mangafire|harimanga|mangaread|manhuaus|vortexscans|comick|"
    r"comix|mangadex|weebcentral|mgeko|arenascan|kingofshojo|thunderscans|topmanhua|"
    r"coffeemanga|elftoon|kaynscans|mangahub|anidoor|anime\s*nexus|anikage|anix|"
    r"anilist|myanimelist|mangabaka|mangaupdates|fandom|wiki).*$)",
    re.IGNORECASE,
)
_READ_PREFIX_RE = re.compile(r"^\s*(?:read|watch)\s+", re.IGNORECASE)

_DOMAIN_LABEL_MAP = {
    "harimanga.co.uk": "Harimanga",
    "harimanga.me": "Harimanga",
    "harimanga.com": "Harimanga",
    "mangaread.org": "MangaRead",
    "manhuaus.com": "ManhuaUS",
    "vortexscans.org": "VortexScans",
    "asurascans.rip": "AsuraScans.rip",
    "asurascans.com": "AsuraScans.com",
    "asuracomic.net": "AsuraScans.com",
    "elftoon.net": "ElfToon",
    "kingofshojo.com": "Kingofshojo",
    "arenascan.com": "Arenascan",
    "arenascans.com": "Arenascan",
    "en-thunderscans.com": "Thunderscans",
    "thunderscans.com": "Thunderscans",
    "mangahub.io": "MangaHub",
    "mgeko.cc": "Mgeko",
    "mgeko.com": "Mgeko",
    "kaynscans.com": "Kaynscans",
    "topmanhua.fan": "Topmanhua",
    "topmanhua.com": "Topmanhua",
    "coffeemanga.net": "CoffeeManga",
    "coffeemanga.io": "CoffeeManga",
    "qimanga.com": "Qimanga",
    "comix.ws": "Comix.ws",
    "comix.to": "Comix.to",
    "mangafire.to": "MangaFire",
    "mangadex.org": "MangaDex",
    "weebcentral.com": "WeebCentral",
    "mangabaka.org": "MangaBaka",
    "mangabaka.dev": "MangaBaka",
    "mangaupdates.com": "MangaUpdates",
    "myanimelist.net": "MyAnimeList",
    "comick.dev": "Comick",
    "comick.io": "Comick",
    "anilist.co": "AniList",
    "anidoor.me": "Anidoor",
    "anime.nexus": "Anime Nexus",
    "anikage.cc": "Anikage",
    "anix.com.pl": "Anix",
}

_ANIME_DOMAINS = {"anidoor.me", "anime.nexus", "anikage.cc", "anix.com.pl"}


def _empty_rich_details() -> dict:
    return {
        "anilist_id": None,
        "mal_id": None,
        "author": "",
        "artist": "",
        "studio": "",
        "country": "",
        "country_code": "",
        "origin_format": "",
        "format": "",
        "source_material": "",
        "adaptation": "",
        "adaptation_detail": None,
        "duration": 0,
        "start_date": "",
        "end_date": "",
        "studios": [],
        "characters": [],
        "staff": [],
        "stats": {
            "mean_score": 0,
            "average_score": 0,
            "popularity": 0,
            "favourites": 0,
            "rankings": [],
            "score_distribution": [],
            "status_distribution": [],
        },
    }


def _format_enrich_breakdown(stats: dict) -> str:
    parts = []
    for key, label in (
        ("from_anilist", "AniList"),
        ("from_mangabaka", "MangaBaka"),
        ("from_comick", "Comick"),
        ("from_mangadex", "MangaDex"),
        ("from_mangaupdates", "MangaUpdates"),
        ("from_mal", "MAL"),
        ("from_cache", "Cache"),
    ):
        val = int(stats.get(key) or 0)
        if val > 0:
            parts.append(f"{label}: {val}")
    return ", ".join(parts) if parts else "0 matches"


def save_media_payload_workflow(user_id: str, payload):
    if isinstance(payload, list):
        save_items_batch(user_id, payload, source="manual", snapshot_label="Batch Item Save")
        return True, {"success": True, "count": len(payload)}, 200
    if isinstance(payload, dict):
        save_item(user_id, payload, source="manual")
        return True, {"success": True, "count": 1}, 200
    return False, {"error": "Invalid item payload"}, 400


def delete_media_item_workflow(user_id: str, item_id: str, permanent: bool = False) -> dict:
    snap_id = delete_item(user_id, item_id, permanent=permanent)
    return {"success": True, "snapshot_id": snap_id}


def bulk_update_items_workflow(user_id: str, item_ids: list, updates: dict) -> dict:
    updated_cnt, snap_id = atomic_bulk_update(user_id, item_ids, updates)
    return {"success": True, "updated_count": updated_cnt, "snapshot_id": snap_id}


def import_preview_workflow(user_id: str, incoming_items: list) -> dict:
    preview_res = preview_import_batch(user_id, incoming_items)
    return {"success": True, **preview_res}


def import_apply_workflow(
    user_id: str,
    incoming_items: list,
    conflict_mode: str = "preserve_local",
    auto_enrich: bool = True,
) -> dict:
    items_to_import = incoming_items or []
    enrich_stats = {
        "enriched": 0,
        "from_cache": 0,
        "from_anilist": 0,
        "from_mangabaka": 0,
        "from_comick": 0,
        "from_mangadex": 0,
        "from_mangaupdates": 0,
        "from_mal": 0,
        "unmatched": 0,
    }

    if auto_enrich and items_to_import:
        items_to_import, enrich_stats = enrich_items_metadata(
            user_id, items_to_import, only_missing=True
        )

    apply_res = apply_import_batch(user_id, items_to_import, conflict_mode=conflict_mode)
    if enrich_stats["enriched"] > 0:
        add_user_notification(
            user_id,
            "Auto-Enriched Imported Titles",
            f"Fetched covers & metadata for {enrich_stats['enriched']} title(s) ({_format_enrich_breakdown(enrich_stats)}).",
            badge="IMPORT",
        )
    return {"success": True, **apply_res, "enrichment": enrich_stats}


def enrich_existing_vault_workflow(
    user_id: str,
    item_ids: list = None,
    media_type: str = None,
    only_missing: bool = True,
) -> dict:
    all_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    targets = []
    id_set = set(str(x) for x in item_ids) if item_ids else None

    for it in all_items:
        if id_set and str(it["id"]) not in id_set:
            continue
        if media_type and media_type != "all" and it.get("type") != media_type:
            continue
        if it.get("type") not in ("anime", "manga", "novel"):
            continue
        if only_missing and it.get("thumbnail") and it.get("description"):
            continue
        targets.append(it)

    if not targets:
        return {
            "success": True,
            "checked": 0,
            "enriched": 0,
            "unmatched": 0,
            "message": "All titles in this category already have covers and descriptions.",
        }

    enriched_items, stats = enrich_items_metadata(user_id, targets, only_missing=only_missing)
    snap_id = None
    if stats["enriched"] > 0:
        snap_id = save_items_batch(
            user_id,
            enriched_items,
            source="api",
            snapshot_label="Auto-Enrich Missing Metadata",
        )
        add_user_notification(
            user_id,
            "Vault Metadata Enriched",
            f"Filled covers & metadata for {stats['enriched']}/{len(targets)} title(s) ({_format_enrich_breakdown(stats)}).",
            badge="CATALOG",
        )

    msg = (
        f"Auto-filled {stats['enriched']}/{len(targets)} title(s) ({_format_enrich_breakdown(stats)}, Unmatched: {stats['unmatched']})."
        if stats["enriched"] > 0
        else f"Checked {len(targets)} title(s) missing covers, but 0 matched across AniList, MangaBaka, MangaDex, MangaUpdates, or MAL."
    )
    return {
        "success": True,
        "checked": len(targets),
        "snapshot_id": snap_id,
        "message": msg,
        **stats,
    }


def enrich_file_only_workflow(
    user_id: str,
    incoming_items: list,
    only_missing: bool = True,
) -> dict:
    """
    Option B side tool: runs the full 7-stage metadata & ID enricher on an
    uploaded Excel/JSON list WITHOUT writing to the user's SQLite vault,
    returning ready-to-download enriched rows for Excel/JSON export.
    """
    clean_items = [dict(i) for i in (incoming_items or []) if isinstance(i, dict) and i.get("title")]
    if not clean_items:
        return {
            "success": False,
            "error": "No valid rows with a Title found to enrich.",
            "items": [],
        }

    enriched_items, stats = enrich_items_metadata(
        user_id,
        clean_items,
        only_missing=only_missing,
        skip_vault_lookup=True,
    )
    return {
        "success": True,
        "count": len(enriched_items),
        "items": enriched_items,
        "stats": stats,
        "message": f"Enriched {stats['enriched']}/{len(enriched_items)} row(s) ({_format_enrich_breakdown(stats)}). Ready to download!",
    }


def restore_field_workflow(user_id: str, item_id: str, field_name: str) -> dict:
    ok, msg = reset_field_to_catalog_default(user_id, item_id, field_name)
    return {"success": ok, "message": msg}


def consistency_check_workflow(user_id: str, auto_repair: bool = True) -> dict:
    report = run_library_consistency_check(user_id, auto_repair=auto_repair)
    return {"success": True, "merged": report.get("total_repairs", 0), **report}


# ==============================================================================
# v7.1 WORKFLOWS: LAZY-LOADED RICH DETAILS, YEARLY WRAPPED & CUSTOM COLLECTIONS
# ==============================================================================

def get_item_rich_details_workflow(user_id: str, item_id: str, force: bool = False) -> tuple:
    """
    Returns `(ok, payload_dict, status_code)` for a vault item's rich metadata
    (Author/Artist/Studio, Country, Adaptation, Characters, Staff, Community Stats).
    Uses a 7-day SQLite cache and falls back to stale cache if offline/rate-limited.
    """
    all_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    item = next((i for i in all_items if str(i["id"]) == str(item_id)), None)
    if not item:
        return False, {"success": False, "error": "Item not found in vault."}, 404

    if item.get("type") not in ("anime", "manga", "novel"):
        return True, {
            "success": True,
            "available": False,
            "cached": False,
            "source": "none",
            "fetched_at": "",
            "details": _empty_rich_details(),
            "message": "Rich AniList/MAL metadata is available for Anime, Manga, and Novels.",
        }, 200

    if not force:
        cached = get_rich_details_cache(user_id, item["id"], ttl_days=7)
        if cached and cached.get("details"):
            return True, {
                "success": True,
                "available": True,
                "cached": True,
                "source": cached["source"],
                "fetched_at": cached["fetched_at"],
                "details": cached["details"],
            }, 200

    # Lazy import prevents circular import with integrations.anilist -> services.sync_service
    from integrations.anilist import fetch_media_rich_details

    details, source = fetch_media_rich_details(user_id, item)
    if details:
        fetched_at = set_rich_details_cache(user_id, item["id"], details, source=source)
        return True, {
            "success": True,
            "available": True,
            "cached": False,
            "source": source,
            "fetched_at": fetched_at,
            "details": details,
        }, 200

    stale = get_rich_details_cache(user_id, item["id"], ttl_days=None)
    if stale and stale.get("details"):
        return True, {
            "success": True,
            "available": True,
            "cached": True,
            "stale": True,
            "source": stale["source"],
            "fetched_at": stale["fetched_at"],
            "details": stale["details"],
        }, 200

    return True, {
        "success": True,
        "available": False,
        "cached": False,
        "source": "none",
        "fetched_at": "",
        "details": _empty_rich_details(),
        "message": "No rich Characters/Staff/Stats found on AniList or MAL for this title.",
    }, 200


def yearly_wrapped_workflow(user_id: str, year: int = None) -> dict:
    return {"success": True, **get_yearly_wrapped(user_id, year=year)}


def list_collections_workflow(user_id: str) -> dict:
    cols = list_collections(user_id)
    return {"success": True, "collections": cols}


def create_collection_workflow(
    user_id: str,
    name: str,
    icon: str = "folder",
    color: str = "indigo",
) -> tuple:
    ok, msg, created = create_collection(user_id, name=name, icon=icon, color=color)
    if not ok:
        return False, {"success": False, "error": msg}, 400
    return True, {
        "success": True,
        "message": msg,
        "collection": created,
        "collections": list_collections(user_id),
    }, 200


def update_collection_workflow(
    user_id: str,
    collection_id: str,
    name: str = None,
    icon: str = None,
    color: str = None,
) -> tuple:
    ok, msg = update_collection(
        user_id,
        collection_id=collection_id,
        name=name,
        icon=icon,
        color=color,
    )
    if not ok:
        status = 404 if "not found" in msg.lower() else 400
        return False, {"success": False, "error": msg}, status
    return True, {
        "success": True,
        "message": msg,
        "collections": list_collections(user_id),
    }, 200


def delete_collection_workflow(user_id: str, collection_id: str) -> tuple:
    ok, msg = delete_collection(user_id, collection_id=collection_id)
    if not ok:
        return False, {"success": False, "error": msg}, 404
    return True, {
        "success": True,
        "message": msg,
        "collections": list_collections(user_id),
    }, 200


def toggle_collection_item_workflow(
    user_id: str,
    collection_id: str,
    item_id: str,
    member: bool = True,
) -> tuple:
    ok, msg = set_collection_item_membership(
        user_id,
        collection_id=collection_id,
        item_id=item_id,
        member=bool(member),
    )
    if not ok:
        status = 404 if "not found" in msg.lower() else 400
        return False, {"success": False, "error": msg}, status
    return True, {
        "success": True,
        "message": msg,
        "collections": list_collections(user_id),
    }, 200


def set_item_collections_workflow(
    user_id: str,
    item_id: str,
    collection_ids: list,
) -> tuple:
    ok, msg = set_item_collections(user_id, item_id=item_id, collection_ids=collection_ids or [])
    if not ok:
        return False, {"success": False, "error": msg}, 400
    return True, {
        "success": True,
        "message": msg,
        "collections": list_collections(user_id),
    }, 200


# ==============================================================================
# v7.0 WORKFLOWS: AUTO-LINK FINDER, QUICK-LINK BOOKMARKLET, RELEASES, UNREAD,
# DOMAIN MIGRATOR, BROKEN-LINK SCANNER & CONSUMPTION HEATMAP
# ==============================================================================

def list_probe_sites_workflow(media_type: str = None) -> dict:
    sites = get_probeable_sites_for_type(media_type) if media_type else PROBE_SITE_REGISTRY
    return {
        "success": True,
        "sites": [
            {
                "id": s["id"],
                "name": s["name"],
                "category": s["category"],
                "tier": s["tier"],
                "domains": s["domains"],
            }
            for s in sites
        ],
    }


def discover_links_workflow(
    user_id: str,
    item_id: str = None,
    item_ids: list = None,
    site_ids: list = None,
    include_trackers: bool = True,
    probe_sites: bool = True,
    force_refresh: bool = False,
    auto_apply_high_confidence: bool = False,
) -> dict:
    all_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    by_id = {str(i["id"]): i for i in all_items}

    target_ids = []
    if item_id:
        target_ids.append(str(item_id))
    if item_ids:
        for iid in item_ids:
            s_id = str(iid)
            if s_id not in target_ids:
                target_ids.append(s_id)

    # Cap per request to 15 titles (matches frontend chunked batch runner)
    targets = [by_id[iid] for iid in target_ids if iid in by_id][:15]
    if not targets:
        return {"success": False, "error": "No matching vault items found.", "results": []}

    results = []
    auto_updates = []
    total_high = 0
    total_possible = 0
    total_blocked = 0

    for item in targets:
        res = discover_links_for_item(
            user_id=user_id,
            item=item,
            site_ids=site_ids,
            include_trackers=include_trackers,
            probe_sites=probe_sites,
            force_refresh=force_refresh,
        )
        results.append(res)
        total_high += len(res["high_confidence"])
        total_possible += len(res["possible_matches"])
        total_blocked += len(res["blocked"])

        if auto_apply_high_confidence and res["high_confidence"]:
            lines = [f"{entry['site_name']}: {entry['url']}" for entry in res["high_confidence"] if entry.get("url")]
            if lines:
                auto_updates.append({"item_id": item["id"], "links": "\n".join(lines)})

    applied_count = 0
    snapshot_id = None
    if auto_updates:
        apply_res = append_links_to_items(user_id, auto_updates, snapshot_label="Auto-Link Finder")
        applied_count = apply_res.get("updated", 0)
        snapshot_id = apply_res.get("snapshot_id")

    return {
        "success": True,
        "checked": len(targets),
        "total_high": total_high,
        "total_possible": total_possible,
        "total_blocked": total_blocked,
        "applied_count": applied_count,
        "snapshot_id": snapshot_id,
        "results": results,
    }


def apply_discovered_links_workflow(user_id: str, updates: list, snapshot_label: str = "Auto-Link Finder") -> dict:
    res = append_links_to_items(user_id, updates or [], snapshot_label=snapshot_label or "Auto-Link Finder")
    return {"success": True, **res}


def _clean_bookmarklet_title(page_title: str, url: str) -> str:
    clean = str(page_title or "").strip()
    for _ in range(3):
        next_clean = _PAGE_TITLE_NOISE_RE.sub("", clean).strip(" -–—|•:")
        if next_clean == clean:
            break
        clean = next_clean
    clean = _READ_PREFIX_RE.sub("", clean).strip(" -–—|•:")
    if len(clean) >= 3:
        return clean

    try:
        segs = [s for s in urllib.parse.urlparse(url).path.strip("/").split("/") if s]
        for seg in reversed(segs):
            if re.match(r"^(?:chapter|ch|ep|episode)[-_]?\d+", seg, re.I):
                continue
            cand = re.sub(r"^\d+-", "", seg).replace("-", " ").replace("_", " ").strip()
            if len(cand) >= 3:
                return cand.title()
    except Exception:
        pass
    return clean or "Untitled"


def _strip_chapter_from_series_url(url: str) -> str:
    """Normalizes chapter URLs (e.g. /series/foo/chapter-45) back to the series page when obvious."""
    try:
        parsed = urllib.parse.urlparse(url)
        clean_path = re.sub(r"/(?:chapter|ch)[-_]?\d+(?:\.\d+)?(?:/.*)?$", "", parsed.path, flags=re.I)
        if clean_path and clean_path != parsed.path:
            return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, clean_path.rstrip("/") + "/", "", "", ""))
    except Exception:
        pass
    return url


def _derive_link_label(url: str) -> tuple:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        bare = host[4:] if host.startswith("www.") else host
        if any(bare.endswith(w) for w in ("fandom.com", "wiki.gg", "wikipedia.org", "miraheze.org")):
            return "Wiki", "manga"
        if bare in _DOMAIN_LABEL_MAP:
            return _DOMAIN_LABEL_MAP[bare], ("anime" if bare in _ANIME_DOMAINS else "manga")
        for dom, lbl in _DOMAIN_LABEL_MAP.items():
            if bare.endswith("." + dom):
                return lbl, ("anime" if dom in _ANIME_DOMAINS else "manga")
        root = bare.split(".")[0] if bare else "Site"
        return root.capitalize(), "manga"
    except Exception:
        return "Link", "manga"


def quick_link_bookmarklet_workflow(
    user_id: str,
    url: str,
    page_title: str = "",
    item_id: str = None,
    add_to_inbox_if_missing: bool = False,
    media_type: str = "",
) -> dict:
    raw_url = str(url or "").strip()
    parsed = urllib.parse.urlparse(raw_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"success": False, "error": "Invalid URL provided (must start with http:// or https://)."}

    series_url = _strip_chapter_from_series_url(raw_url)
    label, inferred_type = _derive_link_label(series_url)
    cleaned_title = _clean_bookmarklet_title(page_title, series_url)
    link_line = f"{label}: {series_url}"

    all_items = get_all_items(user_id, include_archived=True, include_trashed=False)

    if item_id:
        target = next((i for i in all_items if str(i["id"]) == str(item_id)), None)
        if not target:
            return {"success": False, "error": "Selected vault entry not found."}
        res = append_links_to_items(
            user_id,
            [{"item_id": target["id"], "links": link_line}],
            snapshot_label=f"Quick-Link: {label}",
        )
        return {
            "success": True,
            "matched": True,
            "action": "linked",
            "item": {"id": target["id"], "title": target["title"], "type": target["type"]},
            "label": label,
            "url": series_url,
            "already_present": res.get("updated", 0) == 0,
            "snapshot_id": res.get("snapshot_id"),
        }

    norm_q = _normalize_title(cleaned_title)
    clean_q = _clean_match_title(cleaned_title)
    scored_candidates = []

    for it in all_items:
        variants = _extract_title_variants(it)
        if (norm_q and norm_q in variants) or (clean_q and clean_q in variants):
            scored_candidates.append((1.0, it))
            continue

        best = 0.0
        raw_t = [it.get("title", "")] + [p.strip() for p in str(it.get("altTitles") or "").split("|") if p.strip()]
        for cand_t in raw_t:
            if not cand_t:
                continue
            r = difflib.SequenceMatcher(None, cleaned_title.lower(), cand_t.lower()).ratio()
            if r > best:
                best = r
        if best >= 0.55:
            scored_candidates.append((round(best, 3), it))

    scored_candidates.sort(key=lambda x: x[0], reverse=True)

    if scored_candidates and scored_candidates[0][0] >= 0.86:
        best_score, target = scored_candidates[0]
        res = append_links_to_items(
            user_id,
            [{"item_id": target["id"], "links": link_line}],
            snapshot_label=f"Quick-Link: {label}",
        )
        return {
            "success": True,
            "matched": True,
            "action": "linked",
            "confidence": best_score,
            "item": {"id": target["id"], "title": target["title"], "type": target["type"]},
            "label": label,
            "url": series_url,
            "already_present": res.get("updated", 0) == 0,
            "snapshot_id": res.get("snapshot_id"),
        }

    if add_to_inbox_if_missing:
        resolved_type = media_type if media_type in ("anime", "manga", "novel", "movie", "tv") else inferred_type
        new_item = {
            "id": f"bmk-{secrets.token_hex(4)}",
            "type": resolved_type,
            "title": cleaned_title,
            "status": "To Review",
            "progress": 0,
            "total": 0,
            "links": link_line,
            "source_credit": f"Bookmarklet ({label})",
            "is_shared": False,
        }
        save_item(user_id, new_item, source="manual")
        return {
            "success": True,
            "matched": True,
            "action": "added_to_inbox",
            "item": {"id": new_item["id"], "title": new_item["title"], "type": new_item["type"]},
            "label": label,
            "url": series_url,
        }

    return {
        "success": True,
        "matched": False,
        "action": "select_or_add",
        "cleaned_title": cleaned_title,
        "inferred_type": inferred_type,
        "label": label,
        "url": series_url,
        "candidates": [
            {
                "id": it["id"],
                "title": it["title"],
                "type": it["type"],
                "status": it.get("status", ""),
                "progress": it.get("progress", 0),
                "score": sc,
            }
            for sc, it in scored_candidates[:6]
        ],
    }


def get_unread_items_workflow(user_id: str) -> dict:
    """
    Dedicated Unread / New Chapters feed (kept completely separate from
    Season Reminders and App Activity notifications).
    """
    items = get_all_items(user_id, include_archived=False, include_trashed=False)
    unread_list = []

    for it in items:
        if it.get("status") in ("Completed", "Dropped"):
            continue
        prog = _safe_int(it.get("progress"), 0)
        latest = _safe_int(it.get("latest_released"), 0)
        next_air_ep = _safe_int(it.get("next_airing_ep"), 0)

        if it.get("type") == "anime" and next_air_ep > 1:
            latest = max(latest, next_air_ep - 1)

        if latest > prog:
            unread_cnt = latest - prog
            unread_list.append({
                "id": it["id"],
                "title": it.get("title", ""),
                "type": it.get("type", "manga"),
                "status": it.get("status", ""),
                "thumbnail": it.get("thumbnail", ""),
                "progress": prog,
                "latest_released": latest,
                "unread_count": unread_cnt,
                "is_hiatus": bool(it.get("is_hiatus")),
                "release_checked_at": it.get("release_checked_at") or "",
                "links": it.get("links") or "",
            })

    unread_list.sort(
        key=lambda x: (1 if x["status"] == "Caught Up" else 0, x["unread_count"], x["title"].lower()),
        reverse=True,
    )
    return {
        "success": True,
        "count": len(unread_list),
        "total_unread_units": sum(x["unread_count"] for x in unread_list),
        "items": unread_list,
    }


def check_releases_workflow(
    user_id: str,
    item_ids: list = None,
    media_type: str = None,
    force: bool = False,
    max_items: int = 40,
) -> dict:
    all_items = get_all_items(user_id, include_archived=False, include_trashed=False)
    id_set = set(str(x) for x in item_ids) if item_ids else None
    targets = []
    for it in all_items:
        if id_set and str(it["id"]) not in id_set:
            continue
        if media_type and media_type != "all" and it.get("type") != media_type:
            continue
        targets.append(it)

    targets.sort(
        key=lambda x: (
            2 if x.get("status") == "Caught Up" else (1 if x.get("status") in ("Reading", "Watching") else 0),
            1 if (x.get("mangabakaId") or x.get("anilistId") or x.get("mangaupdatesId")) else 0,
        ),
        reverse=True,
    )

    updated_items, summary = check_latest_releases(
        user_id=user_id,
        items=targets,
        force=force,
        max_items=max_items,
    )
    for it in updated_items:
        save_item(user_id, it, source="api")

    unread_feed = get_unread_items_workflow(user_id)
    return {
        "success": True,
        **summary,
        "unread_items_count": unread_feed["count"],
        "unread_items": unread_feed["items"],
    }


def domain_migrate_workflow(user_id: str, old_domain: str, new_domain: str, apply: bool = False) -> dict:
    if apply:
        res = apply_domain_migration(user_id, old_domain, new_domain)
        return {"success": True, "applied": True, **res}
    res = preview_domain_migration(user_id, old_domain, new_domain)
    return {"success": True, "applied": False, **res}


def check_links_health_workflow(
    user_id: str,
    item_ids: list = None,
    media_type: str = None,
    max_links: int = 60,
) -> dict:
    all_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    id_set = set(str(x) for x in item_ids) if item_ids else None
    targets = []
    for it in all_items:
        if id_set and str(it["id"]) not in id_set:
            continue
        if media_type and media_type != "all" and it.get("type") != media_type:
            continue
        if it.get("links"):
            targets.append(it)

    report = scan_links_health(user_id, targets, max_links=max_links)
    return {"success": True, **report}


def activity_stats_workflow(user_id: str, days: int = 365) -> dict:
    return {"success": True, **get_consumption_activity(user_id, days=days)}