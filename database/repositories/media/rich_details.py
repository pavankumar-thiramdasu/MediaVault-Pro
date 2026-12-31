# ==============================================================================
# MediaVault Pro v7.1 — SQLite Cache for Lazy-Loaded Rich Media Details
# (database/repositories/media/rich_details.py)
# ==============================================================================

import json
from datetime import datetime, timedelta, timezone

from database.connection import DB_LOCK, get_db_connection


def get_rich_details_cache(user_id: str, item_id: str, ttl_days: int = 7):
    """
    Returns cached rich details dict for `(user_id, item_id)`.
    Pass `ttl_days=None` (or `<= 0`) to allow stale offline fallback reads.
    """
    if not user_id or not item_id:
        return None

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            if ttl_days and ttl_days > 0:
                cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=int(ttl_days))).isoformat()
                cur.execute(
                    """
                    SELECT source, details_json, fetched_at
                    FROM media_rich_details
                    WHERE user_id = ? AND item_id = ? AND fetched_at >= ?
                    LIMIT 1
                    """,
                    (user_id, str(item_id), cutoff_iso),
                )
            else:
                cur.execute(
                    """
                    SELECT source, details_json, fetched_at
                    FROM media_rich_details
                    WHERE user_id = ? AND item_id = ?
                    LIMIT 1
                    """,
                    (user_id, str(item_id)),
                )
            row = cur.fetchone()

    if not row:
        return None

    try:
        parsed = json.loads(row["details_json"] or "{}")
        if not isinstance(parsed, dict):
            parsed = {}
    except Exception:
        parsed = {}

    return {
        "source": row["source"] or "anilist",
        "fetched_at": row["fetched_at"] or "",
        "details": parsed,
    }


def set_rich_details_cache(user_id: str, item_id: str, details: dict, source: str = "anilist") -> str:
    """Persists rich details JSON for offline & repeat modal views."""
    now_iso = datetime.now(timezone.utc).isoformat()
    if not user_id or not item_id or not isinstance(details, dict):
        return now_iso

    payload_json = json.dumps(details, ensure_ascii=False)
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                INSERT OR REPLACE INTO media_rich_details (user_id, item_id, source, details_json, fetched_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, str(item_id), str(source or "anilist")[:40], payload_json, now_iso),
            )
            conn.commit()
    return now_iso