# # ==============================================================================
# # MediaVault Pro v6.0 — SQLite WAL Repository, Migrations, Indexes & Vault CRUD
# # ==============================================================================
# # [DEV NOTE - Architecture]:
# # This module manages schema initialization, non-destructive migrations, B-tree
# # indexes, media CRUD, provenance tracking, undo snapshots, import conflict
# # resolution, library consistency checks, and the local catalog cache.
# # Authentication, Argon2id hashing, cookie sessions, CSRF, persistent OAuth state,
# # and encrypted backups are handled in db_security.py and re-exported here so
# # all existing imports continue working without breaking changes.
# # ==============================================================================

# import os
# import re
# import json
# import time
# import sqlite3
# import secrets
# from datetime import datetime, timezone

# import config
# from config import (
#     DB_FILE,
#     BACKUP_DIR,
#     LOG_DIR,
#     ENC_PREFIX,
#     encrypt_secret,
#     decrypt_secret,
# )
# from db_security import (
#     ERROR_LOG_FILE,
#     DB_LOCK,
#     SESSION_CACHE,
#     DEFAULT_MAL_CLIENT_ID,
#     DEFAULT_SERVER_OAUTH,
#     _is_sensitive_key,
#     get_db_connection,
#     hash_password,
#     redact_secrets,
#     log_error,
#     get_error_logs,
#     clear_error_logs,
#     log_security_event,
#     get_security_logs,
#     verify_sqlite_file,
#     create_rolling_backup,
#     list_verified_backups,
#     get_backup_bytes_for_download,
#     restore_backup_file,
#     is_first_run_setup_required,
#     create_first_admin_user,
#     authenticate_user,
#     get_user_by_session,
#     verify_csrf_token,
#     revoke_session,
#     revoke_all_user_sessions,
#     invalidate_session_cache,
#     create_oauth_state,
#     consume_oauth_state,
#     get_server_oauth_config,
#     update_server_oauth_config,
#     get_user_settings,
#     update_user_settings,
#     delete_user_setting,
#     list_all_users_for_admin,
#     list_shared_users,
# )


# # ==============================================================================
# # DATABASE INITIALIZATION, SAFE MIGRATIONS & B-TREE INDEXES
# # ==============================================================================
# def init_sqlite_db():
#     """
#     Initializes SQLite tables, takes a pre-migration backup if upgrading an
#     existing database, adds foreign keys and indexes, encrypts plaintext OAuth
#     tokens at rest, and migrates any legacy 'kdrama' category items into 'tv'
#     (preserving 'K-Drama' in genres). Never creates a default 'admin123' user.
#     """
#     with DB_LOCK:
#         db_existed = os.path.isfile(config.DB_FILE) and os.path.getsize(config.DB_FILE) > 0
#         conn = get_db_connection()
#         cur = conn.cursor()

#         # Detect whether this database has already been migrated to v6.0
#         cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'")
#         has_v6_migration = bool(cur.fetchone())
#         conn.close()

#         if db_existed and not has_v6_migration:
#             create_rolling_backup(max_backups=10, label="pre_v6_upgrade", encrypt=True)

#         conn = get_db_connection()
#         cur = conn.cursor()

#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS schema_migrations (
#                 version TEXT PRIMARY KEY,
#                 applied_at TEXT NOT NULL
#             )
#         """)

#         # 1. Users Table (No predictable default admin123 account created)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS users (
#                 id TEXT PRIMARY KEY,
#                 username TEXT UNIQUE NOT NULL,
#                 password_hash TEXT NOT NULL,
#                 salt TEXT DEFAULT '',
#                 role TEXT DEFAULT 'user',
#                 is_locked INTEGER DEFAULT 0,
#                 failed_attempts INTEGER DEFAULT 0,
#                 locked_until TEXT DEFAULT '',
#                 share_list INTEGER DEFAULT 0,
#                 created_at TEXT
#             )
#         """)
#         cur.execute("PRAGMA table_info(users)")
#         user_cols = [r[1] for r in cur.fetchall()]
#         if "locked_until" not in user_cols:
#             cur.execute("ALTER TABLE users ADD COLUMN locked_until TEXT DEFAULT ''")

#         # 2. Authoritative Sessions Table (With CSRF Token, Idle & Absolute Timeouts)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS sessions (
#                 token TEXT PRIMARY KEY,
#                 csrf_token TEXT DEFAULT '',
#                 user_id TEXT NOT NULL,
#                 created_at TEXT DEFAULT '',
#                 last_active_at TEXT DEFAULT '',
#                 expires_at TEXT NOT NULL,
#                 ip_addr TEXT DEFAULT '',
#                 user_agent TEXT DEFAULT '',
#                 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
#             )
#         """)
#         cur.execute("PRAGMA table_info(sessions)")
#         sess_cols = [r[1] for r in cur.fetchall()]
#         for scol, stype in [
#             ("csrf_token", "TEXT DEFAULT ''"),
#             ("created_at", "TEXT DEFAULT ''"),
#             ("last_active_at", "TEXT DEFAULT ''"),
#             ("ip_addr", "TEXT DEFAULT ''"),
#             ("user_agent", "TEXT DEFAULT ''"),
#         ]:
#             if scol not in sess_cols:
#                 cur.execute(f"ALTER TABLE sessions ADD COLUMN {scol} {stype}")

#         # 3. Account & IP Login Throttling Table (Prevents Brute-Force without DoS)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS login_throttles (
#                 throttle_key TEXT PRIMARY KEY,
#                 attempts INTEGER DEFAULT 0,
#                 locked_until_ts REAL DEFAULT 0,
#                 updated_at TEXT
#             )
#         """)

#         # 4. Persistent Single-Use OAuth State Table (Replaces In-Memory Dict)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS oauth_states (
#                 state TEXT PRIMARY KEY,
#                 user_id TEXT NOT NULL,
#                 provider TEXT NOT NULL,
#                 verifier TEXT NOT NULL,
#                 redirect_uri TEXT NOT NULL,
#                 created_at TEXT NOT NULL,
#                 expires_at TEXT NOT NULL,
#                 used INTEGER DEFAULT 0,
#                 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
#             )
#         """)

#         # 5. Per-User Settings Table (OAuth Tokens Encrypted at Rest)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS user_settings (
#                 user_id TEXT NOT NULL,
#                 key TEXT NOT NULL,
#                 value TEXT,
#                 PRIMARY KEY (user_id, key),
#                 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
#             )
#         """)

#         # 6. Server-Wide OAuth App Config Table (Client Secrets Encrypted at Rest)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS server_oauth_config (
#                 key TEXT PRIMARY KEY,
#                 value TEXT
#             )
#         """)
#         for k, v in DEFAULT_SERVER_OAUTH.items():
#             stored_v = encrypt_secret(v) if (_is_sensitive_key(k) and v) else v
#             cur.execute(
#                 "INSERT OR IGNORE INTO server_oauth_config (key, value) VALUES (?, ?)",
#                 (k, stored_v),
#             )

#         # 7. Media Table & Non-Destructive Schema Migrations
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS media (
#                 user_id TEXT NOT NULL,
#                 id TEXT NOT NULL,
#                 type TEXT,
#                 anilistId INTEGER,
#                 malId INTEGER,
#                 simklId INTEGER,
#                 traktId INTEGER,
#                 tmdbId INTEGER,
#                 imdbId TEXT,
#                 title TEXT,
#                 altTitles TEXT,
#                 thumbnail TEXT,
#                 status TEXT,
#                 progress INTEGER DEFAULT 0,
#                 total INTEGER DEFAULT 0,
#                 progress_unit TEXT DEFAULT '',
#                 score INTEGER DEFAULT 0,
#                 notes TEXT DEFAULT '',
#                 genres TEXT,
#                 custom_tags TEXT,
#                 links TEXT,
#                 description TEXT,
#                 is_shared INTEGER DEFAULT 0,
#                 release_status TEXT DEFAULT '',
#                 next_airing_ep INTEGER DEFAULT 0,
#                 next_airing_at INTEGER DEFAULT 0,
#                 airing_day TEXT DEFAULT '',
#                 release_season TEXT DEFAULT '',
#                 season_year INTEGER DEFAULT 0,
#                 sequel_alert TEXT DEFAULT '',
#                 rewatch_count INTEGER DEFAULT 0,
#                 started_at TEXT DEFAULT '',
#                 completed_at TEXT DEFAULT '',
#                 last_consumed_at TEXT DEFAULT '',
#                 drop_reason TEXT DEFAULT '',
#                 adaptation_note TEXT DEFAULT '',
#                 source_credit TEXT DEFAULT '',
#                 sync_locked INTEGER DEFAULT 0,
#                 local_only INTEGER DEFAULT 0,
#                 is_archived INTEGER DEFAULT 0,
#                 is_trashed INTEGER DEFAULT 0,
#                 provenance_json TEXT DEFAULT '{}',
#                 updated_at TEXT DEFAULT '',
#                 PRIMARY KEY (user_id, id),
#                 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
#             )
#         """)

#         cur.execute("PRAGMA table_info(media)")
#         existing_cols = [r[1] for r in cur.fetchall()]
#         new_columns = [
#             ("is_shared", "INTEGER DEFAULT 0"),
#             ("simklId", "INTEGER"),
#             ("traktId", "INTEGER"),
#             ("tmdbId", "INTEGER"),
#             ("imdbId", "TEXT"),
#             ("progress_unit", "TEXT DEFAULT ''"),
#             ("score", "INTEGER DEFAULT 0"),
#             ("notes", "TEXT DEFAULT ''"),
#             ("custom_tags", "TEXT DEFAULT '[]'"),
#             ("release_status", "TEXT DEFAULT ''"),
#             ("next_airing_ep", "INTEGER DEFAULT 0"),
#             ("next_airing_at", "INTEGER DEFAULT 0"),
#             ("airing_day", "TEXT DEFAULT ''"),
#             ("release_season", "TEXT DEFAULT ''"),
#             ("season_year", "INTEGER DEFAULT 0"),
#             ("sequel_alert", "TEXT DEFAULT ''"),
#             ("rewatch_count", "INTEGER DEFAULT 0"),
#             ("started_at", "TEXT DEFAULT ''"),
#             ("completed_at", "TEXT DEFAULT ''"),
#             ("last_consumed_at", "TEXT DEFAULT ''"),
#             ("drop_reason", "TEXT DEFAULT ''"),
#             ("adaptation_note", "TEXT DEFAULT ''"),
#             ("source_credit", "TEXT DEFAULT ''"),
#             ("sync_locked", "INTEGER DEFAULT 0"),
#             ("local_only", "INTEGER DEFAULT 0"),
#             ("is_archived", "INTEGER DEFAULT 0"),
#             ("is_trashed", "INTEGER DEFAULT 0"),
#             ("provenance_json", "TEXT DEFAULT '{}'"),
#             ("updated_at", "TEXT DEFAULT ''"),
#         ]
#         for col_name, col_type in new_columns:
#             if col_name not in existing_cols:
#                 cur.execute(f"ALTER TABLE media ADD COLUMN {col_name} {col_type}")

#         # 8. Centralized Local Metadata Catalog Table
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS catalog_cache (
#                 catalog_key TEXT PRIMARY KEY,
#                 type TEXT,
#                 anilistId INTEGER,
#                 malId INTEGER,
#                 simklId INTEGER,
#                 traktId INTEGER,
#                 tmdbId INTEGER,
#                 imdbId TEXT,
#                 title TEXT,
#                 altTitles TEXT,
#                 thumbnail TEXT,
#                 total INTEGER DEFAULT 0,
#                 genres TEXT,
#                 description TEXT,
#                 release_status TEXT DEFAULT '',
#                 next_airing_ep INTEGER DEFAULT 0,
#                 next_airing_at INTEGER DEFAULT 0,
#                 airing_day TEXT DEFAULT '',
#                 release_season TEXT DEFAULT '',
#                 season_year INTEGER DEFAULT 0,
#                 mean_score INTEGER DEFAULT 0,
#                 relations_json TEXT DEFAULT '[]',
#                 cached_at TEXT
#             )
#         """)
#         cur.execute("PRAGMA table_info(catalog_cache)")
#         cat_cols = [r[1] for r in cur.fetchall()]
#         if "release_season" not in cat_cols:
#             cur.execute("ALTER TABLE catalog_cache ADD COLUMN release_season TEXT DEFAULT ''")

#         # 9. Security, Error, Notification, Reminder, Activity & Undo Tables
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS security_logs (
#                 id INTEGER PRIMARY KEY AUTOINCREMENT,
#                 timestamp TEXT NOT NULL,
#                 user_id TEXT,
#                 username TEXT,
#                 action TEXT NOT NULL,
#                 ip_addr TEXT,
#                 details TEXT
#             )
#         """)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS error_logs (
#                 id INTEGER PRIMARY KEY AUTOINCREMENT,
#                 timestamp TEXT NOT NULL,
#                 user_id TEXT,
#                 source TEXT NOT NULL,
#                 message TEXT NOT NULL,
#                 details TEXT
#             )
#         """)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS user_notifications (
#                 id TEXT PRIMARY KEY,
#                 user_id TEXT NOT NULL,
#                 badge TEXT DEFAULT 'SYNC',
#                 title TEXT NOT NULL,
#                 message TEXT NOT NULL,
#                 thumbnail TEXT DEFAULT '',
#                 created_at TEXT NOT NULL,
#                 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
#             )
#         """)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS dismissed_reminders (
#                 user_id TEXT NOT NULL,
#                 reminder_key TEXT NOT NULL,
#                 action TEXT DEFAULT 'checked',
#                 updated_at TEXT NOT NULL,
#                 PRIMARY KEY (user_id, reminder_key),
#                 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
#             )
#         """)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS activity_history (
#                 id INTEGER PRIMARY KEY AUTOINCREMENT,
#                 user_id TEXT NOT NULL,
#                 timestamp TEXT NOT NULL,
#                 action TEXT NOT NULL,
#                 item_id TEXT DEFAULT '',
#                 item_title TEXT DEFAULT '',
#                 details TEXT DEFAULT '',
#                 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
#             )
#         """)
#         cur.execute("""
#             CREATE TABLE IF NOT EXISTS undo_snapshots (
#                 id TEXT PRIMARY KEY,
#                 user_id TEXT NOT NULL,
#                 label TEXT NOT NULL,
#                 snapshot_json TEXT NOT NULL,
#                 created_at TEXT NOT NULL,
#                 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
#             )
#         """)

#         # 10. Create B-Tree Performance Indexes
#         indexes = [
#             "CREATE INDEX IF NOT EXISTS idx_media_user_type_status ON media (user_id, type, is_trashed, is_archived, status)",
#             "CREATE INDEX IF NOT EXISTS idx_media_user_shared ON media (user_id, is_shared, is_trashed)",
#             "CREATE INDEX IF NOT EXISTS idx_media_anilist ON media (user_id, anilistId)",
#             "CREATE INDEX IF NOT EXISTS idx_media_mal ON media (user_id, malId)",
#             "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id)",
#             "CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions (expires_at)",
#             "CREATE INDEX IF NOT EXISTS idx_notif_user_created ON user_notifications (user_id, created_at DESC)",
#             "CREATE INDEX IF NOT EXISTS idx_history_user_id ON activity_history (user_id, id DESC)",
#             "CREATE INDEX IF NOT EXISTS idx_undo_user_created ON undo_snapshots (user_id, created_at DESC)",
#             "CREATE INDEX IF NOT EXISTS idx_catalog_type_score ON catalog_cache (type, next_airing_at DESC, mean_score DESC)",
#             "CREATE INDEX IF NOT EXISTS idx_oauth_states_expires ON oauth_states (expires_at)",
#         ]
#         for idx_sql in indexes:
#             cur.execute(idx_sql)

#         # 11. Migrate existing plaintext OAuth tokens & client secrets to Fernet encryption at rest
#         cur.execute("SELECT user_id, key, value FROM user_settings")
#         for uid, k, v in cur.fetchall():
#             if v and _is_sensitive_key(k) and not str(v).startswith(ENC_PREFIX):
#                 cur.execute(
#                     "UPDATE user_settings SET value = ? WHERE user_id = ? AND key = ?",
#                     (encrypt_secret(v), uid, k),
#                 )

#         cur.execute("SELECT key, value FROM server_oauth_config")
#         for k, v in cur.fetchall():
#             if v and _is_sensitive_key(k) and not str(v).startswith(ENC_PREFIX):
#                 cur.execute(
#                     "UPDATE server_oauth_config SET value = ? WHERE key = ?",
#                     (encrypt_secret(v), k),
#                 )

#         # 12. Migrate any legacy 'kdrama' items into 'tv' while preserving 'K-Drama' in genres
#         cur.execute("SELECT user_id, id, genres FROM media WHERE type = 'kdrama'")
#         for uid, iid, g_raw in cur.fetchall():
#             g_list = _parse_json_list(g_raw)
#             if "K-Drama" not in g_list:
#                 g_list.insert(0, "K-Drama")
#             cur.execute(
#                 "UPDATE media SET type = 'tv', genres = ? WHERE user_id = ? AND id = ?",
#                 (json.dumps(g_list), uid, iid),
#             )

#         cur.execute("SELECT catalog_key, genres FROM catalog_cache WHERE type = 'kdrama'")
#         for ckey, g_raw in cur.fetchall():
#             g_list = _parse_json_list(g_raw)
#             if "K-Drama" not in g_list:
#                 g_list.insert(0, "K-Drama")
#             cur.execute(
#                 "UPDATE catalog_cache SET type = 'tv', genres = ? WHERE catalog_key = ?",
#                 (json.dumps(g_list), ckey),
#             )

#         cur.execute(
#             "INSERT OR REPLACE INTO schema_migrations (version, applied_at) VALUES ('6.0', ?)",
#             (datetime.now(timezone.utc).isoformat(),),
#         )
#         conn.commit()
#         conn.close()

# ==============================================================================
# MediaVault Pro v6.0 — SQLite WAL Repository, Migrations, Indexes & Vault CRUD
# ==============================================================================
# [DEV NOTE - Architecture]:
# This module manages schema initialization, non-destructive migrations,
# foreign-key table rebuilds for pre-v6.0 databases, B-tree indexes, media CRUD,
# provenance tracking, undo snapshots, import conflict resolution, library
# consistency checks, and the local catalog cache.
# Authentication, Argon2id hashing, cookie sessions, CSRF, persistent OAuth state,
# and encrypted backups are handled in db_security.py and re-exported here so
# all existing imports continue working without breaking changes.
# ==============================================================================

import os
import re
import json
import time
import sqlite3
import secrets
from datetime import datetime, timezone

import config
from config import (
    DB_FILE,
    BACKUP_DIR,
    LOG_DIR,
    ENC_PREFIX,
    encrypt_secret,
    decrypt_secret,
)
from db_security import (
    ERROR_LOG_FILE,
    DB_LOCK,
    SESSION_CACHE,
    DEFAULT_MAL_CLIENT_ID,
    DEFAULT_SERVER_OAUTH,
    _is_sensitive_key,
    get_db_connection,
    hash_password,
    redact_secrets,
    log_error,
    get_error_logs,
    clear_error_logs,
    log_security_event,
    get_security_logs,
    verify_sqlite_file,
    create_rolling_backup,
    list_verified_backups,
    get_backup_bytes_for_download,
    restore_backup_file,
    is_first_run_setup_required,
    create_first_admin_user,
    authenticate_user,
    get_user_by_session,
    verify_csrf_token,
    revoke_session,
    revoke_all_user_sessions,
    invalidate_session_cache,
    create_oauth_state,
    consume_oauth_state,
    get_server_oauth_config,
    get_server_oauth_config_public,
    update_server_oauth_config,
    get_user_settings,
    get_user_settings_public,
    update_user_settings,
    delete_user_setting,
    rotate_all_encrypted_db_secrets,
    list_all_users_for_admin,
    list_shared_users,
)


# ==============================================================================
# SAFE TABLE-REBUILD DEFINITIONS FOR PRE-v6.0 FOREIGN KEY MIGRATION
# ==============================================================================
_V6_USER_FK_TABLE_SCHEMAS = {
    "sessions": """
        CREATE TABLE sessions__v6_new (
            token TEXT PRIMARY KEY,
            csrf_token TEXT DEFAULT '',
            user_id TEXT NOT NULL,
            created_at TEXT DEFAULT '',
            last_active_at TEXT DEFAULT '',
            expires_at TEXT NOT NULL,
            ip_addr TEXT DEFAULT '',
            user_agent TEXT DEFAULT '',
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "oauth_states": """
        CREATE TABLE oauth_states__v6_new (
            state TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            verifier TEXT NOT NULL,
            redirect_uri TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used INTEGER DEFAULT 0,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "user_settings": """
        CREATE TABLE user_settings__v6_new (
            user_id TEXT NOT NULL,
            key TEXT NOT NULL,
            value TEXT,
            PRIMARY KEY (user_id, key),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "media": """
        CREATE TABLE media__v6_new (
            user_id TEXT NOT NULL,
            id TEXT NOT NULL,
            type TEXT,
            anilistId INTEGER,
            malId INTEGER,
            simklId INTEGER,
            traktId INTEGER,
            tmdbId INTEGER,
            imdbId TEXT,
            title TEXT,
            altTitles TEXT,
            thumbnail TEXT,
            status TEXT,
            progress INTEGER DEFAULT 0,
            total INTEGER DEFAULT 0,
            progress_unit TEXT DEFAULT '',
            score INTEGER DEFAULT 0,
            notes TEXT DEFAULT '',
            genres TEXT,
            custom_tags TEXT,
            links TEXT,
            description TEXT,
            is_shared INTEGER DEFAULT 0,
            release_status TEXT DEFAULT '',
            next_airing_ep INTEGER DEFAULT 0,
            next_airing_at INTEGER DEFAULT 0,
            airing_day TEXT DEFAULT '',
            release_season TEXT DEFAULT '',
            season_year INTEGER DEFAULT 0,
            sequel_alert TEXT DEFAULT '',
            rewatch_count INTEGER DEFAULT 0,
            started_at TEXT DEFAULT '',
            completed_at TEXT DEFAULT '',
            last_consumed_at TEXT DEFAULT '',
            drop_reason TEXT DEFAULT '',
            adaptation_note TEXT DEFAULT '',
            source_credit TEXT DEFAULT '',
            sync_locked INTEGER DEFAULT 0,
            local_only INTEGER DEFAULT 0,
            is_archived INTEGER DEFAULT 0,
            is_trashed INTEGER DEFAULT 0,
            provenance_json TEXT DEFAULT '{}',
            updated_at TEXT DEFAULT '',
            PRIMARY KEY (user_id, id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "user_notifications": """
        CREATE TABLE user_notifications__v6_new (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            badge TEXT DEFAULT 'SYNC',
            title TEXT NOT NULL,
            message TEXT NOT NULL,
            thumbnail TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "dismissed_reminders": """
        CREATE TABLE dismissed_reminders__v6_new (
            user_id TEXT NOT NULL,
            reminder_key TEXT NOT NULL,
            action TEXT DEFAULT 'checked',
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, reminder_key),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "activity_history": """
        CREATE TABLE activity_history__v6_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            action TEXT NOT NULL,
            item_id TEXT DEFAULT '',
            item_title TEXT DEFAULT '',
            details TEXT DEFAULT '',
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "undo_snapshots": """
        CREATE TABLE undo_snapshots__v6_new (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            label TEXT NOT NULL,
            snapshot_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
}


def _rebuild_v5_tables_without_foreign_keys(conn: sqlite3.Connection) -> list:
    cur = conn.cursor()
    rebuilt_tables = []

    for tbl_name in _V6_USER_FK_TABLE_SCHEMAS:
        cur.execute(f"PRAGMA foreign_key_list({tbl_name})")
        fks = cur.fetchall()
        has_users_fk = any(
            str(fk[2]).lower() == "users" and str(fk[3]).lower() == "user_id"
            for fk in fks
        )
        if has_users_fk:
            continue

        cur.execute(f"""
            SELECT DISTINCT user_id FROM {tbl_name}
            WHERE user_id IS NOT NULL AND user_id != ''
              AND user_id NOT IN (SELECT id FROM users)
        """)
        missing_uids = [r[0] for r in cur.fetchall()]
        for m_uid in missing_uids:
            placeholder_pw, placeholder_salt = hash_password(secrets.token_urlsafe(24))
            cur.execute("""
                INSERT OR IGNORE INTO users (id, username, password_hash, salt, role, is_locked, failed_attempts, locked_until, share_list, created_at)
                VALUES (?, ?, ?, ?, 'user', 1, 0, '', 0, ?)
            """, (m_uid, f"recovered_{m_uid}", placeholder_pw, placeholder_salt, datetime.now(timezone.utc).isoformat()))

        rebuilt_tables.append(tbl_name)

    if rebuilt_tables:
        conn.commit()
        conn.execute("PRAGMA foreign_keys=OFF;")
        try:
            conn.execute("BEGIN IMMEDIATE;")
            for tbl_name in rebuilt_tables:
                create_new_sql = _V6_USER_FK_TABLE_SCHEMAS[tbl_name]
                new_tbl = f"{tbl_name}__v6_new"
                cur.execute(f"DROP TABLE IF EXISTS {new_tbl}")
                cur.execute(create_new_sql)

                cur.execute(f"PRAGMA table_info({tbl_name})")
                old_cols = [r[1] for r in cur.fetchall()]
                cur.execute(f"PRAGMA table_info({new_tbl})")
                new_cols = [r[1] for r in cur.fetchall()]
                common_cols = [c for c in new_cols if c in old_cols]
                cols_csv = ", ".join(common_cols)

                cur.execute(f"INSERT INTO {new_tbl} ({cols_csv}) SELECT {cols_csv} FROM {tbl_name}")
                cur.execute(f"DROP TABLE {tbl_name}")
                cur.execute(f"ALTER TABLE {new_tbl} RENAME TO {tbl_name}")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys=ON;")

    cur.execute("PRAGMA foreign_key_check;")
    fk_violations = cur.fetchall()
    if fk_violations:
        raise RuntimeError(f"PRAGMA foreign_key_check failed with violations: {fk_violations}")
    return fk_violations


# ==============================================================================
# DATABASE INITIALIZATION, SAFE MIGRATIONS & B-TREE INDEXES
# ==============================================================================
def init_sqlite_db():
    with DB_LOCK:
        target_db = config.resolve_project_path(config.DB_FILE)
        db_existed = os.path.isfile(target_db) and os.path.getsize(target_db) > 0
        conn = get_db_connection(target_db)
        cur = conn.cursor()

        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'")
        has_v6_migration = bool(cur.fetchone())
        conn.close()

        if db_existed and not has_v6_migration:
            create_rolling_backup(max_backups=10, label="pre_v6_upgrade", encrypt=True)

        conn = get_db_connection(target_db)
        cur = conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                salt TEXT DEFAULT '',
                role TEXT DEFAULT 'user',
                is_locked INTEGER DEFAULT 0,
                failed_attempts INTEGER DEFAULT 0,
                locked_until TEXT DEFAULT '',
                share_list INTEGER DEFAULT 0,
                created_at TEXT
            )
        """)
        cur.execute("PRAGMA table_info(users)")
        user_cols = [r[1] for r in cur.fetchall()]
        if "locked_until" not in user_cols:
            cur.execute("ALTER TABLE users ADD COLUMN locked_until TEXT DEFAULT ''")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                csrf_token TEXT DEFAULT '',
                user_id TEXT NOT NULL,
                created_at TEXT DEFAULT '',
                last_active_at TEXT DEFAULT '',
                expires_at TEXT NOT NULL,
                ip_addr TEXT DEFAULT '',
                user_agent TEXT DEFAULT '',
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        cur.execute("PRAGMA table_info(sessions)")
        sess_cols = [r[1] for r in cur.fetchall()]
        for scol, stype in [
            ("csrf_token", "TEXT DEFAULT ''"),
            ("created_at", "TEXT DEFAULT ''"),
            ("last_active_at", "TEXT DEFAULT ''"),
            ("ip_addr", "TEXT DEFAULT ''"),
            ("user_agent", "TEXT DEFAULT ''"),
        ]:
            if scol not in sess_cols:
                cur.execute(f"ALTER TABLE sessions ADD COLUMN {scol} {stype}")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS login_throttles (
                throttle_key TEXT PRIMARY KEY,
                attempts INTEGER DEFAULT 0,
                locked_until_ts REAL DEFAULT 0,
                updated_at TEXT
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS oauth_states (
                state TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                verifier TEXT NOT NULL,
                redirect_uri TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER DEFAULT 0,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_settings (
                user_id TEXT NOT NULL,
                key TEXT NOT NULL,
                value TEXT,
                PRIMARY KEY (user_id, key),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS server_oauth_config (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        for k, v in DEFAULT_SERVER_OAUTH.items():
            stored_v = encrypt_secret(v) if (_is_sensitive_key(k) and v) else v
            cur.execute(
                "INSERT OR IGNORE INTO server_oauth_config (key, value) VALUES (?, ?)",
                (k, stored_v),
            )

        cur.execute("""
            CREATE TABLE IF NOT EXISTS media (
                user_id TEXT NOT NULL,
                id TEXT NOT NULL,
                type TEXT,
                anilistId INTEGER,
                malId INTEGER,
                simklId INTEGER,
                traktId INTEGER,
                tmdbId INTEGER,
                imdbId TEXT,
                title TEXT,
                altTitles TEXT,
                thumbnail TEXT,
                status TEXT,
                progress INTEGER DEFAULT 0,
                total INTEGER DEFAULT 0,
                progress_unit TEXT DEFAULT '',
                score INTEGER DEFAULT 0,
                notes TEXT DEFAULT '',
                genres TEXT,
                custom_tags TEXT,
                links TEXT,
                description TEXT,
                is_shared INTEGER DEFAULT 0,
                release_status TEXT DEFAULT '',
                next_airing_ep INTEGER DEFAULT 0,
                next_airing_at INTEGER DEFAULT 0,
                airing_day TEXT DEFAULT '',
                release_season TEXT DEFAULT '',
                season_year INTEGER DEFAULT 0,
                sequel_alert TEXT DEFAULT '',
                rewatch_count INTEGER DEFAULT 0,
                started_at TEXT DEFAULT '',
                completed_at TEXT DEFAULT '',
                last_consumed_at TEXT DEFAULT '',
                drop_reason TEXT DEFAULT '',
                adaptation_note TEXT DEFAULT '',
                source_credit TEXT DEFAULT '',
                sync_locked INTEGER DEFAULT 0,
                local_only INTEGER DEFAULT 0,
                is_archived INTEGER DEFAULT 0,
                is_trashed INTEGER DEFAULT 0,
                provenance_json TEXT DEFAULT '{}',
                updated_at TEXT DEFAULT '',
                PRIMARY KEY (user_id, id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        cur.execute("PRAGMA table_info(media)")
        existing_cols = [r[1] for r in cur.fetchall()]
        new_columns = [
            ("is_shared", "INTEGER DEFAULT 0"),
            ("simklId", "INTEGER"),
            ("traktId", "INTEGER"),
            ("tmdbId", "INTEGER"),
            ("imdbId", "TEXT"),
            ("progress_unit", "TEXT DEFAULT ''"),
            ("score", "INTEGER DEFAULT 0"),
            ("notes", "TEXT DEFAULT ''"),
            ("custom_tags", "TEXT DEFAULT '[]'"),
            ("release_status", "TEXT DEFAULT ''"),
            ("next_airing_ep", "INTEGER DEFAULT 0"),
            ("next_airing_at", "INTEGER DEFAULT 0"),
            ("airing_day", "TEXT DEFAULT ''"),
            ("release_season", "TEXT DEFAULT ''"),
            ("season_year", "INTEGER DEFAULT 0"),
            ("sequel_alert", "TEXT DEFAULT ''"),
            ("rewatch_count", "INTEGER DEFAULT 0"),
            ("started_at", "TEXT DEFAULT ''"),
            ("completed_at", "TEXT DEFAULT ''"),
            ("last_consumed_at", "TEXT DEFAULT ''"),
            ("drop_reason", "TEXT DEFAULT ''"),
            ("adaptation_note", "TEXT DEFAULT ''"),
            ("source_credit", "TEXT DEFAULT ''"),
            ("sync_locked", "INTEGER DEFAULT 0"),
            ("local_only", "INTEGER DEFAULT 0"),
            ("is_archived", "INTEGER DEFAULT 0"),
            ("is_trashed", "INTEGER DEFAULT 0"),
            ("provenance_json", "TEXT DEFAULT '{}'"),
            ("updated_at", "TEXT DEFAULT ''"),
        ]
        for col_name, col_type in new_columns:
            if col_name not in existing_cols:
                cur.execute(f"ALTER TABLE media ADD COLUMN {col_name} {col_type}")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS catalog_cache (
                catalog_key TEXT PRIMARY KEY,
                type TEXT,
                anilistId INTEGER,
                malId INTEGER,
                simklId INTEGER,
                traktId INTEGER,
                tmdbId INTEGER,
                imdbId TEXT,
                title TEXT,
                altTitles TEXT,
                thumbnail TEXT,
                total INTEGER DEFAULT 0,
                genres TEXT,
                description TEXT,
                release_status TEXT DEFAULT '',
                next_airing_ep INTEGER DEFAULT 0,
                next_airing_at INTEGER DEFAULT 0,
                airing_day TEXT DEFAULT '',
                release_season TEXT DEFAULT '',
                season_year INTEGER DEFAULT 0,
                mean_score INTEGER DEFAULT 0,
                relations_json TEXT DEFAULT '[]',
                cached_at TEXT
            )
        """)
        cur.execute("PRAGMA table_info(catalog_cache)")
        cat_cols = [r[1] for r in cur.fetchall()]
        if "release_season" not in cat_cols:
            cur.execute("ALTER TABLE catalog_cache ADD COLUMN release_season TEXT DEFAULT ''")

        cur.execute("""
            CREATE TABLE IF NOT EXISTS security_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                user_id TEXT,
                username TEXT,
                action TEXT NOT NULL,
                ip_addr TEXT,
                details TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS error_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                user_id TEXT,
                source TEXT NOT NULL,
                message TEXT NOT NULL,
                details TEXT
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_notifications (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                badge TEXT DEFAULT 'SYNC',
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                thumbnail TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS dismissed_reminders (
                user_id TEXT NOT NULL,
                reminder_key TEXT NOT NULL,
                action TEXT DEFAULT 'checked',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (user_id, reminder_key),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS activity_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                action TEXT NOT NULL,
                item_id TEXT DEFAULT '',
                item_title TEXT DEFAULT '',
                details TEXT DEFAULT '',
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS undo_snapshots (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                label TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        """)

        _rebuild_v5_tables_without_foreign_keys(conn)
        cur = conn.cursor()

        indexes = [
            "CREATE INDEX IF NOT EXISTS idx_media_user_type_status ON media (user_id, type, is_trashed, is_archived, status)",
            "CREATE INDEX IF NOT EXISTS idx_media_user_shared ON media (user_id, is_shared, is_trashed)",
            "CREATE INDEX IF NOT EXISTS idx_media_anilist ON media (user_id, anilistId)",
            "CREATE INDEX IF NOT EXISTS idx_media_mal ON media (user_id, malId)",
            "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id)",
            "CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions (expires_at)",
            "CREATE INDEX IF NOT EXISTS idx_notif_user_created ON user_notifications (user_id, created_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_history_user_id ON activity_history (user_id, id DESC)",
            "CREATE INDEX IF NOT EXISTS idx_undo_user_created ON undo_snapshots (user_id, created_at DESC)",
            "CREATE INDEX IF NOT EXISTS idx_catalog_type_score ON catalog_cache (type, next_airing_at DESC, mean_score DESC)",
            "CREATE INDEX IF NOT EXISTS idx_oauth_states_expires ON oauth_states (expires_at)",
        ]
        for idx_sql in indexes:
            cur.execute(idx_sql)

        cur.execute("SELECT user_id, key, value FROM user_settings")
        for uid, k, v in cur.fetchall():
            if v and _is_sensitive_key(k) and not str(v).startswith(ENC_PREFIX):
                cur.execute(
                    "UPDATE user_settings SET value = ? WHERE user_id = ? AND key = ?",
                    (encrypt_secret(v), uid, k),
                )

        cur.execute("SELECT key, value FROM server_oauth_config")
        for k, v in cur.fetchall():
            if v and _is_sensitive_key(k) and not str(v).startswith(ENC_PREFIX):
                cur.execute(
                    "UPDATE server_oauth_config SET value = ? WHERE key = ?",
                    (encrypt_secret(v), k),
                )

        cur.execute("SELECT user_id, id, genres FROM media WHERE type = 'kdrama'")
        for uid, iid, g_raw in cur.fetchall():
            g_list = _parse_json_list(g_raw)
            if "K-Drama" not in g_list:
                g_list.insert(0, "K-Drama")
            cur.execute(
                "UPDATE media SET type = 'tv', genres = ? WHERE user_id = ? AND id = ?",
                (json.dumps(g_list), uid, iid),
            )

        cur.execute("SELECT catalog_key, genres FROM catalog_cache WHERE type = 'kdrama'")
        for ckey, g_raw in cur.fetchall():
            g_list = _parse_json_list(g_raw)
            if "K-Drama" not in g_list:
                g_list.insert(0, "K-Drama")
            cur.execute(
                "UPDATE catalog_cache SET type = 'tv', genres = ? WHERE catalog_key = ?",
                (json.dumps(g_list), ckey),
            )

        cur.execute(
            "INSERT OR REPLACE INTO schema_migrations (version, applied_at) VALUES ('6.0', ?)",
            (datetime.now(timezone.utc).isoformat(),),
        )
        conn.commit()
        conn.close()

def explain_query_plans():
    """
    Validates that SQLite uses our composite B-tree indexes for primary queries.
    Returns a dictionary of query plans for automated testing.
    """
    plans = {}
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        queries = {
            "vault_filter": "EXPLAIN QUERY PLAN SELECT * FROM media WHERE user_id = 'u1' AND type = 'anime' AND is_trashed = 0 AND is_archived = 0",
            "shared_vault": "EXPLAIN QUERY PLAN SELECT * FROM media WHERE user_id = 'u1' AND is_shared = 1 AND is_trashed = 0",
            "session_lookup": "EXPLAIN QUERY PLAN SELECT * FROM sessions WHERE user_id = 'u1'",
            "notifications": "EXPLAIN QUERY PLAN SELECT * FROM user_notifications WHERE user_id = 'u1' ORDER BY created_at DESC LIMIT 50",
        }
        for name, q in queries.items():
            cur.execute(q)
            plans[name] = [tuple(r) for r in cur.fetchall()]
        conn.close()
    return plans


# ==============================================================================
# ACTIVITY CHANGE HISTORY & INSTANT UNDO / SYNC ROLLBACK SNAPSHOTS
# ==============================================================================
def log_activity_change(user_id, action, item_id="", item_title="", details=""):
    if not user_id:
        return
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO activity_history (user_id, timestamp, action, item_id, item_title, details)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, now_str, str(action)[:60], str(item_id or ""), str(item_title or "")[:140], redact_secrets(str(details or ""))[:400]))
            cur.execute("""
                DELETE FROM activity_history
                WHERE user_id = ? AND id NOT IN (
                    SELECT id FROM activity_history WHERE user_id = ? ORDER BY id DESC LIMIT 200
                )
            """, (user_id, user_id))
            conn.commit()
            conn.close()
        except Exception:
            pass


def get_activity_history(user_id, limit=60):
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("""
        SELECT id, timestamp, action, item_id, item_title, details
        FROM activity_history
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT ?
    """, (user_id, int(limit)))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def create_undo_snapshot(user_id, label="Pre-Change Snapshot", item_ids=None):
    if not user_id:
        return None
    snap_id = f"snap-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    all_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    if item_ids:
        id_set = set(str(x) for x in item_ids)
        subset = [i for i in all_items if str(i.get("id")) in id_set]
        mode = "subset"
    else:
        subset = all_items
        mode = "full"

    payload = json.dumps({"mode": mode, "items": subset})
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO undo_snapshots (id, user_id, label, snapshot_json, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (snap_id, user_id, str(label)[:100], payload, now_str))
            cur.execute("""
                DELETE FROM undo_snapshots
                WHERE user_id = ? AND id NOT IN (
                    SELECT id FROM undo_snapshots WHERE user_id = ? ORDER BY created_at DESC LIMIT 15
                )
            """, (user_id, user_id))
            conn.commit()
            conn.close()
            return snap_id
        except Exception as e:
            log_error("UNDO_SNAP", "Failed creating undo snapshot", str(e), user_id=user_id)
            return None


def list_undo_snapshots(user_id):
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("""
        SELECT id, label, created_at
        FROM undo_snapshots
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 10
    """, (user_id,))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def restore_undo_snapshot(user_id, snapshot_id=None):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        if snapshot_id:
            cur.execute("SELECT * FROM undo_snapshots WHERE user_id = ? AND id = ?", (user_id, snapshot_id))
        else:
            cur.execute("SELECT * FROM undo_snapshots WHERE user_id = ? ORDER BY created_at DESC LIMIT 1", (user_id,))
        row = cur.fetchone()
        if not row:
            conn.close()
            return False, "No undo snapshot found."

        try:
            data = json.loads(row["snapshot_json"])
            mode = data.get("mode", "subset")
            snap_items = data.get("items", [])
            if mode == "full":
                cur.execute("DELETE FROM media WHERE user_id = ?", (user_id,))
            for it in snap_items:
                _upsert_item_cursor(cur, user_id, it, source="restore")
            cur.execute("DELETE FROM undo_snapshots WHERE id = ?", (row["id"],))
            conn.commit()
            conn.close()
            log_activity_change(user_id, "ROLLBACK_RESTORED", "", row["label"], f"Restored {len(snap_items)} item(s)")
            return True, f"Rolled back '{row['label']}' ({len(snap_items)} item(s) restored)."
        except Exception as e:
            conn.close()
            log_error("UNDO_RESTORE", "Failed restoring snapshot", str(e), user_id=user_id)
            return False, str(e)


# ==============================================================================
# PER-USER APP NOTIFICATIONS & SEASON REMINDER STATE
# ==============================================================================
def add_user_notification(user_id, title, message, badge="SYNC", thumbnail=""):
    if not user_id or not title:
        return None
    notif_id = f"notif-{int(time.time() * 1000)}-{secrets.token_hex(3)}"
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with DB_LOCK:
        try:
            conn = get_db_connection()
            cur = conn.cursor()
            cur.execute("""
                INSERT INTO user_notifications (id, user_id, badge, title, message, thumbnail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (notif_id, user_id, str(badge).upper(), str(title), str(message), str(thumbnail or ""), now_str))
            cur.execute("""
                DELETE FROM user_notifications
                WHERE user_id = ? AND id NOT IN (
                    SELECT id FROM user_notifications WHERE user_id = ? ORDER BY created_at DESC LIMIT 100
                )
            """, (user_id, user_id))
            conn.commit()
            conn.close()
        except Exception as e:
            log_error("USER_NOTIF", "Failed to save notification", str(e), user_id=user_id)
    return notif_id


def get_user_notifications(user_id, limit=50):
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("""
        SELECT id, badge, title, message, thumbnail, created_at AS timestamp
        FROM user_notifications
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT ?
    """, (user_id, int(limit)))
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return rows


def delete_user_notification(user_id, notif_id):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_notifications WHERE user_id = ? AND id = ?", (user_id, notif_id))
        conn.commit()
        conn.close()


def clear_user_notifications(user_id):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("DELETE FROM user_notifications WHERE user_id = ?", (user_id,))
        conn.commit()
        conn.close()


def mark_reminder_action(user_id, reminder_key, action="checked"):
    if not user_id or not reminder_key:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        if action == "reset":
            cur.execute("DELETE FROM dismissed_reminders WHERE user_id = ? AND reminder_key = ?", (user_id, reminder_key))
        else:
            cur.execute("""
                INSERT OR REPLACE INTO dismissed_reminders (user_id, reminder_key, action, updated_at)
                VALUES (?, ?, ?, ?)
            """, (user_id, str(reminder_key), str(action), now_iso))
        conn.commit()
        conn.close()


def get_user_reminder_states(user_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT reminder_key, action FROM dismissed_reminders WHERE user_id = ?", (user_id,))
    res = {r[0]: r[1] for r in cur.fetchall()}
    conn.close()
    return res


# ==============================================================================
# PER-USER MEDIA CRUD, PROVENANCE, SYNC LOCK & ATOMIC BULK OPERATIONS
# ==============================================================================
def _normalize_title(title):
    if not title:
        return ""
    return re.sub(r"[^a-z0-9]+", "", str(title).lower())


def _parse_json_list(raw_val):
    if isinstance(raw_val, list):
        return raw_val
    if not raw_val:
        return []
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _parse_json_dict(raw_val):
    if isinstance(raw_val, dict):
        return raw_val
    if not raw_val:
        return {}
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _default_progress_unit(mtype):
    if mtype in ("novel", "manga"):
        return "chapters"
    return "episodes"


def _normalize_category_and_genres(mtype: str, genres_list: list):
    """
    Normalizes any legacy 'kdrama' category into 'tv' while adding 'K-Drama'
    to its genres list so K-Dramas appear seamlessly inside TV Shows.
    """
    clean_type = str(mtype or "anime").lower().strip()
    g_out = list(genres_list or [])
    if clean_type == "kdrama":
        clean_type = "tv"
        if "K-Drama" not in g_out:
            g_out.insert(0, "K-Drama")
    if clean_type not in ("anime", "manga", "novel", "movie", "tv"):
        clean_type = "anime"
    return clean_type, g_out


def get_all_items(user_id, shared_only=False, include_archived=True, include_trashed=True):
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    if shared_only:
        cur.execute("SELECT * FROM media WHERE user_id = ? AND is_shared = 1 AND is_trashed = 0", (user_id,))
    else:
        cur.execute("SELECT * FROM media WHERE user_id = ?", (user_id,))
    rows = cur.fetchall()
    conn.close()

    items = []
    for r in rows:
        d = dict(r)
        raw_genres = _parse_json_list(d.get("genres"))
        norm_type, norm_genres = _normalize_category_and_genres(d.get("type"), raw_genres)
        d["type"] = norm_type
        d["genres"] = norm_genres
        d["custom_tags"] = _parse_json_list(d.get("custom_tags"))
        d["provenance"] = _parse_json_dict(d.get("provenance_json"))
        d["is_shared"] = bool(d.get("is_shared", 0))
        d["sync_locked"] = bool(d.get("sync_locked", 0))
        d["local_only"] = bool(d.get("local_only", 0))
        d["is_archived"] = bool(d.get("is_archived", 0))
        d["is_trashed"] = bool(d.get("is_trashed", 0))
        d["score"] = int(d.get("score") or 0)
        d["rewatch_count"] = int(d.get("rewatch_count") or 0)
        d["notes"] = d.get("notes") or ""
        d["progress_unit"] = d.get("progress_unit") or _default_progress_unit(norm_type)
        d["release_season"] = (d.get("release_season") or "").upper()
        if not include_archived and d["is_archived"]:
            continue
        if not include_trashed and d["is_trashed"]:
            continue
        items.append(d)
    return items


def save_item(user_id, item, source="manual"):
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        _upsert_item_cursor(cur, user_id, item, source=source)
        conn.commit()
        conn.close()


def save_items_batch(user_id, items, source="api", snapshot_label="Pre-Sync Snapshot"):
    if not items:
        return None
    snap_id = create_undo_snapshot(user_id, label=snapshot_label)
    with DB_LOCK:
        create_rolling_backup(label=source, encrypt=True)
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        for item in items:
            _upsert_item_cursor(cur, user_id, item, source=source)
        conn.commit()
        conn.close()
    log_activity_change(user_id, f"BATCH_SAVE_{source.upper()}", "", f"{len(items)} items", f"Snapshot: {snap_id}")
    return snap_id


def _upsert_item_cursor(cur, user_id, item, source="manual"):
    item_id = str(item.get("id") or f"item-{secrets.token_hex(4)}")
    cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
    existing_row = cur.fetchone()
    existing = dict(existing_row) if existing_row else {}

    now_iso = datetime.now(timezone.utc).isoformat()
    today_ymd = datetime.now().strftime("%Y-%m-%d")

    is_locked = bool(existing.get("sync_locked") or existing.get("local_only")) if existing else False
    if "sync_locked" in item and source == "manual":
        is_locked = bool(item.get("sync_locked"))
    local_only_val = 1 if (item.get("local_only") if source == "manual" else existing.get("local_only", 0)) else 0
    sync_locked_val = 1 if (item.get("sync_locked") if source == "manual" else existing.get("sync_locked", 0)) else 0

    if source == "api" and existing and is_locked:
        for protected_key in ["title", "type", "status", "progress", "score", "notes", "custom_tags", "progress_unit", "is_archived", "is_trashed"]:
            if existing.get(protected_key) not in (None, ""):
                item[protected_key] = existing[protected_key]

    raw_type = item.get("type") or existing.get("type") or "anime"
    raw_genres = _parse_json_list(item.get("genres") if "genres" in item else existing.get("genres"))
    mtype, norm_genres = _normalize_category_and_genres(raw_type, raw_genres)

    status = item.get("status") or existing.get("status") or ("Reading" if mtype in ("manga", "novel") else "Watching")
    prog = max(0, int(item.get("progress") if item.get("progress") is not None else (existing.get("progress") or 0)))
    tot = max(0, int(item.get("total") if item.get("total") is not None else (existing.get("total") or 0)))
    score = max(0, min(10, int(item.get("score") if item.get("score") is not None else (existing.get("score") or 0))))
    rewatch_cnt = max(0, int(item.get("rewatch_count") if item.get("rewatch_count") is not None else (existing.get("rewatch_count") or 0)))
    prog_unit = item.get("progress_unit") or existing.get("progress_unit") or _default_progress_unit(mtype)

    started_at = item.get("started_at") if item.get("started_at") is not None else (existing.get("started_at") or "")
    completed_at = item.get("completed_at") if item.get("completed_at") is not None else (existing.get("completed_at") or "")
    last_consumed = item.get("last_consumed_at") if item.get("last_consumed_at") is not None else (existing.get("last_consumed_at") or "")

    old_prog = int(existing.get("progress") or 0) if existing else 0
    old_status = existing.get("status") or ""

    if status in ("Watching", "Reading", "Caught Up") and not started_at and prog > 0:
        started_at = today_ymd
    if status == "Completed" and not completed_at:
        completed_at = today_ymd
    if prog > old_prog or (status != old_status and status in ("Watching", "Reading", "Caught Up", "Completed")):
        last_consumed = today_ymd
    elif not last_consumed and existing.get("updated_at"):
        last_consumed = str(existing["updated_at"])[:10]

    prov = _parse_json_dict(existing.get("provenance_json"))
    for tracked_field in ["title", "status", "progress", "score", "notes", "thumbnail", "description"]:
        new_v = item.get(tracked_field)
        old_v = existing.get(tracked_field)
        if new_v is not None and str(new_v) != str(old_v or ""):
            prov[tracked_field] = {"source": source, "at": today_ymd}

    genres_json = json.dumps(norm_genres)
    tags_json = json.dumps(_parse_json_list(item.get("custom_tags") if "custom_tags" in item else existing.get("custom_tags")))
    is_shared_val = 1 if (item.get("is_shared") if "is_shared" in item else existing.get("is_shared", 0)) else 0
    is_archived_val = 1 if (item.get("is_archived") if "is_archived" in item else existing.get("is_archived", 0)) else 0
    is_trashed_val = 1 if (item.get("is_trashed") if "is_trashed" in item else existing.get("is_trashed", 0)) else 0

    next_ep = int(item.get("next_airing_ep") if item.get("next_airing_ep") is not None else (existing.get("next_airing_ep") or 0))
    next_at = int(item.get("next_airing_at") if item.get("next_airing_at") is not None else (existing.get("next_airing_at") or 0))
    airing_day = item.get("airing_day") or existing.get("airing_day") or ""
    if next_at > 0 and not airing_day:
        try:
            airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
        except Exception:
            airing_day = ""

    rel_season = str(item.get("release_season") or existing.get("release_season") or "").upper().strip()
    s_year = int(item.get("season_year") if item.get("season_year") is not None else (existing.get("season_year") or 0))

    cur.execute("""
        INSERT OR REPLACE INTO media (
            user_id, id, type, anilistId, malId, simklId, traktId, tmdbId, imdbId,
            title, altTitles, thumbnail, status, progress, total, progress_unit, score, notes,
            genres, custom_tags, links, description, is_shared,
            release_status, next_airing_ep, next_airing_at, airing_day, release_season, season_year, sequel_alert,
            rewatch_count, started_at, completed_at, last_consumed_at, drop_reason, adaptation_note, source_credit,
            sync_locked, local_only, is_archived, is_trashed, provenance_json, updated_at
        ) VALUES (
            ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?
        )
    """, (
        user_id,
        item_id,
        mtype,
        int(item["anilistId"]) if item.get("anilistId") else (existing.get("anilistId") if existing else None),
        int(item["malId"]) if item.get("malId") else (existing.get("malId") if existing else None),
        int(item["simklId"]) if item.get("simklId") else (existing.get("simklId") if existing else None),
        int(item["traktId"]) if item.get("traktId") else (existing.get("traktId") if existing else None),
        int(item["tmdbId"]) if item.get("tmdbId") else (existing.get("tmdbId") if existing else None),
        str(item["imdbId"]).strip() if item.get("imdbId") else (existing.get("imdbId") if existing else None),
        str(item.get("title") if item.get("title") is not None else existing.get("title", ""))[:300],
        str(item.get("altTitles") if item.get("altTitles") is not None else existing.get("altTitles", ""))[:500],
        str(item.get("thumbnail") if item.get("thumbnail") is not None else existing.get("thumbnail", ""))[:600],
        status,
        prog,
        tot,
        prog_unit,
        score,
        str(item.get("notes") if item.get("notes") is not None else existing.get("notes", ""))[:2000],
        genres_json,
        tags_json,
        str(item.get("links") if item.get("links") is not None else existing.get("links", ""))[:2000],
        str(item.get("description") if item.get("description") is not None else existing.get("description", ""))[:5000],
        is_shared_val,
        item.get("release_status") or existing.get("release_status") or "",
        next_ep,
        next_at,
        airing_day,
        rel_season,
        s_year,
        item.get("sequel_alert") if item.get("sequel_alert") is not None else existing.get("sequel_alert", ""),
        rewatch_cnt,
        started_at,
        completed_at,
        last_consumed,
        str(item.get("drop_reason") if item.get("drop_reason") is not None else existing.get("drop_reason", "")),
        str(item.get("adaptation_note") if item.get("adaptation_note") is not None else existing.get("adaptation_note", "")),
        str(item.get("source_credit") if item.get("source_credit") is not None else existing.get("source_credit", "")),
        sync_locked_val,
        local_only_val,
        is_archived_val,
        is_trashed_val,
        json.dumps(prov),
        now_iso,
    ))


def atomic_bulk_update(user_id, item_ids, updates_dict):
    if not user_id or not item_ids or not isinstance(updates_dict, dict):
        return 0, None
    snap_id = create_undo_snapshot(user_id, label=f"Bulk Edit ({len(item_ids)} items)", item_ids=item_ids)
    updated_count = 0
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        for iid in item_ids:
            cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, str(iid)))
            row = cur.fetchone()
            if not row:
                continue
            merged = dict(row)
            merged["genres"] = _parse_json_list(merged.get("genres"))
            merged["custom_tags"] = _parse_json_list(merged.get("custom_tags"))
            if "add_tag" in updates_dict and updates_dict["add_tag"]:
                tag_str = str(updates_dict["add_tag"]).strip()
                if tag_str and tag_str not in merged["custom_tags"]:
                    merged["custom_tags"].append(tag_str)
            for k in ["status", "type", "is_shared", "is_archived", "is_trashed", "sync_locked", "local_only", "progress_unit"]:
                if k in updates_dict:
                    merged[k] = updates_dict[k]
            _upsert_item_cursor(cur, user_id, merged, source="manual")
            updated_count += 1
        conn.commit()
        conn.close()
    log_activity_change(user_id, "BULK_UPDATE", "", f"{updated_count} items", json.dumps(updates_dict))
    return updated_count, snap_id


def reset_field_to_catalog_default(user_id, item_id, field_name):
    allowed_fields = {"title", "thumbnail", "description", "total", "genres"}
    if field_name not in allowed_fields:
        return False, f"Field '{field_name}' cannot be restored."

    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT * FROM media WHERE user_id = ? AND id = ?", (user_id, str(item_id)))
        row = cur.fetchone()
        if not row:
            conn.close()
            return False, "Item not found in vault."
        item = dict(row)

        cat_row = None
        if item.get("anilistId"):
            cur.execute("SELECT * FROM catalog_cache WHERE anilistId = ? LIMIT 1", (int(item["anilistId"]),))
            cat_row = cur.fetchone()
        if not cat_row and item.get("malId"):
            cur.execute("SELECT * FROM catalog_cache WHERE malId = ? LIMIT 1", (int(item["malId"]),))
            cat_row = cur.fetchone()
        if not cat_row:
            conn.close()
            return False, "No cached API record found for this entry."

        cat = dict(cat_row)
        item[field_name] = _parse_json_list(cat.get("genres")) if field_name == "genres" else cat.get(field_name)
        item["genres"] = _parse_json_list(item.get("genres"))
        item["custom_tags"] = _parse_json_list(item.get("custom_tags"))
        _upsert_item_cursor(cur, user_id, item, source="api_restore")
        conn.commit()
        conn.close()
    return True, f"Restored '{field_name}' from cached API metadata."


def delete_item(user_id, item_id, permanent=False):
    snap_id = create_undo_snapshot(user_id, label="Delete Item", item_ids=[item_id])
    with DB_LOCK:
        conn = get_db_connection()
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        cur.execute("SELECT title, is_trashed FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
        row = cur.fetchone()
        if not row:
            conn.close()
            return snap_id
        if permanent or row["is_trashed"]:
            cur.execute("DELETE FROM media WHERE user_id = ? AND id = ?", (user_id, item_id))
            action_lbl = "PERMANENT_DELETE"
        else:
            cur.execute(
                "UPDATE media SET is_trashed = 1, updated_at = ? WHERE user_id = ? AND id = ?",
                (datetime.now(timezone.utc).isoformat(), user_id, item_id),
            )
            action_lbl = "MOVED_TO_TRASH"
        conn.commit()
        conn.close()
    log_activity_change(user_id, action_lbl, item_id, row["title"], f"Snapshot: {snap_id}")
    return snap_id


# ==============================================================================
# IMPORT PREVIEW, CONFLICT RESOLUTION & LIBRARY CONSISTENCY CHECKER
# ==============================================================================
def preview_import_batch(user_id, incoming_items):
    existing = get_all_items(user_id, include_archived=True, include_trashed=True)
    by_id = {str(i["id"]): i for i in existing}
    by_norm = {(i.get("type", "anime"), _normalize_title(i.get("title"))): i for i in existing if i.get("title")}

    added, updated, conflicts, unchanged = [], [], [], []
    for inc in incoming_items or []:
        if not isinstance(inc, dict) or not inc.get("title"):
            continue
        inc_type, _ = _normalize_category_and_genres(inc.get("type"), inc.get("genres"))
        match = by_id.get(str(inc.get("id"))) or by_norm.get((inc_type, _normalize_title(inc.get("title"))))
        if not match:
            added.append({"title": inc.get("title"), "type": inc_type, "status": inc.get("status", "Plan to Watch")})
        else:
            has_local_notes = bool(match.get("notes") and inc.get("notes") is not None and str(inc.get("notes")).strip() != str(match.get("notes")).strip())
            has_local_score = bool(int(match.get("score") or 0) > 0 and int(inc.get("score") or 0) > 0 and int(inc.get("score")) != int(match.get("score")))
            if has_local_notes or has_local_score or match.get("sync_locked"):
                conflicts.append({
                    "id": match["id"],
                    "title": match["title"],
                    "local_score": match.get("score", 0),
                    "incoming_score": inc.get("score", 0),
                    "local_notes": match.get("notes", ""),
                    "incoming_notes": inc.get("notes", ""),
                })
            elif int(inc.get("progress") or 0) != int(match.get("progress") or 0) or inc.get("status") != match.get("status"):
                updated.append({"id": match["id"], "title": match["title"], "from_prog": match.get("progress", 0), "to_prog": inc.get("progress", 0)})
            else:
                unchanged.append(match["title"])

    return {
        "added_count": len(added),
        "updated_count": len(updated),
        "conflict_count": len(conflicts),
        "unchanged_count": len(unchanged),
        "sample_added": added[:10],
        "sample_conflicts": conflicts[:10],
    }


def apply_import_batch(user_id, incoming_items, conflict_mode="preserve_local"):
    existing = get_all_items(user_id, include_archived=True, include_trashed=True)
    by_id = {str(i["id"]): i for i in existing}
    by_norm = {(i.get("type", "anime"), _normalize_title(i.get("title"))): i for i in existing if i.get("title")}

    to_write = []
    for inc in incoming_items or []:
        if not isinstance(inc, dict) or not inc.get("title"):
            continue
        inc_type, norm_g = _normalize_category_and_genres(inc.get("type"), _parse_json_list(inc.get("genres")))
        inc = dict(inc)
        inc["type"] = inc_type
        inc["genres"] = norm_g
        match = by_id.get(str(inc.get("id"))) or by_norm.get((inc_type, _normalize_title(inc.get("title"))))
        if not match:
            to_write.append(inc)
        else:
            if conflict_mode == "skip_existing":
                continue
            merged = dict(match)
            merged.update(inc)
            merged["id"] = match["id"]
            if conflict_mode == "preserve_local" or match.get("sync_locked"):
                if match.get("notes"):
                    merged["notes"] = match["notes"]
                if int(match.get("score") or 0) > 0:
                    merged["score"] = match["score"]
            to_write.append(merged)

    snap_id = save_items_batch(user_id, to_write, source="import", snapshot_label="File Import")
    return {"imported": len(to_write), "snapshot_id": snap_id}


def deduplicate_user_vault(user_id):
    res = run_library_consistency_check(user_id, auto_repair=True)
    return res.get("total_repairs", 0)


def run_library_consistency_check(user_id, auto_repair=True):
    items = get_all_items(user_id, include_archived=True, include_trashed=True)
    if not items:
        return {"total_repairs": 0, "merged_duplicates": 0, "repaired_types": 0, "fixed_progress": 0, "missing_covers": 0}

    repaired_types = 0
    fixed_progress = 0
    missing_covers = 0

    for item in items:
        if not item.get("thumbnail"):
            missing_covers += 1
        genres_lower = [str(g).lower() for g in (item.get("genres") or [])]
        if item.get("type") == "tv" and (
            item.get("anilistId") or item.get("malId") or "anime" in genres_lower or "donghua" in genres_lower
        ):
            if auto_repair:
                item["type"] = "anime"
            repaired_types += 1

        prog = int(item.get("progress") or 0)
        tot = int(item.get("total") or 0)
        if tot > 0 and prog > tot:
            if auto_repair:
                item["progress"] = tot
            fixed_progress += 1
        elif item.get("status") == "Completed" and tot > 0 and prog == 0:
            if auto_repair:
                item["progress"] = tot
            fixed_progress += 1

    merged_list = []
    removed_ids = []

    for item in items:
        norm_t = _normalize_title(item.get("title"))
        match = None
        for cand in merged_list:
            compatible_types = (cand.get("type") == item.get("type")) or (
                {cand.get("type"), item.get("type")} == {"anime", "tv"}
            )
            if not compatible_types:
                continue
            same_id = (
                (item.get("anilistId") and cand.get("anilistId") == item.get("anilistId"))
                or (item.get("malId") and cand.get("malId") == item.get("malId"))
                or (item.get("simklId") and cand.get("simklId") == item.get("simklId"))
                or (item.get("traktId") and cand.get("traktId") == item.get("traktId"))
                or (item.get("tmdbId") and cand.get("tmdbId") == item.get("tmdbId"))
                or (item.get("imdbId") and cand.get("imdbId") == item.get("imdbId"))
            )
            same_title = bool(norm_t and norm_t == _normalize_title(cand.get("title")) and cand.get("type") == item.get("type"))
            if same_id or same_title:
                match = cand
                break

        if not match:
            merged_list.append(dict(item))
        else:
            removed_ids.append(item["id"])
            if item.get("type") == "anime" and match.get("type") == "tv":
                match["type"] = "anime"
            for k in ["anilistId", "malId", "simklId", "traktId", "tmdbId", "imdbId", "thumbnail", "description", "links", "release_status", "airing_day", "release_season", "sequel_alert", "notes", "adaptation_note", "drop_reason"]:
                if not match.get(k) and item.get(k):
                    match[k] = item[k]
            match["progress"] = max(int(match.get("progress") or 0), int(item.get("progress") or 0))
            match["total"] = max(int(match.get("total") or 0), int(item.get("total") or 0))
            match["score"] = max(int(match.get("score") or 0), int(item.get("score") or 0))
            match["rewatch_count"] = max(int(match.get("rewatch_count") or 0), int(item.get("rewatch_count") or 0))
            match["next_airing_ep"] = item.get("next_airing_ep") or match.get("next_airing_ep") or 0
            match["next_airing_at"] = item.get("next_airing_at") or match.get("next_airing_at") or 0
            match["season_year"] = item.get("season_year") or match.get("season_year") or 0
            match["is_shared"] = bool(match.get("is_shared") or item.get("is_shared"))
            match["sync_locked"] = bool(match.get("sync_locked") or item.get("sync_locked"))

            alts = set(
                [p.strip() for p in (match.get("altTitles") or "").split("|") if p.strip()]
                + [p.strip() for p in (item.get("altTitles") or "").split("|") if p.strip()]
            )
            if item.get("title") and item["title"].lower() != match.get("title", "").lower():
                alts.add(item["title"])
            match["altTitles"] = " | ".join(sorted(alts))
            match["genres"] = sorted(list(set((match.get("genres") or []) + (item.get("genres") or []))))
            match["custom_tags"] = sorted(list(set((match.get("custom_tags") or []) + (item.get("custom_tags") or []))))

    total_repairs = len(removed_ids) + repaired_types + fixed_progress
    snap_id = None
    if auto_repair and total_repairs > 0:
        snap_id = create_undo_snapshot(user_id, label="Pre-Consistency Repair")
        with DB_LOCK:
            conn = get_db_connection()
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            for rid in removed_ids:
                cur.execute("DELETE FROM media WHERE user_id = ? AND id = ?", (user_id, rid))
            for m in merged_list:
                _upsert_item_cursor(cur, user_id, m, source="repair")
            conn.commit()
            conn.close()
        log_activity_change(user_id, "CONSISTENCY_REPAIR", "", f"{total_repairs} fixes", f"Merged={len(removed_ids)}, Types={repaired_types}, Prog={fixed_progress}")

    return {
        "total_repairs": total_repairs,
        "merged_duplicates": len(removed_ids),
        "repaired_types": repaired_types,
        "fixed_progress": fixed_progress,
        "missing_covers": missing_covers,
        "snapshot_id": snap_id,
    }


def update_items_sharing(user_id, mode, status_filter=None, item_id=None, is_shared=False):
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        if mode == "single" and item_id:
            cur.execute(
                "UPDATE media SET is_shared = ? WHERE user_id = ? AND id = ?",
                (1 if is_shared else 0, user_id, item_id),
            )
        elif mode == "all":
            cur.execute("UPDATE media SET is_shared = 1 WHERE user_id = ?", (user_id,))
        elif mode == "none":
            cur.execute("UPDATE media SET is_shared = 0 WHERE user_id = ?", (user_id,))
        elif mode == "status" and status_filter:
            cur.execute(
                "UPDATE media SET is_shared = 1 WHERE user_id = ? AND status = ?",
                (user_id, status_filter),
            )
        conn.commit()
        conn.close()


# ==============================================================================
# CENTRALIZED LOCAL METADATA CATALOG CACHE (WITH SEASONAL METADATA)
# ==============================================================================
def upsert_catalog_items(items_list):
    if not items_list:
        return 0
    now_iso = datetime.now(timezone.utc).isoformat()
    with DB_LOCK:
        conn = get_db_connection()
        cur = conn.cursor()
        count = 0
        for it in items_list:
            norm_type, norm_genres = _normalize_category_and_genres(it.get("type", "anime"), _parse_json_list(it.get("genres")))
            ckey = it.get("catalog_key")
            if not ckey:
                if it.get("anilistId"):
                    ckey = f"anilist-{norm_type}-{it['anilistId']}"
                elif it.get("malId"):
                    ckey = f"mal-{norm_type}-{it['malId']}"
                elif it.get("simklId"):
                    ckey = f"simkl-{norm_type}-{it['simklId']}"
                else:
                    ckey = f"cat-{norm_type}-{_normalize_title(it.get('title'))[:40]}"
            next_at = int(it.get("next_airing_at") or 0)
            airing_day = it.get("airing_day") or ""
            if next_at > 0 and not airing_day:
                try:
                    airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
                except Exception:
                    airing_day = ""

            cur.execute("""
                INSERT OR REPLACE INTO catalog_cache (
                    catalog_key, type, anilistId, malId, simklId, traktId, tmdbId, imdbId,
                    title, altTitles, thumbnail, total, genres, description,
                    release_status, next_airing_ep, next_airing_at, airing_day,
                    release_season, season_year, mean_score, relations_json, cached_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                ckey,
                norm_type,
                int(it["anilistId"]) if it.get("anilistId") else None,
                int(it["malId"]) if it.get("malId") else None,
                int(it["simklId"]) if it.get("simklId") else None,
                int(it["traktId"]) if it.get("traktId") else None,
                int(it["tmdbId"]) if it.get("tmdbId") else None,
                it.get("imdbId"),
                it.get("title", "Untitled"),
                it.get("altTitles", ""),
                it.get("thumbnail", ""),
                int(it.get("total") or 0),
                json.dumps(norm_genres),
                it.get("description", ""),
                it.get("release_status", ""),
                int(it.get("next_airing_ep") or 0),
                next_at,
                airing_day,
                str(it.get("release_season") or "").upper(),
                int(it.get("season_year") or 0),
                int(it.get("mean_score") or 0),
                json.dumps(_parse_json_list(it.get("relations"))),
                now_iso,
            ))
            count += 1
        conn.commit()
        conn.close()
    return count


def search_local_catalog(query_str="", media_type=None, limit=24, exclude_user_id=None):
    owned_anilist, owned_mal, owned_simkl, owned_titles = set(), set(), set(), set()
    if exclude_user_id:
        user_items = get_all_items(exclude_user_id, include_archived=True, include_trashed=False)
        for ui in user_items:
            if ui.get("anilistId"):
                owned_anilist.add(int(ui["anilistId"]))
            if ui.get("malId"):
                owned_mal.add(int(ui["malId"]))
            if ui.get("simklId"):
                owned_simkl.add(int(ui["simklId"]))
            if ui.get("title"):
                owned_titles.add(_normalize_title(ui["title"]))

    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    sql = "SELECT * FROM catalog_cache WHERE 1=1"
    params = []
    if media_type and media_type != "all":
        norm_t = "tv" if media_type == "kdrama" else media_type
        sql += " AND type = ?"
        params.append(norm_t)
    if query_str and query_str.strip():
        q_like = f"%{query_str.strip().lower()}%"
        sql += " AND (LOWER(title) LIKE ? OR LOWER(altTitles) LIKE ? OR LOWER(genres) LIKE ?)"
        params.extend([q_like, q_like, q_like])
    sql += " ORDER BY CASE WHEN next_airing_at > 0 THEN 0 ELSE 1 END, mean_score DESC, season_year DESC LIMIT ?"
    params.append(int(limit) * 4 if exclude_user_id else int(limit))
    cur.execute(sql, tuple(params))
    rows = cur.fetchall()
    conn.close()

    res = []
    for r in rows:
        d = dict(r)
        if exclude_user_id:
            if d.get("anilistId") and int(d["anilistId"]) in owned_anilist:
                continue
            if d.get("malId") and int(d["malId"]) in owned_mal:
                continue
            if d.get("simklId") and int(d["simklId"]) in owned_simkl:
                continue
            if d.get("title") and _normalize_title(d["title"]) in owned_titles:
                continue
        d["genres"] = _parse_json_list(d.get("genres"))
        d["relations"] = _parse_json_list(d.get("relations_json"))
        res.append(d)
        if len(res) >= int(limit):
            break
    return res


def get_catalog_stats():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT type, COUNT(*) FROM catalog_cache GROUP BY type")
    by_type = {r[0]: r[1] for r in cur.fetchall()}
    cur.execute("SELECT MAX(cached_at) FROM catalog_cache")
    last_sync = cur.fetchone()[0]
    conn.close()
    return {
        "total": sum(by_type.values()),
        "by_type": by_type,
        "last_sync": last_sync,
    }