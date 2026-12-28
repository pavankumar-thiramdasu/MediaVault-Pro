# ==============================================================================
# MediaVault Pro v6.1 — Production WSGI Entry Point (Gunicorn / Ubuntu VM)
# ==============================================================================
# Recommended Gunicorn startup command for SQLite WAL safety:
#   gunicorn --worker-class gthread --workers 1 --threads 4 --bind 127.0.0.1:8000 "wsgi:app"
# ==============================================================================

from app import create_app

app = create_app()