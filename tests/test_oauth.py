# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — OAuth 2.0 Credential & Single-Use State Tests
# ==============================================================================

import database as db
import integrations as oauth_sync


def test_oauth_tokens_and_client_secrets_never_exposed_to_frontend(mv_env):
    _, setup_data = mv_env.setup_admin()
    csrf = setup_data["csrf_token"]
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": csrf}

    r_set = mv_env.client.post(
        "/api/settings",
        json={"anilist_access_token": "secret_user_oauth_token_123", "theme": "dark"},
        headers=auth_hdrs,
    )
    set_data = r_set.json()["settings"]
    assert "anilist_access_token" not in set_data
    assert set_data.get("anilist_connected") is True

    r_srv = mv_env.client.post(
        "/api/admin/oauth-config",
        json={"anilist_client_id": "cid_123", "anilist_client_secret": "top_secret_srv_456"},
        headers=auth_hdrs,
    )
    srv_cfg = r_srv.json()["server_oauth_config"]
    assert srv_cfg.get("anilist_client_id") == "cid_123"
    assert srv_cfg.get("anilist_has_secret") is True
    assert "anilist_client_secret" not in srv_cfg

    # Blank secret input preserves existing stored secret
    mv_env.client.post(
        "/api/admin/oauth-config",
        json={"anilist_client_id": "cid_999", "anilist_client_secret": ""},
        headers=auth_hdrs,
    )
    full_srv = db.get_server_oauth_config(include_secrets=True)
    assert full_srv["anilist_client_secret"] == "top_secret_srv_456"


def test_oauth_initiation_requires_csrf_post_and_single_use_state(mv_env):
    _, setup_data = mv_env.setup_admin()
    csrf = setup_data["csrf_token"]

    # GET /api/oauth/start must be rejected (405 Method Not Allowed or 403 Forbidden)
    r_get = mv_env.client.get("/api/oauth/start?provider=mal", headers=mv_env.hdrs)
    assert r_get.status_code in (403, 405)

    # POST without CSRF token rejected (403)
    r_no_csrf = mv_env.client.post("/api/oauth/start", json={"provider": "mal"}, headers=mv_env.hdrs)
    assert r_no_csrf.status_code == 403

    # POST with valid CSRF token returns authorization URL
    r_ok = mv_env.client.post(
        "/api/oauth/start",
        json={"provider": "mal"},
        headers={**mv_env.hdrs, "X-CSRF-Token": csrf},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["success"] is True
    assert "myanimelist.net" in body["auth_url"]


def test_strict_oauth_callback_session_enforcement_and_base_url_validation(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    admin_uid = setup_data["user"]["id"]

    url_no_uid, err_no_uid = oauth_sync.build_oauth_authorize_url("", "mal", "http://localhost:8080")
    assert url_no_uid is None
    assert "Authentication required" in err_no_uid

    url_bad_base, err_bad_base = oauth_sync.build_oauth_authorize_url(admin_uid, "mal", "javascript:alert(1)")
    assert url_bad_base is None
    assert "Invalid server base URL" in err_bad_base

    # Unauthenticated callback (current_user_id=None) must be rejected and consume state
    state1, _ = db.create_oauth_state(admin_uid, "mal", "http://localhost:8080/index.html")
    ok1, _, msg1 = oauth_sync.handle_oauth_callback(
        code="test_code_123",
        state=state1,
        provider_hint="mal",
        current_user_id=None,
    )
    assert ok1 is False
    assert "session mismatch or expired" in msg1.lower()

    # Replay of consumed state must fail even with valid user
    ok1_replay, _, _ = oauth_sync.handle_oauth_callback(
        code="test_code_123",
        state=state1,
        provider_hint="mal",
        current_user_id=admin_uid,
    )
    assert ok1_replay is False

    # Cross-user callback must be rejected
    state2, _ = db.create_oauth_state(admin_uid, "mal", "http://localhost:8080/index.html")
    ok2, _, msg2 = oauth_sync.handle_oauth_callback(
        code="test_code_456",
        state=state2,
        provider_hint="mal",
        current_user_id="user-other",
    )
    assert ok2 is False
    assert "session mismatch" in msg2.lower()