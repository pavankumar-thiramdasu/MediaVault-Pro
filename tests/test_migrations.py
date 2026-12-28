# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Schema Migrations & ON DELETE CASCADE Tests
# ==============================================================================

import os
import json
import sqlite3
from contextlib import closing
from unittest.mock import patch
import pytest

import config
import database as db


def test_v5_3_table_rebuild_foreign_key_migration(mv_env):
    v5_db = os.path.join(mv_env.temp_dir.name, "legacy_v5_3.db")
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
        assert any(
            fk[2] == "users" and str(fk[6]).upper() == "CASCADE" for fk in fks
        ), "media table must have ON DELETE CASCADE FK to users after rebuild"

        fk_check = conn2.execute("PRAGMA foreign_key_check").fetchall()
        assert fk_check == []

        row = conn2.execute("SELECT type, genres FROM media WHERE id = 'm-1'").fetchone()
        assert row[0] == "tv"
        assert "K-Drama" in json.loads(row[1])


def test_init_sqlite_db_aborts_migration_if_backup_returns_none(mv_env):
    v5_db = os.path.join(mv_env.temp_dir.name, "abort_v5_3.db")
    with closing(sqlite3.connect(v5_db)) as conn:
        conn.executescript("""
            CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT UNIQUE, password_hash TEXT);
            CREATE TABLE media (user_id TEXT, id TEXT, title TEXT, PRIMARY KEY (user_id, id));
            INSERT INTO users VALUES ('u-1', 'admin', 'hash');
            INSERT INTO media VALUES ('u-1', 'm-1', 'Inuyasha');
        """)
        conn.commit()

    config.DB_FILE = v5_db
    with patch("database.migrations.create_rolling_backup", return_value=None):
        with pytest.raises(RuntimeError) as ctx:
            db.init_sqlite_db()
        assert "backup" in str(ctx.value).lower()

    with closing(sqlite3.connect(v5_db)) as conn_check:
        fks = conn_check.execute("PRAGMA foreign_key_list(media)").fetchall()
        assert fks == [], "Migration must not proceed if pre-migration backup fails"


def test_on_delete_cascade_cleans_all_user_records(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    csrf = setup_data["csrf_token"]
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": csrf}

    r_create = mv_env.client.post(
        "/api/admin/users",
        json={"action": "create", "username": "familymember", "password": "FamilyPassword9", "role": "user"},
        headers=auth_hdrs,
    )
    assert r_create.status_code == 200

    with db.get_db_connection(mv_env.db_path) as conn:
        u_row = conn.execute("SELECT id FROM users WHERE username = 'familymember'").fetchone()
        fam_uid = u_row[0]

    db.save_item(fam_uid, {"id": "anime-1", "type": "anime", "title": "Dr. Stone", "status": "Watching", "progress": 5})
    db.update_user_settings(fam_uid, {"theme": "dark"})
    db.add_user_notification(fam_uid, "Test", "Hello")

    r_del = mv_env.client.post(
        "/api/admin/users",
        json={"action": "delete", "user_id": fam_uid},
        headers=auth_hdrs,
    )
    assert r_del.status_code == 200

    with db.get_db_connection(mv_env.db_path) as conn:
        all_tables = [
            r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]
        checked_tables = 0
        for tbl in all_tables:
            if tbl in ("security_logs", "error_logs"):
                continue
            cols = [c[1] for c in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
            if "user_id" in cols:
                checked_tables += 1
                cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl} WHERE user_id = ?", (fam_uid,)).fetchone()[0]
                assert cnt == 0, f"Orphaned rows remained in {tbl} after user deletion"
        assert checked_tables >= 5