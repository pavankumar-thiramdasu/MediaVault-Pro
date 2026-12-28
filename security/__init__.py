# ==============================================================================
# MediaVault Pro v6.2 — Security Package Exports (security/__init__.py)
# ==============================================================================

from security.passwords import (
    validate_password_strength,
    hash_password_argon2id,
    hash_password,
    hash_password_legacy_pbkdf2,
    verify_and_check_upgrade_password,
)
from security.encryption import (
    EncryptionKeyError,
    is_sensitive_key,
    database_has_encrypted_values,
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
from security.rate_limit import (
    MAX_THROTTLE_ATTEMPTS,
    THROTTLE_BASE_SECONDS,
    is_throttled,
    check_and_update_throttle,
)
from security.sessions import (
    get_session_idle_seconds,
    get_session_absolute_seconds,
    create_session_record,
    get_user_by_session,
    revoke_session,
    revoke_all_user_sessions,
    invalidate_session_cache,
    set_session_cookie,
    clear_session_cookie,
)
from security.csrf import (
    verify_csrf_token,
    extract_hostname,
    is_trusted_proxy_request,
    is_https_request,
    is_allowed_host_header,
    get_request_base_url,
)

__all__ = [
    "validate_password_strength",
    "hash_password_argon2id",
    "hash_password",
    "hash_password_legacy_pbkdf2",
    "verify_and_check_upgrade_password",
    "EncryptionKeyError",
    "is_sensitive_key",
    "database_has_encrypted_values",
    "get_fernet",
    "encrypt_secret",
    "decrypt_secret",
    "rotate_secret_ciphertext",
    "rotate_encrypted_bytes",
    "export_master_key_backup",
    "restore_master_key_from_backup",
    "encrypt_bytes",
    "decrypt_bytes",
    "MAX_THROTTLE_ATTEMPTS",
    "THROTTLE_BASE_SECONDS",
    "is_throttled",
    "check_and_update_throttle",
    "get_session_idle_seconds",
    "get_session_absolute_seconds",
    "create_session_record",
    "get_user_by_session",
    "revoke_session",
    "revoke_all_user_sessions",
    "invalidate_session_cache",
    "set_session_cookie",
    "clear_session_cookie",
    "verify_csrf_token",
    "extract_hostname",
    "is_trusted_proxy_request",
    "is_https_request",
    "is_allowed_host_header",
    "get_request_base_url",
]