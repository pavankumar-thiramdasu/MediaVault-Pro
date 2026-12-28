# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Multi-User Private vs. Shared Vault Isolation
# ==============================================================================


def test_multi_user_private_and_shared_vault_isolation(mv_env):
    _, setup_data = mv_env.setup_admin("alice", "AlicePassword9")
    alice_csrf = setup_data["csrf_token"]
    alice_uid = setup_data["user"]["id"]
    alice_hdrs = {**mv_env.hdrs, "X-CSRF-Token": alice_csrf}

    # Alice adds 1 private item and 1 shared item, and enables list sharing
    mv_env.client.post(
        "/api/items",
        json=[
            {"id": "priv-1", "type": "anime", "title": "Private Anime", "status": "Watching", "is_shared": False},
            {"id": "shar-1", "type": "anime", "title": "Shared Anime", "status": "Completed", "is_shared": True},
        ],
        headers=alice_hdrs,
    )
    mv_env.client.post("/api/users/preferences", json={"share_list": True}, headers=alice_hdrs)

    # Alice creates Bob
    mv_env.client.post(
        "/api/admin/users",
        json={"action": "create", "username": "bob", "password": "BobPassword99", "role": "user"},
        headers=alice_hdrs,
    )

    # Bob signs in on a separate client session
    bob_client = mv_env.new_client()
    r_bob = bob_client.post(
        "/api/auth/login",
        json={"username": "bob", "password": "BobPassword99"},
        headers=mv_env.hdrs,
    )
    assert r_bob.status_code == 200
    bob_csrf = r_bob.json()["csrf_token"]
    bob_hdrs = {**mv_env.hdrs, "X-CSRF-Token": bob_csrf}

    # Bob fetches Alice's vault -> must ONLY see 'shar-1', never 'priv-1'
    r_alice_shared = bob_client.get(f"/api/items?owner_id={alice_uid}", headers=mv_env.hdrs)
    assert r_alice_shared.status_code == 200
    shared_items = r_alice_shared.json()
    assert len(shared_items) == 1
    assert shared_items[0]["id"] == "shar-1"

    # If Alice turns off share_list, Bob is denied access (403) to Alice's vault
    mv_env.client.post("/api/users/preferences", json={"share_list": False}, headers=alice_hdrs)
    r_alice_closed = bob_client.get(f"/api/items?owner_id={alice_uid}", headers=mv_env.hdrs)
    assert r_alice_closed.status_code == 403
    assert "not shared" in r_alice_closed.json().get("error", "").lower()

    # Bob attempting to delete Alice's item only affects Bob's own namespace, leaving Alice's item intact
    bob_client.delete("/api/items/priv-1?permanent=true", headers=bob_hdrs)
    r_alice_own = mv_env.client.get("/api/items", headers=mv_env.hdrs).json()
    assert len(r_alice_own) == 2