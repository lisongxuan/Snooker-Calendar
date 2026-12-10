"""Legacy-UID shadow ICS generator (Phase 2, never wired to production).

This module renders a *shadow* calendar for every legacy player id using the
current snapshot, while preserving the old Snooker Calendar contract:

* UID: ``snooker-e{event}-r{round}-p{low}-p{high}@snooker-calendar`` (plus the
  n/m/h fallbacks from :mod:`almanac.compat`);
* TBD rows that the snapshot cannot represent are copied from the old feed,
  including their UID, DTSTART, SUMMARY and DESCRIPTION;
* SEQUENCE starts from the old feed's value for the same UID.  Events that do
  not exist in the old feed start at 1.  Nothing is allowed to decrease.

Content is aligned conservatively: an old VEVENT is copied verbatim when its
semantics are unchanged, and only a real semantic change is re-rendered with
``SEQUENCE = old + 1``.  A snapshot that loses a walkover result preserves the
old event and reports ``walkover_preserved`` instead of publishing a winner
removal.  The production build, ``almanac.ics`` and ``almanac.build`` are
deliberately not imported here.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from icalendar import Calendar, Event, vDuration

from . import compat

LEGACY_PRODID = "-//Snooker Calendar Generator//snooker-calendar//"
LEGACY_REFRESH_HOURS = 3
DEFAULT_SHADOW_DIR = "/tmp/legacy-shadow"
DEFAULT_SHADOW_REPORT = "/tmp/legacy-shadow-report.json"
VOLATILE_EVENT_PROPS = {b"DTSTAMP", b"LAST-MODIFIED", b"SEQUENCE"}
CONTENT_PROPS = ("SUMMARY", "DESCRIPTION", "DTSTART", "DTEND", "STATUS", "LOCATION", "URL")
CANCELLED_RE = re.compile(
    r"\b(?:cancel(?:led|ed|lation)?|void(?:ed)?|abandon(?:ed)?|scratched)\b",
    re.IGNORECASE,
)
TBD_RE = re.compile(r"\b(?:TBD|TBC|TBA)\b", re.IGNORECASE)
SCORE_RE = re.compile(r"\|\s*(\d+)\s*-\s*(\d+)\s*\|")


class LegacyShadowError(RuntimeError):
    """Raised when a shadow calendar cannot be produced safely."""


# ---------------------------------------------------------------------------
# Small parsing/rendering helpers
# ---------------------------------------------------------------------------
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


def _iso_utc(value: datetime | None) -> str:
    if value is None:
        return ""
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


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


def _player_name(players: Mapping[int, Mapping[str, Any]], player_id: Any) -> str:
    pid = _as_int(player_id) or 0
    return str(players.get(pid, {}).get("display_name") or f"Player {pid}")


def _round_name(event: Mapping[str, Any] | None, round_no: Any) -> str:
    round_value = _as_int(round_no)
    if event:
        for item in event.get("rounds", []) or []:
            if not isinstance(item, Mapping):
                continue
            if _as_int(item.get("round")) == round_value:
                return str(item.get("name") or f"Round {round_value}")
    return f"Round {round_value}" if round_value is not None else ""


def _match_uid(match: Mapping[str, Any]) -> str:
    return compat.legacy_uid(
        match.get("event_id"),
        match.get("round"),
        match.get("player1_id"),
        match.get("player2_id"),
        number=match.get("number"),
        match_id=match.get("match_id"),
    )


def _match_start(match: Mapping[str, Any]) -> datetime | None:
    # scheduled_at is what the old importer read from DTSTART; this keeps the
    # shadow UID/DTSTART aligned with the old feed.
    return _parse_iso(match.get("scheduled_at")) or _parse_iso(match.get("started_at"))


def _match_end(match: Mapping[str, Any], start: datetime | None) -> datetime | None:
    if start is None:
        return None
    ended = _parse_iso(match.get("ended_at"))
    if ended is not None and ended > start:
        return ended
    return start + timedelta(hours=3)


def _match_cancelled(match: Mapping[str, Any]) -> bool:
    text = " ".join(str(match.get(key) or "") for key in ("note", "extended_note"))
    return bool(CANCELLED_RE.search(text))


def _score_text(match: Mapping[str, Any]) -> str:
    score1 = _as_int(match.get("score1")) or 0
    score2 = _as_int(match.get("score2")) or 0
    return f"{score1} - {score2}"


def _winner_name(match: Mapping[str, Any], players: Mapping[int, Mapping[str, Any]]) -> str:
    winner = _as_int(match.get("winner_id")) or 0
    if winner and winner == (_as_int(match.get("player1_id")) or 0):
        return _player_name(players, winner)
    if winner and winner == (_as_int(match.get("player2_id")) or 0):
        return _player_name(players, winner)
    return ""


def _match_summary(
    match: Mapping[str, Any],
    *,
    players: Mapping[int, Mapping[str, Any]],
    events: Mapping[int, Mapping[str, Any]],
) -> str:
    p1 = _player_name(players, match.get("player1_id"))
    p2 = _player_name(players, match.get("player2_id"))
    event = events.get(_as_int(match.get("event_id")) or -1)
    event_name = str(event.get("name") or "") if event else f"Event {match.get('event_id')}"
    round_name = _round_name(event, match.get("round"))
    summary = f"{p1} vs {p2} | {_score_text(match)} | {event_name} | {round_name}"
    if _match_cancelled(match):
        summary = f"[CANCELLED] {summary}"
    return summary


def _match_description(
    match: Mapping[str, Any],
    *,
    players: Mapping[int, Mapping[str, Any]],
    events: Mapping[int, Mapping[str, Any]],
) -> str:
    event = events.get(_as_int(match.get("event_id")) or -1) or {}
    p1_name = _player_name(players, match.get("player1_id"))
    p2_name = _player_name(players, match.get("player2_id"))
    p1 = players.get(_as_int(match.get("player1_id")) or 0, {})
    p2 = players.get(_as_int(match.get("player2_id")) or 0, {})
    lines: list[str] = []
    for label, player, name in (("Player 1", p1, p1_name), ("Player 2", p2, p2_name)):
        lines.append(f"{label}: {name}")
        if player.get("nationality"):
            lines.append(f"Nationality: {player['nationality']}")
        if player.get("born"):
            lines.append(f"Born: {player['born']}")
        ranking = player.get("ranking") if isinstance(player.get("ranking"), Mapping) else {}
        if _as_int(ranking.get("position")):
            lines.append(f"World Ranking: {ranking['position']}")
        lines.append("")
    event_label = event.get("name") or f"Event {match.get('event_id')}"
    lines.append(f"Event: {event_label}")
    if event.get("season"):
        lines.append(f"Season: {event['season']}")
    if event.get("venue"):
        lines.append(f"Venue: {event['venue']}")
    if event.get("city") and event.get("country"):
        lines.append(f"Location: {event['city']}, {event['country']}")
    elif event.get("city"):
        lines.append(f"City: {event['city']}")
    elif event.get("country"):
        lines.append(f"Country: {event['country']}")
    lines.append("")
    lines.append(f"Round: {_round_name(event, match.get('round'))}")
    if event.get("rounds"):
        for item in event["rounds"]:
            if isinstance(item, Mapping) and _as_int(item.get("round")) == _as_int(match.get("round")):
                distance = _as_int(item.get("distance")) or 0
                if distance:
                    lines.append(f"Match Distance: {distance} frames")
                break
    if match.get("estimated"):
        lines.append("TIME IS ESTIMATED")
    if match.get("details_url"):
        lines.append(f"Details: {match['details_url']}")
    if match.get("note"):
        lines.append(f"Note: {match['note']}")
    if match.get("extended_note"):
        lines.append(f"Extended Note: {match['extended_note']}")
    winner = _winner_name(match, players)
    status_parts: list[str] = []
    if winner:
        status_parts.append(f"Winner: {winner}")
    if status_parts:
        lines.append("Status: " + ", ".join(status_parts))
    if match.get("live_url"):
        lines.append(f"Live: {match['live_url']}")
    lines.append("Data source: snooker.org")
    return "\n".join(lines)


def _render_match_vevent(
    match: Mapping[str, Any],
    *,
    players: Mapping[int, Mapping[str, Any]],
    events: Mapping[int, Mapping[str, Any]],
    sequence: int,
    now: datetime,
) -> Event:
    start = _match_start(match)
    if start is None:
        raise LegacyShadowError(
            f"match {match.get('event_id')}/r{match.get('round')} has no start time"
        )
    end = _match_end(match, start) or start + timedelta(hours=3)
    event = Event()
    event.add("uid", _match_uid(match))
    event.add("sequence", int(sequence))
    event.add("dtstamp", now)
    event.add("last-modified", now)
    event.add("summary", _match_summary(match, players=players, events=events))
    event.add("description", _match_description(match, players=players, events=events))
    event.add("status", "CANCELLED" if _match_cancelled(match) else "CONFIRMED")
    event.add("dtstart", start)
    event.add("dtend", end)
    table_no = _as_int(match.get("table_no")) or 0
    if table_no > 0:
        event.add("location", f"Table {table_no}")
    return event


def _vevent_fingerprint(component: Event) -> str:
    lines: list[bytes] = []
    for line in component.to_ical().split(b"\r\n"):
        if not line:
            continue
        prop = line.split(b":", 1)[0].split(b";", 1)[0].upper()
        if prop in VOLATILE_EVENT_PROPS:
            continue
        lines.append(line)
    lines.sort()
    return hashlib.sha256(b"\r\n".join(lines)).hexdigest()


def _property_bytes(component: Event, name: str) -> bytes:
    prop = component.get(name)
    if prop is None:
        return b""
    try:
        return prop.to_ical()
    except Exception:  # noqa: BLE001 - fall back to a stable string form
        return str(prop).encode("utf-8")


def _calendar_hash(components: Iterable[Event]) -> str:
    payload = "\n".join(
        f"{component.get('UID')}:{_vevent_fingerprint(component)}"
        for component in components
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _add_calendar_header(
    calendar: Calendar,
    *,
    player_name: str,
    season: Any,
    content_hash: str,
) -> None:
    year = str(season or "")
    name = f"Snooker Matches - {player_name} ({year})" if year else f"Snooker Matches - {player_name}"
    calendar.add("prodid", LEGACY_PRODID)
    calendar.add("version", "2.0")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("method", "PUBLISH")
    calendar.add("name", name)
    calendar.add("x-wr-calname", name)
    calendar.add("x-wr-caldesc", f"Snooker matches for {player_name}. Data source: snooker.org")
    calendar.add(
        "refresh-interval",
        vDuration(timedelta(hours=LEGACY_REFRESH_HOURS)),
        parameters={"VALUE": "DURATION"},
    )
    calendar.add("x-published-ttl", f"PT{LEGACY_REFRESH_HOURS}H")
    calendar.add("x-snooker-content-hash", content_hash)


def _old_components(old_ics_bytes: bytes | str) -> dict[str, Event]:
    payload = old_ics_bytes.encode("utf-8") if isinstance(old_ics_bytes, str) else bytes(old_ics_bytes)
    try:
        calendar = Calendar.from_ical(payload)
    except Exception as exc:  # noqa: BLE001 - icalendar raises many types
        raise LegacyShadowError(f"invalid old ICS ({exc.__class__.__name__})") from exc
    components: dict[str, Event] = {}
    for component in calendar.walk("VEVENT"):
        uid = str(component.get("UID") or "").strip()
        if uid:
            components[uid] = component
    return components


def _old_event_metadata(component: Event) -> dict[str, Any]:
    dtstart = getattr(component.get("DTSTART"), "dt", None)
    dtend = getattr(component.get("DTEND"), "dt", None)
    start = dtstart.astimezone(timezone.utc) if isinstance(dtstart, datetime) else None
    end = dtend.astimezone(timezone.utc) if isinstance(dtend, datetime) else None
    return {
        "uid": str(component.get("UID") or ""),
        "sequence": _as_int(component.get("SEQUENCE")) or 0,
        "start": start,
        "end": end,
        "summary": str(component.get("SUMMARY") or ""),
        "description": str(component.get("DESCRIPTION") or ""),
        "status": str(component.get("STATUS") or ""),
        "fingerprint": _vevent_fingerprint(component),
    }


# ---------------------------------------------------------------------------
# One-player shadow
# ---------------------------------------------------------------------------
def _norm_name(value: str) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", str(value or "")).casefold()
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", "", text)


def _old_semantics(meta: Mapping[str, Any]) -> dict[str, Any]:
    summary = str(meta.get("summary") or "")
    description = str(meta.get("description") or "")
    parsed = compat.parse_legacy_uid(str(meta.get("uid") or ""))
    score_match = SCORE_RE.search(summary)
    winner_match = re.search(r"Winner:\s*(.+?)(?:\n|$)", description)
    winner_name = winner_match.group(1).strip() if winner_match else ""
    # Legacy descriptions put ", Walkover: <name>" after the winner, and also
    # use "Last, First" for surname-first players.  Only strip the walkover
    # suffix; keep the name comma.
    winner_name = re.split(r",\s*Walkover:", winner_name, maxsplit=1)[0].strip()
    return {
        "parsed": parsed,
        "score": [int(score_match.group(1)), int(score_match.group(2))] if score_match else None,
        "winner": winner_name,
        "walkover": "Walkover:" in description,
        "cancelled": "CANCELLED" in str(meta.get("status") or "").upper()
        or "[CANCELLED]" in summary,
        "unfinished": "Match Unfinished" in description,
        "start": meta.get("start"),
        "end": meta.get("end"),
    }


def _semantic_changes(
    match: Mapping[str, Any],
    meta: Mapping[str, Any],
    players: Mapping[int, Mapping[str, Any]],
) -> tuple[list[str], dict[str, Any]]:
    """Return (reasons, detail) only for real semantic changes.

    Formatting differences (surname order, description layout, URL wording) are
    deliberately *not* changes: the old VEVENT is reused for those.
    """
    old = _old_semantics(meta)
    parsed = old["parsed"] or {}
    reasons: list[str] = []
    detail: dict[str, Any] = {}

    old_pair = list(parsed.get("player_ids") or [])
    new_pair = sorted(
        [_as_int(match.get("player1_id")) or 0, _as_int(match.get("player2_id")) or 0]
    )
    if old_pair and old_pair != new_pair:
        reasons.append("players")
        detail["players"] = {"old": old_pair, "new": new_pair}

    if parsed.get("round") is not None and parsed.get("round") != _as_int(match.get("round")):
        reasons.append("round")
        detail["round"] = {"old": parsed.get("round"), "new": _as_int(match.get("round"))}

    if old["score"] is not None:
        new_score = [_as_int(match.get("score1")) or 0, _as_int(match.get("score2")) or 0]
        if old["score"] != new_score:
            reasons.append("score")
            detail["score"] = {"old": old["score"], "new": new_score}

    old_winner = _norm_name(old["winner"])
    new_winner_name = _winner_name(match, players)
    new_winner = _norm_name(new_winner_name)
    if (old_winner or new_winner) and old_winner != new_winner:
        reasons.append("winner")
        detail["winner"] = {"old": old["winner"], "new": new_winner_name}

    old_walkover = bool(old["walkover"])
    new_walkover = bool(match.get("walkover1") or match.get("walkover2"))
    if old_walkover != new_walkover:
        reasons.append("walkover")
        detail["walkover"] = {"old": old_walkover, "new": new_walkover}

    old_cancelled = bool(old["cancelled"])
    new_cancelled = _match_cancelled(match)
    if old_cancelled != new_cancelled:
        reasons.append("status")
        detail["status"] = {"old_cancelled": old_cancelled, "new_cancelled": new_cancelled}

    old_unfinished = bool(old["unfinished"])
    new_status = _as_int(match.get("status")) or 0
    new_unfinished = new_status in (1, 2)
    if old_unfinished != new_unfinished:
        reasons.append("status")
        detail.setdefault("status", {}).update(
            {"old_unfinished": old_unfinished, "new_status": new_status}
        )

    old_start = old["start"]
    new_start = _match_start(match)
    if old_start != new_start:
        reasons.append("time")
        detail.setdefault("time", {})["start"] = {
            "old": _iso_utc(old_start),
            "new": _iso_utc(new_start),
        }

    old_end = old["end"]
    new_end = _parse_iso(match.get("ended_at"))
    if old_end != new_end:
        reasons.append("time")
        detail.setdefault("time", {})["end"] = {
            "old": _iso_utc(old_end),
            "new": _iso_utc(new_end),
        }

    # Keep a stable, readable reason order even when several fields changed.
    order = ["players", "round", "score", "winner", "walkover", "status", "time", "new"]
    return sorted(set(reasons), key=order.index), detail


@dataclass
class ShadowPlayerResult:
    player_id: int
    player_name: str
    old: int
    generated: int
    intersection: int
    unchanged: int = 0
    changed: int = 0
    new: int = 0
    walkover_preserved: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    tbd_synthesized: list[str] = field(default_factory=list)
    sequence_bumped: list[str] = field(default_factory=list)
    sequence_mismatches: list[dict[str, Any]] = field(default_factory=list)
    content_changed: list[str] = field(default_factory=list)
    changed_events: list[dict[str, Any]] = field(default_factory=list)
    changed_by_reason: Counter[str] = field(default_factory=Counter)
    content_diff_properties: Counter[str] = field(default_factory=Counter)
    unchanged_content_diffs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def coverage(self) -> float:
        if not self.old:
            return 1.0
        return self.intersection / self.old

    def as_dict(self) -> dict[str, Any]:
        return {
            "player_id": self.player_id,
            "player_name": self.player_name,
            "old": self.old,
            "generated": self.generated,
            "intersection": self.intersection,
            "unchanged": self.unchanged,
            "changed": self.changed,
            "new": self.new,
            "walkover_preserved": sorted(self.walkover_preserved),
            "missing": sorted(self.missing),
            "extra": sorted(self.extra),
            "tbd_synthesized": sorted(self.tbd_synthesized),
            "sequence_bumped": sorted(self.sequence_bumped),
            "sequence_mismatches": self.sequence_mismatches,
            "content_changed": sorted(self.content_changed),
            "changed_events": self.changed_events,
            "changed_by_reason": dict(sorted(self.changed_by_reason.items())),
            "content_diff_properties": dict(sorted(self.content_diff_properties.items())),
            "unchanged_content_diffs": sorted(self.unchanged_content_diffs),
            "warnings": list(self.warnings),
        }


def build_player_shadow(
    snapshot: Mapping[str, Any],
    old_ics_bytes: bytes | str,
    player_id: int,
    *,
    now: datetime | None = None,
) -> tuple[bytes, dict[str, Any]]:
    """Render one legacy player's shadow ICS and compare it with the old feed.

    The rule is deliberately conservative: an old VEVENT is copied verbatim
    whenever its *semantics* are unchanged.  Only a real score/winner/status/
    player/round/time change is re-rendered and sequence-bumped.  Formatting
    differences must never create a calendar update.

    TBD-only old events are always copied verbatim.  Non-TBD old-only events
    are reported as missing and are not fabricated.
    """
    pid = _as_int(player_id)
    if pid is None:
        raise LegacyShadowError(f"invalid player_id: {player_id!r}")
    stamp = now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    stamp = stamp.astimezone(timezone.utc)

    players = _player_rows(snapshot)
    events = _event_rows(snapshot)
    old_components = _old_components(old_ics_bytes)
    old_meta = {uid: _old_event_metadata(component) for uid, component in old_components.items()}

    matches = [
        match
        for match in snapshot.get("matches", []) or []
        if isinstance(match, Mapping)
        and pid in (_as_int(match.get("player1_id")) or 0, _as_int(match.get("player2_id")) or 0)
    ]

    generated: dict[str, Event] = {}
    result = ShadowPlayerResult(
        player_id=pid,
        player_name=_player_name(players, pid),
        old=len(old_components),
        generated=0,
        intersection=0,
    )
    for match in matches:
        uid = _match_uid(match)
        if uid in generated:
            raise LegacyShadowError(f"duplicate generated UID {uid} for player {pid}")
        old_component = old_components.get(uid)
        if old_component is None:
            event = _render_match_vevent(
                match, players=players, events=events, sequence=1, now=stamp
            )
            generated[uid] = event
            result.new += 1
            result.changed_by_reason["new"] += 1
            continue

        meta = old_meta[uid]
        reasons, detail = _semantic_changes(match, meta, players)
        # The snapshot importer currently drops walkover flags (and therefore
        # the winner).  That is a representation/data-quality regression, not a
        # real match change: preserve the old VEVENT instead of publishing a
        # "winner removed" update.  Score/time/player changes still win.
        walkover_preserved = (
            "walkover" in reasons
            and bool((detail.get("walkover") or {}).get("old"))
            and not bool((detail.get("walkover") or {}).get("new"))
            and not str((detail.get("winner") or {}).get("new") or "").strip()
        )
        if walkover_preserved:
            reasons = [reason for reason in reasons if reason not in {"winner", "walkover"}]
            if not reasons:
                generated[uid] = copy.deepcopy(old_component)
                result.unchanged += 1
                result.walkover_preserved.append(uid)
                continue
        if not reasons:
            # Unchanged semantics: reuse the old VEVENT byte-for-byte, including
            # SUMMARY/DESCRIPTION/DTEND/LOCATION/URL/DTSTAMP/SEQUENCE.
            generated[uid] = copy.deepcopy(old_component)
            result.unchanged += 1
            differing = [
                prop
                for prop in CONTENT_PROPS
                if _property_bytes(generated[uid], prop) != _property_bytes(old_component, prop)
            ]
            if differing:
                result.unchanged_content_diffs.append(uid)
            continue

        old_sequence = int(meta["sequence"])
        new_sequence = old_sequence + 1
        event = _render_match_vevent(
            match, players=players, events=events, sequence=new_sequence, now=stamp
        )
        generated[uid] = event
        result.changed += 1
        result.changed_by_reason.update(reasons)
        result.sequence_bumped.append(uid)
        result.content_changed.append(uid)
        property_diffs = [
            prop
            for prop in CONTENT_PROPS
            if _property_bytes(event, prop) != _property_bytes(old_component, prop)
        ]
        for prop in property_diffs:
            result.content_diff_properties[prop] += 1
        result.changed_events.append(
            {
                "uid": uid,
                "reasons": reasons,
                "detail": detail,
                "old_sequence": old_sequence,
                "new_sequence": new_sequence,
                "content_diff_properties": property_diffs,
            }
        )

    # TBD rows are the one part of the old contract the snapshot cannot derive.
    # Copy the complete old VEVENT so UID/DTSTART/SUMMARY/DESCRIPTION stay exact.
    for uid in sorted(set(old_components) - set(generated)):
        meta = old_meta[uid]
        is_tbd = bool(TBD_RE.search(meta["summary"]) or TBD_RE.search(meta["description"]))
        if not is_tbd:
            result.missing.append(uid)
            continue
        if meta["start"] is None:
            result.missing.append(uid)
            result.warnings.append(f"TBD UID {uid} has no DTSTART; copied component is unsafe")
            continue
        generated[uid] = copy.deepcopy(old_components[uid])
        result.tbd_synthesized.append(uid)

    result.generated = len(generated)
    result.intersection = len(set(generated) & set(old_components))
    result.missing = sorted(set(result.missing) | (set(old_components) - set(generated)))
    result.extra = sorted(set(generated) - set(old_components))

    # The copied component already has the old sequence; ensure it is not
    # decreased by a later renderer.
    for uid in set(generated) & set(old_components):
        old_sequence = old_meta[uid]["sequence"]
        new_sequence = _as_int(generated[uid].get("SEQUENCE")) or 0
        if new_sequence < old_sequence:
            if not any(item["uid"] == uid for item in result.sequence_mismatches):
                result.sequence_mismatches.append(
                    {"uid": uid, "old": old_sequence, "new": new_sequence, "reason": "decrease"}
                )

    ordered = sorted(
        generated.values(),
        key=lambda item: (
            getattr(item.get("DTSTART"), "dt", None) or datetime.max.replace(tzinfo=timezone.utc),
            str(item.get("UID") or ""),
        ),
    )
    for component in ordered:
        if component.get("UID") is None:
            raise LegacyShadowError(f"generated VEVENT without UID for player {pid}")

    calendar = Calendar()
    _add_calendar_header(
        calendar,
        player_name=result.player_name,
        season=snapshot.get("season"),
        content_hash=_calendar_hash(ordered),
    )
    for component in ordered:
        calendar.add_component(component)

    return calendar.to_ical(), result.as_dict()


# ---------------------------------------------------------------------------
# All-player shadow + report
# ---------------------------------------------------------------------------
def generate_shadow(
    snapshot: Mapping[str, Any] | str | Path,
    feeds: Mapping[int, bytes | str],
    out_dir: str | Path,
    *,
    now: datetime | None = None,
    unavailable: Mapping[int, str] | None = None,
) -> dict[str, Any]:
    document = compat.load_snapshot(snapshot)
    destination = Path(out_dir)
    destination.mkdir(parents=True, exist_ok=True)
    stamp = now or datetime.now(timezone.utc)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    stamp = stamp.astimezone(timezone.utc)

    audits: list[dict[str, Any]] = []
    failures: dict[int, str] = dict(unavailable or {})
    requested = sorted(int(pid) for pid in feeds)
    for pid in requested:
        if pid in failures:
            continue
        try:
            body, stats = build_player_shadow(document, feeds[pid], pid, now=stamp)
        except (LegacyShadowError, compat.CompatError) as exc:
            failures[pid] = str(exc)
            continue
        (destination / f"{pid}.ics").write_bytes(body)
        audits.append(stats)

    old_total = sum(int(item["old"]) for item in audits)
    generated_total = sum(int(item["generated"]) for item in audits)
    intersection_total = sum(int(item["intersection"]) for item in audits)
    unchanged_total = sum(int(item["unchanged"]) for item in audits)
    changed_total = sum(int(item["changed"]) for item in audits)
    new_total = sum(int(item["new"]) for item in audits)
    walkover_preserved = [
        dict(player_id=player["player_id"], uid=uid)
        for player in audits
        for uid in player["walkover_preserved"]
    ]
    walkover_preserved_unique = len({item["uid"] for item in walkover_preserved})
    missing = sorted({uid for item in audits for uid in item["missing"]})
    extra = sorted({uid for item in audits for uid in item["extra"]})
    sequence_mismatches = [
        dict(item, player_id=player["player_id"])
        for player in audits
        for item in player["sequence_mismatches"]
    ]
    changed_by_reason: Counter[str] = Counter()
    for item in audits:
        changed_by_reason.update(item.get("changed_by_reason") or {})
    changed_events = [
        dict(event, player_id=player["player_id"], player_name=player["player_name"])
        for player in audits
        for event in player["changed_events"]
    ]
    content_changed = [
        dict(player_id=player["player_id"], uid=uid)
        for player in audits
        for uid in player["content_changed"]
    ]
    tbd_total = sum(len(item["tbd_synthesized"]) for item in audits)
    uid_clean = sum(1 for item in audits if not item["missing"] and not item["extra"])
    content_clean = sum(
        1
        for item in audits
        if not item["changed"] and not item["new"] and not item["unchanged_content_diffs"]
    )
    property_totals: Counter[str] = Counter()
    for item in audits:
        property_totals.update(item.get("content_diff_properties") or {})
    unchanged_content_diffs = [
        dict(player_id=player["player_id"], uid=uid)
        for player in audits
        for uid in player["unchanged_content_diffs"]
    ]

    return {
        "schema_version": 1,
        "generated_at": _iso_utc(stamp),
        "snapshot": {
            "source": str(document.get("source") or ""),
            "season": document.get("season"),
            "season_label": str(document.get("season_label") or ""),
            "as_of": str(document.get("as_of") or ""),
            "players": len(document.get("players", []) or []),
            "ranked_players": sum(
                1
                for player in document.get("players", []) or []
                if isinstance(player, Mapping)
                and _as_int(
                    (player.get("ranking") or {}).get("position")
                    if isinstance(player.get("ranking"), Mapping)
                    else None
                )
            ),
            "events": len(document.get("events", []) or []),
            "matches": len(document.get("matches", []) or []),
        },
        "shadow_dir": str(destination),
        "feeds_requested": len(set(requested) | set(failures)),
        "feeds_generated": len(audits),
        "feeds_failed": len(failures),
        "failures": [{"player_id": pid, "error": failures[pid]} for pid in sorted(failures)],
        "totals": {
            "old": old_total,
            "generated": generated_total,
            "intersection": intersection_total,
            "missing": len(missing),
            "extra": len(extra),
            "coverage": (intersection_total / old_total) if old_total else 1.0,
            "unchanged": unchanged_total,
            "changed": changed_total,
            "new": new_total,
            "walkover_preserved": len(walkover_preserved),
            "walkover_preserved_unique": walkover_preserved_unique,
            "tbd_synthesized": tbd_total,
            "sequence_bumped": changed_total,
            "sequence_mismatches": len(sequence_mismatches),
            "content_changed": changed_total,
            "changed_by_reason": dict(sorted(changed_by_reason.items())),
            "content_diff_properties": dict(sorted(property_totals.items())),
            "unchanged_content_diffs": len(unchanged_content_diffs),
            "uid_clean_feeds": uid_clean,
            "feeds_with_uid_diffs": len(audits) - uid_clean,
            "content_clean_feeds": content_clean,
            "feeds_with_content_changes": len(audits) - content_clean,
        },
        "missing": missing,
        "extra": extra,
        "sequence_mismatches": sequence_mismatches,
        "content_changed_sample": content_changed[:50],
        "changed_events_sample": changed_events[:50],
        "walkover_preserved_sample": walkover_preserved[:50],
        "unchanged_content_diffs": unchanged_content_diffs,
        "players": audits,
    }


def render_summary(report: Mapping[str, Any]) -> str:
    totals = report.get("totals", {})
    lines = [
        "Legacy UID shadow generation",
        f"  shadow dir: {report.get('shadow_dir', '')}",
        f"  feeds: {report.get('feeds_generated', 0)} generated, "
        f"{report.get('feeds_failed', 0)} failed",
        f"  old VEVENT: {totals.get('old', 0)}  generated: {totals.get('generated', 0)}  "
        f"intersection: {totals.get('intersection', 0)}",
        f"  missing: {totals.get('missing', 0)}  extra: {totals.get('extra', 0)}  "
        f"coverage: {totals.get('coverage', 0):.1%}",
        f"  unchanged: {totals.get('unchanged', 0)}  changed: {totals.get('changed', 0)}  "
        f"new: {totals.get('new', 0)}  walkover preserved: "
        f"{totals.get('walkover_preserved', 0)}",
        f"  TBD synthesized: {totals.get('tbd_synthesized', 0)}  "
        f"sequence bumped: {totals.get('sequence_bumped', 0)}  "
        f"sequence mismatches: {totals.get('sequence_mismatches', 0)}",
        f"  changed by reason: "
        + ", ".join(
            f"{key}={value}"
            for key, value in (totals.get("changed_by_reason") or {}).items()
        ),
        f"  content property diffs: "
        + ", ".join(
            f"{key}={value}"
            for key, value in (totals.get("content_diff_properties") or {}).items()
        ),
        f"  unchanged content diffs: {totals.get('unchanged_content_diffs', 0)}",
        f"  UID-clean feeds: {totals.get('uid_clean_feeds', 0)}  "
        f"feeds with UID diffs: {totals.get('feeds_with_uid_diffs', 0)}",
        f"  content-clean feeds: {totals.get('content_clean_feeds', 0)}  "
        f"feeds with content changes: {totals.get('feeds_with_content_changes', 0)}",
    ]
    failures = report.get("failures") or []
    if failures:
        lines.append("  failures: " + ", ".join(str(item.get("player_id")) for item in failures))
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m almanac.legacy_ics",
        description=(
            "Phase 2 shadow: render legacy-UID ICS from a snapshot, copy TBD "
            "rows from old feeds, preserve SEQUENCE baseline. Never touches "
            "the production build or old URLs."
        ),
    )
    parser.add_argument("--snapshot", default=compat.DEFAULT_SNAPSHOT)
    parser.add_argument("--base-url", default=compat.DEFAULT_BASE_URL)
    parser.add_argument("--players", default="all")
    parser.add_argument("--ics-dir", default="/tmp/legacy-ics")
    parser.add_argument("--out", default=DEFAULT_SHADOW_DIR)
    parser.add_argument("--report", default=DEFAULT_SHADOW_REPORT)
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--delay", type=float, default=0.15)
    parser.add_argument("--json", action="store_true", help="print the full JSON report to stdout")
    args = parser.parse_args(argv)

    try:
        snapshot = compat.load_snapshot(args.snapshot)
        selection = compat._parse_player_selection(args.players)
        if selection is None:
            player_ids = compat.fetch_player_ids(
                args.base_url, timeout=args.timeout, retries=args.retries
            )
        else:
            player_ids = selection
        ics_dir = Path(args.ics_dir) if args.ics_dir else None
        feeds: dict[int, bytes] = {}
        errors: dict[int, str] = {}
        for index, pid in enumerate(player_ids, 1):
            body, error, source = compat._load_or_fetch_feed(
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
                    f"legacy_ics: {index}/{len(player_ids)} feeds "
                    f"({len(feeds)} ok, {len(errors)} unavailable)",
                    file=sys.stderr,
                )
        report = generate_shadow(
            snapshot,
            feeds,
            args.out,
            unavailable=errors,
        )
    except (compat.CompatError, LegacyShadowError) as exc:
        print(f"legacy_ics: error: {exc}", file=sys.stderr)
        return 2

    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(encoded + "\n", encoding="utf-8")
    if args.json:
        print(encoded)
    else:
        print(render_summary(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
