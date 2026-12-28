# ==============================================================================
# MediaVault Pro v7.0 — Command-Line Maintenance & File Enricher Utility (cli.py)
# ==============================================================================
# Usage examples:
#   python cli.py init-db
#   python cli.py backup --label manual_cli
#   python cli.py list-backups
#   python cli.py rotate-keys
#   python cli.py export-key --output ./my_master_key.bak
#   python cli.py enrich-file --input master_mediavault.json --out master_enriched.json
# ==============================================================================

import argparse
import csv
import json
import os
import sys

from database import (
    init_sqlite_db,
    create_rolling_backup,
    list_verified_backups,
    rotate_all_encrypted_db_secrets,
)
from integrations.enrichment import enrich_items_metadata
from security.encryption import export_master_key_backup, restore_master_key_from_backup


def _load_input_rows(path: str) -> list:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".json":
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
        return data if isinstance(data, list) else []

    if ext == ".csv":
        out = []
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            for idx, row in enumerate(csv.DictReader(f)):
                title = (row.get("Title") or row.get("title") or row.get("Name") or row.get("name") or "").strip()
                if not title:
                    continue
                out.append({
                    "id": row.get("ID") or row.get("id") or f"cli-{idx}",
                    "type": (row.get("Type") or row.get("type") or "manga").strip().lower(),
                    "title": title,
                    "altTitles": (row.get("AlternateTitles") or row.get("altTitles") or "").strip(),
                    "status": (row.get("Status") or row.get("status") or "Reading").strip(),
                    "progress": int(float(row.get("Progress") or row.get("progress") or 0)),
                    "total": int(float(row.get("Total") or row.get("total") or 0)),
                    "links": (row.get("Links") or row.get("links") or row.get("URL") or row.get("url") or "").strip(),
                })
        return out

    raise ValueError(f"Unsupported input format '{ext}'. Use .json or .csv (or use the web Data modal for .xlsx).")


def main():
    parser = argparse.ArgumentParser(description="MediaVault Pro v7.0 — CLI Maintenance & Enricher Tool")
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

    enr_p = sub.add_parser(
        "enrich-file",
        help="Enrich a JSON or CSV export via AniList/MangaBaka/MangaDex/MangaUpdates/MAL without modifying your vault DB",
    )
    enr_p.add_argument("--input", required=True, help="Input .json or .csv file")
    enr_p.add_argument("--out", default="enriched_mediavault.json", help="Output enriched .json path")
    enr_p.add_argument("--all", action="store_true", help="Re-check all rows even if cover/description already exist")

    args = parser.parse_args()

    if args.command == "init-db":
        init_sqlite_db()
        print("[OK] SQLite WAL database initialized and v7.0 migrations verified.")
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
    elif args.command == "enrich-file":
        init_sqlite_db()
        rows = _load_input_rows(args.input)
        if not rows:
            print("[WARN] No valid title rows found in input file.")
            sys.exit(1)
        print(f"[INFO] Enriching {len(rows)} title(s) via AniList / MangaBaka / MangaDex / MangaUpdates / MAL...")
        enriched, stats = enrich_items_metadata("", rows, only_missing=(not args.all), skip_vault_lookup=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(enriched, f, indent=2, ensure_ascii=False)
        print(f"[OK] Saved {len(enriched)} enriched items -> {args.out}")
        print(
            f"     Enriched: {stats['enriched']} | AniList: {stats['from_anilist']} | "
            f"MangaBaka: {stats['from_mangabaka']} | MangaDex: {stats['from_mangadex']} | "
            f"MangaUpdates: {stats['from_mangaupdates']} | MAL: {stats['from_mal']} | "
            f"Cache: {stats['from_cache']} | Unmatched: {stats['unmatched']}"
        )


if __name__ == "__main__":
    main()