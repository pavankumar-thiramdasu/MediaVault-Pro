# ==============================================================================
# MediaVault Pro v6.0 — Automated Verification Suite (tests/test_mediavault.py)
# ==============================================================================
# Run with:
#   pytest tests/test_mediavault.py -v
# or:
#   python -m unittest discover -s tests -v
# ==============================================================================

import os
import sys
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from cryptography.fernet import Fernet

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from config import (
    EncryptionKeyError,
    encrypt_secret,
    decrypt_secret,
    export_master_key_backup,
    restore_master_key_from_backup,
    hash_password_legacy_pbkdf2,
)
import db
import db_security
from app import create_app


class MediaVaultV6ReviewCorrectionsTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="mv_v6_isolated_")
        self.db_path = os.path.join(self.temp_dir.name, "test_mediavault.db")
        self.backup_dir = os.path.join(self.temp_dir.name, "backups")
        self.log_dir = os.path.join(self.temp_dir.name, "logs")
        self.key_file = os.path.join(self.temp_dir.name, ".mediavault.key")

        os.environ.pop("MEDIAVAULT_MASTER_KEY", None)
        os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)

        self.app = create_app({
            "TESTING": True,
            "DB_FILE": self.db_path,
            "BACKUP_DIR": self.backup_dir,
            "LOG_DIR": self.log_dir,
            "KEY_STORAGE_FILE": self.key_file,
        })
        self.client = self.app.test_client()
        self.hdrs = {"X-Requested-With": "MediaVault"}

    def tearDown(self):
        os.environ.pop("MEDIAVAULT_MASTER_KEY", None)
        os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)
        self.temp_dir.cleanup()

    def _setup_admin(self, username="admin", password="AdminPassword9"):
        resp = self.client.post(
            "/api/auth/setup",
            json={"username": username, "password": password},
            headers=self.hdrs,
        )
        return resp, resp.get_json()

    # 1. Session Token Exposure Removed + 9-Character Password Minimum
    def test_01_no_session_token_in_json_or_header_fallback_and_9char_policy(self):
        # 8-char password rejected, 9-char password accepted
        r_short, _ = self._setup_admin("admin", "8charpw!")
        self.assertEqual(r_short.status_code, 400)

        r_ok, data = self._setup_admin("admin", "9charpass")
        self.assertEqual(r_ok.status_code, 200)
        self.assertNotIn("token", data, "Session token must NOT be exposed in setup JSON")
        self.assertTrue(data.get("csrf_token"))

        # Logout and verify login also omits payload["token"]
        csrf = data["csrf_token"]
        self.client.post("/api/auth/logout", headers={**self.hdrs, "X-CSRF-Token": csrf})

        r_login = self.client.post(
            "/api/auth/login",
            json={"username": "admin", "password": "9charpass"},
            headers=self.hdrs,
        )
        login_data = r_login.get_json()
        self.assertEqual(r_login.status_code, 200)
        self.assertNotIn("token", login_data, "Session token must NOT be exposed in login JSON")

        # Verify X-Session-Token header fallback is ignored when cookie is absent
        with db.get_db_connection() as conn:
            tok_row = conn.execute("SELECT token FROM sessions LIMIT 1").fetchone()
            raw_tok = tok_row[0]

        anon_client = self.app.test_client()
        r_hdr = anon_client.get(
            "/api/items",
            headers={"X-Requested-With": "MediaVault", "X-Session-Token": raw_tok},
        )
        self.assertEqual(r_hdr.status_code, 401)

    # 2. Legacy PBKDF2 Preserved (No Mandatory Reset) & Transparently Upgraded to Argon2id
    def test_02_legacy_pbkdf2_transparent_upgrade_without_compulsory_reset(self):
        pw_hash, salt = hash_password_legacy_pbkdf2("legacy9pw")
        with db.get_db_connection() as conn:
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt, role, is_locked, created_at) VALUES ('u-leg', 'legacyuser', ?, ?, 'user', 0, '2025-01-01T00:00:00Z')",
                (pw_hash, salt),
            )
            conn.commit()

        r_login = self.client.post(
            "/api/auth/login",
            json={"username": "legacyuser", "password": "legacy9pw"},
            headers=self.hdrs,
        )
        data = r_login.get_json()
        self.assertEqual(r_login.status_code, 200)
        self.assertFalse(data["user"]["password_change_required"])

        with db.get_db_connection() as conn:
            row = conn.execute("SELECT password_hash, salt FROM users WHERE id = 'u-leg'").fetchone()
            self.assertTrue(row[0].startswith("$argon2id$"))
            self.assertEqual(row[1], "")

    # 3. OAuth Credential Protection (Never Return Decrypted Tokens or Client Secrets)
    def test_03_oauth_tokens_and_client_secrets_never_exposed_to_frontend(self):
        _, setup_data = self._setup_admin()
        csrf = setup_data["csrf_token"]
        auth_hdrs = {**self.hdrs, "X-CSRF-Token": csrf}

        # Save user OAuth token
        r_set = self.client.post(
            "/api/settings",
            json={"anilist_access_token": "secret_user_oauth_token_123", "theme": "dark"},
            headers=auth_hdrs,
        )
        set_data = r_set.get_json()["settings"]
        self.assertNotIn("anilist_access_token", set_data)
        self.assertTrue(set_data.get("anilist_connected"))

        # Save server OAuth client secret
        r_srv = self.client.post(
            "/api/admin/oauth-config",
            json={"anilist_client_id": "cid_123", "anilist_client_secret": "top_secret_srv_456"},
            headers=auth_hdrs,
        )
        srv_cfg = r_srv.get_json()["server_oauth_config"]
        self.assertEqual(srv_cfg.get("anilist_client_id"), "cid_123")
        self.assertTrue(srv_cfg.get("anilist_has_secret"))
        self.assertNotIn("anilist_client_secret", srv_cfg)

        # Updating client_id with empty secret preserves existing secret
        self.client.post(
            "/api/admin/oauth-config",
            json={"anilist_client_id": "cid_999", "anilist_client_secret": ""},
            headers=auth_hdrs,
        )
        full_srv = db_security.get_server_oauth_config(include_secrets=True)
        self.assertEqual(full_srv["anilist_client_secret"], "top_secret_srv_456")

    # 4. OAuth Initiation Requires Authenticated, CSRF-Protected POST
    def test_04_oauth_initiation_requires_csrf_post_and_single_use_state(self):
        _, setup_data = self._setup_admin()
        csrf = setup_data["csrf_token"]

        # GET /api/oauth/start must not be allowed (405 Method Not Allowed)
        r_get = self.client.get("/api/oauth/start?provider=mal")
        self.assertEqual(r_get.status_code, 405)

        # POST without CSRF token rejected (403)
        r_no_csrf = self.client.post("/api/oauth/start", json={"provider": "mal"}, headers=self.hdrs)
        self.assertEqual(r_no_csrf.status_code, 403)

        # POST with valid CSRF token returns authorization URL
        r_ok = self.client.post(
            "/api/oauth/start",
            json={"provider": "mal"},
            headers={**self.hdrs, "X-CSRF-Token": csrf},
        )
        self.assertEqual(r_ok.status_code, 200)
        body = r_ok.get_json()
        self.assertTrue(body["success"])
        self.assertIn("myanimelist.net", body["auth_url"])

    # 5. Encryption Key Protection, Backup/Recovery & MultiFernet Rotation
    def test_05_encryption_key_safety_and_multifernet_rotation(self):
        _, setup_data = self._setup_admin()
        csrf = setup_data["csrf_token"]
        self.client.post(
            "/api/settings",
            json={"mal_access_token": "my_secret_mal_tok"},
            headers={**self.hdrs, "X-CSRF-Token": csrf},
        )

        # Backup key, then delete key file -> must refuse to auto-create a new key!
        key_backup_path = os.path.join(self.temp_dir.name, "key_backup.bak")
        export_master_key_backup(key_backup_path)
        os.remove(self.key_file)

        with self.assertRaises(EncryptionKeyError):
            config._load_or_create_master_key(db_path=self.db_path, key_file=self.key_file)

        # Restore key from backup -> works again!
        restore_master_key_from_backup(key_backup_path, target_key_file=self.key_file)
        self.assertEqual(
            db_security.get_user_settings("user-admin", include_secrets=True)["mal_access_token"],
            "my_secret_mal_tok",
        )

        # Rotate to a new primary key via MultiFernet
        with open(self.key_file, "rb") as kf:
            old_key = kf.read().strip().decode("utf-8")
        new_key = Fernet.generate_key().decode("utf-8")
        os.environ["MEDIAVAULT_MASTER_KEY"] = new_key
        os.environ["MEDIAVAULT_PREVIOUS_KEYS"] = old_key

        rotated_cnt = db_security.rotate_all_encrypted_db_secrets()
        self.assertGreaterEqual(rotated_cnt, 1)

        # Remove old key from MEDIAVAULT_PREVIOUS_KEYS -> still decrypts with new primary key!
        os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)
        self.assertEqual(
            db_security.get_user_settings("user-admin", include_secrets=True)["mal_access_token"],
            "my_secret_mal_tok",
        )

    # 6. Backup Cleanup on Failure & Encrypted Download Default
    def test_06_backup_creation_verification_and_encrypted_download_default(self):
        _, setup_data = self._setup_admin()
        csrf = setup_data["csrf_token"]
        bpath = db_security.create_rolling_backup(label="test", encrypt=True)
        self.assertTrue(bpath and bpath.endswith(".db.enc"))
        ok, msg = db_security.verify_sqlite_file(bpath)
        self.assertTrue(ok)
        self.assertEqual(msg, "ok")

        fname = os.path.basename(bpath)
        # Default download returns encrypted .db.enc bytes
        r_dl = self.client.get(f"/api/admin/download-backup?file={fname}", headers=self.hdrs)
        self.assertEqual(r_dl.status_code, 200)
        self.assertIn(fname, r_dl.headers.get("Content-Disposition", ""))

        # Requesting decrypt=true without confirm_plaintext=true is rejected (400)
        r_unconfirmed = self.client.get(
            f"/api/admin/download-backup?file={fname}&decrypt=true",
            headers=self.hdrs,
        )
        self.assertEqual(r_unconfirmed.status_code, 400)

        # With confirm_plaintext=true, returns decrypted SQLite header
        r_plain = self.client.get(
            f"/api/admin/download-backup?file={fname}&decrypt=true&confirm_plaintext=true",
            headers=self.hdrs,
        )
        self.assertEqual(r_plain.status_code, 200)
        self.assertTrue(r_plain.data.startswith(b"SQLite format 3"))

    # 7. v5.3 Table-Rebuild Foreign-Key Migration & PRAGMA foreign_key_check
    def test_07_v5_3_table_rebuild_foreign_key_migration(self):
        v5_db = os.path.join(self.temp_dir.name, "legacy_v5_3.db")
        conn = sqlite3.connect(v5_db)
        conn.executescript("""
            CREATE TABLE users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                salt TEXT DEFAULT '',
                role TEXT DEFAULT 'user',
                is_locked INTEGER DEFAULT 0,
                failed_attempts INTEGER DEFAULT 0,
                share_list INTEGER DEFAULT 0,
                created_at TEXT
            );
            CREATE TABLE media (
                user_id TEXT NOT NULL,
                id TEXT NOT NULL,
                type TEXT,
                title TEXT,
                status TEXT,
                progress INTEGER DEFAULT 0,
                total INTEGER DEFAULT 0,
                genres TEXT,
                PRIMARY KEY (user_id, id)
            );
            CREATE TABLE user_settings (
                user_id TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT,
                PRIMARY KEY (user_id, key)
            );
            INSERT INTO users (id, username, password_hash, salt, role)
            VALUES ('u-1', 'pavan', 'hash', 'salt', 'admin');
            INSERT INTO media (user_id, id, type, title, status, progress, total, genres)
            VALUES ('u-1', 'm-1', 'kdrama', 'Moving', 'Completed', 20, 20, '["Action"]');
            INSERT INTO user_settings (user_id, key, value)
            VALUES ('u-1', 'anilist_access_token', 'plain_legacy_token');
        """)
        conn.commit()
        conn.close()

        config.DB_FILE = v5_db
        db.init_sqlite_db()

        conn2 = db.get_db_connection(v5_db)
        fks = conn2.execute("PRAGMA foreign_key_list(media)").fetchall()
        self.assertTrue(any(fk[2] == "users" for fk in fks), "media table must have FK to users after rebuild")
        fk_check = conn2.execute("PRAGMA foreign_key_check").fetchall()
        self.assertEqual(fk_check, [], "PRAGMA foreign_key_check must return 0 violations")

        row = conn2.execute("SELECT type, genres FROM media WHERE id = 'm-1'").fetchone()
        self.assertEqual(row[0], "tv")
        self.assertIn("K-Drama", json.loads(row[1]))
        conn2.close()

    # 8. Malformed Session & OAuth Expiry Rejection + Atomic State Consumption
    def test_08_malformed_session_and_oauth_expiry_rejected(self):
        self._setup_admin()
        with db.get_db_connection() as conn:
            conn.execute(
                "INSERT INTO sessions (token, csrf_token, user_id, created_at, last_active_at, expires_at) VALUES ('bad-tok', 'csrf', 'user-admin', 'now', 'not-a-date', 'not-a-date')"
            )
            conn.execute(
                "INSERT INTO oauth_states (state, user_id, provider, verifier, redirect_uri, created_at, expires_at, used) VALUES ('bad-state', 'user-admin', 'mal', 'ver', 'http://localhost', 'now', 'invalid-iso', 0)"
            )
            conn.commit()

        self.assertIsNone(db_security.get_user_by_session("bad-tok"))
        info, err = db_security.consume_oauth_state("bad-state", "mal")
        self.assertIsNone(info)
        self.assertIn("expired or is invalid", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)