"""Snapshot ingest and the emergency live adapter.

Primary path
------------
``python -m almanac ingest --fixture fixtures/sample_season.json`` (or
``snapshot import``) reads a JSON snapshot and upserts it into SQLite.  This is
the only supported path for builds, CI, and day-to-day use.

Emergency path
--------------
snooker.org now allows roughly **2 requests/minute per IP**, and the existing
production calendar already spends part of that quota.  Live mode therefore
requires *all* of:

* an explicit ``--live`` flag (checked by the CLI),
* ``SNOOKER_LIVE=1`` in the environment (checked again here),
* ``SNOOKER_REQUESTED_BY`` with the approved header value.

The live adapter uses a cross-process file gate: at least 30 seconds between
requests, at most 2 requests in one round.  Pages and ICS generation never
import or call this code.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import db
from . import ics
from .models import (
    Event,
    Match,
    MatchContext,
    Player,
    RoundInfo,
    iso_utc,
    slugify,
    to_utc,
    utc_now,
    utc_now_iso,
)

# Live limits.  These are constants, not configuration knobs: the upstream
# allowance is already tight and production traffic is already spending it.
MIN_INTERVAL_SECONDS = 30.0
MAX_REQUESTS_PER_ROUND = 2
API_ROOT = "https://api.snooker.org/"
DEFAULT_GATE_PATH = "/tmp/snooker-almanac-gate.lock"


class SnapshotError(ValueError):
    """Invalid snapshot payload."""

    def __init__(self, errors: Iterable[str]):
        self.errors = list(errors)
        message = "invalid snapshot:\n" + "\n".join(f"  - {e}" for e in self.errors)
        super().__init__(message)


class LiveDisabledError(RuntimeError):
    """Live mode was requested without the required guard rails."""


class RateLimitExceeded(RuntimeError):
    """The per-round request budget has been exhausted."""


class UpstreamError(RuntimeError):
    """The upstream returned an error or something that was not JSON."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


@dataclass
class IngestStats:
    source: str = "fixture"
    players: int = 0
    events: int = 0
    rounds: int = 0
    matches_inserted: int = 0
    matches_updated: int = 0
    matches_unchanged: int = 0
    matches_restored: int = 0
    matches_deleted: int = 0
    sequences_bumped: int = 0
    rankings: int = 0
    api_calls: int = 0
    started_at: str = ""
    finished_at: str = ""
    target: str = ""

    def summary(self) -> str:
        return (
            f"source={self.source} players={self.players} events={self.events} "
            f"rounds={self.rounds} matches="
            f"{self.matches_inserted} inserted / {self.matches_updated} updated / "
            f"{self.matches_unchanged} unchanged / {self.matches_deleted} deleted, "
            f"sequence bumps={self.sequences_bumped}, rankings={self.rankings}"
        )


# ---------------------------------------------------------------------------
# Fixture loading / validation
# ---------------------------------------------------------------------------
def load_fixture(path: str | Path) -> dict[str, Any]:
    fixture_path = Path(path)
    if not fixture_path.exists():
        raise FileNotFoundError(f"fixture not found: {fixture_path}")
    try:
        text = fixture_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SnapshotError([f"cannot read fixture {fixture_path}: {exc}"]) from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SnapshotError([f"fixture is not valid JSON: {exc}"]) from exc
    if not isinstance(data, dict):
        raise SnapshotError(["fixture root must be a JSON object"])
    return data


def _as_int(value: Any, default: int | None = None) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _non_empty(*values: Any) -> Any:
    for value in values:
        if value is not None and value != "":
            return value
    return None


def validate_snapshot(data: Mapping[str, Any]) -> list[str]:
    """Return a list of human-readable validation errors (empty means valid)."""
    errors: list[str] = []
    if not isinstance(data, Mapping):
        return ["snapshot must be a JSON object"]

    players = data.get("players")
    events = data.get("events")
    matches = data.get("matches")
    if not isinstance(players, list):
        errors.append("players must be a list")
        players = []
    if not isinstance(events, list):
        errors.append("events must be a list")
        events = []
    if not isinstance(matches, list):
        errors.append("matches must be a list")
        matches = []
    if not players:
        errors.append("players must not be empty")
    if not events:
        errors.append("events must not be empty")
    if not matches:
        errors.append("matches must not be empty")

    season = data.get("season")
    if season is not None and (_as_int(season, 0) or 0) <= 0:
        errors.append("season must be a positive integer")

    player_ids: set[int] = set()
    for index, item in enumerate(players):
        where = f"players[{index}]"
        if not isinstance(item, Mapping):
            errors.append(f"{where} must be an object")
            continue
        player_id = _as_int(item.get("id"))
        if player_id is None or player_id <= 0:
            errors.append(f"{where}.id must be a positive integer")
            continue
        if player_id in player_ids:
            errors.append(f"{where}.id {player_id} is duplicated")
        player_ids.add(player_id)
        name = _non_empty(
            item.get("display_name"),
            item.get("full_name"),
            item.get("first_name"),
            item.get("last_name"),
        )
        if not name:
            errors.append(f"{where} needs a display_name/full_name/first_name/last_name")
        ranking = item.get("ranking")
        if ranking is not None:
            if not isinstance(ranking, Mapping):
                errors.append(f"{where}.ranking must be an object")
            else:
                position = ranking.get("position")
                if position is not None and (_as_int(position, 0) or 0) <= 0:
                    errors.append(f"{where}.ranking.position must be a positive integer")

    event_ids: set[int] = set()
    declared_rounds: set[tuple[int, int]] = set()
    for index, item in enumerate(events):
        where = f"events[{index}]"
        if not isinstance(item, Mapping):
            errors.append(f"{where} must be an object")
            continue
        event_id = _as_int(item.get("id"))
        if event_id is None or event_id <= 0:
            errors.append(f"{where}.id must be a positive integer")
            continue
        if event_id in event_ids:
            errors.append(f"{where}.id {event_id} is duplicated")
        event_ids.add(event_id)
        if not _non_empty(item.get("name"), item.get("short_name")):
            errors.append(f"{where} needs a name")
        event_season = item.get("season", season)
        if event_season is not None and (_as_int(event_season, 0) or 0) <= 0:
            errors.append(f"{where}.season must be a positive integer")
        rounds = item.get("rounds", [])
        if rounds is None:
            rounds = []
        if not isinstance(rounds, list):
            errors.append(f"{where}.rounds must be a list")
            continue
        for round_index, round_item in enumerate(rounds):
            rwhere = f"{where}.rounds[{round_index}]"
            if not isinstance(round_item, Mapping):
                errors.append(f"{rwhere} must be an object")
                continue
            round_no = _as_int(round_item.get("round"))
            if round_no is None or round_no <= 0:
                errors.append(f"{rwhere}.round must be a positive integer")
                continue
            key = (event_id, round_no)
            if key in declared_rounds:
                errors.append(f"{rwhere} duplicates round {round_no}")
            declared_rounds.add(key)
            distance = round_item.get("distance")
            if distance is not None and (_as_int(distance, 0) or 0) < 0:
                errors.append(f"{rwhere}.distance must be >= 0")

    match_keys: set[tuple[int, int, int]] = set()
    for index, item in enumerate(matches):
        where = f"matches[{index}]"
        if not isinstance(item, Mapping):
            errors.append(f"{where} must be an object")
            continue
        event_id = _as_int(item.get("event_id"))
        round_no = _as_int(item.get("round"))
        match_no = _as_int(item.get("match_no"))
        if event_id is None or event_id <= 0:
            errors.append(f"{where}.event_id must be a positive integer")
            continue
        if event_id not in event_ids:
            errors.append(f"{where}.event_id {event_id} is not declared in events")
        if round_no is None or round_no <= 0:
            errors.append(f"{where}.round must be a positive integer")
            continue
        if match_no is None or match_no <= 0:
            errors.append(f"{where}.match_no must be a positive integer")
            continue
        key = (event_id, round_no, match_no)
        if key in match_keys:
            errors.append(
                f"{where} duplicates stable key (event_id={event_id}, "
                f"round={round_no}, match_no={match_no})"
            )
        match_keys.add(key)

        player1_id = _as_int(item.get("player1_id"), 0) or 0
        player2_id = _as_int(item.get("player2_id"), 0) or 0
        if player1_id < 0 or player2_id < 0:
            errors.append(f"{where} player ids must be >= 0")
        for label, player_id in (("player1_id", player1_id), ("player2_id", player2_id)):
            if player_id and player_id not in player_ids:
                errors.append(f"{where}.{label} {player_id} is not declared in players")
        if player1_id and player1_id == player2_id:
            errors.append(f"{where} player1_id and player2_id must differ")

        for field in ("score1", "score2"):
            if (_as_int(item.get(field), 0) or 0) < 0:
                errors.append(f"{where}.{field} must be >= 0")
        status = _as_int(item.get("status"), 0) or 0
        if status not in (0, 1, 2, 3):
            errors.append(f"{where}.status must be 0..3")
        if (_as_int(item.get("table_no"), 0) or 0) < 0:
            errors.append(f"{where}.table_no must be >= 0")
        winner_id = _as_int(item.get("winner_id"), 0) or 0
        if winner_id and winner_id not in (player1_id, player2_id):
            errors.append(f"{where}.winner_id must be one of the two players (or 0)")

        start_raw = _non_empty(item.get("started_at"), item.get("scheduled_at"))
        if not start_raw:
            errors.append(f"{where} needs started_at or scheduled_at")
        else:
            start = to_utc(start_raw)
            if start is None:
                errors.append(f"{where} has an unparsable start time {start_raw!r}")
            else:
                end = to_utc(item.get("ended_at"))
                if end is not None and end < start:
                    errors.append(f"{where}.ended_at is before the start time")

    return errors


def _ensure_valid(data: Mapping[str, Any]) -> None:
    errors = validate_snapshot(data)
    if errors:
        raise SnapshotError(errors)


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------
def _unique_slug(base: str, taken: set[str], fallback: str) -> str:
    candidate = slugify(base) or fallback
    if candidate not in taken:
        return candidate
    suffix = 2
    while f"{candidate}-{suffix}" in taken:
        suffix += 1
    return f"{candidate}-{suffix}"


def _player_display(item: Mapping[str, Any]) -> str:
    display = _non_empty(item.get("display_name"), item.get("full_name"))
    if display:
        return str(display)
    first = str(item.get("first_name") or "").strip()
    last = str(item.get("last_name") or "").strip()
    combined = " ".join(part for part in (first, last) if part)
    return combined or f"Player {item.get('id')}"


def _player_from_item(
    item: Mapping[str, Any],
    *,
    slug: str,
    now_iso: str,
    existing: Mapping[str, Any] | None = None,
) -> Player:
    display = _player_display(item)
    if existing is not None and item.get("placeholder"):
        # Live mode only knows player ids.  Never overwrite a real profile with
        # "Player 605"; use the row we already have.
        return Player.from_row(existing)
    first = str(item.get("first_name") or "").strip()
    middle = str(item.get("middle_name") or "").strip()
    last = str(item.get("last_name") or "").strip()
    full = str(_non_empty(item.get("full_name"), " ".join(
        part for part in (first, middle, last) if part
    )) or "")
    return Player(
        id=_as_int(item.get("id"), 0) or 0,
        slug=slug,
        first_name=first,
        middle_name=middle,
        last_name=last,
        full_name=full,
        display_name=display,
        name_zh=str(item.get("name_zh") or ""),
        nationality=str(item.get("nationality") or ""),
        country_code=str(item.get("country_code") or ""),
        born=str(item.get("born") or ""),
        died=str(item.get("died") or ""),
        first_season_as_pro=_as_int(
            _non_empty(item.get("first_season_as_pro"), item.get("turned_pro"))
        ),
        last_season_as_pro=_as_int(item.get("last_season_as_pro")),
        num_ranking_titles=_as_int(item.get("num_ranking_titles")),
        num_maximums=_as_int(item.get("num_maximums")),
        highest_rank=_as_int(item.get("highest_rank")),
        wikipedia_url=str(item.get("wikipedia_url") or ""),
        bio_page=str(item.get("bio_page") or ""),
        photo_url=str(item.get("photo_url") or ""),
        updated_at=now_iso,
    )


def _event_from_item(
    item: Mapping[str, Any],
    *,
    slug: str,
    season: int,
    now_iso: str,
    existing: Mapping[str, Any] | None = None,
) -> Event:
    def value(key: str, default: Any = "") -> Any:
        if existing is not None:
            return _non_empty(item.get(key), existing[key])
        return _non_empty(item.get(key), default)

    return Event(
        id=_as_int(item.get("id"), 0) or 0,
        slug=slug,
        name=str(item.get("name") or (existing["name"] if existing else "")),
        short_name=str(item.get("short_name") or ""),
        name_zh=str(item.get("name_zh") or ""),
        season=_as_int(item.get("season"), season) or season,
        start_date=str(item.get("start_date") or ""),
        end_date=str(item.get("end_date") or ""),
        venue=str(value("venue")),
        city=str(value("city")),
        country=str(value("country")),
        type=str(item.get("type") or ""),
        ranking_type=str(item.get("ranking_type") or ""),
        format=str(item.get("format") or ""),
        num_competitors=_as_int(value("num_competitors", None)),
        num_upcoming=_as_int(value("num_upcoming", None)),
        num_active=_as_int(value("num_active", None)),
        num_results=_as_int(value("num_results", None)),
        defending_champion=str(value("defending_champion", "")),
        previous_edition=_as_int(value("previous_edition", None)),
        tour=str(value("tour", "")),
        url=str(value("url", "")),
        updated_at=now_iso,
    )


def _round_from_item(
    item: Mapping[str, Any],
    *,
    event_id: int,
    round_no: int,
    existing: Mapping[str, Any] | None = None,
) -> RoundInfo:
    def value(key: str, default: Any = None) -> Any:
        if existing is not None:
            return _non_empty(item.get(key), existing[key])
        return _non_empty(item.get(key), default)

    return RoundInfo(
        event_id=event_id,
        round=round_no,
        name=str(item.get("name") or (existing["name"] if existing else "")),
        main_event=_as_int(value("main_event")),
        distance=_as_int(value("distance")),
        num_left=_as_int(value("num_left")),
        num_matches=_as_int(value("num_matches")),
        money=_as_float(value("money")),
        currency=str(value("currency", "")),
        points=_as_int(value("points")),
        value_type=str(value("value_type", "")),
    )


def _normalise_time(value: Any) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, str) and len(value.strip()) == 10:
        value = value.strip() + "T00:00:00Z"
    return iso_utc(value)


def _match_from_item(
    item: Mapping[str, Any],
    *,
    context_event: Event,
    uid: str,
    sequence: int,
    last_modified: str,
    first_seen_at: str,
    now_iso: str,
) -> Match:
    return Match(
        id=_as_int(item.get("id"), 0) or 0,
        event_id=context_event.id,
        round=_as_int(item.get("round"), 0) or 0,
        match_no=_as_int(item.get("match_no"), 0) or 0,
        player1_id=_as_int(item.get("player1_id"), 0) or 0,
        player2_id=_as_int(item.get("player2_id"), 0) or 0,
        score1=_as_int(item.get("score1"), 0) or 0,
        score2=_as_int(item.get("score2"), 0) or 0,
        winner_id=_as_int(item.get("winner_id"), 0) or 0,
        status=_as_int(item.get("status"), 0) or 0,
        table_no=_as_int(item.get("table_no"), 0) or 0,
        walkover1=_as_bool(item.get("walkover1")),
        walkover2=_as_bool(item.get("walkover2")),
        estimated=_as_bool(item.get("estimated")),
        scheduled_at=_normalise_time(_non_empty(item.get("scheduled_at"), item.get("started_at"))),
        started_at=_normalise_time(item.get("started_at")),
        ended_at=_normalise_time(item.get("ended_at")),
        note=str(item.get("note") or ""),
        extended_note=str(item.get("extended_note") or ""),
        details_url=str(item.get("details_url") or ""),
        live_url=str(item.get("live_url") or ""),
        content_hash="",
        sequence=sequence,
        uid=uid,
        last_modified=last_modified,
        is_deleted=False,
        first_seen_at=first_seen_at,
        last_seen_at=now_iso,
        fetched_at=now_iso,
    )


# ---------------------------------------------------------------------------
# Ingest
# ---------------------------------------------------------------------------
def ingest_snapshot(
    conn: sqlite3.Connection,
    data: Mapping[str, Any],
    *,
    source: str = "fixture",
    target: str = "",
    now: datetime | None = None,
    preserve_existing_players: bool = False,
    api_calls: int = 0,
) -> IngestStats:
    """Upsert a validated snapshot.  Idempotent and transactional."""
    _ensure_valid(data)
    now = now or utc_now()
    now_iso = iso_utc(now)
    today = now.date().isoformat()

    stats = IngestStats(
        source=source,
        started_at=now_iso,
        finished_at=now_iso,
        target=target,
        api_calls=api_calls,
    )

    season = _as_int(data.get("season"), now.year) or now.year
    season_label = str(
        data.get("season_label")
        or f"{season}/{str(season + 1)[-2:]}"
    )
    as_of = str(data.get("as_of") or today)

    try:
        # ---- players ----------------------------------------------------
        existing_players_rows = {
            int(row["id"]): dict(row)
            for row in conn.execute("SELECT * FROM players")
        }
        existing_player_slugs = {
            int(row["id"]): str(row["slug"]) for row in existing_players_rows.values()
        }
        taken_slugs = set(existing_player_slugs.values())
        players: dict[int, Player] = {}
        for index, item in enumerate(data["players"]):
            player_id = int(item["id"])
            existing = existing_players_rows.get(player_id)
            if existing is not None:
                slug = str(existing["slug"])
            else:
                base = str(item.get("slug") or "")
                slug = _unique_slug(
                    base or _player_display(item), taken_slugs, f"player-{player_id}"
                )
            taken_slugs.add(slug)
            player = _player_from_item(
                item, slug=slug, now_iso=now_iso, existing=existing
            )
            players[player_id] = player
            if preserve_existing_players and existing is not None:
                continue
            conn.execute(
                """
                INSERT INTO players (
                    id, slug, first_name, middle_name, last_name, full_name,
                    display_name, name_zh, nationality, country_code, born, died,
                    first_season_as_pro, last_season_as_pro, num_ranking_titles,
                    num_maximums, highest_rank, wikipedia_url, bio_page, photo_url,
                    updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    slug = excluded.slug,
                    first_name = excluded.first_name,
                    middle_name = excluded.middle_name,
                    last_name = excluded.last_name,
                    full_name = excluded.full_name,
                    display_name = excluded.display_name,
                    name_zh = excluded.name_zh,
                    nationality = excluded.nationality,
                    country_code = excluded.country_code,
                    born = excluded.born,
                    died = excluded.died,
                    first_season_as_pro = excluded.first_season_as_pro,
                    last_season_as_pro = excluded.last_season_as_pro,
                    num_ranking_titles = excluded.num_ranking_titles,
                    num_maximums = excluded.num_maximums,
                    highest_rank = excluded.highest_rank,
                    wikipedia_url = excluded.wikipedia_url,
                    bio_page = excluded.bio_page,
                    photo_url = excluded.photo_url,
                    updated_at = excluded.updated_at
                """,
                (
                    player.id,
                    player.slug,
                    player.first_name,
                    player.middle_name,
                    player.last_name,
                    player.full_name,
                    player.display_name,
                    player.name_zh,
                    player.nationality,
                    player.country_code,
                    player.born,
                    player.died,
                    player.first_season_as_pro,
                    player.last_season_as_pro,
                    player.num_ranking_titles,
                    player.num_maximums,
                    player.highest_rank,
                    player.wikipedia_url,
                    player.bio_page,
                    player.photo_url,
                    player.updated_at,
                ),
            )
        stats.players = len(players)

        # ---- events -----------------------------------------------------
        existing_event_rows = {
            int(row["id"]): dict(row) for row in conn.execute("SELECT * FROM events")
        }
        existing_event_slugs = {
            int(row["id"]): str(row["slug"]) for row in existing_event_rows.values()
        }
        taken_event_slugs = set(existing_event_slugs.values())
        events: dict[int, Event] = {}
        raw_events: dict[int, Mapping[str, Any]] = {}
        for index, item in enumerate(data["events"]):
            event_id = int(item["id"])
            existing = existing_event_rows.get(event_id)
            if existing is not None:
                slug = str(existing["slug"])
            else:
                base = str(item.get("slug") or "")
                slug = _unique_slug(
                    base or f"{item.get('season', season)} {item.get('name', '')}",
                    taken_event_slugs,
                    f"event-{event_id}",
                )
            taken_event_slugs.add(slug)
            champion = item.get("defending_champion")
            champion_id = _as_int(champion)
            if champion_id and champion_id in players:
                champion = players[champion_id].name
            event = _event_from_item(
                item,
                slug=slug,
                season=season,
                now_iso=now_iso,
                existing=existing,
            )
            if champion is not None and champion != "":
                event = replace(event, defending_champion=str(champion))
            events[event_id] = event
            raw_events[event_id] = item
            conn.execute(
                """
                INSERT INTO events (
                    id, slug, name, short_name, name_zh, season, start_date,
                    end_date, venue, city, country, type, ranking_type, format,
                    num_competitors, num_upcoming, num_active, num_results,
                    defending_champion, previous_edition, tour, url, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    slug = excluded.slug,
                    name = excluded.name,
                    short_name = excluded.short_name,
                    name_zh = excluded.name_zh,
                    season = excluded.season,
                    start_date = excluded.start_date,
                    end_date = excluded.end_date,
                    venue = excluded.venue,
                    city = excluded.city,
                    country = excluded.country,
                    type = excluded.type,
                    ranking_type = excluded.ranking_type,
                    format = excluded.format,
                    num_competitors = excluded.num_competitors,
                    num_upcoming = excluded.num_upcoming,
                    num_active = excluded.num_active,
                    num_results = excluded.num_results,
                    defending_champion = excluded.defending_champion,
                    previous_edition = excluded.previous_edition,
                    tour = excluded.tour,
                    url = excluded.url,
                    updated_at = excluded.updated_at
                """,
                (
                    event.id,
                    event.slug,
                    event.name,
                    event.short_name,
                    event.name_zh,
                    event.season,
                    event.start_date,
                    event.end_date,
                    event.venue,
                    event.city,
                    event.country,
                    event.type,
                    event.ranking_type,
                    event.format,
                    event.num_competitors,
                    event.num_upcoming,
                    event.num_active,
                    event.num_results,
                    event.defending_champion,
                    event.previous_edition,
                    event.tour,
                    event.url,
                    event.updated_at,
                ),
            )
        stats.events = len(events)

        # ---- rounds -----------------------------------------------------
        existing_round_rows = {
            (int(row["event_id"]), int(row["round"])): dict(row)
            for row in conn.execute("SELECT * FROM rounds")
        }
        rounds: dict[tuple[int, int], RoundInfo] = {}
        for event_id, event in events.items():
            declared = raw_events[event_id].get("rounds") or []
            by_number = {
                int(round_item["round"]): round_item for round_item in declared
            }
            # A round declared only by a match is still renderable; create a
            # fallback row instead of hiding the match from pages/ICS.
            for match_item in data["matches"]:
                if int(match_item["event_id"]) == event_id:
                    by_number.setdefault(int(match_item["round"]), {})
            for round_no, round_item in sorted(by_number.items()):
                existing = existing_round_rows.get((event_id, round_no))
                info = _round_from_item(
                    round_item if isinstance(round_item, Mapping) else {},
                    event_id=event_id,
                    round_no=round_no,
                    existing=existing,
                )
                rounds[(event_id, round_no)] = info
                conn.execute(
                    """
                    INSERT INTO rounds (
                        event_id, round, name, main_event, distance, num_left,
                        num_matches, money, currency, points, value_type
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(event_id, round) DO UPDATE SET
                        name = excluded.name,
                        main_event = excluded.main_event,
                        distance = excluded.distance,
                        num_left = excluded.num_left,
                        num_matches = excluded.num_matches,
                        money = excluded.money,
                        currency = excluded.currency,
                        points = excluded.points,
                        value_type = excluded.value_type
                    """,
                    (
                        info.event_id,
                        info.round,
                        info.name,
                        info.main_event,
                        info.distance,
                        info.num_left,
                        info.num_matches,
                        info.money,
                        info.currency,
                        info.points,
                        info.value_type,
                    ),
                )
        stats.rounds = len(rounds)

        # ---- rankings ---------------------------------------------------
        ranking_items: dict[int, Mapping[str, Any]] = {}
        for item in data["players"]:
            ranking = item.get("ranking")
            if isinstance(ranking, Mapping):
                ranking_items[int(item["id"])] = ranking
        for item in data.get("rankings") or []:
            if isinstance(item, Mapping):
                player_id = _as_int(item.get("player_id"))
                if player_id:
                    ranking_items[player_id] = item
        for player_id, ranking in ranking_items.items():
            if player_id not in players:
                continue
            position = _as_int(ranking.get("position"))
            points = _as_float(_non_empty(ranking.get("points"), ranking.get("sum_value")))
            if position is None and points is None:
                continue
            captured_on = str(
                _non_empty(ranking.get("captured_on"), ranking.get("as_of"), as_of)
            )
            ranking_type = str(ranking.get("ranking_type") or "MoneyRankings")
            conn.execute(
                """
                INSERT INTO rankings_history (
                    player_id, captured_on, ranking_type, position, sum_value
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(player_id, captured_on, ranking_type) DO UPDATE SET
                    position = excluded.position,
                    sum_value = excluded.sum_value
                """,
                (player_id, captured_on, ranking_type, position, points),
            )
            stats.rankings += 1

        # ---- matches ----------------------------------------------------
        seen_ids: dict[int, set[int]] = {event_id: set() for event_id in events}
        for item in data["matches"]:
            event = events[int(item["event_id"])]
            round_no = int(item["round"])
            match_no = int(item["match_no"])
            round_info = rounds.get((event.id, round_no))
            existing_row = conn.execute(
                "SELECT * FROM matches WHERE event_id = ? AND round = ? AND match_no = ?",
                (event.id, round_no, match_no),
            ).fetchone()
            existing = dict(existing_row) if existing_row is not None else None
            uid = str(existing["uid"]) if existing else ics.make_uid(
                event.slug, round_no, match_no
            )
            sequence = int(existing["sequence"]) if existing else 0
            last_modified = str(existing["last_modified"]) if existing else now_iso
            first_seen = str(existing["first_seen_at"]) if existing else now_iso
            match = _match_from_item(
                item,
                context_event=event,
                uid=uid,
                sequence=sequence,
                last_modified=last_modified,
                first_seen_at=first_seen,
                now_iso=now_iso,
            )
            context = MatchContext(
                match=match,
                event=event,
                round_info=round_info,
                player1=players.get(match.player1_id),
                player2=players.get(match.player2_id),
            )
            fingerprint = ics.record_fingerprint(context)
            match = replace(match, content_hash=fingerprint)

            if existing is None:
                cursor = conn.execute(
                    """
                    INSERT INTO matches (
                        event_id, round, match_no, player1_id, player2_id,
                        score1, score2, winner_id, status, table_no, walkover1,
                        walkover2, estimated, scheduled_at, started_at, ended_at,
                        note, extended_note, details_url, live_url, content_hash,
                        sequence, uid, last_modified, is_deleted, first_seen_at,
                        last_seen_at, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    _match_values(match, is_deleted=0),
                )
                match_id = int(cursor.lastrowid)
                stats.matches_inserted += 1
            else:
                match_id = int(existing["id"])
                old_hash = str(existing["content_hash"])
                was_deleted = bool(existing["is_deleted"])
                if old_hash == fingerprint:
                    if was_deleted:
                        stats.matches_restored += 1
                    else:
                        stats.matches_unchanged += 1
                    # Keep the old sequence and last_modified on purpose.
                else:
                    sequence = int(existing["sequence"]) + 1
                    last_modified = now_iso
                    match = replace(
                        match, sequence=sequence, last_modified=last_modified
                    )
                    stats.matches_updated += 1
                    stats.sequences_bumped += 1
                    if was_deleted:
                        stats.matches_restored += 1
                conn.execute(
                    """
                    UPDATE matches SET
                        player1_id = ?, player2_id = ?, score1 = ?, score2 = ?,
                        winner_id = ?, status = ?, table_no = ?, walkover1 = ?,
                        walkover2 = ?, estimated = ?, scheduled_at = ?,
                        started_at = ?, ended_at = ?, note = ?, extended_note = ?,
                        details_url = ?, live_url = ?, content_hash = ?,
                        sequence = ?, last_modified = ?, is_deleted = 0,
                        last_seen_at = ?, fetched_at = ?
                    WHERE id = ?
                    """,
                    (
                        match.player1_id,
                        match.player2_id,
                        match.score1,
                        match.score2,
                        match.winner_id,
                        match.status,
                        match.table_no,
                        int(match.walkover1),
                        int(match.walkover2),
                        int(match.estimated),
                        match.scheduled_at or None,
                        match.started_at or None,
                        match.ended_at or None,
                        match.note,
                        match.extended_note,
                        match.details_url,
                        match.live_url,
                        match.content_hash,
                        match.sequence,
                        match.last_modified,
                        now_iso,
                        now_iso,
                        match_id,
                    ),
                )
            seen_ids.setdefault(event.id, set()).add(match_id)

        # ---- tombstone matches missing from a fully-ingested event -------
        for event_id, seen in seen_ids.items():
            rows = conn.execute(
                "SELECT id FROM matches WHERE event_id = ? AND is_deleted = 0",
                (event_id,),
            ).fetchall()
            for row in rows:
                if int(row["id"]) in seen:
                    continue
                conn.execute(
                    "UPDATE matches SET is_deleted = 1 WHERE id = ?", (int(row["id"]),)
                )
                stats.matches_deleted += 1

        # ---- metadata ---------------------------------------------------
        db.set_meta(conn, "last_ingest_at", now_iso)
        db.set_meta(conn, "source", source)
        db.set_meta(conn, "season", season)
        db.set_meta(conn, "season_label", season_label)
        db.set_meta(conn, "as_of", as_of)
        if data.get("generated_at"):
            db.set_meta(conn, "source_generated_at", str(data["generated_at"]))
        db.set_meta(conn, "match_count", conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0])

        stats.finished_at = utc_now_iso()
        db.record_sync_run(
            conn,
            job="ingest",
            target=target,
            source=source,
            started_at=stats.started_at,
            ended_at=stats.finished_at,
            ok_count=stats.matches_inserted + stats.matches_updated + stats.matches_unchanged,
            api_calls=api_calls,
            commit=False,
        )
        conn.commit()
        return stats
    except Exception:
        conn.rollback()
        raise


def _match_values(match: Match, *, is_deleted: int) -> tuple:
    return (
        match.event_id,
        match.round,
        match.match_no,
        match.player1_id,
        match.player2_id,
        match.score1,
        match.score2,
        match.winner_id,
        match.status,
        match.table_no,
        int(match.walkover1),
        int(match.walkover2),
        int(match.estimated),
        match.scheduled_at or None,
        match.started_at or None,
        match.ended_at or None,
        match.note,
        match.extended_note,
        match.details_url,
        match.live_url,
        match.content_hash,
        match.sequence,
        match.uid,
        match.last_modified,
        int(is_deleted),
        match.first_seen_at,
        match.last_seen_at,
        match.fetched_at,
    )


# ---------------------------------------------------------------------------
# Cross-process rate gate
# ---------------------------------------------------------------------------
try:  # POSIX only; the production host is Linux.
    import fcntl  # type: ignore
except ImportError:  # pragma: no cover - non-POSIX development shells
    fcntl = None  # type: ignore


def acquire_gate_slot(
    gate_path: str | Path,
    *,
    interval: float,
    clock: Callable[[], float] = time.time,
    sleeper: Callable[[float], None] = time.sleep,
) -> float:
    """Reserve the next request slot in a cross-process gate file.

    The lock is held while sleeping: two processes that point at the same file
    must serialise, not each observe the same old timestamp and fire together.
    Returns the number of seconds slept.  ``interval`` is clamped to the
    30-second upstream-safe floor.
    """
    if fcntl is None:  # pragma: no cover - non-POSIX development shells
        raise RuntimeError(
            "cross-process rate gate requires POSIX fcntl; live mode is "
            "not supported on this platform"
        )
    interval = max(float(interval), MIN_INTERVAL_SECONDS)
    requested_wait = 0.0
    path = Path(gate_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+", encoding="ascii") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            raw = handle.read().strip()
            try:
                next_allowed = float(raw) if raw else 0.0
            except ValueError:
                next_allowed = 0.0
            now = clock()
            requested_wait = max(0.0, next_allowed - now)
            if requested_wait > 0:
                sleeper(requested_wait)
                now = max(clock(), now + requested_wait)
            handle.seek(0)
            handle.truncate()
            handle.write(f"{now + interval:.6f}")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return requested_wait


class RateLimiter:
    """Cross-process gate: file lock + timestamp + per-round request budget.

    The lock is held while sleeping.  That is intentional: two processes trying
    to call upstream at once must serialise, not each observe the same old
    timestamp and fire together.
    """

    def __init__(
        self,
        gate_path: str | Path | None = None,
        *,
        interval: float = MIN_INTERVAL_SECONDS,
        max_requests: int = MAX_REQUESTS_PER_ROUND,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
    ):
        self.gate_path = Path(
            gate_path or os.environ.get("SNOOKER_GATE_PATH", DEFAULT_GATE_PATH)
        )
        # Never allow the gate below the upstream-safe interval.
        self.interval = max(float(interval), MIN_INTERVAL_SECONDS)
        self.max_requests = max(1, min(int(max_requests), MAX_REQUESTS_PER_ROUND))
        self.clock = clock
        self.sleeper = sleeper
        self._used = 0
        self._lock = threading.Lock()

    @property
    def used(self) -> int:
        with self._lock:
            return self._used

    @property
    def remaining(self) -> int:
        with self._lock:
            return max(0, self.max_requests - self._used)

    def reset_round(self) -> None:
        """Only for tests / a brand-new sync round (never mid-round)."""
        with self._lock:
            self._used = 0

    def acquire(self) -> float:
        """Wait for a slot and consume it.  Returns the requested wait time."""
        with self._lock:
            if self._used >= self.max_requests:
                raise RateLimitExceeded(
                    f"live request budget exhausted: {self.max_requests} request(s) "
                    "per round; wait for a later round"
                )
            self._used += 1

        try:
            requested_wait = acquire_gate_slot(
                self.gate_path,
                interval=self.interval,
                clock=self.clock,
                sleeper=self.sleeper,
            )
        except Exception:
            with self._lock:
                self._used -= 1
            raise
        return requested_wait


# ---------------------------------------------------------------------------
# Live adapter (emergency only)
# ---------------------------------------------------------------------------
ROUND_NAMES = {
    1: "Round 1",
    2: "Round 2",
    3: "Round 3",
    4: "Round 4",
    5: "Round 5",
    6: "Round 6",
    7: "Round 1",
    8: "Round 2",
    9: "Round 3",
    10: "Round 4",
    11: "Round 5",
    12: "Round 6",
    13: "Quarter-final",
    14: "Semi-final",
    15: "Final",
    16: "Wildcard",
    17: "Champion",
    18: "Third place",
    19: "Round robin",
    20: "Qualifier",
    21: "Qualifier",
}


def _http_get_json(
    params: Mapping[str, Any], requested_by: str, *, timeout: float = 20.0
) -> Any:
    url = f"{API_ROOT}?{urlencode(params)}"
    request = Request(
        url,
        headers={
            "X-Requested-By": requested_by,
            "Accept": "application/json",
            "User-Agent": "snooker-almanac/0.1 (emergency live sync)",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            content_type = (response.headers.get("Content-Type") or "").lower()
            body = response.read()
            if "json" not in content_type:
                raise UpstreamError(
                    f"upstream returned {content_type or 'unknown content type'} "
                    f"for {url}; expected JSON"
                )
    except HTTPError as exc:
        raise UpstreamError(
            f"upstream HTTP {exc.code} for {url}", status=int(exc.code)
        ) from exc
    except URLError as exc:
        raise UpstreamError(f"upstream request failed for {url}: {exc.reason}") from exc
    try:
        return json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpstreamError(f"upstream returned invalid JSON for {url}") from exc


def snapshot_from_live(
    season: int,
    event_raw: Mapping[str, Any],
    match_rows: Iterable[Mapping[str, Any]],
    *,
    allow_empty_matches: bool = False,
) -> dict[str, Any]:
    """Build a one-event snapshot from a ``t=6`` match payload.

    Shared by :class:`LiveAdapter` (emergency one-event sync, which refuses an
    empty event) and :class:`almanac.ingest_season.SeasonAdapter` (full-season
    ingest, which keeps events that legitimately have no scheduled matches).
    """
    event_id = _as_int(event_raw.get("ID"), 0) or 0
    event_name = str(event_raw.get("Name") or f"Event {event_id}")
    season_label = f"{season}/{str(season + 1)[-2:]}"

    seen_players: dict[int, dict[str, Any]] = {}
    rounds: dict[int, dict[str, Any]] = {}
    used_numbers: dict[int, set[int]] = {}
    matches: list[dict[str, Any]] = []

    ordered = sorted(
        match_rows,
        key=lambda item: (
            _as_int(item.get("Round"), 0) or 0,
            _as_int(item.get("Number"), 0) or 0,
            _as_int(item.get("ID"), 0) or 0,
        ),
    )
    for item in ordered:
        round_no = _as_int(item.get("Round"), 0) or 0
        if round_no <= 0:
            continue
        raw_number = _as_int(item.get("Number"), 0) or 0
        used = used_numbers.setdefault(round_no, set())
        match_no = raw_number
        if match_no <= 0 or match_no in used:
            match_no = max(used, default=0) + 1
        used.add(match_no)
        rounds.setdefault(
            round_no,
            {
                "round": round_no,
                "name": ROUND_NAMES.get(round_no, f"Round {round_no}"),
                "main_event": 1,
                "distance": None,
                "num_matches": 0,
            },
        )
        rounds[round_no]["num_matches"] += 1

        player1_id = _as_int(item.get("Player1ID"), 0) or 0
        player2_id = _as_int(item.get("Player2ID"), 0) or 0
        # Some upstream rows temporarily duplicate a player (draw/placeholder
        # glitch).  A same-player match cannot be a valid VEVENT; skip that
        # row, not the whole event.
        if player1_id > 0 and player1_id == player2_id:
            continue
        for player_id in (player1_id, player2_id):
            if player_id > 0 and player_id not in seen_players:
                seen_players[player_id] = {
                    "id": player_id,
                    "display_name": f"Player {player_id}",
                    "slug": f"player-{player_id}",
                    "placeholder": True,
                }

        start_raw = _non_empty(item.get("StartDate"), item.get("ScheduledDate"))
        end_raw = item.get("EndDate")
        scheduled_raw = _non_empty(item.get("ScheduledDate"), item.get("StartDate"))
        started_raw = item.get("StartDate")
        if not start_raw:
            # A match with no time cannot become a VEVENT; skip it rather
            # than fabricating a date.
            continue
        matches.append(
            {
                "event_id": event_id,
                "round": round_no,
                "match_no": match_no,
                "player1_id": player1_id,
                "player2_id": player2_id,
                "score1": _as_int(item.get("Score1"), 0) or 0,
                "score2": _as_int(item.get("Score2"), 0) or 0,
                "winner_id": _as_int(item.get("WinnerID"), 0) or 0,
                "status": _as_int(item.get("Status"), 0) or 0,
                "table_no": _as_int(item.get("TableNo"), 0) or 0,
                "walkover1": _as_bool(item.get("Walkover1")),
                "walkover2": _as_bool(item.get("Walkover2")),
                "estimated": _as_bool(item.get("Estimated")),
                "scheduled_at": _normalise_time(scheduled_raw),
                "started_at": _normalise_time(started_raw),
                "ended_at": _normalise_time(end_raw),
                "note": str(item.get("Note") or ""),
                "extended_note": str(item.get("ExtendedNote") or ""),
                "details_url": str(item.get("DetailsUrl") or ""),
                "live_url": str(item.get("LiveUrl") or ""),
            }
        )

    if not matches and not allow_empty_matches:
        raise UpstreamError(
            f"event {event_id} returned no matches with a usable time"
        )

    raw_rounds = [rounds[key] for key in sorted(rounds)]
    event = {
        "id": event_id,
        "slug": f"{season}-{slugify(event_name) or f'event-{event_id}'}",
        "name": event_name,
        "short_name": str(event_raw.get("ShortName") or ""),
        "season": season,
        "start_date": str(event_raw.get("StartDate") or ""),
        "end_date": str(event_raw.get("EndDate") or ""),
        "venue": str(event_raw.get("Venue") or ""),
        "city": str(event_raw.get("City") or ""),
        "country": str(event_raw.get("Country") or ""),
        "type": str(event_raw.get("Type") or ""),
        "ranking_type": str(event_raw.get("RankingType") or ""),
        "format": str(event_raw.get("Format") or ""),
        "num_competitors": _as_int(event_raw.get("NumCompetitors")),
        "num_upcoming": _as_int(event_raw.get("NumUpcoming")),
        "num_active": _as_int(event_raw.get("NumActive")),
        "num_results": _as_int(event_raw.get("NumResults")),
        "defending_champion": event_raw.get("DefendingChampion") or "",
        "previous_edition": _as_int(event_raw.get("PreviousEdition")),
        "tour": str(event_raw.get("Tour") or ""),
        "url": str(event_raw.get("Url") or ""),
        "rounds": raw_rounds,
    }
    return {
        "schema_version": 1,
        "source": "snooker.org",
        "season": season,
        "season_label": season_label,
        "as_of": utc_now().date().isoformat(),
        "generated_at": utc_now_iso(),
        "players": list(seen_players.values()),
        "events": [event],
        "matches": matches,
    }


class LiveAdapter:
    """Minimal snooker.org adapter: season event list + one event's matches.

    It deliberately does not fetch player profiles or round metadata: that
    would double the request count.  Unknown players become placeholders only
    if they are not already in the local database.
    """

    def __init__(
        self,
        *,
        requested_by: str | None = None,
        limiter: RateLimiter | None = None,
        fetch_json: Callable[..., Any] | None = None,
    ):
        if os.environ.get("SNOOKER_LIVE") != "1":
            raise LiveDisabledError(
                "live mode is disabled by default. snooker.org allows about "
                "2 requests/minute and the production calendar already uses that "
                "quota. Set SNOOKER_LIVE=1 and pass --live only for an emergency "
                "one-event sync."
            )
        header = (requested_by or os.environ.get("SNOOKER_REQUESTED_BY") or "").strip()
        if not header:
            raise LiveDisabledError(
                "SNOOKER_REQUESTED_BY is required in live mode; use the approved "
                "value, never an invented one"
            )
        self.requested_by = header
        self.limiter = limiter or RateLimiter()
        self._fetch_json = fetch_json or _http_get_json

    @property
    def api_calls(self) -> int:
        return self.limiter.used

    def _request(self, params: Mapping[str, Any]) -> Any:
        last_error: Exception | None = None
        for attempt in range(2):
            if attempt and self.limiter.remaining <= 0:
                break
            self.limiter.acquire()
            try:
                return self._fetch_json(params, self.requested_by)
            except UpstreamError as exc:
                last_error = exc
                if exc.status is not None and exc.status < 500:
                    break
                if attempt == 0 and self.limiter.remaining > 0:
                    continue
                break
            except (TimeoutError, ConnectionError, OSError) as exc:
                last_error = exc
                if attempt == 0 and self.limiter.remaining > 0:
                    continue
                break
        raise UpstreamError(f"live request failed after retries: {last_error}") from last_error

    def fetch_season_events(self, season: int) -> list[dict[str, Any]]:
        payload = self._request({"t": 5, "s": int(season)})
        if not isinstance(payload, list):
            raise UpstreamError("season events response was not a JSON list")
        return [item for item in payload if isinstance(item, Mapping)]

    def fetch_event_matches(self, event_id: int) -> list[dict[str, Any]]:
        payload = self._request({"t": 6, "e": int(event_id)})
        if not isinstance(payload, list):
            raise UpstreamError("event matches response was not a JSON list")
        return [item for item in payload if isinstance(item, Mapping)]

    def _pick_event(
        self, events: list[Mapping[str, Any]], event_id: int | None
    ) -> Mapping[str, Any] | None:
        if event_id is not None:
            for item in events:
                if _as_int(item.get("ID")) == event_id:
                    return item
            return None
        active = [
            item for item in events if (_as_int(item.get("NumActive"), 0) or 0) > 0
        ]
        if active:
            return active[0]
        upcoming = [
            item for item in events if (_as_int(item.get("NumUpcoming"), 0) or 0) > 0
        ]
        if upcoming:
            return upcoming[0]
        return events[0] if events else None

    def sync_round(
        self, *, season: int, event_id: int | None = None
    ) -> dict[str, Any]:
        """Fetch one event in at most two upstream requests."""
        events = self.fetch_season_events(season)
        chosen = self._pick_event(events, event_id)
        if chosen is None:
            raise UpstreamError(
                f"event {event_id} was not found in season {season} events"
            )
        matches = self.fetch_event_matches(int(chosen["ID"]))
        return self._snapshot_from_live(season, chosen, matches)

    def _snapshot_from_live(
        self,
        season: int,
        event_raw: Mapping[str, Any],
        match_rows: list[Mapping[str, Any]],
    ) -> dict[str, Any]:
        return snapshot_from_live(season, event_raw, match_rows)


__all__ = [
    "API_ROOT",
    "DEFAULT_GATE_PATH",
    "IngestStats",
    "LiveAdapter",
    "LiveDisabledError",
    "MAX_REQUESTS_PER_ROUND",
    "MIN_INTERVAL_SECONDS",
    "RateLimitExceeded",
    "RateLimiter",
    "SnapshotError",
    "UpstreamError",
    "acquire_gate_slot",
    "ingest_snapshot",
    "load_fixture",
    "snapshot_from_live",
    "validate_snapshot",
]
