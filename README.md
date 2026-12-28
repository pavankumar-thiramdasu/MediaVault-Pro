# MediaVault Pro v6.2 (FastAPI Modular Edition)

A local-first, self-hosted personal tracker for **Anime**, **Manga / Manhwa / Manhua**, **Light & Web Novels**, **Movies**, and **TV Shows (including K-Dramas)** built with **FastAPI**, **SQLite WAL**, **Argon2id**, **MultiFernet Encryption at Rest**, and **1-Click OAuth 2.0 PKCE Sync** (AniList, MyAnimeList, Simkl, and Trakt.tv).

---

## 1. Quick Start (Windows & Linux)

### Step 1: Install Dependencies
Use `--only-binary=:all:` so `pip` installs pre-built binary wheels (especially on Python 3.14+ without compiling Rust):
```bash
pip install --only-binary=:all: -r requirements.txt