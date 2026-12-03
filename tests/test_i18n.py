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
