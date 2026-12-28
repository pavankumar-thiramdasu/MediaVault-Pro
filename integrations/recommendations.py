# ==============================================================================
# MediaVault Pro v7.0 — Local "Because You Rated 8+..." Discovery Engine
# (integrations/recommendations.py)
# ==============================================================================
# - Zero auth required: queries AniList public GraphQL recommendations +
#   MangaBaka public search seeded from the user's top-rated (`score >= 8`) items.
# - Automatically excludes everything already in the user's vault (matching by
#   all external IDs + normalized Main/Alt titles) and collapses duplicate
#   franchise spin-offs.
# ==============================================================================

import re
from collections import Counter

from database import get_all_items, _normalize_title, _clean_match_title, log_error
from integrations.http_client import http_json_request
from integrations.mangabaka import search_mangabaka_series

_FRANCHISE_SUFFIX_RE = re.compile(
    r"\s*(?:[:\-–—]\s*(?:Season|Part|Cour|Arc|Movie|OVA|Special|Final|2nd|3rd|4th|Side Story|Gaiden|Zero).*|"
    r"\b(?:Season\s*\d+|Part\s*\d+|\d+(?:st|nd|rd|th)\s+Season|II|III|IV)\b.*)$",
    re.IGNORECASE,
)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _safe_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _franchise_key(title: str) -> str:
    base = _FRANCHISE_SUFFIX_RE.sub("", str(title or "").strip()).strip()
    return _normalize_title(base or title)


def _strip_html(text: str) -> str:
    return _HTML_TAG_RE.sub("", str(text or "")).strip()


def _build_owned_index(vault_items: list) -> dict:
    owned_al, owned_mal, owned_mb, owned_mu, owned_titles = set(), set(), set(), set(), set()
    for it in vault_items or []:
        if it.get("is_trashed"):
            continue
        if _safe_int(it.get("anilistId")):
            owned_al.add(_safe_int(it["anilistId"]))
        if _safe_int(it.get("malId")):
            owned_mal.add(_safe_int(it["malId"]))
        if _safe_int(it.get("mangabakaId")):
            owned_mb.add(_safe_int(it["mangabakaId"]))
        if _safe_int(it.get("mangaupdatesId")):
            owned_mu.add(_safe_int(it["mangaupdatesId"]))
        raw_titles = [it.get("title")] + [p.strip() for p in str(it.get("altTitles") or "").split("|") if p.strip()]
        for t in raw_titles:
            for fn in (_normalize_title, _clean_match_title):
                n = fn(t)
                if len(n) >= 3:
                    owned_titles.add(n)
    return {
        "al": owned_al,
        "mal": owned_mal,
        "mb": owned_mb,
        "mu": owned_mu,
        "titles": owned_titles,
    }


def _is_owned(cand: dict, owned: dict) -> bool:
    if _safe_int(cand.get("anilistId")) in owned["al"]:
        return True
    if _safe_int(cand.get("malId")) in owned["mal"]:
        return True
    if _safe_int(cand.get("mangabakaId")) in owned["mb"]:
        return True
    if _safe_int(cand.get("mangaupdatesId")) in owned["mu"]:
        return True
    raw = [cand.get("title")] + [p.strip() for p in str(cand.get("altTitles") or "").split("|") if p.strip()]
    for t in raw:
        if _normalize_title(t) in owned["titles"] or _clean_match_title(t) in owned["titles"]:
            return True
    return False


def _query_anilist_recs_for_seeds(seeds: list, user_id: str = "") -> list:
    """Single batched GraphQL query fetching recommendations for up to 6 top-rated seeds."""
    al_seeds = [s for s in seeds if _safe_int(s.get("anilistId")) > 0][:6]
    if not al_seeds:
        return []

    blocks = []
    variables = {}
    var_defs = []
    for idx, s in enumerate(al_seeds):
        var_defs.append(f"$id{idx}: Int")
        variables[f"id{idx}"] = int(s["anilistId"])
        blocks.append(f"""
            s{idx}: Media(id: $id{idx}) {{
                id
                recommendations(sort: RATING_DESC, perPage: 6) {{
                    nodes {{
                        rating
                        mediaRecommendation {{
                            id idMal type format status episodes chapters volumes
                            season seasonYear meanScore genres
                            title {{ english romaji native }}
                            coverImage {{ large }}
                            description(asHtml: false)
                        }}
                    }}
                }}
            }}
        """)

    query = f"query ({', '.join(var_defs)}) {{ {' '.join(blocks)} }}"
    recs = []
    try:
        res = http_json_request(
            "https://graphql.anilist.co",
            "POST",
            json_body={"query": query, "variables": variables},
            user_id=user_id,
            timeout=15,
            max_retries=1,
        )
        data = res.get("data") or {}
        for idx, seed in enumerate(al_seeds):
            nodes = ((data.get(f"s{idx}") or {}).get("recommendations") or {}).get("nodes") or []
            seed_label = f"{seed.get('title', '')} (★{int(seed.get('score') or 8)})"
            for node in nodes:
                m = (node or {}).get("mediaRecommendation") or {}
                if not m or not m.get("id"):
                    continue
                t_obj = m.get("title") or {}
                primary = t_obj.get("english") or t_obj.get("romaji") or t_obj.get("native") or ""
                if not primary:
                    continue
                alts = [t for t in (t_obj.get("romaji"), t_obj.get("native"), t_obj.get("english")) if t and t != primary]
                raw_type = str(m.get("type") or "ANIME").upper()
                fmt = str(m.get("format") or "").upper()
                item_type = "anime" if raw_type == "ANIME" else ("novel" if fmt == "NOVEL" else "manga")
                total_u = m.get("episodes") if item_type == "anime" else (m.get("chapters") or m.get("volumes"))

                recs.append({
                    "type": item_type,
                    "anilistId": int(m["id"]),
                    "malId": _safe_int(m.get("idMal")) or None,
                    "title": primary,
                    "altTitles": " | ".join(sorted(set(alts))),
                    "thumbnail": (m.get("coverImage") or {}).get("large") or "",
                    "total": _safe_int(total_u, 0),
                    "genres": m.get("genres") or [],
                    "description": _strip_html(m.get("description") or "")[:1200],
                    "release_status": m.get("status") or "",
                    "release_season": str(m.get("season") or "").upper(),
                    "season_year": _safe_int(m.get("seasonYear"), 0),
                    "mean_score": _safe_int(m.get("meanScore"), 0),
                    "rec_weight": max(1, _safe_int(node.get("rating"), 1)),
                    "source_api": "AniList",
                    "seed_label": seed_label,
                })
    except Exception as exc:
        log_error("RECS_ANILIST", "AniList recommendations query failed", str(exc), user_id=user_id)

    return recs


def _query_mangabaka_recs_for_seeds(seeds: list, user_id: str = "") -> list:
    """Queries MangaBaka public search using top genres/keywords from 8+ rated manga/novels."""
    manga_seeds = [s for s in seeds if s.get("type") in ("manga", "novel")]
    if not manga_seeds:
        return []

    genre_counter = Counter()
    for s in manga_seeds:
        for g in s.get("genres") or []:
            if g and str(g).strip():
                genre_counter[str(g).strip()] += 1

    top_terms = [g for g, _ in genre_counter.most_common(2)]
    if not top_terms:
        top_terms = [manga_seeds[0].get("title", "").split()[0]]

    recs = []
    seed_label = f"{manga_seeds[0].get('title', 'Top Manga')} (★{int(manga_seeds[0].get('score') or 8)})"
    for term in top_terms[:2]:
        if len(term) < 3:
            continue
        hits = search_mangabaka_series(term, media_type="manga", limit=8, user_id=user_id)
        for h in hits:
            recs.append({
                **h,
                "rec_weight": max(1, _safe_int(h.get("mean_score"), 70) // 10),
                "source_api": "MangaBaka",
                "seed_label": f"Genre match ({term}) • {seed_label}",
            })
    return recs


def get_personalized_recommendations(
    user_id: str,
    media_type: str = "all",
    limit: int = 24,
) -> dict:
    """
    Generates personalized 'Because You Rated 8+...' recommendations, filtering
    out all owned vault titles and collapsing duplicate franchise spin-offs.
    """
    vault_items = get_all_items(user_id, include_archived=True, include_trashed=False)
    owned = _build_owned_index(vault_items)

    req_type = str(media_type or "all").lower().strip()
    top_rated = [
        i for i in vault_items
        if _safe_int(i.get("score"), 0) >= 8
        and i.get("type") in ("anime", "manga", "novel")
        and (req_type == "all" or i.get("type") == req_type)
    ]
    top_rated.sort(
        key=lambda x: (_safe_int(x.get("score"), 0), 1 if x.get("anilistId") else 0, _safe_int(x.get("progress"), 0)),
        reverse=True,
    )

    if not top_rated:
        return {
            "items": [],
            "seed_count": 0,
            "seeds": [],
            "message": "Rate a few titles 8/10 or higher to unlock personalized recommendations!",
        }

    raw_recs = []
    raw_recs.extend(_query_anilist_recs_for_seeds(top_rated, user_id=user_id))
    if req_type in ("all", "manga", "novel"):
        raw_recs.extend(_query_mangabaka_recs_for_seeds(top_rated, user_id=user_id))

    # Deduplicate by franchise & external ID, accumulating endorsement counts
    by_franchise = {}
    for cand in raw_recs:
        if req_type != "all" and cand.get("type") != req_type:
            continue
        if _is_owned(cand, owned):
            continue

        fkey = (cand.get("type", "manga"), _franchise_key(cand.get("title", "")))
        if not fkey[1]:
            continue

        existing = by_franchise.get(fkey)
        if not existing:
            entry = dict(cand)
            entry["because_you_rated"] = [cand.get("seed_label")] if cand.get("seed_label") else []
            entry["endorsements"] = 1
            by_franchise[fkey] = entry
        else:
            existing["endorsements"] += 1
            existing["rec_weight"] += cand.get("rec_weight", 1)
            lbl = cand.get("seed_label")
            if lbl and lbl not in existing["because_you_rated"]:
                existing["because_you_rated"].append(lbl)
            # Keep the higher-scored main franchise entry (collapses spin-offs)
            if _safe_int(cand.get("mean_score"), 0) > _safe_int(existing.get("mean_score"), 0):
                for k in ("title", "thumbnail", "description", "anilistId", "malId", "mangabakaId", "mean_score", "season_year"):
                    if cand.get(k):
                        existing[k] = cand[k]

    ranked = sorted(
        by_franchise.values(),
        key=lambda r: (r.get("endorsements", 1), r.get("rec_weight", 0), _safe_int(r.get("mean_score"), 0)),
        reverse=True,
    )[:int(limit or 24)]

    return {
        "items": ranked,
        "seed_count": len(top_rated),
        "seeds": [{"title": s.get("title"), "score": s.get("score"), "type": s.get("type")} for s in top_rated[:6]],
    }