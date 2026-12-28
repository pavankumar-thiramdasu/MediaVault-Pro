# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Centralised Configuration & Path Resolution
# ==============================================================================
# [STUDY NOTE]:
# - Keeps all environment variables, timeouts, and file paths in one place.
# - Preserves a baseline snapshot (_BASELINE_CONFIG) so automated tests can
#   override paths per test and restore defaults cleanly.
# ==============================================================================

import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def resolve_project_path(path_val: str) -> str:
    """
    Resolves project-relative paths against BASE_DIR rather than the current
    working directory, while preserving explicit absolute path overrides.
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


def _resolve_timeout_seconds(sec_env: str, days_env: str, default_seconds: int) -> int:
    """
    Reads session timeout in seconds from sec_env, falling back to days_env
    (float or int days) or default_seconds.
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
LEGACY_DEFAULT_PASSWORDS = set()

_CONFIG_KEYS = (
    "DB_FILE",
    "BACKUP_DIR",
    "LOG_DIR",
    "KEY_STORAGE_FILE",
    "SESSION_IDLE_SECONDS",
    "SESSION_ABSOLUTE_SECONDS",
    "SESSION_IDLE_DAYS",
    "SESSION_ABSOLUTE_DAYS",
    "TRUSTED_PROXY_COUNT",
    "TRUSTED_PROXY_IPS",
    "CANONICAL_BASE_URL",
    "ALLOWED_HOSTS",
)
_BASELINE_CONFIG = {k: globals()[k] for k in _CONFIG_KEYS}


def apply_config_mapping(cfg_map: dict):
    """Applies runtime/test configuration overrides onto the config module."""
    for k, v in (cfg_map or {}).items():
        globals()[k] = v


def restore_baseline_config():
    """Restores module-level config attributes to their initial baseline values."""
    apply_config_mapping(_BASELINE_CONFIG)


# Re-export security primitives for full backward compatibility with existing imports
from security.encryption import (  # noqa: E402, F401
    EncryptionKeyError,
    database_has_encrypted_values,
    _load_or_create_master_key,
    get_fernet,
    encrypt_secret,
    decrypt_secret,
    rotate_secret_ciphertext,
    rotate_encrypted_bytes,
    export_master_key_backup,
    restore_master_key_from_backup,
    encrypt_bytes,
    decrypt_bytes,
)
from security.passwords import (  # noqa: E402, F401
    validate_password_strength,
    hash_password_argon2id,
    hash_password_legacy_pbkdf2,
    verify_and_check_upgrade_password,
)