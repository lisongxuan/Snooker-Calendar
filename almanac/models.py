"""Domain models for Snooker Almanac.

The models are deliberately plain dataclasses: SQLite rows are mapped once in
:mod:`almanac.db`, and every renderer (HTML or ICS) consumes the same objects.
No model performs I/O or knows about Jinja/icalendar.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

UTC = timezone.utc

# Cancellation semantics live in one place. ``postponed`` is deliberately not
# a cancellation: the client should keep the event and wait for a new date.
CANCELLED_RE = re.compile(
    r"\b(?:cancel(?:led|ed|lation)?|void(?:ed)?|abandon(?:ed)?|scratched)\b",
    re.IGNORECASE,
)

STATUS_LABELS = {
    0: "Scheduled",
    1: "In progress",
    2: "Interval",
    3: "Finished",
}

# Upstream uses a small number of synthetic "players" for undecided slots.
# They must never get a player page or a sitemap entry of their own.
PLACEHOLDER_PLAYER_NAMES = frozenset(
    {"tbd", "tbc", "tba", "bye", "n/a", "na", "unknown"}
)
_PLACEHOLDER_PLAYER_RE = re.compile(r"^player \d+$")


# ---------------------------------------------------------------------------
# Small conversion helpers
# ---------------------------------------------------------------------------
def to_utc(value: Any) -> datetime | None:
    """Parse an ISO-8601 value and return an aware UTC datetime.

    Naive values are interpreted as UTC (snooker.org timestamps are UTC).  Any
    unparsable value returns ``None`` instead of raising, because upstream
    dates are occasionally blank or malformed.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def iso_utc(value: Any) -> str:
    """Canonical UTC timestamp used in SQLite and JSON: ``...Z``."""
    parsed = to_utc(value)
    if parsed is None:
        return ""
    return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now() -> datetime:
    return datetime.now(UTC)


def utc_now_iso() -> str:
    return iso_utc(utc_now())


def short_date(value: Any) -> str:
    """Human date for templates; never depends on the local timezone."""
    if not value:
        return "TBD"
    text = str(value)
    parsed = to_utc(text if "T" in text else f"{text}T00:00:00Z")
    if parsed is None:
        return text
    return parsed.strftime("%d %b %Y")


def human_datetime(value: Any) -> str:
    parsed = to_utc(value)
    if parsed is None:
        return "TBD"
    return parsed.strftime("%d %b %Y · %H:%M UTC")


def human_date(value: Any) -> str:
    if not value:
        return "TBD"
    parsed = to_utc(str(value)[:10] + "T00:00:00Z")
    if parsed is None:
        return str(value)
    return parsed.strftime("%d %b %Y")


def slugify(value: Any) -> str:
    """ASCII slug (``Ding Junhui`` -> ``ding-junhui``).

    Chinese-only names intentionally produce an empty string; callers fall back
    to the numeric upstream id so URLs remain stable and unique.
    """
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = text.encode("ascii", "ignore").decode("ascii").lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    text = re.sub(r"-{2,}", "-", text)
    return text


def status_label(status: Any) -> str:
    try:
        return STATUS_LABELS.get(int(status), "Unknown")
    except (TypeError, ValueError):
        return "Unknown"


def _row_get(row: Mapping[str, Any] | Any, key: str, default: Any = None) -> Any:
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        return default
    return default if value is None else value


def _row_int(row: Mapping[str, Any] | Any, key: str, default: int | None = None) -> int | None:
    value = _row_get(row, key, default)
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _row_float(row: Mapping[str, Any] | Any, key: str, default: float | None = None) -> float | None:
    value = _row_get(row, key, default)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _row_str(row: Mapping[str, Any] | Any, key: str, default: str = "") -> str:
    value = _row_get(row, key, default)
    if value is None:
        return default
    return str(value)


def _row_bool(row: Mapping[str, Any] | Any, key: str, default: bool = False) -> bool:
    value = _row_get(row, key, None)
    if value is None:
        return default
    return bool(value)


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Ranking:
    player_id: int
    position: int | None = None
    points: float | None = None
    captured_on: str = ""
    ranking_type: str = "MoneyRankings"

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> "Ranking":
        return cls(
            player_id=_row_int(row, "player_id", 0) or 0,
            position=_row_int(row, "position"),
            points=_row_float(row, "sum_value"),
            captured_on=_row_str(row, "captured_on"),
            ranking_type=_row_str(row, "ranking_type", "MoneyRankings"),
        )

    @property
    def points_display(self) -> str:
        if self.points is None:
            return "—"
        return f"{self.points:,.0f}"


@dataclass(frozen=True)
class Player:
    id: int
    slug: str
    first_name: str = ""
    middle_name: str = ""
    last_name: str = ""
    full_name: str = ""
    display_name: str = ""
    name_zh: str = ""
    search_aliases: tuple[str, ...] = ()
    nationality: str = ""
    country_code: str = ""
    born: str = ""
    died: str = ""
    first_season_as_pro: int | None = None
    last_season_as_pro: int | None = None
    num_ranking_titles: int | None = None
    num_maximums: int | None = None
    highest_rank: int | None = None
    wikipedia_url: str = ""
    bio_page: str = ""
    photo_url: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> "Player":
        return cls(
            id=_row_int(row, "id", 0) or 0,
            slug=_row_str(row, "slug"),
            first_name=_row_str(row, "first_name"),
            middle_name=_row_str(row, "middle_name"),
            last_name=_row_str(row, "last_name"),
            full_name=_row_str(row, "full_name"),
            display_name=_row_str(row, "display_name"),
            name_zh=_row_str(row, "name_zh"),
            nationality=_row_str(row, "nationality"),
            country_code=_row_str(row, "country_code"),
            born=_row_str(row, "born"),
            died=_row_str(row, "died"),
            first_season_as_pro=_row_int(row, "first_season_as_pro"),
            last_season_as_pro=_row_int(row, "last_season_as_pro"),
            num_ranking_titles=_row_int(row, "num_ranking_titles"),
            num_maximums=_row_int(row, "num_maximums"),
            highest_rank=_row_int(row, "highest_rank"),
            wikipedia_url=_row_str(row, "wikipedia_url"),
            bio_page=_row_str(row, "bio_page"),
            photo_url=_row_str(row, "photo_url"),
            updated_at=_row_str(row, "updated_at"),
        )

    @property
    def name(self) -> str:
        return self.display_name or self.full_name or f"Player {self.id}"

    @property
    def all_names(self) -> str:
        return " / ".join(part for part in (self.name, self.name_zh) if part)

    @property
    def search_text(self) -> str:
        """English + Chinese + curated aliases for the client-side filter."""
        return " ".join(
            part
            for part in (self.name, self.full_name, self.name_zh, *self.search_aliases)
            if part
        )

    @property
    def is_placeholder(self) -> bool:
        """True for upstream's ``TBD``/``Player 123`` synthetic rows.

        The live adapter creates ``Player {id}`` entries for players it has not
        fetched yet, and the season player list contains ``TBD`` for undecided
        slots.  They are valid for resolving match labels but are not people,
        so the site does not publish a profile or feed for them.
        """
        text = " ".join(self.name.split()).strip().strip(".").casefold()
        return text in PLACEHOLDER_PLAYER_NAMES or bool(
            _PLACEHOLDER_PLAYER_RE.match(text)
        )


@dataclass(frozen=True)
class Event:
    id: int
    slug: str
    name: str
    short_name: str = ""
    name_zh: str = ""
    search_aliases: tuple[str, ...] = ()
    season: int = 0
    start_date: str = ""
    end_date: str = ""
    venue: str = ""
    city: str = ""
    country: str = ""
    type: str = ""
    ranking_type: str = ""
    format: str = ""
    num_competitors: int | None = None
    num_upcoming: int | None = None
    num_active: int | None = None
    num_results: int | None = None
    defending_champion: str = ""
    previous_edition: int | None = None
    tour: str = ""
    url: str = ""
    updated_at: str = ""

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> "Event":
        return cls(
            id=_row_int(row, "id", 0) or 0,
            slug=_row_str(row, "slug"),
            name=_row_str(row, "name"),
            short_name=_row_str(row, "short_name"),
            name_zh=_row_str(row, "name_zh"),
            season=_row_int(row, "season", 0) or 0,
            start_date=_row_str(row, "start_date"),
            end_date=_row_str(row, "end_date"),
            venue=_row_str(row, "venue"),
            city=_row_str(row, "city"),
            country=_row_str(row, "country"),
            type=_row_str(row, "type"),
            ranking_type=_row_str(row, "ranking_type"),
            format=_row_str(row, "format"),
            num_competitors=_row_int(row, "num_competitors"),
            num_upcoming=_row_int(row, "num_upcoming"),
            num_active=_row_int(row, "num_active"),
            num_results=_row_int(row, "num_results"),
            defending_champion=_row_str(row, "defending_champion"),
            previous_edition=_row_int(row, "previous_edition"),
            tour=_row_str(row, "tour"),
            url=_row_str(row, "url"),
            updated_at=_row_str(row, "updated_at"),
        )

    @property
    def label(self) -> str:
        return self.short_name or self.name

    @property
    def search_text(self) -> str:
        """English + Chinese + curated aliases for the client-side filter."""
        return " ".join(
            part
            for part in (
                self.name,
                self.short_name,
                self.name_zh,
                *self.search_aliases,
            )
            if part
        )

    @property
    def date_range(self) -> str:
        if self.start_date and self.end_date and self.start_date != self.end_date:
            return f"{human_date(self.start_date)} – {human_date(self.end_date)}"
        return human_date(self.start_date or self.end_date)

    @property
    def location(self) -> str:
        return ", ".join(part for part in (self.venue, self.city, self.country) if part)


@dataclass(frozen=True)
class RoundInfo:
    event_id: int
    round: int
    name: str = ""
    main_event: int | None = None
    distance: int | None = None
    num_left: int | None = None
    num_matches: int | None = None
    money: float | None = None
    currency: str = ""
    points: int | None = None
    value_type: str = ""

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> "RoundInfo":
        return cls(
            event_id=_row_int(row, "event_id", 0) or 0,
            round=_row_int(row, "round", 0) or 0,
            name=_row_str(row, "name"),
            main_event=_row_int(row, "main_event"),
            distance=_row_int(row, "distance"),
            num_left=_row_int(row, "num_left"),
            num_matches=_row_int(row, "num_matches"),
            money=_row_float(row, "money"),
            currency=_row_str(row, "currency"),
            points=_row_int(row, "points"),
            value_type=_row_str(row, "value_type"),
        )

    @property
    def display_name(self) -> str:
        return self.name or f"Round {self.round}"

    @property
    def best_of(self) -> str:
        """Display label for snooker.org's ``Distance`` field.

        ``Distance`` is the number of frames needed to win, so a best-of-11
        match has ``distance == 6``.  The old label rendered that as "Best of
        6", which was simply wrong.
        """
        if not self.distance or self.distance < 1:
            return ""
        name = self.display_name.casefold()
        # Championship League / group-stage round-robin matches are best of 4
        # even though the source "Distance" is 3 (2-2 draws are valid).
        if "round-robin" in name or "group" in name:
            return "Best of 4"
        return f"Best of {self.distance * 2 - 1}"


@dataclass(frozen=True)
class Match:
    id: int
    event_id: int
    round: int
    match_no: int
    player1_id: int = 0
    player2_id: int = 0
    score1: int = 0
    score2: int = 0
    winner_id: int = 0
    status: int = 0
    table_no: int = 0
    walkover1: bool = False
    walkover2: bool = False
    estimated: bool = False
    scheduled_at: str = ""
    started_at: str = ""
    ended_at: str = ""
    note: str = ""
    extended_note: str = ""
    details_url: str = ""
    live_url: str = ""
    content_hash: str = ""
    sequence: int = 0
    uid: str = ""
    last_modified: str = ""
    is_deleted: bool = False
    first_seen_at: str = ""
    last_seen_at: str = ""
    fetched_at: str = ""

    @classmethod
    def from_row(cls, row: Mapping[str, Any] | Any) -> "Match":
        return cls(
            id=_row_int(row, "id", 0) or 0,
            event_id=_row_int(row, "event_id", 0) or 0,
            round=_row_int(row, "round", 0) or 0,
            match_no=_row_int(row, "match_no", 0) or 0,
            player1_id=_row_int(row, "player1_id", 0) or 0,
            player2_id=_row_int(row, "player2_id", 0) or 0,
            score1=_row_int(row, "score1", 0) or 0,
            score2=_row_int(row, "score2", 0) or 0,
            winner_id=_row_int(row, "winner_id", 0) or 0,
            status=_row_int(row, "status", 0) or 0,
            table_no=_row_int(row, "table_no", 0) or 0,
            walkover1=_row_bool(row, "walkover1"),
            walkover2=_row_bool(row, "walkover2"),
            estimated=_row_bool(row, "estimated"),
            scheduled_at=_row_str(row, "scheduled_at"),
            started_at=_row_str(row, "started_at"),
            ended_at=_row_str(row, "ended_at"),
            note=_row_str(row, "note"),
            extended_note=_row_str(row, "extended_note"),
            details_url=_row_str(row, "details_url"),
            live_url=_row_str(row, "live_url"),
            content_hash=_row_str(row, "content_hash"),
            sequence=_row_int(row, "sequence", 0) or 0,
            uid=_row_str(row, "uid"),
            last_modified=_row_str(row, "last_modified"),
            is_deleted=_row_bool(row, "is_deleted"),
            first_seen_at=_row_str(row, "first_seen_at"),
            last_seen_at=_row_str(row, "last_seen_at"),
            fetched_at=_row_str(row, "fetched_at"),
        )

    @property
    def start_at(self) -> str:
        return self.started_at or self.scheduled_at

    @property
    def start_dt(self) -> datetime | None:
        return to_utc(self.start_at)

    @property
    def is_cancelled(self) -> bool:
        text = " ".join(part for part in (self.note, self.extended_note) if part)
        return bool(CANCELLED_RE.search(text))

    @property
    def has_result(self) -> bool:
        return self.winner_id > 0 or self.score1 + self.score2 > 0

    @property
    def is_no_result(self) -> bool:
        return self.status == 3 and not self.has_result

    @property
    def is_finished(self) -> bool:
        return (self.winner_id > 0 or self.status == 3) and self.has_result

    @property
    def is_live(self) -> bool:
        return self.status in (1, 2)

    @property
    def is_upcoming(self) -> bool:
        return not self.is_finished and not self.is_cancelled and self.status == 0

    @property
    def status_text(self) -> str:
        if self.is_cancelled:
            return "Cancelled"
        if self.is_no_result:
            return "No result"
        if self.walkover1 or self.walkover2:
            return "Walkover"
        return status_label(self.status)

    @property
    def score_text(self) -> str:
        if self.is_finished or self.score1 or self.score2:
            return f"{self.score1}-{self.score2}"
        return "vs"

    @property
    def display_score(self) -> str:
        """Human score: no 0-0 for unplayed matches; walkover is w/o."""
        if self.walkover1 or self.walkover2:
            return "w/o"
        if self.is_finished or self.score1 or self.score2:
            return f"{self.score1}–{self.score2}"
        return "—"


@dataclass(frozen=True)
class MatchContext:
    """A match joined with everything a renderer needs.

    Constructing this once per build avoids the 4-6 N+1 queries per VEVENT that
    the legacy generator performed.
    """

    match: Match
    event: Event
    round_info: RoundInfo | None = None
    player1: Player | None = None
    player2: Player | None = None

    @property
    def uid(self) -> str:
        return self.match.uid

    @property
    def sequence(self) -> int:
        return self.match.sequence

    @property
    def content_hash(self) -> str:
        return self.match.content_hash

    @property
    def round_name(self) -> str:
        if self.round_info is not None:
            return self.round_info.display_name
        return f"Round {self.match.round}"

    @property
    def duration_hours(self) -> float:
        # Shoot Out is a 15-minute clock format; the source DTEND is a session
        # block (3h), which would make 58 calendars overlap.
        if "shoot out" in (self.event.short_name or self.event.name).casefold():
            return 0.25
        distance = self.round_info.distance if self.round_info else None
        if distance and distance > 0:
            # ``distance`` is frames to win; a best-of-N match has 2N-1 frames
            # at most.  ~20 minutes per frame, clamped to a sane calendar block.
            frames = distance * 2 - 1
            return min(5.0, max(1.5, frames * 20 / 60))
        return 3.0

    @property
    def start_dt(self) -> datetime | None:
        return self.match.start_dt

    @property
    def start_at(self) -> str:
        """Raw ISO start timestamp, used by templates for ``<time>``."""
        return self.match.start_at

    @property
    def end_dt(self) -> datetime | None:
        start = self.start_dt
        if start is None:
            return None
        if "shoot out" in (self.event.short_name or self.event.name).casefold():
            return start + timedelta(minutes=15)
        ended = to_utc(self.match.ended_at)
        if ended is not None:
            return ended
        return start + timedelta(hours=self.duration_hours)

    @property
    def player1_name(self) -> str:
        return self.player_name(self.match.player1_id, self.player1)

    @property
    def player2_name(self) -> str:
        return self.player_name(self.match.player2_id, self.player2)

    @staticmethod
    def player_name(player_id: int, player: Player | None) -> str:
        if player is not None:
            return player.name
        if player_id:
            return f"Player {player_id}"
        return "TBD"

    @property
    def is_cancelled(self) -> bool:
        return self.match.is_cancelled

    @property
    def is_finished(self) -> bool:
        return self.match.is_finished

    @property
    def has_result(self) -> bool:
        return self.match.has_result

    @property
    def is_no_result(self) -> bool:
        return self.match.is_no_result

    @property
    def is_upcoming(self) -> bool:
        return self.match.is_upcoming

    @property
    def is_live(self) -> bool:
        return self.match.is_live

    def has_player(self, player_id: int) -> bool:
        return player_id in (self.match.player1_id, self.match.player2_id)

    def opponent_of(self, player_id: int) -> Player | None:
        if player_id == self.match.player1_id:
            return self.player2
        if player_id == self.match.player2_id:
            return self.player1
        return None

    @property
    def score_text(self) -> str:
        return self.match.score_text

    @property
    def display_score(self) -> str:
        return self.match.display_score

    def display_score_for(self, player_id: int) -> str:
        if self.match.walkover1 or self.match.walkover2:
            return "w/o"
        if not (self.match.is_finished or self.match.score1 or self.match.score2):
            return "—"
        if self.match.player1_id == player_id:
            return f"{self.match.score1}–{self.match.score2}"
        return f"{self.match.score2}–{self.match.score1}"


__all__ = [
    "CANCELLED_RE",
    "Event",
    "PLACEHOLDER_PLAYER_NAMES",
    "Match",
    "MatchContext",
    "Player",
    "Ranking",
    "RoundInfo",
    "STATUS_LABELS",
    "UTC",
    "human_date",
    "human_datetime",
    "iso_utc",
    "short_date",
    "slugify",
    "status_label",
    "to_utc",
    "utc_now",
    "utc_now_iso",
]
