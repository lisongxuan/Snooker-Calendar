"""Legacy Snooker Calendar compatibility: UID contract and feed audit.

This module is deliberately read-only.  It never calls snooker.org, never
writes to the production API, and never changes a generated feed.  Its job is
to answer one question before any URL is switched:

    If the new snapshot were rendered with the *old* UID rules, which old
    VEVENTs would disappear and which new UIDs would appear?

The legacy contract lives in ``backend/player_matches_to_ics.py`` and is
reproduced here as a pure function:

* both player ids known -> ``snooker-e{event}-r{round}-p{low}-p{high}``
* one/both player ids missing -> ``snooker-e{event}-r{round}-n{number}``
* not even those -> ``snooker-m{match_id}`` (``munknown`` as last resort)
* over 190 characters -> ``snooker-h{sha256(key)[:32]}``

The audit compares the UID set of one old ``/api/calendar/{id}`` feed with the
UID set derived from ``fixtures/production_snapshot.json``.  It intentionally
does **not** try to repair either side: discrepancies are evidence for the
migration report and for the Phase 1 data work.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, time as datetime_time, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from icalendar import Calendar

LEGACY_UID_PREFIX = "snooker-"
LEGACY_UID_SUFFIX = "@snooker-calendar"
LEGACY_UID_MAX_LEN = 190
DEFAULT_BASE_URL = "https://snookerapis.arkady14.fun"
DEFAULT_SNAPSHOT = "fixtures/production_snapshot.json"
USER_AGENT = "snooker-almanac-compat/0.1 (+https://snookeralmanac.arkady14.site)"
CANDIDATE_WINDOW_SECONDS = 120.0
TBD_RE = re.compile(r"\b(?:TBD|TBC|TBA)\b", re.IGNORECASE)
SCORE_RE = re.compile(r"\|\s*(\d+)\s*-\s*(\d+)\s*\|")
PLAYER_LINE_RE = re.compile(r"^Player [12]:\s*(.+)$", re.MULTILINE)
EVENT_LINE_RE = re.compile(r"^Event:\s*(.+)$", re.MULTILINE)
ROUND_LINE_RE = re.compile(r"^Round:\s*(.+)$", re.MULTILINE)

_PAIR_UID_RE = re.compile(
    r"^snooker-e(?P<event>\d+)-r(?P<round>\d+)-p(?P<p1>\d+)-p(?P<p2>\d+)"
    r"@snooker-calendar$"
)
_NUMBER_UID_RE = re.compile(
    r"^snooker-e(?P<event>\d+)-r(?P<round>\d+)-n(?P<number>\d+)"
    r"@snooker-calendar$"
)
_MATCH_UID_RE = re.compile(r"^snooker-m(?P<match>.+)@snooker-calendar$")
_HASH_UID_RE = re.compile(r"^snooker-h(?P<digest>[0-9a-f]{32})@snooker-calendar$")


class CompatError(RuntimeError):
    """Raised for unusable audits (invalid ICS, invalid snapshot, bad CLI)."""


# ---------------------------------------------------------------------------
# Legacy UID contract
# ---------------------------------------------------------------------------
def _int_or_none(value: Any) -> int | None:
    """Legacy helper: accept int-like strings, return None on anything else."""
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _legacy_key(
    event_id: Any,
    round_no: Any,
    player1_id: Any,
    player2_id: Any,
    *,
    number: Any = None,
    match_id: Any = None,
) -> str:
    event = _int_or_none(event_id)
    round_value = _int_or_none(round_no)
    p1 = _int_or_none(player1_id) or 0
    p2 = _int_or_none(player2_id) or 0
    round_text = round_value if round_value is not None else 0

    if event is not None and p1 > 0 and p2 > 0:
        low, high = sorted((p1, p2))
        return f"e{event}-r{round_text}-p{low}-p{high}"

    number_value = _int_or_none(number)
    if event is not None and number_value is not None:
        return f"e{event}-r{round_text}-n{number_value}"

    # Legacy code uses Match.ID verbatim here (not int()): a string id remains
    # a string, and a missing id becomes the literal ``unknown``.
    match_value = "unknown" if match_id is None else str(match_id)
    return f"m{match_value}"


def legacy_uid(
    event_id: Any,
    round_no: Any,
    player1_id: Any,
    player2_id: Any,
    number: Any = None,
    match_id: Any = None,
) -> str:
    """Reproduce the old Snooker Calendar VEVENT UID.

    Priority and edge cases are copied from
    ``backend/player_matches_to_ics.py::_stable_uid``:

    1. ``event_id`` valid and both players ``> 0``: sorted player pair.
    2. otherwise ``event_id`` + ``number``: ``n{Number}``.
    3. otherwise ``m{match_id}``; ``munknown`` when no id exists.
    4. UIDs longer than 190 characters collapse to ``h{sha256(key)[:32]}``.

    ``number`` is the legacy API ``Match.Number`` (the old code also accepted
    ``MatchNo``/``MatchNumber``/``MatchID`` before falling through).  Do not
    pass the snapshot's synthetic ``match_no`` here unless the caller has
    explicitly decided that is the right compatibility choice.
    """
    key = _legacy_key(
        event_id,
        round_no,
        player1_id,
        player2_id,
        number=number,
        match_id=match_id,
    )
    uid = f"{LEGACY_UID_PREFIX}{key}{LEGACY_UID_SUFFIX}"
    if len(uid) > LEGACY_UID_MAX_LEN:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        uid = f"{LEGACY_UID_PREFIX}h{digest}{LEGACY_UID_SUFFIX}"
    return uid


def parse_legacy_uid(uid: str) -> dict[str, Any] | None:
    """Parse a legacy UID into an audit-friendly dictionary.

    Returns ``None`` for non-legacy UIDs.  The snapshot's own UIDs are
    ``snooker-<slug>-r<round>-m<match_no>`` and deliberately do **not** parse
    as legacy.
    """
    text = str(uid or "").strip()
    match = _PAIR_UID_RE.fullmatch(text)
    if match:
        low, high = sorted((int(match.group("p1")), int(match.group("p2"))))
        return {
            "uid": text,
            "kind": "pair",
            "event_id": int(match.group("event")),
            "round": int(match.group("round")),
            "player_ids": [low, high],
            "number": None,
            "match_id": None,
            "digest": None,
        }
    match = _NUMBER_UID_RE.fullmatch(text)
    if match:
        return {
            "uid": text,
            "kind": "number",
            "event_id": int(match.group("event")),
            "round": int(match.group("round")),
            "player_ids": [],
            "number": int(match.group("number")),
            "match_id": None,
            "digest": None,
        }
    match = _MATCH_UID_RE.fullmatch(text)
    if match:
        return {
            "uid": text,
            "kind": "match",
            "event_id": None,
            "round": None,
            "player_ids": [],
            "number": None,
            "match_id": match.group("match"),
            "digest": None,
        }
    match = _HASH_UID_RE.fullmatch(text)
    if match:
        return {
            "uid": text,
            "kind": "hash",
            "event_id": None,
            "round": None,
            "player_ids": [],
            "number": None,
            "match_id": None,
            "digest": match.group("digest"),
        }
    return None


# ---------------------------------------------------------------------------
# Snapshot indexing
# ---------------------------------------------------------------------------
def load_snapshot(source: str | Path | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(source, Mapping):
        return dict(source)
    path = Path(source)
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CompatError(f"cannot read snapshot {path}: {exc.__class__.__name__}") from exc
    except json.JSONDecodeError as exc:
        raise CompatError(
            f"snapshot {path} is not valid JSON (line {exc.lineno})"
        ) from exc
    if not isinstance(document, dict):
        raise CompatError(f"snapshot {path} must contain a JSON object")
    return document


def _as_int(value: Any) -> int | None:
    parsed = _int_or_none(value)
    return parsed if parsed is not None else None


def _player_rows(snapshot: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    rows: dict[int, dict[str, Any]] = {}
    for player in snapshot.get("players", []) or []:
        if not isinstance(player, Mapping):
            continue
        pid = _as_int(player.get("id"))
        if pid is not None:
            rows[pid] = dict(player)
    return rows


def _event_rows(snapshot: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    rows: dict[int, dict[str, Any]] = {}
    for event in snapshot.get("events", []) or []:
        if not isinstance(event, Mapping):
            continue
        eid = _as_int(event.get("id"))
        if eid is not None:
            rows[eid] = dict(event)
    return rows


def _ranked_ids(players: Mapping[int, Mapping[str, Any]]) -> set[int]:
    ranked: set[int] = set()
    for pid, player in players.items():
        ranking = player.get("ranking")
        if isinstance(ranking, Mapping) and (_as_int(ranking.get("position")) or 0) > 0:
            ranked.add(pid)
    return ranked


def _round_name(event: Mapping[str, Any] | None, round_no: Any) -> str:
    if not event:
        return ""
    for item in event.get("rounds", []) or []:
        if not isinstance(item, Mapping):
            continue
        if _as_int(item.get("round")) == _as_int(round_no):
            return str(item.get("name") or "")
    return ""


def _player_name(players: Mapping[int, Mapping[str, Any]], pid: Any) -> str:
    value = _as_int(pid)
    if value is None:
        return ""
    return str(players.get(value, {}).get("display_name") or "")


def _snapshot_match_detail(
    match: Mapping[str, Any],
    *,
    players: Mapping[int, Mapping[str, Any]],
    events: Mapping[int, Mapping[str, Any]],
) -> dict[str, Any]:
    event_id = _as_int(match.get("event_id"))
    round_no = _as_int(match.get("round"))
    p1 = _as_int(match.get("player1_id")) or 0
    p2 = _as_int(match.get("player2_id")) or 0
    event = events.get(event_id or -1)
    return {
        "uid": legacy_uid(
            event_id,
            round_no,
            p1,
            p2,
            number=match.get("number"),
            match_id=match.get("match_id"),
        ),
        "event_id": event_id,
        "event_name": str(event.get("name") or "") if event else "",
        "round": round_no,
        "round_name": _round_name(event, round_no),
        "player_ids": sorted([p1, p2]),
        "player_names": [_player_name(players, p1), _player_name(players, p2)],
        "score": [_as_int(match.get("score1")) or 0, _as_int(match.get("score2")) or 0],
        "status": _as_int(match.get("status")) or 0,
        "scheduled_at": str(match.get("scheduled_at") or ""),
        "match_no": _as_int(match.get("match_no")),
    }


# ---------------------------------------------------------------------------
# Old feed parsing
# ---------------------------------------------------------------------------
def _to_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, datetime_time(0, 0), tzinfo=timezone.utc)
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_utc(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _component_datetime(component: Any, name: str) -> datetime | None:
    prop = component.get(name)
    if prop is None:
        return None
    return _to_datetime(getattr(prop, "dt", None))


def _summary_score(summary: str) -> list[int] | None:
    match = SCORE_RE.search(summary or "")
    if not match:
        return None
    return [int(match.group(1)), int(match.group(2))]


def _is_tbd(summary: str, player_names: Sequence[str]) -> bool:
    return bool(TBD_RE.search(summary or "")) or any(
        TBD_RE.search(name or "") for name in player_names
    )


def _old_event_detail(event: Mapping[str, Any], *, events: Mapping[int, Mapping[str, Any]]) -> dict[str, Any]:
    parsed = event.get("parsed") or {}
    event_id = parsed.get("event_id")
    round_no = parsed.get("round")
    snapshot_event = events.get(event_id) if event_id is not None else None
    return {
        "uid": event["uid"],
        "summary": event.get("summary", ""),
        "start": _iso_utc(event.get("start")),
        "end": _iso_utc(event.get("end")),
        "sequence": event.get("sequence"),
        "status": event.get("status", ""),
        "kind": parsed.get("kind") if parsed else None,
        "event_id": event_id,
        "event_name": (
            str(snapshot_event.get("name") or "")
            if snapshot_event
            else event.get("event_name", "")
        ),
        "round": round_no,
        "round_name": event.get("round_name", ""),
        "player_ids": list(parsed.get("player_ids") or []),
        "number": parsed.get("number") if parsed else None,
        "match_id": parsed.get("match_id") if parsed else None,
        "player_names": list(event.get("player_names") or []),
        "score": event.get("score"),
        "tbd": bool(event.get("tbd")),
        "candidate": None,
    }


def parse_old_feed(old_ics_bytes: bytes | str) -> list[dict[str, Any]]:
    """Parse a legacy ICS into VEVENT dictionaries (read-only, no validation)."""
    if isinstance(old_ics_bytes, str):
        payload = old_ics_bytes.encode("utf-8")
    elif isinstance(old_ics_bytes, (bytes, bytearray)):
        payload = bytes(old_ics_bytes)
    else:
        raise CompatError("old feed must be bytes or str")
    try:
        calendar = Calendar.from_ical(payload)
    except Exception as exc:  # noqa: BLE001 - icalendar raises many types
        raise CompatError(f"invalid old ICS ({exc.__class__.__name__})") from exc

    events: list[dict[str, Any]] = []
    for component in calendar.walk():
        if component.name != "VEVENT":
            continue
        uid = str(component.get("UID") or "").strip()
        if not uid:
            continue
        summary = str(component.get("SUMMARY") or "").strip()
        description = str(component.get("DESCRIPTION") or "")
        player_names = [match.group(1).strip() for match in PLAYER_LINE_RE.finditer(description)]
        event_name_match = EVENT_LINE_RE.search(description)
        round_name_match = ROUND_LINE_RE.search(description)
        parsed = parse_legacy_uid(uid)
        event = {
            "uid": uid,
            "summary": summary,
            "start": _component_datetime(component, "DTSTART"),
            "end": _component_datetime(component, "DTEND"),
            "sequence": _int_or_none(component.get("SEQUENCE")),
            "status": str(component.get("STATUS") or ""),
            "parsed": parsed,
            "player_names": player_names,
            "event_name": event_name_match.group(1).strip() if event_name_match else "",
            "round_name": round_name_match.group(1).strip() if round_name_match else "",
            "score": _summary_score(summary),
            "tbd": _is_tbd(summary, player_names),
        }
        events.append(event)
    return events


# ---------------------------------------------------------------------------
# Candidate matching
# ---------------------------------------------------------------------------
def _candidate_window(start: datetime | None) -> tuple[datetime | None, datetime | None]:
    if start is None:
        return None, None
    from datetime import timedelta

    return start - timedelta(seconds=CANDIDATE_WINDOW_SECONDS), start + timedelta(seconds=CANDIDATE_WINDOW_SECONDS)


def _match_candidate(
    matches: Sequence[Mapping[str, Any]],
    *,
    event_id: int | None,
    round_no: int | None,
    start: datetime | None,
    score: Sequence[int] | None,
    player_ids: Sequence[int],
    players: Mapping[int, Mapping[str, Any]],
    events: Mapping[int, Mapping[str, Any]],
) -> tuple[dict[str, Any] | None, int]:
    """Find the snapshot row most likely to be the same match.

    Matching is intentionally conservative: same event/round, a two-minute
    start window, and the same score when both sides expose one.  A shared
    player id is preferred but not required; that is how an id-remap is
    detected.  Returns ``(detail, candidate_count)``.
    """
    if event_id is None or start is None:
        return None, 0
    lower, upper = _candidate_window(start)
    assert lower is not None and upper is not None
    wanted = set(int(value) for value in player_ids if int(value) > 0)
    ranked: list[tuple[int, float, dict[str, Any]]] = []
    for match in matches:
        if _as_int(match.get("event_id")) != event_id:
            continue
        if _as_int(match.get("round")) != round_no:
            continue
        match_start = _parse_iso(match.get("scheduled_at"))
        if match_start is None or not (lower <= match_start <= upper):
            continue
        if score is not None and [_as_int(match.get("score1")) or 0, _as_int(match.get("score2")) or 0] != list(score):
            continue
        match_players = {_as_int(match.get("player1_id")) or 0, _as_int(match.get("player2_id")) or 0}
        overlap = len(wanted & match_players)
        detail = _snapshot_match_detail(match, players=players, events=events)
        ranked.append((overlap, abs((match_start - start).total_seconds()), detail))
    if not ranked:
        return None, 0
    ranked.sort(key=lambda item: (-item[0], item[1], item[2]["uid"]))
    return ranked[0][2], len(ranked)


def _parse_iso(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _old_candidate(
    old_events: Sequence[Mapping[str, Any]],
    detail: Mapping[str, Any],
) -> dict[str, Any] | None:
    start = _parse_iso(detail.get("scheduled_at"))
    if start is None:
        return None
    wanted = {int(value) for value in detail.get("player_ids") or [] if int(value) > 0}
    score = detail.get("score")
    candidates: list[tuple[int, float, dict[str, Any]]] = []
    lower, upper = _candidate_window(start)
    assert lower is not None and upper is not None
    for event in old_events:
        parsed = event.get("parsed") or {}
        if parsed.get("event_id") != detail.get("event_id") or parsed.get("round") != detail.get("round"):
            continue
        event_start = event.get("start")
        if event_start is None or not (lower <= event_start <= upper):
            continue
        if score is not None and event.get("score") is not None and event["score"] != list(score):
            continue
        overlap = len(wanted & set(parsed.get("player_ids") or []))
        candidates.append(
            (
                overlap,
                abs((event_start - start).total_seconds()),
                {
                    "uid": event["uid"],
                    "summary": event.get("summary", ""),
                    "start": _iso_utc(event_start),
                    "player_ids": list(parsed.get("player_ids") or []),
                    "player_names": list(event.get("player_names") or []),
                },
            )
        )
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]["uid"]))
    return candidates[0][2]


# ---------------------------------------------------------------------------
# Per-feed audit
# ---------------------------------------------------------------------------
def audit_player_feed(
    snapshot: Mapping[str, Any] | str | Path,
    old_ics_bytes: bytes | str,
    player_id: int,
) -> dict[str, Any]:
    """Compare one legacy feed's UID set with UIDs derived from the snapshot.

    The return value is JSON-serialisable and contains both counts and details::

        old / new / intersection / missing / extra   (counts)
        old_uids / new_uids / intersection_uids     (sorted lists)
        missing_events / extra_events               (details with reasons)

    ``missing`` means "in the old feed, not derivable from the snapshot".  It
    is the dangerous direction for subscribers (a disappeared VEVENT).
    ``extra`` means "derivable from the snapshot, not in the old feed"; for a
    compatibility cutover those would appear as new events, which is less
    destructive but still a UID-set change.
    """
    document = load_snapshot(snapshot)
    pid = _as_int(player_id)
    if pid is None:
        raise CompatError(f"invalid player_id: {player_id!r}")

    players = _player_rows(document)
    ranked = _ranked_ids(players)
    events = _event_rows(document)
    matches = [match for match in document.get("matches", []) or [] if isinstance(match, Mapping)]

    old_events = parse_old_feed(old_ics_bytes)
    old_map: dict[str, dict[str, Any]] = {}
    duplicate_old: list[str] = []
    unparsed_old: list[str] = []
    for event in old_events:
        uid = event["uid"]
        if uid in old_map:
            duplicate_old.append(uid)
            continue
        old_map[uid] = event
        if event.get("parsed") is None:
            unparsed_old.append(uid)

    new_map: dict[str, dict[str, Any]] = {}
    duplicate_new: list[str] = []
    for match in matches:
        if pid not in (_as_int(match.get("player1_id")) or 0, _as_int(match.get("player2_id")) or 0):
            continue
        detail = _snapshot_match_detail(match, players=players, events=events)
        uid = detail["uid"]
        if uid in new_map:
            duplicate_new.append(uid)
            continue
        new_map[uid] = detail

    old_uids = set(old_map)
    new_uids = set(new_map)
    missing_uids = old_uids - new_uids
    extra_uids = new_uids - old_uids

    missing_events: list[dict[str, Any]] = []
    for uid in sorted(missing_uids):
        event = old_map[uid]
        detail = _old_event_detail(event, events=events)
        raw_parsed = event.get("parsed")
        parsed = raw_parsed or {}
        candidate, candidate_count = _match_candidate(
            matches,
            event_id=parsed.get("event_id"),
            round_no=parsed.get("round"),
            start=event.get("start"),
            score=event.get("score"),
            player_ids=parsed.get("player_ids") or [],
            players=players,
            events=events,
        )
        detail["candidate"] = candidate
        detail["candidate_count"] = candidate_count
        if raw_parsed is None:
            reason = "unparsed_uid"
        elif parsed.get("event_id") not in events:
            reason = "event_missing"
        elif event.get("tbd"):
            reason = "tbd_placeholder"
        elif candidate is not None:
            overlap = set(parsed.get("player_ids") or []) & set(candidate.get("player_ids") or [])
            reason = "snapshot_id_remap" if overlap else "snapshot_other_match"
        elif parsed.get("player_ids") and not (set(parsed["player_ids"]) & ranked):
            reason = "non_top128_pair"
        else:
            reason = "snapshot_missing"
        detail["reason"] = reason
        missing_events.append(detail)

    extra_events: list[dict[str, Any]] = []
    for uid in sorted(extra_uids):
        detail = dict(new_map[uid])
        candidate = _old_candidate(old_events, detail)
        detail["old_candidate"] = candidate
        if candidate is not None and set(candidate.get("player_ids") or []) & set(detail.get("player_ids") or []):
            detail["reason"] = "alias_substitution"
        else:
            detail["reason"] = "snapshot_only"
        extra_events.append(detail)

    player = players.get(pid, {})
    return {
        "player_id": pid,
        "player_name": str(player.get("display_name") or ""),
        "ranked": pid in ranked,
        "old": len(old_uids),
        "new": len(new_uids),
        "intersection": len(old_uids & new_uids),
        "missing": len(missing_uids),
        "extra": len(extra_uids),
        "old_uids": sorted(old_uids),
        "new_uids": sorted(new_uids),
        "intersection_uids": sorted(old_uids & new_uids),
        "missing_events": missing_events,
        "extra_events": extra_events,
        "duplicate_old_uids": sorted(set(duplicate_old)),
        "duplicate_new_uids": sorted(set(duplicate_new)),
        "unparsed_old_uids": sorted(unparsed_old),
    }


# ---------------------------------------------------------------------------
# Report aggregation
# ---------------------------------------------------------------------------
def _alias_map(audits: Sequence[Mapping[str, Any]]) -> dict[int, int]:
    """Infer phantom-id -> canonical-id mappings from remap candidates.

    A missing old UID whose snapshot candidate shares exactly one player is
    strong evidence that the other old id was replaced.  The mapping is only
    used to *label* discrepancies; it never changes an audit result.
    """
    votes: Counter[tuple[int, int]] = Counter()
    for audit in audits:
        for event in audit.get("missing_events", []):
            candidate = event.get("candidate")
            if not candidate:
                continue
            old_players = {int(value) for value in event.get("player_ids") or []}
            new_players = {int(value) for value in candidate.get("player_ids") or []}
            shared = old_players & new_players
            if len(shared) != 1 or len(old_players) != 2 or len(new_players) != 2:
                continue
            old_other = (old_players - shared).pop()
            new_other = (new_players - shared).pop()
            if old_other != new_other:
                votes[(old_other, new_other)] += 1
    if not votes:
        return {}
    best: dict[int, tuple[int, int]] = {}
    for (old_id, new_id), count in votes.items():
        current = best.get(old_id)
        if current is None or count > current[0]:
            best[old_id] = (count, new_id)
    return {old_id: value[1] for old_id, value in best.items()}


def _apply_alias(alias: Mapping[int, int], players: Iterable[int]) -> list[int]:
    return [alias.get(int(value), int(value)) for value in players]


def build_report(
    snapshot: Mapping[str, Any] | str | Path,
    feeds: Mapping[int, bytes | str],
    *,
    base_url: str = "",
    requested_players: Sequence[int] | None = None,
    unavailable: Mapping[int, str] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Audit several feeds and aggregate counts, reasons and per-player rows."""
    document = load_snapshot(snapshot)
    players = _player_rows(document)
    ranked = _ranked_ids(players)
    audits: list[dict[str, Any]] = []
    errors: dict[int, str] = dict(unavailable or {})
    for pid in sorted(int(value) for value in feeds):
        try:
            audits.append(audit_player_feed(document, feeds[pid], pid))
        except CompatError as exc:
            errors[pid] = str(exc)

    alias = _alias_map(audits)
    old_uid_feeds: dict[str, set[int]] = defaultdict(set)
    for audit in audits:
        for uid in audit.get("old_uids", []):
            old_uid_feeds[uid].add(int(audit["player_id"]))

    # Cross-feed evidence for extras: a match can be absent from *this* feed
    # but still present in the opponent's old feed (that is how an id remap is
    # exposed).  Parsing the cached feeds again is cheap and keeps the
    # per-player audit purely local.
    all_old_events: list[dict[str, Any]] = []
    for body in feeds.values():
        try:
            all_old_events.extend(parse_old_feed(body))
        except CompatError:
            continue

    missing_reasons: Counter[str] = Counter()
    extra_reasons: Counter[str] = Counter()
    for audit in audits:
        pid = int(audit["player_id"])
        for event in audit.get("missing_events", []):
            reason = event.get("reason", "unknown")
            if alias and reason not in {"tbd_placeholder", "event_missing", "unparsed_uid"}:
                mapped = _apply_alias(alias, event.get("player_ids") or [])
                if len(set(mapped)) == 1 and len(mapped) == 2:
                    reason = "alias_collapse"
                elif len(mapped) == 2 and reason in {"snapshot_missing", "snapshot_other_match"}:
                    mapped_uid = legacy_uid(
                        event.get("event_id"),
                        event.get("round"),
                        mapped[0],
                        mapped[1],
                    )
                    if mapped_uid in set(audit.get("new_uids", [])):
                        reason = "snapshot_id_remap"
            event["reason"] = reason
            missing_reasons[reason] += 1
        for event in audit.get("extra_events", []):
            uid = event.get("uid", "")
            reason = event.get("reason", "unknown")
            other_feeds = old_uid_feeds.get(uid, set()) - {pid}
            if other_feeds:
                reason = "old_feed_incomplete"
                event["old_feed_players"] = sorted(other_feeds)
            elif reason == "snapshot_only":
                candidate = _old_candidate(all_old_events, event)
                if candidate is not None and set(candidate.get("player_ids") or []) & set(
                    event.get("player_ids") or []
                ):
                    reason = "alias_substitution"
                    event["old_candidate"] = candidate
            event["reason"] = reason
            extra_reasons[reason] += 1

    old_total = sum(int(audit["old"]) for audit in audits)
    new_total = sum(int(audit["new"]) for audit in audits)
    intersection_total = sum(int(audit["intersection"]) for audit in audits)
    missing_total = sum(int(audit["missing"]) for audit in audits)
    extra_total = sum(int(audit["extra"]) for audit in audits)
    all_old = {uid for audit in audits for uid in audit.get("old_uids", [])}
    all_new = {uid for audit in audits for uid in audit.get("new_uids", [])}
    requested = sorted(int(value) for value in requested_players) if requested_players else sorted(
        set(int(audit["player_id"]) for audit in audits) | set(errors)
    )
    clean = sum(1 for audit in audits if not audit["missing"] and not audit["extra"])
    dirty = sum(1 for audit in audits if audit["missing"] or audit["extra"])

    return {
        "schema_version": 1,
        "generated_at": generated_at
        or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "base_url": _redact_url(base_url),
        "snapshot": {
            "source": str(document.get("source") or ""),
            "season": document.get("season"),
            "season_label": str(document.get("season_label") or ""),
            "as_of": str(document.get("as_of") or ""),
            "generated_at": str(document.get("generated_at") or ""),
            "players": len(players),
            "ranked_players": len(ranked),
            "events": len(document.get("events", []) or []),
            "matches": len(document.get("matches", []) or []),
        },
        "coverage": {
            "players_requested": len(requested),
            "feeds_ok": len(audits),
            "feeds_unavailable": len(errors),
            "unavailable": [
                {"player_id": pid, "error": errors[pid]} for pid in sorted(errors)
            ],
            "clean_feeds": clean,
            "feeds_with_gaps": dirty,
        },
        "totals": {
            "old": old_total,
            "new": new_total,
            "intersection": intersection_total,
            "missing": missing_total,
            "extra": extra_total,
            "old_uid_coverage": round(intersection_total / old_total, 6) if old_total else 1.0,
            "unique_old_uids": len(all_old),
            "unique_new_uids": len(all_new),
        },
        "classification": {
            "missing": dict(sorted(missing_reasons.items())),
            "extra": dict(sorted(extra_reasons.items())),
            "alias_map": {str(old): new for old, new in sorted(alias.items())},
        },
        "players": sorted(audits, key=lambda item: int(item["player_id"])),
    }


def _redact_url(value: str) -> str:
    if not value:
        return ""
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        return "<invalid>"
    if not parsed.username and not parsed.password:
        return value.rstrip("/")
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urllib.parse.urlunsplit((parsed.scheme, host, parsed.path, parsed.query, parsed.fragment)).rstrip("/")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _http_get(url: str, *, timeout: float, retries: int) -> bytes:
    last: Exception | None = None
    for attempt in range(max(1, retries)):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            last = exc
            if 400 <= exc.code < 500 and exc.code not in (408, 429):
                break
        except Exception as exc:  # noqa: BLE001 - transport failures are retried
            last = exc
        if attempt + 1 < max(1, retries):
            time.sleep(min(2.0, 0.5 * (attempt + 1)))
    if isinstance(last, urllib.error.HTTPError):
        raise CompatError(f"HTTP {last.code}") from last
    raise CompatError(last.__class__.__name__ if last else "request failed")


def fetch_player_ids(base_url: str, *, timeout: float, retries: int) -> list[int]:
    payload = _http_get(
        f"{base_url.rstrip('/')}/api/players?limit=200",
        timeout=timeout,
        retries=retries,
    )
    try:
        rows = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CompatError("players API returned invalid JSON") from exc
    if not isinstance(rows, list):
        raise CompatError("players API did not return a list")
    ids: list[int] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        pid = _as_int(row.get("player_id"))
        if pid is not None:
            ids.append(pid)
    if not ids:
        raise CompatError("players API returned no player ids")
    return ids


def _parse_player_selection(raw: str | None) -> list[int] | None:
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip()
    if text.lower() in {"all", "*", "128"}:
        return None
    ids: list[int] = []
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            ids.append(int(chunk))
        except ValueError as exc:
            raise CompatError(f"invalid player id: {chunk!r}") from exc
    if not ids:
        raise CompatError("--players did not contain any ids")
    return sorted(set(ids))


def _load_or_fetch_feed(
    player_id: int,
    *,
    base_url: str,
    ics_dir: Path | None,
    refresh: bool,
    timeout: float,
    retries: int,
) -> tuple[bytes | None, str | None, str]:
    cache = ics_dir / f"{player_id}.ics" if ics_dir else None
    if cache is not None and cache.is_file() and not refresh:
        if cache.stat().st_size > 100:
            return cache.read_bytes(), None, "cache"
        cache.unlink(missing_ok=True)
    if not base_url:
        return None, "no base_url and no cached feed", "none"
    try:
        body = _http_get(
            f"{base_url.rstrip('/')}/api/calendar/{player_id}",
            timeout=timeout,
            retries=retries,
        )
    except CompatError as exc:
        if cache is not None and cache.is_file() and cache.stat().st_size > 100:
            return cache.read_bytes(), f"{exc} (using cache)", "cache"
        return None, str(exc), "none"
    if not body.lstrip().startswith(b"BEGIN:VCALENDAR"):
        if cache is not None and cache.is_file() and cache.stat().st_size > 100:
            return cache.read_bytes(), "non-ICS response (using cache)", "cache"
        return None, "non-ICS response", "none"
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(body)
    return body, None, "http"


def render_summary(report: Mapping[str, Any]) -> str:
    totals = report.get("totals", {})
    coverage = report.get("coverage", {})
    lines = [
        "Snooker Calendar compatibility audit",
        f"  snapshot: {report.get('snapshot', {}).get('players', 0)} players / "
        f"{report.get('snapshot', {}).get('ranked_players', 0)} ranked / "
        f"{report.get('snapshot', {}).get('matches', 0)} matches",
        f"  feeds: {coverage.get('feeds_ok', 0)} ok, "
        f"{coverage.get('feeds_unavailable', 0)} unavailable, "
        f"{coverage.get('clean_feeds', 0)} clean, "
        f"{coverage.get('feeds_with_gaps', 0)} with gaps",
        f"  old: {totals.get('old', 0)}  new: {totals.get('new', 0)}  "
        f"intersection: {totals.get('intersection', 0)}",
        f"  missing: {totals.get('missing', 0)}  extra: {totals.get('extra', 0)}  "
        f"old UID coverage: {totals.get('old_uid_coverage', 0):.1%}",
        "  missing reasons: "
        + ", ".join(f"{key}={value}" for key, value in (report.get("classification", {}).get("missing") or {}).items()),
        "  extra reasons: "
        + ", ".join(f"{key}={value}" for key, value in (report.get("classification", {}).get("extra") or {}).items()),
    ]
    unavailable = coverage.get("unavailable") or []
    if unavailable:
        lines.append(
            "  unavailable: "
            + ", ".join(str(item.get("player_id")) for item in unavailable)
        )
    worst = sorted(
        report.get("players", []),
        key=lambda item: (int(item.get("missing", 0)) + int(item.get("extra", 0))),
        reverse=True,
    )[:8]
    if worst:
        lines.append("  largest UID-set gaps:")
        for item in worst:
            if not item.get("missing") and not item.get("extra"):
                continue
            lines.append(
                f"    player {item['player_id']} {item.get('player_name', '')}: "
                f"old={item['old']} new={item['new']} "
                f"missing={item['missing']} extra={item['extra']}"
            )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m almanac.compat",
        description=(
            "Read-only compatibility audit: old /api/calendar feeds vs legacy "
            "UIDs derived from a snapshot. Never writes to the old service."
        ),
    )
    parser.add_argument("--snapshot", default=DEFAULT_SNAPSHOT)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument(
        "--players",
        default="all",
        help="comma-separated ids, or 'all' (default: all rankings players)",
    )
    parser.add_argument("--ics-dir", default=None, help="cache directory for old ICS feeds")
    parser.add_argument("--refresh", action="store_true", help="ignore cached feeds and refetch")
    parser.add_argument("--out", default=None, help="write the JSON report to this path")
    parser.add_argument("--json", action="store_true", help="print the JSON report to stdout")
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--delay", type=float, default=0.15, help="seconds between feed requests")
    args = parser.parse_args(argv)

    try:
        snapshot = load_snapshot(args.snapshot)
        selection = _parse_player_selection(args.players)
        if selection is None:
            player_ids = fetch_player_ids(args.base_url, timeout=args.timeout, retries=args.retries)
        else:
            player_ids = selection
        ics_dir = Path(args.ics_dir) if args.ics_dir else None
        feeds: dict[int, bytes] = {}
        errors: dict[int, str] = {}
        for index, pid in enumerate(player_ids, 1):
            body, error, source = _load_or_fetch_feed(
                pid,
                base_url=args.base_url,
                ics_dir=ics_dir,
                refresh=args.refresh,
                timeout=args.timeout,
                retries=args.retries,
            )
            if body is not None:
                feeds[pid] = body
            else:
                errors[pid] = error or "feed unavailable"
            if args.delay and source == "http" and index < len(player_ids):
                time.sleep(max(0.0, args.delay))
            if index % 20 == 0 or index == len(player_ids):
                print(
                    f"compat: {index}/{len(player_ids)} feeds "
                    f"({len(feeds)} ok, {len(errors)} unavailable)",
                    file=sys.stderr,
                )
        report = build_report(
            snapshot,
            feeds,
            base_url=args.base_url,
            requested_players=player_ids,
            unavailable=errors,
        )
    except CompatError as exc:
        print(f"compat: error: {exc}", file=sys.stderr)
        return 2

    encoded = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(encoded + "\n", encoding="utf-8")
    if args.json:
        print(encoded)
    else:
        print(render_summary(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
