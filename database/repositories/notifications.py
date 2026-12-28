# ==============================================================================
# MediaVault Pro v6.2 — Notifications, Activity History, Undo & Reminders Repo
# ==============================================================================
# [STUDY NOTE]:
# - Manages per-user activity audit logs, 1-click undo/rollback snapshots,
#   perishable sync notifications, and season/stalled reminder states.
# ==============================================================================

import json
import time
import secrets
from datetime import datetime, timezone

from database.connection import DB_LOCK, get_db_connection, redact_secrets
from database.repositories.backups import log_error


def log_activity_change(user_id: str, action: str, item_id: str = "", item_title: str = "", details: str = ""):
    if not user_id:
        return
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    """
                    INSERT INTO activity_history (user_id, timestamp, action, item_id, item_title, details)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        now_str,
                        str(action)[:60],
                        str(item_id or ""),
                        str(item_title or "")[:140],
                        redact_secrets(str(details or ""))[:400],
                    ),
                )
                cur.execute(
                    """
                    DELETE FROM activity_history
                    WHERE user_id = ? AND id NOT IN (
                        SELECT id FROM activity_history WHERE user_id = ? ORDER BY id DESC LIMIT 200
                    )
                    """,
                    (user_id, user_id),
                )
                conn.commit()
        except Exception:
            pass


def get_activity_history(user_id: str, limit: int = 60):
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, timestamp, action, item_id, item_title, details
                FROM activity_history
                WHERE user_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (user_id, int(limit)),
            )
            return [dict(r) for r in cur.fetchall()]


def create_undo_snapshot(user_id: str, label: str = "Pre-Change Snapshot", item_ids=None):
    """Saves a JSON snapshot of the user's vault (or subset of items) before a destructive or batch action."""
    if not user_id:
        return None
    from database.repositories.media import get_all_items

    snap_id = f"snap-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    all_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    if item_ids:
        id_set = set(str(x) for x in item_ids)
        subset = [i for i in all_items if str(i.get("id")) in id_set]
        mode = "subset"
    else:
        subset = all_items
        mode = "full"

    payload = json.dumps({"mode": mode, "items": subset})
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    """
                    INSERT INTO undo_snapshots (id, user_id, label, snapshot_json, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (snap_id, user_id, str(label)[:100], payload, now_str),
                )
                cur.execute(
                    """
                    DELETE FROM undo_snapshots
                    WHERE user_id = ? AND id NOT IN (
                        SELECT id FROM undo_snapshots WHERE user_id = ? ORDER BY created_at DESC LIMIT 15
                    )
                    """,
                    (user_id, user_id),
                )
                conn.commit()
                return snap_id
        except Exception as e:
            log_error("UNDO_SNAP", "Failed creating undo snapshot", str(e), user_id=user_id)
            return None


def list_undo_snapshots(user_id: str):
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, label, created_at
                FROM undo_snapshots
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT 10
                """,
                (user_id,),
            )
            return [dict(r) for r in cur.fetchall()]


def restore_undo_snapshot(user_id: str, snapshot_id: str = None):
    """Restores a full or subset undo snapshot and logs the rollback."""
    from database.repositories.media import _upsert_item_cursor

    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            if snapshot_id:
                cur.execute(
                    "SELECT * FROM undo_snapshots WHERE user_id = ? AND id = ?",
                    (user_id, snapshot_id),
                )
            else:
                cur.execute(
                    "SELECT * FROM undo_snapshots WHERE user_id = ? ORDER BY created_at DESC LIMIT 1",
                    (user_id,),
                )
            row = cur.fetchone()
            if not row:
                return False, "No undo snapshot found."

            try:
                data = json.loads(row["snapshot_json"])
                mode = data.get("mode", "subset")
                snap_items = data.get("items", [])
                if mode == "full":
                    cur.execute("DELETE FROM media WHERE user_id = ?", (user_id,))
                for it in snap_items:
                    _upsert_item_cursor(cur, user_id, it, source="restore")
                cur.execute("DELETE FROM undo_snapshots WHERE id = ?", (row["id"],))
                conn.commit()
            except Exception as e:
                log_error("UNDO_RESTORE", "Failed restoring snapshot", str(e), user_id=user_id)
                return False, str(e)

    log_activity_change(user_id, "ROLLBACK_RESTORED", "", row["label"], f"Restored {len(snap_items)} item(s)")
    return True, f"Rolled back '{row['label']}' ({len(snap_items)} item(s) restored)."


def add_user_notification(user_id: str, title: str, message: str, badge: str = "SYNC", thumbnail: str = ""):
    if not user_id or not title:
        return None
    notif_id = f"notif-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    """
                    INSERT INTO user_notifications (id, user_id, badge, title, message, thumbnail, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (notif_id, user_id, str(badge).upper(), str(title), str(message), str(thumbnail or ""), now_str),
                )
                cur.execute(
                    """
                    DELETE FROM user_notifications
                    WHERE user_id = ? AND id NOT IN (
                        SELECT id FROM user_notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 100
                    )
                    """,
                    (user_id, user_id),
                )
                conn.commit()
        except Exception as e:
            log_error("USER_NOTIF", "Failed to save notification", str(e), user_id=user_id)
    return notif_id


def get_user_notifications(user_id: str, limit: int = 50):
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT id, badge, title, message, thumbnail, created_at AS timestamp
                FROM user_notifications
                WHERE user_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (user_id, int(limit)),
            )
            return [dict(r) for r in cur.fetchall()]


def delete_user_notification(user_id: str, notif_id: str):
    with DB_LOCK:
        with get_db_connection() as conn:
            conn.execute(
                "DELETE FROM user_notifications WHERE user_id = ? AND id = ?",
                (user_id, notif_id),
            )
            conn.commit()


def clear_user_notifications(user_id: str):
    with DB_LOCK:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM user_notifications WHERE user_id = ?", (user_id,))
            conn.commit()


def mark_reminder_action(user_id: str, reminder_key: str, action: str = "checked"):
    if not user_id or not reminder_key:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            if action == "reset":
                cur.execute(
                    "DELETE FROM dismissed_reminders WHERE user_id = ? AND reminder_key = ?",
                    (user_id, reminder_key),
                )
            else:
                cur.execute(
                    """
                    INSERT OR REPLACE INTO dismissed_reminders (user_id, reminder_key, action, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (user_id, str(reminder_key), str(action), now_iso),
                )
            conn.commit()


def get_user_reminder_states(user_id: str):
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT reminder_key, action FROM dismissed_reminders WHERE user_id = ?",
                (user_id,),
            )
            return {r[0]: r[1] for r in cur.fetchall()}