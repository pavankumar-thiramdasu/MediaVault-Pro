# ==============================================================================
# MediaVault Pro v7.1 — Non-Destructive Link Append, Domain Migrator & Cache
# (database/repositories/media/links.py)
# ==============================================================================

import urllib.parse
from datetime import datetime, timedelta, timezone

from database.connection import DB_LOCK, get_db_connection
from database.repositories.media.helpers import _URL_EXTRACT_RE, _merge_links
from database.repositories.media.queries import get_all_items
from database.repositories.notifications import (
    create_undo_snapshot,
    log_activity_change,
)


def append_links_to_items(user_id: str, updates: list, snapshot_label: str = "Auto-Link Finder") -> dict:
    """
    Non-destructively merges new links onto one or more items via `_merge_links()`,
    creating an Undo snapshot first.
    `updates`: list of {"item_id": str, "links": str}
    """
    if not user_id or not updates:
        return {"updated": 0, "snapshot_id": None}

    item_ids = [str(u.get("item_id")) for u in updates if u.get("item_id") and u.get("links")]
    if not item_ids:
        return {"updated": 0, "snapshot_id": None}

    snap_id = create_undo_snapshot(user_id, label=snapshot_label, item_ids=item_ids)
    updated_count = 0
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for u in updates:
                iid = str(u.get("item_id") or "")
                new_links = str(u.get("links") or "").strip()
                if not iid or not new_links:
                    continue
                cur.execute("SELECT links FROM media WHERE user_id = ? AND id = ?", (user_id, iid))
                row = cur.fetchone()
                if not row:
                    continue
                existing_links = row["links"] or ""
                merged = _merge_links(existing_links, new_links)
                if merged != existing_links.strip():
                    cur.execute(
                        "UPDATE media SET links = ?, updated_at = ? WHERE user_id = ? AND id = ?",
                        (merged[:2000], datetime.now(timezone.utc).isoformat(), user_id, iid),
                    )
                    updated_count += 1
            conn.commit()

    if updated_count > 0:
        log_activity_change(
            user_id,
            "AUTO_LINKS_ADDED",
            "",
            f"{updated_count} item(s)",
            f"Snapshot: {snap_id}",
        )
    return {"updated": updated_count, "snapshot_id": snap_id}


def _normalize_domain_input(domain_str: str) -> str:
    raw = str(domain_str or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        try:
            raw = urllib.parse.urlparse(raw).hostname or raw
        except Exception:
            pass
    raw = raw.split("/", 1)[0].split(":", 1)[0].strip()
    if raw.startswith("www."):
        raw = raw[4:]
    return raw


def _replace_domain_in_links(raw_links: str, old_domain: str, new_domain: str) -> tuple:
    """Rewrites matching hostnames in a multi-line links block without altering paths or labels."""
    if not raw_links or not old_domain or not new_domain:
        return raw_links or "", 0

    changed_urls = 0
    out_lines = []

    def _swap_url(match_obj):
        nonlocal changed_urls
        url = match_obj.group(0)
        try:
            parsed = urllib.parse.urlparse(url)
            host = (parsed.hostname or "").lower()
            bare = host[4:] if host.startswith("www.") else host
            if bare == old_domain:
                prefix = "www." if host.startswith("www.") and not new_domain.startswith("www.") else ""
                port_part = f":{parsed.port}" if parsed.port else ""
                new_netloc = f"{prefix}{new_domain}{port_part}"
                changed_urls += 1
                return urllib.parse.urlunparse((
                    parsed.scheme,
                    new_netloc,
                    parsed.path,
                    parsed.params,
                    parsed.query,
                    parsed.fragment,
                ))
        except Exception:
            pass
        return url

    for line in str(raw_links).splitlines():
        out_lines.append(_URL_EXTRACT_RE.sub(_swap_url, line))

    return "\n".join(out_lines), changed_urls


def preview_domain_migration(user_id: str, old_domain: str, new_domain: str) -> dict:
    old_d = _normalize_domain_input(old_domain)
    new_d = _normalize_domain_input(new_domain)
    if not old_d or not new_d:
        return {"old_domain": old_d, "new_domain": new_d, "affected_items": 0, "replaced_urls": 0, "samples": []}

    items = get_all_items(user_id, include_archived=True, include_trashed=False)
    affected = []
    total_urls = 0
    for it in items:
        raw_links = it.get("links") or ""
        if not raw_links:
            continue
        new_links, cnt = _replace_domain_in_links(raw_links, old_d, new_d)
        if cnt > 0:
            total_urls += cnt
            affected.append({
                "id": it["id"],
                "title": it.get("title", ""),
                "replaced_urls": cnt,
                "preview_links": new_links.splitlines()[:3],
            })

    return {
        "old_domain": old_d,
        "new_domain": new_d,
        "affected_items": len(affected),
        "replaced_urls": total_urls,
        "samples": affected[:15],
    }


def apply_domain_migration(user_id: str, old_domain: str, new_domain: str) -> dict:
    old_d = _normalize_domain_input(old_domain)
    new_d = _normalize_domain_input(new_domain)
    if not old_d or not new_d or old_d == new_d:
        return {"old_domain": old_d, "new_domain": new_d, "updated_items": 0, "replaced_urls": 0, "snapshot_id": None}

    items = get_all_items(user_id, include_archived=True, include_trashed=False)
    to_update = []
    total_urls = 0
    for it in items:
        raw_links = it.get("links") or ""
        if not raw_links:
            continue
        new_links, cnt = _replace_domain_in_links(raw_links, old_d, new_d)
        if cnt > 0:
            to_update.append((str(it["id"]), _merge_links("", new_links)))
            total_urls += cnt

    if not to_update:
        return {"old_domain": old_d, "new_domain": new_d, "updated_items": 0, "replaced_urls": 0, "snapshot_id": None}

    snap_id = create_undo_snapshot(
        user_id,
        label=f"Domain Swap: {old_d} -> {new_d}",
        item_ids=[iid for iid, _ in to_update],
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for iid, new_links in to_update:
                cur.execute(
                    "UPDATE media SET links = ?, updated_at = ? WHERE user_id = ? AND id = ?",
                    (new_links[:2000], now_iso, user_id, iid),
                )
            conn.commit()

    log_activity_change(
        user_id,
        "DOMAIN_MIGRATION",
        "",
        f"{old_d} -> {new_d}",
        f"Updated {len(to_update)} items ({total_urls} URLs) | Snapshot: {snap_id}",
    )
    return {
        "old_domain": old_d,
        "new_domain": new_d,
        "updated_items": len(to_update),
        "replaced_urls": total_urls,
        "snapshot_id": snap_id,
    }


def get_link_discovery_cache(user_id: str, item_id: str, ttl_hours: int = 24) -> dict:
    """Returns fresh cached site probe outcomes for an item keyed by site_id."""
    if not user_id or not item_id:
        return {}
    cutoff_iso = (datetime.now(timezone.utc) - timedelta(hours=ttl_hours)).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT site_id, status, found_url, checked_at
                FROM link_discovery_cache
                WHERE user_id = ? AND item_id = ? AND checked_at >= ?
                """,
                (user_id, str(item_id), cutoff_iso),
            )
            rows = cur.fetchall()
    return {r["site_id"]: dict(r) for r in rows}


def set_link_discovery_cache(user_id: str, item_id: str, entries: list) -> None:
    if not user_id or not item_id or not entries:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            for e in entries:
                site_id = str(e.get("site_id") or "").strip()
                status = str(e.get("status") or "").strip()
                if not site_id or not status:
                    continue
                cur.execute(
                    """
                    INSERT OR REPLACE INTO link_discovery_cache
                        (user_id, item_id, site_id, status, found_url, checked_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, str(item_id), site_id, status, str(e.get("found_url") or "")[:600], now_iso),
                )
            conn.commit()