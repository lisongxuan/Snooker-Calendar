"""Chinese display names, nicknames and CJK-aware search.

The curation itself is data, so the most valuable checks are coverage checks
against the real production snapshot: every top-64 player, every Chinese /
Hong Kong player and the major events must resolve, and an unknown name must
stay unknown instead of being guessed.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from almanac import build, db, name_zh, snapshot
from almanac.labels import search_key

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = ROOT / "fixtures" / "production_snapshot.json"
BASE_URL = "https://snookeralmanac.arkady14.site"


def _production_data() -> dict:
    return json.loads(PRODUCTION.read_text(encoding="utf-8"))


def _json_ld(html: str) -> dict:
    blocks = re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', html, re.S
    )
    assert len(blocks) == 1
    return json.loads(blocks[0])


def test_curated_tables_are_sourced_and_non_empty():
    assert len(name_zh.PLAYER_ENTRIES) >= 90
    assert len(name_zh.EVENT_ENTRIES) >= 25
    allowed_sources = {
        name_zh.SOURCE_MANUAL,
        name_zh.SOURCE_WIKIPEDIA,
        name_zh.SOURCE_OFFICIAL,
    }
    for table, label in (
        (name_zh.PLAYER_ENTRIES, "player"),
        (name_zh.EVENT_ENTRIES, "event"),
    ):
        for canonical, entry in table.items():
            assert canonical.strip(), label
            assert entry.name_zh.strip(), canonical
            assert entry.source in allowed_sources, canonical
            assert entry.aliases == tuple(dict.fromkeys(entry.aliases)), canonical
            assert entry.name_zh not in entry.aliases, canonical


def test_required_examples_resolve_to_expected_chinese_names():
    cases = {
        "Ronnie O'Sullivan": "罗尼·奥沙利文",
        "Judd Trump": "贾德·特鲁姆普",
        "Ding Junhui": "丁俊晖",
        "Zhao Xintong": "赵心童",
        "Mark Selby": "马克·塞尔比",
        "John Higgins": "约翰·希金斯",
        "Mark Williams": "马克·威廉姆斯",
        "Neil Robertson": "尼尔·罗伯逊",
        "Shaun Murphy": "肖恩·墨菲",
        "Mark Allen": "马克·艾伦",
        "Luca Brecel": "卢卡·布雷切尔",
        "Kyren Wilson": "凯伦·威尔逊",
    }
    for name, expected in cases.items():
        assert name_zh.player_name_zh(name) == expected

    aliases = {
        "Ronnie O'Sullivan": "火箭",
        "Judd Trump": "小特",
        "Mark Selby": "塞大师",
        "John Higgins": "巫师",
        "Mark Williams": "金左手",
        "Neil Robertson": "萝卜",
        "Shaun Murphy": "魔术师",
        "Mark Allen": "小钢炮",
        "Luca Brecel": "比利时子弹",
        "Kyren Wilson": "囧哥",
    }
    for name, alias in aliases.items():
        entry = name_zh.player_entry(name)
        assert entry is not None
        assert alias in entry.aliases


def test_top_64_and_all_chinese_players_are_covered():
    data = _production_data()
    ranked = sorted(
        (player for player in data["players"] if player.get("ranking")),
        key=lambda player: player["ranking"]["position"],
    )
    assert len(ranked) >= 64
    missing = [
        (player["ranking"]["position"], player["display_name"])
        for player in ranked[:64]
        if not name_zh.player_name_zh(player["display_name"])
    ]
    assert missing == []

    chinese = [
        player
        for player in data["players"]
        if player.get("nationality") in {"China", "Hong Kong"}
    ]
    assert len(chinese) >= 30
    missing_chinese = [
        player["display_name"]
        for player in chinese
        if not name_zh.player_name_zh(player["display_name"])
    ]
    assert missing_chinese == []

    for name, expected in {
        "Zhao Xintong": "赵心童",
        "Wu Yize": "吴宜泽",
        "Xiao Guodong": "肖国栋",
        "Zhang Anda": "张安达",
        "Si Jiahui": "斯佳辉",
        "Pang Junxu": "庞俊旭",
        "Zhou Yuelong": "周跃龙",
        "Fan Zhengyi": "范争一",
        "Lyu Haotian": "吕昊天",
        "Yuan Sijun": "袁思俊",
        "He Guoqiang": "贺国强",
        "Long Zehuang": "龙泽煌",
        "Gong Chenzhi": "巩晨智",
        "Bai Yulu": "白雨露",
        "Onyee Ng": "吴安仪",
        "Marco Fu": "傅家俊",
    }.items():
        assert name_zh.player_name_zh(name) == expected


def test_women_players_resolve():
    for name, expected in {
        "Reanne Evans": "瑞恩·埃文斯",
        "Mink Nutcharut": "明克·努查鲁特",
        "Bai Yulu": "白雨露",
        "Onyee Ng": "吴安仪",
        "Rebecca Kenna": "丽贝卡·肯纳",
        "Jessica Woods": "杰西卡·伍兹",
    }.items():
        assert name_zh.player_name_zh(name) == expected


def test_major_events_and_aliases_resolve():
    required = {
        "World Championship": ("世界锦标赛", "世锦赛"),
        "UK Championship": ("英锦赛", "英国锦标赛"),
        "Masters": ("大师赛", None),
        "Champion of Champions": ("冠中冠", None),
        "Shanghai Masters": ("上海大师赛", None),
        "Wuhan Open": ("武汉公开赛", None),
        "International Championship": ("国锦赛", "国际锦标赛"),
        "China Open": ("中国公开赛", None),
        "Xi'an Grand Prix": ("西安大奖赛", None),
        "Shoot Out": ("单局限时赛", "限时赛"),
        "Championship League": ("冠军联赛", None),
        "Tour Championship": ("巡回锦标赛", None),
        "Players Championship": ("球员锦标赛", None),
        "World Grand Prix": ("世界大奖赛", None),
        "German Masters": ("德国大师赛", None),
        "European Masters": ("欧洲大师赛", None),
        "British Open": ("英国公开赛", None),
        "English Open": ("英格兰公开赛", None),
        "Scottish Open": ("苏格兰公开赛", None),
        "Welsh Open": ("威尔士公开赛", None),
        "Northern Ireland Open": ("北爱尔兰公开赛", None),
        "Saudi Arabia Masters": ("沙特大师赛", None),
    }
    for name, (expected, alias) in required.items():
        entry = name_zh.event_entry(name)
        assert entry is not None, name
        assert entry.name_zh == expected, name
        if alias:
            assert alias in entry.aliases, name


def test_snapshot_variants_and_derived_event_names():
    # Real UK fixture uses the middle initial; upstream also flips "Last, First".
    assert name_zh.player_name_zh("Mark J Williams") == "马克·威廉姆斯"
    assert name_zh.player_name_zh("Zhang, Yang") == "张洋"
    assert name_zh.player_name_zh("michał szubarczyk") == "米哈乌·苏巴尔奇克"
    assert name_zh.player_name_zh("Michal Szubarczyk") == "米哈乌·苏巴尔奇克"

    assert name_zh.event_name_zh("UK Championship Qualifiers") == "英锦赛资格赛"
    assert name_zh.event_name_zh("China Open Qualifiers") == "中国公开赛资格赛"
    assert (
        name_zh.event_name_zh("Championship League Stage One Group 24")
        == "冠军联赛 第一阶段 第24组"
    )
    assert (
        name_zh.event_name_zh("UK Women's Championship Group A")
        == "英国女子锦标赛 A组"
    )
    assert (
        name_zh.event_name_zh("Women's Snooker Open- Group B")
        == "女子斯诺克公开赛 B组"
    )
    # Unknown upstream names must stay unknown rather than being guessed.
    assert name_zh.event_entry("Brand New Invitational 2027") is None
    assert name_zh.player_entry("Unlisted Player") is None


def test_search_key_normalises_width_case_accents_and_whitespace():
    assert search_key("ＪＵＤＤ　ＴＲＵＭＰ") == "judd trump"
    assert search_key("  Ｒｏｎｎｉｅ　Ｏ’Ｓｕｌｌｉｖａｎ  ") == "ronnie o sullivan"
    assert search_key("Michał Szubarczyk") == "michal szubarczyk"
    assert search_key("Joe O'Connor") == "joe o connor"
    assert search_key("  罗尼·奥沙利文  ") == "罗尼 奥沙利文"
    # The build appends a punctuation-free CJK alias, so a user can omit “·”.
    assert search_key("罗尼奥沙利文") == "罗尼奥沙利文"


def test_index_haystack_exposes_chinese_names_nicknames_and_events(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    for text in (
        "罗尼·奥沙利文",
        "罗尼奥沙利文",
        "火箭",
        "小特",
        "丁俊晖",
        "英锦赛",
        "苏格兰公开赛",
    ):
        assert text in html, text
    assert "data-search=" in html


def _matching_haystacks(html: str, query: str) -> list[str]:
    values = re.findall(r'data-search="([^"]*)"', html)
    tokens = search_key(query).split()
    return [value for value in values if all(token in value for token in tokens)]


def test_cjk_nickname_queries_hit_built_cards(site):
    index_html = (site.dist / "index.html").read_text(encoding="utf-8")
    for query in ("火箭", "小特", "塞大师", "丁俊晖", "赵心童", "英锦赛", "苏格兰公开赛"):
        assert _matching_haystacks(index_html, query), query
    # Punctuation-free CJK is the mobile-friendly alias.
    assert _matching_haystacks(index_html, "罗尼奥沙利文")

    rankings_html = (site.dist / "rankings.html").read_text(encoding="utf-8")
    for query in ("小特", "丁俊晖", "塞尔比", "中国"):
        assert _matching_haystacks(rankings_html, query), query


def test_detail_pages_keep_english_titles_with_chinese_subtitles(site):
    player_html = (site.dist / "players" / "ding-junhui.html").read_text(
        encoding="utf-8"
    )
    assert "<title>Ding Junhui ·" in player_html
    assert "<title>丁俊晖" not in player_html
    assert '<h1>Ding Junhui <span class="zh">丁俊晖</span>' in player_html
    assert "中文名：丁俊晖。" in player_html
    person = _json_ld(player_html)
    assert person["name"] == "Ding Junhui"
    assert person["alternateName"] == "丁俊晖"

    event_html = (site.dist / "events" / "2026-uk-championship.html").read_text(
        encoding="utf-8"
    )
    assert "<title>UK Championship ·" in event_html
    assert "<title>英锦赛" not in event_html
    assert '<h1>UK Championship <span class="zh">英锦赛</span>' in event_html
    assert "中文名：英锦赛。" in event_html
    event = _json_ld(event_html)
    assert event["name"] == "UK Championship"
    assert event["alternateName"] == "英锦赛"


def test_fold_ui_keeps_the_twelve_plus_twelve_behaviour(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert 'class="card-grid player-grid is-collapsed"' in html
    assert 'class="card-grid event-grid is-collapsed"' in html
    assert "card-extra" in html
    # Typing always expands the grid, clearing the filter collapses it again.
    assert "grid.classList.remove('is-collapsed')" in html
    assert "grid.classList.add('is-collapsed')" in html
    assert "tokens.every((token) => haystack.includes(token))" in html
    # NFKC (full-width) runs before NFD (accents) in the shared fold.
    assert "normalize('NFKC').normalize('NFD')" in html


def test_no_result_prompts_suggest_chinese_names(site):
    index_html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert "没有匹配的球员，试试中文名、英文名或常用绰号。" in index_html
    assert "没有匹配的赛事，试试中文名、英文名或常用简称" in index_html
    rankings_html = (site.dist / "rankings.html").read_text(encoding="utf-8")
    assert "没有匹配该搜索的球员或国家/地区，试试中文名、英文名或绰号。" in rankings_html


def test_production_build_keeps_counts_and_injects_chinese_names(tmp_path):
    data = _production_data()
    assert len(data["players"]) == 246
    assert len(data["matches"]) == 1675

    db_path = tmp_path / "prod.db"
    conn = db.init_db(db_path)
    snapshot.ingest_snapshot(conn, data, source="fixture", target=str(PRODUCTION))
    conn.close()
    out = tmp_path / "dist"
    result = build.build_site(db_path, out, base_url=BASE_URL)

    assert result.players == 246
    assert result.events == 83
    assert result.matches == 1675
    assert result.ics_files == 328

    index_html = (out / "index.html").read_text(encoding="utf-8")
    for text in (
        "赵心童",
        "吴宜泽",
        "罗尼·奥沙利文",
        "罗尼奥沙利文",
        "小特",
        "英锦赛",
        "武汉公开赛",
        "国锦赛",
        "单局限时赛",
    ):
        assert text in index_html, text
    for slug, expected in {
        "zhao-xintong": "赵心童",
        "ronnie-o-sullivan": "罗尼·奥沙利文",
        "ding-junhui": "丁俊晖",
    }.items():
        html = (out / "players" / f"{slug}.html").read_text(encoding="utf-8")
        assert expected in html
        assert _json_ld(html)["alternateName"] == expected
