"""End-to-end tests against a trimmed snapshot of real snooker.org data.

``fixtures/real_uk_2026.json`` keeps real ids, names, scores, round names and
times from the 2026 UK Championship snapshot: 12 players, one event and eight
matches (seven finished, one live).  It is deliberately small, but it is not
synthetic, so these tests catch the "works on the sample fixture" class of bug.
"""
from __future__ import annotations

import copy
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from icalendar import Calendar

from almanac import build, db, snapshot
from almanac.models import RoundInfo

ROOT = Path(__file__).resolve().parents[1]
REAL_FIXTURE = ROOT / "fixtures" / "real_uk_2026.json"
BASE_URL = "https://snookeralmanac.arkady14.site"
EVENT_SLUG = "uk-championship-2026"


def _json_ld(html: str) -> dict:
    blocks = re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', html, re.S
    )
    assert len(blocks) == 1
    return json.loads(blocks[0])


def _tbody_rows(html: str) -> int:
    return sum(
        block.count("<tr>")
        for block in re.findall(r"<tbody>(.*?)</tbody>", html, re.S)
    )


def _feed_map(payload: bytes) -> dict[str, object]:
    calendar = Calendar.from_ical(payload)
    return {str(event["UID"]): event for event in calendar.walk("VEVENT")}


def _ingest_and_build(tmp_path: Path, data: dict) -> SimpleNamespace:
    db_path = tmp_path / "real.db"
    conn = db.init_db(db_path)
    stats = snapshot.ingest_snapshot(
        conn, data, source="fixture", target=str(REAL_FIXTURE)
    )
    conn.close()
    out = tmp_path / "dist"
    result = build.build_site(db_path, out, base_url=BASE_URL)
    return SimpleNamespace(
        dist=out, result=result, stats=stats, db_path=db_path
    )


@pytest.fixture
def real_data() -> dict:
    with REAL_FIXTURE.open(encoding="utf-8") as handle:
        return json.load(handle)


@pytest.fixture
def real_build(tmp_path, real_data, monkeypatch) -> SimpleNamespace:
    captured_at = datetime.fromisoformat(real_data["generated_at"])

    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return captured_at.astimezone(tz)

    monkeypatch.setattr(build, "datetime", FixtureClock)
    return _ingest_and_build(tmp_path, real_data)


# ---------------------------------------------------------------------------
# Fixture and ingest contract
# ---------------------------------------------------------------------------
def test_real_fixture_is_a_faithful_trimmed_snapshot(real_data):
    assert real_data["source"] == "snooker.org"
    assert real_data["as_of"] == "2026-12-03"
    assert len(real_data["players"]) == 12
    assert len(real_data["events"]) == 1
    assert len(real_data["matches"]) == 8

    event = real_data["events"][0]
    assert event["id"] == 2561
    assert event["name"] == "UK Championship"
    assert event["venue"] == "Barbican Centre"
    assert [(round_["round"], round_["name"]) for round_ in event["rounds"]] == [
        (7, "Round 1"),
        (8, "Round 2"),
    ]

    # snooker.org's Distance is frames-to-win: 6 means best of 11.
    assert RoundInfo(event_id=2561, round=7, distance=6).best_of == "Best of 11"
    assert RoundInfo(event_id=2561, round=7).best_of == ""

    matches = {(match["round"], match["match_no"]): match for match in real_data["matches"]}
    assert set(matches) == {(7, 1), (7, 3), (7, 5), (7, 7), (7, 8), (8, 1), (8, 3), (8, 4)}
    assert matches[(7, 1)]["score1"] == 6
    assert matches[(7, 1)]["score2"] == 2
    assert matches[(8, 3)]["status"] == 1
    assert matches[(8, 3)]["ended_at"] == ""


def test_real_ingest_is_idempotent(tmp_path, real_data):
    conn = db.init_db(tmp_path / "idempotent.db")
    first = snapshot.ingest_snapshot(conn, real_data, source="fixture")
    second = snapshot.ingest_snapshot(conn, real_data, source="fixture")

    assert first.players == 12
    assert first.events == 1
    assert first.rounds == 2
    assert first.matches_inserted == 8
    assert second.matches_inserted == 0
    assert second.matches_unchanged == 8
    assert second.sequences_bumped == 0

    counts = db.table_counts(conn)
    assert counts["players"] == 12
    assert counts["rounds"] == 2
    assert counts["matches"] == 8
    rows = conn.execute("SELECT sequence, uid FROM matches").fetchall()
    assert [int(row["sequence"]) for row in rows] == [0] * 8
    assert len({str(row["uid"]) for row in rows}) == 8
    conn.close()


# ---------------------------------------------------------------------------
# Build output
# ---------------------------------------------------------------------------
def test_real_build_renders_real_results_and_rounds(real_build):
    assert real_build.result.players == 12
    assert real_build.result.events == 1
    assert real_build.result.matches == 8
    assert real_build.result.ics_files == 13

    html = (real_build.dist / "events" / f"{EVENT_SLUG}.html").read_text(
        encoding="utf-8"
    )
    assert _tbody_rows(html) == 8
    for text in (
        "UK Championship",
        "Mark Selby",
        "Matthew Selt",
        "Ronnie O'Sullivan",
        "Neil Robertson",
        "Joe O'Connor",
        "6–2",
        "4–6",
        "In progress",
        "Round 1",
        "Round 2",
        "Best of 11",
    ):
        assert text in html, text
    # Semantics: machine-readable timestamps, not just formatted text.
    assert '<time datetime="2026-11-28T13:14:14Z">' in html
    assert '<time datetime="2026-12-03T12:56:33Z">' in html
    # Real cross-links.
    assert 'href="../players/matthew-selt.html"' in html
    assert 'href="../players/chang-bingyu.html"' in html

    for slug in (
        "mark-selby",
        "matthew-selt",
        "mark-j-williams",
        "stephen-maguire",
        "judd-trump",
        "hossein-vafaei",
        "ronnie-o-sullivan",
        "jack-lisowski",
        "neil-robertson",
        "liam-highfield",
        "chang-bingyu",
        "joe-o-connor",
    ):
        assert (real_build.dist / "players" / f"{slug}.html").is_file(), slug

    index = (real_build.dist / "index.html").read_text(encoding="utf-8")
    assert "UK Championship" in index
    assert "Mark Selby" in index
    # The two live matches are not hidden behind "no upcoming matches".
    assert "Live &amp; upcoming" in index
    assert "In progress" in index


def test_real_event_and_player_feeds_share_canonical_vevents(real_build):
    event_path = real_build.dist / "ics" / f"event-{EVENT_SLUG}.ics"
    raw = event_path.read_bytes()
    for line in raw.split(b"\r\n"):
        assert len(line) <= 75
    assert not re.search(rb"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", raw)

    event_map = _feed_map(raw)
    assert len(event_map) == 8
    assert len(set(event_map)) == 8

    for slug in ("mark-selby", "ronnie-o-sullivan", "judd-trump"):
        player_map = _feed_map(
            (real_build.dist / "ics" / f"{slug}.ics").read_bytes()
        )
        assert player_map
        for uid, player_event in player_map.items():
            assert uid in event_map
            assert player_event.to_ical() == event_map[uid].to_ical()
            assert int(player_event["SEQUENCE"]) == 0

    selby_match = event_map["snooker-uk-championship-2026-r7-m1@snooker-calendar"]
    description = str(selby_match["DESCRIPTION"])
    assert "Players: Mark Selby vs Matthew Selt" in description
    assert "Round: Round 1 (Best of 11)" in description
    assert "Score: 6-2" in description

    live_match = event_map["snooker-uk-championship-2026-r8-m3@snooker-calendar"]
    assert "Judd Trump vs Joe O'Connor" in str(live_match["SUMMARY"])
    assert "0-0" not in str(live_match["SUMMARY"])


def test_real_sitemap_and_json_ld_use_the_real_event(real_build):
    root = ET.parse(real_build.dist / "sitemap.xml").getroot()
    namespace = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = {node.text for node in root.findall("sm:url/sm:loc", namespace)}
    assert len(locs) == 1 + 1 + 12 + 1
    assert f"{BASE_URL}/" in locs
    assert f"{BASE_URL}/rankings.html" in locs
    assert f"{BASE_URL}/events/{EVENT_SLUG}.html" in locs
    assert f"{BASE_URL}/players/mark-selby.html" in locs

    html = (real_build.dist / "events" / f"{EVENT_SLUG}.html").read_text(
        encoding="utf-8"
    )
    payload = _json_ld(html)
    assert payload["@type"] == "SportsEvent"
    assert payload["name"] == "UK Championship"
    assert payload["startDate"] == "2026-11-28"
    assert payload["endDate"] == "2026-12-06"
    assert payload["location"]["name"] == "Barbican Centre"
    assert payload["location"]["address"]["addressLocality"] == "York"
    assert f"{BASE_URL}/events/{EVENT_SLUG}.html" == payload["url"]
    competitors = {item["name"] for item in payload["competitor"]}
    assert len(competitors) == 12
    assert {"Mark Selby", "Ronnie O'Sullivan", "Chang Bingyu"} <= competitors

    robots = (real_build.dist / "robots.txt").read_text(encoding="utf-8")
    assert f"Sitemap: {BASE_URL}/sitemap.xml" in robots


def test_real_player_page_without_rankings_is_clear(real_build):
    html = (real_build.dist / "players" / "mark-selby.html").read_text(
        encoding="utf-8"
    )
    assert "No ranking data in this snapshot" in html
    assert "Not ranked" not in html
    assert "Rankings are imported separately from match data." in html
    assert "Season record" in html
    assert "<dd>2</dd>" in html  # two finished matches
    # The event is still live; a player's schedule pill must not say Completed.
    assert '<span class="pill live"><span class="lang-en">Live</span>' in html
    assert '<span class="pill completed">' not in html

    payload = _json_ld(html)
    assert payload["@type"] == "Person"
    assert payload["name"] == "Mark Selby"
    assert payload["url"] == f"{BASE_URL}/players/mark-selby.html"
    assert "ranking" not in payload["description"].lower()


# ---------------------------------------------------------------------------
# Empty and placeholder states
# ---------------------------------------------------------------------------
def test_real_empty_event_has_a_clear_empty_state(tmp_path, real_data):
    data = copy.deepcopy(real_data)
    empty = copy.deepcopy(data["events"][0])
    empty.update(
        {
            "id": 2560,
            "slug": "masters-2026",
            "name": "Masters",
            "short_name": "Masters",
            "start_date": "2027-01-10",
            "end_date": "2027-01-17",
            "venue": "Alexandra Palace",
            "city": "London",
            "country": "England",
            "defending_champion": "Kyren Wilson",
            "num_competitors": 16,
            "num_results": 0,
            "num_active": 0,
            "num_upcoming": 0,
            "rounds": [],
        }
    )
    data["events"].append(empty)
    built = _ingest_and_build(tmp_path, data)

    html = (built.dist / "events" / "masters-2026.html").read_text(
        encoding="utf-8"
    )
    assert "No matches in this snapshot" in html
    assert "No matches have been scheduled for this event yet." in html
    assert "No players are attached to this event yet." in html
    assert "No matches are scheduled yet" in html
    assert "Download .ics" not in html
    payload = _json_ld(html)
    assert "competitor" not in payload

    # Empty event feeds are not generated or advertised.
    assert not (built.dist / "ics" / "event-masters-2026.ics").exists()


def test_real_placeholder_player_is_not_published(tmp_path, real_data):
    data = copy.deepcopy(real_data)
    data["players"].append(
        {
            "id": 376,
            "slug": "tbd",
            "first_name": "TBD",
            "last_name": " ",
            "display_name": "TBD  ",
            "full_name": "TBD  ",
        }
    )
    built = _ingest_and_build(tmp_path, data)

    # The row remains usable for match labels, but gets no page or feed.
    assert built.stats.players == 13
    assert built.result.players == 12
    assert not (built.dist / "players" / "tbd.html").exists()
    assert not (built.dist / "ics" / "tbd.ics").exists()
    sitemap = (built.dist / "sitemap.xml").read_text(encoding="utf-8")
    assert "/players/tbd.html" not in sitemap
    index = (built.dist / "index.html").read_text(encoding="utf-8")
    assert "players/tbd.html" not in index
