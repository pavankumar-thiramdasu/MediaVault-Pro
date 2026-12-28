# ==============================================================================
# MediaVault Pro v6.1 — Automated Verification Suite (tests/test_mediavault.py)
# ==============================================================================
# Run with:
#   python -m pytest tests/test_mediavault.py -v
# or:
#   python -m unittest tests/test_mediavault.py -v
# ==============================================================================

import gc
import os
import sys
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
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
    database_has_encrypted_values,
)
import db
import db_security
import db_migrations
import oauth_sync
from app import create_app


class _AutoClosingSQLiteConnection(sqlite3.Connection):
    """
    Ensures `with get_db_connection() as conn:` both commits/rolls back
    AND closes the file handle immediately upon exiting the `with` block,
    preventing Windows [WinError 32] file locks and ResourceWarnings.
    """
    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            return super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            try:
                self.close()
            except Exception:
                pass


class MediaVaultV61AuditVerificationTest(unittest.TestCase):
    def setUp(self):
        # Snapshot original global config attributes so tests never leak state
        self._orig_db_file = config.DB_FILE
        self._orig_backup_dir = config.BACKUP_DIR
        self._orig_log_dir = config.LOG_DIR
        self._orig_key_file = config.KEY_STORAGE_FILE
        self._orig_master_env = os.environ.get("MEDIAVAULT_MASTER_KEY")
        self._orig_prev_env = os.environ.get("MEDIAVAULT_PREVIOUS_KEYS")
        self._orig_get_db_conn = db.get_db_connection

        def _auto_closing_get_db_connection(db_path=None, timeout=20.0):
            target = db_path or config.DB_FILE
            conn = sqlite3.connect(
                target,
                timeout=timeout,
                factory=_AutoClosingSQLiteConnection,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=15000")
            return conn

        # Patch get_db_connection across modules so all `with` blocks close handles on Windows
        db.get_db_connection = _auto_closing_get_db_connection
        db_security.get_db_connection = _auto_closing_get_db_connection
        if hasattr(db_migrations, "get_db_connection"):
            db_migrations.get_db_connection = _auto_closing_get_db_connection

        self.temp_dir = tempfile.TemporaryDirectory(
            prefix="mv_v61_isolated_",
            ignore_cleanup_errors=True,
        )
        self.db_path = os.path.join(self.temp_dir.name, "test_mediavault.db")
        self.backup_dir = os.path.join(self.temp_dir.name, "backups")
        self.log_dir = os.path.join(self.temp_dir.name, "logs")
        self.key_file = os.path.join(self.temp_dir.name, ".mediavault.key")

        os.environ.pop("MEDIAVAULT_MASTER_KEY", None)
        os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)

        config.DB_FILE = self.db_path
        config.BACKUP_DIR = self.backup_dir
        config.LOG_DIR = self.log_dir
        config.KEY_STORAGE_FILE = self.key_file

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
        # Restore environment and config globals cleanly
        if self._orig_master_env is not None:
            os.environ["MEDIAVAULT_MASTER_KEY"] = self._orig_master_env
        else:
            os.environ.pop("MEDIAVAULT_MASTER_KEY", None)

        if self._orig_prev_env is not None:
            os.environ["MEDIAVAULT_PREVIOUS_KEYS"] = self._orig_prev_env
        else:
            os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)

        db.get_db_connection = self._orig_get_db_conn
        db_security.get_db_connection = self._orig_get_db_conn
        if hasattr(db_migrations, "get_db_connection"):
            db_migrations.get_db_connection = self._orig_get_db_conn

        config.DB_FILE = self._orig_db_file
        config.BACKUP_DIR = self._orig_backup_dir
        config.LOG_DIR = self._orig_log_dir
        config.KEY_STORAGE_FILE = self._orig_key_file

        gc.collect()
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
        r_short, _ = self._setup_admin("admin", "8charpw!")
        self.assertEqual(r_short.status_code, 400)

        r_ok, data = self._setup_admin("admin", "9charpass")
        self.assertEqual(r_ok.status_code, 200)
        self.assertNotIn("token", data, "Session token must NOT be exposed in setup JSON")
        self.assertTrue(data.get("csrf_token"))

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

        with db.get_db_connection(self.db_path) as conn:
            tok_row = conn.execute("SELECT token FROM sessions LIMIT 1").fetchone()
            raw_tok = tok_row[0]

        anon_client = self.app.test_client()
        r_hdr = anon_client.get(
            "/api/items",
            headers={"X-Requested-With": "MediaVault", "X-Session-Token": raw_tok},
        )
        self.assertEqual(r_hdr.status_code, 401)

    # 2. Legacy PBKDF2 Preserved & Transparently Upgraded to Argon2id
    def test_02_legacy_pbkdf2_transparent_upgrade_without_compulsory_reset(self):
        pw_hash, salt = hash_password_legacy_pbkdf2("legacy9pw")
        with db.get_db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO users (id, username, password_hash, salt, role, is_locked, created_at) "
                "VALUES ('u-leg', 'legacyuser', ?, ?, 'user', 0, '2025-01-01T00:00:00Z')",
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

        with db.get_db_connection(self.db_path) as conn:
            row = conn.execute("SELECT password_hash, salt FROM users WHERE id = 'u-leg'").fetchone()
            self.assertTrue(row[0].startswith("$argon2id$"))
            self.assertEqual(row[1], "")

    # 3. OAuth Credential Protection (Never Return Decrypted Tokens or Client Secrets)
    def test_03_oauth_tokens_and_client_secrets_never_exposed_to_frontend(self):
        _, setup_data = self._setup_admin()
        csrf = setup_data["csrf_token"]
        auth_hdrs = {**self.hdrs, "X-CSRF-Token": csrf}

        r_set = self.client.post(
            "/api/settings",
            json={"anilist_access_token": "secret_user_oauth_token_123", "theme": "dark"},
            headers=auth_hdrs,
        )
        set_data = r_set.get_json()["settings"]
        self.assertNotIn("anilist_access_token", set_data)
        self.assertTrue(set_data.get("anilist_connected"))

        r_srv = self.client.post(
            "/api/admin/oauth-config",
            json={"anilist_client_id": "cid_123", "anilist_client_secret": "top_secret_srv_456"},
            headers=auth_hdrs,
        )
        srv_cfg = r_srv.get_json()["server_oauth_config"]
        self.assertEqual(srv_cfg.get("anilist_client_id"), "cid_123")
        self.assertTrue(srv_cfg.get("anilist_has_secret"))
        self.assertNotIn("anilist_client_secret", srv_cfg)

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

        # GET /api/oauth/start must be rejected (405 Method Not Allowed or 403 Forbidden)
        r_get = self.client.get("/api/oauth/start?provider=mal", headers=self.hdrs)
        self.assertIn(r_get.status_code, (403, 405))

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

    # 5. Encryption Key Protection, Backup/Recovery & MultiFernet Rotation (DB + .enc Backups)
    def test_05_encryption_key_safety_and_multifernet_rotation_with_backups(self):
        _, setup_data = self._setup_admin()
        csrf = setup_data["csrf_token"]
        self.client.post(
            "/api/settings",
            json={"mal_access_token": "my_secret_mal_tok"},
            headers={**self.hdrs, "X-CSRF-Token": csrf},
        )

        # Create an encrypted .db.enc backup under the original key
        enc_backup_path = db_security.create_rolling_backup(label="pre_rotate", encrypt=True)
        self.assertTrue(enc_backup_path and enc_backup_path.endswith(".db.enc"))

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

        # Rotate to a new primary key via MultiFernet (re-encrypts DB rows AND .db.enc backups)
        with open(self.key_file, "rb") as kf:
            old_key = kf.read().strip().decode("utf-8")
        new_key = Fernet.generate_key().decode("utf-8")
        os.environ["MEDIAVAULT_MASTER_KEY"] = new_key
        os.environ["MEDIAVAULT_PREVIOUS_KEYS"] = old_key

        rotated_cnt = db_security.rotate_all_encrypted_db_secrets(include_backups=True)
        self.assertGreaterEqual(rotated_cnt, 2)

        # Remove old key from MEDIAVAULT_PREVIOUS_KEYS -> both DB and old .db.enc backup must work with new_key alone!
        os.environ.pop("MEDIAVAULT_PREVIOUS_KEYS", None)
        self.assertEqual(
            db_security.get_user_settings("user-admin", include_secrets=True)["mal_access_token"],
            "my_secret_mal_tok",
        )
        ok_backup, msg_backup = db_security.verify_sqlite_file(enc_backup_path)
        self.assertTrue(ok_backup, f"Re-encrypted backup failed verification under new key: {msg_backup}")

    # 6. Backup Cleanup on Failure & Encrypted Download Default
    def test_06_backup_creation_verification_and_encrypted_download_default(self):
        _, setup_data = self._setup_admin()
        bpath = db_security.create_rolling_backup(label="test", encrypt=True)
        self.assertTrue(bpath and bpath.endswith(".db.enc"))
        ok, msg = db_security.verify_sqlite_file(bpath)
        self.assertTrue(ok)
        self.assertEqual(msg, "ok")

        fname = os.path.basename(bpath)
        r_dl = self.client.get(f"/api/admin/download-backup?file={fname}", headers=self.hdrs)
        self.assertEqual(r_dl.status_code, 200)
        self.assertIn(fname, r_dl.headers.get("Content-Disposition", ""))

        r_unconfirmed = self.client.get(
            f"/api/admin/download-backup?file={fname}&decrypt=true",
            headers=self.hdrs,
        )
        self.assertEqual(r_unconfirmed.status_code, 400)

        r_plain = self.client.get(
            f"/api/admin/download-backup?file={fname}&decrypt=true&confirm_plaintext=true",
            headers=self.hdrs,
        )
        self.assertEqual(r_plain.status_code, 200)
        self.assertTrue(r_plain.data.startswith(b"SQLite format 3"))

    # 7. v5.3 Table-Rebuild Foreign-Key Migration & PRAGMA foreign_key_check
    def test_07_v5_3_table_rebuild_foreign_key_migration(self):
        v5_db = os.path.join(self.temp_dir.name, "legacy_v5_3.db")
        with closing(sqlite3.connect(v5_db)) as conn:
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

        config.DB_FILE = v5_db
        db.init_sqlite_db()

        with db.get_db_connection(v5_db) as conn2:
            fks = conn2.execute("PRAGMA foreign_key_list(media)").fetchall()
            self.assertTrue(
                any(fk[2] == "users" and str(fk[6]).upper() == "CASCADE" for fk in fks),
                "media table must have ON DELETE CASCADE FK to users after rebuild",
            )
            fk_check = conn2.execute("PRAGMA foreign_key_check").fetchall()
            self.assertEqual(fk_check, [], "PRAGMA foreign_key_check must return 0 violations")

            row = conn2.execute("SELECT type, genres FROM media WHERE id = 'm-1'").fetchone()
            self.assertEqual(row[0], "tv")
            self.assertIn("K-Drama", json.loads(row[1]))

    # 8. Malformed Session & OAuth Expiry Rejection + Atomic State Consumption
    def test_08_malformed_session_and_oauth_expiry_rejected(self):
        self._setup_admin()
        with db.get_db_connection(self.db_path) as conn:
            conn.execute(
                "INSERT INTO sessions (token, csrf_token, user_id, created_at, last_active_at, expires_at) "
                "VALUES ('bad-tok', 'csrf', 'user-admin', 'now', 'not-a-date', 'not-a-date')"
            )
            conn.execute(
                "INSERT INTO oauth_states (state, user_id, provider, verifier, redirect_uri, created_at, expires_at, used) "
                "VALUES ('bad-state', 'user-admin', 'mal', 'ver', 'http://localhost', 'now', 'invalid-iso', 0)"
            )
            conn.commit()

        self.assertIsNone(db_security.get_user_by_session("bad-tok"))
        info, err = db_security.consume_oauth_state("bad-state", "mal")
        self.assertIsNone(info)
        self.assertIn("expired or is invalid", err)

    # 9. Fail-Closed database_has_encrypted_values() on Corrupted / Unreadable DB
    def test_09_database_has_encrypted_values_fails_closed_on_corrupted_db(self):
        corrupt_db = os.path.join(self.temp_dir.name, "corrupt.db")
        with open(corrupt_db, "wb") as f:
            f.write(b"NOT_A_VALID_SQLITE_HEADER_BYTES_1234567890")

        with self.assertRaises(EncryptionKeyError):
            database_has_encrypted_values(db_path=corrupt_db)

    # 10. Pre-Migration Backup Verification & Immediate Abort on Backup Failure
    def test_10_init_sqlite_db_aborts_migration_if_backup_returns_none(self):
        v5_db = os.path.join(self.temp_dir.name, "abort_v5_3.db")
        with closing(sqlite3.connect(v5_db)) as conn:
            conn.executescript("""
                CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT);
                CREATE TABLE media (user_id TEXT, id TEXT, title TEXT, PRIMARY KEY (user_id, id));
                INSERT INTO users VALUES ('u-1', 'admin', 'hash');
                INSERT INTO media VALUES ('u-1', 'm-1', 'Inuyasha');
            """)
            conn.commit()

        config.DB_FILE = v5_db
        with patch("db_migrations.create_rolling_backup", return_value=None):
            with self.assertRaises(RuntimeError) as ctx:
                db.init_sqlite_db()
            self.assertIn("backup", str(ctx.exception).lower())

        # Verify table was NOT rebuilt when backup failed
        with closing(sqlite3.connect(v5_db)) as conn_check:
            fks = conn_check.execute("PRAGMA foreign_key_list(media)").fetchall()
            self.assertEqual(fks, [], "Migration must not proceed if pre-migration backup fails")

    # 11. ON DELETE CASCADE Verification Across All User-Owned Tables
    def test_11_on_delete_cascade_cleans_all_user_records(self):
        _, setup_data = self._setup_admin("admin", "AdminPassword9")
        csrf = setup_data["csrf_token"]
        auth_hdrs = {**self.hdrs, "X-CSRF-Token": csrf}

        # Create a second user via Admin API
        r_create = self.client.post(
            "/api/admin/users",
            json={"action": "create", "username": "familymember", "password": "FamilyPassword9", "role": "user"},
            headers=auth_hdrs,
        )
        self.assertEqual(r_create.status_code, 200)

        with db.get_db_connection(self.db_path) as conn:
            u_row = conn.execute("SELECT id FROM users WHERE username = 'familymember'").fetchone()
            fam_uid = u_row[0]

        # Populate child tables for familymember
        db.save_item(fam_uid, {"id": "anime-1", "type": "anime", "title": "Dr. Stone", "status": "Watching", "progress": 5})
        db_security.update_user_settings(fam_uid, {"theme": "dark"})
        db.add_user_notification(fam_uid, "Test", "Hello")

        # Delete familymember via Admin API
        r_del = self.client.post(
            "/api/admin/users",
            json={"action": "delete", "user_id": fam_uid},
            headers=auth_hdrs,
        )
        self.assertEqual(r_del.status_code, 200)

        # Dynamically verify ON DELETE CASCADE across every table with a user_id column
        with db.get_db_connection(self.db_path) as conn:
            all_tables = [
                r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                ).fetchall()
            ]
            checked_tables = 0
            for tbl in all_tables:
                if tbl in ("security_logs", "error_logs"):
                    # Audit/error logs intentionally retain historical entries
                    continue
                cols = [c[1] for c in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
                if "user_id" in cols:
                    checked_tables += 1
                    cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE user_id = ?", (fam_uid,)).fetchone()[0]
                    self.assertEqual(cnt, 0, f"Orphaned rows remained in {tbl} after user deletion")
            self.assertGreaterEqual(checked_tables, 5)

    # 12. Multi-User Private vs. Shared Vault Isolation
    def test_12_multi_user_private_and_shared_vault_isolation(self):
        _, setup_data = self._setup_admin("alice", "AlicePassword9")
        alice_csrf = setup_data["csrf_token"]
        alice_uid = setup_data["user"]["id"]
        alice_hdrs = {**self.hdrs, "X-CSRF-Token": alice_csrf}

        # Alice adds 1 private item and 1 shared item, and enables list sharing
        self.client.post(
            "/api/items",
            json=[
                {"id": "priv-1", "type": "anime", "title": "Private Anime", "status": "Watching", "is_shared": False},
                {"id": "shar-1", "type": "anime", "title": "Shared Anime", "status": "Completed", "is_shared": True},
            ],
            headers=alice_hdrs,
        )
        self.client.post("/api/users/preferences", json={"share_list": True}, headers=alice_hdrs)

        # Alice creates Bob
        self.client.post(
            "/api/admin/users",
            json={"action": "create", "username": "bob", "password": "BobPassword99", "role": "user"},
            headers=alice_hdrs,
        )

        # Bob signs in on a separate client session
        bob_client = self.app.test_client()
        r_bob = bob_client.post(
            "/api/auth/login",
            json={"username": "bob", "password": "BobPassword99"},
            headers=self.hdrs,
        )
        self.assertEqual(r_bob.status_code, 200)
        bob_csrf = r_bob.get_json()["csrf_token"]
        bob_hdrs = {**self.hdrs, "X-CSRF-Token": bob_csrf}

        # Bob fetches Alice's vault -> must ONLY see 'shar-1', never 'priv-1'
        r_alice_shared = bob_client.get(f"/api/items?owner_id={alice_uid}", headers=self.hdrs)
        self.assertEqual(r_alice_shared.status_code, 200)
        shared_items = r_alice_shared.get_json()
        self.assertEqual(len(shared_items), 1)
        self.assertEqual(shared_items[0]["id"], "shar-1")

        # If Alice turns off share_list, Bob is denied access (403) to Alice's vault
        self.client.post("/api/users/preferences", json={"share_list": False}, headers=alice_hdrs)
        r_alice_closed = bob_client.get(f"/api/items?owner_id={alice_uid}", headers=self.hdrs)
        self.assertEqual(r_alice_closed.status_code, 403)
        self.assertIn("not shared", r_alice_closed.get_json().get("error", "").lower())

        # Bob attempting to delete Alice's item only affects Bob's own namespace, leaving Alice's item intact
        bob_client.delete("/api/items/priv-1?permanent=true", headers=bob_hdrs)
        r_alice_own = self.client.get("/api/items", headers=self.hdrs).get_json()
        self.assertEqual(len(r_alice_own), 2)

    # 13. Strict OAuth Callback Session Check & Base URL Validation
    def test_13_strict_oauth_callback_session_enforcement_and_base_url_validation(self):
        _, setup_data = self._setup_admin("admin", "AdminPassword9")
        admin_uid = setup_data["user"]["id"]

        # Invalid base_url or empty user_id rejected by build_oauth_authorize_url
        url_no_uid, err_no_uid = oauth_sync.build_oauth_authorize_url("", "mal", "http://localhost:8080")
        self.assertIsNone(url_no_uid)
        self.assertIn("Authentication required", err_no_uid)

        url_bad_base, err_bad_base = oauth_sync.build_oauth_authorize_url(admin_uid, "mal", "javascript:alert(1)")
        self.assertIsNone(url_bad_base)
        self.assertIn("Invalid server base URL", err_bad_base)

        # Create a valid OAuth state for admin_uid, then test unauthenticated callback (current_user_id=None)
        state1, _ = db_security.create_oauth_state(admin_uid, "mal", "http://localhost:8080/index.html")
        ok1, _, msg1 = oauth_sync.handle_oauth_callback(
            code="test_code_123",
            state=state1,
            provider_hint="mal",
            current_user_id=None,
        )
        self.assertFalse(ok1, "Unauthenticated OAuth callback (current_user_id=None) must be rejected")
        self.assertIn("session mismatch or expired", msg1.lower())

        # State token must already be consumed (single-use) so replay fails even with valid user
        ok1_replay, _, _ = oauth_sync.handle_oauth_callback(
            code="test_code_123",
            state=state1,
            provider_hint="mal",
            current_user_id=admin_uid,
        )
        self.assertFalse(ok1_replay, "Consumed OAuth state must not be reusable")

        # Create another state for admin_uid, test mismatched authenticated user ('user-other')
        state2, _ = db_security.create_oauth_state(admin_uid, "mal", "http://localhost:8080/index.html")
        ok2, _, msg2 = oauth_sync.handle_oauth_callback(
            code="test_code_456",
            state=state2,
            provider_hint="mal",
            current_user_id="user-other",
        )
        self.assertFalse(ok2, "Cross-user OAuth callback must be rejected")
        self.assertIn("session mismatch", msg2.lower())

    # 14. Untrusted X-Forwarded-Proto & Spoofed Forwarded Host Protection
    def test_14_untrusted_proxy_headers_and_host_validation(self):
        _, setup_data = self._setup_admin("admin", "AdminPassword9")
        csrf = setup_data["csrf_token"]

        # When TRUSTED_PROXY_COUNT=0 (default), spoofed X-Forwarded-Host and X-Forwarded-Proto must not hijack OAuth redirect_uri
        r_oauth = self.client.post(
            "/api/oauth/start",
            json={"provider": "mal"},
            headers={
                **self.hdrs,
                "X-CSRF-Token": csrf,
                "X-Forwarded-Host": "evil-attacker.example.com",
                "X-Forwarded-Proto": "https",
            },
        )
        self.assertEqual(r_oauth.status_code, 200)
        auth_url = r_oauth.get_json().get("auth_url", "")
        self.assertNotIn("evil-attacker.example.com", auth_url)
        self.assertIn("redirect_uri=http%3A%2F%2Flocalhost", auth_url)


if __name__ == "__main__":
    unittest.main(verbosity=2)