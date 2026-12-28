# ==============================================================================
# MediaVault Pro v6.3 — AniList GraphQL Pull, Smart Delta Push & Sequel Extractor
# ==============================================================================
# [STUDY NOTE]:
# - Demonstrates GraphQL queries (`MediaListCollection`, `Viewer`) and mutations
#   (`SaveMediaListEntry`) against `https://graphql.anilist.co`.
# - Cross-matches local Main + Alternate titles against AniList English, Romaji,
#   Native, and Synonym titles so scanlation-named manhwa sync reliably.
# - Extracts `SEQUEL` edges to power automatic New Season & Airing alerts.
# ==============================================================================

import time
import json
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
from services.sync_service import compute_pull_dry_run, preserve_caught_up_status


def _split_alt_titles(alt_str) -> list:
    if not alt_str:
        return []
    return [part.strip() for part in str(alt_str).split("|") if part and part.strip()]


def _title_match_keys(titles) -> set:
    """Builds normalized + raw lowercase match keys (guards against empty strings)."""
    keys = set()
    for t in titles or []:
        raw = str(t or "").strip()
        if not raw:
            continue
        norm = _normalize_title(raw)
        if norm and len(norm) >= 2:
            keys.add(norm)
        low = raw.lower()
        if len(low) >= 2:
            keys.add(low)
    return keys


def _item_all_titles(item: dict) -> list:
    out = []
    seen = set()
    for cand in [item.get("title"), *_split_alt_titles(item.get("altTitles"))]:
        s = str(cand or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _anilist_media_titles(media_obj: dict) -> list:
    t_obj = (media_obj or {}).get("title") or {}
    syns = (media_obj or {}).get("synonyms") or []
    raw_list = [
        t_obj.get("english"),
        t_obj.get("romaji"),
        t_obj.get("native"),
        *(syns if isinstance(syns, list) else []),
    ]
    out = []
    seen = set()
    for cand in raw_list:
        s = str(cand or "").strip()
        if s and s.lower() not in seen:
            seen.add(s.lower())
            out.append(s)
    return out


def _is_compatible_type(existing_type: str, incoming_type: str) -> bool:
    ex = str(existing_type or "").lower()
    inc = str(incoming_type or "").lower()
    if inc == "anime":
        return ex == "anime"
    if inc in ("manga", "novel"):
        return ex in ("manga", "novel")
    return ex == inc


def _extract_sequel_alert(rel_edges, user_anilist_ids, user_mal_ids, user_norm_titles):
    """Inspects AniList relation edges to find currently airing or upcoming sequels."""
    best_sequel = None
    relations_simple = []

    for edge in rel_edges or []:
        rel_type = edge.get("relationType")
        rnode = edge.get("node") or {}
        if not rnode:
            continue
        t_obj = rnode.get("title") or {}
        rt_title = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or ""
        r_ani_id = rnode.get("id")
        r_mal_id = rnode.get("idMal")
        r_status = rnode.get("status") or ""

        relations_simple.append({
            "relationType": rel_type,
            "id": r_ani_id,
            "idMal": r_mal_id,
            "title": rt_title,
            "status": r_status,
            "season": rnode.get("season") or "",
            "seasonYear": rnode.get("seasonYear"),
        })

        if rel_type == "SEQUEL" and r_status in ("RELEASING", "NOT_YET_RELEASED"):
            r_next = rnode.get("nextAiringEpisode") or {}
            in_vault = (
                (r_ani_id and r_ani_id in user_anilist_ids)
                or (r_mal_id and r_mal_id in user_mal_ids)
                or (_normalize_title(rt_title) in user_norm_titles)
            )
            cand = {
                "anilistId": r_ani_id,
                "malId": r_mal_id,
                "title": rt_title,
                "status": r_status,
                "season": rnode.get("season") or "",
                "seasonYear": rnode.get("seasonYear") or "",
                "nextEp": r_next.get("episode") or 1,
                "airingAt": r_next.get("airingAt") or 0,
                "alreadyInList": bool(in_vault),
            }
            if not best_sequel or (not in_vault and best_sequel.get("alreadyInList")) or r_status == "RELEASING":
                best_sequel = cand

    return (json.dumps(best_sequel) if best_sequel else ""), relations_simple


def pull_from_anilist(user_id: str, override_token: str = None, dry_run: bool = False):
    token = _resolve_active_token(user_id, "anilist", override_token)
    if not token:
        raise ValueError("Not connected to AniList. Click '1-Click Connect AniList' first.")

    headers = {"Authorization": f"Bearer {token}"}
    viewer_res = http_json_request(
        "https://graphql.anilist.co",
        "POST",
        headers=headers,
        json_body={"query": "query { Viewer { id name } }"},
        user_id=user_id,
    )
    anilist_uid = viewer_res.get("data", {}).get("Viewer", {}).get("id")
    if not anilist_uid:
        raise ValueError("Invalid or expired AniList OAuth token.")

    list_query = """
    query ($userId: Int, $type: MediaType) {
        MediaListCollection(userId: $userId, type: $type) {
            lists {
                entries {
                    status progress repeat score(format: POINT_10) notes
                    media {
                        id idMal format
                        title { english romaji native }
                        synonyms
                        coverImage { large }
                        episodes chapters volumes status season seasonYear meanScore genres description
                        nextAiringEpisode { episode airingAt }
                        relations {
                            edges {
                                relationType
                                node {
                                    id idMal type format status season seasonYear
                                    title { english romaji native }
                                    nextAiringEpisode { episode airingAt }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    """
    existing_items = get_all_items(user_id, include_archived=True, include_trashed=True)
    user_anilist_ids = {i.get("anilistId") for i in existing_items if i.get("anilistId")}
    user_mal_ids = {i.get("malId") for i in existing_items if i.get("malId")}
    user_norm_titles = set()
    existing_item_keys = {}
    for item in existing_items:
        item_titles = _item_all_titles(item)
        existing_item_keys[str(item.get("id"))] = _title_match_keys(item_titles)
        for t in item_titles:
            nt = _normalize_title(t)
            if nt:
                user_norm_titles.add(nt)

    raw_collections = {}
    for mtype in ["ANIME", "MANGA"]:
        res = http_json_request(
            "https://graphql.anilist.co",
            "POST",
            headers=headers,
            json_body={"query": list_query, "variables": {"userId": anilist_uid, "type": mtype}},
            user_id=user_id,
        )
        lists = res.get("data", {}).get("MediaListCollection", {}).get("lists", [])
        raw_collections[mtype] = lists
        for lst in lists:
            for e in lst.get("entries", []):
                m = e.get("media") or {}
                if m.get("id"):
                    user_anilist_ids.add(m["id"])
                if m.get("idMal"):
                    user_mal_ids.add(m["idMal"])
                for cand_t in _anilist_media_titles(m):
                    nt = _normalize_title(cand_t)
                    if nt:
                        user_norm_titles.add(nt)

    synced_batch = []
    catalog_batch = []

    for mtype, lists in raw_collections.items():
        for lst in lists:
            for e in lst.get("entries", []):
                m = e.get("media") or {}
                if not m:
                    continue
                media_format = (m.get("format") or "").upper()
                if mtype == "ANIME":
                    item_type = "anime"
                elif media_format == "NOVEL":
                    item_type = "novel"
                else:
                    item_type = "manga"

                t_obj = m.get("title") or {}
                primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or "Untitled"
                remote_titles = _anilist_media_titles(m)
                remote_keys = _title_match_keys(remote_titles)

                # Priority 1: Exact external ID match (anilistId or malId)
                match = next(
                    (
                        i for i in existing_items
                        if i.get("anilistId") == m.get("id")
                        or (m.get("idMal") and i.get("malId") == m.get("idMal"))
                    ),
                    None,
                )
                # Priority 2: Cross-match local (Main + Alt Titles) <-> AniList (English + Romaji + Native + Synonyms)
                if not match and remote_keys:
                    match = next(
                        (
                            i for i in existing_items
                            if _is_compatible_type(i.get("type"), item_type)
                            and bool(existing_item_keys.get(str(i.get("id")), set()) & remote_keys)
                        ),
                        None,
                    )

                if match and match.get("type") == "novel" and mtype == "MANGA":
                    item_type = "novel"

                final_title = match["title"] if (match and match.get("title")) else primary

                alt_set = set()
                if match and match.get("altTitles"):
                    for part in _split_alt_titles(match["altTitles"]):
                        alt_set.add(part)
                for cand in remote_titles:
                    if cand.lower() != final_title.lower():
                        alt_set.add(cand)

                is_reading_type = item_type in ("manga", "novel")
                raw_st = e.get("status", "")
                mapped_st = "Reading" if is_reading_type else "Watching"
                if raw_st == "COMPLETED":
                    mapped_st = "Completed"
                elif raw_st == "PAUSED":
                    mapped_st = "On Hold"
                elif raw_st == "DROPPED":
                    mapped_st = "Dropped"
                elif raw_st == "PLANNING":
                    mapped_st = "Plan to Read" if is_reading_type else "Plan to Watch"

                remote_prog = int(e.get("progress") or 0)
                mapped_st = preserve_caught_up_status(match, mapped_st, remote_prog)

                next_air = m.get("nextAiringEpisode") or {}
                next_ep = int(next_air.get("episode") or 0)
                next_at = int(next_air.get("airingAt") or 0)
                airing_day = ""
                if next_at > 0:
                    try:
                        airing_day = datetime.fromtimestamp(next_at, tz=timezone.utc).strftime("%A")
                    except Exception:
                        airing_day = ""

                rel_edges = (m.get("relations") or {}).get("edges") or []
                sequel_alert, relations_simple = _extract_sequel_alert(
                    rel_edges, user_anilist_ids, user_mal_ids, user_norm_titles
                )

                remote_score = int(round(float(e.get("score") or 0)))
                local_score = int(match.get("score") or 0) if match else 0
                remote_notes = (e.get("notes") or "").strip()
                local_notes = (match.get("notes") or "").strip() if match else ""
                remote_rewatch = int(e.get("repeat") or 0)
                local_rewatch = int(match.get("rewatch_count") or 0) if match else 0
                total_units = m.get("episodes") if item_type == "anime" else (m.get("chapters") or m.get("volumes"))
                rel_season = str(m.get("season") or (match.get("release_season") if match else "") or "").upper()

                item_payload = {
                    **(match or {}),
                    "id": match["id"] if match else f"anilist-{m['id']}",
                    "anilistId": m["id"],
                    "malId": m.get("idMal") or (match.get("malId") if match else None),
                    "type": item_type,
                    "title": final_title,
                    "altTitles": " | ".join(sorted(alt_set)),
                    "thumbnail": (m.get("coverImage") or {}).get("large") or (match.get("thumbnail", "") if match else ""),
                    "status": mapped_st,
                    "progress": remote_prog,
                    "total": int(total_units or (match.get("total") if match else 0) or 0),
                    "score": remote_score or local_score,
                    "rewatch_count": max(remote_rewatch, local_rewatch),
                    "notes": local_notes or remote_notes,
                    "genres": m.get("genres") or (match.get("genres") if match else []),
                    "description": m.get("description") or (match.get("description", "") if match else ""),
                    "is_shared": bool(match.get("is_shared", False)) if match else False,
                    "release_status": m.get("status") or "",
                    "next_airing_ep": next_ep,
                    "next_airing_at": next_at,
                    "airing_day": airing_day,
                    "release_season": rel_season,
                    "season_year": int(m.get("seasonYear") or (match.get("season_year") if match else 0) or 0),
                    "sequel_alert": sequel_alert,
                }
                synced_batch.append(item_payload)
                catalog_batch.append({
                    **item_payload,
                    "catalog_key": f"anilist-{item_type}-{m['id']}",
                    "mean_score": int(m.get("meanScore") or 0),
                    "relations": relations_simple,
                })

    if dry_run:
        return compute_pull_dry_run(existing_items, synced_batch, "AniList")

    snap_id = save_items_batch(user_id, synced_batch, source="api", snapshot_label="AniList Pull")
    upsert_catalog_items(catalog_batch)
    deduplicate_user_vault(user_id)
    add_user_notification(
        user_id,
        "AniList Pull Complete",
        f"Synced {len(synced_batch)} titles from AniList (Rollback snapshot saved).",
        badge="SYNC",
    )
    return {"count": len(synced_batch), "snapshot_id": snap_id}


def _resolve_anilist_id_for_item(user_id: str, item: dict, mtype: str):
    """
    Resolves a missing anilistId by trying Main Title + Alternate Titles
    against local catalog_cache first, then AniList GraphQL (verifying title
    overlap when full media titles are returned).
    """
    candidate_titles = _item_all_titles(item)
    if not candidate_titles:
        return None
    item_keys = _title_match_keys(candidate_titles)

    # 1. Local catalog_cache lookup across Main + Alt titles
    for cand in candidate_titles:
        cat_hits = search_local_catalog(cand, mtype, limit=5) or []
        for hit in cat_hits:
            if not hit.get("anilistId"):
                continue
            hit_titles = _item_all_titles(hit)
            if not hit_titles or (_title_match_keys(hit_titles) & item_keys):
                return int(hit["anilistId"])

    # 2. Live AniList GraphQL lookup across Main + up to 4 Alt titles
    search_query = """
    query ($s: String, $t: MediaType) {
        Media(search: $s, type: $t) {
            id
            title { english romaji native }
            synonyms
        }
    }
    """
    ani_type = "ANIME" if mtype == "anime" else "MANGA"
    fallback_first_id = None

    for idx, cand in enumerate(candidate_titles[:5]):
        try:
            s_res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={
                    "query": search_query,
                    "variables": {"s": cand[:60], "t": ani_type},
                },
                user_id=user_id,
                timeout=10,
            )
            media = (s_res.get("data") or {}).get("Media") or {}
            found_id = media.get("id")
            if found_id:
                remote_titles = _anilist_media_titles(media)
                if not remote_titles:
                    # Minimal mock/response without title metadata
                    return int(found_id)
                if _title_match_keys(remote_titles) & item_keys:
                    return int(found_id)
                if idx == 0 and fallback_first_id is None:
                    fallback_first_id = int(found_id)
            time.sleep(0.5)
        except Exception:
            pass

    return fallback_first_id


def push_to_anilist(user_id: str, items: list, override_token: str = None, dry_run: bool = False):
    token = _resolve_active_token(user_id, "anilist", override_token)
    if not token:
        raise ValueError("Not connected to AniList. Click '1-Click Connect AniList' first.")

    headers = {"Authorization": f"Bearer {token}"}
    remote_state = {}

    if len(items) > 1 or dry_run:
        try:
            viewer_res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                headers=headers,
                json_body={"query": "query { Viewer { id } }"},
                user_id=user_id,
            )
            ani_uid = viewer_res.get("data", {}).get("Viewer", {}).get("id")
            if ani_uid:
                q_delta = """
                query ($userId: Int, $type: MediaType) {
                    MediaListCollection(userId: $userId, type: $type) {
                        lists { entries { mediaId status progress score(format: POINT_10) } }
                    }
                }
                """
                for mtype in ["ANIME", "MANGA"]:
                    r_col = http_json_request(
                        "https://graphql.anilist.co",
                        "POST",
                        headers=headers,
                        json_body={"query": q_delta, "variables": {"userId": ani_uid, "type": mtype}},
                        user_id=user_id,
                    )
                    for lst in r_col.get("data", {}).get("MediaListCollection", {}).get("lists", []):
                        for e in lst.get("entries", []):
                            mid = e.get("mediaId")
                            if mid:
                                remote_state[int(mid)] = (
                                    e.get("status", ""),
                                    int(e.get("progress") or 0),
                                    int(round(float(e.get("score") or 0))),
                                )
        except Exception as e:
            log_error("ANILIST_DELTA_PREFETCH", "Could not prefetch AniList state", str(e), user_id=user_id)

    synced, skipped, failed, local_only_skipped = 0, 0, 0, 0
    dry_run_changes = []
    mutation = """
    mutation ($id: Int, $status: MediaListStatus, $progress: Int, $score: Float) {
        SaveMediaListEntry (mediaId: $id, status: $status, progress: $progress, score: $score) { id }
    }
    """

    for item in items:
        if item.get("local_only") or item.get("is_trashed"):
            local_only_skipped += 1
            skipped += 1
            continue
        mtype = item.get("type", "anime")
        if mtype not in ("anime", "manga", "novel"):
            skipped += 1
            continue

        target_id = item.get("anilistId")
        if not target_id and (item.get("title") or item.get("altTitles")) and not dry_run:
            resolved_id = _resolve_anilist_id_for_item(user_id, item, mtype)
            if resolved_id:
                target_id = resolved_id
                item["anilistId"] = target_id
                save_item(user_id, item, source="api")

        if not target_id:
            skipped += 1
            continue

        st = item.get("status", "")
        status_enum = "CURRENT"
        if st == "Completed":
            status_enum = "COMPLETED"
        elif st == "On Hold":
            status_enum = "PAUSED"
        elif st == "Dropped":
            status_enum = "DROPPED"
        elif st in ("Plan to Watch", "Plan to Read", "To Review"):
            status_enum = "PLANNING"

        prog = int(item.get("progress") or 0)
        score = int(item.get("score") or 0)

        existing = remote_state.get(int(target_id))
        if existing:
            rem_st, rem_prog, rem_score = existing
            if rem_st == status_enum and rem_prog == prog and (score == 0 or rem_score == score):
                skipped += 1
                continue

        if dry_run:
            synced += 1
            dry_run_changes.append({"title": item.get("title"), "status": status_enum, "progress": prog})
            continue

        try:
            http_json_request(
                "https://graphql.anilist.co",
                "POST",
                headers=headers,
                json_body={
                    "query": mutation,
                    "variables": {
                        "id": int(target_id),
                        "status": status_enum,
                        "progress": prog,
                        "score": float(score),
                    },
                },
                user_id=user_id,
            )
            synced += 1
            time.sleep(0.55)
        except Exception as e:
            failed += 1
            log_error("ANILIST_PUSH_ITEM", f"Failed pushing '{item.get('title')}'", str(e), user_id=user_id)

    if dry_run:
        return {
            "dry_run": True,
            "direction": "push",
            "provider": "AniList",
            "would_sync_count": synced,
            "unchanged_or_skipped_count": skipped,
            "local_only_excluded": local_only_skipped,
            "sample_changes": dry_run_changes[:12],
        }

    if len(items) > 1:
        add_user_notification(
            user_id,
            "AniList Push Summary",
            f"Synced {synced} titles. Unchanged/Skipped: {skipped} (Local-only excluded: {local_only_skipped}), Failed: {failed}.",
            badge="SYNC",
        )
    return {"synced": synced, "skipped": skipped, "failed": failed, "local_only_excluded": local_only_skipped}