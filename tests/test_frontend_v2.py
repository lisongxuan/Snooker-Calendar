import json
import re
from datetime import datetime, timezone
from urllib.parse import quote

from almanac import build, snapshot


def test_new_frontend_keeps_feeds_and_links_to_them_from_home(tmp_path, ingested):
    base = "https://example.test/almanac"
    classic = tmp_path / "classic"
    new = tmp_path / "new"
    build.build_site(ingested.db_path, classic, base_url=base, frontend="classic")
    build.build_site(ingested.db_path, new, base_url=base, frontend="new")

    home = (new / "index.html").read_text(encoding="utf-8")
    assert "World rankings" in home and "世界排名" in home
    assert 'property="og:site_name" content="Snooker Calendar"' in home
    assert 'data-title-zh="斯诺克日历"' in home
    actions = re.search(r'<div class="hero-actions">(.*?)</div>', home, re.S)
    assert actions is not None
    assert 'href="#players"' in actions[1] and 'href="calendar.html"' in actions[1]
    assert "assets/almanac-v2.css" in home
    assert 'class="brand-mark" src="assets/favicon.svg"' in home
    assert 'datetime="2026-12-03T10:00:00Z" data-local-time="snapshot"' in home
    assert "data-expand-rankings" in home
    assert 'id="matches"' in home
    for name in ("ding-junhui", "event-2026-uk-championship"):
        path = f"/ics/{name}.ics"
        url = base + path
        assert f'href="{url}" data-copy-url' in home
        assert f'href="ics/{name}.ics" download data-feed-action="download-ics"' in home
        assert f'href="webcal://example.test/almanac{path}"' in home
        assert f'href="https://calendar.google.com/calendar/render?cid={quote(url, safe="")}"' in home

    for page in ("rankings.html", "events/2026-uk-championship.html", "players/ding-junhui.html"):
        html = (new / page).read_text(encoding="utf-8")
        assert "assets/almanac-v2.js" in html
        assert "data-copy-url" in html
    rankings = (new / "rankings.html").read_text(encoding="utf-8")
    assert "data-expand-rankings" not in rankings and "data-next" not in rankings
    player = (new / "players/ding-junhui.html").read_text(encoding="utf-8")
    assert "Ranking titles" in player and "Season record" in player

    classic_feeds = {p.name: p.read_bytes() for p in (classic / "ics").glob("*.ics")}
    new_feeds = {p.name: p.read_bytes() for p in (new / "ics").glob("*.ics")}
    assert classic_feeds
    assert classic_feeds == new_feeds


def test_new_frontend_loads_configured_umami_tracker(tmp_path, ingested, monkeypatch):
    out = tmp_path / "new"
    monkeypatch.setenv("VITE_UMAMI_SCRIPT_SRC", "https://analytics.example.test/script.js")
    monkeypatch.delenv("VITE_UMAMI_SCRIPT_DATA", raising=False)
    build.build_site(ingested.db_path, out, frontend="new")
    assert 'data-website-id=' not in (out / "index.html").read_text(encoding="utf-8")

    monkeypatch.setenv("VITE_UMAMI_SCRIPT_DATA", "test-website-id")
    build.build_site(ingested.db_path, out, frontend="new")
    tracker = 'src="https://analytics.example.test/script.js" data-website-id="test-website-id"'
    for page in ("index.html", "calendar.html", "rankings.html", "players/ding-junhui.html",
                 "events/2026-uk-championship.html", "404.html"):
        assert (out / page).read_text(encoding="utf-8").count(tracker) == 1


def test_tournaments_follow_current_then_future_then_completed_order(
    tmp_path, db_conn, snapshot_data, monkeypatch
):
    class BuildClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 9, 16, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(build, "datetime", BuildClock)
    extra_events = [
        ("future-later", "2026-12-15", "2026-12-16"),
        ("past-earlier-end", "2026-12-05", "2026-12-08"),
        ("live-starts-today", "2026-12-10", "2026-12-10"),
        ("past-later-end", "2026-11-26", "2026-12-09"),
        ("future-sooner", "2026-12-11", "2026-12-12"),
        ("dates-pending", "", ""),
    ]
    for event_id, (slug, start, end) in enumerate(extra_events, start=4000):
        snapshot_data["events"].append({
            "id": event_id, "slug": slug, "name": slug,
            "season": 2026, "start_date": start, "end_date": end,
        })
    snapshot.ingest_snapshot(db_conn, snapshot_data, source="fixture")
    out = tmp_path / "new"
    build.build_site(tmp_path / "dev.db", out, frontend="new")

    home = (out / "index.html").read_text(encoding="utf-8")
    expected = [
        "live-starts-today", "2026-scottish-open",
        "future-sooner", "future-later",
        "past-later-end", "past-earlier-end", "2026-uk-championship",
        "dates-pending",
    ]
    positions = [home.index(f'href="events/{slug}.html"') for slug in expected]
    assert positions == sorted(positions)
    assert positions[2] < home.index('class="all-events"') < positions[3]


def test_match_calendar_includes_every_match_and_groups_by_beijing_date(tmp_path, ingested):
    out = tmp_path / "new"
    result = build.build_site(ingested.db_path, out, frontend="new")
    html = (out / "calendar.html").read_text(encoding="utf-8")
    payload = re.search(r'id="calendar-data">(.*?)</script>', html, re.S)
    assert payload is not None
    calendar = json.loads(payload[1])
    assert sum(map(len, calendar["days"].values())) + len(calendar["undated"]) == result.matches
    assert any(
        match["time"] == "03:05" and match["slug"] == "2026-uk-championship"
        for match in calendar["days"]["2026-12-02"]
    )
    assert 'href="calendar.html"' in (out / "index.html").read_text(encoding="utf-8")
