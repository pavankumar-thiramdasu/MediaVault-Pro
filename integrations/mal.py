# ==============================================================================
# MediaVault Pro v6.2 — MyAnimeList REST v2 Pull, Delta Push & AniList Enrichment
# ==============================================================================
# [STUDY NOTE]:
# - Pulls and pushes user lists via the official MyAnimeList v2 REST API
#   (`https://api.myanimelist.net/v2/...`).
# - Cross-enriches pulled MAL anime entries with AniList's public GraphQL API so
#   MAL users also get live episode countdowns and sequel alerts.
# ==============================================================================

import time
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone

from database import (
    get_all_items,
    save_item,
    save_items_batch,
    upsert_catalog_items,
    search_local_catalog,
    deduplicate_user_vault,
    add_user_notification,
    log_error,
    _normalize_title,
)
from integrations.http_client import http_json_request, _resolve_active_token
from integrations.anilist import _extract_sequel_alert
from services.sync_service import compute_pull_dry_run, preserve_caught_up_status


def _enrich_mal_items_with_anilist(
    batch_to_save: list,
    user_anilist_ids: set,
    user_mal_ids: set,
    user_norm_titles: set,
    user_id: str = "",
):
    anime_items = [
        it for it in batch_to_save
        if it.get("type") == "anime"
        and it.get("malId")
        and (
            not it.get("anilistId")
            or not it.get("release_season")
            or it.get("release_status") in ("", "RELEASING", "NOT_YET_RELEASED")
        )
    ]
    if not anime_items:
        return

    mal_id_list = [int(it["malId"]) for it in anime_items]
    query = """
    query ($malIds: [Int]) {
        Page(page: 1, perPage: 35) {
            media(idMal_in: $malIds, type: ANIME) {
                id idMal status season seasonYear
                nextAiringEpisode { episode airingAt }
                relations {
                    edges {
                        relationType
                        node {
                            id idMal type status season seasonYear
                            title { english romaji native }
                            nextAiringEpisode { episode airingAt }
                        }
                    }
                }
            }
        }
    }
    """
    enrichment_map = {}
    for idx in range(0, len(mal_id_list), 35):
        chunk = mal_id_list[idx:idx + 35]
        try:
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={"query": query, "variables": {"malIds": chunk}},
                user_id=user_id,
                max_retries=2,
            )
            media_nodes = (res.get("data") or {}).get("Page", {}).get("media") or []
            for m in media_nodes:
                if m.get("idMal"):
                    enrichment_map[int(m["idMal"])] = m
            time.sleep(1.0)
        except Exception as e:
            log_error("MAL_ANILIST_ENRICH", "Batch sequel enrichment paused", str(e), user_id=user_id)
            break

    for it in anime_items:
        m = enrichment_map.get(int(it["malId"]))
        if not m:
            continue
        if m.get("id") and not it.get("anilistId"):
            it["anilistId"] = m["id"]
            user_anilist_ids.add(m["id"])
        if m.get("status"):
            it["release_status"] = m["status"]
        if m.get("season") and not it.get("release_season"):
            it["release_season"] = str(m["season"]).upper()
        if m.get("seasonYear") and not it.get("season_year"):
            it["season_year"] = int(m["seasonYear"])
        next_air = m.get("nextAiringEpisode") or {}
        next_ep = int(next_air.get("episode") or 0)
        next_at = int(next_air.get("airingAt") or 0)
        if next_ep > 0:
            it["next_airing_ep"] = next_ep
        if next_at > 0:
            it["next_airing_at"] = next_at
            try:
                it["airing_day"] = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
            except Exception:
                pass
        rel_edges = (m.get("relations") or {}).get("edges") or []
        seq_alert, _ = _extract_sequel_alert(rel_edges, user_anilist_ids, user_mal_ids, user_norm_titles)
        if seq_alert:
            it["sequel_alert"] = seq_alert


def pull_from_mal(user_id: str, override_token: str = None, dry_run: bool = False):
    token = _resolve_active_token(user_id, "mal", override_token)
    if not token:
        raise ValueError("Missing MAL Access Token. Click '1-Click Connect MAL' first.")

    headers = {"Authorization": f"Bearer {token}", "User-Agent": "MediaVaultPro/6.2"}
    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    user_anilist_ids = {i.get("anilistId") for i in existing_items if i.get("anilistId")}
    user_mal_ids = {i.get("malId") for i in existing_items if i.get("malId")}
    user_norm_titles = {_normalize_title(i.get("title")) for i in existing_items if i.get("title")}

    batch_to_save = []
    catalog_batch = []

    for mtype in ["anime", "manga"]:
        endpoint = (
            f"https://api.myanimelist.net/v2/users/@me/{mtype}list?"
            f"fields=list_status,media_type,num_episodes,num_chapters,num_volumes,genres,synopsis,alternative_titles,status,start_season,mean&limit=500"
        )
        res = http_json_request(endpoint, "GET", headers=headers, user_id=user_id)
        for entry in res.get("data", []):
            node = entry.get("node", {})
            st = entry.get("list_status", {})
            mal_id = node.get("id")
            if mal_id:
                user_mal_ids.add(int(mal_id))

            mal_media_type = (node.get("media_type") or "").lower()
            if mtype == "anime":
                item_type = "anime"
            elif mal_media_type in ("light_novel", "novel"):
                item_type = "novel"
            else:
                item_type = "manga"

            raw_title = node.get("title", "Untitled")
            alt_titles_obj = node.get("alternative_titles", {})
            english_title = alt_titles_obj.get("en", "").strip()
            preferred_title = english_title if english_title else raw_title
            user_norm_titles.add(_normalize_title(preferred_title))

            raw_st = st.get("status", "")
            if item_type == "anime":
                status_map = {
                    "watching": "Watching",
                    "completed": "Completed",
                    "on_hold": "On Hold",
                    "dropped": "Dropped",
                    "plan_to_watch": "Plan to Watch",
                }
                vault_status = status_map.get(raw_st, "Watching")
                progress = st.get("num_episodes_watched", 0)
                total = node.get("num_episodes", 0)
            else:
                status_map = {
                    "reading": "Reading",
                    "completed": "Completed",
                    "on_hold": "On Hold",
                    "dropped": "Dropped",
                    "plan_to_read": "Plan to Read",
                }
                vault_status = status_map.get(raw_st, "Reading")
                progress = st.get("num_chapters_read") or st.get("num_volumes_read") or 0
                total = node.get("num_chapters") or node.get("num_volumes") or 0

            alt_list = []
            if english_title and raw_title != english_title:
                alt_list.append(raw_title)
            if alt_titles_obj.get("ja"):
                alt_list.append(alt_titles_obj["ja"])
            alt_list.extend(alt_titles_obj.get("synonyms", []))

            match = next(
                (i for i in existing_items if i.get("malId") == mal_id or i.get("title", "").lower() == preferred_title.lower()),
                None,
            )
            if match and match.get("type") == "novel" and mtype == "manga":
                item_type = "novel"

            vault_status = preserve_caught_up_status(match, vault_status, progress)
            final_title = match.get("title") if (match and match.get("title")) else preferred_title

            combined_alt = set()
            if match and match.get("altTitles"):
                for t in match.get("altTitles").split("|"):
                    if t.strip():
                        combined_alt.add(t.strip())
            for a in alt_list:
                if a and a.strip() and a.strip().lower() != final_title.lower():
                    combined_alt.add(a.strip())

            mal_air_st = (node.get("status") or "").lower()
            rel_status = (
                "RELEASING"
                if "currently" in mal_air_st
                else ("NOT_YET_RELEASED" if "not_yet" in mal_air_st else "FINISHED")
            )
            start_season_obj = node.get("start_season") or {}
            s_year = int(start_season_obj.get("year") or (match.get("season_year") if match else 0) or 0)
            s_season = str(start_season_obj.get("season") or (match.get("release_season") if match else "") or "").upper()
            remote_score = int(st.get("score") or 0)
            local_score = int(match.get("score") or 0) if match else 0

            item_obj = {
                **(match or {}),
                "id": match["id"] if match else f"mal-{item_type}-{mal_id}",
                "type": item_type,
                "malId": mal_id,
                "title": final_title,
                "altTitles": " | ".join(sorted(list(combined_alt))),
                "thumbnail": node.get("main_picture", {}).get("large")
                or node.get("main_picture", {}).get("medium")
                or (match.get("thumbnail", "") if match else ""),
                "status": vault_status,
                "progress": progress,
                "total": total,
                "score": remote_score or local_score,
                "genres": [g["name"] for g in node.get("genres", [])] if not (match and match.get("genres")) else match.get("genres"),
                "description": node.get("synopsis", "") or (match.get("description", "") if match else ""),
                "is_shared": bool(match.get("is_shared", False)) if match else False,
                "release_status": match.get("release_status") if (match and match.get("release_status")) else rel_status,
                "release_season": s_season,
                "season_year": s_year,
            }
            batch_to_save.append(item_obj)
            catalog_batch.append({
                **item_obj,
                "catalog_key": f"mal-{item_type}-{mal_id}",
                "mean_score": int(float(node.get("mean") or 0) * 10),
            })

    if not dry_run:
        _enrich_mal_items_with_anilist(batch_to_save, user_anilist_ids, user_mal_ids, user_norm_titles, user_id=user_id)
    else:
        return compute_pull_dry_run(existing_items, batch_to_save, "MyAnimeList")

    snap_id = save_items_batch(user_id, batch_to_save, source="api", snapshot_label="MAL Pull")
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "MAL Pull Complete",
        f"Imported {len(batch_to_save)} titles from MyAnimeList (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(batch_to_save), "snapshot_id": snap_id}


def push_to_mal(user_id: str, items: list, override_token: str = None, dry_run: bool = False):
    token = _resolve_active_token(user_id, "mal", override_token)
    if not token:
        raise ValueError("Missing MAL Access Token.")

    auth_headers = {
        "Authorization": f"Bearer {token}",
        "User-Agent": "MediaVaultPro/6.2",
    }
    form_headers = {
        **auth_headers,
        "Content-Type": "application/x-www-form-urlencoded",
    }

    remote_mal_state = {}
    if len(items) > 1 or dry_run:
        for mtype in ["anime", "manga"]:
            try:
                endpoint = f"https://api.myanimelist.net/v2/users/@me/{mtype}list?fields=list_status&limit=1000"
                res = http_json_request(endpoint, "GET", headers=auth_headers, user_id=user_id)
                for entry in res.get("data", []):
                    nid = (entry.get("node") or {}).get("id")
                    lst = entry.get("list_status") or {}
                    if nid:
                        rem_prog = int(lst.get("num_episodes_watched" if mtype == "anime" else "num_chapters_read") or 0)
                        remote_mal_state[(mtype, int(nid))] = (
                            lst.get("status", ""),
                            rem_prog,
                            int(lst.get("score") or 0),
                        )
            except Exception as e:
                log_error("MAL_DELTA_PREFETCH", f"Could not prefetch {mtype} list", str(e), user_id=user_id)

    synced, skipped, failed, local_only_skipped = 0, 0, 0, 0
    dry_run_changes = []

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        raw_type = item.get("type", "anime")
        if raw_type not in ("anime", "manga", "novel"):
            skipped += 1
            continue
        mtype = "anime" if raw_type == "anime" else "manga"
        mal_id = item.get("malId")
        title = item.get("title", "")

        if not mal_id and title and not dry_run:
            local_hits = search_local_catalog(title, raw_type, limit=1)
            if local_hits and local_hits[0].get("malId"):
                mal_id = local_hits[0]["malId"]
                item["malId"] = mal_id
                save_item(user_id, item, source="api")
            else:
                clean_q = title.split(":")[0].strip()[:45]
                q = urllib.parse.quote(clean_q)
                try:
                    s_res = http_json_request(
                        f"https://api.myanimelist.net/v2/{mtype}?q={q}&limit=1",
                        "GET",
                        headers=auth_headers,
                        user_id=user_id,
                        timeout=8,
                        max_retries=1,
                    )
                    nodes = s_res.get("data", [])
                    if nodes:
                        mal_id = nodes[0]["node"]["id"]
                        item["malId"] = mal_id
                        save_item(user_id, item, source="api")
                    time.sleep(0.35)
                except Exception:
                    skipped += 1
                    continue

        if not mal_id:
            skipped += 1
            continue

        st = item.get("status", "")
        prog = int(item.get("progress") or 0)
        score = int(item.get("score") or 0)

        if mtype == "anime":
            mal_st = {
                "Completed": "completed",
                "On Hold": "on_hold",
                "Dropped": "dropped",
                "Plan to Watch": "plan_to_watch",
                "Plan to Read": "plan_to_watch",
                "To Review": "plan_to_watch",
            }.get(st, "watching")
            form = {"status": mal_st, "num_watched_episodes": prog}
        else:
            mal_st = {
                "Completed": "completed",
                "On Hold": "on_hold",
                "Dropped": "dropped",
                "Plan to Read": "plan_to_read",
                "Plan to Watch": "plan_to_read",
                "To Review": "plan_to_read",
            }.get(st, "reading")
            form = {"status": mal_st, "num_chapters_read": prog}

        if 1 <= score <= 10:
            form["score"] = score

        existing_remote = remote_mal_state.get((mtype, int(mal_id)))
        if existing_remote:
            rem_st, rem_prog, rem_score = existing_remote
            if rem_st == mal_st and rem_prog == prog and (score == 0 or rem_score == score):
                skipped += 1
                continue

        if dry_run:
            synced += 1
            dry_run_changes.append({"title": title, "status": mal_st, "progress": prog})
            continue

        url = f"https://api.myanimelist.net/v2/{mtype}/{int(mal_id)}/my_list_status"
        data_encoded = urllib.parse.urlencode(form).encode("utf-8")
        try:
            req = urllib.request.Request(url, data=data_encoded, headers=form_headers, method="PATCH")
            with urllib.request.urlopen(req, timeout=15):
                synced += 1
            time.sleep(0.35)
        except urllib.error.HTTPError as patch_err:
            if patch_err.code in (307, 405, 429):
                time.sleep(0.9)
                try:
                    put_req = urllib.request.Request(url, data=data_encoded, headers=form_headers, method="PUT")
                    with urllib.request.urlopen(put_req, timeout=15):
                        synced += 1
                except Exception as retry_err:
                    failed += 1
                    log_error("MAL_PUSH_ITEM", f"Failed syncing '{title}' (MAL ID {mal_id})", str(retry_err), user_id=user_id)
            else:
                failed += 1
                log_error("MAL_PUSH_HTTP", f"HTTP {patch_err.code} syncing '{title}' (MAL ID {mal_id})", str(patch_err), user_id=user_id)
        except Exception as e:
            failed += 1
            log_error("MAL_PUSH_ERR", f"Error syncing '{title}' (MAL ID {mal_id})", str(e), user_id=user_id)

    if dry_run:
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "MyAnimeList",
            "would_sync_count": synced,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": dry_run_changes[:12],
        }

    if len(items) > 1:
        add_user_notification(
            user_id,
            "MAL Push Summary",
            f"Synced {synced} titles. Unchanged/Skipped: {skipped} (Local-only excluded: {local_only_skipped}), Failed: {failed}.",
            badge="SYNC",
        )
    return {"synced": synced, "skipped": skipped, "failed": failed, "local_only_excluded": local_only_skipped}