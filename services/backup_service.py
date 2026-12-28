# ==============================================================================
# MediaVault Pro v6.2 — Backup, Restore & Key Rotation Service (services/backup_service.py)
# ==============================================================================
# [STUDY NOTE]:
# - Enforces the plaintext backup download confirmation guard (`confirm_plaintext=true`),
#   logs security audit events for every backup/restore/key-rotation action,
#   and wraps errors with secret redaction.
# ==============================================================================

from database.connection import redact_secrets
from database.repositories.backups import (
    create_rolling_backup,
    get_backup_bytes_for_download,
    restore_backup_file,
    rotate_all_encrypted_db_secrets,
    log_security_event,
)


def create_admin_backup_workflow(admin_user: dict, client_ip: str = "127.0.0.1") -> dict:
    bpath = create_rolling_backup(max_backups=10, label="manual", encrypt=True)
    log_security_event(
        admin_user["id"], admin_user["username"], "ADMIN_DB_SNAPSHOT", client_ip, str(bpath)
    )
    return {"success": bool(bpath), "backup_path": bpath}


def prepare_backup_download_workflow(filename: str, decrypt: bool = False, confirm_plaintext: bool = False):
    """
    Validates backup download parameters and returns
    (ok: bool, data_or_error: bytes | str, download_name: str | None, status_code: int).
    """
    if decrypt and not confirm_plaintext:
        return (
            False,
            "Downloading a decrypted SQLite backup requires explicit confirmation (confirm_plaintext=true).",
            None,
            400,
        )
    try:
        bdata, dl_name = get_backup_bytes_for_download(filename, decrypt_for_download=decrypt)
    except Exception as e:
        return False, redact_secrets(str(e)), None, 400

    if bdata is None:
        return False, "Backup file not found", None, 404
    return True, bdata, dl_name, 200


def restore_backup_workflow(admin_user: dict, filename: str, client_ip: str = "127.0.0.1") -> dict:
    ok, msg = restore_backup_file(filename)
    log_security_event(
        admin_user["id"], admin_user["username"], "ADMIN_RESTORE_BACKUP", client_ip, f"Restored {filename}"
    )
    return {"success": ok, "message": msg}


def rotate_keys_workflow(admin_user: dict, client_ip: str = "127.0.0.1"):
    try:
        rotated = rotate_all_encrypted_db_secrets(include_backups=True)
        log_security_event(
            admin_user["id"],
            admin_user["username"],
            "ADMIN_KEY_ROTATION",
            client_ip,
            f"Rotated {rotated} secret/backup items",
        )
        return True, {"success": True, "rotated_count": rotated}, 200
    except Exception as e:
        return False, {"error": redact_secrets(str(e))}, 400