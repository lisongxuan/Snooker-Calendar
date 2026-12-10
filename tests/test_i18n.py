from __future__ import annotations


def test_detail_pages_finish_chinese_labels(site):
    player_html = (site.dist / "players" / "ding-junhui.html").read_text(
        encoding="utf-8"
    )
    event_html = (site.dist / "events" / "2026-uk-championship.html").read_text(
        encoding="utf-8"
    )
    for text in ("下一场", "交手记录", "场次", "胜–负", "最近", "日期"):
        assert text in player_html, text
    for text in ("首页", "赛事", "16 强", "四分之一决赛", "11 局制", "进行中", "订阅说明"):
        assert text in event_html, text
    for html in (player_html, event_html):
        assert '<html lang="en" class="lang-' not in html
        assert 'id="lang-toggle"' in html


def test_round_and_status_label_helpers():
    from almanac.labels import best_of_zh, round_name_zh, status_zh

    assert round_name_zh("Round 1") == "第 1 轮"
    assert round_name_zh("Qual Round 2") == "资格赛第 2 轮"
    assert round_name_zh("Quarterfinals") == "四分之一决赛"
    assert round_name_zh("Quarter-final") == "四分之一决赛"
    assert round_name_zh("Round-Robin") == "循环赛"
    assert best_of_zh("Best of 11") == "11 局制"
    assert status_zh("In progress") == "进行中"
    assert status_zh("No result") == "无结果"


def test_event_hero_generic_type_and_location_are_chinese_clean(site):
    html = (site.dist / "events" / "2026-uk-championship.html").read_text(
        encoding="utf-8"
    )
    # The Chinese eyebrow has its own translated generic type; the English
    # line and the English event/venue data are unchanged.
    assert "赛事 · 2026 · 排名赛" in html
    assert "Event · 2026 · Ranking" in html
    assert "SNOOKER" not in html
    assert "地点" in html
    assert "York · 英格兰" in html
    assert "York Barbican · York · 英格兰" not in html
    css = (site.dist / "assets" / "style.css").read_text(encoding="utf-8")
    # Only fact labels are uppercased; value spans keep data casing.
    assert ".facts > li > span:first-child" in css
    assert ".facts span {" not in css


def test_event_type_helper_falls_back_to_english():
    from almanac.labels import event_type_zh

    assert event_type_zh("") == "斯诺克"
    assert event_type_zh("Snooker") == "斯诺克"
    assert event_type_zh("Ranking") == "排名赛"
    assert event_type_zh("Women's Snooker") == "女子斯诺克"
    assert event_type_zh("Brand New Type") == "Brand New Type"
