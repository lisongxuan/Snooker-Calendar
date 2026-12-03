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




def test_home_subscription_section_is_above_the_long_lists(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert html.index('id="subscribe"') < html.index('id="players"')
    assert html.index('id="subscribe"') < html.index('id="events"')
    assert html.index('id="subscribe"') < html.index("Live &amp; upcoming")
    # Nav and hero both land on the early section, never on a page-bottom block.
    assert 'href="index.html#subscribe"' in html


def test_home_subscription_copy_is_chinese_and_jargon_free(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    start = html.index('id="subscribe"')
    end = html.index("Live &amp; upcoming")
    section = html[start:end]
    for text in ("选择球员或赛事", "自动更新，不会重复", "无需注册账号", "通过网址添加订阅"):
        assert text in section, text
    for jargon in ("UID", "SEQUENCE", "webcal", "离线快照"):
        assert jargon not in section, jargon
    hero = html[: html.index('id="subscribe"')]
    for benefit in ("免费", "无需账号", "全中文", "自动更新"):
        assert benefit in hero, benefit
    assert "offline snapshot" not in hero
