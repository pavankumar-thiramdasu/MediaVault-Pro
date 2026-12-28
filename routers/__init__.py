# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — APIRouter Package Exports (routers/__init__.py)
# ==============================================================================

from routers.core import router as core_router
from routers.auth import router as auth_router
from routers.media import router as media_router
from routers.catalog import router as catalog_router
from routers.sync import router as sync_router
from routers.sharing import router as sharing_router
from routers.admin import router as admin_router

ALL_ROUTERS = [
    core_router,
    auth_router,
    media_router,
    catalog_router,
    sync_router,
    sharing_router,
    admin_router,
]

__all__ = [
    "core_router",
    "auth_router",
    "media_router",
    "catalog_router",
    "sync_router",
    "sharing_router",
    "admin_router",
    "ALL_ROUTERS",
]