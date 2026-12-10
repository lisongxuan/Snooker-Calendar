from __future__ import annotations

import copy
from urllib.parse import quote

from almanac import build, db, snapshot


def test_subscription_actions_on_player_and_event_pages(site):
    player_html = (site.dist / "players" / "ding-junhui.html").read_text(
        encoding="utf-8"
    )
    event_html = (site.dist / "events" / "2026-uk-championship.html").read_text(
        encoding="utf-8"
    )
    player_feed = "http://127.0.0.1:8091/ics/ding-junhui.ics"
    event_feed = "http://127.0.0.1:8091/ics/event-2026-uk-championship.ics"
    for html, feed in ((player_html, player_feed), (event_html, event_feed)):
        assert (
            "https://calendar.google.com/calendar/render?cid=" + quote(feed, safe="")
        ) in html
        assert "Add to Google Calendar" in html
        assert "Copy feed URL" in html
        assert 'data-copy-feed' in html
        assert 'data-feed-url' in html
        assert 'readonly' in html
        assert 'value="' + feed + '"' in html
        for label in ("Apple Calendar", "Google Calendar", "Outlook", "订阅说明"):
            assert label in html
        assert "<script src=" not in html
        assert "googletagmanager" not in html


def test_copy_feed_script_has_a_select_fallback(site):
    html = (site.dist / "players" / "ding-junhui.html").read_text(encoding="utf-8")
    assert "navigator.clipboard.writeText" in html
    assert "document.execCommand('copy')" in html
    assert "input.select()" in html
    assert "data-copy-status" in html


def test_player_with_only_scheduled_matches_keeps_feed_actions(
    tmp_path, snapshot_data
):
    data = copy.deepcopy(snapshot_data)
    for match in data["matches"]:
        if 2001 in (match["player1_id"], match["player2_id"]):
            match.update(
                score1=0,
                score2=0,
                winner_id=0,
                status=0,
                started_at="",
                ended_at="",
                scheduled_at="2027-01-01T13:00:00Z",
            )
    db_path = tmp_path / "scheduled.db"
    conn = db.init_db(db_path)
    snapshot.ingest_snapshot(conn, data, source="fixture")
    conn.close()
    out = tmp_path / "scheduled-dist"
    build.build_site(db_path, out, base_url="http://127.0.0.1:8091")
    html = (out / "players" / "judd-trump.html").read_text(encoding="utf-8")
    assert "Copy feed URL" in html
    assert 'href="../ics/judd-trump.ics"' in html
    assert "No completed matches in this snapshot." in html
