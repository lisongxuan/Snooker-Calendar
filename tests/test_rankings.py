from __future__ import annotations

import copy
import json
import re
from pathlib import Path

from almanac import build, db, snapshot


def _json_ld(html: str) -> dict:
    blocks = re.findall(
        r'<script type="application/ld\+json">(.*?)</script>', html, re.S
    )
    assert len(blocks) == 1
    return json.loads(blocks[0])


def _build_custom(tmp_path, data):
    db_path = tmp_path / "custom.db"
    conn = db.init_db(db_path)
    snapshot.ingest_snapshot(conn, data, source="fixture")
    conn.close()
    out = tmp_path / "custom-dist"
    build.build_site(db_path, out, base_url="http://127.0.0.1:8091")
    return out


def test_rankings_page_lists_players_in_position_order(site):
    html = (site.dist / "rankings.html").read_text(encoding="utf-8")
    assert "<title>World rankings · Snooker Calendar</title>" in html
    assert "World rankings" in html
    assert "2026/27" in html
    rows = re.findall(
        r'<span class="rank-badge[^"]*">([^<]+)</span></td>\s*'
        r'<td>\s*<a href="players/([^"]+)\.html">',
        html,
        re.S,
    )
    assert [(label, slug) for label, slug in rows] == [
        ("#1", "judd-trump"),
        ("#2", "kyren-wilson"),
        ("#3", "ronnie-osullivan"),
        ("#5", "mark-selby"),
        ("#8", "ding-junhui"),
        ("#9", "zhao-xintong"),
    ]
    assert "players/ding-junhui.html" in html
    payload = _json_ld(html)
    assert payload["@type"] == "ItemList"
    assert payload["numberOfItems"] == 6
    assert len(payload["itemListElement"]) == 6


def test_rankings_handles_tied_positions(tmp_path, snapshot_data):
    data = copy.deepcopy(snapshot_data)
    positions = [1, 2, 126, 126, 128, 129]
    for player, position in zip(data["players"], positions):
        player["ranking"]["position"] = position
        player["ranking"]["points"] = 1000 - position
    dist = _build_custom(tmp_path, data)
    html = (dist / "rankings.html").read_text(encoding="utf-8")
    rows = re.findall(
        r'<span class="rank-badge[^"]*">([^<]+)</span></td>\s*'
        r'<td>\s*<a href="players/([^"]+)\.html">',
        html,
        re.S,
    )
    assert [(label, slug) for label, slug in rows] == [
        ("#1", "judd-trump"),
        ("#2", "kyren-wilson"),
        ("T126", "mark-selby"),
        ("T126", "ronnie-osullivan"),
        ("#128", "ding-junhui"),
        ("#129", "zhao-xintong"),
    ]
    assert html.count(">T126<") == 2
    assert "T128" not in html
    assert "T129" not in html


def test_rankings_page_has_clear_empty_state(tmp_path, snapshot_data):
    data = copy.deepcopy(snapshot_data)
    for player in data["players"]:
        player.pop("ranking", None)
    dist = _build_custom(tmp_path, data)
    html = (dist / "rankings.html").read_text(encoding="utf-8")
    assert "No ranking data in this snapshot yet." in html
    assert "当前快照还没有排名数据" in html
    assert "rankings-table" not in html
    payload = _json_ld(html)
    assert payload["@type"] == "ItemList"
    assert payload["numberOfItems"] == 0
    assert payload["itemListElement"] == []


def test_index_links_ranked_hero_and_nav_to_rankings(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")
    assert 'href="rankings.html"><span class="lang-en">Rankings</span>' in html
    assert 'href="rankings.html"><span class="lang-en">Ranked</span>' in html


def test_production_snapshot_rankings_are_complete(tmp_path):
    """The real snapshot publishes exactly 128 ranked players, T126 included."""
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "production_snapshot.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
    dist = _build_custom(tmp_path, data)
    html = (dist / "rankings.html").read_text(encoding="utf-8")
    labels = re.findall(
        r'<span class="rank-badge[^"]*">([^<]+)</span></td>\s*'
        r'<td>\s*<a href="players/',
        html,
        re.S,
    )
    assert len(labels) == 128
    assert labels.count("T126") == 2
    assert "#128" in labels
    assert "#127" not in labels
    assert "T128" not in labels
