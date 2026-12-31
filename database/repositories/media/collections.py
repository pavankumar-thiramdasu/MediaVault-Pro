# ==============================================================================
# MediaVault Pro v7.1 — Custom Collections Repository
# (database/repositories/media/collections.py)
# ==============================================================================

import secrets
from datetime import datetime, timezone

from database.connection import DB_LOCK, get_db_connection

_VALID_COLLECTION_COLORS = {
    "indigo", "purple", "cyan", "emerald", "amber", "rose", "sky", "slate",
}


def _clean_color(color: str) -> str:
    c = str(color or "indigo").strip().lower()
    return c if c in _VALID_COLLECTION_COLORS else "indigo"


def _clean_icon(icon: str) -> str:
    raw = str(icon or "folder").strip()
    return raw[:24] if raw else "folder"


def list_collections(user_id: str) -> list:
    if not user_id:
        return []

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, name, icon, color, created_at, updated_at
                FROM collections
                WHERE user_id = ?
                ORDER BY LOWER(name) ASC, created_at ASC
                """,
                (user_id,),
            )
            coll_rows = cur.fetchall()

            cur.execute(
                """
                SELECT collection_id, item_id
                FROM collection_items
                WHERE user_id = ?
                ORDER BY added_at ASC
                """,
                (user_id,),
            )
            link_rows = cur.fetchall()

    items_by_coll = {}
    for lr in link_rows:
        items_by_coll.setdefault(lr["collection_id"], []).append(str(lr["item_id"]))

    out = []
    for r in coll_rows:
        cid = r["id"]
        item_ids = items_by_coll.get(cid, [])
        out.append({
            "id": cid,
            "name": r["name"],
            "icon": r["icon"] or "folder",
            "color": r["color"] or "indigo",
            "item_ids": item_ids,
            "item_count": len(item_ids),
            "created_at": r["created_at"] or "",
            "updated_at": r["updated_at"] or "",
        })
    return out


def create_collection(user_id: str, name: str, icon: str = "folder", color: str = "indigo") -> tuple:
    clean_name = str(name or "").strip()[:60]
    if not clean_name:
        return False, "Collection name is required.", None

    cid = f"col-{secrets.token_hex(4)}"
    now_iso = datetime.now(timezone.utc).isoformat()
    clean_ic = _clean_icon(icon)
    clean_col = _clean_color(color)

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id FROM collections WHERE user_id = ? AND LOWER(name) = LOWER(?) LIMIT 1",
                (user_id, clean_name),
            )
            if cur.fetchone():
                return False, f"Collection '{clean_name}' already exists.", None

            cur.execute(
                """
                INSERT INTO collections (id, user_id, name, icon, color, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, user_id, clean_name, clean_ic, clean_col, now_iso, now_iso),
            )
            conn.commit()

    return True, "Collection created.", {
        "id": cid,
        "name": clean_name,
        "icon": clean_ic,
        "color": clean_col,
        "item_ids": [],
        "item_count": 0,
        "created_at": now_iso,
        "updated_at": now_iso,
    }


def update_collection(
    user_id: str,
    collection_id: str,
    name: str = None,
    icon: str = None,
    color: str = None,
) -> tuple:
    cid = str(collection_id or "").strip()
    if not cid:
        return False, "Collection ID is required."

    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT id, name, icon, color FROM collections WHERE user_id = ? AND id = ?",
                (user_id, cid),
            )
            row = cur.fetchone()
            if not row:
                return False, "Collection not found."

            new_name = str(name).strip()[:60] if name is not None else row["name"]
            if not new_name:
                return False, "Collection name cannot be empty."

            if new_name.lower() != str(row["name"]).lower():
                cur.execute(
                    "SELECT id FROM collections WHERE user_id = ? AND LOWER(name) = LOWER(?) AND id != ? LIMIT 1",
                    (user_id, new_name, cid),
                )
                if cur.fetchone():
                    return False, f"Collection '{new_name}' already exists."

            new_icon = _clean_icon(icon) if icon is not None else row["icon"]
            new_color = _clean_color(color) if color is not None else row["color"]

            cur.execute(
                """
                UPDATE collections
                SET name = ?, icon = ?, color = ?, updated_at = ?
                WHERE user_id = ? AND id = ?
                """,
                (new_name, new_icon, new_color, now_iso, user_id, cid),
            )
            conn.commit()
    return True, "Collection updated."


def delete_collection(user_id: str, collection_id: str) -> tuple:
    cid = str(collection_id or "").strip()
    if not cid:
        return False, "Collection ID is required."
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("DELETE FROM collections WHERE user_id = ? AND id = ?", (user_id, cid))
            deleted = cur.rowcount
            conn.commit()
    if deleted <= 0:
        return False, "Collection not found."
    return True, "Collection deleted."


def set_collection_item_membership(
    user_id: str,
    collection_id: str,
    item_id: str,
    member: bool = True,
) -> tuple:
    cid = str(collection_id or "").strip()
    iid = str(item_id or "").strip()
    if not cid or not iid:
        return False, "Collection ID and Item ID are required."

    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM collections WHERE user_id = ? AND id = ?", (user_id, cid))
            if not cur.fetchone():
                return False, "Collection not found."

            if member:
                cur.execute(
                    """
                    INSERT OR IGNORE INTO collection_items (user_id, collection_id, item_id, added_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, cid, iid, now_iso),
                )
            else:
                cur.execute(
                    "DELETE FROM collection_items WHERE user_id = ? AND collection_id = ? AND item_id = ?",
                    (user_id, cid, iid),
                )
            cur.execute(
                "UPDATE collections SET updated_at = ? WHERE user_id = ? AND id = ?",
                (now_iso, user_id, cid),
            )
            conn.commit()
    return True, "Updated collection membership."


def set_item_collections(user_id: str, item_id: str, collection_ids: list) -> tuple:
    iid = str(item_id or "").strip()
    if not iid:
        return False, "Item ID is required."

    wanted = {str(cid).strip() for cid in (collection_ids or []) if str(cid).strip()}
    now_iso = datetime.now(timezone.utc).isoformat()

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT id FROM collections WHERE user_id = ?", (user_id,))
            valid_ids = {r["id"] for r in cur.fetchall()}
            target_ids = wanted & valid_ids

            cur.execute(
                "DELETE FROM collection_items WHERE user_id = ? AND item_id = ?",
                (user_id, iid),
            )
            for cid in target_ids:
                cur.execute(
                    """
                    INSERT OR IGNORE INTO collection_items (user_id, collection_id, item_id, added_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, cid, iid, now_iso),
                )
            conn.commit()
    return True, "Updated item collections."