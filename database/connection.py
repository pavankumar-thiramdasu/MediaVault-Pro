# ==============================================================================
# MediaVault Pro v6.2 — Auto-Closing SQLite WAL Connection & Secret Redaction
# ==============================================================================
# [STUDY NOTE]:
# - `_AutoClosingSQLiteConnection` guarantees that `with get_db_connection() as conn:`
#   both commits/rolls back AND closes the SQLite file handle on exit, preventing
#   Windows [WinError 32] file locks and unclosed connection leaks[cite: 20].
# - Enables WAL (Write-Ahead Logging) and `PRAGMA foreign_keys=ON` on every connection[cite: 6, 20].
# - `redact_secrets()` strips Bearer tokens, passwords, cookies, and `enc:v1:`
#   ciphertexts before anything is written to error or audit logs[cite: 6].
# ==============================================================================

import os
import re
import sqlite3
import threading

import config

DB_LOCK = threading.RLock()
ERROR_LOG_FILE = os.path.join(config.LOG_DIR, "mediavault_errors.log")


class _AutoClosingSQLiteConnection(sqlite3.Connection):
    """
    Ensures `with get_db_connection() as conn:` both commits/rolls back
    AND closes the file handle immediately upon exiting the `with` block[cite: 20].
    """
    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            return super().__exit__(exc_type, exc_val, exc_tb)
        finally:
            try:
                self.close()
            except Exception:
                pass


def get_db_connection(db_path: str = None, timeout: float = 15.0) -> sqlite3.Connection:
    """
    Opens a SQLite connection with WAL mode, 15s busy timeout, sqlite3.Row
    factory, and foreign keys enabled[cite: 6, 20].
    """
    target = config.resolve_project_path(db_path or config.DB_FILE)
    conn = sqlite3.connect(
        target,
        timeout=timeout,
        factory=_AutoClosingSQLiteConnection,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


# ==============================================================================
# SECRET REDACTION HELPER FOR LOGS & ERROR MESSAGES
# ==============================================================================
_SECRET_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(
        r'("(?:access_token|refresh_token|client_secret|password|new_password|token|secret|csrf_token)"\s*:\s*")[^"]+(")',
        re.IGNORECASE,
    ),
    re.compile(
        r"((?:access_token|refresh_token|client_secret|password|session|code|state)=)[^&\s]+",
        re.IGNORECASE,
    ),
    re.compile(r"(mv_session=)[^;\s]+", re.IGNORECASE),
    re.compile(r"(enc:v1:)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
]


def redact_secrets(text) -> str:
    """Strips OAuth tokens, cookies, passwords, encrypted blobs, and secrets from logs[cite: 6]."""
    if not text:
        return ""
    cleaned = str(text)
    cleaned = _SECRET_PATTERNS[0].sub(r"\1[REDACTED_TOKEN]", cleaned)
    cleaned = _SECRET_PATTERNS[1].sub(r"\1[REDACTED]\2", cleaned)
    cleaned = _SECRET_PATTERNS[2].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[3].sub(r"\1[REDACTED_COOKIE]", cleaned)
    cleaned = _SECRET_PATTERNS[4].sub(r"\1[REDACTED_CIPHER]", cleaned)
    return cleaned