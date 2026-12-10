from __future__ import annotations

import json
from pathlib import Path

import pytest

from almanac import db, ingest_season, snapshot
from almanac.cli import main
from almanac.ingest_season import (
    SeasonAdapter,
    SeasonIngestError,
    SeasonRateLimiter,
    load_seed_players,
)

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_SEED = ROOT / "fixtures" / "production_snapshot.json"


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def _event(event_id: int, name: str, start: str = "2026-12-01") -> dict:
    return {
        "ID": event_id,
        "Name": name,
        "ShortName": name,
        "Season": 2026,
        "StartDate": start,
        "EndDate": start,
        "Venue": "Test Venue",
        "City": "Test City",
        "Country": "England",
        "Type": "Ranking",
        "RankingType": "Ranking",
        "NumActive": 0,
        "NumUpcoming": 1,
        "NumResults": 0,
    }


def _match(
    round_no: int,
    number: int,
    player1: int,
    player2: int,
    *,
    start: str = "2026-12-01T13:00:00Z",
    **overrides,
) -> dict:
    item = {
        "Round": round_no,
        "Number": number,
        "Player1ID": player1,
        "Player2ID": player2,
        "Score1": 0,
        "Score2": 0,
        "WinnerID": 0,
        "Status": 0,
        "TableNo": number,
        "ScheduledDate": start,
    }
    item.update(overrides)
    return item


def _adapter(
    tmp_path: Path,
    fetch_json,
    *,
    seed: bool = False,
    max_requests: int = 20,
    gate_name: str = "gate.lock",
):
    clock = FakeClock()
    limiter = SeasonRateLimiter(
        tmp_path / gate_name,
        clock=clock.time,
        sleeper=clock.sleep,
        max_requests=max_requests,
    )
    adapter = SeasonAdapter(
        requested_by="approved-test-value",
        limiter=limiter,
        fetch_json=fetch_json,
        seed_players=load_seed_players(PRODUCTION_SEED) if seed else None,
    )
    return adapter, limiter, clock


def test_fetch_season_merges_events_and_preserves_seed_profile(tmp_path):
    events = [
        _event(1001, "Fake Open", "2026-12-01"),
        _event(1002, "Fake Masters", "2026-12-08"),
    ]
    matches = {
        1001: [
            _match(1, 1, 17, 946, Score1=4, Score2=2, WinnerID=17),
            _match(1, 2, 999999, 2010, start="2026-12-01T19:00:00Z"),
        ],
        1002: [_match(15, 1, 946, 17, start="2026-12-10T13:00:00Z")],
    }
    calls: list[dict] = []

    def fake_fetch(params, requested_by):
        calls.append(dict(params))
        assert requested_by == "approved-test-value"
        if params["t"] == 5:
            return events
        return matches[params["e"]]

    adapter, limiter, clock = _adapter(tmp_path, fake_fetch, seed=True)
    data = adapter.fetch_season(2026)

    assert calls == [
        {"t": 5, "s": 2026},
        {"t": 6, "e": 1001},
        {"t": 6, "e": 1002},
    ]
    assert [request["purpose"] for request in adapter.requests] == [
        "season_events",
        "event_matches",
        "event_matches",
    ]
    assert adapter.api_calls == 3
    assert limiter.used == 3
    assert clock.sleeps == [pytest.approx(31.0), pytest.approx(31.0)]

    assert [event["id"] for event in data["events"]] == [1001, 1002]
    assert [(match["event_id"], match["round"], match["match_no"]) for match in data["matches"]] == [
        (1001, 1, 1),
        (1001, 1, 2),
        (1002, 15, 1),
    ]
    assert data["events"][0]["rounds"] == [
        {"round": 1, "name": "Round 1", "main_event": 1, "distance": None, "num_matches": 2}
    ]
    assert data["events"][1]["rounds"][0]["name"] == "Final"

    known = next(player for player in data["players"] if player["id"] == 17)
    assert known["display_name"] == "Mark Selby"
    assert known["nationality"] == "England"
    assert "placeholder" not in known
    unknown = next(player for player in data["players"] if player["id"] == 999999)
    assert unknown["display_name"] == "Player 999999"
    assert unknown["slug"] == "player-999999"
    assert unknown["placeholder"] is True
    # Full seeded roster plus the one genuinely unknown player, deduplicated.
    assert len(data["players"]) == 247
    assert snapshot.validate_snapshot(data) == []
    assert adapter.errors == []


def test_one_event_failure_is_recorded_and_other_events_continue(tmp_path):
    events = [_event(1001, "Fake Open"), _event(1002, "Broken Open")]

    def fake_fetch(params, requested_by):
        if params["t"] == 5:
            return events
        if params["e"] == 1002:
            raise snapshot.UpstreamError("upstream HTTP 503 for event 1002", status=503)
        return [_match(1, 1, 17, 946)]

    adapter, _, _ = _adapter(tmp_path, fake_fetch)
    data = adapter.fetch_season(2026)

    assert [event["id"] for event in data["events"]] == [1001]
    assert len(data["matches"]) == 1
    assert len(adapter.errors) == 1
    error = adapter.errors[0]
    assert error["event_id"] == 1002
    assert error["status"] == 503
    assert "503" in error["error"]
    assert adapter.api_calls == 3
    assert snapshot.validate_snapshot(data) == []


@pytest.mark.parametrize("status", [404, 500])
def test_all_events_failing_raises_instead_of_fabricating(tmp_path, status):
    events = [_event(1001, "One"), _event(1002, "Two")]

    def fake_fetch(params, requested_by):
        if params["t"] == 5:
            return events
        raise snapshot.UpstreamError(f"upstream HTTP {status}", status=status)

    adapter, _, _ = _adapter(tmp_path, fake_fetch)
    with pytest.raises(SeasonIngestError, match="every selected event failed"):
        adapter.fetch_season(2026)
    assert len(adapter.errors) == 2
    assert {error["status"] for error in adapter.errors} == {status}


def test_season_event_list_failure_is_recorded_and_raised(tmp_path):
    def fake_fetch(params, requested_by):
        raise snapshot.UpstreamError("upstream HTTP 429", status=429)

    adapter, _, _ = _adapter(tmp_path, fake_fetch)
    with pytest.raises(snapshot.UpstreamError):
        adapter.fetch_season(2026)
    assert adapter.api_calls == 1
    assert adapter.errors == [
        {
            "phase": "season_events",
            "season": 2026,
            "error": "upstream HTTP 429",
            "status": 429,
        }
    ]


def test_max_events_bounds_a_smoke_run(tmp_path):
    events = [_event(1001, "One"), _event(1002, "Two"), _event(1003, "Three")]
    calls: list[dict] = []

    def fake_fetch(params, requested_by):
        calls.append(dict(params))
        if params["t"] == 5:
            return events
        return [_match(1, 1, 17, 946)]

    adapter, _, _ = _adapter(tmp_path, fake_fetch)
    data = adapter.fetch_season(2026, max_events=2)
    assert calls == [{"t": 5, "s": 2026}, {"t": 6, "e": 1001}, {"t": 6, "e": 1002}]
    assert [event["id"] for event in data["events"]] == [1001, 1002]


def test_event_ids_select_and_report_missing_ids(tmp_path):
    events = [_event(1001, "One"), _event(1002, "Two")]
    calls: list[dict] = []

    def fake_fetch(params, requested_by):
        calls.append(dict(params))
        if params["t"] == 5:
            return events
        return [_match(1, 1, 17, 946)]

    adapter, _, _ = _adapter(tmp_path, fake_fetch)
    data = adapter.fetch_season(2026, event_ids=[1002, 9999])
    assert calls == [{"t": 5, "s": 2026}, {"t": 6, "e": 1002}]
    assert [event["id"] for event in data["events"]] == [1002]
    assert any(error.get("event_id") == 9999 for error in adapter.errors)


def test_season_rate_limiter_defaults_and_fake_clock(tmp_path):
    clock = FakeClock()
    limiter = SeasonRateLimiter(
        tmp_path / "gate.lock", clock=clock.time, sleeper=clock.sleep
    )
    assert limiter.interval == 31.0
    assert limiter.max_requests == 500
    assert limiter.used == 0
    assert limiter.remaining == 500
    assert limiter.acquire() == 0
    assert limiter.acquire() == pytest.approx(31.0)
    assert limiter.acquire() == pytest.approx(31.0)
    assert clock.sleeps == [pytest.approx(31.0), pytest.approx(31.0)]
    assert limiter.used == 3
    assert limiter.remaining == 497


def test_season_rate_limiter_floor_and_budget(tmp_path):
    clock = FakeClock()
    limiter = SeasonRateLimiter(
        tmp_path / "gate.lock",
        interval=1,
        max_requests=2,
        clock=clock.time,
        sleeper=clock.sleep,
    )
    assert limiter.interval == 30.0
    assert limiter.max_requests == 2
    assert limiter.acquire() == 0
    assert limiter.acquire() == pytest.approx(30.0)
    with pytest.raises(snapshot.RateLimitExceeded):
        limiter.acquire()
    assert limiter.used == 2


def test_season_rate_limiter_is_shared_across_instances(tmp_path):
    clock = FakeClock()
    gate = tmp_path / "shared.lock"
    first = SeasonRateLimiter(gate, clock=clock.time, sleeper=clock.sleep)
    second = SeasonRateLimiter(gate, clock=clock.time, sleeper=clock.sleep)
    assert first.acquire() == 0
    assert second.acquire() == pytest.approx(31.0)
    assert clock.sleeps == [pytest.approx(31.0)]


def test_load_seed_players_reads_production_snapshot():
    seed = load_seed_players(PRODUCTION_SEED)
    assert len(seed) == 246
    assert seed[17]["display_name"] == "Mark Selby"
    assert "placeholder" not in seed[17]


def test_cli_dry_run_prints_plan_without_network(tmp_path, capsys, monkeypatch):
    def bomb(*args, **kwargs):
        raise AssertionError("dry run must not construct the adapter")

    monkeypatch.setattr(ingest_season, "SeasonAdapter", bomb)
    monkeypatch.delenv("SNOOKER_LIVE", raising=False)
    monkeypatch.delenv("SNOOKER_REQUESTED_BY", raising=False)
    out = tmp_path / "season.json"

    code = main(
        [
            "ingest-season",
            "--season",
            "2026",
            "--dry-run",
            "--max-events",
            "2",
            "--seed-players",
            str(PRODUCTION_SEED),
            "--out",
            str(out),
            "--db",
            str(tmp_path / "season.db"),
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    assert "no network requests" in captured.out
    assert "1 + min(N, 2)" in captured.out
    assert "31s" in captured.out
    assert "246 player profile(s)" in captured.out
    assert not out.exists()
    assert not (tmp_path / "season.db").exists()


def test_cli_requires_live_flag_and_environment(tmp_path, capsys, monkeypatch):
    def bomb(*args, **kwargs):
        raise AssertionError("guarded command must not construct the adapter")

    monkeypatch.setattr(ingest_season, "SeasonAdapter", bomb)
    out = tmp_path / "season.json"
    base = ["ingest-season", "--season", "2026", "--out", str(out)]

    monkeypatch.delenv("SNOOKER_LIVE", raising=False)
    monkeypatch.delenv("SNOOKER_REQUESTED_BY", raising=False)
    assert main(base) == 2
    assert "--live" in capsys.readouterr().err

    assert main(base + ["--live"]) == 2
    assert "SNOOKER_LIVE=1" in capsys.readouterr().err

    monkeypatch.setenv("SNOOKER_LIVE", "1")
    assert main(base + ["--live"]) == 2
    assert "SNOOKER_REQUESTED_BY" in capsys.readouterr().err

    assert not out.exists()


def test_cli_max_events_and_optional_db_import(tmp_path, capsys, monkeypatch):
    data = {
        "schema_version": 1,
        "source": "snooker.org",
        "season": 2026,
        "season_label": "2026/27",
        "as_of": "2026-12-04",
        "players": [
            {
                "id": 17,
                "slug": "mark-selby",
                "display_name": "Mark Selby",
                "nationality": "England",
            }
        ],
        "events": [
            {
                "id": 1001,
                "slug": "2026-fake-open",
                "name": "Fake Open",
                "season": 2026,
                "rounds": [{"round": 1, "name": "Round 1"}],
            }
        ],
        "matches": [
            {
                "event_id": 1001,
                "round": 1,
                "match_no": 1,
                "player1_id": 17,
                "player2_id": 0,
                "scheduled_at": "2026-12-01T13:00:00Z",
            }
        ],
    }
    seen: dict = {}

    class StubAdapter:
        def __init__(self, **kwargs):
            seen["init"] = kwargs
            self.requests = [{"t": 5}, {"t": 6}]
            self.errors: list[dict] = []

        @property
        def api_calls(self) -> int:
            return len(self.requests)

        def fetch_season(self, season, *, max_events=None, event_ids=None, progress=None, **kwargs):
            seen["fetch"] = {
                "season": season,
                "max_events": max_events,
                "event_ids": event_ids,
            }
            if progress:
                progress("[1/1] 1001 Fake Open: 1 match(es)")
            return data

    monkeypatch.setattr(ingest_season, "SeasonAdapter", StubAdapter)
    monkeypatch.setenv("SNOOKER_LIVE", "1")
    monkeypatch.setenv("SNOOKER_REQUESTED_BY", "approved-test-value")
    out = tmp_path / "season.json"
    db_path = tmp_path / "season.db"

    code = main(
        [
            "ingest-season",
            "--season",
            "2026",
            "--live",
            "--max-events",
            "1",
            "--out",
            str(out),
            "--db",
            str(db_path),
            "--gate",
            str(tmp_path / "gate.lock"),
        ]
    )
    assert code == 0
    assert seen["fetch"] == {"season": 2026, "max_events": 1, "event_ids": []}
    assert json.loads(out.read_text(encoding="utf-8"))["events"][0]["id"] == 1001

    conn = db.connect(db_path)
    try:
        assert db.table_counts(conn)["matches"] == 1
        assert db.get_meta(conn, "source") == "season-live"
        stats = snapshot.validate_snapshot(
            json.loads(out.read_text(encoding="utf-8"))
        )
        assert stats == []
    finally:
        conn.close()
    captured = capsys.readouterr()
    assert "Fetched season 2026" in captured.out
    assert "Imported into" in captured.out
    assert "build" in captured.out


def test_auxiliary_players_rounds_rankings_are_merged(tmp_path):
    events = [_event(1001, "Aux Open")]
    matches = {1001: [_match(7, 1, 1, 2, start="2026-12-01T13:00:00Z")]}

    def fake(params, requested_by):
        if params.get("t") == 5:
            return events
        if params.get("t") == 6:
            return matches[params["e"]]
        if params.get("t") == 10:
            if params["st"] == "a":
                return []
            return [
                {"ID": 1, "FirstName": "Alice", "LastName": "ProOne", "Nationality": "England", "Born": "1990-01-01", "FirstSeasonAsPro": 2010, "NumRankingTitles": 2, "NumMaximums": 1, "BioPage": "https://example.test/a"},
                {"ID": 2, "FirstName": "Bob", "LastName": "ProTwo", "Nationality": "Wales", "Born": "1991-02-02"},
            ]
        if params.get("t") == 12:
            return [{"EventID": 1001, "Round": 7, "RoundName": "Final", "Distance": 6, "MainEvent": 1, "NumMatches": 1}]
        if "rt" in params:
            return [{"PlayerID": 1, "Position": 3, "Sum": 12345.0, "Type": "MoneyRankings", "Season": 2026}]
        raise AssertionError(params)

    adapter, limiter, clock = _adapter(tmp_path, fake, seed=False, max_requests=20)
    data = adapter.fetch_season(
        2026, include_players=True, include_rounds=True, include_rankings=True
    )
    assert len(adapter.requests) == 6
    players = {p["id"]: p for p in data["players"]}
    assert players[1]["display_name"] == "Alice ProOne"
    assert players[1]["num_ranking_titles"] == 2
    assert players[1]["ranking"]["position"] == 3
    assert data["events"][0]["rounds"][0]["name"] == "Final"
    assert data["events"][0]["rounds"][0]["distance"] == 6
    assert snapshot.validate_snapshot(data) == []


def test_auxiliary_failure_records_error_and_keeps_core_snapshot(tmp_path):
    events = [_event(1001, "Fallback Open")]
    matches = {1001: [_match(1, 1, 1, 2)]}

    def fake(params, requested_by):
        if params.get("t") == 10:
            raise snapshot.UpstreamError("players unavailable", status=503)
        if params.get("t") == 5:
            return events
        if params.get("t") == 6:
            return matches[params["e"]]
        return []

    adapter, _, _ = _adapter(tmp_path, fake, seed=False)
    data = adapter.fetch_season(2026, include_players=True, include_rounds=False, include_rankings=False)
    assert data["matches"]
    assert any(error["phase"] == "players" for error in adapter.errors)
    assert snapshot.validate_snapshot(data) == []


def test_checkpoint_resumes_without_refetching(tmp_path):
    events = [_event(1001, "Cached Open")]
    matches = {1001: [_match(1, 1, 1, 2)]}

    def fake(params, requested_by):
        if params.get("t") == 5:
            return events
        if params.get("t") == 6:
            return matches[params["e"]]
        if params.get("t") == 10:
            return []
        if params.get("t") == 12:
            return []
        if "rt" in params:
            return []
        raise AssertionError(params)

    checkpoint = tmp_path / "ckpt"
    first, _, _ = _adapter(tmp_path, fake, seed=False)
    first.fetch_season(
        2026,
        include_players=True,
        include_rounds=True,
        include_rankings=True,
        checkpoint_dir=checkpoint,
    )
    assert (checkpoint / "events" / "1001.json").is_file()
    assert (checkpoint / "players.json").is_file()

    def no_network(params, requested_by):
        raise AssertionError(f"unexpected request {params}")

    second, _, _ = _adapter(tmp_path, no_network, seed=False, gate_name="gate2.lock")
    data = second.fetch_season(
        2026,
        include_players=True,
        include_rounds=True,
        include_rankings=True,
        checkpoint_dir=checkpoint,
    )
    assert second.requests == []
    assert data["matches"][0]["event_id"] == 1001


def test_same_player_row_is_skipped_not_whole_event(tmp_path):
    event = _event(1001, "Bye Open")
    matches = {
        1001: [
            _match(1, 1, 1, 2),
            _match(1, 2, 3, 3),
            _match(1, 3, 4, 5),
        ]
    }

    def fake(params, requested_by):
        if params.get("t") == 5:
            return [event]
        if params.get("t") == 6:
            return matches[params["e"]]
        return []

    adapter, _, _ = _adapter(tmp_path, fake, seed=False)
    data = adapter.fetch_season(2026)
    assert len(data["matches"]) == 2
    assert [m["match_no"] for m in data["matches"]] == [1, 3]
    assert snapshot.validate_snapshot(data) == []
