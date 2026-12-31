# ==============================================================================
# MediaVault Pro v7.1 — Shared Media Normalization, Link Merge & Lookup Helpers
# (database/repositories/media/helpers.py)
# ==============================================================================

import json
import re

_MATCH_SUFFIX_RE = re.compile(
    r"\s*(?:\((?:manhwa|manhua|manga|novel|webtoon|official|colored|raw)\)|\[(?:official|raw|manhwa|manhua)\])\s*$",
    re.IGNORECASE,
)
_URL_EXTRACT_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_YMD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_GENERIC_TITLE_STOPWORDS = {
    "none", "null", "unknown", "untitled", "manga", "manhwa", "manhua", "anime", "novel",
}
_EXT_ID_KEYS = (
    "anilistId",
    "malId",
    "simklId",
    "traktId",
    "tmdbId",
    "imdbId",
    "mangabakaId",
    "mangaupdatesId",
)


def _normalize_title(title) -> str:
    if not title:
        return ""
    return re.sub(r"[^a-z0-9]+", "", str(title).lower())


def _clean_match_title(title) -> str:
    """Normalizes title after stripping site tags like '(Manhwa)' for cross-site matching."""
    if not title:
        return ""
    stripped = _MATCH_SUFFIX_RE.sub("", str(title).strip()).strip()
    return _normalize_title(stripped)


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


def _safe_optional_int(val, fallback=None):
    if val is None or val == "":
        return fallback
    try:
        num = float(val)
        if num != num:
            return fallback
        return int(num)
    except (ValueError, TypeError):
        return fallback


def _safe_manual_hiatus(val, fallback: int = 0) -> int:
    """Normalizes manual_hiatus: -1 (forced off), 0 (auto), 1 (forced on)."""
    if val is None or val == "":
        return fallback
    if isinstance(val, bool):
        return 1 if val else 0
    num = _safe_int(val, fallback)
    if num > 0:
        return 1
    if num < 0:
        return -1
    return 0


def _compute_is_hiatus(release_status: str, manual_hiatus: int) -> bool:
    if manual_hiatus == 1:
        return True
    if manual_hiatus == -1:
        return False
    return str(release_status or "").strip().upper() == "HIATUS"


def _get_ext_id_val(item: dict, id_key: str):
    if not isinstance(item, dict):
        return None
    val = item.get(id_key)
    if val in (None, ""):
        if id_key == "mangabakaId":
            val = item.get("mangabaka_id")
        elif id_key == "mangaupdatesId":
            val = item.get("mangaupdates_id")
    return val if val not in (None, "") else None


def _normalize_thumb_url(url) -> str:
    raw = str(url or "").strip().lower()
    if not raw or "placehold.co" in raw:
        return ""
    return raw


def _merge_links(existing_links: str, incoming_links: str) -> str:
    """
    Appends new reading/streaming links without disturbing existing links.
    Deduplicates by normalized URL (ignoring trailing slashes and casing).
    """
    merged_lines = []
    seen_keys = set()

    for raw_block in (existing_links or "", incoming_links or ""):
        for line in str(raw_block).splitlines():
            clean_line = line.strip()
            if not clean_line:
                continue
            url_match = _URL_EXTRACT_RE.search(clean_line)
            dedupe_key = (
                url_match.group(0).rstrip("/").lower()
                if url_match
                else clean_line.lower()
            )
            if dedupe_key not in seen_keys:
                seen_keys.add(dedupe_key)
                merged_lines.append(clean_line)

    return "\n".join(merged_lines)


def _merge_alt_titles(primary_title: str, *alt_sources) -> str:
    """Unions alternate title strings (separated by '|') and extra titles without duplicating primary_title."""
    primary_lower = str(primary_title or "").strip().lower()
    alts = set()
    for src in alt_sources:
        if not src:
            continue
        for part in str(src).split("|"):
            clean = part.strip()
            if clean and clean.lower() != primary_lower:
                alts.add(clean)
    return " | ".join(sorted(alts))


def _extract_title_variants(item: dict) -> set:
    """
    Returns cleaned, normalized variants of an item's main title and altTitles.
    Ignores very short (<4 chars), numeric-only, or generic strings to prevent false merges.
    """
    variants = set()
    raw_candidates = [item.get("title")] + str(item.get("altTitles") or "").split("|")
    for raw in raw_candidates:
        if not raw:
            continue
        for v in (_normalize_title(raw), _clean_match_title(raw)):
            if len(v) >= 4 and not v.isdigit() and v not in _GENERIC_TITLE_STOPWORDS:
                variants.add(v)
    return variants


def _register_item_in_lookup(item: dict, mtype: str, by_id: dict, by_ext_id: dict, by_norm: dict, by_thumb: dict):
    """Registers an item across all lookup indexes so subsequent rows in the same batch match it too."""
    by_id[str(item["id"])] = item
    for id_key in _EXT_ID_KEYS:
        val = _get_ext_id_val(item, id_key)
        if val is not None:
            by_ext_id.setdefault((mtype, id_key, str(val)), item)
    for v in _extract_title_variants(item):
        by_norm.setdefault((mtype, v), item)
    norm_thumb = _normalize_thumb_url(item.get("thumbnail"))
    if norm_thumb:
        by_thumb.setdefault((mtype, norm_thumb), item)


def _build_vault_lookup(existing_items: list):
    """Builds multi-key lookup maps by id, external IDs, main/alt titles, and cover URL."""
    by_id, by_ext_id, by_norm, by_thumb = {}, {}, {}, {}
    for item in existing_items:
        mtype = item.get("type", "anime")
        _register_item_in_lookup(item, mtype, by_id, by_ext_id, by_norm, by_thumb)
    return by_id, by_ext_id, by_norm, by_thumb


def _find_vault_match(inc: dict, inc_type: str, by_id: dict, by_ext_id: dict, by_norm: dict, by_thumb: dict):
    """Matches an incoming item against the vault via ID, external IDs, main/alt title overlap, or identical cover."""
    match = by_id.get(str(inc.get("id")))
    if match:
        return match
    for id_key in _EXT_ID_KEYS:
        val = _get_ext_id_val(inc, id_key)
        if val is not None:
            match = by_ext_id.get((inc_type, id_key, str(val)))
            if match:
                return match
    for v in _extract_title_variants(inc):
        match = by_norm.get((inc_type, v))
        if match:
            return match
    norm_thumb = _normalize_thumb_url(inc.get("thumbnail"))
    if norm_thumb:
        match = by_thumb.get((inc_type, norm_thumb))
        if match:
            return match
    return None


def _parse_json_list(raw_val) -> list:
    if isinstance(raw_val, list):
        return raw_val
    if not raw_val:
        return []
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, list) else []
    except Exception:
        return []


def _parse_json_dict(raw_val) -> dict:
    if isinstance(raw_val, dict):
        return raw_val
    if not raw_val:
        return {}
    try:
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _default_progress_unit(mtype: str) -> str:
    if mtype in ("novel", "manga"):
        return "chapters"
    return "episodes"


def _normalize_category_and_genres(mtype: str, genres_list: list):
    """
    Normalizes any legacy 'kdrama' category into 'tv' while adding 'K-Drama'
    to its genres list so K-Dramas appear seamlessly inside TV Shows.
    """
    clean_type = str(mtype or "anime").lower().strip()
    g_out = list(genres_list or [])
    if clean_type == "kdrama":
        clean_type = "tv"
        if "K-Drama" not in g_out:
            g_out.insert(0, "K-Drama")
    if clean_type not in ("anime", "manga", "novel", "movie", "tv"):
        clean_type = "anime"
    return clean_type, g_out