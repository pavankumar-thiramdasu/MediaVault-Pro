# ==============================================================================
# MediaVault Pro v6.2 — Argon2id Password Hashing & Legacy PBKDF2 Upgrade
# ==============================================================================
# [STUDY NOTE]:
# - New passwords are hashed with Argon2id ($argon2id$v=19$m=65536,t=3,p=4$...).
# - Existing pre-v6 accounts using PBKDF2-HMAC-SHA256 are verified cleanly and
#   transparently upgraded to Argon2id on their next login.
# ==============================================================================

import base64
import hashlib
import secrets
import config

try:
    from argon2 import PasswordHasher
    from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError
    _ARGON2_HASHER = PasswordHasher(
        time_cost=3, memory_cost=65536, parallelism=4, hash_len=32, salt_len=16
    )
except ImportError:
    _ARGON2_HASHER = None
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id


def validate_password_strength(password: str):
    """
    Enforces a consistent password policy (9–128 characters, supports spaces
    and passphrases). Returns (ok: bool, error_message: str | None).
    """
    min_len = getattr(config, "PASSWORD_MIN_LENGTH", 9)
    max_len = getattr(config, "PASSWORD_MAX_LENGTH", 128)
    if not isinstance(password, str):
        return False, "Password is required."
    if len(password) < min_len:
        return False, f"Password must be at least {min_len} characters long."
    if len(password) > max_len:
        return False, f"Password must not exceed {max_len} characters."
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


def hash_password(password: str, salt: str = None):
    """
    Hashes a password using Argon2id and returns (argon2_phc_hash, "").
    Retains the 2-tuple return signature for full backward compatibility.
    """
    return hash_password_argon2id(password), ""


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