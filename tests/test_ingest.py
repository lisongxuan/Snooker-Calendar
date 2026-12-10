from __future__ import annotations

import copy

import pytest

from almanac import db, ics, snapshot


def _rows(conn) -> dict[tuple[int, int, int], dict]:
    return {
        (row["event_id"], row["round"], row["match_no"]): dict(row)
        for row in conn.execute("SELECT * FROM matches")
    }


def test_schema_version_and_initial_counts(ingested):
    conn = ingested.conn
    assert db.schema_version(conn) == 1
    counts = db.table_counts(conn)
    assert counts["players"] == 6
    assert counts["events"] == 2
    assert counts["rounds"] == 4
    assert counts["matches"] == 8
    assert counts["rankings_history"] == 6
    assert counts["sync_runs"] == 1
    meta = db.get_meta_map(conn)
    assert meta["season"] == "2026"
    assert meta["season_label"] == "2026/27"
    assert meta["source"] == "fixture"
    assert meta["last_ingest_at"].endswith("Z")


def test_ingest_is_idempotent(ingested):
    before = _rows(ingested.conn)
    stats = snapshot.ingest_snapshot(
        ingested.conn, ingested.data, source="fixture", target="fixture"
    )
    after = _rows(ingested.conn)
    assert stats.matches_inserted == 0
    assert stats.matches_updated == 0
    assert stats.matches_unchanged == 8
    assert stats.sequences_bumped == 0
    assert {key: row["sequence"] for key, row in before.items()} == {
        key: row["sequence"] for key, row in after.items()
    }
    assert {key: row["content_hash"] for key, row in before.items()} == {
        key: row["content_hash"] for key, row in after.items()
    }
    assert {key: row["uid"] for key, row in before.items()} == {
        key: row["uid"] for key, row in after.items()
    }


def test_score_change_bumps_only_that_match(ingested):
    before = _rows(ingested.conn)
    target = (2797, 9, 1)
    data = copy.deepcopy(ingested.data)
    for match in data["matches"]:
        if (match["event_id"], match["round"], match["match_no"]) == target:
            match["score2"] = 4
    stats = snapshot.ingest_snapshot(ingested.conn, data, source="fixture")
    after = _rows(ingested.conn)

    assert stats.matches_updated == 1
    assert stats.sequences_bumped == 1
    assert after[target]["sequence"] == 1
    assert all(
        row["sequence"] == 0
        for key, row in after.items()
        if key != target
    )
    assert after[target]["content_hash"] != before[target]["content_hash"]
    assert after[target]["uid"] == before[target]["uid"]


def test_ranking_change_does_not_bump_any_match(ingested):
    before = _rows(ingested.conn)
    data = copy.deepcopy(ingested.data)
    for player in data["players"]:
        player["ranking"]["position"] = player["ranking"]["position"] + 1
        player["ranking"]["points"] = player["ranking"]["points"] + 1000
    stats = snapshot.ingest_snapshot(ingested.conn, data, source="fixture")
    after = _rows(ingested.conn)

    assert stats.matches_updated == 0
    assert stats.sequences_bumped == 0
    assert {key: row["content_hash"] for key, row in before.items()} == {
        key: row["content_hash"] for key, row in after.items()
    }
    assert all(row["sequence"] == 0 for row in after.values())
    # The ranking itself did update.
    ding = ingested.conn.execute(
        "SELECT position FROM rankings_history WHERE player_id = 605"
    ).fetchone()
    assert ding["position"] == 9


def test_uids_include_match_number_and_are_unique(ingested):
    rows = _rows(ingested.conn)
    uids = [row["uid"] for row in rows.values()]
    assert len(uids) == len(set(uids)) == 8
    for (event_id, round_no, match_no), row in rows.items():
        assert row["uid"] == ics.make_uid(
            ingested.conn.execute(
                "SELECT slug FROM events WHERE id = ?", (event_id,)
            ).fetchone()["slug"],
            round_no,
            match_no,
        )
        assert f"-m{match_no}@" in row["uid"]
        assert f"-r{round_no}-" in row["uid"]


def test_uid_stable_when_players_swap(ingested):
    before = _rows(ingested.conn)
    target = (2797, 9, 1)
    data = copy.deepcopy(ingested.data)
    for match in data["matches"]:
        if (match["event_id"], match["round"], match["match_no"]) == target:
            match["player1_id"], match["player2_id"] = (
                match["player2_id"],
                match["player1_id"],
            )
    snapshot.ingest_snapshot(ingested.conn, data, source="fixture")
    after = _rows(ingested.conn)
    assert after[target]["uid"] == before[target]["uid"]
    # Summary order changed, so this is a real content change.
    assert after[target]["sequence"] == 1


def test_missing_match_is_tombstoned_then_restored(ingested):
    data = copy.deepcopy(ingested.data)
    target = (2801, 13, 2)
    data["matches"] = [
        match
        for match in data["matches"]
        if (match["event_id"], match["round"], match["match_no"]) != target
    ]
    stats = snapshot.ingest_snapshot(ingested.conn, data, source="fixture")
    assert stats.matches_deleted == 1
    row = _rows(ingested.conn)[target]
    assert row["is_deleted"] == 1
    assert len(db.load_contexts(ingested.conn)) == 7

    snapshot.ingest_snapshot(ingested.conn, ingested.data, source="fixture")
    row = _rows(ingested.conn)[target]
    assert row["is_deleted"] == 0
    assert len(db.load_contexts(ingested.conn)) == 8
    assert row["sequence"] == 0


def test_duplicate_stable_key_is_rejected(ingested):
    data = copy.deepcopy(ingested.data)
    data["matches"].append(copy.deepcopy(data["matches"][0]))
    with pytest.raises(snapshot.SnapshotError) as exc_info:
        snapshot.ingest_snapshot(ingested.conn, data, source="fixture")
    assert "duplicates stable key" in str(exc_info.value)
    assert len(_rows(ingested.conn)) == 8


def test_missing_start_time_is_rejected(ingested):
    data = copy.deepcopy(ingested.data)
    data["matches"][0]["scheduled_at"] = ""
    data["matches"][0]["started_at"] = ""
    with pytest.raises(snapshot.SnapshotError) as exc_info:
        snapshot.ingest_snapshot(ingested.conn, data, source="fixture")
    assert "needs started_at or scheduled_at" in str(exc_info.value)


def test_unknown_player_is_rejected(ingested):
    data = copy.deepcopy(ingested.data)
    data["matches"][0]["player1_id"] = 999999
    errors = snapshot.validate_snapshot(data)
    assert any("not declared in players" in error for error in errors)
