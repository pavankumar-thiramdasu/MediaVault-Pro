# ==============================================================================
# MediaVault Pro v6.3 — Provider Sync & Dry-Run Workflow Service (services/sync_service.py)
# ==============================================================================
# [STUDY NOTE]:
# - Centralizes the dry-run diff calculator (`compute_pull_dry_run`), the
#   "Caught Up" status preservation rule, and provider sync dispatching across
#   AniList, MyAnimeList, Simkl, Trakt.tv, and Comick.dev.
# ==============================================================================

from database.connection import redact_secrets
from database.repositories.backups import log_error


def compute_pull_dry_run(existing_items: list, incoming_batch: list, provider_label: str) -> dict:
    """Computes a non-destructive preview of what a provider Pull will add, update, or skip."""
    by_id = {str(i["id"]): i for i in existing_items}
    to_add, to_update, locked_skipped, unchanged = [], [], [], []

    for inc in incoming_batch:
        loc = by_id.get(str(inc.get("id")))
        if not loc:
            to_add.append({
                "title": inc.get("title"),
                "type": inc.get("type"),
                "status": inc.get("status"),
                "progress": inc.get("progress", 0),
            })
        elif loc.get("sync_locked") or loc.get("local_only"):
            locked_skipped.append({
                "title": loc.get("title"),
                "reason": "Protected by Sync Lock / Local-Only",
            })
        else:
            prog_diff = int(inc.get("progress") or 0) != int(loc.get("progress") or 0)
            st_diff = inc.get("status") != loc.get("status") and not (
                loc.get("status") == "Caught Up" and inc.get("status") in ("Watching", "Reading")
            )
            if prog_diff or st_diff:
                to_update.append({
                    "title": inc.get("title"),
                    "local": f"{loc.get('status')} ({loc.get('progress', 0)})",
                    "remote": f"{inc.get('status')} ({inc.get('progress', 0)})",
                })
            else:
                unchanged.append(inc.get("title"))

    return {
        "dry_run": True,
        "direction": "pull",
        "provider": provider_label,
        "total_remote": len(incoming_batch),
        "to_add_count": len(to_add),
        "to_update_count": len(to_update),
        "locked_skipped_count": len(locked_skipped),
        "unchanged_count": len(unchanged),
        "sample_adds": to_add[:12],
        "sample_updates": to_update[:12],
        "sample_locked": locked_skipped[:8],
    }


def preserve_caught_up_status(match: dict, mapped_st: str, remote_prog: int) -> str:
    """Preserves the user's local 'Caught Up' status when a remote provider reports 'Watching'/'Reading'."""
    if not match:
        return mapped_st
    if match.get("status") == "Caught Up" and mapped_st in ("Watching", "Reading"):
        return "Caught Up"
    return mapped_st


# Aliases for internal backward compatibility
_compute_pull_dry_run = compute_pull_dry_run
_preserve_caught_up_status = preserve_caught_up_status


def execute_provider_sync(user_id: str, provider: str, direction: str, items: list = None, dry_run: bool = False):
    """
    Dispatches a Pull or Push sync operation to the requested provider module.
    Always retrieves the user's encrypted OAuth token from SQLite on the backend.
    Returns (ok: bool, result_dict: dict, status_code: int).
    """
    from integrations.anilist import pull_from_anilist, push_to_anilist
    from integrations.mal import pull_from_mal, push_to_mal
    from integrations.simkl import pull_from_simkl, push_to_simkl
    from integrations.trakt import pull_from_trakt, push_to_trakt
    from integrations.comick import pull_from_comick, push_to_comick

    provider = str(provider or "").lower().strip()
    direction = str(direction or "").lower().strip()
    if provider not in ("anilist", "mal", "simkl", "trakt", "comick") or direction not in ("pull", "push"):
        return False, {"error": "Endpoint not found"}, 404

    items_list = items if isinstance(items, list) else []
    tok = None  # Always resolved from encrypted user_settings in SQLite

    try:
        if provider == "anilist":
            res = (
                pull_from_anilist(user_id, tok, dry_run=dry_run)
                if direction == "pull"
                else push_to_anilist(user_id, items_list, tok, dry_run=dry_run)
            )
        elif provider == "mal":
            res = (
                pull_from_mal(user_id, tok, dry_run=dry_run)
                if direction == "pull"
                else push_to_mal(user_id, items_list, tok, dry_run=dry_run)
            )
        elif provider == "simkl":
            res = (
                pull_from_simkl(user_id, tok, dry_run=dry_run)
                if direction == "pull"
                else push_to_simkl(user_id, items_list, tok, dry_run=dry_run)
            )
        elif provider == "comick":
            res = (
                pull_from_comick(user_id, tok, dry_run=dry_run)
                if direction == "pull"
                else push_to_comick(user_id, items_list, tok, dry_run=dry_run)
            )
        else:
            res = (
                pull_from_trakt(user_id, tok, dry_run=dry_run)
                if direction == "pull"
                else push_to_trakt(user_id, items_list, tok, dry_run=dry_run)
            )
        return True, {"success": True, **res}, 200
    except Exception as e:
        log_error("API_SYNC_ENDPOINT", f"Error on /api/{provider}/{direction}", str(e), user_id=user_id)
        return False, {"error": redact_secrets(str(e))}, 400