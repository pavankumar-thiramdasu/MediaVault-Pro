# ==============================================================================
# MediaVault Pro v7.0 (FastAPI) — Media CRUD, Bulk Edit, Import & Undo Tests
# ==============================================================================


def test_media_crud_bulk_edit_import_conflict_and_undo(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    csrf = setup_data["csrf_token"]
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": csrf}

    # 1. Create two items
    r_save = mv_env.client.post(
        "/api/items",
        json=[
            {
                "id": "m-1",
                "type": "manga",
                "title": "Solo Leveling",
                "status": "Reading",
                "progress": 110,
                "total": 200,
                "score": 9,
                "notes": "Great art",
            },
            {
                "id": "m-2",
                "type": "novel",
                "title": "Omniscient Reader",
                "status": "Plan to Read",
                "progress": 0,
                "total": 551,
            },
        ],
        headers=auth_hdrs,
    )
    assert r_save.status_code == 200
    assert r_save.json()["count"] == 2

    # 2. Atomic bulk update -> mark both Completed
    r_bulk = mv_env.client.post(
        "/api/items/bulk",
        json={"item_ids": ["m-1", "m-2"], "updates": {"status": "Completed"}},
        headers=auth_hdrs,
    )
    assert r_bulk.status_code == 200
    snap_id = r_bulk.json()["snapshot_id"]
    assert snap_id

    # 3. Rollback bulk edit using the undo snapshot
    r_undo = mv_env.client.post(
        "/api/undo/restore",
        json={"snapshot_id": snap_id},
        headers=auth_hdrs,
    )
    assert r_undo.status_code == 200
    items = mv_env.client.get("/api/items", headers=mv_env.hdrs).json()
    by_id = {i["id"]: i for i in items}
    assert by_id["m-1"]["status"] == "Reading"

    # 4. Import preview detects conflict on m-1 (local note/score differs)
    incoming = [
        {
            "id": "m-1",
            "type": "manga",
            "title": "Solo Leveling",
            "status": "Completed",
            "progress": 200,
            "score": 6,
            "notes": "Overwritten note",
        }
    ]
    r_prev = mv_env.client.post(
        "/api/items/import-preview",
        json={"items": incoming},
        headers=auth_hdrs,
    )
    assert r_prev.status_code == 200
    assert r_prev.json()["conflict_count"] == 1

    # 5. Apply import with preserve_local -> updates progress to 200 but preserves score=9 & local notes
    r_app = mv_env.client.post(
        "/api/items/import-apply",
        json={"items": incoming, "conflict_mode": "preserve_local", "auto_enrich": False},
        headers=auth_hdrs,
    )
    assert r_app.status_code == 200
    updated_items = {i["id"]: i for i in mv_env.client.get("/api/items", headers=mv_env.hdrs).json()}
    assert updated_items["m-1"]["progress"] == 200
    assert updated_items["m-1"]["score"] == 9
    assert updated_items["m-1"]["notes"] == "Great art"