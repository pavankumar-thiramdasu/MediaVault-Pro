[← Back to README](../README.md)

# MediaVault Pro v7.1 — Setup, Operations & Verification Guide

**FastAPI • SQLite WAL • Argon2id • MultiFernet • Strict CSP • 30-Site Registry • Offline PWA + Tailscale Auto-Sync**

---

## 01. Quick Start (Windows Python 3.14+ & Linux)

### Step 1: Install Binary Dependencies
```bash
pip install --only-binary=:all: -r requirements.txt
pip install --only-binary=:all: pillow>=11.0.0   # Optional for 32x32 icon resizing
pip install --only-binary=:all: httpx2           # Optional: silences Starlette TestClient deprecation warning in pytest
```

### Step 2: Launch Modes
| Command | Behavior |
| --- | --- |
| `python app.py` | Local-only mode on `127.0.0.1:8080`; auto-opens `index.html`. |
| `python app.py --lan` | LAN + Tailscale HTTPS mode (`0.0.0.0:8080`); configures Windows Firewall & SAN TLS cert. Prints a one-time setup key on fresh installs. |
| `python app.py --lan --tailscale` | Enables LAN/HTTPS mode and starts `tailscale serve --bg 8080`. |
| `python app.py --port 8080 --no-browser` | Headless startup on custom port. |

> **Headless First-Run Setup (`--lan`):** On a brand-new database with zero users, `/api/auth/setup` is restricted to localhost (`127.0.0.1`/`::1`). When running with `--lan`, copy the `One-Time LAN Setup Key` printed in the terminal (or set `MEDIAVAULT_SETUP_TOKEN` in your environment) to complete remote setup safely.

### Step 3: Ubuntu VM Production Deployment (`systemd` + Tailscale Serve)
```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip
cd /opt/mediavault && python3 -m venv .venv && source .venv/bin/activate
pip install --only-binary=:all: -r requirements.txt
chmod 600 .env .mediavault.key mediavault.db
```

Create `/etc/systemd/system/mediavault.service`:
```ini
[Unit]
Description=MediaVault Pro v7.1 FastAPI Server
After=network.target tailscaled.service

[Service]
User=ubuntu
WorkingDirectory=/opt/mediavault
Environment="PATH=/opt/mediavault/.venv/bin"
ExecStart=/opt/mediavault/.venv/bin/uvicorn asgi:app --host 127.0.0.1 --port 8080 --workers 1
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Enable and expose privately:
```bash
sudo systemctl daemon-reload
sudo systemctl enable --now mediavault
sudo tailscale serve --bg 8080
```

---

## 02. CLI Maintenance & Side File-Enricher (`cli.py`)

| Command | Purpose |
| --- | --- |
| `python cli.py init-db` | Initialize SQLite WAL database and run v7.1 migrations. |
| `python cli.py backup --label manual_cli` | Create a verified, MultiFernet-encrypted (`.db.enc`) backup. |
| `python cli.py list-backups` | List and run `PRAGMA integrity_check` on all `./backups/`. |
| `python cli.py rotate-keys` | Re-encrypt all DB secrets and `.db.enc` backups under `MEDIAVAULT_MASTER_KEY`. |
| `python cli.py export-key --output ./my_master_key.bak` | Export a verified backup of `.mediavault.key`. |
| `python cli.py restore-key --input ./my_master_key.bak` | Restore master key from backup. |
| `python cli.py enrich-file --input file.json --out enriched.json` | Enrich a standalone JSON/CSV file via all 7 API stages without touching your vault DB. |

---

## 03. Post-Upgrade v7.1 Verification Checklist

1. **Automated Tests:** Run `python -m pytest tests/ -v` → confirm **31 passed**.
2. **One-Time Re-Login & PWA Cache Refresh:** Because `v7.1` hashes session tokens with SHA-256 at rest, sign in once on each device and hard-reload twice (`Ctrl+Shift+R`) so `sw.js` upgrades to `mediavault-shell-v7.1` and `mediavault-covers-v7.1`.
3. **Strict CSP Check:** Open browser DevTools Console and verify **0 Content Security Policy errors** while clicking cards, `+1`, `Filters`, `Tools`, `Notifications`, `Sync`, and `Detail Modal`.
4. **Command Palette & Smart Lists:** Press `Ctrl+K`, search a title, test inline `+1`, and open **`Filters`** to apply or save a custom **Smart List**.
5. **`Today` View & Cadence:** Click **Today** in the sidebar → verify **Continue** (with cadence & catch-up estimates, `+1`, and primary site jump), **New Since Yesterday**, **Airing Today**, and **Up Next**.
6. **Sleek 6-Tab Detail Modal & Rich Details:** Open any Anime or Manga card → verify compact cover, unified metadata header line, **4-card metadata**, cleaned bottom synopsis, **Links & Finder**, **Characters**, **Staff / Authors**, **Community Stats**, and **Provenance** (with `malSync::` tucked away).
7. **Yearly Wrapped & Custom Collections:** Open **Tools → Stats & Heatmap → ✨ Yearly Wrapped** to review annual stats, and create/assign a **Custom Collection** from the Detail Modal or `Filters` panel.