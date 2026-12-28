# ==============================================================================
# MediaVault Pro v6.2 (FastAPI) — Shared Pydantic Schemas (schemas.py)
# ==============================================================================
# [STUDY NOTE - FastAPI, MCP & LangGraph]:
# - In FastAPI, Pydantic `BaseModel` classes validate incoming JSON bodies automatically.
# - This is the exact same pattern used to define Tool inputs in MCP (Model Context
#   Protocol) and structured LLM outputs / state schemas in LangChain & LangGraph.
# ==============================================================================

from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, ConfigDict, Field


class FlexibleModel(BaseModel):
    """Base schema that ignores or preserves extra fields sent by the frontend."""
    model_config = ConfigDict(extra="allow")


# --- Authentication & User Account Schemas ---
class AuthCredentialsRequest(FlexibleModel):
    username: str = Field(default="", description="Account username")
    password: str = Field(default="", description="Account password or passphrase")


class UserPreferencesRequest(FlexibleModel):
    share_list: Optional[bool] = None
    new_username: Optional[str] = None
    new_password: Optional[str] = None


class AdminUserActionRequest(FlexibleModel):
    action: str = Field(default="", description="create | toggle_lock | reset_password | delete")
    user_id: Optional[str] = None
    username: Optional[str] = None
    password: Optional[str] = None
    new_password: Optional[str] = None
    role: Optional[str] = "user"
    is_locked: Optional[bool] = False


# --- Media Vault & Sharing Schemas ---
class MediaItemSchema(FlexibleModel):
    id: Optional[str] = None
    type: Optional[str] = "anime"
    anilistId: Optional[int] = None
    malId: Optional[int] = None
    simklId: Optional[int] = None
    traktId: Optional[int] = None
    tmdbId: Optional[int] = None
    imdbId: Optional[str] = None
    title: Optional[str] = ""
    altTitles: Optional[str] = ""
    thumbnail: Optional[str] = ""
    status: Optional[str] = None
    progress: Optional[int] = 0
    total: Optional[int] = 0
    progress_unit: Optional[str] = ""
    score: Optional[int] = 0
    rewatch_count: Optional[int] = 0
    notes: Optional[str] = ""
    genres: Optional[Union[List[str], str]] = None
    custom_tags: Optional[Union[List[str], str]] = None
    links: Optional[str] = ""
    description: Optional[str] = ""
    is_shared: Optional[bool] = False
    release_status: Optional[str] = ""
    next_airing_ep: Optional[int] = 0
    next_airing_at: Optional[int] = 0
    airing_day: Optional[str] = ""
    release_season: Optional[str] = ""
    season_year: Optional[int] = 0
    sequel_alert: Optional[str] = ""
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    last_consumed_at: Optional[str] = None
    drop_reason: Optional[str] = ""
    adaptation_note: Optional[str] = ""
    source_credit: Optional[str] = ""
    sync_locked: Optional[bool] = False
    local_only: Optional[bool] = False
    is_archived: Optional[bool] = False
    is_trashed: Optional[bool] = False


class ShareItemsRequest(FlexibleModel):
    mode: str = "single"
    status: Optional[str] = None
    item_id: Optional[str] = None
    is_shared: bool = False


class CloneItemsRequest(FlexibleModel):
    items: List[Dict[str, Any]] = Field(default_factory=list)


class BulkUpdateRequest(FlexibleModel):
    item_ids: List[str] = Field(default_factory=list)
    updates: Dict[str, Any] = Field(default_factory=dict)


class ImportBatchRequest(FlexibleModel):
    items: List[Dict[str, Any]] = Field(default_factory=list)
    conflict_mode: str = "preserve_local"


class RestoreFieldRequest(FlexibleModel):
    item_id: Optional[str] = None
    field: Optional[str] = None


class ConsistencyCheckRequest(FlexibleModel):
    auto_repair: bool = True


# --- Notifications, Reminders & Undo Schemas ---
class NotificationActionRequest(FlexibleModel):
    action: str = "add"
    id: Optional[str] = None
    title: Optional[str] = "App Notification"
    message: Optional[str] = ""
    badge: Optional[str] = "INFO"
    thumbnail: Optional[str] = ""


class ReminderActionRequest(FlexibleModel):
    reminder_key: str = ""
    action: str = "checked"


class UndoRestoreRequest(FlexibleModel):
    snapshot_id: Optional[str] = None


# --- OAuth, Sync & Catalog Schemas ---
class OAuthStartRequest(FlexibleModel):
    provider: Optional[str] = "mal"


class OAuthDisconnectRequest(FlexibleModel):
    provider: str = ""


class CatalogPrefetchRequest(FlexibleModel):
    pages: int = 2


class ProviderSyncRequest(FlexibleModel):
    items: List[Dict[str, Any]] = Field(default_factory=list)
    dry_run: bool = False


# --- Admin & Network Schemas ---
class TailscaleServeRequest(FlexibleModel):
    action: str = "start"


class RestoreBackupRequest(FlexibleModel):
    filename: Optional[str] = None


class AdminErrorLogActionRequest(FlexibleModel):
    action: Optional[str] = None


class ImportBatchRequest(FlexibleModel):
    items: List[Dict[str, Any]] = Field(default_factory=list)
    conflict_mode: str = "preserve_local"
    auto_enrich: bool = True


class EnrichVaultRequest(FlexibleModel):
    item_ids: Optional[List[str]] = None
    media_type: Optional[str] = None
    only_missing: bool = True