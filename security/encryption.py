# ==============================================================================
# MediaVault Pro v6.2 — MultiFernet Encryption at Rest & Key Rotation Layer
# ==============================================================================
# [STUDY NOTE]:
# - Encrypts OAuth tokens, client secrets, and .db.enc backup archives using
#   Fernet (AES-128-CBC + HMAC-SHA256).
# - Supports MultiFernet key rotation via MEDIAVAULT_MASTER_KEY and
#   MEDIAVAULT_PREVIOUS_KEYS without losing access to older encrypted data.
# - Fails closed if a database already has encrypted values (`enc:v1:*`) and the
#   key file is missing, preventing accidental key overwrite.
# ==============================================================================

import os
import stat
import sqlite3
from cryptography.fernet import Fernet, MultiFernet, InvalidToken

import config

_SENSITIVE_SETTING_KEYS = {
    "mal_access_token",
    "mal_refresh_token",
    "anilist_access_token",
    "anilist_refresh_token",
    "simkl_access_token",
    "simkl_refresh_token",
    "trakt_access_token",
    "trakt_refresh_token",
    "mal_client_secret",
    "anilist_client_secret",
    "simkl_client_secret",
    "trakt_client_secret",
}


class EncryptionKeyError(RuntimeError):
    """Raised when the master encryption key is missing, invalid, or cannot be persisted."""


def is_sensitive_key(key_name: str) -> bool:
    """Returns True if a setting key holds a token, secret, or password."""
    k = str(key_name or "").lower()
    return k in _SENSITIVE_SETTING_KEYS or "token" in k or "secret" in k or "password" in k


# Alias for internal backward compatibility
_is_sensitive_key = is_sensitive_key


def database_has_encrypted_values(db_path: str = None) -> bool:
    """
    Checks whether the target SQLite database already contains any 'enc:v1:'
    encrypted rows in user_settings or server_oauth_config.
    Fails closed by raising EncryptionKeyError if an existing non-empty database
    cannot be opened, read, or inspected cleanly.
    """
    target_db = config.resolve_project_path(db_path or config.DB_FILE)
    if not os.path.exists(target_db):
        return False
    try:
        if os.path.isdir(target_db):
            raise EncryptionKeyError(f"Database path '{target_db}' is a directory, not a file.")
        db_size = os.path.getsize(target_db)
    except OSError as exc:
        raise EncryptionKeyError(
            f"Cannot stat database file '{target_db}' during encryption inspection: {exc}"
        ) from exc

    if db_size == 0:
        return False

    conn = None
    try:
        conn = sqlite3.connect(target_db, timeout=5.0)
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing_tables = {row[0] for row in cur.fetchall()}

        enc_prefix = getattr(config, "ENC_PREFIX", "enc:v1:")
        for tbl in ("user_settings", "server_oauth_config"):
            if tbl in existing_tables:
                cur.execute(f"PRAGMA table_info({tbl})")
                cols = {row[1] for row in cur.fetchall()}
                if "value" not in cols:
                    raise EncryptionKeyError(
                        f"Table '{tbl}' in '{target_db}' is missing expected 'value' column."
                    )
                cur.execute(f"SELECT 1 FROM {tbl} WHERE value LIKE ? LIMIT 1", (f"{enc_prefix}%",))
                if cur.fetchone():
                    return True
        return False
    except EncryptionKeyError:
        raise
    except Exception as exc:
        raise EncryptionKeyError(
            f"CRITICAL: Unable to inspect existing database '{target_db}' for encrypted secrets: {exc}. "
            "Failing closed and refusing to generate a replacement master key."
        ) from exc
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass


def _validate_fernet_key_bytes(raw_key: bytes) -> bytes:
    try:
        Fernet(raw_key)
        return raw_key
    except Exception as exc:
        raise EncryptionKeyError(
            "Invalid Fernet master key format. Must be 32 url-safe base64-encoded bytes."
        ) from exc


def _load_or_create_master_key(db_path: str = None, key_file: str = None) -> bytes:
    """
    Loads the Fernet master key from MEDIAVAULT_MASTER_KEY in the environment,
    or from KEY_STORAGE_FILE on disk (outside SQLite).
    - NEVER creates a new key if the database already contains encrypted values.
    - NEVER continues with an ephemeral in-memory key if writing KEY_STORAGE_FILE fails.
    """
    env_key = os.getenv("MEDIAVAULT_MASTER_KEY", "").strip()
    if env_key:
        return _validate_fernet_key_bytes(env_key.encode("utf-8"))

    target_key_file = config.resolve_project_path(key_file or config.KEY_STORAGE_FILE)
    if os.path.isfile(target_key_file):
        try:
            with open(target_key_file, "rb") as kf:
                raw = kf.read().strip()
            if raw:
                return _validate_fernet_key_bytes(raw)
        except EncryptionKeyError:
            raise
        except OSError as exc:
            raise EncryptionKeyError(
                f"Cannot read master key file '{target_key_file}': {exc}"
            ) from exc

    enc_prefix = getattr(config, "ENC_PREFIX", "enc:v1:")
    if database_has_encrypted_values(db_path or config.DB_FILE):
        raise EncryptionKeyError(
            f"CRITICAL: Database '{db_path or config.DB_FILE}' already contains encrypted values ({enc_prefix}*), "
            f"but the master encryption key was not found in MEDIAVAULT_MASTER_KEY or '{target_key_file}'. "
            "Refusing to generate a replacement key to prevent permanent data loss. "
            "Recovery: restore your backed-up '.mediavault.key' file or set MEDIAVAULT_MASTER_KEY in .env."
        )

    new_key = Fernet.generate_key()
    try:
        key_dir = os.path.dirname(target_key_file)
        if key_dir:
            os.makedirs(key_dir, exist_ok=True)
        with open(target_key_file, "wb") as kf:
            kf.write(new_key)
            kf.flush()
            os.fsync(kf.fileno())
        if os.name != "nt":
            os.chmod(target_key_file, stat.S_IRUSR | stat.S_IWUSR)
    except OSError as exc:
        raise EncryptionKeyError(
            f"Failed to persist newly generated master key to '{target_key_file}': {exc}. "
            "Refusing to continue with an ephemeral in-memory key."
        ) from exc

    return new_key


def get_fernet(db_path: str = None, key_file: str = None) -> MultiFernet:
    """
    Returns a MultiFernet instance supporting the current master key plus any
    comma-separated MEDIAVAULT_PREVIOUS_KEYS for seamless key rotation.
    """
    primary = Fernet(_load_or_create_master_key(db_path=db_path, key_file=key_file))
    fernets = [primary]
    prev_raw = os.getenv("MEDIAVAULT_PREVIOUS_KEYS", "").strip()
    if prev_raw:
        for pk in prev_raw.split(","):
            pk = pk.strip()
            if pk:
                fernets.append(Fernet(_validate_fernet_key_bytes(pk.encode("utf-8"))))
    return MultiFernet(fernets)


def encrypt_secret(plaintext: str) -> str:
    """Encrypts a sensitive token or client secret for storage at rest in SQLite."""
    if not plaintext:
        return ""
    text = str(plaintext)
    enc_prefix = getattr(config, "ENC_PREFIX", "enc:v1:")
    if text.startswith(enc_prefix):
        return text
    token = get_fernet().encrypt(text.encode("utf-8")).decode("utf-8")
    return f"{enc_prefix}{token}"


def decrypt_secret(stored_val: str) -> str:
    """
    Decrypts an enc:v1: value from SQLite.
    - If the value is legacy plaintext, returns it as-is.
    - If decryption fails (InvalidToken), raises EncryptionKeyError.
    """
    if not stored_val:
        return ""
    text = str(stored_val)
    enc_prefix = getattr(config, "ENC_PREFIX", "enc:v1:")
    if not text.startswith(enc_prefix):
        return text
    cipher_part = text[len(enc_prefix):]
    try:
        return get_fernet().decrypt(cipher_part.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise EncryptionKeyError(
            "Decryption failed for stored secret (InvalidToken). "
            "Ensure MEDIAVAULT_MASTER_KEY / .mediavault.key matches the key used to encrypt the database, "
            "or supply the previous key in MEDIAVAULT_PREVIOUS_KEYS."
        ) from exc


def rotate_secret_ciphertext(stored_val: str) -> str:
    """
    Re-encrypts an 'enc:v1:' ciphertext under the primary key in MultiFernet
    using MultiFernet.rotate() without exposing plaintext outside memory.
    """
    if not stored_val:
        return ""
    text = str(stored_val)
    enc_prefix = getattr(config, "ENC_PREFIX", "enc:v1:")
    if not text.startswith(enc_prefix):
        return encrypt_secret(text)
    cipher_part = text[len(enc_prefix):]
    try:
        rotated = get_fernet().rotate(cipher_part.encode("utf-8")).decode("utf-8")
        return f"{enc_prefix}{rotated}"
    except InvalidToken as exc:
        raise EncryptionKeyError(
            "Cannot rotate encrypted value: none of the configured keys in MultiFernet could decrypt it."
        ) from exc


def rotate_encrypted_bytes(enc_bytes: bytes) -> bytes:
    """
    Re-encrypts an encrypted binary payload (such as a .db.enc backup archive)
    under the primary key in MultiFernet.
    """
    if not enc_bytes:
        raise EncryptionKeyError("Cannot rotate empty encrypted backup payload.")
    try:
        return get_fernet().rotate(enc_bytes)
    except InvalidToken as exc:
        raise EncryptionKeyError(
            "Cannot rotate encrypted backup (.db.enc): none of the configured keys in MultiFernet could decrypt it."
        ) from exc


def export_master_key_backup(backup_key_path: str) -> str:
    """Exports a verified backup copy of the active master encryption key."""
    raw_key = _load_or_create_master_key()
    target = config.resolve_project_path(backup_key_path)
    target_dir = os.path.dirname(target)
    if target_dir:
        os.makedirs(target_dir, exist_ok=True)
    with open(target, "wb") as bf:
        bf.write(raw_key)
        bf.flush()
        os.fsync(bf.fileno())
    if os.name != "nt":
        os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    return target


def restore_master_key_from_backup(backup_key_path: str, target_key_file: str = None) -> bytes:
    """Restores the master key from a backup file into KEY_STORAGE_FILE after validating format."""
    src = config.resolve_project_path(backup_key_path)
    if not os.path.isfile(src):
        raise EncryptionKeyError(f"Backup key file not found: {src}")
    with open(src, "rb") as bf:
        raw_key = _validate_fernet_key_bytes(bf.read().strip())
    dest = config.resolve_project_path(target_key_file or config.KEY_STORAGE_FILE)
    dest_dir = os.path.dirname(dest)
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)
    with open(dest, "wb") as kf:
        kf.write(raw_key)
        kf.flush()
        os.fsync(kf.fileno())
    if os.name != "nt":
        os.chmod(dest, stat.S_IRUSR | stat.S_IWUSR)
    return raw_key


def encrypt_bytes(raw_bytes: bytes) -> bytes:
    """Encrypts raw binary data (such as SQLite .db.enc backup files)."""
    return get_fernet().encrypt(raw_bytes)


def decrypt_bytes(enc_bytes: bytes) -> bytes:
    """Decrypts raw binary data from an encrypted .db.enc backup file."""
    try:
        return get_fernet().decrypt(enc_bytes)
    except InvalidToken as exc:
        raise EncryptionKeyError(
            "Failed to decrypt backup archive (.db.enc): invalid master key or corrupted ciphertext."
        ) from exc