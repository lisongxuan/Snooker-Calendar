"""Tests for the production ICS -> snapshot importer (offline fixtures)."""
from __future__ import annotations

import json
from pathlib import Path

from icalendar import Calendar

from almanac import import_prod


FIX = Path(__file__).parent / "fixtures" / "prod"


def _players() -> list[dict]:
    return json.loads((FIX / "players.json").read_text(encoding="utf-8"))


def test_parse_ics_extracts_real_fields() -> None:
    blob = (FIX / "5.ics").read_bytes()
    rows = import_prod.parse_ics(blob, 5)
    assert rows
    first = rows[0]
    assert first["uid"].startswith("snooker-e")
    assert first["event_name"] == "Shanghai Masters"
    assert first["round"] == 7
    assert first["round_name"] == "Round 1"
    assert first["score1"] == 6 and first["score2"] == 1
    assert first["distance"] == 6
    assert first["status"] == 3
    assert first["scheduled_at"].endswith("Z")
    assert first["player1_id"] == 5


def test_build_snapshot_dedupes_and_maps_players() -> None:
    rows = []
    for player_id in (5, 1):
        rows.extend(import_prod.parse_ics((FIX / f"{player_id}.ics").read_bytes(), player_id))
    doc, stats = import_prod.build_snapshot(_players(), rows, season=2026)
    assert stats["matches"] > 0
    assert stats["unique_uids"] == len({row["uid"] for row in rows})
    assert len(doc["players"]) >= len(_players())
    assert all(player["ranking"]["position"] > 0 for player in doc["players"] if "ranking" in player)
    # Unknown qualifier players are materialised rather than dropping matches;
    # a row with an empty name may still be dropped defensively.
    assert stats["dropped_unknown_players"] <= 1


def test_import_production_fixture_builds_site(tmp_path: Path) -> None:
    ics_dir = tmp_path / "ics"
    ics_dir.mkdir()
    for name in ("5.ics", "1.ics"):
        (ics_dir / name).write_bytes((FIX / name).read_bytes())
    out = tmp_path / "snapshot.json"
    db_path = tmp_path / "site.db"
    site = tmp_path / "dist"
    stats = import_prod.import_production(
        base_url="https://example.invalid",
        ics_dir=ics_dir,
        out=out,
        db_path=db_path,
        site_out=site,
        site_base="https://snooker.example.test",
        season=2026,
        players_json=FIX / "players.json",
        retry_missing=False,
    )
    assert stats["players"] >= 5
    assert stats["matches"] > 0
    assert (site / "index.html").is_file()
    assert list((site / "players").glob("*.html"))
    assert list((site / "events").glob("*.html"))
    assert list((site / "ics").glob("*.ics"))
    snapshot = json.loads(out.read_text(encoding="utf-8"))
    assert snapshot["source"].startswith("production")


def test_placeholder_players_are_not_published() -> None:
    rows = import_prod.parse_ics((FIX / "5.ics").read_bytes(), 5)
    rows = rows[:1]
    rows[0]["player2_name"] = "TBD"
    doc, _ = import_prod.build_snapshot(_players(), rows, season=2026)
    assert all("tbd" not in player["display_name"].lower() for player in doc["players"])


def test_round_distance_and_best_of_metadata() -> None:
    rows = import_prod.parse_ics((FIX / "5.ics").read_bytes(), 5)
    doc, _ = import_prod.build_snapshot(_players(), rows, season=2026)
    assert doc["events"]
    distances = {info["distance"] for event in doc["events"] for info in event["rounds"]}
    assert 6 in distances
    assert all(info["num_matches"] >= 1 for event in doc["events"] for info in event["rounds"])



def test_import_production_is_idempotent(tmp_path: Path) -> None:
    import sqlite3

    ics_dir = tmp_path / "ics"
    ics_dir.mkdir()
    for name in ("5.ics", "1.ics"):
        (ics_dir / name).write_bytes((FIX / name).read_bytes())
    out = tmp_path / "snapshot.json"
    db_path = tmp_path / "site.db"
    site = tmp_path / "dist"
    kwargs = dict(
        base_url="https://example.invalid",
        ics_dir=ics_dir,
        out=out,
        db_path=db_path,
        site_out=site,
        site_base="https://snooker.example.test",
        season=2026,
        players_json=FIX / "players.json",
        retry_missing=False,
    )
    import_prod.import_production(**kwargs)
    with sqlite3.connect(db_path) as conn:
        first = tuple(
            conn.execute(f"select count(*) from {table}").fetchone()[0]
            for table in ("players", "events", "matches")
        )
    import_prod.import_production(**kwargs)
    with sqlite3.connect(db_path) as conn:
        second = tuple(
            conn.execute(f"select count(*) from {table}").fetchone()[0]
            for table in ("players", "events", "matches")
        )
    assert first == second
    assert first[2] > 0



def test_duplicate_player_names_are_merged() -> None:
    players = [
        {"player_id": 1, "firstname": "Mark", "lastname": "Allen", "position": 1},
        {"player_id": 2, "firstname": "Judd", "lastname": "Trump", "position": 2},
    ]
    match = {
        "uid": "snooker-e1-r1-p99-p2@test",
        "event_id": 1,
        "round": 1,
        "round_name": "Round 1",
        "distance": 6,
        "player1_id": 99,
        "player2_id": 2,
        "player1_name": "Mark Allen",
        "player2_name": "Judd Trump",
        "score1": 4,
        "score2": 2,
        "winner_id": 99,
        "status": 3,
        "scheduled_at": "2026-12-01T10:00:00Z",
        "started_at": "2026-12-01T10:00:00Z",
        "ended_at": "2026-12-01T11:00:00Z",
        "event_name": "Test Event",
        "season": "2026",
        "venue": "Test",
        "city": "Test",
        "country": "England",
        "location": "Test, England",
        "details_url": "",
        "live_url": "",
    }
    doc, _ = import_prod.build_snapshot(players, [match], season=2026)
    assert len(doc["players"]) == 2
    assert len(doc["matches"]) == 1
    assert doc["matches"][0]["player1_id"] == 1
    assert doc["matches"][0]["winner_id"] == 1


def test_partial_score_without_winner_is_not_finished() -> None:
    blob = (
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//EN\r\nBEGIN:VEVENT\r\n"
        b"UID:snooker-e1-r1-p1-p2@test\r\nDTSTART:20261203T130000Z\r\nDTEND:20261204T150000Z\r\n"
        b"SUMMARY:A vs B | 0 - 1 | Test Event | Round 1\r\n"
        b"DESCRIPTION:Player 1: A\\nPlayer 2: B\\nEvent: Test Event\\nRound:"
        b" Round 1\\n\r\n Match Distance: 6 frames\\nStatus: Match Unfinished\r\n"
        b"END:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    rows = import_prod.parse_ics(blob, 1)
    assert len(rows) == 1
    assert rows[0]["score1"] == 0 and rows[0]["score2"] == 1
    assert rows[0]["winner_id"] == 0
    assert rows[0]["status"] != 3


def test_cross_round_pair_conflict_keeps_later_result() -> None:
    players = [
        {"player_id": 1, "firstname": "A", "lastname": "One", "position": 1},
        {"player_id": 2, "firstname": "B", "lastname": "Two", "position": 2},
    ]
    def match(round_no: int, score: tuple[int, int], day: str) -> dict:
        return {
            "uid": f"u-r{round_no}", "event_id": 1, "round": round_no,
            "round_name": f"Round {round_no}", "distance": 4,
            "player1_id": 1, "player2_id": 2, "player1_name": "A One", "player2_name": "B Two",
            "score1": score[0], "score2": score[1], "winner_id": 1 if score[0] > score[1] else 2,
            "status": 3, "scheduled_at": day, "started_at": day, "ended_at": day,
            "event_name": "Conflict Cup", "season": "2026", "venue": "V",
            "city": "C", "country": "England", "location": "C, England",
            "details_url": f"https://example.test/{round_no}", "live_url": "",
        }
    doc, stats = import_prod.build_snapshot(
        players,
        [match(1, (3, 4), "2026-12-01T10:00:00Z"), match(2, (4, 2), "2026-12-02T10:00:00Z")],
        season=2026,
    )
    assert len(doc["matches"]) == 1
    assert doc["matches"][0]["round"] == 2
    assert stats["quarantined_matches"] == 1
    assert doc["events"][0]["data_conflict"] is True


def test_unknown_player_gets_other_uid_id_not_opponent() -> None:
    players = [
        {"player_id": 5, "firstname": "Ronnie", "lastname": "O'Sullivan", "position": 1},
        {"player_id": 109, "firstname": "Sam", "lastname": "Craigie", "position": 2},
    ]
    # UID is sorted p5-p109, but DESCRIPTION has the unknown first.
    match = {
        "uid": "u", "event_id": 1, "round": 1, "round_name": "Round 1", "distance": 3,
        "player1_id": 5, "player2_id": 109,
        "player1_name": "Ken Doherty", "player2_name": "Ronnie O'Sullivan",
        "score1": 0, "score2": 4, "winner_id": 109, "winner_name": "Ronnie O'Sullivan",
        "status": 3, "scheduled_at": "2026-12-01T10:00:00Z",
        "started_at": "2026-12-01T10:00:00Z", "ended_at": "2026-12-01T11:00:00Z",
        "event_name": "Test", "season": "2026", "venue": "V", "city": "C",
        "country": "England", "location": "C, England", "details_url": "", "live_url": "",
    }
    doc, _ = import_prod.build_snapshot(players, [match], season=2026)
    assert len(doc["matches"]) == 1
    row = doc["matches"][0]
    assert row["player1_id"] != row["player2_id"]
    assert row["player1_id"] == 109
    assert row["winner_id"] == 5


def test_walkover_comma_name_sets_flags_and_winner() -> None:
    players = [
        {"player_id": 1, "firstname": "John", "lastname": "Higgins", "position": 1},
        {"player_id": 2, "firstname": "Hongyu", "lastname": "Liu", "position": 2},
    ]
    rows = import_prod.parse_ics(
        b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:snooker-e1-r1-p1-p2@x\r\nDTSTART:20261201T100000Z\r\nDTEND:20261201T120000Z\r\nSUMMARY:John Higgins vs Liu, Hongyu | 0 - 0 | Test | Round 1\r\nDESCRIPTION:Player 1: John Higgins\\nPlayer 2: Liu, Hongyu\\nEvent: Test\\nRound: Round 1\\nStatus: Winner: Liu, Hongyu, Walkover: Liu, Hongyu\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
        1,
    )
    assert rows[0]["winner_name"] == "Liu, Hongyu"
    assert rows[0]["walkover_name"] == "Liu, Hongyu"
    doc, _ = import_prod.build_snapshot(players, rows, season=2026)
    match = doc["matches"][0]
    assert match["winner_id"] == 2
    assert match["walkover2"] is True
    assert match["walkover1"] is False
