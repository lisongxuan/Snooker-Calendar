"""Tests for the Phase 2 legacy-UID shadow generator."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from icalendar import Calendar, Event

from almanac import legacy_ics


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _snapshot(*, extra_match: bool = False) -> dict:
    matches = [
        {
            "event_id": 100,
            "round": 1,
            "match_no": 1,
            "player1_id": 1,
            "player2_id": 2,
            "score1": 2,
            "score2": 1,
            "winner_id": 1,
            "status": 3,
            "table_no": 0,
            "estimated": False,
            "scheduled_at": "2026-01-01T10:00:00Z",
            "started_at": "2026-01-01T10:00:00Z",
            "ended_at": "2026-01-01T12:00:00Z",
            "note": "Round 1",
            "extended_note": "",
            "details_url": "",
            "live_url": "",
        }
    ]
    if extra_match:
        matches.append(
            {
                "event_id": 100,
                "round": 1,
                "match_no": 2,
                "player1_id": 1,
                "player2_id": 3,
                "score1": 0,
                "score2": 0,
                "winner_id": 0,
                "status": 0,
                "table_no": 0,
                "estimated": False,
                "scheduled_at": "2026-01-01T13:00:00Z",
                "started_at": "",
                "ended_at": "",
                "note": "Round 1",
                "extended_note": "",
                "details_url": "",
                "live_url": "",
            }
        )
    return {
        "schema_version": 1,
        "source": "unit-test",
        "season": 2026,
        "season_label": "2026/27",
        "as_of": "2026-01-01",
        "players": [
            {"id": 1, "display_name": "Alpha", "nationality": "England", "born": "1990-01-01", "ranking": {"position": 1}},
            {"id": 2, "display_name": "Beta", "nationality": "Wales", "born": "1991-01-01", "ranking": {"position": 2}},
            {"id": 3, "display_name": "Gamma", "nationality": "Scotland", "born": "1992-01-01", "ranking": {"position": 3}},
        ],
        "events": [
            {
                "id": 100,
                "name": "Test Event",
                "season": 2026,
                "venue": "Test Hall",
                "city": "Leeds",
                "country": "England",
                "rounds": [{"round": 1, "name": "Round 1", "distance": 6}],
            }
        ],
        "matches": matches,
    }


def _old_component(
    uid: str,
    *,
    start: str,
    summary: str,
    description: str,
    sequence: int,
    end: str | None = None,
) -> Event:
    event = Event()
    event.add("uid", uid)
    event.add("sequence", sequence)
    event.add("dtstamp", datetime(2026, 1, 1, tzinfo=timezone.utc))
    event.add("dtstart", datetime.fromisoformat(start.replace("Z", "+00:00")))
    if end:
        event.add("dtend", datetime.fromisoformat(end.replace("Z", "+00:00")))
    event.add("summary", summary)
    event.add("description", description)
    event.add("status", "CONFIRMED")
    return event


def _old_feed(*components: Event) -> bytes:
    calendar = Calendar()
    calendar.add("prodid", "-//old-test//EN")
    calendar.add("version", "2.0")
    for component in components:
        calendar.add_component(component)
    return calendar.to_ical()


def _events(blob: bytes) -> dict[str, Event]:
    calendar = Calendar.from_ical(blob)
    return {str(item.get("UID")): item for item in calendar.walk("VEVENT")}


# ---------------------------------------------------------------------------
# UID + TBD + sequence
# ---------------------------------------------------------------------------
def test_unchanged_event_reuses_old_content_exactly_and_keeps_sequence():
    old_uid = "snooker-e100-r1-p1-p2@snooker-calendar"
    old = _old_component(
        old_uid,
        start="2026-01-01T10:00:00Z",
        end="2026-01-01T12:00:00Z",
        summary="Alpha vs Beta | 2 - 1 | Test Event | Round 1",
        description=(
            "Player 1: Alpha\nPlayer 2: Beta\nEvent: Test Event\n"
            "Round: Round 1\nStatus: Winner: Alpha\nData source: snooker.org"
        ),
        sequence=5,
    )
    old.add("location", "Table 1")
    old.add("url", "https://example.test/match")
    body, stats = legacy_ics.build_player_shadow(
        _snapshot(),
        _old_feed(old),
        1,
        now=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    events = _events(body)
    assert stats["old"] == 1
    assert stats["generated"] == 1
    assert stats["intersection"] == 1
    assert stats["unchanged"] == 1
    assert stats["changed"] == 0
    assert stats["missing"] == []
    assert stats["extra"] == []
    assert stats["tbd_synthesized"] == []
    assert stats["sequence_mismatches"] == []
    assert stats["sequence_bumped"] == []
    assert stats["changed_events"] == []
    assert stats["content_changed"] == []
    assert stats["unchanged_content_diffs"] == []
    assert str(events[old_uid].get("SEQUENCE")) == "5"
    assert str(events[old_uid].get("SUMMARY")) == str(old.get("SUMMARY"))
    assert str(events[old_uid].get("DESCRIPTION")) == str(old.get("DESCRIPTION"))
    assert str(events[old_uid].get("DTEND")) == str(old.get("DTEND"))
    assert str(events[old_uid].get("LOCATION")) == "Table 1"
    assert str(events[old_uid].get("URL")) == "https://example.test/match"


def test_score_change_rerenders_and_bumps_only_changed_event():
    uid = "snooker-e100-r1-p1-p2@snooker-calendar"
    old = _old_component(
        uid,
        start="2026-01-01T10:00:00Z",
        end="2026-01-01T12:00:00Z",
        summary="Alpha vs Beta | 2 - 0 | Test Event | Round 1",
        description=(
            "Player 1: Alpha\nPlayer 2: Beta\nEvent: Test Event\n"
            "Round: Round 1\nStatus: Winner: Alpha\nData source: snooker.org"
        ),
        sequence=4,
    )
    body, stats = legacy_ics.build_player_shadow(
        _snapshot(),
        _old_feed(old),
        1,
        now=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    events = _events(body)
    assert stats["unchanged"] == 0
    assert stats["changed"] == 1
    assert stats["changed_by_reason"] == {"score": 1}
    assert stats["sequence_bumped"] == [uid]
    assert stats["content_changed"] == [uid]
    assert stats["changed_events"][0]["reasons"] == ["score"]
    assert "2 - 1" in str(events[uid].get("SUMMARY"))
    assert str(events[uid].get("SEQUENCE")) == "5"
    assert stats["unchanged_content_diffs"] == []


def test_tbd_is_copied_with_old_uid_dtstart_summary_description():
    normal_uid = "snooker-e100-r1-p1-p2@snooker-calendar"
    tbd_uid = "snooker-e100-r1-p1-p376@snooker-calendar"
    old_normal = _old_component(
        normal_uid,
        start="2026-01-01T10:00:00Z",
        end="2026-01-01T12:00:00Z",
        summary="Alpha vs Beta | 2 - 1 | Test Event | Round 1",
        description="normal body",
        sequence=0,
    )
    old_tbd = _old_component(
        tbd_uid,
        start="2026-01-01T12:00:00Z",
        end="2026-01-01T13:00:00Z",
        summary="Alpha vs TBD   | 0 - 0 | Test Event | Round 1",
        description="Player 1: Alpha\nPlayer 2: TBD\nEvent: Test Event\nRound: Round 1",
        sequence=7,
    )
    body, stats = legacy_ics.build_player_shadow(
        _snapshot(),
        _old_feed(old_normal, old_tbd),
        1,
        now=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    events = _events(body)
    assert stats["old"] == 2
    assert stats["generated"] == 2
    assert stats["intersection"] == 2
    assert stats["missing"] == []
    assert stats["extra"] == []
    assert stats["tbd_synthesized"] == [tbd_uid]
    copied = events[tbd_uid]
    assert str(copied.get("SEQUENCE")) == "7"
    assert str(copied.get("SUMMARY")) == "Alpha vs TBD   | 0 - 0 | Test Event | Round 1"
    assert "Player 2: TBD" in str(copied.get("DESCRIPTION"))
    assert copied.get("DTSTART").dt == datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    assert tbd_uid not in stats["content_changed"]


def test_new_event_sequence_starts_at_one_and_is_reported_as_extra():
    old_uid = "snooker-e100-r1-p1-p2@snooker-calendar"
    new_uid = "snooker-e100-r1-p1-p3@snooker-calendar"
    old = _old_component(
        old_uid,
        start="2026-01-01T10:00:00Z",
        end="2026-01-01T12:00:00Z",
        summary="Alpha vs Beta | 2 - 1 | Test Event | Round 1",
        description="old body",
        sequence=4,
    )
    body, stats = legacy_ics.build_player_shadow(
        _snapshot(extra_match=True),
        _old_feed(old),
        1,
        now=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    events = _events(body)
    assert str(events[new_uid].get("SEQUENCE")) == "1"
    assert stats["extra"] == [new_uid]
    assert stats["sequence_mismatches"] == []


def test_format_only_difference_does_not_bump_or_change_content():
    uid = "snooker-e100-r1-p1-p2@snooker-calendar"
    old = _old_component(
        uid,
        start="2026-01-01T10:00:00Z",
        end="2026-01-01T12:00:00Z",
        summary="Alpha vs Beta | 2 - 1 | Test Event | Round 1",
        description=(
            "Player 1: Alpha\nPlayer 2: Beta\nEvent: Test Event\n"
            "Round: Round 1\nStatus: Winner: Alpha\n"
            "Some old-only formatting line\nData source: snooker.org"
        ),
        sequence=9,
    )
    body, stats = legacy_ics.build_player_shadow(
        _snapshot(),
        _old_feed(old),
        1,
        now=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    events = _events(body)
    assert stats["unchanged"] == 1
    assert stats["changed"] == 0
    assert stats["sequence_bumped"] == []
    assert str(events[uid].get("SEQUENCE")) == "9"
    assert str(events[uid].get("DESCRIPTION")) == str(old.get("DESCRIPTION"))


def test_walkover_data_loss_preserves_old_event_without_bump():
    uid = "snooker-e100-r1-p1-p2@snooker-calendar"
    old = _old_component(
        uid,
        start="2026-01-01T10:00:00Z",
        end="2026-01-01T12:00:00Z",
        summary="Alpha vs Beta | 0 - 0 | Test Event | Round 1",
        description=(
            "Player 1: Alpha\nPlayer 2: Beta\nEvent: Test Event\n"
            "Round: Round 1\nStatus: Winner: Alpha, Walkover: Alpha\n"
            "Data source: snooker.org"
        ),
        sequence=2,
    )
    snapshot = _snapshot()
    snapshot["matches"][0].update(
        {"score1": 0, "score2": 0, "winner_id": 0, "walkover1": False, "walkover2": False}
    )
    body, stats = legacy_ics.build_player_shadow(
        snapshot,
        _old_feed(old),
        1,
        now=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    events = _events(body)
    assert stats["unchanged"] == 1
    assert stats["changed"] == 0
    assert stats["walkover_preserved"] == [uid]
    assert stats["sequence_bumped"] == []
    assert str(events[uid].get("SEQUENCE")) == "2"
    assert str(events[uid].get("DESCRIPTION")) == str(old.get("DESCRIPTION"))
    assert stats["unchanged_content_diffs"] == []


def test_non_tbd_missing_is_not_synthesized():
    old_uid = "snooker-e100-r1-p1-p99@snooker-calendar"
    old = _old_component(
        old_uid,
        start="2026-01-01T11:00:00Z",
        end="2026-01-01T12:00:00Z",
        summary="Alpha vs Ghost | 0 - 0 | Test Event | Round 1",
        description="Player 1: Alpha\nPlayer 2: Ghost\nEvent: Test Event\nRound: Round 1",
        sequence=0,
    )
    _, stats = legacy_ics.build_player_shadow(
        _snapshot(),
        _old_feed(old),
        1,
        now=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    assert old_uid in stats["missing"]
    assert stats["tbd_synthesized"] == []


# ---------------------------------------------------------------------------
# All-player generation
# ---------------------------------------------------------------------------
def test_generate_shadow_writes_files_and_aggregates(tmp_path: Path):
    old_one = _old_feed(
        _old_component(
            "snooker-e100-r1-p1-p2@snooker-calendar",
            start="2026-01-01T10:00:00Z",
            end="2026-01-01T12:00:00Z",
            summary="Alpha vs Beta | 2 - 1 | Test Event | Round 1",
            description="old body",
            sequence=0,
        )
    )
    old_two = _old_feed(
        _old_component(
            "snooker-e100-r1-p1-p2@snooker-calendar",
            start="2026-01-01T10:00:00Z",
            end="2026-01-01T12:00:00Z",
            summary="Alpha vs Beta | 2 - 1 | Test Event | Round 1",
            description="old body",
            sequence=0,
        )
    )
    report = legacy_ics.generate_shadow(
        _snapshot(),
        {1: old_one, 2: old_two},
        tmp_path / "shadow",
        now=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    assert report["feeds_generated"] == 2
    assert report["feeds_failed"] == 0
    assert report["totals"]["missing"] == 0
    assert report["totals"]["extra"] == 0
    assert report["totals"]["coverage"] == 1.0
    assert (tmp_path / "shadow" / "1.ics").is_file()
    assert (tmp_path / "shadow" / "2.ics").is_file()
    assert report["players"][0]["intersection"] == 1


def test_cli_uses_cached_old_feed(tmp_path: Path):
    snapshot_path = tmp_path / "snapshot.json"
    snapshot_path.write_text(json.dumps(_snapshot()), encoding="utf-8")
    cache = tmp_path / "ics"
    cache.mkdir()
    (cache / "1.ics").write_bytes(
        _old_feed(
            _old_component(
                "snooker-e100-r1-p1-p2@snooker-calendar",
                start="2026-01-01T10:00:00Z",
                end="2026-01-01T12:00:00Z",
                summary="Alpha vs Beta | 2 - 1 | Test Event | Round 1",
                description="old body",
                sequence=3,
            )
        )
    )
    out = tmp_path / "shadow"
    report_path = tmp_path / "report.json"
    code = legacy_ics.main(
        [
            "--snapshot",
            str(snapshot_path),
            "--players",
            "1",
            "--ics-dir",
            str(cache),
            "--out",
            str(out),
            "--report",
            str(report_path),
        ]
    )
    assert code == 0
    assert (out / "1.ics").is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["totals"]["missing"] == 0
    assert report["totals"]["extra"] == 0
