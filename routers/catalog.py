# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Catalog Search, Prefetch & Calendar Router
# ==============================================================================

from fastapi import APIRouter, Request, Depends, Body

from schemas import CatalogPrefetchRequest
from dependencies import get_current_user
from database import (
    search_local_catalog,
    get_catalog_stats,
    add_user_notification,
)
from integrations.catalog_search import (
    search_metadata,
    prefetch_central_catalog,
    get_release_calendar_and_alerts,
)
from integrations.enrichment import search_enrichment_candidates

router = APIRouter(tags=["Central Catalog & Release Calendar"])


@router.get("/api/search")
def api_search(request: Request, user: dict = Depends(get_current_user)):
    q_str = (request.query_params.get("q") or "").strip()
    m_type = (request.query_params.get("type") or "movie").strip().lower()
    if not q_str:
        return search_local_catalog("", m_type, limit=16, exclude_user_id=user["id"])
    return search_metadata(user["id"], q_str, m_type)


@router.get("/api/enrich/search")
def api_enrich_search(request: Request, user: dict = Depends(get_current_user)):
    """Searches AniList, MangaDex, and MAL without hiding titles already in the vault."""
    q_str = (request.query_params.get("q") or "").strip()
    m_type = (request.query_params.get("type") or "manga").strip().lower()
    if not q_str:
        return {"items": []}
    return {"items": search_enrichment_candidates(user["id"], q_str, m_type)}


@router.get("/api/catalog")
def api_catalog(request: Request, user: dict = Depends(get_current_user)):
    q_str = (request.query_params.get("q") or "").strip()
    m_type = (request.query_params.get("type") or "all").strip().lower()
    return {
        "items": search_local_catalog(q_str, m_type, limit=36, exclude_user_id=user["id"]),
        "stats": get_catalog_stats(),
    }


@router.post("/api/catalog/prefetch")
def api_catalog_prefetch(
    payload: CatalogPrefetchRequest = Body(default=CatalogPrefetchRequest()),
    user: dict = Depends(get_current_user),
):
    pages = min(max(int(payload.pages or 2), 1), 3)
    count = prefetch_central_catalog(pages=pages)
    add_user_notification(
        user["id"],
        "Catalog Prefetch Complete",
        f"Cached {count} titles (Anime, Manga, Novels & Superheroes) into central SQLite catalog.",
        badge="CATALOG",
    )
    return {"success": True, "cached": count, "stats": get_catalog_stats()}


@router.get("/api/calendar")
def api_calendar(user: dict = Depends(get_current_user)):
    return get_release_calendar_and_alerts(user["id"])