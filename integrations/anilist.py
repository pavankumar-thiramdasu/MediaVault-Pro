# ==============================================================================
# MediaVault Pro v7.1 — AniList GraphQL Pull, Smart Delta Push, Sequel Extractor
# & Lazy-Loaded Rich Details Fetcher (with Jikan/MAL Fallback)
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

_COUNTRY_MAP = {
    "JP": "Japan",
    "KR": "South Korea",
    "CN": "China",
    "TW": "Taiwan",
}

_SOURCE_LABELS = {
    "ORIGINAL": "Original",
    "MANGA": "Manga",
    "LIGHT_NOVEL": "Light Novel",
    "WEB_NOVEL": "Web Novel",
    "NOVEL": "Novel",
    "VISUAL_NOVEL": "Visual Novel",
    "VIDEO_GAME": "Video Game",
    "GAME": "Game",
    "OTHER": "Other",
    "DOUJINSHI": "Doujinshi",
    "ANIME": "Anime",
    "COMIC": "Comic",
    "LIVE_ACTION": "Live Action",
    "MULTIMEDIA_PROJECT": "Multimedia",
    "PICTURE_BOOK": "Picture Book",
}

_ANILIST_RICH_DETAILS_QUERY = """
query ($id: Int, $idMal: Int, $search: String, $type: MediaType) {
    Media(id: $id, idMal: $idMal, search: $search, type: $type) {
        id
        idMal
        type
        format
        countryOfOrigin
        source
        duration
        episodes
        chapters
        volumes
        status
        season
        seasonYear
        meanScore
        averageScore
        popularity
        favourites
        startDate { year month day }
        endDate { year month day }
        title { english romaji native }
        synonyms
        studios {
            edges {
                isMain
                node { id name isAnimationStudio }
            }
        }
        staff(sort: [RELEVANCE, ID], perPage: 16) {
            edges {
                role
                node {
                    id
                    name { full native }
                    image { medium }
                }
            }
        }
        characters(sort: [ROLE, FAVOURITES_DESC], perPage: 16) {
            edges {
                role
                node {
                    id
                    name { full native }
                    image { medium }
                }
                voiceActors(language: JAPANESE, sort: [RELEVANCE, ID]) {
                    id
                    name { full }
                    image { medium }
                }
            }
        }
        rankings {
            rank
            type
            format
            year
            season
            allTime
            context
        }
        stats {
            scoreDistribution { score amount }
            statusDistribution { status amount }
        }
        relations {
            edges {
                relationType
                node {
                    id
                    idMal
                    type
                    format
                    status
                    episodes
                    chapters
                    seasonYear
                    title { english romaji }
                }
            }
        }
    }
}
"""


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


# ==============================================================================
# v7.1: LAZY-LOADED RICH MEDIA DETAILS (ANILIST GRAPHQL + JIKAN/MAL FALLBACK)
# ==============================================================================

def _format_fuzzy_date(date_obj: dict) -> str:
    if not isinstance(date_obj, dict) or not date_obj.get("year"):
        return ""
    yr = int(date_obj["year"])
    mo = date_obj.get("month")
    dy = date_obj.get("day")
    if mo and dy:
        return f"{yr:04d}-{int(mo):02d}-{int(dy):02d}"
    if mo:
        return f"{yr:04d}-{int(mo):02d}"
    return f"{yr:04d}"


def _derive_origin_format(media_type: str, raw_format: str, country_code: str) -> str:
    fmt = str(raw_format or "").upper()
    cc = str(country_code or "").upper()
    if media_type == "anime":
        return fmt.replace("_", " ") if fmt else "Anime"
    if fmt == "NOVEL":
        return "Light Novel"
    if cc == "KR":
        return "Manhwa"
    if cc in ("CN", "TW"):
        return "Manhua"
    if fmt == "ONE_SHOT":
        return "One-Shot"
    return "Manga"


def _normalize_anilist_rich_details(media: dict, item: dict) -> dict:
    item_type = str(item.get("type") or "anime").lower()
    is_anime = item_type == "anime" or str(media.get("type") or "").upper() == "ANIME"
    country_code = str(media.get("countryOfOrigin") or "").upper()
    country_name = _COUNTRY_MAP.get(country_code, country_code)
    raw_format = str(media.get("format") or "").upper()
    origin_format = _derive_origin_format("anime" if is_anime else item_type, raw_format, country_code)
    source_label = _SOURCE_LABELS.get(str(media.get("source") or "").upper(), "")

    # Studios
    studios = []
    anim_studios = []
    for edge in ((media.get("studios") or {}).get("edges") or []):
        node = edge.get("node") or {}
        name = (node.get("name") or "").strip()
        if not name:
            continue
        is_main = bool(edge.get("isMain"))
        is_anim = bool(node.get("isAnimationStudio"))
        studios.append({"name": name, "is_main": is_main, "is_animation_studio": is_anim})
        if is_anim:
            anim_studios.append((0 if is_main else 1, name))
    anim_studios.sort(key=lambda x: x[0])
    primary_studio = ", ".join(dict.fromkeys(name for _, name in anim_studios[:2]))

    # Staff / Authors
    staff_list = []
    author_names = []
    artist_names = []
    director_names = []

    for edge in ((media.get("staff") or {}).get("edges") or []):
        node = edge.get("node") or {}
        name_obj = node.get("name") or {}
        full_name = (name_obj.get("full") or name_obj.get("native") or "").strip()
        role = (edge.get("role") or "").strip()
        if not full_name:
            continue
        img = ((node.get("image") or {}).get("medium") or "").strip()
        staff_list.append({
            "id": node.get("id"),
            "name": full_name,
            "native_name": (name_obj.get("native") or "").strip(),
            "role": role,
            "image": img,
        })
        rl = role.lower()
        if any(k in rl for k in ("story", "original creator", "author", "writer", "script")):
            if full_name not in author_names:
                author_names.append(full_name)
        if any(k in rl for k in ("art", "illustrat", "character design")):
            if full_name not in artist_names:
                artist_names.append(full_name)
        if "director" in rl and "assistant" not in rl and "episode" not in rl:
            if full_name not in director_names:
                director_names.append(full_name)

    if is_anime:
        author_val = ", ".join(director_names[:2]) or ", ".join(author_names[:2]) or (staff_list[0]["name"] if staff_list else "")
        artist_val = primary_studio or (studios[0]["name"] if studios else "")
    else:
        author_val = ", ".join(author_names[:2]) or (staff_list[0]["name"] if staff_list else "")
        artist_val = ", ".join(artist_names[:2]) or author_val

    # Characters
    characters_list = []
    for edge in ((media.get("characters") or {}).get("edges") or []):
        node = edge.get("node") or {}
        name_obj = node.get("name") or {}
        full_name = (name_obj.get("full") or name_obj.get("native") or "").strip()
        if not full_name:
            continue
        vas = edge.get("voiceActors") or []
        va = vas[0] if vas else {}
        characters_list.append({
            "id": node.get("id"),
            "name": full_name,
            "native_name": (name_obj.get("native") or "").strip(),
            "role": str(edge.get("role") or "SUPPORTING").title(),
            "image": ((node.get("image") or {}).get("medium") or "").strip(),
            "voice_actor": ((va.get("name") or {}).get("full") or "").strip() if va else "",
            "voice_actor_image": ((va.get("image") or {}).get("medium") or "").strip() if va else "",
        })

    # Adaptation summary (Anime adaptation for Manga/Novel; Source material for Anime)
    adaptation_summary = ""
    adaptation_obj = None
    if not is_anime:
        anime_edges = []
        for edge in ((media.get("relations") or {}).get("edges") or []):
            rnode = edge.get("node") or {}
            if edge.get("relationType") == "ADAPTATION" and rnode.get("type") == "ANIME":
                anime_edges.append(rnode)
        fmt_rank = {"TV": 1, "ONA": 2, "MOVIE": 3, "OVA": 4, "TV_SHORT": 5, "SPECIAL": 6}
        anime_edges.sort(key=lambda x: fmt_rank.get(str(x.get("format") or "").upper(), 99))
        if anime_edges:
            best = anime_edges[0]
            b_fmt = str(best.get("format") or "ANIME").replace("_", " ")
            b_yr = best.get("seasonYear") or ""
            b_title = ((best.get("title") or {}).get("english") or (best.get("title") or {}).get("romaji") or "").strip()
            adaptation_summary = f"{b_fmt} {b_yr}".strip()
            adaptation_obj = {
                "title": b_title,
                "format": b_fmt,
                "year": b_yr,
                "status": best.get("status") or "",
                "episodes": best.get("episodes") or 0,
            }
        elif item.get("adaptation_note"):
            adaptation_summary = str(item.get("adaptation_note")).strip()[:60]
    else:
        adaptation_summary = source_label or origin_format

    # Community stats
    raw_stats = media.get("stats") or {}
    score_dist = sorted(
        [
            {"score": int(s.get("score") or 0), "amount": int(s.get("amount") or 0)}
            for s in (raw_stats.get("scoreDistribution") or [])
            if s.get("score") is not None
        ],
        key=lambda x: x["score"],
    )
    status_dist = [
        {"status": str(s.get("status") or ""), "amount": int(s.get("amount") or 0)}
        for s in (raw_stats.get("statusDistribution") or [])
        if s.get("status")
    ]
    rankings = [
        {
            "rank": int(r.get("rank") or 0),
            "type": str(r.get("type") or ""),
            "context": str(r.get("context") or ""),
            "year": r.get("year"),
            "season": r.get("season") or "",
            "all_time": bool(r.get("allTime")),
        }
        for r in (media.get("rankings") or [])[:6]
        if r.get("rank")
    ]

    return {
        "anilist_id": media.get("id"),
        "mal_id": media.get("idMal"),
        "author": author_val,
        "artist": artist_val,
        "studio": primary_studio,
        "country": country_name,
        "country_code": country_code,
        "origin_format": origin_format,
        "format": raw_format,
        "source_material": source_label,
        "adaptation": adaptation_summary,
        "adaptation_detail": adaptation_obj,
        "duration": int(media.get("duration") or 0),
        "start_date": _format_fuzzy_date(media.get("startDate")),
        "end_date": _format_fuzzy_date(media.get("endDate")),
        "studios": studios,
        "characters": characters_list,
        "staff": staff_list,
        "stats": {
            "mean_score": int(media.get("meanScore") or 0),
            "average_score": int(media.get("averageScore") or 0),
            "popularity": int(media.get("popularity") or 0),
            "favourites": int(media.get("favourites") or 0),
            "rankings": rankings,
            "score_distribution": score_dist,
            "status_distribution": status_dist,
        },
    }


def _fetch_jikan_rich_details_fallback(user_id: str, item: dict):
    """Fallback to Jikan v4 (MyAnimeList) when AniList lookup fails and malId is linked."""
    mal_id = item.get("malId")
    if not mal_id:
        return None
    item_type = str(item.get("type") or "anime").lower()
    is_anime = item_type == "anime"
    jikan_kind = "anime" if is_anime else "manga"

    try:
        full_res = http_json_request(
            f"https://api.jikan.moe/v4/{jikan_kind}/{int(mal_id)}/full",
            "GET",
            user_id=user_id,
            timeout=10,
        )
    except Exception:
        return None

    data = (full_res or {}).get("data") or {}
    if not data:
        return None

    studios = [
        {"name": s.get("name", ""), "is_main": True, "is_animation_studio": True}
        for s in (data.get("studios") or [])
        if s.get("name")
    ]
    authors_raw = data.get("authors") or []
    staff_list = [
        {
            "id": a.get("mal_id"),
            "name": a.get("name", ""),
            "native_name": "",
            "role": "Author / Creator",
            "image": "",
        }
        for a in authors_raw
        if a.get("name")
    ]

    j_type = str(data.get("type") or "").strip()
    country_name = "South Korea" if j_type.lower() == "manhwa" else ("China" if j_type.lower() == "manhua" else "Japan")

    characters_list = []
    try:
        ch_res = http_json_request(
            f"https://api.jikan.moe/v4/{jikan_kind}/{int(mal_id)}/characters",
            "GET",
            user_id=user_id,
            timeout=10,
        )
        for entry in ((ch_res or {}).get("data") or [])[:16]:
            ch = entry.get("character") or {}
            cname = (ch.get("name") or "").strip()
            if not cname:
                continue
            img = (((ch.get("images") or {}).get("jpg") or {}).get("image_url") or "").strip()
            va_name = ""
            va_img = ""
            for va in (entry.get("voice_actors") or []):
                if str(va.get("language") or "").lower() == "japanese":
                    person = va.get("person") or {}
                    va_name = (person.get("name") or "").strip()
                    va_img = (((person.get("images") or {}).get("jpg") or {}).get("image_url") or "").strip()
                    break
            characters_list.append({
                "id": ch.get("mal_id"),
                "name": cname,
                "native_name": "",
                "role": str(entry.get("role") or "Supporting").title(),
                "image": img,
                "voice_actor": va_name,
                "voice_actor_image": va_img,
            })
    except Exception:
        pass

    score_dist = []
    status_dist = []
    try:
        st_res = http_json_request(
            f"https://api.jikan.moe/v4/{jikan_kind}/{int(mal_id)}/statistics",
            "GET",
            user_id=user_id,
            timeout=10,
        )
        st_data = (st_res or {}).get("data") or {}
        for s in (st_data.get("scores") or []):
            if s.get("score") is not None:
                score_dist.append({"score": int(s["score"]) * 10, "amount": int(s.get("votes") or 0)})
        for key, label in (
            ("watching", "CURRENT"),
            ("reading", "CURRENT"),
            ("completed", "COMPLETED"),
            ("on_hold", "PAUSED"),
            ("dropped", "DROPPED"),
            ("plan_to_watch", "PLANNING"),
            ("plan_to_read", "PLANNING"),
        ):
            val = st_data.get(key)
            if val:
                status_dist.append({"status": label, "amount": int(val)})
    except Exception:
        pass

    raw_score = data.get("score")
    mean_100 = int(round(float(raw_score) * 10)) if raw_score else 0
    primary_studio = ", ".join(s["name"] for s in studios[:2])
    primary_author = ", ".join(s["name"] for s in staff_list[:2])

    return {
        "anilist_id": item.get("anilistId"),
        "mal_id": int(mal_id),
        "author": primary_author or primary_studio,
        "artist": primary_studio if is_anime else primary_author,
        "studio": primary_studio,
        "country": country_name,
        "country_code": "",
        "origin_format": j_type or ("Anime" if is_anime else "Manga"),
        "format": j_type.upper(),
        "source_material": str(data.get("source") or ""),
        "adaptation": str(data.get("source") or item.get("adaptation_note") or ""),
        "adaptation_detail": None,
        "duration": 0,
        "start_date": "",
        "end_date": "",
        "studios": studios,
        "characters": characters_list,
        "staff": staff_list,
        "stats": {
            "mean_score": mean_100,
            "average_score": mean_100,
            "popularity": int(data.get("members") or 0),
            "favourites": int(data.get("favorites") or 0),
            "rankings": (
                [{"rank": int(data["rank"]), "type": "RATED", "context": "highest rated all time", "all_time": True}]
                if data.get("rank")
                else []
            ),
            "score_distribution": sorted(score_dist, key=lambda x: x["score"]),
            "status_distribution": status_dist,
        },
    }


def fetch_media_rich_details(user_id: str, item: dict) -> tuple:
    """
    Fetches rich detail metadata (Author/Artist/Studio, Country, Adaptation,
    Characters, Staff, Community Stats) from AniList GraphQL by `anilistId`,
    then `malId`, then verified title search — falling back to Jikan/MAL v4
    if AniList has no match.
    Returns `(details_dict | None, source_name)`.
    """
    if not isinstance(item, dict):
        return None, "none"

    mtype = str(item.get("type") or "anime").lower()
    if mtype not in ("anime", "manga", "novel"):
        return None, "none"

    ani_type = "ANIME" if mtype == "anime" else "MANGA"
    media_obj = None

    # 1. Exact AniList ID lookup (no OAuth token needed)
    if item.get("anilistId"):
        try:
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={
                    "query": _ANILIST_RICH_DETAILS_QUERY,
                    "variables": {"id": int(item["anilistId"]), "type": ani_type},
                },
                user_id=user_id,
                timeout=12,
            )
            media_obj = (res.get("data") or {}).get("Media")
        except Exception:
            media_obj = None

    # 2. Exact MAL ID lookup via AniList `idMal`
    if not media_obj and item.get("malId"):
        try:
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={
                    "query": _ANILIST_RICH_DETAILS_QUERY,
                    "variables": {"idMal": int(item["malId"]), "type": ani_type},
                },
                user_id=user_id,
                timeout=12,
            )
            media_obj = (res.get("data") or {}).get("Media")
        except Exception:
            media_obj = None

    # 3. Title lookup across Main + Alt titles (verified by title overlap)
    if not media_obj:
        cand_titles = _item_all_titles(item)
        item_keys = _title_match_keys(cand_titles)
        for idx, cand in enumerate(cand_titles[:3]):
            try:
                res = http_json_request(
                    "https://graphql.anilist.co",
                    "POST",
                    json_body={
                        "query": _ANILIST_RICH_DETAILS_QUERY,
                        "variables": {"search": cand[:80], "type": ani_type},
                    },
                    user_id=user_id,
                    timeout=12,
                )
                hit = (res.get("data") or {}).get("Media")
                if hit:
                    remote_keys = _title_match_keys(_anilist_media_titles(hit))
                    if not remote_keys or (remote_keys & item_keys) or idx == 0:
                        media_obj = hit
                        break
            except Exception:
                pass

    if media_obj:
        return _normalize_anilist_rich_details(media_obj, item), "anilist"

    # 4. Fallback to Jikan/MAL v4 when malId is available
    jikan_details = _fetch_jikan_rich_details_fallback(user_id, item)
    if jikan_details:
        return jikan_details, "jikan"

    return None, "none"