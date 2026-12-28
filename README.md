# MediaVault Pro v6.1

A self-hosted, multi-user local media tracker for **Anime, Manga & Manhwa, Light & Web Novels, Movies, and TV Shows (including K-Dramas)** backed by SQLite WAL, Argon2id authentication, Fernet encryption-at-rest, and 1-Click OAuth 2.0 PKCE synchronization with **MyAnimeList, AniList, Simkl, and Trakt.tv**.

---

## Key Highlights in v6.1

* **Zero External Frontend Dependencies**: All vendor libraries (`lucide.min.js`, `xlsx.full.min.js`, `qrcode.min.js`) and compiled styles (`tailwind-built.css`) are served locally from `/static/`. QR codes for LAN and Tailscale access are generated 100% offline in the browser.
* **Hardened Cookie & CSRF Session Architecture**: Uses `HttpOnly`, `SameSite=Lax` session cookies with per-session CSRF tokens (`X-CSRF-Token`), configurable idle (`SESSION_IDLE_SECONDS=1800`) and absolute (`SESSION_ABSOLUTE_SECONDS=604800`) timeouts, and automatic transparent upgrade from legacy PBKDF2 hashes to **Argon2id**.
* **Fail-Closed Encryption & Verified `.db.enc` Backups**: OAuth tokens and client secrets are encrypted at rest in SQLite using `cryptography.fernet.MultiFernet`. Rolling backups are encrypted (`.db.enc`), verified via `PRAGMA integrity_check`, and automatically re-encrypted during key rotation.
* **Pre-Migration Safety Guarantee**: Schema migrations from v5.3/v6.0 automatically create and verify an encrypted backup before touching any table, immediately aborting if the backup cannot be verified.
* **Strict OAuth 2.0 PKCE & Proxy Security**: Single-use SQLite state tokens (`oauth_states`), strict active-session binding on callbacks, `CANONICAL_BASE_URL` / `ALLOWED_HOSTS` validation, and opt-in `Werkzeug ProxyFix` support for Nginx/Tailscale reverse proxies.

---

## Project Structure

```text
MediaVault/
├── app.py                      # Flask application factory (create_app), routes, CSRF & headers
├── wsgi.py                     # Production WSGI entry point for Gunicorn
├── config.py                   # Environment config, Argon2id/PBKDF2, Fernet/MultiFernet key manager
├── db.py                       # Core SQLite WAL CRUD, batch saves, undo snapshots, deduplication
├── db_security.py              # Users, sessions, OAuth states, encrypted settings, .db.enc backups
├── db_migrations.py            # Verified pre-migration backup & v5.3 -> v6.1 FK CASCADE rebuild
├── oauth_sync.py               # OAuth 2.0 PKCE flows, Dry-Run diff engine, MAL/AniList/Simkl/Trakt sync
├── index.html                  # Main application shell (CSP-friendly declarative attributes)
├── requirements.txt            # Pinned Python dependencies
├── package.json                # Reproducible Tailwind CSS CLI scripts
├── tailwind.config.js          # Tailwind content scanner configuration
├── .env.example                # Environment variable template (copy to .env)
├── static/
│   ├── tailwind-input.css      # Source directives for Tailwind CLI
│   ├── tailwind-built.css      # Compiled & minified local Tailwind stylesheet
│   ├── styles.css              # Custom scrollbars, animations & dark/light theme overrides
│   ├── app-core.js             # Core UI state, apiFetch CSRF wrapper, local QR generator, modals
│   ├── app-sync.js             # OAuth popup/redirect handler, dry-run preview & catalog search
│   ├── app-notifications.js    # Airing calendar, sequel alerts & stalled-item reminders
│   ├── modals-account.html     # Account, sharing, admin & network modal templates
│   ├── modals-vault.html       # Detail, edit, stats, sync & backup modal templates
│   └── vendor/
│       ├── lucide.min.js       # Local Lucide icons (v0.469.0)
│       ├── xlsx.full.min.js    # Local SheetJS CE (v0.20.3 patched)
│       └── qrcode.min.js       # Local QRCode generator (v1.0.0)
└── tests/
    └── test_mediavault.py      # 14-test automated security & migration verification suite
```

---

## Quickstart (Windows & Linux Local Setup)

### 1. Create a Virtual Environment & Install Dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Linux / macOS:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure `.env`
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
On first launch, if `MEDIAVAULT_MASTER_KEY` is blank in `.env`, MediaVault automatically generates a local `.mediavault.key` file with restricted file permissions.

### 3. Run the Server
* **Local-Only Mode (`127.0.0.1:8080`)**:
  ```bash
  python app.py
  ```
* **LAN & Tailscale Mode (`0.0.0.0:8080`)**:
  ```bash
  python app.py --lan
  ```
* Open `http://localhost:8080` in your browser. On a fresh database (`0` users), the **First-Time Administrator Setup** screen will prompt you to create your admin account (minimum 9-character password).

---

## Building Tailwind CSS Locally (100% Offline)

MediaVault uses a pre-compiled `static/tailwind-built.css` file so the browser never contacts an external CDN. Whenever you add new Tailwind utility classes to `index.html`, `static/*.html`, or `static/*.js`, recompile the stylesheet using either method below:

### Option A: Standalone Tailwind CLI Binary (Windows / No Node.js Required)
```powershell
.\tailwindcss.exe -c tailwind.config.js -i ./static/tailwind-input.css -o ./static/tailwind-built.css --minify
```

### Option B: Using `npm`
```bash
npm install
npm run build:css
```

---

## Tailscale & Mobile Access

1. **Tailscale Serve (Recommended — Automatic HTTPS & MagicDNS)**:
    Keep MediaVault bound to loopback (`python app.py`) and run:
   ```bash
   tailscale serve --bg 8080
   ```
   In your `.env`, set:
   ```ini
   TRUSTED_PROXY_COUNT=1
   CANONICAL_BASE_URL=https://<your-machine>.<your-tailnet>.ts.net
   ALLOWED_HOSTS=localhost,127.0.0.1,<your-machine>.<your-tailnet>.ts.net
   ```
2. **Direct LAN / Tailscale IP Mode**:
   Run `python app.py --lan` and open the **Tailscale / Mobile Access** modal in the sidebar to scan the locally generated QR code from your phone.

---

## Ubuntu VM Production Deployment (Gunicorn + Systemd + Nginx)

### 1. Prepare the Application Directory
```bash
sudo mkdir -p /opt/mediavault
sudo chown -R $USER:$USER /opt/mediavault
# Copy project files into /opt/mediavault
cd /opt/mediavault
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt gunicorn
cp .env.example .env
chmod 600 .env
```

In `/opt/mediavault/.env`, configure:
```ini
PORT=8000
TRUSTED_PROXY_COUNT=1
CANONICAL_BASE_URL=[https://vault.yourdomain.com](https://vault.yourdomain.com)
ALLOWED_HOSTS=localhost,127.0.0.1,vault.yourdomain.com
```

### 2. Create the Systemd Service (`/etc/systemd/system/mediavault.service`)
> **SQLite Concurrency Tip:** Run Gunicorn with `2` workers and `4` threads (`-w 2 --threads 4`). This easily serves 10–30 family members and friends concurrently while keeping SQLite WAL locking fast and conflict-free.

```ini
[Unit]
Description=MediaVault Pro v6.1 Gunicorn Daemon
After=network.target

[Service]
User=www-data
Group=www-data
WorkingDirectory=/opt/mediavault
EnvironmentFile=/opt/mediavault/.env
ExecStart=/opt/mediavault/.venv/bin/gunicorn -w 2 --threads 4 -b 127.0.0.1:8000 "wsgi:app"
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Enable and start the service:
```bash
sudo chown -R www-data:www-data /opt/mediavault
sudo chmod 600 /opt/mediavault/.env /opt/mediavault/.mediavault.key
sudo systemctl daemon-reload
sudo systemctl enable --now mediavault.service
```

### 3. Configure Nginx (`/etc/nginx/sites-available/mediavault`)
```nginx
server {
    listen 80;
    server_name vault.yourdomain.com;

    # Serve static assets directly from disk with zero Python overhead
    location /static/ {
        alias /opt/mediavault/static/;
        expires 7d;
        add_header Cache-Control "public, no-transform";
    }

    location / {
        proxy_pass [http://127.0.0.1:8000](http://127.0.0.1:8000);
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Enable the site and reload Nginx:
```bash
sudo ln -s /etc/nginx/sites-available/mediavault /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

---

## Encryption Key Backup & MultiFernet Key Rotation

### Backing Up Your Master Key
Your encrypted OAuth tokens and `.db.enc` database backups are protected by your Fernet master key (`.mediavault.key` or `MEDIAVAULT_MASTER_KEY`). Store a copy of this key in a safe place (such as your password manager).
* If the database contains `enc:v1:` secrets and the master key is missing, MediaVault **fails closed** and refuses to overwrite or generate a replacement key until you restore your key.

### Rotating Keys Without Losing Access to Old Backups
1. Generate a new Fernet key:
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
2. In `.env`, set `MEDIAVAULT_MASTER_KEY` to the **new** key, and put your **old** key in `MEDIAVAULT_PREVIOUS_KEYS`:
   ```ini
   MEDIAVAULT_MASTER_KEY=<new-fernet-key>
   MEDIAVAULT_PREVIOUS_KEYS=<old-fernet-key>
   ```
3. Run the rotation helper once to re-encrypt all live SQLite secrets **and** all existing `.db.enc` backup snapshots in `backups/` under the new key:
   ```bash
   python -c "import db_security; print('Rotated records:', db_security.rotate_all_encrypted_db_secrets())"
   ```
4. Once complete, you can remove `MEDIAVAULT_PREVIOUS_KEYS` from `.env`.

---

## Running the Automated Test Suite

MediaVault Pro v6.1 includes 14 isolated automated tests covering session/CSRF enforcement, transparent PBKDF2-to-Argon2id upgrades, OAuth secret redaction, fail-closed key inspection, MultiFernet rotation across `.db.enc` backups, v5.3 schema migration with `ON DELETE CASCADE`, pre-migration backup failure abort, multi-user vault isolation, and OAuth callback session binding.

Run with `pytest`:
```bash
pytest tests/test_mediavault.py -v
```
Or with Python's built-in `unittest`:
```bash
python -m unittest discover -s tests -v
```