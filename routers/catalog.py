# ==============================================================================
# MediaVault Pro v7.0 (FastAPI) — Catalog Search, Prefetch, Recommendations & Calendar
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
from integrations.recommendations import get_personalized_recommendations

router = APIRouter(tags=["Central Catalog, Recommendations & Release Calendar"])


@router.get("/api/search")
def api_search(request: Request, user: dict = Depends(get_current_user)):
    q_str = (request.query_params.get("q") or "").strip()
    m_type = (request.query_params.get("type") or "movie").strip().lower()
    if not q_str:
        return search_local_catalog("", m_type, limit=16, exclude_user_id=user["id"])
    return search_metadata(user["id"], q_str, m_type)


@router.get("/api/enrich/search")
def api_enrich_search(request: Request, user: dict = Depends(get_current_user)):
    """Searches AniList, MangaBaka, Comick, MangaDex, MangaUpdates & MAL without hiding owned titles."""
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


@router.get("/api/catalog/recommendations")
def api_catalog_recommendations(request: Request, user: dict = Depends(get_current_user)):
    """Local 'Because You Rated 8+...' discovery feed (zero auth required)."""
    m_type = (request.query_params.get("type") or "all").strip().lower()
    try:
        limit = min(max(int(request.query_params.get("limit") or 24), 4), 40)
    except ValueError:
        limit = 24
    return get_personalized_recommendations(user["id"], media_type=m_type, limit=limit)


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