# ==============================================================================
# MediaVault Pro v6.2 — Trakt.tv Pull, Push & Automatic Refresh-Token Rotation
# ==============================================================================
# [STUDY NOTE]:
# - Demonstrates automatic OAuth `refresh_token` rotation when an API returns
#   HTTP 401 (`_trakt_request_with_refresh` -> `refresh_trakt_token`).
# ==============================================================================

from database import (
    get_all_items,
    save_items_batch,
    get_user_settings,
    update_user_settings,
    deduplicate_user_vault,
    add_user_notification,
    log_error,
)
from integrations.http_client import (
    http_json_request,
    get_effective_oauth_creds,
    _resolve_active_token,
)
from services.sync_service import compute_pull_dry_run, preserve_caught_up_status


def _trakt_request_with_refresh(
    user_id: str,
    url: str,
    method: str = "GET",
    token: str = None,
    client_id: str = None,
    json_body=None,
):
    headers = {
        "Authorization": f"Bearer {token}",
        "trakt-api-version": "2",
        "trakt-api-key": client_id,
        "Content-Type": "application/json",
    }
    try:
        return http_json_request(url, method, headers=headers, json_body=json_body, user_id=user_id)
    except Exception as e:
        if "401" in str(e):
            new_tok = refresh_trakt_token(user_id)
            if new_tok:
                headers["Authorization"] = f"Bearer {new_tok}"
                return http_json_request(url, method, headers=headers, json_body=json_body, user_id=user_id)
            raise ValueError(
                "Trakt token is unauthorized or expired. Click 'Unlink' under Trakt and '1-Click Connect Trakt'."
            ) from e
        raise


def refresh_trakt_token(user_id: str):
    settings = get_user_settings(user_id)
    refresh_tok = settings.get("trakt_refresh_token", "").strip()
    client_id, client_secret = get_effective_oauth_creds(user_id, "trakt")
    if not refresh_tok or not client_id:
        return None
    payload = {
        "refresh_token": refresh_tok,
        "client_id": client_id,
        "grant_type": "refresh_token",
    }
    if client_secret:
        payload["client_secret"] = client_secret
    try:
        token_data = http_json_request("https://api.trakt.tv/oauth/token", "POST", json_body=payload, user_id=user_id)
        new_acc = (token_data.get("access_token") or "").strip()
        if new_acc:
            to_save = {"trakt_access_token": new_acc}
            if token_data.get("refresh_token"):
                to_save["trakt_refresh_token"] = token_data["refresh_token"].strip()
            update_user_settings(user_id, to_save)
            return new_acc
    except Exception as e:
        log_error("TRAKT_REFRESH", "Token refresh failed", str(e), user_id=user_id)
    return None


def _classify_trakt_show_type(media_obj: dict, match: dict = None) -> str:
    if match and match.get("type") in ("anime", "manga", "novel"):
        return match["type"]
    country = (media_obj.get("country") or "").lower()
    genres_lower = [str(g).lower() for g in (media_obj.get("genres") or [])]
    if "anime" in genres_lower or "donghua" in genres_lower or (country in ("jp", "cn") and "animation" in genres_lower):
        return "anime"
    return "tv"


def pull_from_trakt(user_id: str, override_token: str = None, dry_run: bool = False):
    token = _resolve_active_token(user_id, "trakt", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "trakt")
    if not token or not client_id:
        raise ValueError("Trakt OAuth not connected.")

    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    batch = []

    try:
        watched_shows = _trakt_request_with_refresh(
            user_id,
            "https://api.trakt.tv/sync/watched/shows?extended=full",
            "GET",
            token=token,
            client_id=client_id,
        )
        for entry in watched_shows if isinstance(watched_shows, list) else []:
            show = entry.get("show") or {}
            ids = show.get("ids") or {}
            trakt_id = ids.get("trakt")
            if not trakt_id:
                continue
            title = show.get("title", "Untitled")
            genres = [g.title() for g in (show.get("genres") or [])]
            if (show.get("country") or "").lower() == "kr" and "K-Drama" not in genres:
                genres.insert(0, "K-Drama")
            match = next(
                (i for i in existing_items if i.get("traktId") == trakt_id or i.get("title", "").lower() == title.lower()),
                None,
            )
            v_type = _classify_trakt_show_type(show, match=match)

            eps_watched = sum(len(s.get("episodes") or []) for s in (entry.get("seasons") or []))
            total_eps = int(show.get("aired_episodes") or 0)
            v_status = "Completed" if (total_eps > 0 and eps_watched >= total_eps) else "Watching"
            v_status = preserve_caught_up_status(match, v_status, eps_watched)

            batch.append({
                **(match or {}),
                "id": match["id"] if match else f"trakt-{v_type}-{trakt_id}",
                "type": v_type,
                "traktId": trakt_id,
                "tmdbId": ids.get("tmdb") or (match.get("tmdbId") if match else None),
                "imdbId": ids.get("imdb") or (match.get("imdbId") if match else None),
                "title": match["title"] if (match and match.get("title")) else title,
                "altTitles": match.get("altTitles", "") if match else "",
                "thumbnail": match.get("thumbnail", "") if match else "",
                "status": v_status,
                "progress": eps_watched,
                "total": total_eps,
                "genres": genres or (match.get("genres", []) if match else []),
                "description": show.get("overview") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
                "season_year": int(show.get("year") or (match.get("season_year") if match else 0) or 0),
            })
    except Exception as e:
        log_error("TRAKT_PULL_WATCHED", "Failed pulling watched shows", str(e), user_id=user_id)

    try:
        watchlist = _trakt_request_with_refresh(
            user_id,
            "https://api.trakt.tv/sync/watchlist/all?extended=full",
            "GET",
            token=token,
            client_id=client_id,
        )
        for entry in watchlist if isinstance(watchlist, list) else []:
            mtype = entry.get("type")
            media_obj = entry.get("show") or entry.get("movie") or {}
            ids = media_obj.get("ids") or {}
            trakt_id = ids.get("trakt")
            if not trakt_id:
                continue
            title = media_obj.get("title", "Untitled")
            match = next(
                (i for i in existing_items if i.get("traktId") == trakt_id or i.get("title", "").lower() == title.lower()),
                None,
            )
            v_type = "movie" if mtype == "movie" else _classify_trakt_show_type(media_obj, match=match)
            genres = [g.title() for g in (media_obj.get("genres") or [])]
            if (media_obj.get("country") or "").lower() == "kr" and "K-Drama" not in genres:
                genres.insert(0, "K-Drama")

            if not any(b.get("traktId") == trakt_id for b in batch):
                batch.append({
                    **(match or {}),
                    "id": match["id"] if match else f"trakt-{v_type}-{trakt_id}",
                    "type": v_type,
                    "traktId": trakt_id,
                    "tmdbId": ids.get("tmdb") or (match.get("tmdbId") if match else None),
                    "imdbId": ids.get("imdb") or (match.get("imdbId") if match else None),
                    "title": match["title"] if (match and match.get("title")) else title,
                    "altTitles": match.get("altTitles", "") if match else "",
                    "thumbnail": match.get("thumbnail", "") if match else "",
                    "status": match.get("status") if match else "Plan to Watch",
                    "progress": int(match.get("progress") or 0) if match else 0,
                    "total": int(media_obj.get("aired_episodes") or (match.get("total") if match else 0) or 0),
                    "genres": genres or (match.get("genres", []) if match else []),
                    "description": media_obj.get("overview") or (match.get("description", "") if match else ""),
                    "is_shared": bool(match.get("is_shared", False)) if match else False,
                    "season_year": int(media_obj.get("year") or (match.get("season_year") if match else 0) or 0),
                })
    except Exception as e:
        log_error("TRAKT_PULL_WATCHLIST", "Failed pulling watchlist", str(e), user_id=user_id)

    if dry_run:
        return compute_pull_dry_run(existing_items, batch, "Trakt.tv")

    snap_id = save_items_batch(user_id, batch, source="api", snapshot_label="Trakt Pull")
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "Trakt Pull Complete",
        f"Synced {len(batch)} titles from Trakt.tv (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(batch), "snapshot_id": snap_id}


def push_to_trakt(user_id: str, items: list, override_token: str = None, dry_run: bool = False):
    token = _resolve_active_token(user_id, "trakt", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "trakt")
    if not token or not client_id:
        raise ValueError("Trakt OAuth not connected.")

    watchlist_movies, watchlist_shows = [], []
    history_movies, history_shows = [], []
    skipped, failed, local_only_skipped = 0, 0, 0

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        v_type = item.get("type", "tv")
        if v_type in ("manga", "novel"):
            skipped += 1
            continue
        ids = {}
        if item.get("traktId"):
            ids["trakt"] = int(item["traktId"])
        if item.get("tmdbId"):
            ids["tmdb"] = int(item["tmdbId"])
        if item.get("imdbId"):
            ids["imdb"] = item["imdbId"]

        entry = {"title": item.get("title")}
        if ids:
            entry["ids"] = ids

        st = item.get("status", "Watching")
        if st in ("Plan to Watch", "Plan to Read", "To Review", "Watching", "Caught Up", "On Hold"):
            (watchlist_movies if v_type == "movie" else watchlist_shows).append(entry)
        elif st == "Completed":
            (history_movies if v_type == "movie" else history_shows).append(entry)
        else:
            skipped += 1

    if dry_run:
        would_sync = len(watchlist_movies) + len(watchlist_shows) + len(history_movies) + len(history_shows)
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "Trakt.tv",
            "would_sync_count": would_sync,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": (watchlist_movies + watchlist_shows + history_movies + history_shows)[:12],
        }

    synced = 0
    if watchlist_movies or watchlist_shows:
        try:
            _trakt_request_with_refresh(
                user_id,
                "https://api.trakt.tv/sync/watchlist",
                "POST",
                token=token,
                client_id=client_id,
                json_body={"movies": watchlist_movies, "shows": watchlist_shows},
            )
            synced += len(watchlist_movies) + len(watchlist_shows)
        except Exception as e:
            failed += len(watchlist_movies) + len(watchlist_shows)
            log_error("TRAKT_PUSH_WATCHLIST", "Failed pushing Trakt watchlist", str(e), user_id=user_id)

    if history_movies or history_shows:
        try:
            _trakt_request_with_refresh(
                user_id,
                "https://api.trakt.tv/sync/history",
                "POST",
                token=_resolve_active_token(user_id, "trakt", override_token),
                client_id=client_id,
                json_body={"movies": history_movies, "shows": history_shows},
            )
            synced += len(history_movies) + len(history_shows)
        except Exception as e:
            failed += len(history_movies) + len(history_shows)
            log_error("TRAKT_PUSH_HISTORY", "Failed pushing Trakt history", str(e), user_id=user_id)

    if len(items) > 1:
        add_user_notification(
            user_id,
            "Trakt Push Summary",
            f"Synced {synced} titles. Skipped: {skipped} (Local-only excluded: {local_only_skipped}), Failed: {failed}.",
            badge="SYNC",
        )
    return {"synced": synced, "skipped": skipped, "failed": failed, "local_only_excluded": local_only_skipped}