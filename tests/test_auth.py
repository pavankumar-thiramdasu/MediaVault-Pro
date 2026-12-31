# ==============================================================================
# MediaVault Pro v7.1 (FastAPI) — Authentication, Sessions & Argon2id Tests
# ==============================================================================

import config
import database as db
from security.passwords import hash_password_legacy_pbkdf2
from security.sessions import hash_session_token


def test_no_session_token_in_json_or_header_fallback_and_9char_policy(mv_env):
    # 1. Password shorter than 9 characters must be rejected
    r_short, _ = mv_env.setup_admin("admin", "8charpw!")
    assert r_short.status_code == 400

    # 2. Valid 9+ character password creates initial admin & sets HttpOnly cookie
    r_ok, data = mv_env.setup_admin("admin", "9charpass")
    assert r_ok.status_code == 200
    assert "token" not in data, "Session token must NOT be exposed in setup JSON"
    assert data.get("csrf_token")

    csrf = data["csrf_token"]
    mv_env.client.post("/api/auth/logout", headers={**mv_env.hdrs, "X-CSRF-Token": csrf})

    # 3. Standard login also omits session token from JSON body
    r_login = mv_env.client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "9charpass"},
        headers=mv_env.hdrs,
    )
    login_data = r_login.json()
    assert r_login.status_code == 200
    assert "token" not in login_data, "Session token must NOT be exposed in login JSON"

    cookie_tok = mv_env.client.cookies.get(config.SESSION_COOKIE_NAME)
    assert cookie_tok

    with db.get_db_connection(mv_env.db_path) as conn:
        tok_row = conn.execute("SELECT token FROM sessions LIMIT 1").fetchone()
        stored_tok = tok_row[0]

    # Session token stored in SQLite must be SHA-256 hashed, never plaintext
    assert stored_tok != cookie_tok
    assert stored_tok == hash_session_token(cookie_tok)

    # 4. Header-based X-Session-Token must not be accepted without the HttpOnly cookie
    anon_client = mv_env.new_client()
    for candidate in (cookie_tok, stored_tok):
        r_hdr = anon_client.get(
            "/api/items",
            headers={"X-Requested-With": "MediaVault", "X-Session-Token": candidate},
        )
        assert r_hdr.status_code == 401


def test_legacy_pbkdf2_transparent_upgrade_without_compulsory_reset(mv_env):
    pw_hash, salt = hash_password_legacy_pbkdf2("legacy9pw")
    with db.get_db_connection(mv_env.db_path) as conn:
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, is_locked, created_at) "
            "VALUES ('u-leg', 'legacyuser', ?, ?, 'user', 0, '2025-01-01T00:00:00Z')",
            (pw_hash, salt),
        )
        conn.commit()

    r_login = mv_env.client.post(
        "/api/auth/login",
        json={"username": "legacyuser", "password": "legacy9pw"},
        headers=mv_env.hdrs,
    )
    data = r_login.json()
    assert r_login.status_code == 200
    assert data["user"]["password_change_required"] is False

    with db.get_db_connection(mv_env.db_path) as conn:
        row = conn.execute("SELECT password_hash, salt FROM users WHERE id = 'u-leg'").fetchone()
        assert row[0].startswith("$argon2id$")
        assert row[1] == ""


def test_unauthenticated_status_hides_db_path_and_blocks_remote_setup(mv_env, monkeypatch):
    r_status = mv_env.client.get("/api/status", headers=mv_env.hdrs)
    assert r_status.status_code == 200
    status_data = r_status.json()
    assert status_data["authenticated"] is False
    assert "db" not in status_data

    # Simulate a non-localhost LAN client attempting first-run setup without a setup token
    monkeypatch.setattr("routers.auth.get_client_ip", lambda req: "192.168.1.55")
    r_blocked = mv_env.client.post(
        "/api/auth/setup",
        json={"username": "lanattacker", "password": "ValidPassword99"},
        headers=mv_env.hdrs,
    )
    assert r_blocked.status_code == 403

    # With a valid one-time setup token configured, remote setup succeeds once
    monkeypatch.setenv("MEDIAVAULT_SETUP_TOKEN", "one-time-lan-secret")
    r_allowed = mv_env.client.post(
        "/api/auth/setup",
        json={
            "username": "admin",
            "password": "ValidPassword99",
            "setup_token": "one-time-lan-secret",
        },
        headers=mv_env.hdrs,
    )
    assert r_allowed.status_code == 200
    assert r_allowed.json().get("success") is True