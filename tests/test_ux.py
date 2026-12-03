"""Product/UX regression tests for the player-review fixes."""
from __future__ import annotations

from urllib.parse import quote


def test_player_hero_leads_with_subscribe_cta(site):
    html = (site.dist / "players" / "ding-junhui.html").read_text(encoding="utf-8")
    assert 'href="#player-subscribe"' in html
    assert "订阅此人赛程" in html
    assert "Subscribe to this player’s schedule" in html
    # The entry point is in the first screen, before the full subscribe card.
    assert html.index("hero-actions") < html.index('id="player-subscribe"')
    # The navigation entry point is visible even for scheduled-only players.
    assert "免费 · 无需账号 · 自动更新" in html


def test_feed_box_demotes_one_time_download(site):
    html = (site.dist / "players" / "ding-junhui.html").read_text(encoding="utf-8")
    feed = "http://127.0.0.1:8091/ics/ding-junhui.ics"
    assert (
        "https://calendar.google.com/calendar/render?cid=" + quote(feed, safe="")
    ) in html
    assert "Add to Google Calendar" in html
    assert "Apple Calendar" in html
    assert "Copy feed URL" in html
    # .ics is now a secondary, explicitly one-time link, never a primary button.
    assert "Download .ics (one-time file)" in html
    assert "下载 .ics（一次性文件）" in html
    assert "不会自动更新" in html
    assert '<a class="button" href="../ics/ding-junhui.ics"' not in html
    assert "SEQUENCE" not in html
    # Copy failure must be actionable on a phone, not desktop-only.
    assert "长按上方链接" in html
    assert "Ctrl/Cmd+C" in html


def test_event_hero_has_subscribe_entry_and_card(site):
    html = (site.dist / "events" / "2026-uk-championship.html").read_text(
        encoding="utf-8"
    )
    assert 'id="event-subscribe"' in html
    assert 'href="#event-subscribe"' in html
    assert "订阅整项赛事" in html
    assert "Subscribe to this tournament" in html
    assert html.index("hero-actions") < html.index('id="event-subscribe"')


