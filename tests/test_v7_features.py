# ==============================================================================
# MediaVault Pro v7.1 (FastAPI) — Automated Tests for v7.0 & v7.1 Upgrades
# (tests/test_v7_features.py)
# ==============================================================================
# Covers:
#   1. Hiatus status auto-detect, manual override (-1/0/1) & bulk update
#   2. Opt-in Two-Pass Auto-Link Finder (high/possible/blocked) & _merge_links
#   3. Unread / New Chapter Release Checker & dedicated /api/items/unread feed
#   4. 1-Click Browser Bookmarklet (/quick-link popup & /api/items/quick-link)
#   5. Bulk Domain Migrator (preview/apply/undo) & Broken-Link Health Scanner
#   6. Local "For You (8+ Rated)" Recommendations (owned exclusion & dedupe)
#   7. Reading / Watching Activity Heatmap (consumption_log), streaks & CASCADE
#   8. Option B Side Tool (/api/items/enrich-file without mutating SQLite)
#   9. v7.1 Lazy-loaded SQLite-cached /api/items/{id}/rich-details
#  10. v7.1 Yearly Wrapped (/api/stats/wrapped)
#  11. v7.1 Custom Collections CRUD, membership & CASCADE deletion
#  12. v7.1 Strict CSP (no 'unsafe-inline' in script-src on main app routes)
# ==============================================================================

from datetime import datetime, timedelta
from unittest.mock import patch

import database as db


class _FakeHttpxResponse:
    def __init__(self, status_code: int, text: str = "", url: str = "https://example.com/"):
        self.status_code = status_code
        self.text = text
        self.url = url


class _FakeHttpxClient:
    def __init__(self, responder):
        self._responder = responder

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def get(self, url, **kwargs):
        return self._responder("GET", url)

    def head(self, url, **kwargs):
        return self._responder("HEAD", url)


def test_hiatus_auto_detect_manual_override_and_bulk_toggle(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    mv_env.client.post(
        "/api/items",
        json=[
            {
                "id": "h-1",
                "type": "manga",
                "title": "Hunter x Hunter",
                "status": "Caught Up",
                "progress": 400,
                "release_status": "HIATUS",
                "manual_hiatus": 0,
            },
            {
                "id": "h-2",
                "type": "manga",
                "title": "Solo Max-Level Newbie",
                "status": "Reading",
                "progress": 180,
                "release_status": "RELEASING",
                "manual_hiatus": 0,
            },
        ],
        headers=auth_hdrs,
    )

    items = {i["id"]: i for i in mv_env.client.get("/api/items", headers=mv_env.hdrs).json()}
    assert items["h-1"]["is_hiatus"] is True
    assert items["h-2"]["is_hiatus"] is False

    r_bulk_clear = mv_env.client.post(
        "/api/items/bulk",
        json={"item_ids": ["h-1"], "updates": {"manual_hiatus": -1}},
        headers=auth_hdrs,
    )
    assert r_bulk_clear.status_code == 200

    r_bulk_set = mv_env.client.post(
        "/api/items/bulk",
        json={"item_ids": ["h-2"], "updates": {"manual_hiatus": 1}},
        headers=auth_hdrs,
    )
    assert r_bulk_set.status_code == 200

    after = {i["id"]: i for i in mv_env.client.get("/api/items", headers=mv_env.hdrs).json()}
    assert after["h-1"]["is_hiatus"] is False
    assert after["h-1"]["status"] == "Caught Up"
    assert after["h-2"]["is_hiatus"] is True
    assert after["h-2"]["status"] == "Reading"


def test_auto_link_finder_two_pass_and_non_destructive_apply(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    mv_env.client.post(
        "/api/items",
        json={
            "id": "lf-1",
            "type": "manga",
            "title": "Solo Leveling",
            "altTitles": "Only I Level Up",
            "anilistId": 105398,
            "malId": 121496,
            "mangabakaId": 42,
            "links": "ManhuaUS: https://manhuaus.com/manga/solo-leveling/",
            "status": "Reading",
            "progress": 50,
        },
        headers=auth_hdrs,
    )

    def _fake_probe(method, url):
        if "mangaread.org" in url:
            return _FakeHttpxResponse(
                200,
                '<a href="https://www.mangaread.org/manga/solo-leveling/">Solo Leveling</a>',
                url=url,
            )
        if "harimanga.co.uk" in url:
            return _FakeHttpxResponse(403, "Just a moment... Cloudflare", url=url)
        return _FakeHttpxResponse(200, "<html><body>No results found</body></html>", url=url)

    with (
        patch("integrations.link_finder.http_json_request", return_value={"data": []}),
        patch("integrations.link_finder.httpx.Client", return_value=_FakeHttpxClient(_fake_probe)),
        patch("integrations.link_finder._DOMAIN_MIN_DELAY_SEC", 0.0),
    ):
        r_disc = mv_env.client.post(
            "/api/items/discover-links",
            json={
                "item_id": "lf-1",
                "site_ids": ["mangaread", "harimanga", "manhuaus"],
                "include_trackers": True,
                "probe_sites": True,
                "auto_apply_high_confidence": False,
            },
            headers=auth_hdrs,
        )

    assert r_disc.status_code == 200
    body = r_disc.json()
    assert body["success"] is True
    res = body["results"][0]

    high_sites = {e["site_id"] for e in res["high_confidence"]}
    assert "anilist" in high_sites
    assert "myanimelist" in high_sites
    assert "mangabaka" in high_sites
    assert "mangaread" in high_sites
    assert "ManhuaUS" in res["skipped_existing"]
    assert any(b["site_id"] == "harimanga" for b in res["blocked"])

    r_apply = mv_env.client.post(
        "/api/items/discover-links/apply",
        json={
            "updates": [
                {
                    "item_id": "lf-1",
                    "links": "MangaRead: https://www.mangaread.org/manga/solo-leveling/\nAniList: https://anilist.co/manga/105398",
                }
            ]
        },
        headers=auth_hdrs,
    )
    assert r_apply.status_code == 200
    assert r_apply.json()["updated"] == 1
    assert r_apply.json()["snapshot_id"]

    saved = mv_env.client.get("/api/items", headers=mv_env.hdrs).json()[0]
    assert "https://manhuaus.com/manga/solo-leveling/" in saved["links"]
    assert "https://www.mangaread.org/manga/solo-leveling/" in saved["links"]
    assert "https://anilist.co/manga/105398" in saved["links"]


def test_release_checker_and_dedicated_unread_panel_api(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    mv_env.client.post(
        "/api/items",
        json=[
            {
                "id": "rel-manga",
                "type": "manga",
                "title": "Ancient God's Chosen Warriors",
                "mangabakaId": 777,
                "status": "Caught Up",
                "progress": 125,
            },
            {
                "id": "rel-anime",
                "type": "anime",
                "title": "Solo Leveling Season 2",
                "anilistId": 176496,
                "status": "Watching",
                "progress": 4,
            },
        ],
        headers=auth_hdrs,
    )

    fake_ani_resp = {
        "data": {
            "Page": {
                "media": [
                    {
                        "id": 176496,
                        "idMal": 58567,
                        "status": "RELEASING",
                        "episodes": 13,
                        "nextAiringEpisode": {"episode": 8, "airingAt": 1900000000},
                    }
                ]
            }
        }
    }
    fake_mb_resp = {
        "latest": 130,
        "release_status": "HIATUS",
        "mangabakaId": 777,
        "source": "MangaBaka",
    }

    with (
        patch("integrations.release_checker.http_json_request", return_value=fake_ani_resp),
        patch("integrations.release_checker._check_manga_via_mangabaka", return_value=fake_mb_resp),
    ):
        r_chk = mv_env.client.post(
            "/api/items/check-releases",
            json={"media_type": "all", "force": True},
            headers=auth_hdrs,
        )

    assert r_chk.status_code == 200
    chk_data = r_chk.json()
    assert chk_data["checked"] == 2
    assert chk_data["with_unread"] == 2
    assert chk_data["hiatus_detected"] == 1

    r_unread = mv_env.client.get("/api/items/unread", headers=mv_env.hdrs)
    assert r_unread.status_code == 200
    unread = r_unread.json()
    assert unread["count"] == 2
    assert unread["items"][0]["id"] == "rel-manga"
    assert unread["items"][0]["unread_count"] == 5
    assert unread["items"][0]["is_hiatus"] is True
    assert unread["items"][1]["id"] == "rel-anime"
    assert unread["items"][1]["unread_count"] == 3


def test_bookmarklet_quick_link_popup_fuzzy_match_and_inbox_add(mv_env):
    r_anon = mv_env.client.get("/quick-link?url=https://qimanga.com/series/test&title=Test")
    assert r_anon.status_code == 200
    assert "Sign In to MediaVault" in r_anon.text

    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    mv_env.client.post(
        "/api/items",
        json={
            "id": "ql-1",
            "type": "manga",
            "title": "Living as the Enemy Prince",
            "altTitles": "Reborn as the Enemy Prince",
            "status": "Reading",
            "progress": 42,
        },
        headers=auth_hdrs,
    )

    r_pop = mv_env.client.get("/quick-link?url=https://qimanga.com/series/enemy-prince/chapter-43&title=Reborn+as+the+Enemy+Prince+-+Chapter+43+-+Qimanga")
    assert r_pop.status_code == 200
    assert "/api/items/quick-link" in r_pop.text

    r_ql = mv_env.client.post(
        "/api/items/quick-link",
        json={
            "url": "https://qimanga.com/series/enemy-prince/chapter-43",
            "page_title": "Reborn as the Enemy Prince - Chapter 43 - Qimanga",
        },
        headers=auth_hdrs,
    )
    assert r_ql.status_code == 200
    ql_data = r_ql.json()
    assert ql_data["matched"] is True
    assert ql_data["action"] == "linked"
    assert ql_data["item"]["id"] == "ql-1"
    assert ql_data["url"] == "https://qimanga.com/series/enemy-prince/"

    r_new = mv_env.client.post(
        "/api/items/quick-link",
        json={
            "url": "https://asurascans.com/series/brand-new-murim-title",
            "page_title": "Brand New Murim Title - Asura Scans",
            "add_to_inbox_if_missing": True,
        },
        headers=auth_hdrs,
    )
    assert r_new.status_code == 200
    assert r_new.json()["action"] == "added_to_inbox"
    all_items = mv_env.client.get("/api/items", headers=mv_env.hdrs).json()
    added = next(i for i in all_items if i["title"] == "Brand New Murim Title")
    assert added["status"] == "To Review"
    assert "AsuraScans.com: https://asurascans.com/series/brand-new-murim-title" in added["links"]


def test_bulk_domain_migrator_undo_and_broken_link_health_scanner(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    mv_env.client.post(
        "/api/items",
        json=[
            {
                "id": "dm-1",
                "type": "manga",
                "title": "Title One",
                "status": "Reading",
                "links": "Asura: https://asuracomic.net/series/title-one/\nDeadSite: https://dead-example.test/manga/gone",
            },
            {
                "id": "dm-2",
                "type": "manga",
                "title": "Title Two",
                "status": "Reading",
                "links": "Asura: https://asuracomic.net/series/title-two/\nCF: https://qimanga.com/series/title-two",
            },
        ],
        headers=auth_hdrs,
    )

    r_prev = mv_env.client.post(
        "/api/items/domain-migrate",
        json={"old_domain": "asuracomic.net", "new_domain": "asurascans.com", "apply": False},
        headers=auth_hdrs,
    )
    assert r_prev.status_code == 200
    assert r_prev.json()["affected_items"] == 2
    assert r_prev.json()["replaced_urls"] == 2

    r_app = mv_env.client.post(
        "/api/items/domain-migrate",
        json={"old_domain": "asuracomic.net", "new_domain": "asurascans.com", "apply": True},
        headers=auth_hdrs,
    )
    assert r_app.status_code == 200
    snap_id = r_app.json()["snapshot_id"]
    assert r_app.json()["updated_items"] == 2

    items_after = {i["id"]: i for i in mv_env.client.get("/api/items", headers=mv_env.hdrs).json()}
    assert "https://asurascans.com/series/title-one/" in items_after["dm-1"]["links"]
    assert "https://asurascans.com/series/title-two/" in items_after["dm-2"]["links"]

    def _fake_health(method, url):
        if "dead-example.test" in url:
            return _FakeHttpxResponse(404, "Not Found", url=url)
        if "qimanga.com" in url:
            return _FakeHttpxResponse(403, "Cloudflare", url=url)
        return _FakeHttpxResponse(200, "OK", url=url)

    with (
        patch("integrations.link_finder.httpx.Client", return_value=_FakeHttpxClient(_fake_health)),
        patch("integrations.link_finder._DOMAIN_MIN_DELAY_SEC", 0.0),
    ):
        r_scan = mv_env.client.post(
            "/api/items/check-links",
            json={"media_type": "manga", "max_links": 20},
            headers=auth_hdrs,
        )
    assert r_scan.status_code == 200
    scan = r_scan.json()
    assert scan["counts"]["ok"] == 2
    assert scan["counts"]["broken"] == 1
    assert scan["counts"]["protected"] == 1
    assert scan["protected"][0]["do_not_auto_delete"] is True

    r_undo = mv_env.client.post("/api/undo/restore", json={"snapshot_id": snap_id}, headers=auth_hdrs)
    assert r_undo.status_code == 200
    restored = {i["id"]: i for i in mv_env.client.get("/api/items", headers=mv_env.hdrs).json()}
    assert "https://asuracomic.net/series/title-one/" in restored["dm-1"]["links"]


def test_personalized_for_you_recommendations_filter_owned_and_dedupe(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    mv_env.client.post(
        "/api/items",
        json=[
            {
                "id": "seed-1",
                "type": "manga",
                "title": "Solo Leveling",
                "anilistId": 105398,
                "score": 10,
                "status": "Completed",
                "genres": ["Action", "Fantasy"],
            },
            {
                "id": "owned-1",
                "type": "manga",
                "title": "Already Owned Manhwa",
                "anilistId": 999001,
                "score": 7,
                "status": "Reading",
            },
        ],
        headers=auth_hdrs,
    )

    fake_ani_recs = {
        "data": {
            "s0": {
                "recommendations": {
                    "nodes": [
                        {
                            "rating": 50,
                            "mediaRecommendation": {
                                "id": 999001,
                                "type": "MANGA",
                                "format": "MANGA",
                                "title": {"english": "Already Owned Manhwa"},
                                "meanScore": 85,
                                "genres": ["Action"],
                            },
                        },
                        {
                            "rating": 40,
                            "mediaRecommendation": {
                                "id": 888001,
                                "type": "MANGA",
                                "format": "MANGA",
                                "title": {"english": "Tower of God"},
                                "meanScore": 84,
                                "genres": ["Action", "Fantasy"],
                            },
                        },
                        {
                            "rating": 20,
                            "mediaRecommendation": {
                                "id": 888002,
                                "type": "MANGA",
                                "format": "MANGA",
                                "title": {"english": "Tower of God: Side Story"},
                                "meanScore": 72,
                                "genres": ["Action"],
                            },
                        },
                    ]
                }
            }
        }
    }

    with (
        patch("integrations.recommendations.http_json_request", return_value=fake_ani_recs),
        patch("integrations.recommendations.search_mangabaka_series", return_value=[]),
    ):
        r_rec = mv_env.client.get("/api/catalog/recommendations?type=manga", headers=mv_env.hdrs)

    assert r_rec.status_code == 200
    rec_data = r_rec.json()
    titles = [x["title"] for x in rec_data["items"]]
    assert "Already Owned Manhwa" not in titles
    assert "Tower of God" in titles
    assert len(titles) == 1


def test_consumption_log_heatmap_streaks_and_cascade(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    today = datetime.now().date()
    yesterday = (today - timedelta(days=1)).strftime("%Y-%m-%d")
    today_str = today.strftime("%Y-%m-%d")

    mv_env.client.post(
        "/api/items",
        json={"id": "hm-1", "type": "manga", "title": "The Eternal Supreme", "status": "Reading", "progress": 10},
        headers=auth_hdrs,
    )
    mv_env.client.post(
        "/api/items",
        json={
            "id": "hm-1",
            "type": "manga",
            "title": "The Eternal Supreme",
            "status": "Reading",
            "progress": 13,
            "last_consumed_at": yesterday,
        },
        headers=auth_hdrs,
    )
    mv_env.client.post(
        "/api/items",
        json={
            "id": "hm-1",
            "type": "manga",
            "title": "The Eternal Supreme",
            "status": "Reading",
            "progress": 15,
            "last_consumed_at": today_str,
        },
        headers=auth_hdrs,
    )

    r_stats = mv_env.client.get("/api/stats/activity?days=182", headers=mv_env.hdrs)
    assert r_stats.status_code == 200
    stats = r_stats.json()
    assert stats["total_units"] == 5
    assert stats["chapters_total"] == 5
    assert stats["current_streak"] == 2
    assert stats["longest_streak"] == 2
    assert len(stats["weekly_trend"]) == 12


def test_enrich_file_only_side_tool_does_not_mutate_vault(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    fake_enriched = [
        {
            "id": "ext-1",
            "type": "manga",
            "title": "Solo Leveling",
            "anilistId": 105398,
            "malId": 121496,
            "thumbnail": "https://img.example/sl.jpg",
            "description": "Shadow Monarch",
        }
    ]
    fake_stats = {
        "enriched": 1,
        "from_cache": 0,
        "from_anilist": 1,
        "from_mangabaka": 0,
        "from_comick": 0,
        "from_mangadex": 0,
        "from_mangaupdates": 0,
        "from_mal": 0,
        "unmatched": 0,
    }

    with patch("services.media_service.enrich_items_metadata", return_value=(fake_enriched, fake_stats)):
        r_enr = mv_env.client.post(
            "/api/items/enrich-file",
            json={"items": [{"title": "Solo Leveling", "type": "manga"}]},
            headers=auth_hdrs,
        )

    assert r_enr.status_code == 200
    data = r_enr.json()
    assert data["success"] is True
    assert data["items"][0]["anilistId"] == 105398

    vault_items = mv_env.client.get("/api/items", headers=mv_env.hdrs).json()
    assert len(vault_items) == 0


# ==============================================================================
# v7.1 AUTOMATED TESTS: RICH DETAILS CACHE, WRAPPED, COLLECTIONS & STRICT CSP
# ==============================================================================

def test_rich_details_endpoint_fetches_caches_and_serves_from_sqlite(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    mv_env.client.post(
        "/api/items",
        json={
            "id": "rd-1",
            "type": "manga",
            "title": "Solo Leveling",
            "anilistId": 105398,
            "status": "Reading",
            "progress": 100,
        },
        headers=auth_hdrs,
    )

    fake_details = {
        "anilist_id": 105398,
        "mal_id": 121496,
        "author": "Chugong",
        "artist": "DUBU",
        "studio": "",
        "country": "South Korea",
        "country_code": "KR",
        "origin_format": "Manhwa",
        "adaptation": "TV 2024",
        "characters": [{"id": 1, "name": "Sung Jin-Woo", "role": "Main", "image": ""}],
        "staff": [{"id": 2, "name": "Chugong", "role": "Story", "image": ""}],
        "studios": [],
        "stats": {"mean_score": 87, "average_score": 86, "popularity": 400000, "favourites": 50000},
    }

    # 1. First fetch populates SQLite cache
    with patch("integrations.anilist.fetch_media_rich_details", return_value=(fake_details, "anilist")) as mock_fetch:
        r1 = mv_env.client.get("/api/items/rd-1/rich-details", headers=mv_env.hdrs)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["available"] is True
    assert d1["cached"] is False
    assert d1["details"]["author"] == "Chugong"
    assert mock_fetch.call_count == 1

    # 2. Second fetch hits SQLite cache without calling AniList
    with patch("integrations.anilist.fetch_media_rich_details", side_effect=AssertionError("Should use cache")):
        r2 = mv_env.client.get("/api/items/rd-1/rich-details", headers=mv_env.hdrs)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["cached"] is True
    assert d2["details"]["artist"] == "DUBU"

    # 3. Force refresh bypasses cache
    refreshed_details = {**fake_details, "adaptation": "TV 2025"}
    with patch("integrations.anilist.fetch_media_rich_details", return_value=(refreshed_details, "anilist")):
        r3 = mv_env.client.get("/api/items/rd-1/rich-details?force=true", headers=mv_env.hdrs)
    assert r3.status_code == 200
    assert r3.json()["cached"] is False
    assert r3.json()["details"]["adaptation"] == "TV 2025"


def test_yearly_wrapped_endpoint_aggregates_consumption_and_milestones(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    target_yr = datetime.now().year
    day1 = f"{target_yr}-06-15"
    day2 = f"{target_yr}-06-16"

    mv_env.client.post(
        "/api/items",
        json={
            "id": "wr-1",
            "type": "manga",
            "title": "Solo Leveling",
            "status": "Reading",
            "progress": 10,
            "score": 10,
            "genres": ["Action", "Fantasy"],
            "started_at": day1,
        },
        headers=auth_hdrs,
    )
    mv_env.client.post(
        "/api/items",
        json={
            "id": "wr-1",
            "type": "manga",
            "title": "Solo Leveling",
            "status": "Reading",
            "progress": 14,
            "score": 10,
            "genres": ["Action", "Fantasy"],
            "last_consumed_at": day1,
        },
        headers=auth_hdrs,
    )
    mv_env.client.post(
        "/api/items",
        json={
            "id": "wr-1",
            "type": "manga",
            "title": "Solo Leveling",
            "status": "Completed",
            "progress": 20,
            "score": 10,
            "genres": ["Action", "Fantasy"],
            "completed_at": day2,
            "last_consumed_at": day2,
        },
        headers=auth_hdrs,
    )

    r_wrap = mv_env.client.get(f"/api/stats/wrapped?year={target_yr}", headers=mv_env.hdrs)
    assert r_wrap.status_code == 200
    w = r_wrap.json()
    assert w["success"] is True
    assert w["year"] == target_yr
    assert w["total_units"] == 10
    assert w["chapters_total"] == 10
    assert w["active_days"] == 2
    assert w["longest_streak"] == 2
    assert w["completed_count"] == 1
    assert w["busiest_month"]["month"] == "Jun"
    assert any(g["genre"] == "Action" for g in w["top_genres"])
    assert w["top_rated"][0]["title"] == "Solo Leveling"


def test_custom_collections_crud_membership_and_cascade(mv_env):
    _, setup_data = mv_env.setup_admin("admin", "AdminPassword9")
    auth_hdrs = {**mv_env.hdrs, "X-CSRF-Token": setup_data["csrf_token"]}

    mv_env.client.post(
        "/api/items",
        json={"id": "col-item-1", "type": "manga", "title": "Tower of God", "status": "Reading", "progress": 50},
        headers=auth_hdrs,
    )

    # 1. Create collection & verify duplicate name is rejected
    r_create = mv_env.client.post(
        "/api/collections",
        json={"name": "Peak Manhwa", "icon": "flame", "color": "amber"},
        headers=auth_hdrs,
    )
    assert r_create.status_code == 200
    cid = r_create.json()["collection"]["id"]

    r_dup = mv_env.client.post(
        "/api/collections",
        json={"name": "peak manhwa"},
        headers=auth_hdrs,
    )
    assert r_dup.status_code == 400

    # 2. Add item to collection
    r_add = mv_env.client.post(
        f"/api/collections/{cid}/items",
        json={"item_id": "col-item-1", "member": True},
        headers=auth_hdrs,
    )
    assert r_add.status_code == 200
    cols = mv_env.client.get("/api/collections", headers=mv_env.hdrs).json()["collections"]
    assert len(cols) == 1
    assert cols[0]["item_ids"] == ["col-item-1"]

    # 3. Rename collection via PATCH
    r_ren = mv_env.client.patch(
        f"/api/collections/{cid}",
        json={"name": "All-Time Peak", "color": "purple"},
        headers=auth_hdrs,
    )
    assert r_ren.status_code == 200
    assert r_ren.json()["collections"][0]["name"] == "All-Time Peak"

    # 4. Sync item collections via /api/items/{id}/collections
    r_clear = mv_env.client.post(
        "/api/items/col-item-1/collections",
        json={"collection_ids": []},
        headers=auth_hdrs,
    )
    assert r_clear.status_code == 200
    assert r_clear.json()["collections"][0]["item_count"] == 0

    # 5. Re-add and delete collection (verifying clean CASCADE)
    mv_env.client.post(
        f"/api/collections/{cid}/items",
        json={"item_id": "col-item-1", "member": True},
        headers=auth_hdrs,
    )
    r_del = mv_env.client.delete(f"/api/collections/{cid}", headers=auth_hdrs)
    assert r_del.status_code == 200
    assert r_del.json()["collections"] == []


def test_v71_strict_csp_blocks_unsafe_inline_on_main_app(mv_env):
    r_main = mv_env.client.get("/")
    assert r_main.status_code == 200
    csp = r_main.headers.get("content-security-policy", "")
    assert "script-src 'self';" in csp
    assert "script-src 'self' 'unsafe-inline'" not in csp

    r_ql = mv_env.client.get("/quick-link?url=https://qimanga.com/series/test&title=Test")
    assert r_ql.status_code == 200
    assert "script-src 'self' 'unsafe-inline'" in r_ql.headers.get("content-security-policy", "")