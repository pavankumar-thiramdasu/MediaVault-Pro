# ==============================================================================
# MediaVault Pro v6.2 — Simkl Pull & Push Integration (integrations/simkl.py)
# ==============================================================================
# [STUDY NOTE]:
# - Syncs Anime, Movies, and TV Shows with Simkl (`https://api.simkl.com/sync/...`).
# - Normalizes Korean dramas (`country == "KR"`) into the `tv` category with
#   `"K-Drama"` in the `genres` array.
# ==============================================================================

from database import (
    get_all_items,
    save_items_batch,
    upsert_catalog_items,
    deduplicate_user_vault,
    add_user_notification,
)
from integrations.http_client import (
    http_json_request,
    get_effective_oauth_creds,
    _resolve_active_token,
)
from services.sync_service import compute_pull_dry_run, preserve_caught_up_status


def pull_from_simkl(user_id: str, override_token: str = None, dry_run: bool = False):
    token = _resolve_active_token(user_id, "simkl", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "simkl")
    if not token or not client_id:
        raise ValueError("Simkl OAuth not connected.")

    headers = {
        "Authorization": f"Bearer {token}",
        "simkl-api-key": client_id,
    }
    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    batch = []
    catalog_batch = []

    status_map = {
        "watching": "Watching",
        "completed": "Completed",
        "hold": "On Hold",
        "dropped": "Dropped",
        "plantowatch": "Plan to Watch",
    }

    for endpoint_type, key_name in [("anime", "anime"), ("movies", "movies"), ("shows", "shows")]:
        url = f"https://api.simkl.com/sync/all-items/{endpoint_type}?extended=full"
        res = http_json_request(url, "GET", headers=headers, user_id=user_id)
        entries = res.get(key_name) or []

        for entry in entries:
            media_obj = entry.get("show") or entry.get("movie") or entry.get("anime") or {}
            ids = media_obj.get("ids") or {}
            simkl_id = ids.get("simkl")
            if not simkl_id:
                continue

            title = media_obj.get("title", "Untitled")
            country = (media_obj.get("country") or "").upper()
            genres = list(media_obj.get("genres") or [])
            genres_lower = [str(g).lower() for g in genres]

            if endpoint_type == "movies":
                v_type = "movie"
            elif (
                endpoint_type == "anime"
                or ids.get("mal")
                or ids.get("anilist")
                or "anime" in genres_lower
                or (country in ("JP", "CN") and "animation" in genres_lower)
            ):
                v_type = "anime"
            else:
                v_type = "tv"
                if country == "KR" and "K-Drama" not in genres:
                    genres.insert(0, "K-Drama")

            match = next(
                (
                    i for i in existing_items
                    if i.get("simklId") == simkl_id
                    or (ids.get("mal") and i.get("malId") == ids.get("mal"))
                    or i.get("title", "").lower() == title.lower()
                ),
                None,
            )
            if match and match.get("type") in ("anime", "manga", "novel"):
                v_type = match["type"]

            raw_st = (entry.get("status") or "watching").lower()
            v_status = status_map.get(raw_st, "Watching")
            total_eps = int(media_obj.get("total_episodes") or (1 if v_type == "movie" else 0))
            watched_cnt = int(
                entry.get("watched_episodes_count")
                or (1 if (v_type == "movie" and v_status == "Completed") else 0)
            )
            v_status = preserve_caught_up_status(match, v_status, watched_cnt)

            poster_hash = media_obj.get("poster")
            thumb = f"https://simkl.in/posters/{poster_hash}_m.jpg" if poster_hash else ""

            item_payload = {
                **(match or {}),
                "id": match["id"] if match else f"simkl-{v_type}-{simkl_id}",
                "type": v_type,
                "simklId": simkl_id,
                "malId": ids.get("mal") or (match.get("malId") if match else None),
                "tmdbId": ids.get("tmdb") or (match.get("tmdbId") if match else None),
                "imdbId": ids.get("imdb") or (match.get("imdbId") if match else None),
                "title": match["title"] if (match and match.get("title")) else title,
                "altTitles": match.get("altTitles", "") if match else "",
                "thumbnail": thumb or (match.get("thumbnail", "") if match else ""),
                "status": v_status,
                "progress": watched_cnt,
                "total": total_eps,
                "score": int(entry.get("user_rating") or (match.get("score") if match else 0) or 0),
                "genres": genres or (match.get("genres", []) if match else []),
                "description": media_obj.get("overview") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
                "season_year": int(media_obj.get("year") or (match.get("season_year") if match else 0) or 0),
            }
            batch.append(item_payload)
            catalog_batch.append({
                **item_payload,
                "catalog_key": f"simkl-{v_type}-{simkl_id}",
            })

    if dry_run:
        return compute_pull_dry_run(existing_items, batch, "Simkl")

    snap_id = save_items_batch(user_id, batch, source="api", snapshot_label="Simkl Pull")
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "Simkl Pull Complete",
        f"Synced {len(batch)} titles from Simkl (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(batch), "snapshot_id": snap_id}


def push_to_simkl(user_id: str, items: list, override_token: str = None, dry_run: bool = False):
    token = _resolve_active_token(user_id, "simkl", override_token)
    client_id, _ = get_effective_oauth_creds(user_id, "simkl")
    if not token or not client_id:
        raise ValueError("Simkl OAuth not connected.")

    headers = {
        "Authorization": f"Bearer {token}",
        "simkl-api-key": client_id,
        "Content-Type": "application/json",
    }
    simkl_status_map = {
        "Watching": "watching",
        "Reading": "watching",
        "Caught Up": "watching",
        "Completed": "completed",
        "On Hold": "hold",
        "Dropped": "dropped",
        "Plan to Watch": "plantowatch",
        "Plan to Read": "plantowatch",
        "To Review": "plantowatch",
    }
    movie_status_map = {
        "Completed": "completed",
        "Dropped": "dropped",
        "Watching": "plantowatch",
        "On Hold": "plantowatch",
        "Plan to Watch": "plantowatch",
        "To Review": "plantowatch",
    }

    movies_payload, shows_payload, anime_payload = [], [], []
    skipped, local_only_skipped = 0, 0

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        v_type = item.get("type", "anime")
        if v_type in ("manga", "novel"):
            skipped += 1
            continue
        ids = {}
        if item.get("simklId"):
            ids["simkl"] = int(item["simklId"])
        if item.get("imdbId"):
            ids["imdb"] = item["imdbId"]
        if item.get("tmdbId"):
            ids["tmdb"] = int(item["tmdbId"])
        if item.get("malId"):
            ids["mal"] = int(item["malId"])

        to_status = (
            movie_status_map.get(item.get("status"), "plantowatch")
            if v_type == "movie"
            else simkl_status_map.get(item.get("status"), "watching")
        )
        obj = {"title": item.get("title"), "to": to_status}
        if ids:
            obj["ids"] = ids

        if v_type == "movie":
            movies_payload.append(obj)
        elif v_type == "anime":
            anime_payload.append(obj)
        else:
            shows_payload.append(obj)

    total_to_sync = len(movies_payload) + len(shows_payload) + len(anime_payload)
    if dry_run:
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "Simkl",
            "would_sync_count": total_to_sync,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": (movies_payload + shows_payload + anime_payload)[:12],
        }

    if total_to_sync == 0:
        return {"synced": 0, "skipped": skipped, "failed": 0, "local_only_excluded": local_only_skipped}

    try:
        http_json_request(
            "https://api.simkl.com/sync/add-to-list",
            "POST",
            headers=headers,
            json_body={"movies": movies_payload, "shows": shows_payload, "anime": anime_payload},
            user_id=user_id,
        )
        if len(items) > 1:
            add_user_notification(
                user_id,
                "Simkl Push Summary",
                f"Synced {total_to_sync} titles. Skipped: {skipped} (Local-only excluded: {local_only_skipped}).",
                badge="SYNC",
            )
        return {"synced": total_to_sync, "skipped": skipped, "failed": 0, "local_only_excluded": local_only_skipped}
    except Exception as e:
        if "403" in str(e):
            raise ValueError(
                "Simkl returned 403 (Insufficient Scope). Click 'Unlink' on Simkl and '1-Click Connect Simkl' once to grant media:write permission!"
            ) from e
        raise