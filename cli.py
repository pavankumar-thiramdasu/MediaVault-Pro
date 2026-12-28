# ==============================================================================
# MediaVault Pro v6.3 — Command-Line Maintenance Utility (cli.py)
# ==============================================================================
# Usage examples:
#   python cli.py init-db
#   python cli.py backup --label manual_cli
#   python cli.py list-backups
#   python cli.py rotate-keys
#   python cli.py export-key --output ./my_master_key.bak
# ==============================================================================

import argparse
import sys

from database import (
    init_sqlite_db,
    create_rolling_backup,
    list_verified_backups,
    rotate_all_encrypted_db_secrets,
)
from security.encryption import export_master_key_backup, restore_master_key_from_backup


def main():
    parser = argparse.ArgumentParser(description="MediaVault Pro v6.3 — CLI Maintenance Tool")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Initialize or migrate the SQLite WAL database")

    bak_p = sub.add_parser("backup", help="Create a verified encrypted (.db.enc) backup")
    bak_p.add_argument("--label", default="cli", help="Backup label")

    sub.add_parser("list-backups", help="List and verify all backups in ./backups/")
    sub.add_parser("rotate-keys", help="Rotate encrypted DB secrets and .db.enc backups under MEDIAVAULT_MASTER_KEY")

    exp_p = sub.add_parser("export-key", help="Export a backup copy of the master encryption key")
    exp_p.add_argument("--output", required=True, help="Destination file path for key backup")

    res_p = sub.add_parser("restore-key", help="Restore master encryption key from a backup file")
    res_p.add_argument("--input", required=True, help="Source backup key file path")

    args = parser.parse_args()

    if args.command == "init-db":
        init_sqlite_db()
        print("[OK] SQLite WAL database initialized and migrations verified.")
    elif args.command == "backup":
        init_sqlite_db()
        path = create_rolling_backup(max_backups=10, label=args.label, encrypt=True)
        if path:
            print(f"[OK] Created verified encrypted backup: {path}")
        else:
            print("[ERROR] Backup creation failed.", file=sys.stderr)
            sys.exit(1)
    elif args.command == "list-backups":
        for b in list_verified_backups():
            status = "VERIFIED" if b["verified"] else "INVALID"
            print(f"- {b['filename']} ({b['size_kb']} KB) [{status}] created {b['created_at']}")
    elif args.command == "rotate-keys":
        init_sqlite_db()
        cnt = rotate_all_encrypted_db_secrets(include_backups=True)
        print(f"[OK] Rotated {cnt} encrypted secret/backup item(s).")
    elif args.command == "export-key":
        out = export_master_key_backup(args.output)
        print(f"[OK] Master key backed up to: {out}")
    elif args.command == "restore-key":
        restore_master_key_from_backup(args.input)
        print("[OK] Master key restored and verified.")


if __name__ == "__main__":
    main()