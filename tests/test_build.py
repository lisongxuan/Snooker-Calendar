from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET

from almanac import build, snapshot


def _json_ld(html: str) -> dict:
    blocks = re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', html, re.S
    )
    assert len(blocks) == 1
    return json.loads(blocks[0])


def test_required_dist_layout(site):
    expected = [
        "index.html",
        "rankings.html",
        "players/ding-junhui.html",
        "players/judd-trump.html",
        "events/2026-uk-championship.html",
        "events/2026-scottish-open.html",
        "ics/ding-junhui.ics",
        "ics/event-2026-uk-championship.ics",
        "sitemap.xml",
        "robots.txt",
        "assets/style.css",
    ]
    for relative in expected:
        assert (site.dist / relative).is_file(), relative
    assert site.result.players == 6
    assert site.result.events == 2
    assert site.result.ics_files == 8


def test_index_contains_navigation_and_attribution(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert "Every match." in html
    assert "players/ding-junhui.html" in html
    assert "events/2026-uk-championship.html" in html
    assert "ics/ding-junhui.ics" in html
    assert "Subscribe" in html
    assert "Data source: snooker.org" in html
    assert "Data updated" in html


def test_player_page_person_json_ld(site):
    html = (site.dist / "players" / "ding-junhui.html").read_text(encoding="utf-8")
    payload = _json_ld(html)
    assert payload["@type"] == "Person"
    assert payload["name"] == "Ding Junhui"
    assert payload["alternateName"] == "丁俊晖"
    assert payload["birthDate"] == "1987-04-01"
    assert payload["nationality"]["name"] == "China"
    assert payload["url"].endswith("/players/ding-junhui.html")
    assert payload["sameAs"][0].startswith("https://en.wikipedia.org/")


def test_event_page_sports_event_json_ld(site):
    html = (site.dist / "events" / "2026-uk-championship.html").read_text(
        encoding="utf-8"
    )
    payload = _json_ld(html)
    assert payload["@type"] == "SportsEvent"
    assert payload["name"] == "UK Championship"
    assert payload["startDate"] == "2026-11-28"
    assert payload["endDate"] == "2026-12-06"
    assert payload["location"]["name"] == "York Barbican"
    assert payload["location"]["address"]["addressLocality"] == "York"
    assert payload["eventStatus"].endswith("EventScheduled")
    assert len(payload["competitor"]) == 6
    assert {competitor["name"] for competitor in payload["competitor"]} >= {
        "Ding Junhui",
        "Judd Trump",
    }


def test_player_and_event_pages_cross_link(site):
    player_html = (site.dist / "players" / "ding-junhui.html").read_text(
        encoding="utf-8"
    )
    event_html = (site.dist / "events" / "2026-uk-championship.html").read_text(
        encoding="utf-8"
    )
    assert "events/2026-uk-championship.html" in player_html
    assert "players/ding-junhui.html" in event_html
    assert "players/zhao-xintong.html" in event_html


def test_subscribe_links_on_player_and_event_pages(site):
    player_html = (site.dist / "players" / "ding-junhui.html").read_text(
        encoding="utf-8"
    )
    event_html = (site.dist / "events" / "2026-uk-championship.html").read_text(
        encoding="utf-8"
    )
    assert "../ics/ding-junhui.ics" in player_html
    assert "webcal://127.0.0.1:8091/ics/ding-junhui.ics" in player_html
    assert "../ics/event-2026-uk-championship.ics" in event_html
    assert "webcal://127.0.0.1:8091/ics/event-2026-uk-championship.ics" in event_html


def test_sitemap_lists_all_pages(site):
    root = ET.parse(site.dist / "sitemap.xml").getroot()
    namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = {node.text for node in root.findall("sm:url/sm:loc", namespace)}
    assert "http://127.0.0.1:8091/" in locs
    assert "http://127.0.0.1:8091/rankings.html" in locs
    assert "http://127.0.0.1:8091/players/ding-junhui.html" in locs
    assert "http://127.0.0.1:8091/events/2026-uk-championship.html" in locs
    assert len(locs) == 1 + 1 + 6 + 2
    lastmods = {node.text for node in root.findall("sm:url/sm:lastmod", namespace)}
    assert lastmods == {"2026-12-01"}


def test_robots_points_at_sitemap(site):
    text = (site.dist / "robots.txt").read_text(encoding="utf-8")
    assert "User-agent: *" in text
    assert "Allow: /" in text
    assert "Sitemap: http://127.0.0.1:8091/sitemap.xml" in text


def test_assets_are_copied(site):
    css = (site.dist / "assets" / "style.css").read_text(encoding="utf-8")
    assert "--green" in css
    assert ".site-header" in css
    assert (site.dist / "assets" / "favicon.svg").is_file()


def test_rebuild_removes_stale_pages(tmp_path, site, ingested):
    stale = site.dist / "players" / "ghost.html"
    stale.write_text("old", encoding="utf-8")
    result = build.build_site(
        ingested.db_path, site.dist, base_url="http://127.0.0.1:8091"
    )
    assert not stale.exists()
    assert result.players == 6


def test_build_does_not_call_live_adapter(tmp_path, ingested, monkeypatch):
    def explode(*args, **kwargs):
        raise AssertionError("build must never call upstream")

    monkeypatch.setattr(snapshot, "_http_get_json", explode)
    monkeypatch.setattr(snapshot, "LiveAdapter", explode)
    out = tmp_path / "offline-dist"
    result = build.build_site(ingested.db_path, out)
    assert (out / "index.html").is_file()
    assert result.ics_files == 8


def test_player_page_shows_ranking_when_present(site):
    html = (site.dist / "players" / "ding-junhui.html").read_text(encoding="utf-8")
    assert '<p class="ranking-number">#8</p>' in html
    assert "412,500 points" in html
    assert "No ranking data in this snapshot" not in html



def test_old_snapshot_shows_stale_warning(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert "stale-banner" in html
    assert "可能不是最新" in html



def test_index_has_player_and_event_filters(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert 'id="player-filter"' in html
    assert 'id="event-filter"' in html
    assert 'id="player-empty"' in html
    assert 'id="event-empty"' in html



def test_custom_404_page(site):
    path = site.dist / "404.html"
    assert path.is_file()
    html = path.read_text(encoding="utf-8")
    assert "That page isn’t here" in html
    assert 'name="robots" content="noindex,follow"' in html



def test_build_writes_health(site):
    import json

    payload = json.loads((site.dist / "health.json").read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["players"] >= 1
    assert payload["matches"] >= 1
    assert payload["ics"] >= 1



def test_index_uses_auto_language_switch(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert 'data-lang="en"' in html
    assert 'class="lang-en"' in html
    assert 'class="lang-zh"' in html
    # Never put lang-zh on <html>: .lang-zh{display:none} would hide the document.
    assert '<html lang="en" class="lang-' not in html
    assert 'id="lang-toggle"' in html
    assert 'sa-lang' in html


def test_no_result_is_not_a_finished_or_drawn_match():
    from almanac.models import Match

    match = Match(id=1, event_id=1, round=1, match_no=1, player1_id=1, player2_id=2, score1=0, score2=0, winner_id=0, status=3)
    assert match.has_result is False
    assert match.is_no_result is True
    assert match.is_finished is False
    assert match.status_text == "No result"


def test_display_score_never_shows_0_0_for_unplayed_or_walkover():
    from almanac.models import Match

    upcoming = Match(id=1, event_id=1, round=1, match_no=1, player1_id=1, player2_id=2, score1=0, score2=0, winner_id=0, status=0)
    assert upcoming.display_score == "—"
    walkover = Match(id=2, event_id=1, round=1, match_no=2, player1_id=1, player2_id=2, score1=0, score2=0, winner_id=1, status=1, walkover2=True)
    assert walkover.display_score == "w/o"
    finished = Match(id=3, event_id=1, round=1, match_no=3, player1_id=1, player2_id=2, score1=6, score2=4, winner_id=1, status=1)
    assert finished.display_score == "6–4"
