# ==============================================================================
# MediaVault Pro v6.4 — External Integrations Package Exports (integrations/__init__.py)
# ==============================================================================

from integrations.http_client import (
    http_json_request,
    get_effective_oauth_creds,
    _resolve_active_token,
)
from integrations.oauth import (
    build_oauth_authorize_url,
    handle_oauth_callback,
    revoke_oauth_provider_tokens,
)
from integrations.anilist import (
    _extract_sequel_alert,
    pull_from_anilist,
    push_to_anilist,
)
from integrations.mal import (
    _enrich_mal_items_with_anilist,
    pull_from_mal,
    push_to_mal,
)
from integrations.comick import (
    search_comick_titles,
    pull_from_comick,
    push_to_comick,
)
from integrations.mangabaka import (
    search_mangabaka_series,
    lookup_mangabaka_by_source,
    pull_from_mangabaka,
    push_to_mangabaka,
)
from integrations.mangaupdates import (
    fetch_mangaupdates_series,
    search_mangaupdates_series,
    lookup_mangaupdates_metadata,
)
from integrations.simkl import (
    pull_from_simkl,
    push_to_simkl,
)
from integrations.trakt import (
    _trakt_request_with_refresh,
    refresh_trakt_token,
    _classify_trakt_show_type,
    pull_from_trakt,
    push_to_trakt,
)
from integrations.catalog_search import (
    _prefetch_superhero_movies_and_shows,
    prefetch_central_catalog,
    search_metadata,
    _build_external_urls,
    get_release_calendar_and_alerts,
)
from services.sync_service import (
    compute_pull_dry_run as _compute_pull_dry_run,
    preserve_caught_up_status as _preserve_caught_up_status,
)

__all__ = [
    "http_json_request",
    "get_effective_oauth_creds",
    "_resolve_active_token",
    "build_oauth_authorize_url",
    "handle_oauth_callback",
    "revoke_oauth_provider_tokens",
    "_extract_sequel_alert",
    "pull_from_anilist",
    "push_to_anilist",
    "_enrich_mal_items_with_anilist",
    "pull_from_mal",
    "push_to_mal",
    "search_comick_titles",
    "pull_from_comick",
    "push_to_comick",
    "search_mangabaka_series",
    "lookup_mangabaka_by_source",
    "pull_from_mangabaka",
    "push_to_mangabaka",
    "fetch_mangaupdates_series",
    "search_mangaupdates_series",
    "lookup_mangaupdates_metadata",
    "pull_from_simkl",
    "push_to_simkl",
    "_trakt_request_with_refresh",
    "refresh_trakt_token",
    "_classify_trakt_show_type",
    "pull_from_trakt",
    "push_to_trakt",
    "_prefetch_superhero_movies_and_shows",
    "prefetch_central_catalog",
    "search_metadata",
    "_build_external_urls",
    "get_release_calendar_and_alerts",
    "_compute_pull_dry_run",
    "_preserve_caught_up_status",
]