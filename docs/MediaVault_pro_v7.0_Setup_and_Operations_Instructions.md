[← Back to README](../README.md)

# MediaVault Pro v7.0 — Setup, Operations & Verification Guide

**FastAPI • SQLite WAL • Argon2id • MultiFernet • 30-Site Registry • Offline PWA + Tailscale Auto-Sync**

---

## 01. Quick Start (Windows Python 3.14+ & Linux)

### Step 1: Install Binary Dependencies
```bash
pip install --only-binary=:all: -r requirements.txt
pip install --only-binary=:all: pillow>=11.0.0   # Optional for 32x32 icon resizing
```

### Step 2: Launch Modes
| Command | Behavior |
| --- | --- |
| `python app.py` | Local-only mode on `127.0.0.1:8080`; auto-opens `index.html`. |
| `python app.py --lan` | LAN + Tailscale HTTPS mode (`0.0.0.0:8080`); configures Windows Firewall & SAN TLS cert. |
| `python app.py --lan --tailscale` | Enables LAN/HTTPS mode and starts `tailscale serve --bg 8080`. |
| `python app.py --port 8080 --no-browser` | Headless startup on custom port. |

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
Description=MediaVault Pro v7.0 FastAPI Server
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
| `python cli.py init-db` | Initialize SQLite WAL database and run v7.0 migrations. |
| `python cli.py backup --label manual_cli` | Create a verified, MultiFernet-encrypted (`.db.enc`) backup. |
| `python cli.py list-backups` | List and run `PRAGMA integrity_check` on all `./backups/`. |
| `python cli.py rotate-keys` | Re-encrypt all DB secrets and `.db.enc` backups under `MEDIAVAULT_MASTER_KEY`. |
| `python cli.py export-key --output ./my_master_key.bak` | Export a verified backup of `.mediavault.key`. |
| `python cli.py restore-key --input ./my_master_key.bak` | Restore master key from backup. |
| `python cli.py enrich-file --input file.json --out enriched.json` | Enrich a standalone JSON/CSV file via all 7 API stages without touching your vault DB. |

---

## 03. Post-Upgrade v7.0 Verification Checklist

1. **Automated Tests:** Run `python -m pytest tests/ -v` → confirm **24 passed**.
2. **PWA Cache Refresh:** Hard-reload twice on desktop (`Ctrl+Shift+R`) and refresh twice on mobile so `sw.js` upgrades to `mediavault-shell-v7.0` and `mediavault-covers-v7.0`.
3. **Top-Right Status & Hiatus:** Confirm colored status pills appear on every card cover, test **Hide Hiatus** in the toolbar, and toggle Hiatus inside a Detail modal.
4. **Unread Panel:** Click the **Unread** top-bar pill → click **🔄 Check New Releases** → verify `+N New` badges appear on cards with newer chapters/episodes.
5. **1-Click Bookmarklet:** Open **Backup, Tools & Links** → drag **📌 Send to MediaVault** onto your browser bookmarks bar → click it while viewing a series on Qimanga or AsuraScans.
6. **Unified Sync All:** Open **1-Click OAuth & Sync** → click **⚡ Smart Delta Push All Connected** → verify the animated progress bar and per-provider checklist complete cleanly.
7. **Activity Heatmap:** Increment a chapter (`+1`) → open **Stats & Heatmap** → verify today's cell lights up and streak updates.