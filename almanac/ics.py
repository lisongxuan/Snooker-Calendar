"""Canonical ICS rendering for player and event feeds.

The important invariant: **one match = one canonical VEVENT**.  Player feeds
and event feeds call the same :func:`render_match_vevent` with the same stored
``uid`` and ``sequence``; a feed only chooses which contexts to include and
what calendar-level metadata to publish.

Content fingerprints are computed from the rendered VEVENT while excluding
``DTSTAMP``/``LAST-MODIFIED``/``SEQUENCE``.  Rankings are deliberately *not*
part of the VEVENT at all (17a P1): a weekly ranking update must not bump
hundreds of calendar events.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from typing import Iterable, Mapping

from icalendar import Calendar, Event as ICalEvent, vDuration

from . import SITE_NAME
from .models import MatchContext, Player, Event, iso_utc, to_utc

# Keep the existing generator identifier for published feeds.
PRODID = "-//Snooker Almanac//snooker-almanac 0.1//EN"
UID_PREFIX = "snooker-"
UID_SUFFIX = "@snooker-calendar"
UID_MAX_LEN = 190
REFRESH_HOURS = 6

VOLATILE_EVENT_PROPS = {b"DTSTAMP", b"LAST-MODIFIED", b"SEQUENCE"}
_UID_SAFE_RE = re.compile(r"[^a-z0-9-]+")

# A deterministic timestamp used only while fingerprinting (excluded anyway).
_FINGERPRINT_TIME = datetime(1970, 1, 1, tzinfo=timezone.utc)


class IcsError(RuntimeError):
    """Raised when a feed cannot be rendered safely."""


def make_uid(event_slug: str, round_no: int, match_no: int) -> str:
    """Stable UID including the table/match number.

    The legacy key omitted the match number, which produced two VEVENTs with
    one UID when the same pair met twice in a round (11b P1).  ``match_no`` is
    the stable natural number from ``(event_id, round, match_no)``.
    """
    slug = _UID_SAFE_RE.sub("-", str(event_slug or "event").lower()).strip("-") or "event"
    key = f"{slug}-r{int(round_no)}-m{int(match_no)}"
    uid = f"{UID_PREFIX}{key}{UID_SUFFIX}"
    if len(uid) > UID_MAX_LEN:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        uid = f"{UID_PREFIX}h{digest}{UID_SUFFIX}"
    return uid


def vevent_fingerprint(event: ICalEvent) -> str:
    """SHA-256 of a VEVENT with volatile properties removed and lines sorted."""
    raw = event.to_ical()
    lines: list[bytes] = []
    for line in raw.split(b"\r\n"):
        if not line:
            continue
        prop_name = line.split(b":", 1)[0].split(b";", 1)[0].upper()
        if prop_name in VOLATILE_EVENT_PROPS:
            continue
        lines.append(line)
    lines.sort()
    return hashlib.sha256(b"\r\n".join(lines)).hexdigest()


def feed_content_hash(contexts: Iterable[MatchContext]) -> str:
    payload = "\n".join(
        f"{ctx.uid}:{ctx.content_hash}"
        for ctx in sorted(contexts, key=lambda item: item.uid)
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def record_fingerprint(context: MatchContext) -> str:
    """Fingerprint of the canonical VEVENT for a context (ingest/doctor)."""
    event = render_match_vevent(
        context,
        sequence=0,
        last_modified=_FINGERPRINT_TIME,
        dtstamp=_FINGERPRINT_TIME,
    )
    return vevent_fingerprint(event)


def _winner_name(context: MatchContext) -> str:
    winner = context.match.winner_id
    if winner and winner == context.match.player1_id:
        return context.player1_name
    if winner and winner == context.match.player2_id:
        return context.player2_name
    return ""


def _summary(context: MatchContext) -> str:
    match = context.match
    event_label = context.event.short_name or context.event.name
    if match.is_finished or match.score1 or match.score2:
        summary = (
            f"{context.player1_name} {match.score1}-{match.score2} "
            f"{context.player2_name} — {event_label} ({context.round_name})"
        )
    else:
        summary = (
            f"{context.player1_name} vs {context.player2_name} — "
            f"{event_label} ({context.round_name})"
        )
    if match.is_cancelled:
        summary = f"[CANCELLED] {summary}"
    return summary


def _description(context: MatchContext) -> str:
    match = context.match
    event = context.event
    lines = [
        f"Players: {context.player1_name} vs {context.player2_name}",
        f"Event: {event.name}",
    ]
    if event.season:
        lines.append(f"Season: {event.season}")
    round_line = context.round_name
    if context.round_info and context.round_info.best_of:
        round_line += f" ({context.round_info.best_of})"
    lines.append(f"Round: {round_line}")
    if event.venue:
        lines.append(f"Venue: {event.venue}")
    if event.location:
        lines.append(f"Location: {event.location}")
    if match.is_finished or match.score1 or match.score2:
        lines.append(f"Score: {match.score1}-{match.score2}")
    winner = _winner_name(context)
    if winner:
        lines.append(f"Winner: {winner}")
    lines.append(f"Match status: {match.status_text}")
    lines.append(f"Scheduled: {iso_utc(match.start_at) or 'TBD'}")
    if match.table_no:
        lines.append(f"Table: {match.table_no}")
    if match.estimated:
        lines.append("Time is estimated")
    if match.walkover1 or match.walkover2:
        walkover = context.player1_name if match.walkover1 else context.player2_name
        lines.append(f"Walkover: {walkover}")
    if match.note:
        lines.append(f"Note: {match.note}")
    if match.extended_note:
        lines.append(f"Extended note: {match.extended_note}")
    if match.details_url:
        lines.append(f"Details: {match.details_url}")
    if match.live_url:
        lines.append(f"Live: {match.live_url}")
    # 17a P1: rankings and ranking titles are page material, never ICS content.
    lines.append("Data source: snooker.org")
    return "\n".join(lines)


def _location(context: MatchContext) -> str:
    parts: list[str] = []
    if context.match.table_no:
        parts.append(f"Table {context.match.table_no}")
    if context.event.venue:
        parts.append(context.event.venue)
    if context.event.city:
        parts.append(context.event.city)
    if context.event.country:
        parts.append(context.event.country)
    return ", ".join(parts)


def render_match_vevent(
    context: MatchContext,
    *,
    sequence: int | None = None,
    last_modified: datetime | str | None = None,
    dtstamp: datetime | str | None = None,
    cancelled: bool = False,
) -> ICalEvent:
    """Render one canonical VEVENT.

    This function is pure: no DB, no network, no clock reads.  Passing explicit
    ``sequence``/timestamps is what lets ingest fingerprint an event before its
    final sequence is known.
    """
    start = context.start_dt
    if start is None:
        raise IcsError(
            f"match {context.match.event_id}/r{context.match.round}/m"
            f"{context.match.match_no} has no start time"
        )
    end = context.end_dt or (start + timedelta(hours=context.duration_hours))
    if end <= start:
        end = start + timedelta(hours=1)

    event = ICalEvent()
    event.add("uid", context.uid)
    event.add("sequence", int(context.sequence if sequence is None else sequence))
    modified = to_utc(last_modified) or to_utc(context.match.last_modified) or start
    stamp = to_utc(dtstamp) or modified
    event.add("dtstamp", stamp)
    event.add("last-modified", modified)
    summary = _summary(context)
    if cancelled:
        summary = f"[CANCELLED] {summary}"
    event.add("summary", summary)
    event.add("description", _description(context) + ("\nCancelled: removed from the current snapshot." if cancelled else ""))
    event.add("status", "CANCELLED" if cancelled or context.is_cancelled else "CONFIRMED")
    event.add("dtstart", start)
    event.add("dtend", end)
    event.add("class", "PUBLIC")
    event.add("categories", ["Snooker", context.event.label])
    location = _location(context)
    if location:
        event.add("location", location)
    if context.match.details_url.startswith(("http://", "https://")):
        event.add("url", context.match.details_url)

    # Stable, debuggable extensions.  They are part of the VEVENT fingerprint.
    event.add("x-snooker-event", context.event.slug)
    event.add("x-snooker-round", str(context.match.round))
    event.add("x-snooker-match-no", str(context.match.match_no))
    event.add("x-snooker-status", "Cancelled" if cancelled else context.match.status_text)
    return event


def _add_calendar_header(
    calendar: Calendar,
    *,
    title: str,
    description: str,
    content_hash: str,
    extra: Mapping[str, str] | None = None,
) -> None:
    calendar.add("prodid", PRODID)
    calendar.add("version", "2.0")
    calendar.add("calscale", "GREGORIAN")
    calendar.add("method", "PUBLISH")
    calendar.add("x-wr-calname", title)
    calendar.add("x-wr-caldesc", description)
    calendar.add(
        "refresh-interval",
        vDuration(timedelta(hours=REFRESH_HOURS)),
        parameters={"VALUE": "DURATION"},
    )
    calendar.add("x-published-ttl", f"PT{REFRESH_HOURS}H")
    calendar.add("x-snooker-content-hash", content_hash)
    for key, value in (extra or {}).items():
        calendar.add(key, value)


def _assert_unique(contexts: list[MatchContext]) -> None:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for context in contexts:
        if context.uid in seen:
            duplicates.add(context.uid)
        seen.add(context.uid)
    if duplicates:
        sample = ", ".join(sorted(duplicates)[:3])
        raise IcsError(f"duplicate VEVENT UID(s): {sample}")


def _sorted_contexts(contexts: Iterable[MatchContext]) -> list[MatchContext]:
    return sorted(
        contexts,
        key=lambda ctx: (
            ctx.start_dt or _FINGERPRINT_TIME,
            ctx.uid,
        ),
    )


def _render_feed(
    contexts: Iterable[MatchContext],
    *,
    title: str,
    description: str,
    extra: Mapping[str, str] | None = None,
    cancelled: Iterable[MatchContext] = (),
) -> bytes:
    items = [ctx for ctx in contexts if ctx.start_dt is not None]
    cancelled_items = [ctx for ctx in cancelled if ctx.start_dt is not None]
    items = _sorted_contexts(items)
    cancelled_items = _sorted_contexts(cancelled_items)
    _assert_unique(items + cancelled_items)
    calendar = Calendar()
    _add_calendar_header(
        calendar,
        title=title,
        description=description,
        content_hash=feed_content_hash(items + cancelled_items),
        extra=extra,
    )
    for context in items:
        calendar.add_component(render_match_vevent(context))
    for context in cancelled_items:
        calendar.add_component(
            render_match_vevent(context, sequence=max(1, int(context.sequence or 0) + 1), cancelled=True)
        )
    return calendar.to_ical()


def build_player_feed(
    player: Player,
    contexts: Iterable[MatchContext],
    *,
    season_label: str = "",
    base_url: str = "",
    cancelled: Iterable[MatchContext] = (),
) -> bytes:
    suffix = f" ({season_label})" if season_label else ""
    title = f"{SITE_NAME} — {player.name}{suffix}"
    description = (
        f"Snooker matches for {player.name}. "
        "Times are UTC; your calendar client will localise them. "
        "Data source: snooker.org"
    )
    extra = {
        "x-snooker-feed": f"player:{player.slug}",
        "x-snooker-player-id": str(player.id),
    }
    if base_url:
        extra["x-snooker-feed-url"] = f"{base_url.rstrip('/')}/ics/{player.slug}.ics"
    return _render_feed(contexts, title=title, description=description, extra=extra, cancelled=cancelled)


def build_event_feed(
    event: Event,
    contexts: Iterable[MatchContext],
    *,
    base_url: str = "",
    cancelled: Iterable[MatchContext] = (),
) -> bytes:
    title = f"{SITE_NAME} — {event.name}"
    description = (
        f"{event.name} ({event.date_range})"
        + (f" at {event.location}" if event.location else "")
        + ". Times are UTC. Data source: snooker.org"
    )
    extra = {
        "x-snooker-feed": f"event:{event.slug}",
        "x-snooker-event-id": str(event.id),
    }
    if base_url:
        extra["x-snooker-feed-url"] = (
            f"{base_url.rstrip('/')}/ics/event-{event.slug}.ics"
        )
    return _render_feed(contexts, title=title, description=description, extra=extra, cancelled=cancelled)


def player_feed_path(slug: str) -> str:
    return f"ics/{slug}.ics"


def event_feed_path(slug: str) -> str:
    return f"ics/event-{slug}.ics"


__all__ = [
    "IcsError",
    "PRODID",
    "UID_MAX_LEN",
    "REFRESH_HOURS",
    "build_event_feed",
    "build_player_feed",
    "event_feed_path",
    "feed_content_hash",
    "make_uid",
    "player_feed_path",
    "record_fingerprint",
    "render_match_vevent",
    "vevent_fingerprint",
]
