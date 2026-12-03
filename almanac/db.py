"""SQLite persistence for Snooker Almanac.

Design notes
------------
* ``matches`` is the single source of truth.  Pages and both ICS feeds are
  projections of the same rows.
* The stable key is ``(event_id, round, match_no)``.  ``uid`` and
  ``content_hash``/``sequence`` are stored on the row so a rebuild cannot
  invent a new sequence.
* Migrations are additive and tracked with ``PRAGMA user_version``.  This is a
  fresh v0.1 database, so migration 1 creates the complete schema; future
  migrations append to :data:`MIGRATIONS`.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .models import (
    UTC,
    Event,
    Match,
    MatchContext,
    Player,
    Ranking,
    RoundInfo,
)

SCHEMA_VERSION = 1

SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS players (
    id                  INTEGER PRIMARY KEY,
    slug                TEXT NOT NULL UNIQUE,
    first_name          TEXT NOT NULL DEFAULT '',
    middle_name         TEXT NOT NULL DEFAULT '',
    last_name           TEXT NOT NULL DEFAULT '',
    full_name           TEXT NOT NULL DEFAULT '',
    display_name        TEXT NOT NULL DEFAULT '',
    name_zh             TEXT NOT NULL DEFAULT '',
    nationality         TEXT NOT NULL DEFAULT '',
    country_code        TEXT NOT NULL DEFAULT '',
    born                TEXT NOT NULL DEFAULT '',
    died                TEXT NOT NULL DEFAULT '',
    first_season_as_pro INTEGER,
    last_season_as_pro  INTEGER,
    num_ranking_titles  INTEGER,
    num_maximums        INTEGER,
    highest_rank        INTEGER,
    wikipedia_url       TEXT NOT NULL DEFAULT '',
    bio_page            TEXT NOT NULL DEFAULT '',
    photo_url           TEXT NOT NULL DEFAULT '',
    updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id                 INTEGER PRIMARY KEY,
    slug               TEXT NOT NULL UNIQUE,
    name               TEXT NOT NULL,
    short_name         TEXT NOT NULL DEFAULT '',
    name_zh            TEXT NOT NULL DEFAULT '',
    season             INTEGER NOT NULL,
    start_date         TEXT NOT NULL DEFAULT '',
    end_date           TEXT NOT NULL DEFAULT '',
    venue              TEXT NOT NULL DEFAULT '',
    city               TEXT NOT NULL DEFAULT '',
    country            TEXT NOT NULL DEFAULT '',
    type               TEXT NOT NULL DEFAULT '',
    ranking_type       TEXT NOT NULL DEFAULT '',
    format             TEXT NOT NULL DEFAULT '',
    num_competitors    INTEGER,
    num_upcoming       INTEGER,
    num_active         INTEGER,
    num_results        INTEGER,
    defending_champion TEXT NOT NULL DEFAULT '',
    previous_edition   INTEGER,
    tour               TEXT NOT NULL DEFAULT '',
    url                TEXT NOT NULL DEFAULT '',
    updated_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rounds (
    event_id    INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    round       INTEGER NOT NULL,
    name        TEXT NOT NULL DEFAULT '',
    main_event  INTEGER,
    distance    INTEGER,
    num_left    INTEGER,
    num_matches INTEGER,
    money       REAL,
    currency    TEXT NOT NULL DEFAULT '',
    points      INTEGER,
    value_type  TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (event_id, round)
);

CREATE TABLE IF NOT EXISTS matches (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      INTEGER NOT NULL REFERENCES events(id),
    round         INTEGER NOT NULL,
    match_no      INTEGER NOT NULL,
    player1_id    INTEGER NOT NULL DEFAULT 0,
    player2_id    INTEGER NOT NULL DEFAULT 0,
    score1        INTEGER NOT NULL DEFAULT 0,
    score2        INTEGER NOT NULL DEFAULT 0,
    winner_id     INTEGER NOT NULL DEFAULT 0,
    status        INTEGER NOT NULL DEFAULT 0,
    table_no      INTEGER NOT NULL DEFAULT 0,
    walkover1     INTEGER NOT NULL DEFAULT 0,
    walkover2     INTEGER NOT NULL DEFAULT 0,
    estimated     INTEGER NOT NULL DEFAULT 0,
    scheduled_at  TEXT,
    started_at    TEXT,
    ended_at      TEXT,
    note          TEXT NOT NULL DEFAULT '',
    extended_note TEXT NOT NULL DEFAULT '',
    details_url   TEXT NOT NULL DEFAULT '',
    live_url      TEXT NOT NULL DEFAULT '',
    content_hash  TEXT NOT NULL,
    sequence      INTEGER NOT NULL DEFAULT 0,
    uid           TEXT NOT NULL UNIQUE,
    last_modified TEXT NOT NULL,
    is_deleted    INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    fetched_at    TEXT NOT NULL,
    UNIQUE (event_id, round, match_no)
);

CREATE INDEX IF NOT EXISTS idx_matches_event
    ON matches(event_id, round, match_no);
CREATE INDEX IF NOT EXISTS idx_matches_player1
    ON matches(player1_id, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_matches_player2
    ON matches(player2_id, scheduled_at);
CREATE INDEX IF NOT EXISTS idx_matches_time
    ON matches(scheduled_at, status);

CREATE TABLE IF NOT EXISTS rankings_history (
    player_id    INTEGER NOT NULL,
    captured_on  TEXT NOT NULL,
    ranking_type TEXT NOT NULL DEFAULT 'MoneyRankings',
    position     INTEGER,
    sum_value    REAL,
    PRIMARY KEY (player_id, captured_on, ranking_type)
);

CREATE INDEX IF NOT EXISTS idx_rankings_day
    ON rankings_history(captured_on, position);

CREATE TABLE IF NOT EXISTS sync_runs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    job        TEXT NOT NULL,
    target     TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    ok_count   INTEGER NOT NULL DEFAULT 0,
    fail_count INTEGER NOT NULL DEFAULT 0,
    api_calls  INTEGER NOT NULL DEFAULT 0,
    error      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

MIGRATIONS: dict[int, str] = {1: SCHEMA_V1}


class DatabaseError(RuntimeError):
    """Raised for schema or integrity problems that need operator action."""


@dataclass(frozen=True)
class SiteData:
    players: list[Player]
    events: list[Event]
    rounds: dict[tuple[int, int], RoundInfo]
    rankings: dict[int, Ranking]
    contexts: list[MatchContext]
    meta: dict[str, str]
    cancelled_contexts: list[MatchContext] = field(default_factory=list)

    @property
    def season(self) -> int:
        try:
            return int(self.meta.get("season", "0"))
        except ValueError:
            return 0

    @property
    def season_label(self) -> str:
        label = self.meta.get("season_label", "")
        if label:
            return label
        season = self.season
        return f"{season}/{str(season + 1)[-2:]}" if season else "Season"


# ---------------------------------------------------------------------------
# Connection / schema
# ---------------------------------------------------------------------------
def connect(path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with the settings the whole app relies on."""
    db_path = Path(path)
    if str(db_path) != ":memory:":
        db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def schema_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations and return the resulting schema version."""
    current = schema_version(conn)
    if current > SCHEMA_VERSION:
        raise DatabaseError(
            f"database schema v{current} is newer than this code (v{SCHEMA_VERSION})"
        )
    for version in sorted(MIGRATIONS):
        if version <= current:
            continue
        conn.executescript(MIGRATIONS[version])
        conn.execute(f"PRAGMA user_version = {version}")
        conn.commit()
        current = version
    return current


def init_db(path: str | Path) -> sqlite3.Connection:
    conn = connect(path)
    migrate(conn)
    return conn


def open_db(path: str | Path, *, must_exist: bool = True) -> sqlite3.Connection:
    db_path = Path(path)
    if must_exist and not db_path.exists():
        raise FileNotFoundError(
            f"database not found: {db_path}. Run `python -m almanac ingest` first."
        )
    conn = connect(db_path)
    migrate(conn)
    return conn


# ---------------------------------------------------------------------------
# Metadata / audit
# ---------------------------------------------------------------------------
def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(key), str(value)),
    )


def get_meta(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (str(key),)).fetchone()
    return str(row[0]) if row is not None else default


def get_meta_map(conn: sqlite3.Connection) -> dict[str, str]:
    return {str(row["key"]): str(row["value"]) for row in conn.execute("SELECT key, value FROM meta")}


def record_sync_run(
    conn: sqlite3.Connection,
    *,
    job: str,
    target: str = "",
    source: str = "",
    started_at: str,
    ended_at: str,
    ok_count: int = 0,
    fail_count: int = 0,
    api_calls: int = 0,
    error: str = "",
    commit: bool = True,
) -> None:
    conn.execute(
        "INSERT INTO sync_runs(job, target, source, started_at, ended_at, ok_count, "
        "fail_count, api_calls, error) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            job,
            target,
            source,
            started_at,
            ended_at,
            int(ok_count),
            int(fail_count),
            int(api_calls),
            error[:2000],
        ),
    )
    if commit:
        conn.commit()


# ---------------------------------------------------------------------------
# Read projections
# ---------------------------------------------------------------------------
def load_players(conn: sqlite3.Connection) -> list[Player]:
    rows = conn.execute("SELECT * FROM players ORDER BY display_name, id").fetchall()
    return [Player.from_row(row) for row in rows]


def load_events(conn: sqlite3.Connection) -> list[Event]:
    rows = conn.execute("SELECT * FROM events ORDER BY start_date, name").fetchall()
    return [Event.from_row(row) for row in rows]


def load_rounds(conn: sqlite3.Connection) -> dict[tuple[int, int], RoundInfo]:
    rows = conn.execute("SELECT * FROM rounds").fetchall()
    return {
        (info.event_id, info.round): info
        for info in (RoundInfo.from_row(row) for row in rows)
    }


def load_matches(conn: sqlite3.Connection, *, include_deleted: bool = False) -> list[Match]:
    sql = "SELECT * FROM matches"
    if not include_deleted:
        sql += " WHERE is_deleted = 0"
    sql += " ORDER BY COALESCE(NULLIF(started_at, ''), NULLIF(scheduled_at, ''), '9999')"
    return [Match.from_row(row) for row in conn.execute(sql)]


def load_latest_rankings(conn: sqlite3.Connection) -> dict[int, Ranking]:
    """Latest captured ranking row per player (MoneyRankings preferred)."""
    rows = conn.execute(
        "SELECT * FROM rankings_history "
        "ORDER BY player_id, captured_on DESC, "
        "CASE WHEN ranking_type = 'MoneyRankings' THEN 0 ELSE 1 END"
    ).fetchall()
    latest: dict[int, Ranking] = {}
    for row in rows:
        ranking = Ranking.from_row(row)
        latest.setdefault(ranking.player_id, ranking)
    return latest


def _context_sort_key(context: MatchContext) -> tuple:
    start = context.start_dt
    return (
        start is None,
        start or datetime.max.replace(tzinfo=UTC),
        context.event.start_date,
        context.match.round,
        context.match.match_no,
    )


def load_contexts(
    conn: sqlite3.Connection, *, include_deleted: bool = False
) -> list[MatchContext]:
    players = {player.id: player for player in load_players(conn)}
    events = {event.id: event for event in load_events(conn)}
    rounds = load_rounds(conn)
    contexts: list[MatchContext] = []
    for match in load_matches(conn, include_deleted=include_deleted):
        event = events.get(match.event_id)
        if event is None:
            # Orphan rows are reported by doctor; never crash a build over them.
            continue
        contexts.append(
            MatchContext(
                match=match,
                event=event,
                round_info=rounds.get((match.event_id, match.round)),
                player1=players.get(match.player1_id),
                player2=players.get(match.player2_id),
            )
        )
    contexts.sort(key=_context_sort_key)
    return contexts


def load_site_data(conn: sqlite3.Connection) -> SiteData:
    all_contexts = load_contexts(conn, include_deleted=True)
    return SiteData(
        players=load_players(conn),
        events=load_events(conn),
        rounds=load_rounds(conn),
        rankings=load_latest_rankings(conn),
        contexts=[ctx for ctx in all_contexts if not ctx.match.is_deleted],
        cancelled_contexts=[ctx for ctx in all_contexts if ctx.match.is_deleted],
        meta=get_meta_map(conn),
    )


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    tables = ("players", "events", "rounds", "matches", "rankings_history", "sync_runs")
    counts: dict[str, int] = {}
    for table in tables:
        try:
            counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
        except sqlite3.DatabaseError:
            counts[table] = -1
    return counts


def integrity_report(conn: sqlite3.Connection) -> dict[str, Any]:
    """Cheap structural checks used by ``doctor`` (never touches the network)."""
    report: dict[str, Any] = {}
    report["duplicate_uids"] = [
        str(row[0])
        for row in conn.execute(
            "SELECT uid FROM matches GROUP BY uid HAVING COUNT(*) > 1"
        )
    ]
    report["orphan_matches"] = int(
        conn.execute(
            "SELECT COUNT(*) FROM matches m "
            "LEFT JOIN events e ON e.id = m.event_id WHERE e.id IS NULL"
        ).fetchone()[0]
    )
    report["missing_hashes"] = int(
        conn.execute(
            "SELECT COUNT(*) FROM matches WHERE content_hash = '' OR length(content_hash) != 64"
        ).fetchone()[0]
    )
    report["negative_sequences"] = int(
        conn.execute("SELECT COUNT(*) FROM matches WHERE sequence < 0").fetchone()[0]
    )
    report["missing_start"] = int(
        conn.execute(
            "SELECT COUNT(*) FROM matches WHERE is_deleted = 0 "
            "AND COALESCE(NULLIF(started_at, ''), NULLIF(scheduled_at, '')) IS NULL"
        ).fetchone()[0]
    )
    report["matches_without_uid"] = int(
        conn.execute("SELECT COUNT(*) FROM matches WHERE uid = ''").fetchone()[0]
    )
    report["integrity_check"] = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
    return report


__all__ = [
    "DatabaseError",
    "MIGRATIONS",
    "SCHEMA_VERSION",
    "SCHEMA_V1",
    "SiteData",
    "connect",
    "get_meta",
    "get_meta_map",
    "init_db",
    "integrity_report",
    "load_contexts",
    "load_events",
    "load_latest_rankings",
    "load_matches",
    "load_players",
    "load_rounds",
    "load_site_data",
    "migrate",
    "open_db",
    "record_sync_run",
    "schema_version",
    "set_meta",
    "table_counts",
]
