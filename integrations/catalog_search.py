# ==============================================================================
# MediaVault Pro v6.2 — Catalog Prefetcher, Multi-API Search & Release Calendar
# ==============================================================================
# [STUDY NOTE]:
# - Combines local SQLite catalog search with live lookups across AniList,
#   Simkl, Apple iTunes (Movies), and TVMaze (TV Shows & K-Dramas).
# - Generates the weekly release calendar, new season alerts, and >60-day
#   stalled-item nudges.
# ==============================================================================

import time
import json
import urllib.parse
from datetime import datetime

from database import (
    get_all_items,
    upsert_catalog_items,
    search_local_catalog,
    get_user_reminder_states,
    log_error,
    _normalize_title,
)
from integrations.http_client import http_json_request, get_effective_oauth_creds


def _prefetch_superhero_movies_and_shows() -> list:
    superhero_items = []
    movie_queries = [
        ("Avengers", "Marvel"),
        ("Spider-Man", "Marvel"),
        ("Deadpool", "Marvel"),
        ("Guardians of the Galaxy", "Marvel"),
        ("Batman", "DC"),
        ("Superman", "DC"),
        ("Justice League", "DC"),
        ("Wonder Woman", "DC"),
    ]
    for q_term, universe in movie_queries:
        try:
            url = f"https://itunes.apple.com/search?term={urllib.parse.quote(q_term)}&media=movie&limit=4"
            data = http_json_request(url, "GET", timeout=10, max_retries=1)
            for m in data.get("results", []):
                title = m.get("trackName") or ""
                if not title:
                    continue
                thumb = (m.get("artworkUrl100") or "").replace("100x100bb", "400x600bb")
                p_genre = m.get("primaryGenreName") or "Action"
                year_str = (m.get("releaseDate") or "")[:4]
                superhero_items.append({
                    "catalog_key": f"hero-movie-{_normalize_title(title)[:35]}",
                    "type": "movie",
                    "title": title,
                    "altTitles": f"{universe} • {year_str}".strip(" •"),
                    "thumbnail": thumb,
                    "total": 1,
                    "genres": [p_genre, "Superhero", universe],
                    "description": m.get("longDescription") or m.get("shortDescription") or "",
                    "release_status": "FINISHED",
                    "season_year": int(year_str) if year_str.isdigit() else 0,
                    "mean_score": 82,
                })
            time.sleep(0.25)
        except Exception:
            pass

    tv_queries = [
        ("Daredevil", "Marvel"),
        ("Loki", "Marvel"),
        ("WandaVision", "Marvel"),
        ("Moon Knight", "Marvel"),
        ("X-Men '97", "Marvel"),
        ("The Penguin", "DC"),
        ("Peacemaker", "DC"),
        ("The Flash", "DC"),
        ("Superman & Lois", "DC"),
        ("Smallville", "DC"),
        ("The Boys", "Superhero"),
        ("Invincible", "Superhero"),
    ]
    for q_term, universe in tv_queries:
        try:
            url = f"https://api.tvmaze.com/search/shows?q={urllib.parse.quote(q_term)}"
            data = http_json_request(url, "GET", timeout=10, max_retries=1)
            for row in (data if isinstance(data, list) else [])[:2]:
                show = row.get("show") or {}
                title = show.get("name") or ""
                if not title:
                    continue
                img = (show.get("image") or {}).get("original") or (show.get("image") or {}).get("medium") or ""
                summary = (
                    (show.get("summary") or "")
                    .replace("<p>", "")
                    .replace("</p>", "")
                    .replace("<b>", "")
                    .replace("</b>", "")
                )
                year_str = (show.get("premiered") or "")[:4]
                genres = list(show.get("genres") or [])
                for tag in ["Superhero", universe]:
                    if tag and tag not in genres:
                        genres.append(tag)
                rating_val = int(float((show.get("rating") or {}).get("average") or 8.0) * 10)
                superhero_items.append({
                    "catalog_key": f"hero-tv-{show.get('id') or _normalize_title(title)[:35]}",
                    "type": "tv",
                    "title": title,
                    "altTitles": f"{universe} • {year_str}".strip(" •"),
                    "thumbnail": img,
                    "total": 0,
                    "genres": genres,
                    "description": summary,
                    "imdbId": (show.get("externals") or {}).get("imdb"),
                    "release_status": "RELEASING" if (show.get("status") or "").lower() == "running" else "FINISHED",
                    "season_year": int(year_str) if year_str.isdigit() else 0,
                    "mean_score": rating_val,
                })
            time.sleep(0.25)
        except Exception:
            pass

    return superhero_items


def prefetch_central_catalog(pages: int = 2) -> int:
    query = """
    query ($page: Int, $type: MediaType, $format: MediaFormat, $sort: [MediaSort], $genreIn: [String]) {
        Page(page: $page, perPage: 45) {
            media(type: $type, format: $format, sort: $sort, genre_in: $genreIn, isAdult: false) {
                id idMal format
                title { english romaji native }
                coverImage { large }
                episodes chapters volumes status season seasonYear meanScore genres description
                nextAiringEpisode { episode airingAt }
            }
        }
    }
    """
    preferred_genres = [
        "Action", "Adventure", "Fantasy", "Comedy", "Romance",
        "Sci-Fi", "Slice of Life", "Shounen", "Shoujo"
    ]
    catalog_batch = []

    jobs = [
        ("ANIME", None, "anime", ["TRENDING_DESC", "POPULARITY_DESC"], preferred_genres, pages),
        ("MANGA", "MANGA", "manga", ["TRENDING_DESC", "POPULARITY_DESC"], preferred_genres, pages),
        ("MANGA", "NOVEL", "novel", ["POPULARITY_DESC", "SCORE_DESC"], preferred_genres, max(1, pages - 1)),
    ]

    for mtype, mformat, item_type, sort_mode, g_list, max_p in jobs:
        for page_num in range(1, max_p + 1):
            try:
                variables = {"page": page_num, "type": mtype, "sort": sort_mode, "genreIn": g_list}
                if mformat:
                    variables["format"] = mformat
                res = http_json_request(
                    "https://graphql.anilist.co",
                    "POST",
                    json_body={"query": query, "variables": variables},
                )
                media_list = (res.get("data") or {}).get("Page", {}).get("media") or []
                if not media_list:
                    break
                for m in media_list:
                    t_obj = m.get("title") or {}
                    primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or "Untitled"
                    alts = [
                        t for t in [t_obj.get("romaji"), t_obj.get("native"), t_obj.get("english")]
                        if t and t != primary
                    ]
                    next_air = m.get("nextAiringEpisode") or {}
                    genres = m.get("genres") or []
                    resolved_type = "novel" if (m.get("format") == "NOVEL" or item_type == "novel") else item_type
                    total_units = m.get("episodes") if resolved_type == "anime" else (m.get("chapters") or m.get("volumes"))

                    catalog_batch.append({
                        "catalog_key": f"anilist-{resolved_type}-{m['id']}",
                        "type": resolved_type,
                        "anilistId": m["id"],
                        "malId": m.get("idMal"),
                        "title": primary,
                        "altTitles": " | ".join(sorted(list(set(alts)))),
                        "thumbnail": (m.get("coverImage") or {}).get("large") or "",
                        "total": int(total_units or 0),
                        "genres": genres,
                        "description": m.get("description") or "",
                        "release_status": m.get("status") or "",
                        "next_airing_ep": int(next_air.get("episode") or 0),
                        "next_airing_at": int(next_air.get("airingAt") or 0),
                        "release_season": str(m.get("season") or "").upper(),
                        "season_year": int(m.get("seasonYear") or 0),
                        "mean_score": int(m.get("meanScore") or 0),
                    })
                time.sleep(0.95)
            except Exception as e:
                log_error("CATALOG_PREFETCH", f"Prefetch warning on {item_type} p.{page_num}", str(e))
                break

    catalog_batch.extend(_prefetch_superhero_movies_and_shows())
    return upsert_catalog_items(catalog_batch)


def search_metadata(user_id: str, query_str: str, media_type: str) -> list:
    media_type = "tv" if str(media_type or "").lower() == "kdrama" else str(media_type or "anime").lower()
    local_hits = search_local_catalog(query_str, media_type, limit=8, exclude_user_id=user_id)
    q_enc = urllib.parse.quote(query_str)
    results = list(local_hits)

    user_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    owned_titles = {_normalize_title(i["title"]) for i in user_items if i.get("title")}
    owned_anilist = {int(i["anilistId"]) for i in user_items if i.get("anilistId")}

    if media_type in ("anime", "manga", "novel"):
        try:
            ani_type = "ANIME" if media_type == "anime" else "MANGA"
            ani_q = """
            query ($s: String, $t: MediaType, $f: MediaFormat) {
                Page(page: 1, perPage: 8) {
                    media(search: $s, type: $t, format: $f, isAdult: false) {
                        id idMal format
                        title { english romaji native }
                        coverImage { large }
                        episodes chapters volumes status season seasonYear meanScore genres description
                    }
                }
            }
            """
            vars_q = {"s": query_str, "t": ani_type}
            if media_type == "novel":
                vars_q["f"] = "NOVEL"
            res = http_json_request(
                "https://graphql.anilist.co",
                "POST",
                json_body={"query": ani_q, "variables": vars_q},
                user_id=user_id,
            )
            fresh = []
            for m in (res.get("data") or {}).get("Page", {}).get("media") or []:
                t_obj = m.get("title") or {}
                primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or "Untitled"
                alts = [
                    t for t in [t_obj.get("romaji"), t_obj.get("native"), t_obj.get("english")]
                    if t and t != primary
                ]
                r_type = "novel" if (m.get("format") == "NOVEL" or media_type == "novel") else media_type
                item_obj = {
                    "catalog_key": f"anilist-{r_type}-{m['id']}",
                    "type": r_type,
                    "anilistId": m["id"],
                    "malId": m.get("idMal"),
                    "title": primary,
                    "altTitles": " | ".join(sorted(list(set(alts)))),
                    "thumbnail": (m.get("coverImage") or {}).get("large") or "",
                    "total": int((m.get("episodes") if r_type == "anime" else (m.get("chapters") or m.get("volumes"))) or 0),
                    "genres": m.get("genres") or [],
                    "description": m.get("description") or "",
                    "release_status": m.get("status") or "",
                    "release_season": str(m.get("season") or "").upper(),
                    "season_year": int(m.get("seasonYear") or 0),
                    "mean_score": int(m.get("meanScore") or 0),
                }
                fresh.append(item_obj)
            if fresh:
                upsert_catalog_items(fresh)
                for f_it in fresh:
                    if f_it["anilistId"] not in owned_anilist and _normalize_title(f_it["title"]) not in owned_titles:
                        results.append(f_it)
            return results[:18]
        except Exception:
            pass

    simkl_cid, _ = get_effective_oauth_creds(user_id, "simkl")
    if simkl_cid and media_type in ("movie", "tv", "anime"):
        simkl_type = "movies" if media_type == "movie" else ("anime" if media_type == "anime" else "tv")
        try:
            url = f"https://api.simkl.com/search/{simkl_type}?q={q_enc}&extended=full&client_id={simkl_cid}"
            data = http_json_request(url, "GET", user_id=user_id)
            fresh = []
            for item in (data if isinstance(data, list) else [])[:8]:
                ids = item.get("ids") or {}
                poster = item.get("poster")
                fresh.append({
                    "type": media_type,
                    "title": item.get("title") or "Untitled",
                    "altTitles": f"Year: {item.get('year')}" if item.get("year") else "",
                    "thumbnail": f"https://simkl.in/posters/{poster}_m.jpg" if poster else "",
                    "total": int(item.get("ep_count") or (1 if media_type == "movie" else 0)),
                    "genres": [],
                    "description": item.get("overview") or "",
                    "simklId": ids.get("simkl_id") or ids.get("simkl"),
                    "tmdbId": ids.get("tmdb"),
                    "imdbId": ids.get("imdb"),
                    "season_year": int(item.get("year") or 0),
                })
            if fresh:
                upsert_catalog_items(fresh)
                for f_it in fresh:
                    if _normalize_title(f_it["title"]) not in owned_titles:
                        results.append(f_it)
                return results[:18]
        except Exception:
            pass

    if media_type == "movie":
        try:
            url = f"https://itunes.apple.com/search?term={q_enc}&media=movie&limit=6"
            data = http_json_request(url, "GET", user_id=user_id)
            fresh = []
            for m in data.get("results", []):
                thumb = (m.get("artworkUrl100") or "").replace("100x100bb", "400x600bb")
                genre = m.get("primaryGenreName")
                fresh.append({
                    "type": "movie",
                    "title": m.get("trackName") or "Untitled",
                    "altTitles": m.get("releaseDate", "")[:4],
                    "thumbnail": thumb,
                    "total": 1,
                    "genres": [genre] if genre else ["Movie"],
                    "description": m.get("longDescription") or m.get("shortDescription") or "",
                })
            upsert_catalog_items(fresh)
            for f_it in fresh:
                if _normalize_title(f_it["title"]) not in owned_titles:
                    results.append(f_it)
        except Exception:
            pass
    else:
        try:
            url = f"https://api.tvmaze.com/search/shows?q={q_enc}"
            data = http_json_request(url, "GET", user_id=user_id)
            fresh = []
            for row in (data if isinstance(data, list) else [])[:8]:
                show = row.get("show") or {}
                img = (show.get("image") or {}).get("original") or (show.get("image") or {}).get("medium") or ""
                summary = (
                    (show.get("summary") or "")
                    .replace("<p>", "")
                    .replace("</p>", "")
                    .replace("<b>", "")
                    .replace("</b>", "")
                )
                country = ((show.get("network") or {}).get("country") or {}).get("code") or ""
                genres = list(show.get("genres") or [])
                if country == "KR" and "K-Drama" not in genres:
                    genres.insert(0, "K-Drama")
                fresh.append({
                    "type": "tv",
                    "title": show.get("name") or "Untitled",
                    "altTitles": f"{show.get('premiered', '')[:4]} • {country}".strip(" •"),
                    "thumbnail": img,
                    "total": 16 if country == "KR" else 0,
                    "genres": genres,
                    "description": summary,
                    "imdbId": (show.get("externals") or {}).get("imdb"),
                })
            upsert_catalog_items(fresh)
            for f_it in fresh:
                if _normalize_title(f_it["title"]) not in owned_titles:
                    results.append(f_it)
        except Exception:
            pass

    return results[:18]


def _build_external_urls(mtype: str, anilist_id: int = None, mal_id: int = None, title: str = ""):
    media_path = "manga" if mtype in ("manga", "novel") else "anime"
    q_title = urllib.parse.quote(title or "")
    anilist_url = (
        f"https://anilist.co/{media_path}/{anilist_id}"
        if anilist_id
        else f"https://anilist.co/search/{media_path}?search={q_title}"
    )
    mal_url = (
        f"https://myanimelist.net/{media_path}/{mal_id}"
        if mal_id
        else f"https://myanimelist.net/{media_path}.php?q={q_title}"
    )
    return anilist_url, mal_url


def get_release_calendar_and_alerts(user_id: str) -> dict:
    items = get_all_items(user_id, include_archived=False, include_trashed=False)
    all_user_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    reminder_states = get_user_reminder_states(user_id)
    now_ts = int(time.time())
    today_dt = datetime.now()
    days_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Upcoming / TBA"]
    calendar_by_day = {d: [] for d in days_order}
    alerts = []
    seen_alert_keys = set()

    vault_by_anilist = {int(i["anilistId"]): i for i in all_user_items if i.get("anilistId")}
    vault_by_mal = {int(i["malId"]): i for i in all_user_items if i.get("malId")}
    vault_by_title = {_normalize_title(i["title"]): i for i in all_user_items if i.get("title")}

    for item in items:
        next_at = int(item.get("next_airing_at") or 0)
        next_ep = int(item.get("next_airing_ep") or 0)
        rel_st = item.get("release_status") or ""
        st = item.get("status") or ""
        mtype = item.get("type") or "anime"
        prog = int(item.get("progress") or 0)

        # 1. Populate Weekly Release Calendar & Airing Reminders
        if st in ("Watching", "Reading", "Caught Up", "Plan to Watch", "Plan to Read") and (
            next_at > 0 or rel_st in ("RELEASING", "NOT_YET_RELEASED")
        ):
            day_key = item.get("airing_day") if item.get("airing_day") in calendar_by_day else "Upcoming / TBA"
            calendar_by_day[day_key].append({
                "id": item["id"],
                "title": item["title"],
                "type": mtype,
                "thumbnail": item.get("thumbnail", ""),
                "status": st,
                "progress": prog,
                "total": item.get("total", 0),
                "nextEp": next_ep or (prog + 1),
                "airingAt": next_at,
                "releaseStatus": rel_st,
                "releaseSeason": item.get("release_season") or "",
                "seasonYear": item.get("season_year") or "",
            })

            is_airing_soon = next_at > now_ts and (next_at - now_ts) <= 7 * 86400
            if rel_st == "RELEASING" or is_airing_soon:
                rem_key = f"airing-{item['id']}-ep{next_ep or (prog + 1)}"
                if reminder_states.get(rem_key) != "dismissed" and rem_key not in seen_alert_keys:
                    seen_alert_keys.add(rem_key)
                    ani_url, mal_url = _build_external_urls(mtype, item.get("anilistId"), item.get("malId"), item["title"])

                    if next_at > now_ts:
                        hours_left = max(1, int((next_at - now_ts) // 3600))
                        time_str = f"in {hours_left // 24}d {hours_left % 24}h" if hours_left >= 24 else f"in {hours_left}h"
                        badge_txt = f"Airing • Ep {next_ep} {time_str}"
                        msg_txt = f"Currently airing in your list ({st}) — Ep {next_ep} airs {time_str} ({day_key})."
                    else:
                        badge_txt = "Airing Now • In Your List"
                        msg_txt = f"Currently airing in your list ({st} • Progress: {prog}/{item.get('total') or '?'})."

                    if next_ep > 1 and prog < (next_ep - 1):
                        behind_cnt = (next_ep - 1) - prog
                        msg_txt = f"▶️ {behind_cnt} aired ep(s) ready to watch! " + msg_txt

                    alerts.append({
                        "reminderKey": rem_key,
                        "kind": "airing",
                        "inList": True,
                        "canAdd": False,
                        "isChecked": reminder_states.get(rem_key) == "checked",
                        "itemId": item["id"],
                        "anilistId": item.get("anilistId"),
                        "malId": item.get("malId"),
                        "anilistUrl": ani_url,
                        "malUrl": mal_url,
                        "title": item["title"],
                        "type": mtype,
                        "thumbnail": item.get("thumbnail", ""),
                        "badge": badge_txt,
                        "message": msg_txt,
                        "airingAt": next_at or (now_ts + 86400),
                    })

        # 2. Smart Sequel Detection
        if item.get("sequel_alert"):
            try:
                seq = json.loads(item["sequel_alert"])
                if seq and seq.get("title"):
                    seq_ani_id = int(seq["anilistId"]) if seq.get("anilistId") else None
                    seq_mal_id = int(seq["malId"]) if seq.get("malId") else None
                    seq_norm_title = _normalize_title(seq["title"])
                    seq_status = seq.get("status") or "UPCOMING"
                    seq_next_at = int(seq.get("airingAt") or 0)
                    seq_next_ep = int(seq.get("nextEp") or 1)

                    existing_seq_item = (
                        (vault_by_anilist.get(seq_ani_id) if seq_ani_id else None)
                        or (vault_by_mal.get(seq_mal_id) if seq_mal_id else None)
                        or vault_by_title.get(seq_norm_title)
                    )

                    ani_url, mal_url = _build_external_urls(mtype, seq_ani_id, seq_mal_id, seq["title"])

                    if existing_seq_item:
                        if seq_status == "RELEASING":
                            rem_key = f"airing-{existing_seq_item['id']}-ep{seq_next_ep}"
                            if reminder_states.get(rem_key) != "dismissed" and rem_key not in seen_alert_keys:
                                seen_alert_keys.add(rem_key)
                                alerts.append({
                                    "reminderKey": rem_key,
                                    "kind": "airing",
                                    "inList": True,
                                    "canAdd": False,
                                    "isChecked": reminder_states.get(rem_key) == "checked",
                                    "itemId": existing_seq_item["id"],
                                    "anilistId": seq_ani_id,
                                    "malId": seq_mal_id,
                                    "anilistUrl": ani_url,
                                    "malUrl": mal_url,
                                    "title": existing_seq_item["title"],
                                    "type": mtype,
                                    "thumbnail": existing_seq_item.get("thumbnail") or item.get("thumbnail", ""),
                                    "badge": "New Season Airing • In List",
                                    "message": f"Sequel to '{item['title']}' is currently airing in your list ({existing_seq_item.get('status')})!",
                                    "airingAt": seq_next_at or now_ts,
                                })
                    else:
                        rem_key = f"sequel-{seq_ani_id or seq_mal_id or seq_norm_title}"
                        rem_state = reminder_states.get(rem_key, "")
                        if rem_state != "dismissed" and rem_key not in seen_alert_keys:
                            seen_alert_keys.add(rem_key)
                            is_checked = rem_state == "checked"
                            status_label = "Airing Now" if seq_status == "RELEASING" else "Upcoming / Announced"
                            if seq_next_at > now_ts:
                                hours_left = max(1, int((seq_next_at - now_ts) // 3600))
                                t_str = f"in {hours_left // 24}d {hours_left % 24}h" if hours_left >= 24 else f"in {hours_left}h"
                                status_label += f" (Ep {seq_next_ep} {t_str})"

                            alerts.append({
                                "reminderKey": rem_key,
                                "kind": "sequel",
                                "inList": False,
                                "canAdd": not is_checked,
                                "isChecked": is_checked,
                                "itemId": item["id"],
                                "parentTitle": item["title"],
                                "anilistId": seq_ani_id,
                                "malId": seq_mal_id,
                                "anilistUrl": ani_url,
                                "malUrl": mal_url,
                                "title": seq["title"],
                                "type": mtype,
                                "thumbnail": item.get("thumbnail", ""),
                                "badge": f"New Season • {'Airing Now' if seq_status == 'RELEASING' else 'Upcoming'}",
                                "message": f"New season for '{item['title']}' is {status_label}! Not in your list yet.",
                                "airingAt": seq_next_at or 9999999999,
                            })
            except Exception as e:
                log_error("SEQUEL_ALERT_PARSE", f"Could not parse sequel_alert for {item.get('id')}", str(e), user_id=user_id)

        # 3. Stalled-Item Nudge Detection (>60 Days Since Last Consumed)
        if st in ("Watching", "Reading") and prog > 0:
            last_date_str = (item.get("last_consumed_at") or item.get("updated_at") or "")[:10]
            if len(last_date_str) == 10:
                try:
                    last_dt = datetime.strptime(last_date_str, "%Y-%m-%d")
                    inactive_days = (today_dt - last_dt).days
                    if inactive_days >= 60:
                        rem_key = f"stalled-{item['id']}-{last_date_str}"
                        if reminder_states.get(rem_key) != "dismissed" and rem_key not in seen_alert_keys:
                            seen_alert_keys.add(rem_key)
                            ani_url, mal_url = _build_external_urls(mtype, item.get("anilistId"), item.get("malId"), item["title"])
                            alerts.append({
                                "reminderKey": rem_key,
                                "kind": "stalled",
                                "inList": True,
                                "canAdd": False,
                                "isChecked": reminder_states.get(rem_key) == "checked",
                                "itemId": item["id"],
                                "anilistUrl": ani_url,
                                "malUrl": mal_url,
                                "title": item["title"],
                                "type": mtype,
                                "thumbnail": item.get("thumbnail", ""),
                                "badge": f"💤 Stalled • {inactive_days}d Inactive",
                                "message": f"Untouched since {last_date_str} (at {prog}/{item.get('total') or '?'}). Want to Snooze/Archive or move to On Hold?",
                                "airingAt": 9999999998,
                            })
                except Exception:
                    pass

    alerts.sort(
        key=lambda x: (
            0 if x["kind"] == "sequel" else (1 if x["kind"] == "airing" else 2),
            x.get("airingAt") or 9999999999,
        )
    )
    return {
        "calendar": calendar_by_day,
        "alerts": alerts[:40],
    }