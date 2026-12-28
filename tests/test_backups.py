# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Encrypted Backups, Verification & Restore Tests
# ==============================================================================

import os
import database as db


def test_backup_creation_verification_and_encrypted_download_default(mv_env):
    _, setup_data = mv_env.setup_admin()
    csrf = setup_data["csrf_token"]
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": csrf}

    bpath = db.create_rolling_backup(label="test", encrypt=True)
    assert bpath and bpath.endswith(".db.enc")
    ok, msg = db.verify_sqlite_file(bpath)
    assert ok is True
    assert msg == "ok"

    fname = os.path.basename(bpath)
    r_dl = mv_env.client.get(f"/api/admin/download-backup?file={fname}", headers=mv_env.hdrs)
    assert r_dl.status_code == 200
    assert fname in r_dl.headers.get("content-disposition", "")

    # Downloading decrypted .db without confirm_plaintext=true must be rejected (400)
    r_unconfirmed = mv_env.client.get(
        f"/api/admin/download-backup?file={fname}&decrypt=true",
        headers=mv_env.hdrs,
    )
    assert r_unconfirmed.status_code == 400

    # With confirm_plaintext=true, returns valid SQLite binary header
    r_plain = mv_env.client.get(
        f"/api/admin/download-backup?file={fname}&decrypt=true&confirm_plaintext=true",
        headers=mv_env.hdrs,
    )
    assert r_plain.status_code == 200
    assert r_plain.content.startswith(b"SQLite format 3")

    # Restore backup via Admin API
    r_rest = mv_env.client.post(
        "/api/admin/restore-backup",
        json={"filename": fname},
        headers=auth_hdrs,
    )
    assert r_rest.status_code == 200
    assert r_rest.json()["success"] is True