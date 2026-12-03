from __future__ import annotations

import pytest

from almanac import db, snapshot
from almanac.snapshot import (
    LiveAdapter,
    LiveDisabledError,
    RateLimiter,
    RateLimitExceeded,
    UpstreamError,
)


class FakeClock:
    def __init__(self, start: float = 1000.0):
        self.now = start
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_rate_limiter_enforces_interval_and_round_cap(tmp_path):
    clock = FakeClock()
    limiter = RateLimiter(
        tmp_path / "gate.lock", clock=clock.time, sleeper=clock.sleep
    )
    assert limiter.interval == 30.0
    assert limiter.max_requests == 2
    assert limiter.acquire() == 0
    assert limiter.acquire() == pytest.approx(30.0)
    assert clock.sleeps == [pytest.approx(30.0)]
    assert limiter.used == 2
    with pytest.raises(RateLimitExceeded):
        limiter.acquire()


def test_rate_limiter_is_shared_across_instances(tmp_path):
    clock = FakeClock()
    gate = tmp_path / "shared-gate.lock"
    first = RateLimiter(gate, clock=clock.time, sleeper=clock.sleep)
    second = RateLimiter(gate, clock=clock.time, sleeper=clock.sleep)
    assert first.acquire() == 0
    assert second.acquire() == pytest.approx(30.0)
    assert first.acquire() == pytest.approx(30.0)
    assert clock.sleeps == [pytest.approx(30.0), pytest.approx(30.0)]


def test_rate_limiter_cannot_be_configured_below_safe_floor(tmp_path):
    limiter = RateLimiter(
        tmp_path / "gate.lock", interval=1, max_requests=99
    )
    assert limiter.interval == 30.0
    assert limiter.max_requests == 2


def test_live_adapter_requires_live_environment(monkeypatch):
    monkeypatch.delenv("SNOOKER_LIVE", raising=False)
    monkeypatch.setenv("SNOOKER_REQUESTED_BY", "approved-test-value")
    with pytest.raises(LiveDisabledError) as exc_info:
        LiveAdapter()
    assert "SNOOKER_LIVE=1" in str(exc_info.value)


def test_live_adapter_requires_requested_by(monkeypatch):
    monkeypatch.setenv("SNOOKER_LIVE", "1")
    monkeypatch.delenv("SNOOKER_REQUESTED_BY", raising=False)
    with pytest.raises(LiveDisabledError) as exc_info:
        LiveAdapter()
    assert "SNOOKER_REQUESTED_BY" in str(exc_info.value)


def test_live_adapter_sync_round_uses_exactly_two_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOOKER_LIVE", "1")
    monkeypatch.setenv("SNOOKER_REQUESTED_BY", "approved-test-value")
    calls: list[dict] = []

    def fake_fetch(params, requested_by):
        calls.append(dict(params))
        assert requested_by == "approved-test-value"
        if params["t"] == 5:
            return [
                {
                    "ID": 2797,
                    "Name": "UK Championship",
                    "ShortName": "UK Championship",
                    "Season": 2026,
                    "StartDate": "2026-11-28",
                    "EndDate": "2026-12-06",
                    "Venue": "York Barbican",
                    "City": "York",
                    "Country": "England",
                    "NumActive": 0,
                    "NumUpcoming": 2,
                    "NumResults": 2,
                    "DefendingChampion": 2055,
                }
            ]
        return [
            {
                "Round": 13,
                "Number": 1,
                "Player1ID": 2001,
                "Player2ID": 2050,
                "Score1": 0,
                "Score2": 0,
                "WinnerID": 0,
                "Status": 0,
                "TableNo": 1,
                "ScheduledDate": "2026-12-03T13:00:00Z",
            },
            {
                "Round": 13,
                "Number": 2,
                "Player1ID": 605,
                "Player2ID": 2010,
                "Score1": 0,
                "Score2": 0,
                "WinnerID": 0,
                "Status": 0,
                "TableNo": 2,
                "ScheduledDate": "2026-12-03T19:00:00Z",
            },
        ]

    clock = FakeClock()
    limiter = RateLimiter(
        tmp_path / "gate.lock", clock=clock.time, sleeper=clock.sleep
    )
    adapter = LiveAdapter(fetch_json=fake_fetch, limiter=limiter)
    data = adapter.sync_round(season=2026)
    assert calls == [{"t": 5, "s": 2026}, {"t": 6, "e": 2797}]
    assert adapter.api_calls == 2
    assert data["events"][0]["id"] == 2797
    assert len(data["matches"]) == 2
    assert {player["id"] for player in data["players"]} == {2001, 2050, 605, 2010}
    assert all(player["placeholder"] for player in data["players"])


def test_live_adapter_retry_never_exceeds_two_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("SNOOKER_LIVE", "1")
    monkeypatch.setenv("SNOOKER_REQUESTED_BY", "approved-test-value")
    calls: list[dict] = []

    def failing_fetch(params, requested_by):
        calls.append(dict(params))
        raise UpstreamError("upstream is down", status=503)

    clock = FakeClock()
    limiter = RateLimiter(
        tmp_path / "gate.lock", clock=clock.time, sleeper=clock.sleep
    )
    adapter = LiveAdapter(fetch_json=failing_fetch, limiter=limiter)
    with pytest.raises(UpstreamError):
        adapter.sync_round(season=2026)
    assert len(calls) == 2
    assert adapter.api_calls == 2


def test_live_placeholder_does_not_overwrite_existing_player(ingested, monkeypatch):
    data = {
        "schema_version": 1,
        "source": "snooker.org",
        "season": 2026,
        "season_label": "2026/27",
        "as_of": "2026-12-03",
        "players": [
            {
                "id": 605,
                "display_name": "Player 605",
                "slug": "player-605",
                "placeholder": True,
            },
            {
                "id": 2050,
                "display_name": "Player 2050",
                "slug": "player-2050",
                "placeholder": True,
            },
        ],
        "events": [
            {
                "id": 2797,
                "slug": "2026-uk-championship",
                "name": "UK Championship",
                "season": 2026,
                "rounds": [
                    {"round": 13, "name": "Quarter-final", "distance": 11}
                ],
            }
        ],
        "matches": [
            {
                "event_id": 2797,
                "round": 13,
                "match_no": 1,
                "player1_id": 605,
                "player2_id": 2050,
                "score1": 0,
                "score2": 0,
                "winner_id": 0,
                "status": 0,
                "table_no": 1,
                "scheduled_at": "2026-12-03T13:00:00Z",
            }
        ],
    }
    snapshot.ingest_snapshot(
        ingested.conn,
        data,
        source="live",
        preserve_existing_players=True,
    )
    row = ingested.conn.execute(
        "SELECT display_name FROM players WHERE id = 605"
    ).fetchone()
    assert row["display_name"] == "Ding Junhui"
    contexts = [
        context
        for context in db.load_contexts(ingested.conn)
        if context.match.event_id == 2797
        and context.match.round == 13
        and context.match.match_no == 1
    ]
    assert len(contexts) == 1
    assert contexts[0].player1_name == "Ding Junhui"
    assert contexts[0].player2_name == "Ronnie O'Sullivan"
