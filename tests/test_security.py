# ==============================================================================
# MediaVault Pro v7.1 (FastAPI) — Encryption, Key Rotation, CSRF & Hardening Tests
# ==============================================================================

import os
import pytest
from cryptography.fernet import Fernet

import config
import database as db
from security.encryption import (
    EncryptionKeyError,
    export_master_key_backup,
    restore_master_key_from_backup,
    database_has_encrypted_values,
)
from security.sessions import hash_session_token


def test_encryption_key_safety_and_multifernet_rotation_with_backups(mv_env):
    _, setup_data = mv_env.setup_admin()
    csrf = setup_data["csrf_token"]
    mv_env.client.post(
        "/api/settings",
        json={"mal_access_token": "my_secret_mal_tok"},
        headers={**mv_env.hdrs, "X-CSRF-Token": csrf},
    )

    # Create an encrypted .db.enc backup under the original key
    enc_backup_path = db.create_rolling_backup(label="pre_rotate", encrypt=True)
    assert enc_backup_path and enc_backup_path.endswith(".db.enc")

    # Export key backup, then delete key file -> must refuse to auto-create a replacement key
    key_backup_path = os.path.join(mv_env.temp_dir.name, "key_backup.bak")
    export_master_key_backup(key_backup_path)
    os.remove(mv_env.key_file)

    with pytest.raises(EncryptionKeyError):
        config._load_or_create_master_key(db_path=mv_env.db_path, key_file=mv_env.key_file)

    # Restore key from backup -> works again
    restore_master_key_from_backup(key_backup_path, target_key_file=mv_env.key_file)
    assert (
        db.get_user_settings("user-admin", include_secrets=True)["mal_access_token"]
        == "my_secret_mal_tok"
    )

    # Rotate to a new primary key via MultiFernet (re-encrypts DB rows AND .db.enc backups)
    with open(mv_env.key_file, "rb") as kf:
        old_key = kf.read().strip().decode("utf-8")
    new_key = Fernet.generate_key().decode("utf-8")
    os.environ["MEDIAVAULT_MASTER_KEY"] = new_key
    os.environ["MEDIAVAULT_PREVIOUS_KEYS"] = old_key

    rotated_cnt = db.rotate_all_encrypted_db_secrets(include_backups=True)
    assert rotated_cnt >= 2

    # Remove old key from MEDIAVAULT_PREVIOUS_KEYS -> both DB and old .db.enc backup must work with new_key alone
    os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)
    assert (
        db.get_user_settings("user-admin", include_secrets=True)["mal_access_token"]
        == "my_secret_mal_tok"
    )
    ok_backup, msg_backup = db.verify_sqlite_file(enc_backup_path)
    assert ok_backup, f"Re-encrypted backup failed verification under new key: {msg_backup}"


def test_database_has_encrypted_values_fails_closed_on_corrupted_db(mv_env):
    corrupt_db = os.path.join(mv_env.temp_dir.name, "corrupt.db")
    with open(corrupt_db, "wb") as f:
        f.write(b"NOT_A_VALID_SQLITE_HEADER_BYTES_1234567890")

    with pytest.raises(EncryptionKeyError):
        database_has_encrypted_values(db_path=corrupt_db)


def test_malformed_session_expiry_rejected(mv_env):
    mv_env.setup_admin()
    hashed_bad = hash_session_token("bad-tok-hashed")
    with db.get_db_connection(mv_env.db_path) as conn:
        conn.execute(
            "INSERT INTO sessions (token, csrf_token, user_id, created_at, last_active_at, expires_at) "
            "VALUES ('bad-tok', 'csrf', 'user-admin', 'now', 'not-a-date', 'not-a-date')"
        )
        conn.execute(
            "INSERT INTO sessions (token, csrf_token, user_id, created_at, last_active_at, expires_at) "
            "VALUES (?, 'csrf', 'user-admin', 'now', 'not-a-date', 'not-a-date')",
            (hashed_bad,),
        )
        conn.commit()

    assert db.get_user_by_session("bad-tok") is None
    assert db.get_user_by_session("bad-tok-hashed") is None

    with db.get_db_connection(mv_env.db_path) as conn:
        remaining = conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE token = ?", (hashed_bad,)
        ).fetchone()[0]
        assert remaining == 0


def test_untrusted_proxy_headers_and_host_validation(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    csrf = setup_data["csrf_token"]

    r_oauth = mv_env.client.post(
        "/api/oauth/start",
        json={"provider": "mal"},
        headers={
            **mv_env.hdrs,
            "X-CSRF-Token": csrf,
            "X-Forwarded-Host": "evil-attacker.example.com",
            "X-Forwarded-Proto": "https",
        },
    )
    assert r_oauth.status_code == 200
    auth_url = r_oauth.json().get("auth_url", "")
    assert "evil-attacker.example.com" not in auth_url
    assert "redirect_uri=http%3A%2F%2Flocalhost" in auth_url


def test_settings_endpoint_enforces_strict_allowlist(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    csrf = setup_data["csrf_token"]

    r_ok = mv_env.client.post(
        "/api/settings",
        json={"theme": "dark", "anilist_username": "pavan"},
        headers={**mv_env.hdrs, "X-CSRF-Token": csrf},
    )
    assert r_ok.status_code == 200

    # Arbitrary and internal keys must be rejected
    for bad_payload in (
        {"arbitrary_injected_key": "value"},
        {"comick_hid_map": '{"hack": 1}'},
        {"theme": "x" * 5000},
    ):
        r_bad = mv_env.client.post(
            "/api/settings",
            json=bad_payload,
            headers={**mv_env.hdrs, "X-CSRF-Token": csrf},
        )
        assert r_bad.status_code == 400


def test_quick_link_requires_explicit_confirmation_and_valid_http_url(mv_env):
    mv_env.setup_admin("admin", "AdminPassword9")

    # 1. Valid URL renders explicit confirmation button and does NOT auto-submit on load
    r_valid = mv_env.client.get(
        "/quick-link?url=https%3A%2F%2Fmangadex.org%2Ftitle%2F123&title=Solo%20Leveling"
    )
    assert r_valid.status_code == 200
    body = r_valid.text
    assert 'id="ql-confirm-btn"' in body
    assert "\nsendQuickLink();\n" not in body
    assert "onclick=" not in body

    # 2. Non-HTTP(S) URLs like javascript: are rejected cleanly without a save button
    r_bad = mv_env.client.get("/quick-link?url=javascript%3Aalert(1)&title=Bad")
    assert r_bad.status_code == 200
    assert 'id="ql-confirm-btn"' not in r_bad.text
    assert "Invalid URL" in r_bad.text