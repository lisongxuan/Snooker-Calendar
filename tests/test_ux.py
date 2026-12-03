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


def test_rankings_mobile_has_points_country_and_search(site):
    html = (site.dist / "rankings.html").read_text(encoding="utf-8")
    # The duplicate "128 ranked players" hero card is gone; the count is a
    # compact line inside the hero.
    assert 'class="rankings-summary"' not in html
    assert 'class="ranking-number">128<' not in html
    assert "rankings-meta" in html
    # Search filters names, Chinese names and countries.
    assert 'id="rankings-filter"' in html
    assert 'id="rankings-count"' in html
    assert 'id="rankings-empty"' in html
    assert 'id="rankings-table"' in html
    assert "中国" in html
    assert "data-search=" in html
    assert "normalize('NFD')" in html
    # Every ranked row exposes points in its own cell, which the mobile CSS
    # keeps inside the viewport.
    assert "412,500" in html
    assert "ranking-points-cell" in html
    # T126 legend and labels survive.
    assert "T 表示名次与奖金并列" in html


def test_rankings_css_keeps_points_visible_at_390px(site):
    css = (site.dist / "assets" / "style.css").read_text(encoding="utf-8")
    assert "@media (max-width: 620px)" in css
    assert "table-layout: fixed" in css
    assert ".rankings-table th:nth-child(4)" in css
    assert ".rankings-table .country" in css
    assert "white-space: normal" in css


def test_player_tables_reflow_into_static_mobile_rows(site):
    html = (site.dist / "players" / "ding-junhui.html").read_text(encoding="utf-8")
    assert "table-wrap player-table-wrap player-schedule-wrap" in html
    assert "table-wrap player-table-wrap player-recent-wrap" in html
    # Scores are in the static HTML, not injected by JavaScript.
    assert '<td class="cell-score">' in html
    assert '<td class="cell-status">' in html
    css = (site.dist / "assets" / "style.css").read_text(encoding="utf-8")
    assert ".player-schedule-table tr" in css
    assert ".player-recent-table tr" in css
    assert "grid-template-areas:" in css
    assert ".player-table-wrap .data-table" in css
    assert "min-width: 0" in css
    # The repeated per-table swipe strips are gone on player pages.
    assert ".player-table-wrap::before" in css
    assert "content: none" in css


def test_mobile_player_search_is_sticky_and_has_top_link(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert 'href="#main"' in html
    assert "回到顶部" in html
    assert "Back to top" in html
    # The existing 12+12 collapse control is preserved.
    assert 'id="player-controls"' in html
    assert 'aria-controls="player-grid"' in html
    css = (site.dist / "assets" / "style.css").read_text(encoding="utf-8")
    assert ".find-bar {\n    position: sticky;" in css
    assert "grid-template-columns: minmax(0, 1fr) auto;" in css
    assert ".grid-controls-backtop" in css


def test_rankings_hint_is_off_when_the_table_fits(site):
    css = (site.dist / "assets" / "style.css").read_text(encoding="utf-8")
    assert ".rankings-table-wrap::before { display: none !important; }" in css
    html = (site.dist / "rankings.html").read_text(encoding="utf-8")
    assert "rankings-table-wrap" in html
