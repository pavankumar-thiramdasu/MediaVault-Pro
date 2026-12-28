# ==============================================================================
# MediaVault Pro v6.4 — Multi-Source Auto-Enrichment (integrations/enrichment.py)
# ==============================================================================
# Lookup order per missing title (retries Main + Alternate titles automatically,
# and continues across stages if only partial data was found):
#   1. Local SQLite `catalog_cache` (exact title / alt-title match, 0 network)
#   2. AniList Public GraphQL (batches of 5, plus alt-title fallback & synonyms)
#   3. MangaBaka Public API v1 (for manga/novel — strong manhwa/manhua/novel
#      coverage and AniList/MAL/MangaUpdates cross-IDs, no login required)
#   4. Comick.dev Library API `/titles` (when Comick OAuth is connected)
#   5. MangaDex Public API (fallback for niche Manhwa / Manhua)
#   6. MangaUpdates API v1 (metadata-only fallback with `mu_enriched_at` local
#      cache: backfills aliases, description, cover, year, status, genres, and
#      anime adaptation notes; excludes Hentai/Doujinshi)
#   7. MyAnimeList REST v2 (if linked) / Jikan v4 public MAL API fallback
# ==============================================================================

import re
import time
import urllib.parse

from database import (
    get_all_items,
    search_local_catalog,
    upsert_catalog_items,
    log_error,
    _normalize_title,
)
from integrations.http_client import http_json_request, _resolve_active_token
from integrations.comick import search_comick_titles
from integrations.mangabaka import search_mangabaka_series, lookup_mangabaka_by_source
from integrations.mangaupdates import (
    lookup_mangaupdates_metadata,
    search_mangaupdates_series,
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SCRAPED_NOISE_RE = re.compile(
    r"\s*(?:[-–—|:]\s*(?:chapter|ch\.?|ep\.?|episode)\s*\d+.*|\((?:manhwa|manhua|manga|novel|webtoon|official|colored|raw)\)|\[(?:official|raw|manhwa|manhua)\])\s*$",
    re.IGNORECASE,
)


def _safe_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        num = float(val)
        if num != num:
            return default
        return int(num)
    except (ValueError, TypeError):
        return default


def _clean_search_title(raw_title: str) -> str:
    """Strips common scraper suffixes (e.g., '(Manhwa)', '- Chapter 45') for cleaner search."""
    t = str(raw_title or "").strip()
    cleaned = _SCRAPED_NOISE_RE.sub("", t).strip()
    return cleaned or t


def _strip_html(text: str) -> str:
    if not text:
        return ""
    return _HTML_TAG_RE.sub("", str(text)).strip()


def _item_search_candidates(item: dict, max_total: int = 4) -> list:
    """Returns deduplicated cleaned search titles: Main Title first, then Alternate Titles."""
    raw_list = [item.get("title")]
    alt_str = item.get("altTitles") or ""
    if alt_str:
        raw_list.extend(part.strip() for part in str(alt_str).split("|") if part and part.strip())

    out = []
    seen = set()
    for raw in raw_list:
        clean = _clean_search_title(raw)
        if not clean or len(clean) < 2:
            continue
        key = _normalize_title(clean) or clean.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(clean[:80])
        if len(out) >= max_total:
            break
    return out


def _meta_title_keys(meta: dict) -> set:
    keys = set()
    raw_list = [meta.get("title")]
    if meta.get("altTitles"):
        raw_list.extend(p.strip() for p in str(meta["altTitles"]).split("|") if p and p.strip())
    for t in raw_list:
        s = str(t or "").strip()
        if not s:
            continue
        nt = _normalize_title(s)
        if nt and len(nt) >= 2:
            keys.add(nt)
        if len(s) >= 2:
            keys.add(s.lower())
    return keys


def _needs_enrichment(item: dict, existing_vault_match: dict = None) -> bool:
    """Returns True if an item is missing cover art or synopsis."""
    thumb = item.get("thumbnail") or (existing_vault_match.get("thumbnail") if existing_vault_match else "")
    desc = item.get("description") or (existing_vault_match.get("description") if existing_vault_match else "")
    return not (thumb and desc)


def _apply_metadata_preserve_user_fields(target: dict, meta: dict) -> dict:
    """
    Merges discovered API metadata into `target` while strictly preserving
    user-scraped reading links, progress, status, score, and personal notes.
    """
    merged = dict(target)
    if not merged.get("anilistId") and meta.get("anilistId"):
        ani_id = _safe_int(meta.get("anilistId"), 0)
        if ani_id > 0:
            merged["anilistId"] = ani_id
    if not merged.get("malId") and meta.get("malId"):
        mal_id = _safe_int(meta.get("malId"), 0)
        if mal_id > 0:
            merged["malId"] = mal_id
    if not merged.get("mangabakaId") and meta.get("mangabakaId"):
        mb_id = _safe_int(meta.get("mangabakaId"), 0)
        if mb_id > 0:
            merged["mangabakaId"] = mb_id
    if not merged.get("mangaupdatesId") and meta.get("mangaupdatesId"):
        mu_id = _safe_int(meta.get("mangaupdatesId"), 0)
        if mu_id > 0:
            merged["mangaupdatesId"] = mu_id
    if meta.get("mu_enriched_at"):
        merged["mu_enriched_at"] = str(meta["mu_enriched_at"])
    if not merged.get("thumbnail") and meta.get("thumbnail"):
        merged["thumbnail"] = meta["thumbnail"]
    if not merged.get("description") and meta.get("description"):
        merged["description"] = meta["description"]
    if not merged.get("genres") and meta.get("genres"):
        merged["genres"] = meta["genres"]
    if _safe_int(merged.get("total"), 0) == 0 and _safe_int(meta.get("total"), 0) > 0:
        merged["total"] = _safe_int(meta.get("total"), 0)
    if not merged.get("release_status") and meta.get("release_status"):
        merged["release_status"] = meta["release_status"]
    if not merged.get("release_season") and meta.get("release_season"):
        merged["release_season"] = str(meta["release_season"]).upper()
    if _safe_int(merged.get("season_year"), 0) == 0 and _safe_int(meta.get("season_year"), 0) > 0:
        merged["season_year"] = _safe_int(meta.get("season_year"), 0)
    if not merged.get("adaptation_note") and meta.get("adaptation_note"):
        merged["adaptation_note"] = str(meta["adaptation_note"])[:300]
    if not merged.get("source_credit") and meta.get("source_credit"):
        merged["source_credit"] = str(meta["source_credit"])[:120]

    alts = set(p.strip() for p in str(merged.get("altTitles") or "").split("|") if p.strip())
    for cand in str(meta.get("altTitles") or "").split("|"):
        cand = cand.strip()
        if cand and cand.lower() != str(merged.get("title") or "").lower():
            alts.add(cand)
    if meta.get("title") and meta["title"].lower() != str(merged.get("title") or "").lower():
        alts.add(meta["title"])
    merged["altTitles"] = " | ".join(sorted(alts)[:16])
    return merged


def _format_anilist_media(m: dict, mtype: str) -> dict:
    t_obj = m.get("title") or {}
    primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or ""
    syns = m.get("synonyms") or []
    raw_alts = [t_obj.get("english"), t_obj.get("romaji"), t_obj.get("native"), *(syns if isinstance(syns, list) else [])]
    alts = [str(t).strip() for t in raw_alts if t and str(t).strip() and str(t).strip().lower() != primary.lower()]
    total_units = m.get("episodes") if mtype == "anime" else (m.get("chapters") or m.get("volumes"))
    return {
        "catalog_key": f"anilist-{mtype}-{m['id']}",
        "type": mtype,
        "anilistId": m.get("id"),
        "malId": m.get("idMal"),
        "title": primary,
        "altTitles": " | ".join(sorted(set(alts))[:10]),
        "thumbnail": (m.get("coverImage") or {}).get("large") or "",
        "total": _safe_int(total_units, 0),
        "genres": m.get("genres") or [],
        "description": _strip_html(m.get("description") or ""),
        "release_status": m.get("status") or "",
        "release_season": str(m.get("season") or "").upper(),
        "season_year": _safe_int(m.get("seasonYear"), 0),
        "mean_score": _safe_int(m.get("meanScore"), 0),
    }


def _single_lookup_anilist(query_title: str, mtype: str, user_id: str = "") -> dict:
    single_q = """
    query ($s: String, $t: MediaType) {
        Page(page: 1, perPage: 1) {
            media(search: $s, type: $t) {
                id idMal format
                title { english romaji native }
                synonyms
                coverImage { large }
                episodes chapters volumes status season seasonYear meanScore genres
                description(asHtml: false)
            }
        }
    }
    """
    ani_type = "ANIME" if mtype == "anime" else "MANGA"
    try:
        res = http_json_request(
            "https://graphql.anilist.co",
            "POST",
            json_body={"query": single_q, "variables": {"s": query_title[:80], "t": ani_type}},
            user_id=user_id,
            timeout=12,
            max_retries=1,
        )
        media_list = (res.get("data") or {}).get("Page", {}).get("media") or []
        if media_list:
            return _format_anilist_media(media_list[0], mtype)
    except Exception:
        pass
    return None


def _batch_lookup_anilist(entries: list, user_id: str = "") -> dict:
    """
    Looks up up to 5 items in a single AniList public GraphQL request.
    Falls back to individual lookups if the batched request is rejected.
    """
    if not entries:
        return {}

    var_defs = []
    field_blocks = []
    variables = {}

    for idx, entry in enumerate(entries):
        mtype = str(entry.get("type") or "manga").lower()
        ani_type = "ANIME" if mtype == "anime" else "MANGA"
        q_title = _clean_search_title(entry.get("title", ""))[:80]

        var_defs.append(f"$s{idx}: String, $t{idx}: MediaType")
        variables[f"s{idx}"] = q_title
        variables[f"t{idx}"] = ani_type
        field_blocks.append(f"""
            m{idx}: Page(page: 1, perPage: 1) {{
                media(search: $s{idx}, type: $t{idx}) {{
                    id idMal format
                    title {{ english romaji native }}
                    synonyms
                    coverImage {{ large }}
                    episodes chapters volumes status season seasonYear meanScore genres
                    description(asHtml: false)
                }}
            }}
        """)

    query = f"query ({', '.join(var_defs)}) {{ {' '.join(field_blocks)} }}"
    found = {}
    try:
        res = http_json_request(
            "https://graphql.anilist.co",
            "POST",
            json_body={"query": query, "variables": variables},
            user_id=user_id,
            timeout=20,
            max_retries=2,
        )
        data = res.get("data") or {}
        for idx, entry in enumerate(entries):
            media_list = (data.get(f"m{idx}") or {}).get("media") or []
            if media_list:
                mtype = str(entry.get("type") or "manga").lower()
                found[idx] = _format_anilist_media(media_list[0], mtype)
        return found
    except Exception as batch_err:
        log_error(
            "AUTO_ENRICH_ANILIST_BATCH",
            "Batch failed; falling back to single AniList queries",
            str(batch_err),
            user_id=user_id,
        )

    for idx, entry in enumerate(entries):
        mtype = str(entry.get("type") or "manga").lower()
        q_title = _clean_search_title(entry.get("title", ""))[:80]
        hit = _single_lookup_anilist(q_title, mtype, user_id=user_id)
        if hit:
            found[idx] = hit
        time.sleep(0.45)
    return found


def _lookup_mangabaka(item: dict, user_id: str = "") -> dict:
    """Looks up Manga/Manhwa/Manhua/Novel metadata via MangaBaka v1 public API."""
    mtype = str(item.get("type") or "manga").lower()
    if mtype not in ("manga", "novel"):
        return None

    for src_slug, id_key in (("anilist", "anilistId"), ("my-anime-list", "malId")):
        fid = item.get(id_key)
        if fid:
            meta = lookup_mangabaka_by_source(src_slug, fid, media_type=mtype, user_id=user_id)
            if meta and (meta.get("thumbnail") or meta.get("description") or meta.get("mangabakaId")):
                return meta

    candidates = _item_search_candidates(item, max_total=3)
    item_keys = _meta_title_keys(item)
    fallback_first = None
    for idx, cand in enumerate(candidates):
        hits = search_mangabaka_series(cand, media_type=mtype, limit=5, user_id=user_id)
        if not hits:
            continue
        for h in hits:
            if _meta_title_keys(h) & item_keys:
                return h
        if idx == 0 and fallback_first is None:
            fallback_first = hits[0]
    return fallback_first


def _lookup_comick(item: dict, user_id: str = "") -> dict:
    """
    Looks up Manga / Manhwa / Manhua / Anime on Comick.dev's tracker API
    (`GET /integrations/v1/titles`) when the user has connected Comick.
    """
    mtype = str(item.get("type") or "manga").lower()
    if mtype not in ("anime", "manga", "novel"):
        return None

    candidates = _item_search_candidates(item, max_total=3)
    if not candidates:
        return None
    item_keys = _meta_title_keys(item)
    item_al = _safe_int(item.get("anilistId"), 0)
    item_mal = _safe_int(item.get("malId"), 0)

    fallback_first = None
    for idx, cand in enumerate(candidates):
        hits = search_comick_titles(user_id, cand, media_type=mtype, limit=5)
        if not hits:
            continue
        for h in hits:
            if (item_al and _safe_int(h.get("anilistId"), 0) == item_al) or (
                item_mal and _safe_int(h.get("malId"), 0) == item_mal
            ):
                return h
        for h in hits:
            if _meta_title_keys(h) & item_keys:
                return h
        if idx == 0 and fallback_first is None:
            fallback_first = hits[0]
        time.sleep(0.15)

    return fallback_first


def _lookup_mangadex_single(q_title: str, mtype: str, user_id: str = "") -> dict:
    params = urllib.parse.urlencode(
        [
            ("title", q_title),
            ("limit", "1"),
            ("includes[]", "cover_art"),
            ("order[relevance]", "desc"),
        ]
    )
    url = f"https://api.mangadex.org/manga?{params}"
    res = http_json_request(url, "GET", user_id=user_id, timeout=12, max_retries=1)
    data_list = res.get("data") or []
    if not data_list:
        return None

    md = data_list[0]
    md_id = md.get("id")
    attrs = md.get("attributes") or {}

    title_map = attrs.get("title") or {}
    primary = title_map.get("en") or next(iter(title_map.values()), "") or q_title

    alts = []
    for alt_obj in attrs.get("altTitles") or []:
        if isinstance(alt_obj, dict):
            for val in alt_obj.values():
                if val and str(val).strip().lower() != primary.lower():
                    alts.append(str(val).strip())

    desc_map = attrs.get("description") or {}
    desc = desc_map.get("en") or next(iter(desc_map.values()), "") or ""

    cover_file = ""
    for rel in md.get("relationships") or []:
        if rel.get("type") == "cover_art":
            cover_file = (rel.get("attributes") or {}).get("fileName") or ""
            if cover_file:
                break
    thumb = f"https://uploads.mangadex.org/covers/{md_id}/{cover_file}.512.jpg" if (md_id and cover_file) else ""

    genres = []
    for tag in attrs.get("tags") or []:
        tag_name = ((tag.get("attributes") or {}).get("name") or {}).get("en")
        if tag_name and tag_name not in genres:
            genres.append(tag_name)

    links_obj = attrs.get("links") or {}
    ani_id = int(links_obj["al"]) if str(links_obj.get("al", "")).isdigit() else None
    mal_id = int(links_obj["mal"]) if str(links_obj.get("mal", "")).isdigit() else None

    total_ch = _safe_int(attrs.get("lastChapter"), 0)

    raw_st = str(attrs.get("status") or "").lower()
    rel_status = "RELEASING" if raw_st == "ongoing" else ("FINISHED" if raw_st == "completed" else raw_st.upper())

    return {
        "catalog_key": f"mangadex-{mtype}-{md_id}",
        "type": mtype,
        "anilistId": ani_id,
        "malId": mal_id,
        "title": primary,
        "altTitles": " | ".join(sorted(set(alts))[:6]),
        "thumbnail": thumb,
        "total": total_ch,
        "genres": genres[:8],
        "description": _strip_html(desc)[:3000],
        "release_status": rel_status,
        "season_year": _safe_int(attrs.get("year"), 0),
    }


def _lookup_mangadex(item: dict, user_id: str = "") -> dict:
    """
    Looks up Manga / Manhwa / Manhua on MangaDex's public REST API (no login needed).
    Retries Main Title and up to 2 Alternate Titles if the primary search misses.
    """
    mtype = str(item.get("type") or "manga").lower()
    if mtype not in ("manga", "novel"):
        return None
    candidates = _item_search_candidates(item, max_total=3)
    for q_title in candidates:
        try:
            hit = _lookup_mangadex_single(q_title, mtype, user_id=user_id)
            if hit:
                return hit
        except Exception as e:
            log_error("AUTO_ENRICH_MANGADEX", f"MangaDex lookup failed for '{q_title}'", str(e), user_id=user_id)
        time.sleep(0.2)
    return None


def _fallback_lookup_mal_or_jikan_single(q_title: str, mtype: str, user_id: str = "", mal_token: str = "") -> dict:
    mal_kind = "anime" if mtype == "anime" else "manga"
    q_enc = urllib.parse.quote(q_title[:60])

    if mal_token:
        try:
            url = (
                f"https://api.myanimelist.net/v2/{mal_kind}?q={q_enc}&limit=1"
                f"&fields=main_picture,synopsis,genres,num_episodes,num_chapters,num_volumes,alternative_titles,status,start_season,mean"
            )
            res = http_json_request(
                url,
                "GET",
                headers={"Authorization": f"Bearer {mal_token}"},
                user_id=user_id,
                timeout=12,
                max_retries=1,
            )
            nodes = res.get("data") or []
            if nodes:
                node = nodes[0].get("node") or {}
                alt_obj = node.get("alternative_titles") or {}
                en_title = (alt_obj.get("en") or "").strip()
                raw_title = node.get("title") or ""
                primary = en_title or raw_title
                alts = [raw_title, alt_obj.get("ja") or ""] + list(alt_obj.get("synonyms") or [])
                alts = [a.strip() for a in alts if a and a.strip() and a.strip().lower() != primary.lower()]
                start_s = node.get("start_season") or {}
                total_u = node.get("num_episodes") if mal_kind == "anime" else (node.get("num_chapters") or node.get("num_volumes"))
                return {
                    "catalog_key": f"mal-{mtype}-{node.get('id')}",
                    "type": mtype,
                    "malId": node.get("id"),
                    "title": primary,
                    "altTitles": " | ".join(sorted(set(alts))),
                    "thumbnail": (node.get("main_picture") or {}).get("large") or (node.get("main_picture") or {}).get("medium") or "",
                    "total": _safe_int(total_u, 0),
                    "genres": [g["name"] for g in (node.get("genres") or []) if g.get("name")],
                    "description": _strip_html(node.get("synopsis") or ""),
                    "release_status": (node.get("status") or "").upper(),
                    "release_season": str(start_s.get("season") or "").upper(),
                    "season_year": _safe_int(start_s.get("year"), 0),
                    "mean_score": _safe_int(float(node.get("mean") or 0) * 10, 0),
                }
        except Exception:
            pass

    try:
        url = f"https://api.jikan.moe/v4/{mal_kind}?q={q_enc}&limit=1"
        res = http_json_request(url, "GET", user_id=user_id, timeout=12, max_retries=1)
        data_list = res.get("data") or []
        if data_list:
            j = data_list[0]
            imgs = (j.get("images") or {}).get("jpg") or {}
            thumb = imgs.get("large_image_url") or imgs.get("image_url") or ""
            primary = j.get("title_english") or j.get("title") or ""
            alts = [j.get("title"), j.get("title_japanese")] + list(j.get("title_synonyms") or [])
            alts = [a.strip() for a in alts if a and a.strip() and a.strip().lower() != primary.lower()]
            total_u = j.get("episodes") if mal_kind == "anime" else (j.get("chapters") or j.get("volumes"))
            return {
                "catalog_key": f"mal-{mtype}-{j.get('mal_id')}",
                "type": mtype,
                "malId": j.get("mal_id"),
                "title": primary,
                "altTitles": " | ".join(sorted(set(alts))),
                "thumbnail": thumb,
                "total": _safe_int(total_u, 0),
                "genres": [g["name"] for g in (j.get("genres") or []) if g.get("name")],
                "description": _strip_html(j.get("synopsis") or ""),
                "release_status": "RELEASING" if j.get("publishing") or j.get("airing") else "FINISHED",
                "release_season": str(j.get("season") or "").upper(),
                "season_year": _safe_int(j.get("year"), 0),
                "mean_score": _safe_int(float(j.get("score") or 0) * 10, 0),
            }
    except Exception:
        pass

    return None


def _fallback_lookup_mal_or_jikan(item: dict, user_id: str = "", mal_token: str = "") -> dict:
    """Fallback lookup via official MAL v2 (if connected) or Jikan v4, retrying alt titles."""
    mtype = str(item.get("type") or "manga").lower()
    if mtype not in ("anime", "manga", "novel"):
        return None
    for q_title in _item_search_candidates(item, max_total=2):
        hit = _fallback_lookup_mal_or_jikan_single(q_title, mtype, user_id=user_id, mal_token=mal_token)
        if hit:
            return hit
        time.sleep(0.35)
    return None


def enrich_items_metadata(user_id: str, items: list, only_missing: bool = True):
    """
    Enriches media dicts across 7 stages (retrying Main + Alternate Titles and
    continuing through stages if a title still lacks cover art or description):
      1. Exact local SQLite `catalog_cache` match
      2. AniList GraphQL (batches of 5 + alternate-title retry)
      3. MangaBaka v1 Public API (manga/novel)
      4. Comick.dev Library API `/titles` (when Comick OAuth is connected)
      5. MangaDex Public API (fallback for Manhwa / Manhua)
      6. MangaUpdates API v1 (metadata-only fallback with local `mu_enriched_at` cache)
      7. MAL v2 / Jikan v4 fallback
    """
    if not items:
        return [], {
            "enriched": 0,
            "from_cache": 0,
            "from_anilist": 0,
            "from_mangabaka": 0,
            "from_comick": 0,
            "from_mangadex": 0,
            "from_mangaupdates": 0,
            "from_mal": 0,
            "unmatched": 0,
        }

    existing_vault = get_all_items(user_id, include_archived=True, include_trashed=True)
    vault_by_norm = {
        (i.get("type", "manga"), _normalize_title(i.get("title"))): i
        for i in existing_vault
        if i.get("title")
    }
    mal_token = _resolve_active_token(user_id, "mal")
    has_comick_token = bool(_resolve_active_token(user_id, "comick"))

    out_items = [dict(it) for it in items]
    enriched_indices = set()
    pending_api_indices = []
    catalog_to_cache = []
    stats = {
        "enriched": 0,
        "from_cache": 0,
        "from_anilist": 0,
        "from_mangabaka": 0,
        "from_comick": 0,
        "from_mangadex": 0,
        "from_mangaupdates": 0,
        "from_mal": 0,
        "unmatched": 0,
    }

    # Pass 1: Strict local catalog cache match (checks Main + Alternate Titles)
    for idx, it in enumerate(out_items):
        if not it.get("title"):
            continue
        mtype = str(it.get("type") or "manga").lower()
        if mtype not in ("anime", "manga", "novel"):
            continue

        existing_match = vault_by_norm.get((mtype, _normalize_title(it.get("title"))))
        if only_missing and not _needs_enrichment(it, existing_match):
            continue

        exact_hit = None
        for clean_q in _item_search_candidates(it, max_total=4):
            local_hits = search_local_catalog(clean_q, mtype, limit=5)
            norm_q = _normalize_title(clean_q)
            exact_hit = next(
                (
                    h for h in local_hits
                    if _normalize_title(h.get("title")) == norm_q
                    or (norm_q and norm_q in _normalize_title(h.get("altTitles")))
                ),
                None,
            )
            if exact_hit:
                break

        if exact_hit and (exact_hit.get("thumbnail") or exact_hit.get("description")):
            before_t, before_d = out_items[idx].get("thumbnail"), out_items[idx].get("description")
            out_items[idx] = _apply_metadata_preserve_user_fields(out_items[idx], exact_hit)
            if out_items[idx].get("thumbnail") != before_t or out_items[idx].get("description") != before_d:
                enriched_indices.add(idx)
                stats["from_cache"] += 1

        if not (out_items[idx].get("thumbnail") and out_items[idx].get("description")):
            pending_api_indices.append(idx)

    # Pass 2: AniList GraphQL (5 per batch on Main Title, then Alt-Title retry)
    after_anilist_incomplete = []
    batch_size = 5
    for start in range(0, len(pending_api_indices), batch_size):
        chunk_indices = pending_api_indices[start:start + batch_size]
        chunk_items = [out_items[i] for i in chunk_indices]
        ani_results = _batch_lookup_anilist(chunk_items, user_id=user_id)
        for local_pos, global_idx in enumerate(chunk_indices):
            meta = ani_results.get(local_pos)
            if meta and (meta.get("thumbnail") or meta.get("description")):
                before_t, before_d = out_items[global_idx].get("thumbnail"), out_items[global_idx].get("description")
                out_items[global_idx] = _apply_metadata_preserve_user_fields(out_items[global_idx], meta)
                catalog_to_cache.append(meta)
                if out_items[global_idx].get("thumbnail") != before_t or out_items[global_idx].get("description") != before_d:
                    enriched_indices.add(global_idx)
                    stats["from_anilist"] += 1

            if not (out_items[global_idx].get("thumbnail") and out_items[global_idx].get("description")):
                alt_cands = _item_search_candidates(out_items[global_idx], max_total=3)[1:]
                mtype = str(out_items[global_idx].get("type") or "manga").lower()
                item_keys = _meta_title_keys(out_items[global_idx])
                for alt_q in alt_cands:
                    alt_meta = _single_lookup_anilist(alt_q, mtype, user_id=user_id)
                    if alt_meta and (alt_meta.get("thumbnail") or alt_meta.get("description")):
                        if _meta_title_keys(alt_meta) & item_keys:
                            before_t, before_d = out_items[global_idx].get("thumbnail"), out_items[global_idx].get("description")
                            out_items[global_idx] = _apply_metadata_preserve_user_fields(out_items[global_idx], alt_meta)
                            catalog_to_cache.append(alt_meta)
                            if out_items[global_idx].get("thumbnail") != before_t or out_items[global_idx].get("description") != before_d:
                                enriched_indices.add(global_idx)
                                stats["from_anilist"] += 1
                            break
                    time.sleep(0.4)

            if not (out_items[global_idx].get("thumbnail") and out_items[global_idx].get("description")):
                after_anilist_incomplete.append(global_idx)

        if start + batch_size < len(pending_api_indices):
            time.sleep(0.75)

    # Pass 3: MangaBaka Public API v1 (manga & novels)
    after_mangabaka_incomplete = []
    for global_idx in after_anilist_incomplete:
        meta = _lookup_mangabaka(out_items[global_idx], user_id=user_id)
        if meta and (meta.get("thumbnail") or meta.get("description") or meta.get("mangabakaId")):
            before_t, before_d = out_items[global_idx].get("thumbnail"), out_items[global_idx].get("description")
            out_items[global_idx] = _apply_metadata_preserve_user_fields(out_items[global_idx], meta)
            catalog_to_cache.append(meta)
            if out_items[global_idx].get("thumbnail") != before_t or out_items[global_idx].get("description") != before_d:
                enriched_indices.add(global_idx)
                stats["from_mangabaka"] += 1
        if not (out_items[global_idx].get("thumbnail") and out_items[global_idx].get("description")):
            after_mangabaka_incomplete.append(global_idx)

    # Pass 4: Comick.dev Library API `/titles` (when Comick is connected)
    after_comick_incomplete = []
    if has_comick_token:
        for global_idx in after_mangabaka_incomplete:
            meta = _lookup_comick(out_items[global_idx], user_id=user_id)
            if meta and (meta.get("thumbnail") or meta.get("description")):
                before_t, before_d = out_items[global_idx].get("thumbnail"), out_items[global_idx].get("description")
                out_items[global_idx] = _apply_metadata_preserve_user_fields(out_items[global_idx], meta)
                catalog_to_cache.append(meta)
                if out_items[global_idx].get("thumbnail") != before_t or out_items[global_idx].get("description") != before_d:
                    enriched_indices.add(global_idx)
                    stats["from_comick"] += 1
            if not (out_items[global_idx].get("thumbnail") and out_items[global_idx].get("description")):
                after_comick_incomplete.append(global_idx)
            time.sleep(0.2)
    else:
        after_comick_incomplete = after_mangabaka_incomplete

    # Pass 5: MangaDex Public API (high hit rate for Korean Manhwa & Chinese Manhua)
    after_mangadex_incomplete = []
    for global_idx in after_comick_incomplete:
        meta = _lookup_mangadex(out_items[global_idx], user_id=user_id)
        if meta and (meta.get("thumbnail") or meta.get("description")):
            before_t, before_d = out_items[global_idx].get("thumbnail"), out_items[global_idx].get("description")
            out_items[global_idx] = _apply_metadata_preserve_user_fields(out_items[global_idx], meta)
            catalog_to_cache.append(meta)
            if out_items[global_idx].get("thumbnail") != before_t or out_items[global_idx].get("description") != before_d:
                enriched_indices.add(global_idx)
                stats["from_mangadex"] += 1
        if not (out_items[global_idx].get("thumbnail") and out_items[global_idx].get("description")):
            after_mangadex_incomplete.append(global_idx)
        time.sleep(0.3)

    # Pass 6: MangaUpdates API v1 (metadata-only fallback when AniList/MangaBaka miss)
    after_mu_incomplete = []
    for global_idx in after_mangadex_incomplete:
        item_cur = out_items[global_idx]
        if str(item_cur.get("type") or "").lower() in ("manga", "novel"):
            mu_meta = lookup_mangaupdates_metadata(item_cur, user_id=user_id, force=(not only_missing))
            if mu_meta:
                before_snapshot = (
                    item_cur.get("thumbnail"),
                    item_cur.get("description"),
                    item_cur.get("altTitles"),
                    item_cur.get("adaptation_note"),
                )
                out_items[global_idx] = _apply_metadata_preserve_user_fields(item_cur, mu_meta)
                catalog_to_cache.append(mu_meta)
                after_snapshot = (
                    out_items[global_idx].get("thumbnail"),
                    out_items[global_idx].get("description"),
                    out_items[global_idx].get("altTitles"),
                    out_items[global_idx].get("adaptation_note"),
                )
                if after_snapshot != before_snapshot:
                    enriched_indices.add(global_idx)
                    stats["from_mangaupdates"] += 1
        if not (out_items[global_idx].get("thumbnail") and out_items[global_idx].get("description")):
            after_mu_incomplete.append(global_idx)

    # Pass 7: MAL v2 / Jikan v4 fallback
    for global_idx in after_mu_incomplete:
        meta = _fallback_lookup_mal_or_jikan(out_items[global_idx], user_id=user_id, mal_token=mal_token)
        if meta and (meta.get("thumbnail") or meta.get("description")):
            before_t, before_d = out_items[global_idx].get("thumbnail"), out_items[global_idx].get("description")
            out_items[global_idx] = _apply_metadata_preserve_user_fields(out_items[global_idx], meta)
            catalog_to_cache.append(meta)
            if out_items[global_idx].get("thumbnail") != before_t or out_items[global_idx].get("description") != before_d:
                enriched_indices.add(global_idx)
                stats["from_mal"] += 1
        if global_idx not in enriched_indices:
            stats["unmatched"] += 1
        time.sleep(0.5)

    stats["enriched"] = len(enriched_indices)

    if catalog_to_cache:
        upsert_catalog_items(catalog_to_cache)

    return out_items, stats


def search_enrichment_candidates(user_id: str, query_str: str, media_type: str = "manga") -> list:
    """
    Returns up to 18 metadata candidates from AniList, MangaBaka, Comick (when
    connected), MangaDex, MangaUpdates, and Jikan/MAL WITHOUT filtering out
    titles already in the user's vault — used inside the Edit Entry modal.
    """
    clean_q = _clean_search_title(query_str)[:80]
    if not clean_q:
        return []
    mtype = str(media_type or "manga").lower().strip()
    if mtype not in ("anime", "manga", "novel"):
        mtype = "manga"
    ani_type = "ANIME" if mtype == "anime" else "MANGA"

    candidates = []
    seen = set()

    def _add(source_label: str, meta: dict):
        if not meta or not meta.get("title"):
            return
        key = (source_label, _normalize_title(meta["title"]), meta.get("thumbnail", ""))
        if key in seen:
            return
        seen.add(key)
        candidates.append({**meta, "source_api": source_label})

    # 1. AniList (top 5 matches)
    try:
        ani_q = """
        query ($s: String, $t: MediaType) {
            Page(page: 1, perPage: 5) {
                media(search: $s, type: $t) {
                    id idMal format
                    title { english romaji native }
                    synonyms
                    coverImage { large }
                    episodes chapters volumes status season seasonYear meanScore genres
                    description(asHtml: false)
                }
            }
        }
        """
        res = http_json_request(
            "https://graphql.anilist.co",
            "POST",
            json_body={"query": ani_q, "variables": {"s": clean_q, "t": ani_type}},
            user_id=user_id,
            timeout=12,
            max_retries=1,
        )
        for m in (res.get("data") or {}).get("Page", {}).get("media") or []:
            _add("AniList", _format_anilist_media(m, mtype))
    except Exception:
        pass

    # 2. MangaBaka Public API v1 (top 4 matches for manga/novels)
    if mtype in ("manga", "novel"):
        try:
            for mb in search_mangabaka_series(clean_q, media_type=mtype, limit=4, user_id=user_id):
                _add("MangaBaka", mb)
        except Exception:
            pass

    # 3. Comick.dev (top 4 matches when connected via OAuth)
    try:
        for cm in search_comick_titles(user_id, clean_q, media_type=mtype, limit=4):
            _add("Comick", cm)
    except Exception:
        pass

    # 4. MangaDex (top 4 matches for manga/novels)
    if mtype in ("manga", "novel"):
        try:
            params = urllib.parse.urlencode(
                [("title", clean_q), ("limit", "4"), ("includes[]", "cover_art"), ("order[relevance]", "desc")]
            )
            res = http_json_request(
                f"https://api.mangadex.org/manga?{params}",
                "GET",
                user_id=user_id,
                timeout=12,
                max_retries=1,
            )
            for md in res.get("data") or []:
                md_id = md.get("id")
                attrs = md.get("attributes") or {}
                t_map = attrs.get("title") or {}
                primary = t_map.get("en") or next(iter(t_map.values()), "") or clean_q
                desc_map = attrs.get("description") or {}
                desc = desc_map.get("en") or next(iter(desc_map.values()), "") or ""
                cover_file = ""
                for rel in md.get("relationships") or []:
                    if rel.get("type") == "cover_art":
                        cover_file = (rel.get("attributes") or {}).get("fileName") or ""
                        if cover_file:
                            break
                thumb = f"https://uploads.mangadex.org/covers/{md_id}/{cover_file}.512.jpg" if (md_id and cover_file) else ""
                genres = [
                    ((t.get("attributes") or {}).get("name") or {}).get("en")
                    for t in (attrs.get("tags") or [])
                ]
                links_obj = attrs.get("links") or {}
                _add("MangaDex", {
                    "type": mtype,
                    "anilistId": int(links_obj["al"]) if str(links_obj.get("al", "")).isdigit() else None,
                    "malId": int(links_obj["mal"]) if str(links_obj.get("mal", "")).isdigit() else None,
                    "title": primary,
                    "altTitles": "",
                    "thumbnail": thumb,
                    "total": _safe_int(attrs.get("lastChapter"), 0),
                    "genres": [g for g in genres if g][:8],
                    "description": _strip_html(desc)[:3000],
                    "season_year": _safe_int(attrs.get("year"), 0),
                })
        except Exception:
            pass

    # 5. MangaUpdates API v1 (top 3 metadata-only matches for manga/novels)
    if mtype in ("manga", "novel"):
        try:
            for mu in search_mangaupdates_series(clean_q, media_type=mtype, limit=3, user_id=user_id):
                _add("MangaUpdates", mu)
        except Exception:
            pass

    # 6. Jikan / MAL (top 3 matches)
    try:
        mal_kind = "anime" if mtype == "anime" else "manga"
        url = f"https://api.jikan.moe/v4/{mal_kind}?q={urllib.parse.quote(clean_q)}&limit=3"
        res = http_json_request(url, "GET", user_id=user_id, timeout=10, max_retries=1)
        for j in res.get("data") or []:
            imgs = (j.get("images") or {}).get("jpg") or {}
            primary = j.get("title_english") or j.get("title") or ""
            total_u = j.get("episodes") if mal_kind == "anime" else (j.get("chapters") or j.get("volumes"))
            _add("MAL", {
                "type": mtype,
                "malId": j.get("mal_id"),
                "title": primary,
                "altTitles": j.get("title") if j.get("title") != primary else "",
                "thumbnail": imgs.get("large_image_url") or imgs.get("image_url") or "",
                "total": _safe_int(total_u, 0),
                "genres": [g["name"] for g in (j.get("genres") or []) if g.get("name")],
                "description": _strip_html(j.get("synopsis") or ""),
                "season_year": _safe_int(j.get("year"), 0),
            })
    except Exception:
        pass

    return candidates[:18]