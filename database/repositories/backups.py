# ==============================================================================
# MediaVault Pro v6.2 — Encrypted SQLite Backups, Key Rotation & Audit/Error Logs
# ==============================================================================
# [STUDY NOTE]:
# - Creates online SQLite backups (`src_conn.backup(dst_conn)`), encrypts them
#   with Fernet (`.db.enc`), and verifies them with `PRAGMA integrity_check`
#   before returning success[cite: 6].
# - `rotate_all_encrypted_db_secrets()` rotates both SQLite secret rows and
#   retained `.db.enc` backup files when the master key is rotated[cite: 6].
# ==============================================================================

import os
import re
import glob
import sqlite3
import tempfile
import traceback
from datetime import datetime, timezone

import config
from database.connection import DB_LOCK, get_db_connection, redact_secrets
from security.encryption import (
    EncryptionKeyError,
    is_sensitive_key,
    rotate_secret_ciphertext,
    rotate_encrypted_bytes,
    encrypt_bytes,
    decrypt_bytes,
)


def log_error(source, message, details="", user_id=""):
    """Writes redacted error logs to ./logs/mediavault_errors.log and the SQLite error_logs table[cite: 6]."""
    safe_source = redact_secrets(source)[:120]
    safe_msg = redact_secrets(message)[:500]
    safe_details = redact_secrets(details or traceback.format_exc())[:2000]
    if "NoneType: None" in safe_details:
        safe_details = ""
    now_iso = datetime.now(timezone.utc).isoformat()

    try:
        log_dir = config.resolve_project_path(config.LOG_DIR)
        os.makedirs(log_dir, exist_ok=True)
        err_file = os.path.join(log_dir, "mediavault_errors.log")
        with open(err_file, "a", encoding="utf-8") as f:
            f.write(f"[{now_iso}] [{safe_source}] (user={user_id or 'system'}) {safe_msg}\n")
            if safe_details:
                f.write(f"    Details: {safe_details.strip()}\n")
    except Exception:
        pass

    with DB_LOCK:
        try:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    """
                    INSERT INTO error_logs (timestamp, user_id, source, message, details)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (now_iso, user_id or "", safe_source, safe_msg, safe_details),
                )
                cur.execute(
                    """
                    DELETE FROM error_logs WHERE id NOT IN (
                        SELECT id FROM error_logs ORDER BY id DESC LIMIT 300
                    )
                    """
                )
                conn.commit()
        except Exception:
            pass


def get_error_logs(limit: int = 50):
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM error_logs ORDER BY id DESC LIMIT ?", (int(limit),))
            return [dict(r) for r in cur.fetchall()]


def clear_error_logs():
    with DB_LOCK:
        with get_db_connection() as conn:
            conn.execute("DELETE FROM error_logs")
            conn.commit()
    try:
        log_dir = config.resolve_project_path(config.LOG_DIR)
        err_file = os.path.join(log_dir, "mediavault_errors.log")
        if os.path.exists(err_file):
            open(err_file, "w", encoding="utf-8").close()
    except Exception:
        pass


def log_security_event(user_id, username, action, ip_addr="127.0.0.1", details=""):
    """Records a security audit event in the SQLite security_logs table[cite: 6]."""
    with DB_LOCK:
        try:
            with get_db_connection() as conn:
                cur = conn.cursor()
                cur.execute(
                    """
                    INSERT INTO security_logs (timestamp, user_id, username, action, ip_addr, details)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        datetime.now(timezone.utc).isoformat(),
                        user_id or "",
                        username or "",
                        action,
                        ip_addr,
                        redact_secrets(details),
                    ),
                )
                cur.execute(
                    """
                    DELETE FROM security_logs WHERE id NOT IN (
                        SELECT id FROM security_logs ORDER BY id DESC LIMIT 500
                    )
                    """
                )
                conn.commit()
        except Exception:
            pass


def get_security_logs(limit: int = 40):
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM security_logs ORDER BY id DESC LIMIT ?", (int(limit),))
            rows = [dict(r) for r in cur.fetchall()]
            now_iso = datetime.now(timezone.utc).isoformat()
            cur.execute("SELECT COUNT(*) FROM sessions WHERE expires_at > ?", (now_iso,))
            active_sessions = cur.fetchone()[0]
    return {
        "logs": rows,
        "active_sessions": active_sessions,
        "cached_sessions": active_sessions,
    }


def verify_sqlite_file(db_path: str):
    """
    Verifies a SQLite backup file (.db or encrypted .db.enc) using PRAGMA integrity_check[cite: 6].
    """
    if not db_path or not os.path.isfile(db_path):
        return False, "File does not exist"
    temp_dec_path = None
    try:
        check_path = db_path
        if db_path.endswith(".enc"):
            with open(db_path, "rb") as ef:
                dec_bytes = decrypt_bytes(ef.read())
            fd, temp_dec_path = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            with open(temp_dec_path, "wb") as tf:
                tf.write(dec_bytes)
            check_path = temp_dec_path

        if os.path.getsize(check_path) == 0:
            return False, "Empty SQLite file"

        conn = sqlite3.connect(check_path, timeout=5.0)
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA integrity_check;")
            res = cur.fetchone()
        finally:
            conn.close()
        ok = bool(res and res[0] == "ok")
        return ok, (res[0] if res else "Unknown")
    except Exception as e:
        return False, str(e)
    finally:
        if temp_dec_path and os.path.exists(temp_dec_path):
            try:
                os.remove(temp_dec_path)
            except OSError:
                pass


def create_rolling_backup(max_backups: int = 8, label: str = "auto", encrypt: bool = True):
    """
    Snapshots mediavault.db using SQLite's online backup API, encrypts the backup
    at rest (.db.enc) when encrypt=True, and verifies PRAGMA integrity_check[cite: 6].
    """
    target_db = config.resolve_project_path(config.DB_FILE)
    backup_dir = config.resolve_project_path(config.BACKUP_DIR)
    if not os.path.isfile(target_db) or os.path.getsize(target_db) == 0:
        return None
    raw_path = None
    final_path = None
    try:
        os.makedirs(backup_dir, exist_ok=True)
        safe_label = re.sub(r"[^a-zA-Z0-9_-]", "", str(label))[:16] or "auto"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
        raw_filename = f"mediavault_{stamp}_{safe_label}.db"
        raw_path = os.path.join(backup_dir, raw_filename)

        with get_db_connection(target_db) as src_conn:
            dst_conn = sqlite3.connect(raw_path)
            try:
                with dst_conn:
                    src_conn.backup(dst_conn)
            finally:
                dst_conn.close()

        if encrypt:
            enc_path = raw_path + ".enc"
            try:
                with open(raw_path, "rb") as rf:
                    enc_data = encrypt_bytes(rf.read())
                with open(enc_path, "wb") as ef:
                    ef.write(enc_data)
                    ef.flush()
                    os.fsync(ef.fileno())
            finally:
                if raw_path and os.path.exists(raw_path):
                    try:
                        os.remove(raw_path)
                    except OSError:
                        pass
            final_path = enc_path
        else:
            final_path = raw_path

        ok_verify, verify_msg = verify_sqlite_file(final_path)
        if not ok_verify:
            if final_path and os.path.exists(final_path):
                try:
                    os.remove(final_path)
                except OSError:
                    pass
            log_error("DB_BACKUP", "Generated backup failed integrity verification", verify_msg)
            return None

        backups = sorted(
            glob.glob(os.path.join(backup_dir, "mediavault_*.db"))
            + glob.glob(os.path.join(backup_dir, "mediavault_*.db.enc"))
        )
        while len(backups) > max_backups:
            oldest = backups.pop(0)
            if os.path.abspath(oldest) == os.path.abspath(final_path):
                continue
            try:
                os.remove(oldest)
            except OSError:
                pass
        return os.path.abspath(final_path)
    except Exception as e:
        for p in (raw_path, final_path):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
        log_error("DB_BACKUP", "Could not create rolling backup", str(e))
        return None


def list_verified_backups():
    backup_dir = config.resolve_project_path(config.BACKUP_DIR)
    os.makedirs(backup_dir, exist_ok=True)
    files = sorted(
        glob.glob(os.path.join(backup_dir, "mediavault_*.db"))
        + glob.glob(os.path.join(backup_dir, "mediavault_*.db.enc")),
        reverse=True,
    )
    out = []
    for fpath in files:
        fname = os.path.basename(fpath)
        size_kb = round(os.path.getsize(fpath) / 1024.0, 1)
        mtime = datetime.fromtimestamp(os.path.getmtime(fpath)).strftime("%Y-%m-%d %H:%M:%S")
        ok, status_msg = verify_sqlite_file(fpath)
        out.append({
            "filename": fname,
            "size_kb": size_kb,
            "created_at": mtime,
            "verified": ok,
            "encrypted": fname.endswith(".enc"),
            "integrity": status_msg,
        })
    return out


def get_backup_bytes_for_download(backup_filename: str, decrypt_for_download: bool = False):
    """
    Returns (bytes_data, download_filename) for a backup in ./backups/.
    Encrypted download (.db.enc) is the default[cite: 6].
    """
    backup_dir = config.resolve_project_path(config.BACKUP_DIR)
    safe_name = os.path.basename(str(backup_filename or ""))
    fpath = os.path.join(backup_dir, safe_name)
    if not safe_name.startswith("mediavault_") or not os.path.isfile(fpath):
        return None, None
    with open(fpath, "rb") as bf:
        raw = bf.read()
    if safe_name.endswith(".enc") and decrypt_for_download:
        dec = decrypt_bytes(raw)
        return dec, safe_name[:-4]
    return raw, safe_name


def restore_backup_file(backup_filename: str):
    """
    Restores either a plaintext .db or an encrypted .db.enc snapshot from ./backups/
    after verifying integrity and saving a pre-restore safety backup first[cite: 6].
    """
    backup_dir = config.resolve_project_path(config.BACKUP_DIR)
    safe_name = os.path.basename(str(backup_filename or ""))
    target_path = os.path.join(backup_dir, safe_name)
    if not safe_name.startswith("mediavault_") or not os.path.isfile(target_path):
        return False, "Backup file not found."

    ok, msg = verify_sqlite_file(target_path)
    if not ok:
        return False, f"Backup failed integrity check: {msg}"

    temp_dec_path = None
    with DB_LOCK:
        try:
            target_db = config.resolve_project_path(config.DB_FILE)
            if os.path.isfile(target_db) and os.path.getsize(target_db) > 0:
                pre_bak = create_rolling_backup(max_backups=10, label="prerestore", encrypt=True)
                if not pre_bak:
                    return False, "Refusing to restore because the pre-restore safety backup failed."

            src_db_path = target_path
            if target_path.endswith(".enc"):
                with open(target_path, "rb") as ef:
                    dec_bytes = decrypt_bytes(ef.read())
                fd, temp_dec_path = tempfile.mkstemp(suffix=".db")
                os.close(fd)
                with open(temp_dec_path, "wb") as tf:
                    tf.write(dec_bytes)
                src_db_path = temp_dec_path

            src_conn = sqlite3.connect(src_db_path)
            try:
                with get_db_connection(target_db) as dst_conn:
                    dst_conn.execute("PRAGMA foreign_keys=OFF;")
                    src_conn.backup(dst_conn)
                    dst_conn.execute("PRAGMA foreign_keys=ON;")
            finally:
                src_conn.close()

            from database.migrations import init_sqlite_db
            init_sqlite_db()
            return True, f"Successfully restored {safe_name} (pre-restore safety backup verified)."
        except Exception as e:
            log_error("DB_RESTORE", f"Failed restoring {safe_name}", str(e))
            return False, str(e)
        finally:
            if temp_dec_path and os.path.exists(temp_dec_path):
                try:
                    os.remove(temp_dec_path)
                except OSError:
                    pass


def rotate_all_encrypted_db_secrets(include_backups: bool = True):
    """
    Re-encrypts all enc:v1: secrets in user_settings and server_oauth_config
    under the current primary key using MultiFernet.rotate(), and also re-encrypts
    retained encrypted backup files (mediavault_*.db.enc)[cite: 6].
    """
    rotated_count = 0
    with DB_LOCK:
        with get_db_connection() as conn:
            cur = conn.cursor()
            cur.execute("SELECT user_id, key, value FROM user_settings")
            for uid, k, v in cur.fetchall():
                if v and is_sensitive_key(k):
                    new_cipher = rotate_secret_ciphertext(v)
                    cur.execute(
                        "UPDATE user_settings SET value = ? WHERE user_id = ? AND key = ?",
                        (new_cipher, uid, k),
                    )
                    rotated_count += 1

            cur.execute("SELECT key, value FROM server_oauth_config")
            for k, v in cur.fetchall():
                if v and is_sensitive_key(k):
                    new_cipher = rotate_secret_ciphertext(v)
                    cur.execute(
                        "UPDATE server_oauth_config SET value = ? WHERE key = ?",
                        (new_cipher, k),
                    )
                    rotated_count += 1
            conn.commit()

        if include_backups:
            backup_dir = config.resolve_project_path(config.BACKUP_DIR)
            if os.path.isdir(backup_dir):
                for enc_fpath in sorted(glob.glob(os.path.join(backup_dir, "mediavault_*.db.enc"))):
                    tmp_fpath = enc_fpath + ".rot_tmp.enc"
                    try:
                        with open(enc_fpath, "rb") as bf:
                            raw_enc = bf.read()
                        rotated_enc = rotate_encrypted_bytes(raw_enc)
                        with open(tmp_fpath, "wb") as tf:
                            tf.write(rotated_enc)
                            tf.flush()
                            os.fsync(tf.fileno())
                        ok, msg = verify_sqlite_file(tmp_fpath)
                        if not ok:
                            raise EncryptionKeyError(
                                f"Rotated backup '{os.path.basename(enc_fpath)}' failed verification: {msg}"
                            )
                        os.replace(tmp_fpath, enc_fpath)
                        rotated_count += 1
                    finally:
                        if os.path.exists(tmp_fpath):
                            try:
                                os.remove(tmp_fpath)
                            except OSError:
                                pass
    return rotated_count