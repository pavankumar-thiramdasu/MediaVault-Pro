# ==============================================================================
# MediaVault Pro v7.1 — Schema Initialization, Safe Migrations & Indexes
# (database/migrations.py)
# ==============================================================================
# - Creates a verified encrypted backup (.db.enc) before running schema upgrades
#   on an existing database.
# - Automatically adds v7.0/v7.1 columns and tables via safe idempotent
#   migrations on startup.
# - Creates `consumption_log` (Activity Heatmap & Yearly Wrapped),
#   `link_discovery_cache` (Auto-Link Finder cache), `media_rich_details`
#   (lazy-loaded AniList/MAL detail cache), and `collections` /
#   `collection_items` (Custom Collections) with ON DELETE CASCADE foreign keys.
# - Creates composite B-Tree indexes for fast vault filtering and analytics.
# ==============================================================================

import os
import json
import sqlite3
import secrets
from datetime import datetime, timezone

import config
from security.encryption import is_sensitive_key, encrypt_secret
from security.passwords import hash_password
from database.connection import DB_LOCK, get_db_connection
from database.repositories.oauth import DEFAULT_SERVER_OAUTH
from database.repositories.backups import verify_sqlite_file, create_rolling_backup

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
            mangabaka_id INTEGER,
            mangaupdates_id INTEGER,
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
            manual_hiatus INTEGER DEFAULT 0,
            latest_released INTEGER DEFAULT 0,
            release_checked_at TEXT DEFAULT '',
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
            mu_enriched_at TEXT DEFAULT '',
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
    "consumption_log": """
        CREATE TABLE consumption_log__v6_new (
            user_id TEXT NOT NULL,
            log_date TEXT NOT NULL,
            media_type TEXT NOT NULL,
            units_added INTEGER DEFAULT 0,
            PRIMARY KEY (user_id, log_date, media_type),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "link_discovery_cache": """
        CREATE TABLE link_discovery_cache__v6_new (
            user_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            site_id TEXT NOT NULL,
            status TEXT NOT NULL,
            found_url TEXT DEFAULT '',
            checked_at TEXT NOT NULL,
            PRIMARY KEY (user_id, item_id, site_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "media_rich_details": """
        CREATE TABLE media_rich_details__v6_new (
            user_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'anilist',
            details_json TEXT NOT NULL DEFAULT '{}',
            fetched_at TEXT NOT NULL,
            PRIMARY KEY (user_id, item_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "collections": """
        CREATE TABLE collections__v6_new (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            icon TEXT DEFAULT 'folder',
            color TEXT DEFAULT 'indigo',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        )
    """,
    "collection_items": """
        CREATE TABLE collection_items__v6_new (
            user_id TEXT NOT NULL,
            collection_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            added_at TEXT NOT NULL,
            PRIMARY KEY (user_id, collection_id, item_id),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
            FOREIGN KEY (collection_id) REFERENCES collections(id) ON DELETE CASCADE
        )
    """,
}


def _parse_json_list_local(raw_val):
    if isinstance(raw_val, list):
        return raw_val
    if not raw_val:
        return []
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _table_has_valid_user_cascade_fk(cur: sqlite3.Cursor, tbl_name: str) -> bool:
    """
    Verifies that tbl_name has a FOREIGN KEY on user_id referencing users(id)
    with explicit ON DELETE CASCADE behavior.
    """
    cur.execute(f"PRAGMA foreign_key_list({tbl_name})")
    fks = cur.fetchall()
    return any(
        str(fk[2]).lower() == "users"
        and str(fk[3]).lower() == "user_id"
        and str(fk[4] or "id").lower() == "id"
        and str(fk[6]).upper() == "CASCADE"
        for fk in fks
    )


def _database_needs_v6_migration(target_db: str) -> bool:
    """
    Inspects an existing SQLite database before any schema modifications to
    determine whether a pre-migration encrypted backup is required.
    """
    with get_db_connection(target_db) as conn:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing_tables = {r[0] for r in cur.fetchall()}
        if not existing_tables:
            return False

        if "schema_migrations" not in existing_tables:
            return True

        cur.execute(
            "SELECT version FROM schema_migrations WHERE version IN ('6.0', '6.1', '6.2', '6.3', '6.4', '7.0', '7.1')"
        )
        versions = {r[0] for r in cur.fetchall()}
        if "7.1" not in versions:
            return True

        for tbl_name in _V6_USER_FK_TABLE_SCHEMAS:
            if tbl_name not in existing_tables:
                return True
            if not _table_has_valid_user_cascade_fk(cur, tbl_name):
                return True

        return False


def _rebuild_v5_tables_without_foreign_keys(conn: sqlite3.Connection) -> list:
    """
    Rebuilds any user-scoped table that is missing FOREIGN KEY (user_id)
    REFERENCES users(id) ON DELETE CASCADE while preserving all original
    columns, data, and orphaned user records.
    """
    cur = conn.cursor()
    rebuilt_tables = []

    for tbl_name in _V6_USER_FK_TABLE_SCHEMAS:
        if _table_has_valid_user_cascade_fk(cur, tbl_name):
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
                old_col_rows = cur.fetchall()
                old_cols = [r[1] for r in old_col_rows]

                cur.execute(f"PRAGMA table_info({new_tbl})")
                new_cols = [r[1] for r in cur.fetchall()]

                for col_row in old_col_rows:
                    col_name = col_row[1]
                    col_type = col_row[2] or "TEXT"
                    col_dflt = col_row[4]
                    if col_name not in new_cols:
                        dflt_clause = f" DEFAULT {col_dflt}" if col_dflt is not None else ""
                        cur.execute(f"ALTER TABLE {new_tbl} ADD COLUMN {col_name} {col_type}{dflt_clause}")
                        new_cols.append(col_name)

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


def init_sqlite_db():
    """
    Initializes SQLite tables, enforces a verified encrypted backup before
    migrating legacy databases, safely adds v7.0/v7.1 columns and tables,
    encrypts plaintext OAuth secrets at rest, and creates B-tree indexes.
    """
    with DB_LOCK:
        target_db = config.resolve_project_path(config.DB_FILE)
        db_existed = os.path.isfile(target_db) and os.path.getsize(target_db) > 0

        if db_existed and _database_needs_v6_migration(target_db):
            backup_path = create_rolling_backup(
                max_backups=10, label="pre_v7_upgrade", encrypt=True
            )
            if not backup_path:
                raise RuntimeError(
                    "CRITICAL: Pre-migration encrypted backup failed (returned None). "
                    "Aborting database migration to protect existing data."
                )
            ok_bak, verify_msg = verify_sqlite_file(backup_path)
            if not ok_bak:
                raise RuntimeError(
                    f"CRITICAL: Pre-migration backup verification failed ({verify_msg}). "
                    "Aborting database migration to protect existing data."
                )

        with get_db_connection(target_db) as conn:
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
            for ucol, utype in [
                ("salt", "TEXT DEFAULT ''"),
                ("role", "TEXT DEFAULT 'user'"),
                ("is_locked", "INTEGER DEFAULT 0"),
                ("failed_attempts", "INTEGER DEFAULT 0"),
                ("locked_until", "TEXT DEFAULT ''"),
                ("share_list", "INTEGER DEFAULT 0"),
                ("created_at", "TEXT"),
            ]:
                if ucol not in user_cols:
                    cur.execute(f"ALTER TABLE users ADD COLUMN {ucol} {utype}")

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
                ("expires_at", "TEXT DEFAULT ''"),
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
                stored_v = encrypt_secret(v) if (is_sensitive_key(k) and v) else v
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
                    mangabaka_id INTEGER,
                    mangaupdates_id INTEGER,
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
                    manual_hiatus INTEGER DEFAULT 0,
                    latest_released INTEGER DEFAULT 0,
                    release_checked_at TEXT DEFAULT '',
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
                    mu_enriched_at TEXT DEFAULT '',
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
                ("mangabaka_id", "INTEGER"),
                ("mangaupdates_id", "INTEGER"),
                ("progress_unit", "TEXT DEFAULT ''"),
                ("score", "INTEGER DEFAULT 0"),
                ("notes", "TEXT DEFAULT ''"),
                ("custom_tags", "TEXT DEFAULT '[]'"),
                ("release_status", "TEXT DEFAULT ''"),
                ("manual_hiatus", "INTEGER DEFAULT 0"),
                ("latest_released", "INTEGER DEFAULT 0"),
                ("release_checked_at", "TEXT DEFAULT ''"),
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
                ("mu_enriched_at", "TEXT DEFAULT ''"),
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
                    mangabaka_id INTEGER,
                    mangaupdates_id INTEGER,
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
            for c_col, c_type in [
                ("release_season", "TEXT DEFAULT ''"),
                ("mangabaka_id", "INTEGER"),
                ("mangaupdates_id", "INTEGER"),
            ]:
                if c_col not in cat_cols:
                    cur.execute(f"ALTER TABLE catalog_cache ADD COLUMN {c_col} {c_type}")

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
            cur.execute("""
                CREATE TABLE IF NOT EXISTS consumption_log (
                    user_id TEXT NOT NULL,
                    log_date TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    units_added INTEGER DEFAULT 0,
                    PRIMARY KEY (user_id, log_date, media_type),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS link_discovery_cache (
                    user_id TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    site_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    found_url TEXT DEFAULT '',
                    checked_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, item_id, site_id),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS media_rich_details (
                    user_id TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'anilist',
                    details_json TEXT NOT NULL DEFAULT '{}',
                    fetched_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, item_id),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS collections (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    icon TEXT DEFAULT 'folder',
                    color TEXT DEFAULT 'indigo',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS collection_items (
                    user_id TEXT NOT NULL,
                    collection_id TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    added_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, collection_id, item_id),
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                    FOREIGN KEY (collection_id) REFERENCES collections(id) ON DELETE CASCADE
                )
            """)

            _rebuild_v5_tables_without_foreign_keys(conn)
            cur = conn.cursor()

            indexes = [
                "CREATE INDEX IF NOT EXISTS idx_media_user_type_status ON media (user_id, type, is_trashed, is_archived, status)",
                "CREATE INDEX IF NOT EXISTS idx_media_user_shared ON media (user_id, is_shared, is_trashed)",
                "CREATE INDEX IF NOT EXISTS idx_media_anilist ON media (user_id, anilistId)",
                "CREATE INDEX IF NOT EXISTS idx_media_mal ON media (user_id, malId)",
                "CREATE INDEX IF NOT EXISTS idx_media_mangabaka ON media (user_id, mangabaka_id)",
                "CREATE INDEX IF NOT EXISTS idx_media_mangaupdates ON media (user_id, mangaupdates_id)",
                "CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id)",
                "CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions (expires_at)",
                "CREATE INDEX IF NOT EXISTS idx_notif_user_created ON user_notifications (user_id, created_at DESC)",
                "CREATE INDEX IF NOT EXISTS idx_history_user_id ON activity_history (user_id, id DESC)",
                "CREATE INDEX IF NOT EXISTS idx_undo_user_created ON undo_snapshots (user_id, created_at DESC)",
                "CREATE INDEX IF NOT EXISTS idx_catalog_type_score ON catalog_cache (type, next_airing_at DESC, mean_score DESC)",
                "CREATE INDEX IF NOT EXISTS idx_oauth_states_expires ON oauth_states (expires_at)",
                "CREATE INDEX IF NOT EXISTS idx_consumption_user_date ON consumption_log (user_id, log_date DESC)",
                "CREATE INDEX IF NOT EXISTS idx_link_cache_user_item ON link_discovery_cache (user_id, item_id, checked_at)",
                "CREATE INDEX IF NOT EXISTS idx_rich_details_user_item ON media_rich_details (user_id, item_id, fetched_at)",
                "CREATE INDEX IF NOT EXISTS idx_collections_user ON collections (user_id, name)",
                "CREATE INDEX IF NOT EXISTS idx_collection_items_coll ON collection_items (user_id, collection_id)",
                "CREATE INDEX IF NOT EXISTS idx_collection_items_item ON collection_items (user_id, item_id)",
            ]
            for idx_sql in indexes:
                cur.execute(idx_sql)

            enc_prefix = getattr(config, "ENC_PREFIX", "enc:v1:")
            cur.execute("SELECT user_id, key, value FROM user_settings")
            for uid, k, v in cur.fetchall():
                if v and is_sensitive_key(k) and not str(v).startswith(enc_prefix):
                    cur.execute(
                        "UPDATE user_settings SET value = ? WHERE user_id = ? AND key = ?",
                        (encrypt_secret(v), uid, k),
                    )

            cur.execute("SELECT key, value FROM server_oauth_config")
            for k, v in cur.fetchall():
                if v and is_sensitive_key(k) and not str(v).startswith(enc_prefix):
                    cur.execute(
                        "UPDATE server_oauth_config SET value = ? WHERE key = ?",
                        (encrypt_secret(v), k),
                    )

            cur.execute("SELECT user_id, id, genres FROM media WHERE type = 'kdrama'")
            for uid, iid, g_raw in cur.fetchall():
                g_list = _parse_json_list_local(g_raw)
                if "K-Drama" not in g_list:
                    g_list.insert(0, "K-Drama")
                cur.execute(
                    "UPDATE media SET type = 'tv', genres = ? WHERE user_id = ? AND id = ?",
                    (json.dumps(g_list), uid, iid),
                )

            cur.execute("SELECT catalog_key, genres FROM catalog_cache WHERE type = 'kdrama'")
            for ckey, g_raw in cur.fetchall():
                g_list = _parse_json_list_local(g_raw)
                if "K-Drama" not in g_list:
                    g_list.insert(0, "K-Drama")
                cur.execute(
                    "UPDATE catalog_cache SET type = 'tv', genres = ? WHERE catalog_key = ?",
                    (json.dumps(g_list), ckey),
                )

            now_iso = datetime.now(timezone.utc).isoformat()
            for ver in ("6.0", "6.1", "6.2", "6.3", "6.4", "7.0", "7.1"):
                cur.execute(
                    "INSERT OR REPLACE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (ver, now_iso),
                )
            conn.commit()


def explain_query_plans():
    """Validates that SQLite uses composite B-tree indexes for primary queries."""
    plans = {}
    with DB_LOCK:
        with get_db_connection() as conn:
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
    return plans