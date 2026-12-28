# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Authentication, Sessions & Argon2id Tests
# ==============================================================================

import database as db
from security.passwords import hash_password_legacy_pbkdf2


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

    with db.get_db_connection(mv_env.db_path) as conn:
        tok_row = conn.execute("SELECT token FROM sessions LIMIT 1").fetchone()
        raw_tok = tok_row[0]

    # 4. Header-based X-Session-Token must not be accepted without the HttpOnly cookie
    anon_client = mv_env.new_client()
    r_hdr = anon_client.get(
        "/api/items",
        headers={"X-Requested-With": "MediaVault", "X-Session-Token": raw_tok},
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