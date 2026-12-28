# ==============================================================================
# MediaVault Pro v6.2 — Production ASGI Entry Point (Uvicorn / Gunicorn on Ubuntu VM)
# ==============================================================================
# Recommended startup commands on Ubuntu VM:
#   Option A (Uvicorn direct):
#     uvicorn asgi:app --host 127.0.0.1 --port 8080 --workers 1
#   Option B (Gunicorn with Uvicorn worker):
#     gunicorn -k uvicorn.workers.UvicornWorker --workers 1 --threads 4 --bind 127.0.0.1:8080 "asgi:app"
# ==============================================================================

from app import create_app

app = create_app()