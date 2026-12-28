# ==============================================================================
# MediaVault Pro v6.2 — Vault Sharing Repository (database/repositories/sharing.py)
# ==============================================================================
# [STUDY NOTE]:
# - Isolates multi-user sharing queries so private vault items are never leaked
#   when another user views a shared vault.
# ==============================================================================

from database.connection import DB_LOCK, get_db_connection


def list_shared_users(exclude_user_id: str):
    """
    Returns all unlocked users who have enabled `share_list = 1` (excluding
    `exclude_user_id`), along with their count of non-trashed shared items.
    """
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT u.id, u.username,
                       COALESCE(SUM(CASE WHEN m.is_shared = 1 AND m.is_trashed = 0 THEN 1 ELSE 0 END), 0) AS item_count
                FROM users u
                LEFT JOIN media m ON m.user_id = u.id
                WHERE u.share_list = 1 AND u.is_locked = 0 AND u.id != ?
                GROUP BY u.id
                ORDER BY u.username ASC
                """,
                (exclude_user_id,),
            )
            return [dict(r) for r in cur.fetchall()]


def update_items_sharing(user_id: str, mode: str, status_filter: str = None, item_id: str = None, is_shared: bool = False):
    """
    Updates `is_shared` flags for a single item, all items, no items, or all
    items matching a specific status (e.g., 'Completed').
    """
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            if mode == "single" and item_id:
                cur.execute(
                    "UPDATE media SET is_shared = ? WHERE user_id = ? AND id = ?",
                    (1 if is_shared else 0, user_id, item_id),
                )
            elif mode == "all":
                cur.execute("UPDATE media SET is_shared = 1 WHERE user_id = ?", (user_id,))
            elif mode == "none":
                cur.execute("UPDATE media SET is_shared = 0 WHERE user_id = ?", (user_id,))
            elif mode == "status" and status_filter:
                cur.execute(
                    "UPDATE media SET is_shared = 1 WHERE user_id = ? AND status = ?",
                    (user_id, status_filter),
                )
            conn.commit()