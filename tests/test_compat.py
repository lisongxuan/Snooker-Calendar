"""Tests for the legacy UID contract and the read-only compatibility audit."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from icalendar import Calendar, Event

from almanac import compat


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _snapshot() -> dict:
    return {
        "schema_version": 1,
        "source": "unit-test",
        "season": 2026,
        "season_label": "2026/27",
        "as_of": "2026-01-01",
        "generated_at": "2026-01-01T00:00:00Z",
        "players": [
            {"id": 1, "display_name": "Alpha", "ranking": {"position": 1}},
            {"id": 2, "display_name": "Beta", "ranking": {"position": 2}},
            {"id": 3, "display_name": "Gamma", "ranking": {"position": 3}},
            {"id": 90, "display_name": "Phantom"},
        ],
        "events": [
            {
                "id": 100,
                "name": "Test Event",
                "rounds": [{"round": 1, "name": "Round 1"}],
            }
        ],
        "matches": [
            {
                "event_id": 100,
                "round": 1,
                "match_no": 1,
                "player1_id": 1,
                "player2_id": 2,
                "score1": 1,
                "score2": 0,
                "status": 3,
                "scheduled_at": "2026-01-01T10:00:00Z",
            },
            {
                "event_id": 100,
                "round": 1,
                "match_no": 2,
                "player1_id": 1,
                "player2_id": 3,
                "score1": 2,
                "score2": 0,
                "status": 3,
                "scheduled_at": "2026-01-01T12:00:00Z",
            },
        ],
    }


def _feed(entries: list[dict]) -> bytes:
    """Build a legacy-shaped ICS without depending on the production API."""
    calendar = Calendar()
    calendar.add("prodid", "-//compat-test//EN")
    calendar.add("version", "2.0")
    for entry in entries:
        event = Event()
        event.add("uid", entry["uid"])
        event.add("dtstart", datetime.fromisoformat(entry["start"].replace("Z", "+00:00")))
        event.add("dtend", datetime.fromisoformat(entry["end"].replace("Z", "+00:00")))
        event.add("summary", entry["summary"])
        event.add("description", entry.get("description", ""))
        event.add("status", "CONFIRMED")
        calendar.add_component(event)
    return calendar.to_ical()


def _entry(
    uid: str,
    *,
    start: str = "2026-01-01T10:00:00Z",
    end: str = "2026-01-01T11:00:00Z",
    summary: str = "Alpha vs Beta | 1 - 0 | Test Event | Round 1",
    description: str = (
        "Player 1: Alpha\nPlayer 2: Beta\nEvent: Test Event\nRound: Round 1\n"
        "Data source: snooker.org"
    ),
) -> dict:
    return {
        "uid": uid,
        "start": start,
        "end": end,
        "summary": summary,
        "description": description,
    }


# ---------------------------------------------------------------------------
# Legacy UID rules (fixed cases copied from the old contract)
# ---------------------------------------------------------------------------
def test_legacy_uid_sorted_player_pair():
    assert compat.legacy_uid(2764, 8, 1, 1044) == (
        "snooker-e2764-r8-p1-p1044@snooker-calendar"
    )
    assert compat.legacy_uid(2764, 8, 1044, 1) == (
        "snooker-e2764-r8-p1-p1044@snooker-calendar"
    )


def test_legacy_uid_accepts_strings_and_ignores_number_when_pair_is_complete():
    assert compat.legacy_uid("2764", "8", "1", "1044", number="9", match_id=7) == (
        "snooker-e2764-r8-p1-p1044@snooker-calendar"
    )


def test_legacy_uid_number_fallback_when_a_player_is_missing():
    assert compat.legacy_uid(501, 2, 0, 7, number=7) == (
        "snooker-e501-r2-n7@snooker-calendar"
    )
    # The old code used Match.Number / MatchNo / MatchNumber / MatchID in that
    # order; this function exposes the already-selected Number directly.
    assert compat.legacy_uid(501, None, 0, 7, number=7) == (
        "snooker-e501-r0-n7@snooker-calendar"
    )


def test_legacy_uid_match_id_fallback_and_unknown():
    assert compat.legacy_uid(None, None, 0, 0, match_id=9001) == (
        "snooker-m9001@snooker-calendar"
    )
    assert compat.legacy_uid(None, None, 0, 0) == (
        "snooker-munknown@snooker-calendar"
    )
    # A numeric zero is a real value in the old code; only None is unknown.
    assert compat.legacy_uid(None, None, 0, 0, match_id=0) == (
        "snooker-m0@snooker-calendar"
    )


def test_legacy_uid_number_is_ignored_without_event_id():
    # Legacy priority: n{Number} needs an EventID; otherwise it falls to m{ID}.
    assert compat.legacy_uid(None, 2, 0, 7, number=7, match_id=12) == (
        "snooker-m12@snooker-calendar"
    )


def test_legacy_uid_hash_at_190_boundary():
    # "snooker-e" + 155 digits + "-r1-p1-p2" + "@snooker-calendar" == 190.
    event_id = int("9" * 155)
    key = f"e{'9' * 155}-r1-p1-p2"
    uid = compat.legacy_uid(event_id, 1, 1, 2)
    assert len(uid) == compat.LEGACY_UID_MAX_LEN == 190
    assert uid == f"snooker-{key}@snooker-calendar"
    assert not uid.startswith("snooker-h")


def test_legacy_uid_hash_over_190_deterministic():
    event_id = int("9" * 156)
    key = f"e{'9' * 156}-r1-p1-p2"
    expected = (
        "snooker-h"
        + hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        + "@snooker-calendar"
    )
    uid = compat.legacy_uid(event_id, 1, 1, 2)
    assert uid == expected
    assert len(uid) == 58
    assert compat.legacy_uid(event_id, 1, 2, 1) == expected


def test_parse_legacy_uid_kinds():
    pair = compat.parse_legacy_uid("snooker-e2764-r8-p1044-p1@snooker-calendar")
    assert pair and pair["kind"] == "pair"
    assert pair["player_ids"] == [1, 1044]
    number = compat.parse_legacy_uid("snooker-e501-r2-n7@snooker-calendar")
    assert number and number["kind"] == "number" and number["number"] == 7
    match = compat.parse_legacy_uid("snooker-munknown@snooker-calendar")
    assert match and match["kind"] == "match" and match["match_id"] == "unknown"
    assert compat.parse_legacy_uid("snooker-zhang-r1-m2@snooker-calendar") is None


# ---------------------------------------------------------------------------
# Per-feed audit
# ---------------------------------------------------------------------------
def test_audit_reports_old_new_intersection_missing_extra():
    old = _feed(
        [
            _entry(compat.legacy_uid(100, 1, 1, 2)),
            _entry(
                compat.legacy_uid(100, 1, 1, 99),
                start="2026-01-01T11:00:00Z",
                end="2026-01-01T12:00:00Z",
                summary="Alpha vs Ghost | 0 - 0 | Test Event | Round 1",
                description="Player 1: Alpha\nPlayer 2: Ghost\nEvent: Test Event\nRound: Round 1",
            ),
        ]
    )
    result = compat.audit_player_feed(_snapshot(), old, 1)
    assert result["old"] == 2
    assert result["new"] == 2
    assert result["intersection"] == 1
    assert result["missing"] == 1
    assert result["extra"] == 1
    assert result["old_uids"] == sorted(result["old_uids"])
    assert result["intersection_uids"] == [compat.legacy_uid(100, 1, 1, 2)]
    assert result["duplicate_old_uids"] == []
    assert result["duplicate_new_uids"] == []

    missing = result["missing_events"][0]
    assert missing["uid"] == compat.legacy_uid(100, 1, 1, 99)
    assert missing["reason"] == "snapshot_missing"
    assert missing["start"] == "2026-01-01T11:00:00Z"
    assert "Ghost" in missing["summary"]

    extra = result["extra_events"][0]
    assert extra["uid"] == compat.legacy_uid(100, 1, 1, 3)
    assert extra["reason"] == "snapshot_only"
    assert extra["old_candidate"] is None


def test_audit_tbd_fallback_and_missing_event():
    old = _feed(
        [
            _entry(
                compat.legacy_uid(100, 1, 1, 0, number=7),
                start="2026-01-01T13:00:00Z",
                end="2026-01-01T14:00:00Z",
                summary="Alpha vs TBD   | 0 - 0 | Test Event | Round 1",
                description="Player 1: Alpha\nPlayer 2: TBD\nEvent: Test Event\nRound: Round 1",
            ),
            _entry(
                compat.legacy_uid(999, 1, 1, 0, number=8),
                start="2026-01-01T14:00:00Z",
                end="2026-01-01T15:00:00Z",
                summary="Alpha vs TBD   | 0 - 0 | Absent Event | Round 1",
                description="Player 1: Alpha\nPlayer 2: TBD\nEvent: Absent Event\nRound: Round 1",
            ),
        ]
    )
    result = compat.audit_player_feed(_snapshot(), old, 1)
    # The p1-p2 match is still in the snapshot, so both n-form placeholders are
    # old-only.  One event exists, the other does not.
    assert result["intersection"] == 0
    assert result["missing"] == 2
    reasons = {event["uid"]: event["reason"] for event in result["missing_events"]}
    assert reasons[compat.legacy_uid(100, 1, 1, 0, number=7)] == "tbd_placeholder"
    assert reasons[compat.legacy_uid(999, 1, 1, 0, number=8)] == "event_missing"
    assert all(event["tbd"] for event in result["missing_events"])


def test_audit_flags_in_feed_duplicate_and_non_legacy_uid():
    old = _feed(
        [
            _entry("snooker-odd-uid@example.test"),
            _entry(compat.legacy_uid(100, 1, 1, 2)),
            _entry(compat.legacy_uid(100, 1, 1, 2)),
        ]
    )
    result = compat.audit_player_feed(_snapshot(), old, 1)
    assert result["duplicate_old_uids"] == [compat.legacy_uid(100, 1, 1, 2)]
    assert result["unparsed_old_uids"] == ["snooker-odd-uid@example.test"]
    assert result["missing"] == 1
    assert result["missing_events"][0]["reason"] == "unparsed_uid"


# ---------------------------------------------------------------------------
# Aggregation / alias evidence
# ---------------------------------------------------------------------------
def test_build_report_labels_alias_substitution_and_remap():
    old = _feed(
        [
            _entry(
                compat.legacy_uid(100, 1, 1, 90),
                start="2026-01-01T12:00:00Z",
                end="2026-01-01T13:00:00Z",
                summary="Alpha vs Phantom | 2 - 0 | Test Event | Round 1",
                description="Player 1: Alpha\nPlayer 2: Phantom\nEvent: Test Event\nRound: Round 1",
            )
        ]
    )
    snapshot = _snapshot()
    snapshot["matches"] = [snapshot["matches"][1]]  # only 1-vs-3
    report = compat.build_report(
        snapshot,
        {1: old},
        requested_players=[1],
        base_url="https://example.invalid",
        generated_at="2026-01-01T00:00:00Z",
    )
    assert report["totals"]["old"] == 1
    assert report["totals"]["new"] == 1
    assert report["totals"]["intersection"] == 0
    assert report["totals"]["missing"] == 1
    assert report["totals"]["extra"] == 1
    assert report["classification"]["missing"] == {"snapshot_id_remap": 1}
    assert report["classification"]["extra"] == {"alias_substitution": 1}
    assert report["classification"]["alias_map"] == {"90": 3}


def test_build_report_marks_uid_present_in_another_feed_as_old_feed_gap():
    # Snapshot contains 1-vs-2; feed 1 lacks it, feed 2 has it.  The extra in
    # feed 1 is not a snapshot invention: another old feed already publishes it.
    feed_one = _feed([_entry(compat.legacy_uid(100, 1, 1, 3))])
    feed_two = _feed([_entry(compat.legacy_uid(100, 1, 1, 2))])
    report = compat.build_report(
        _snapshot(),
        {1: feed_one, 2: feed_two},
        requested_players=[1, 2],
        generated_at="2026-01-01T00:00:00Z",
    )
    extra = [event for player in report["players"] for event in player["extra_events"]]
    by_uid = {event["uid"]: event for event in extra}
    assert by_uid[compat.legacy_uid(100, 1, 1, 2)]["reason"] == "old_feed_incomplete"
    assert by_uid[compat.legacy_uid(100, 1, 1, 2)]["old_feed_players"] == [2]


# ---------------------------------------------------------------------------
# CLI (offline cache; conftest blocks network)
# ---------------------------------------------------------------------------
def test_cli_uses_cached_feed_and_writes_json(tmp_path: Path):
    snapshot_path = tmp_path / "snapshot.json"
    snapshot_path.write_text(json.dumps(_snapshot()), encoding="utf-8")
    cache = tmp_path / "ics"
    cache.mkdir()
    (cache / "1.ics").write_bytes(_feed([_entry(compat.legacy_uid(100, 1, 1, 2))]))
    out = tmp_path / "report.json"
    code = compat.main(
        [
            "--snapshot",
            str(snapshot_path),
            "--players",
            "1",
            "--ics-dir",
            str(cache),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["coverage"]["feeds_ok"] == 1
    assert report["players"][0]["player_id"] == 1
    assert report["players"][0]["intersection"] == 1


def test_cli_rejects_invalid_player_selection():
    with pytest.raises(compat.CompatError):
        compat._parse_player_selection("1,two,3")
