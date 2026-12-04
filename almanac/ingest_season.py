"""Full-season snooker.org ingest (manual, quota-bound).

The emergency :class:`almanac.snapshot.LiveAdapter` fetches **one** event in at
most two requests.  Rebuilding a whole season needs ``1 + N`` requests (one
season event list plus one match list per event), which at ~2 requests/minute
is a 40+ minute manual operation rather than a poller.

This module provides the pieces for that operation:

* :class:`SeasonRateLimiter` — a cross-process ``flock`` gate with a 31 s
  default interval (never below 30 s) and a 500-request budget per run.
* :class:`SeasonAdapter` — fetches ``t=5`` and ``t=6``, builds one snapshot per
  event with the same code path as the emergency adapter
  (:func:`almanac.snapshot.snapshot_from_live`), then merges them.
* :func:`load_seed_players` — reads known profiles from an existing snapshot so
  a live season document does not replace real names with ``Player {id}``
  placeholders.

It deliberately does **not** call the network when a ``fetch_json`` function is
injected, which is how every test exercises it.  Real calls are additionally
guarded by the CLI (``--live`` + ``SNOOKER_LIVE=1`` + ``SNOOKER_REQUESTED_BY``).
"""
from __future__ import annotations

import copy
import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from . import snapshot
from .models import utc_now, utc_now_iso

DEFAULT_INTERVAL_SECONDS = 31.0
DEFAULT_MAX_REQUESTS = 500

# Share the emergency gate by default: both paths hit the same upstream IP and
# must not each believe they own the full allowance.
DEFAULT_GATE_PATH = snapshot.DEFAULT_GATE_PATH


class SeasonIngestError(RuntimeError):
    """The season could not produce a usable snapshot."""


class SeasonRateLimiter:
    """Cross-process request gate with a large, bounded budget.

    Unlike :class:`almanac.snapshot.RateLimiter` (2 requests per live round),
    this gate is sized for a whole season.  The interval floor is the same
    30 seconds; the default 31 seconds keeps a full run at just under
    two requests per minute.

    The lock is held while sleeping so two processes sharing the gate file
    serialise instead of both firing at the old timestamp.
    """

    def __init__(
        self,
        gate_path: str | Path | None = None,
        *,
        interval: float = DEFAULT_INTERVAL_SECONDS,
        max_requests: int = DEFAULT_MAX_REQUESTS,
        clock: Callable[[], float] = time.time,
        sleeper: Callable[[float], None] = time.sleep,
    ):
        self.gate_path = Path(
            gate_path or os.environ.get("SNOOKER_GATE_PATH", DEFAULT_GATE_PATH)
        )
        # Callers may slow the gate down, never speed it up past the floor.
        self.interval = max(float(interval), snapshot.MIN_INTERVAL_SECONDS)
        self.max_requests = max(1, int(max_requests))
        self.clock = clock
        self.sleeper = sleeper
        self._used = 0

    @property
    def used(self) -> int:
        return self._used

    @property
    def remaining(self) -> int:
        return max(0, self.max_requests - self._used)

    def acquire(self) -> float:
        """Wait for a slot and consume it.  Returns the requested wait time."""
        if self._used >= self.max_requests:
            raise snapshot.RateLimitExceeded(
                f"season request budget exhausted: {self.max_requests} request(s) "
                "per run; split the run with --event-id or raise --max-requests "
                "only after checking the upstream allowance"
            )
        self._used += 1
        try:
            return snapshot.acquire_gate_slot(
                self.gate_path,
                interval=self.interval,
                clock=self.clock,
                sleeper=self.sleeper,
            )
        except Exception:
            self._used -= 1
            raise


def load_seed_players(path: str | Path) -> dict[int, dict[str, Any]]:
    """Load player profiles from an existing snapshot, keyed by id.

    Seed data is data, not a banner: placeholders are stripped because a seeded
    profile is real.  Malformed entries fail loudly before any network request.
    """
    data = snapshot.load_fixture(path)
    players = data.get("players")
    if not isinstance(players, list):
        raise snapshot.SnapshotError(["seed snapshot must contain a players list"])

    seed: dict[int, dict[str, Any]] = {}
    errors: list[str] = []
    for index, item in enumerate(players):
        where = f"seed players[{index}]"
        if not isinstance(item, Mapping):
            errors.append(f"{where} must be an object")
            continue
        try:
            player_id = int(item.get("id"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            errors.append(f"{where}.id must be a positive integer")
            continue
        if player_id <= 0:
            errors.append(f"{where}.id must be a positive integer")
            continue
        if player_id in seed:
            errors.append(f"{where}.id {player_id} is duplicated")
            continue
        if not any(
            str(item.get(key) or "").strip()
            for key in ("display_name", "full_name", "first_name", "last_name")
        ):
            errors.append(f"{where} needs a player name")
            continue
        profile = copy.deepcopy(dict(item))
        profile.pop("placeholder", None)
        profile["id"] = player_id
        seed[player_id] = profile
    if errors:
        raise snapshot.SnapshotError(errors)
    return seed


def _event_id(item: Mapping[str, Any]) -> int:
    value = snapshot._as_int(item.get("ID"))
    return int(value) if value and value > 0 else 0


def _normalise_seed(
    seed_players: Mapping[int, Mapping[str, Any]] | Iterable[Mapping[str, Any]] | None,
) -> dict[int, dict[str, Any]]:
    if seed_players is None:
        return {}
    items: Iterable[tuple[int | None, Mapping[str, Any]]]
    if isinstance(seed_players, Mapping):
        items = [(_as_key(key), value) for key, value in seed_players.items()]
    else:
        items = [(None, item) for item in seed_players]
    seed: dict[int, dict[str, Any]] = {}
    for fallback_id, item in items:
        if not isinstance(item, Mapping):
            raise ValueError("seed_players entries must be mappings")
        raw_id = item.get("id", fallback_id)
        try:
            player_id = int(raw_id)  # type: ignore[arg-type]
        except (TypeError, ValueError) as exc:
            raise ValueError("seed_players entries need a positive integer id") from exc
        if player_id <= 0:
            raise ValueError("seed_players entries need a positive integer id")
        profile = copy.deepcopy(dict(item))
        profile.pop("placeholder", None)
        profile["id"] = player_id
        seed[player_id] = profile
    return seed


def _as_key(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _checkpoint_path(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    return directory / name


def _load_checkpoint(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_checkpoint(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


class SeasonAdapter:
    """Fetch a season's events and matches with a bounded request budget.

    ``fetch_json`` is injected in tests.  When it is omitted, constructing the
    adapter requires ``SNOOKER_LIVE=1`` so importing this module (or a future
    accidental call site) cannot start real traffic on its own.
    """

    def __init__(
        self,
        *,
        requested_by: str | None = None,
        limiter: SeasonRateLimiter | None = None,
        fetch_json: Callable[..., Any] | None = None,
        seed_players: (
            Mapping[int, Mapping[str, Any]] | Iterable[Mapping[str, Any]] | None
        ) = None,
    ):
        header = (requested_by or os.environ.get("SNOOKER_REQUESTED_BY") or "").strip()
        if not header:
            raise snapshot.LiveDisabledError(
                "SNOOKER_REQUESTED_BY is required for season ingest; use the "
                "approved value, never an invented one"
            )
        if fetch_json is None and os.environ.get("SNOOKER_LIVE") != "1":
            raise snapshot.LiveDisabledError(
                "season ingest is disabled by default. Set SNOOKER_LIVE=1 and "
                "pass --live only for a manual, quota-scheduled run; tests must "
                "inject fetch_json."
            )
        self.requested_by = header
        self.limiter = limiter or SeasonRateLimiter()
        self._fetch_json = fetch_json or snapshot._http_get_json
        self.seed_players = _normalise_seed(seed_players)
        self.requests: list[dict[str, Any]] = []
        self.errors: list[dict[str, Any]] = []

    @property
    def api_calls(self) -> int:
        return len(self.requests)

    def _request(self, params: Mapping[str, Any], *, purpose: str) -> Any:
        self.limiter.acquire()
        # Record the attempt before the call: a failed request still spent a
        # slot in the upstream allowance.
        self.requests.append({**params, "purpose": purpose})
        return self._fetch_json(dict(params), self.requested_by)

    def fetch_events(self, season: int) -> list[dict[str, Any]]:
        payload = self._request(
            {"t": 5, "s": int(season)}, purpose="season_events"
        )
        if not isinstance(payload, list):
            raise snapshot.UpstreamError("season events response was not a JSON list")
        return [dict(item) for item in payload if isinstance(item, Mapping)]

    def fetch_matches(self, event_id: int) -> list[dict[str, Any]]:
        payload = self._request(
            {"t": 6, "e": int(event_id)}, purpose="event_matches"
        )
        if not isinstance(payload, list):
            raise snapshot.UpstreamError(
                f"event {event_id} matches response was not a JSON list"
            )
        return [dict(item) for item in payload if isinstance(item, Mapping)]

    def fetch_players(self, season: int) -> list[dict[str, Any]]:
        """t=10 professionals + amateurs; two independent requests."""
        rows: list[dict[str, Any]] = []
        seen: set[int] = set()
        for status in ("p", "a"):
            payload = self._request(
                {"t": 10, "st": status, "s": int(season)},
                purpose=f"players_{status}",
            )
            if not isinstance(payload, list):
                raise snapshot.UpstreamError(
                    f"players status={status} response was not a JSON list"
                )
            for item in payload:
                if not isinstance(item, Mapping):
                    continue
                try:
                    player_id = int(item.get("ID") or 0)
                except (TypeError, ValueError):
                    player_id = 0
                if player_id > 0 and player_id in seen:
                    continue
                if player_id > 0:
                    seen.add(player_id)
                rows.append(dict(item))
        return rows

    def fetch_rounds(self, season: int) -> list[dict[str, Any]]:
        payload = self._request(
            {"t": 12, "s": int(season)}, purpose="season_rounds"
        )
        if not isinstance(payload, list):
            raise snapshot.UpstreamError("season rounds response was not a JSON list")
        return [dict(item) for item in payload if isinstance(item, Mapping)]

    def fetch_rankings(
        self, season: int, ranking_type: str = "MoneyRankings"
    ) -> list[dict[str, Any]]:
        payload = self._request(
            {"rt": ranking_type, "s": int(season)}, purpose="season_rankings"
        )
        if not isinstance(payload, list):
            raise snapshot.UpstreamError("rankings response was not a JSON list")
        return [dict(item) for item in payload if isinstance(item, Mapping)]

    def _select_events(
        self,
        raw_events: list[Mapping[str, Any]],
        requested_ids: list[int],
    ) -> tuple[list[Mapping[str, Any]], list[int]]:
        by_id: dict[int, Mapping[str, Any]] = {}
        ordered: list[Mapping[str, Any]] = []
        for item in raw_events:
            event_id = _event_id(item)
            if event_id <= 0:
                self.errors.append(
                    {
                        "phase": "season_events",
                        "error": "season event without a positive ID was skipped",
                    }
                )
                continue
            if event_id in by_id:
                self.errors.append(
                    {
                        "phase": "season_events",
                        "event_id": event_id,
                        "error": "duplicate event ID in season list was skipped",
                    }
                )
                continue
            by_id[event_id] = item
            ordered.append(item)
        if not requested_ids:
            return ordered, []
        wanted = list(dict.fromkeys(requested_ids))
        selected = [by_id[event_id] for event_id in wanted if event_id in by_id]
        missing = [event_id for event_id in wanted if event_id not in by_id]
        return selected, missing

    def fetch_season(
        self,
        season: int,
        *,
        max_events: int | None = None,
        event_ids: Iterable[int] | None = None,
        include_players: bool = False,
        include_rounds: bool = False,
        include_rankings: bool = False,
        strict: bool = False,
        checkpoint_dir: str | Path | None = None,
        progress: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Fetch and merge a season snapshot.

        ``max_events`` bounds a quota-safe smoke run; it is never defaulted to
        the whole season here.  ``event_ids`` restricts the run to named events
        (also useful for filling gaps after a partial run).  Failed events are
        recorded in :attr:`errors` and skipped; if no event succeeds the run
        raises instead of writing a fabricated document.
        """
        season = int(season)
        if season <= 0:
            raise ValueError("season must be a positive integer")
        if max_events is not None:
            max_events = int(max_events)
            if max_events <= 0:
                raise ValueError("max_events must be a positive integer")
        requested_ids = [int(value) for value in (event_ids or [])]
        checkpoint = Path(checkpoint_dir) if checkpoint_dir else None
        if checkpoint is not None:
            checkpoint.mkdir(parents=True, exist_ok=True)

        events_ckpt = (
            _checkpoint_path(checkpoint, "season-events.json")
            if checkpoint is not None
            else None
        )
        cached_events = _load_checkpoint(events_ckpt) if events_ckpt is not None else None
        if isinstance(cached_events, list):
            raw_events = [dict(item) for item in cached_events if isinstance(item, Mapping)]
            if progress:
                progress(f"season {season}: {len(raw_events)} event(s) from checkpoint")
        else:
            try:
                raw_events = self.fetch_events(season)
                if events_ckpt is not None:
                    _write_checkpoint(events_ckpt, raw_events)
            except snapshot.UpstreamError as exc:
                self.errors.append(
                    {
                        "phase": "season_events",
                        "season": season,
                        "error": str(exc),
                        "status": exc.status,
                    }
                )
                raise
        if progress:
            progress(f"season {season}: {len(raw_events)} event(s) listed")

        selected, missing = self._select_events(raw_events, requested_ids)
        for event_id in missing:
            self.errors.append(
                {
                    "phase": "season_events",
                    "event_id": event_id,
                    "error": f"event {event_id} is not in the season event list",
                }
            )
            if progress:
                progress(f"[missing] event {event_id} is not in the season list")
        if max_events is not None:
            selected = selected[:max_events]
        if not selected:
            raise SeasonIngestError(
                f"no events to fetch for season {season} "
                f"({len(missing)} requested ID(s) missing)"
            )

        player_rows: list[dict[str, Any]] = []
        round_rows: list[dict[str, Any]] = []
        ranking_rows: list[dict[str, Any]] = []
        for enabled, fetch, label, target, ckpt_name in (
            (include_players, lambda: self.fetch_players(season), "players", player_rows, "players.json"),
            (include_rounds, lambda: self.fetch_rounds(season), "rounds", round_rows, "rounds.json"),
            (
                include_rankings,
                lambda: self.fetch_rankings(season),
                "rankings",
                ranking_rows,
                "rankings.json",
            ),
        ):
            if not enabled:
                continue
            ckpt = _checkpoint_path(checkpoint, ckpt_name) if checkpoint is not None else None
            cached = _load_checkpoint(ckpt) if ckpt is not None else None
            if isinstance(cached, list):
                target.extend(item for item in cached if isinstance(item, Mapping))
                if progress:
                    progress(f"[{label}] loaded {len(target)} row(s) from checkpoint")
                continue
            try:
                target.extend(fetch())
                if ckpt is not None:
                    _write_checkpoint(ckpt, target)
            except Exception as exc:
                self.errors.append(
                    {
                        "phase": label,
                        "error": str(exc),
                        "status": getattr(exc, "status", None),
                    }
                )
                if strict:
                    raise
                if progress:
                    progress(f"[{label}] unavailable; continuing with fallback")

        documents: list[dict[str, Any]] = []
        total = len(selected)
        for index, event_raw in enumerate(selected, start=1):
            event_id = _event_id(event_raw)
            name = str(event_raw.get("Name") or f"Event {event_id}")
            ckpt = (
                _checkpoint_path(checkpoint, "events") / f"{event_id}.json"
                if checkpoint is not None
                else None
            )
            cached_document = _load_checkpoint(ckpt) if ckpt is not None else None
            if isinstance(cached_document, Mapping) and cached_document.get("matches"):
                if not snapshot.validate_snapshot(dict(cached_document)):
                    documents.append(dict(cached_document))
                    if progress:
                        progress(f"[{index}/{total}] {event_id} {name}: checkpoint")
                    continue
            try:
                match_rows = self.fetch_matches(event_id)
            except snapshot.UpstreamError as exc:
                self.errors.append(
                    {
                        "phase": "event_matches",
                        "event_id": event_id,
                        "name": name,
                        "error": str(exc),
                        "status": exc.status,
                    }
                )
                if progress:
                    progress(f"[{index}/{total}] {event_id} {name}: FAILED ({exc})")
                continue

            document = snapshot.snapshot_from_live(
                season, event_raw, match_rows, allow_empty_matches=True
            )
            if match_rows and not document["matches"]:
                self.errors.append(
                    {
                        "phase": "event_matches",
                        "event_id": event_id,
                        "name": name,
                        "error": "no matches with a usable start time",
                    }
                )
                if progress:
                    progress(
                        f"[{index}/{total}] {event_id} {name}: FAILED "
                        "(no match with a usable time)"
                    )
                continue
            if document["matches"]:
                problems = snapshot.validate_snapshot(document)
                if problems:
                    self.errors.append(
                        {
                            "phase": "event_matches",
                            "event_id": event_id,
                            "name": name,
                            "error": "invalid event snapshot",
                            "details": problems[:5],
                        }
                    )
                    if progress:
                        progress(
                            f"[{index}/{total}] {event_id} {name}: "
                            f"FAILED ({problems[0]})"
                        )
                    continue
            documents.append(document)
            if ckpt is not None:
                _write_checkpoint(ckpt, document)
            if progress:
                progress(
                    f"[{index}/{total}] {event_id} {name}: "
                    f"{len(document['matches'])} match(es)"
                )

        if not documents:
            raise SeasonIngestError(
                f"every selected event failed for season {season}; "
                f"{len(self.errors)} error(s), see the log"
            )
        merged = self._merge_documents(season, documents)
        self._apply_auxiliary(
            merged,
            player_rows=player_rows,
            round_rows=round_rows,
            ranking_rows=ranking_rows,
            ranking_type="MoneyRankings",
        )
        if not merged["matches"]:
            raise SeasonIngestError(
                f"season {season} returned no matches with a usable start time; "
                "refusing to write an empty snapshot"
            )
        problems = snapshot.validate_snapshot(merged)
        if problems:
            raise snapshot.SnapshotError(problems)
        return merged

    def _apply_auxiliary(
        self,
        merged: dict[str, Any],
        *,
        player_rows: list[Mapping[str, Any]],
        round_rows: list[Mapping[str, Any]],
        ranking_rows: list[Mapping[str, Any]],
        ranking_type: str,
    ) -> None:
        """Overlay t=10/t=12/rankings data without inventing missing values."""
        players = {int(item["id"]): item for item in merged["players"]}
        existing_slugs = {str(item.get("slug") or "") for item in players.values()}
        for row in player_rows:
            try:
                player_id = int(row.get("ID") or 0)
            except (TypeError, ValueError):
                continue
            if player_id <= 0:
                continue
            first = str(row.get("FirstName") or "").strip()
            last = str(row.get("LastName") or "").strip()
            display = " ".join(part for part in (first, last) if part)
            display = display or str(row.get("ShortName") or "").strip() or f"Player {player_id}"
            base = re.sub(r"[^a-z0-9]+", "-", display.casefold()).strip("-") or f"player-{player_id}"
            slug = base
            if slug in existing_slugs:
                slug = f"{base}-{player_id}"
            existing_slugs.add(slug)
            profile = players.get(player_id, {})
            profile.update(
                {
                    "id": player_id,
                    "slug": profile.get("slug") or slug,
                    "first_name": first,
                    "last_name": last,
                    "display_name": display,
                    "name_zh": str(profile.get("name_zh") or ""),
                    "nationality": str(row.get("Nationality") or profile.get("nationality") or ""),
                    "country_code": str(profile.get("country_code") or ""),
                    "born": str(row.get("Born") or profile.get("born") or ""),
                    "turned_pro": int(row.get("FirstSeasonAsPro") or profile.get("turned_pro") or 0),
                    "highest_rank": int(profile.get("highest_rank") or 0),
                    "num_ranking_titles": int(row.get("NumRankingTitles") or profile.get("num_ranking_titles") or 0),
                    "num_maximums": int(row.get("NumMaximums") or profile.get("num_maximums") or 0),
                    "wikipedia_url": str(row.get("BioPage") or profile.get("wikipedia_url") or ""),
                }
            )
            players[player_id] = profile

        rounds_by_event: dict[int, dict[int, Mapping[str, Any]]] = {}
        for row in round_rows:
            try:
                event_id = int(row.get("EventID") or 0)
                round_no = int(row.get("Round") or 0)
            except (TypeError, ValueError):
                continue
            if event_id > 0 and round_no > 0:
                rounds_by_event.setdefault(event_id, {})[round_no] = row
        for event in merged["events"]:
            event_id = int(event.get("id") or 0)
            for round_info in event.get("rounds", []):
                row = rounds_by_event.get(event_id, {}).get(int(round_info.get("round") or 0))
                if not row:
                    continue
                round_info["name"] = str(row.get("RoundName") or round_info.get("name") or "")
                round_info["distance"] = int(row.get("Distance") or 0) or None
                round_info["main_event"] = int(row.get("MainEvent") or round_info.get("main_event") or 0)
                round_info["num_matches"] = int(row.get("NumMatches") or round_info.get("num_matches") or 0)

        ranking_by_player: dict[int, Mapping[str, Any]] = {}
        for row in ranking_rows:
            try:
                player_id = int(row.get("PlayerID") or 0)
            except (TypeError, ValueError):
                continue
            if player_id > 0:
                ranking_by_player[player_id] = row
        for player_id, row in ranking_by_player.items():
            player = players.get(player_id)
            if player is None:
                continue
            try:
                position = int(row.get("Position") or 0)
            except (TypeError, ValueError):
                position = 0
            if position <= 0:
                continue
            player["ranking"] = {
                "position": position,
                "points": float(row.get("Sum") or 0),
                "ranking_type": str(row.get("Type") or ranking_type),
                "captured_on": utc_now().date().isoformat(),
            }

        merged["players"] = [players[player_id] for player_id in sorted(players)]

    def _merge_documents(
        self, season: int, documents: Iterable[Mapping[str, Any]]
    ) -> dict[str, Any]:
        """Merge per-event documents, deduplicating players by id.

        The merged player set is the seeded roster plus players seen in fetched
        matches.  Keeping the full seeded roster preserves real profiles and
        their rankings for players who have no match in the fetched window;
        players that are neither seeded nor known become placeholders.
        """
        players: dict[int, dict[str, Any]] = {
            player_id: copy.deepcopy(profile)
            for player_id, profile in self.seed_players.items()
        }
        events: dict[int, dict[str, Any]] = {}
        event_order: list[int] = []
        matches: list[dict[str, Any]] = []

        for document in documents:
            for event in document.get("events", []):
                event_id = int(event["id"])
                if event_id not in events:
                    event_order.append(event_id)
                events[event_id] = dict(event)
            matches.extend(dict(match) for match in document.get("matches", []))
            for player in document.get("players", []):
                player_id = int(player["id"])
                if player_id in players:
                    # A seeded (or earlier real) profile always wins over the
                    # live adapter's "Player {id}" placeholder.
                    continue
                players[player_id] = dict(player)

        order = {event_id: index for index, event_id in enumerate(event_order)}
        matches.sort(
            key=lambda match: (
                order.get(int(match["event_id"]), len(order)),
                int(match["round"]),
                int(match["match_no"]),
            )
        )
        return {
            "schema_version": 1,
            "source": "snooker.org",
            "season": season,
            "season_label": f"{season}/{str(season + 1)[-2:]}",
            "as_of": utc_now().date().isoformat(),
            "generated_at": utc_now_iso(),
            "players": [players[player_id] for player_id in sorted(players)],
            "events": [events[event_id] for event_id in event_order],
            "matches": matches,
        }


__all__ = [
    "DEFAULT_GATE_PATH",
    "DEFAULT_INTERVAL_SECONDS",
    "DEFAULT_MAX_REQUESTS",
    "SeasonAdapter",
    "SeasonIngestError",
    "SeasonRateLimiter",
    "load_seed_players",
]
