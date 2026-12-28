# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Dry-Run Sync Diff & Sync-Lock Protection Tests
# ==============================================================================

import database as db
from services.sync_service import compute_pull_dry_run, preserve_caught_up_status


def test_dry_run_diff_and_sync_lock_protection(mv_env):
    mv_env.setup_admin("admin", "AdminPassword9")
    uid = "user-admin"

    # Save a Sync-Locked item and a Caught Up item locally
    db.save_item(
        uid,
        {
            "id": "ani-1",
            "type": "anime",
            "title": "Frieren",
            "status": "Caught Up",
            "progress": 28,
            "score": 10,
            "notes": "My private note",
            "sync_locked": True,
        },
        source="manual",
    )

    existing = db.get_all_items(uid)
    incoming_remote = [
        {
            "id": "ani-1",
            "type": "anime",
            "title": "Frieren",
            "status": "Watching",
            "progress": 12,
            "score": 5,
        },
        {
            "id": "ani-2",
            "type": "anime",
            "title": "Solo Leveling Season 2",
            "status": "Plan to Watch",
            "progress": 0,
        },
    ]

    # 1. Dry-run preview identifies 1 new item and 1 locked/protected item
    diff = compute_pull_dry_run(existing, incoming_remote, "AniList")
    assert diff["dry_run"] is True
    assert diff["to_add_count"] == 1
    assert diff["locked_skipped_count"] == 1

    # 2. Caught Up status is preserved when remote provider reports 'Watching'
    assert preserve_caught_up_status(existing[0], "Watching", 28) == "Caught Up"

    # 3. API source upsert respects sync_locked and does not overwrite local progress/score/notes
    db.save_items_batch(uid, incoming_remote, source="api", snapshot_label="Test API Pull")
    after_items = {i["id"]: i for i in db.get_all_items(uid)}
    assert after_items["ani-1"]["progress"] == 28
    assert after_items["ani-1"]["score"] == 10
    assert after_items["ani-1"]["notes"] == "My private note"