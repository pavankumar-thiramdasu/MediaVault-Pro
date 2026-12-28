# ==============================================================================
# MediaVault Pro v6.1 — Centralised Configuration, Argon2id & Encryption Layer
# ==============================================================================

import os
import stat
import base64
import sqlite3
import secrets
import hashlib
from cryptography.fernet import Fernet, MultiFernet, InvalidToken

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def resolve_project_path(path_val: str) -> str:
    """
    Resolves project-relative paths against BASE_DIR (the directory containing
    config.py) rather than the current working directory, while preserving
    explicit absolute path overrides.
    """
    if not path_val:
        return BASE_DIR
    expanded = os.path.expanduser(str(path_val).strip())
    if os.path.isabs(expanded):
        return os.path.abspath(expanded)
    return os.path.abspath(os.path.join(BASE_DIR, expanded))


# Load .env file from project directory if python-dotenv is installed or parse manually
_ENV_PATH = resolve_project_path(".env")
try:
    from dotenv import load_dotenv
    if os.path.isfile(_ENV_PATH):
        load_dotenv(_ENV_PATH)
    else:
        load_dotenv()
except ImportError:
    if os.path.isfile(_ENV_PATH):
        with open(_ENV_PATH, "r", encoding="utf-8") as _ef:
            for _line in _ef:
                _line = _line.strip()
                if _line and not _line.startswith("#") and "=" in _line:
                    _k, _v = _line.split("=", 1)
                    os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

# Try importing argon2-cffi; also support cryptography's OpenSSL Argon2id
try:
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
    _ARGON2_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4, hash_len=32, salt_len=16)
except ImportError:
    _ARGON2_HASHER = None
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id


class EncryptionKeyError(RuntimeError):
    """Raised when the master encryption key is missing, invalid, or cannot be persisted."""


def _resolve_timeout_seconds(sec_env: str, days_env: str, default_seconds: int) -> int:
    """
    Reads session timeout in seconds from sec_env, falling back to days_env
    (float or int days) for backward compatibility, or default_seconds.
    """
    raw_sec = os.getenv(sec_env, "").strip()
    if raw_sec:
        try:
            return max(60, int(float(raw_sec)))
        except ValueError:
            pass
    raw_days = os.getenv(days_env, "").strip()
    if raw_days:
        try:
            return max(60, int(round(float(raw_days) * 86400)))
        except ValueError:
            pass
    return default_seconds


# ==============================================================================
# CENTRALISED APPLICATION SETTINGS (PROJECT-RELATIVE BY DEFAULT)
# ==============================================================================
DATA_DIR = resolve_project_path(os.getenv("MEDIAVAULT_DATA_DIR", ""))
PORT = int(os.getenv("MEDIAVAULT_PORT", "8080"))
DB_FILE = resolve_project_path(os.getenv("MEDIAVAULT_DB_FILE", "mediavault.db"))
BACKUP_DIR = resolve_project_path(os.getenv("MEDIAVAULT_BACKUP_DIR", "backups"))
LOG_DIR = resolve_project_path(os.getenv("MEDIAVAULT_LOG_DIR", "logs"))
KEY_STORAGE_FILE = resolve_project_path(os.getenv("MEDIAVAULT_KEY_FILE", ".mediavault.key"))

SESSION_COOKIE_NAME = "mv_session"
# Restored 30-minute (1800s) idle and 7-day (604800s) absolute session defaults
SESSION_IDLE_SECONDS = _resolve_timeout_seconds(
    "MEDIAVAULT_SESSION_IDLE_SECONDS", "MEDIAVAULT_SESSION_IDLE_DAYS", 1800
)
SESSION_ABSOLUTE_SECONDS = _resolve_timeout_seconds(
    "MEDIAVAULT_SESSION_ABSOLUTE_SECONDS", "MEDIAVAULT_SESSION_ABSOLUTE_DAYS", 604800
)
SESSION_IDLE_DAYS = SESSION_IDLE_SECONDS / 86400.0
SESSION_ABSOLUTE_DAYS = SESSION_ABSOLUTE_SECONDS / 86400.0

PASSWORD_MIN_LENGTH = max(9, int(os.getenv("MEDIAVAULT_PASSWORD_MIN_LENGTH", "9")))
PASSWORD_MAX_LENGTH = int(os.getenv("MEDIAVAULT_PASSWORD_MAX_LENGTH", "128"))

# Reverse proxy and canonical host validation settings
TRUSTED_PROXY_COUNT = max(0, int(os.getenv("MEDIAVAULT_TRUSTED_PROXY_COUNT", "0")))
TRUSTED_PROXY_IPS = tuple(
    ip.strip()
    for ip in os.getenv("MEDIAVAULT_TRUSTED_PROXIES", "127.0.0.1,::1").split(",")
    if ip.strip()
)
CANONICAL_BASE_URL = os.getenv("MEDIAVAULT_CANONICAL_BASE_URL", "").strip().rstrip("/")
ALLOWED_HOSTS = tuple(
    h.strip().lower()
    for h in os.getenv("MEDIAVAULT_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
    if h.strip()
)

MAX_BODY_BYTES = 25 * 1024 * 1024  # 25 MB upload limit
ENC_PREFIX = "enc:v1:"

# Preserve existing PBKDF2 accounts without mandatory password resets
LEGACY_DEFAULT_PASSWORDS = set()


# ==============================================================================
# MASTER KEY MANAGEMENT & FERNET AUTHENTICATED ENCRYPTION AT REST
# ==============================================================================
def database_has_encrypted_values(db_path: str = None) -> bool:
    """
    Checks whether the target SQLite database already contains any 'enc:v1:'
    encrypted rows in user_settings or server_oauth_config.
    Fails closed by raising EncryptionKeyError if an existing non-empty database
    cannot be opened, read, or inspected cleanly.
    """
    target_db = resolve_project_path(db_path or DB_FILE)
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
        # Verify the file is a valid, readable SQLite database
        cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
        existing_tables = {row[0] for row in cur.fetchall()}

        for tbl in ("user_settings", "server_oauth_config"):
            if tbl in existing_tables:
                cur.execute(f"PRAGMA table_info({tbl})")
                cols = {row[1] for row in cur.fetchall()}
                if "value" not in cols:
                    raise EncryptionKeyError(
                        f"Table '{tbl}' in '{target_db}' is missing expected 'value' column."
                    )
                cur.execute(f"SELECT 1 FROM {tbl} WHERE value LIKE ? LIMIT 1", (f"{ENC_PREFIX}%",))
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
    - NEVER creates a new key if the database already contains encrypted values
      or if database inspection fails (fails closed).
    - NEVER continues with an ephemeral in-memory key if writing KEY_STORAGE_FILE fails.
    """
    env_key = os.getenv("MEDIAVAULT_MASTER_KEY", "").strip()
    if env_key:
        return _validate_fernet_key_bytes(env_key.encode("utf-8"))

    target_key_file = resolve_project_path(key_file or KEY_STORAGE_FILE)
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

    if database_has_encrypted_values(db_path or DB_FILE):
        raise EncryptionKeyError(
            f"CRITICAL: Database '{db_path or DB_FILE}' already contains encrypted values ({ENC_PREFIX}*), "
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
    if text.startswith(ENC_PREFIX):
        return text
    token = get_fernet().encrypt(text.encode("utf-8")).decode("utf-8")
    return f"{ENC_PREFIX}{token}"


def decrypt_secret(stored_val: str) -> str:
    """
    Decrypts an enc:v1: value from SQLite.
    - If the value is legacy plaintext (prior to migration), returns it as-is.
    - If decryption fails (InvalidToken / wrong key), raises EncryptionKeyError
      rather than silently returning an empty string.
    """
    if not stored_val:
        return ""
    text = str(stored_val)
    if not text.startswith(ENC_PREFIX):
        return text
    cipher_part = text[len(ENC_PREFIX):]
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
    if not text.startswith(ENC_PREFIX):
        return encrypt_secret(text)
    cipher_part = text[len(ENC_PREFIX):]
    try:
        rotated = get_fernet().rotate(cipher_part.encode("utf-8")).decode("utf-8")
        return f"{ENC_PREFIX}{rotated}"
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
    """
    Exports a verified backup copy of the active master encryption key to backup_key_path.
    Store this key backup in a secure location separate from the encrypted database backups.
    """
    raw_key = _load_or_create_master_key()
    target = resolve_project_path(backup_key_path)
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
    """
    Restores the master key from a backup file into KEY_STORAGE_FILE after validating format.
    """
    src = resolve_project_path(backup_key_path)
    if not os.path.isfile(src):
        raise EncryptionKeyError(f"Backup key file not found: {src}")
    with open(src, "rb") as bf:
        raw_key = _validate_fernet_key_bytes(bf.read().strip())
    dest = resolve_project_path(target_key_file or KEY_STORAGE_FILE)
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


# ==============================================================================
# PASSWORD POLICY (9–128 CHARS) & ARGON2ID HASHING (WITH LEGACY PBKDF2 UPGRADE)
# ==============================================================================
def validate_password_strength(password: str):
    """
    Enforces a consistent password policy (9–128 characters, supports spaces
    and long passphrases, no arbitrary composition rules).
    Returns (ok: bool, error_message: str | None).
    """
    if not isinstance(password, str):
        return False, "Password is required."
    if len(password) < PASSWORD_MIN_LENGTH:
        return False, f"Password must be at least {PASSWORD_MIN_LENGTH} characters long."
    if len(password) > PASSWORD_MAX_LENGTH:
        return False, f"Password must not exceed {PASSWORD_MAX_LENGTH} characters."
    return True, None


def hash_password_argon2id(password: str) -> str:
    """Hashes a password using Argon2id and returns a standard PHC string ($argon2id$...)."""
    if _ARGON2_HASHER is not None:
        return _ARGON2_HASHER.hash(password)
    salt = secrets.token_bytes(16)
    kdf = Argon2id(salt=salt, length=32, iterations=3, lanes=4, memory_cost=65536)
    digest = kdf.derive(password.encode("utf-8"))
    b64_salt = base64.b64encode(salt).rstrip(b"=").decode("ascii")
    b64_hash = base64.b64encode(digest).rstrip(b"=").decode("ascii")
    return f"$argon2id$v=19$m=65536,t=3,p=4${b64_salt}${b64_hash}"


def hash_password_legacy_pbkdf2(password: str, salt: str = None):
    """Legacy PBKDF2-HMAC-SHA256 helper retained strictly for verifying pre-v6.0 accounts."""
    if not salt:
        salt = secrets.token_hex(16)
    pw_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000
    ).hex()
    return pw_hash, salt


def verify_and_check_upgrade_password(password: str, stored_hash: str, stored_salt: str = ""):
    """
    Verifies a user's password against either an Argon2id PHC hash OR a legacy
    PBKDF2-HMAC-SHA256 (hash, salt) pair.
    Returns (is_valid: bool, needs_rehash_to_argon2id: bool).
    """
    if not password or not stored_hash:
        return False, False

    if stored_hash.startswith("$argon2id$"):
        if _ARGON2_HASHER is not None:
            try:
                _ARGON2_HASHER.verify(stored_hash, password)
                return True, _ARGON2_HASHER.check_needs_rehash(stored_hash)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                return False, False
        else:
            try:
                parts = stored_hash.split("$")
                params_str = parts[3]
                params = dict(kv.split("=") for kv in params_str.split(","))
                salt_b64 = parts[4] + ("=" * (-len(parts[4]) % 4))
                hash_b64 = parts[5] + ("=" * (-len(parts[5]) % 4))
                salt_bytes = base64.b64decode(salt_b64)
                expected_bytes = base64.b64decode(hash_b64)
                kdf = Argon2id(
                    salt=salt_bytes,
                    length=len(expected_bytes),
                    iterations=int(params.get("t", 3)),
                    lanes=int(params.get("p", 4)),
                    memory_cost=int(params.get("m", 65536)),
                )
                derived = kdf.derive(password.encode("utf-8"))
                return secrets.compare_digest(derived, expected_bytes), False
            except Exception:
                return False, False

    # Legacy PBKDF2-HMAC-SHA256 verification -> signals needs_rehash_to_argon2id = True
    legacy_calc, _ = hash_password_legacy_pbkdf2(password, stored_salt)
    if secrets.compare_digest(legacy_calc, stored_hash):
        return True, True
    return False, False