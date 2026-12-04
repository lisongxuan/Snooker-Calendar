"""Command-line interface for Snooker Almanac.

Commands
--------
``ingest``          import a JSON snapshot (default) or run an emergency live sync
``snapshot import`` offline snapshot import (the preferred path)
``build``           render ``dist/`` from SQLite
``serve``           preview the static build with ``http.server``
``doctor``          offline health checks (no upstream calls)
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from . import __version__, build, db, ics, import_prod, legacy_site, snapshot
from .models import human_datetime, utc_now, utc_now_iso

DEFAULT_DB = "data/dev.db"
DEFAULT_DIST = "dist"
DEFAULT_PORT = 8091
DEFAULT_FIXTURE = "fixtures/sample_season.json"


class CliError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Live guard
# ---------------------------------------------------------------------------
def _require_live_environment() -> None:
    """Both an explicit flag and an opt-in environment are required.

    ``SNOOKER_LIVE=1`` alone must never start network traffic: it is only an
    additional confirmation on top of ``--live``.
    """
    if os.environ.get("SNOOKER_LIVE") != "1":
        raise CliError(
            "live mode is disabled. It requires BOTH the explicit --live flag "
            "AND SNOOKER_LIVE=1 in the environment. snooker.org allows about "
            "2 requests/minute and the production calendar already uses that "
            "quota; use a fixture or `snapshot import` instead."
        )
    if not (os.environ.get("SNOOKER_REQUESTED_BY") or "").strip():
        raise CliError(
            "SNOOKER_REQUESTED_BY is required in live mode (use the approved "
            "value). Never invent an X-Requested-By header."
        )


def _record_failure(
    db_path: str | Path,
    *,
    started_at: str,
    source: str,
    target: str,
    error: str,
    api_calls: int = 0,
) -> None:
    path = Path(db_path)
    if not path.exists():
        return
    try:
        conn = db.connect(path)
        db.migrate(conn)
        db.record_sync_run(
            conn,
            job="ingest",
            target=target,
            source=source,
            started_at=started_at,
            ended_at=utc_now_iso(),
            fail_count=1,
            api_calls=api_calls,
            error=error,
        )
        conn.close()
    except Exception:
        # Failure accounting must never mask the original error.
        pass


# ---------------------------------------------------------------------------
# Ingest / snapshot import
# ---------------------------------------------------------------------------
def _print_ingest(stats: snapshot.IngestStats, db_path: str | Path, quiet: bool) -> None:
    if quiet:
        return
    print(f"Ingested snapshot (source={stats.source}) -> {db_path}")
    print(f"  players: {stats.players}  events: {stats.events}  rounds: {stats.rounds}")
    print(
        "  matches: "
        f"{stats.matches_inserted} inserted, "
        f"{stats.matches_updated} updated, "
        f"{stats.matches_unchanged} unchanged, "
        f"{stats.matches_deleted} deleted"
    )
    print(
        f"  sequence bumps: {stats.sequences_bumped}  "
        f"restored: {stats.matches_restored}  rankings: {stats.rankings}"
    )
    if stats.api_calls:
        print(
            f"  upstream API calls: {stats.api_calls} "
            f"(max {snapshot.MAX_REQUESTS_PER_ROUND}/round, "
            f">= {snapshot.MIN_INTERVAL_SECONDS:.0f}s apart)"
        )


def _ingest_fixture(
    fixture: str | Path,
    db_path: str | Path,
    *,
    source: str,
    target: str,
    quiet: bool,
) -> int:
    started_at = utc_now_iso()
    try:
        data = snapshot.load_fixture(fixture)
        conn = db.init_db(db_path)
        try:
            stats = snapshot.ingest_snapshot(
                conn, data, source=source, target=target
            )
        finally:
            conn.close()
        _print_ingest(stats, db_path, quiet)
        return 0
    except Exception as exc:
        _record_failure(
            db_path,
            started_at=started_at,
            source=source,
            target=target,
            error=str(exc),
        )
        raise


def cmd_ingest(args: argparse.Namespace) -> int:
    if args.live:
        if args.fixture:
            raise CliError("--fixture and --live are mutually exclusive")
        _require_live_environment()
        started_at = utc_now_iso()
        adapter = snapshot.LiveAdapter()
        try:
            season = args.season or utc_now().year
            data = adapter.sync_round(season=season, event_id=args.event_id)
            conn = db.init_db(args.db)
            try:
                stats = snapshot.ingest_snapshot(
                    conn,
                    data,
                    source="live",
                    target=f"event:{args.event_id or 'auto'}",
                    api_calls=adapter.api_calls,
                )
            finally:
                conn.close()
        except Exception as exc:
            _record_failure(
                args.db,
                started_at=started_at,
                source="live",
                target=f"event:{args.event_id or 'auto'}",
                error=str(exc),
                api_calls=adapter.api_calls,
            )
            raise
        if not args.quiet:
            print(
                "WARNING: emergency live sync. snooker.org allows about "
                "2 requests/minute and the production calendar already uses "
                "that quota. Do not schedule this."
            )
        _print_ingest(stats, args.db, args.quiet)
        return 0

    if not args.fixture:
        raise CliError(
            "--fixture is required unless --live is used. "
            f"Try: --fixture {DEFAULT_FIXTURE}"
        )
    return _ingest_fixture(
        args.fixture,
        args.db,
        source="fixture",
        target=str(args.fixture),
        quiet=args.quiet,
    )


def cmd_snapshot_import(args: argparse.Namespace) -> int:
    return _ingest_fixture(
        args.fixture,
        args.db,
        source="snapshot",
        target=str(args.fixture),
        quiet=args.quiet,
    )


# ---------------------------------------------------------------------------
# Build / serve
# ---------------------------------------------------------------------------
def cmd_build(args: argparse.Namespace) -> int:
    result = build.build_site(
        args.db,
        args.out,
        base_url=args.base_url,
    )
    print(result.summary())
    print(f"  index:      {Path(result.out_dir) / 'index.html'}")
    print(f"  players:    {Path(result.out_dir) / 'players'}")
    print(f"  events:     {Path(result.out_dir) / 'events'}")
    print(f"  calendars:  {Path(result.out_dir) / 'ics'}")
    print(f"  sitemap:    {Path(result.out_dir) / 'sitemap.xml'}")
    print(f"  base URL:   {result.base_url}")
    return 0


def _serve_handler(directory: Path):
    from http.server import SimpleHTTPRequestHandler

    class AlmanacRequestHandler(SimpleHTTPRequestHandler):
        extensions_map = {
            **SimpleHTTPRequestHandler.extensions_map,
            ".ics": "text/calendar",
            ".xml": "application/xml",
            ".json": "application/json",
            ".svg": "image/svg+xml",
        }

        def end_headers(self) -> None:
            self.send_header("Cache-Control", "no-cache")
            super().end_headers()

        def list_directory(self, path):  # noqa: ANN001
            self.send_error(404, "Directory listing is disabled")
            return None

    return lambda *handler_args, **handler_kwargs: AlmanacRequestHandler(
        *handler_args, directory=str(directory), **handler_kwargs
    )


def cmd_serve(args: argparse.Namespace) -> int:
    from functools import partial
    from http.server import ThreadingHTTPServer

    directory = Path(args.dir)
    index = directory / "index.html"
    if not directory.is_dir():
        raise CliError(
            f"directory not found: {directory}. Run `python -m almanac build` first."
        )
    if not index.exists():
        raise CliError(
            f"{directory} has no index.html. Run `python -m almanac build` first."
        )
    if not (1 <= int(args.port) <= 65535):
        raise CliError(f"invalid port: {args.port}")

    handler = _serve_handler(directory)
    try:
        server = ThreadingHTTPServer((args.bind, int(args.port)), handler)
    except OSError as exc:
        raise CliError(f"cannot bind {args.bind}:{args.port}: {exc}") from exc
    host = args.bind if args.bind not in {"0.0.0.0", "::"} else "127.0.0.1"
    print(f"Serving {directory} at http://{host}:{server.server_port}/", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
    return 0


# ---------------------------------------------------------------------------
# Doctor
# ---------------------------------------------------------------------------
class _Doctor:
    def __init__(self) -> None:
        self.failures = 0
        self.warnings = 0

    def ok(self, label: str, detail: str = "") -> None:
        print(f"[OK]   {label}" + (f": {detail}" if detail else ""))

    def warn(self, label: str, detail: str = "") -> None:
        self.warnings += 1
        print(f"[WARN] {label}" + (f": {detail}" if detail else ""))

    def fail(self, label: str, detail: str = "") -> None:
        self.failures += 1
        print(f"[FAIL] {label}" + (f": {detail}" if detail else ""))


def _feed_sequences(payload: bytes) -> dict[str, int]:
    from icalendar import Calendar

    calendar = Calendar.from_ical(payload)
    sequences: dict[str, int] = {}
    for component in calendar.walk("VEVENT"):
        uid = str(component.get("UID") or "")
        if not uid:
            raise ValueError("VEVENT without UID")
        if uid in sequences:
            raise ValueError(f"duplicate UID in calendar: {uid}")
        sequences[uid] = int(component.get("SEQUENCE") or 0)
    return sequences


def _check_feeds(data: db.SiteData, doctor: _Doctor) -> None:
    player_contexts: dict[int, list[Any]] = {}
    event_contexts: dict[int, list[Any]] = {}
    for context in data.contexts:
        for player in (context.player1, context.player2):
            if player is not None:
                player_contexts.setdefault(player.id, []).append(context)
        event_contexts.setdefault(context.event.id, []).append(context)

    for player in data.players:
        if player.is_placeholder:
            continue
        contexts = player_contexts.get(player.id, [])
        expected = {context.uid: context.sequence for context in contexts}
        try:
            payload = ics.build_player_feed(
                player, contexts, season_label=data.season_label
            )
            actual = _feed_sequences(payload)
        except Exception as exc:
            doctor.fail(f"player feed {player.slug}", str(exc))
            continue
        if actual != expected:
            doctor.fail(
                f"player feed {player.slug}",
                "UID/SEQUENCE mismatch between DB and ICS",
            )
    for event in data.events:
        contexts = event_contexts.get(event.id, [])
        expected = {context.uid: context.sequence for context in contexts}
        try:
            payload = ics.build_event_feed(event, contexts)
            actual = _feed_sequences(payload)
        except Exception as exc:
            doctor.fail(f"event feed {event.slug}", str(exc))
            continue
        if actual != expected:
            doctor.fail(
                f"event feed {event.slug}",
                "UID/SEQUENCE mismatch between DB and ICS",
            )
    doctor.ok(
        "feeds",
        f"{sum(1 for player in data.players if not player.is_placeholder)} "
        f"player feeds + {len(data.events)} event feeds "
        "parse with unique UIDs and matching SEQUENCE",
    )


def cmd_doctor(args: argparse.Namespace) -> int:
    doctor = _Doctor()
    print(f"Snooker Almanac doctor v{__version__}")
    print("-" * 52)

    if sys.version_info >= (3, 11):
        doctor.ok("python", sys.version.split()[0])
    else:
        doctor.fail("python", f"{sys.version.split()[0]} (need >= 3.11)")

    for name, module in (
        ("Jinja2", "jinja2"),
        ("icalendar", "icalendar"),
    ):
        try:
            imported = __import__(module)
            doctor.ok(name, getattr(imported, "__version__", "installed"))
        except Exception as exc:
            doctor.fail(name, f"not importable: {exc}")

    fixture = Path(args.fixture)
    if fixture.exists():
        try:
            data = snapshot.load_fixture(fixture)
            errors = snapshot.validate_snapshot(data)
        except Exception as exc:
            doctor.fail("fixture", str(exc))
        else:
            if errors:
                doctor.fail("fixture", f"{len(errors)} validation error(s)")
                for error in errors[:5]:
                    print(f"         - {error}")
            else:
                doctor.ok(
                    "fixture",
                    f"{fixture} ({len(data['players'])} players, "
                    f"{len(data['events'])} events, {len(data['matches'])} matches)",
                )
    else:
        doctor.warn("fixture", f"{fixture} not found (only needed for ingest)")

    if os.environ.get("SNOOKER_LIVE") == "1":
        doctor.warn(
            "live mode",
            "SNOOKER_LIVE=1 is set; live is still disabled unless --live is "
            "passed explicitly",
        )
    else:
        doctor.ok("live mode", "disabled (default)")
    if os.environ.get("SNOOKER_REQUESTED_BY"):
        doctor.ok("X-Requested-By", "configured (value hidden)")
    else:
        doctor.warn("X-Requested-By", "SNOOKER_REQUESTED_BY not set (only needed for --live)")
    doctor.ok(
        "rate gate",
        f">= {snapshot.MIN_INTERVAL_SECONDS:.0f}s between live requests, "
        f"max {snapshot.MAX_REQUESTS_PER_ROUND}/round",
    )

    db_path = Path(args.db)
    if not db_path.exists():
        doctor.fail(
            "database",
            f"{db_path} not found; run `python -m almanac ingest --fixture {DEFAULT_FIXTURE}`",
        )
        print("-" * 52)
        print(f"Result: FAILED ({doctor.failures} failure(s), {doctor.warnings} warning(s))")
        return 1

    conn = None
    try:
        conn = db.connect(db_path)
        version = db.schema_version(conn)
        if version != db.SCHEMA_VERSION:
            doctor.warn(
                "schema",
                f"v{version} (latest is v{db.SCHEMA_VERSION}); run ingest/build",
            )
        else:
            doctor.ok("schema", f"v{version}")
        counts = db.table_counts(conn)
        report = db.integrity_report(conn)
        data = db.load_site_data(conn)
    except Exception as exc:
        doctor.fail("database", str(exc))
        print("-" * 52)
        print(f"Result: FAILED ({doctor.failures} failure(s), {doctor.warnings} warning(s))")
        return 1
    finally:
        if conn is not None:
            conn.close()

    doctor.ok(
        "rows",
        " ".join(f"{key}={value}" for key, value in counts.items()),
    )
    last = data.meta.get("last_ingest_at", "")
    if last:
        doctor.ok("last ingest", human_datetime(last))
    else:
        doctor.warn("last ingest", "no last_ingest_at metadata")

    if report["duplicate_uids"]:
        doctor.fail("UIDs", f"duplicates: {report['duplicate_uids'][:3]}")
    else:
        doctor.ok("UIDs", "unique")
    if report["orphan_matches"]:
        doctor.fail("orphan matches", str(report["orphan_matches"]))
    else:
        doctor.ok("orphan matches", "none")
    if report["missing_hashes"]:
        doctor.fail("content hashes", f"{report['missing_hashes']} missing/invalid")
    else:
        doctor.ok("content hashes", "present on every match")
    if report["negative_sequences"]:
        doctor.fail("sequences", f"{report['negative_sequences']} negative")
    else:
        doctor.ok("sequences", "non-negative")
    if report["missing_start"]:
        doctor.warn(
            "start times",
            f"{report['missing_start']} match(es) have no time and cannot appear in ICS",
        )
    else:
        doctor.ok("start times", "all matches have a time")
    doctor.ok("sqlite integrity", report["integrity_check"])

    _check_feeds(data, doctor)

    print("-" * 52)
    if doctor.failures:
        print(
            f"Result: FAILED ({doctor.failures} failure(s), "
            f"{doctor.warnings} warning(s))"
        )
        return 1
    print(f"Result: OK ({doctor.warnings} warning(s))")
    return 0


def cmd_legacy_shadow(args: argparse.Namespace) -> int:
    stats = legacy_site.publish_shadow_site(
        db_path=Path(args.db),
        shadow_dir=Path(args.shadow_dir),
        out_dir=Path(args.out),
        base_url=args.base_url,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


def cmd_import_production(args: argparse.Namespace) -> int:
    stats = import_prod.import_production(
        base_url=args.base_url,
        ics_dir=Path(args.ics_dir),
        out=Path(args.out),
        db_path=Path(args.db),
        site_out=Path(args.site_out) if args.site_out else None,
        site_base=args.site_base,
        season=args.season,
        players_json=Path(args.players_json) if args.players_json else None,
        retry_missing=not args.no_retry_missing,
        refresh=getattr(args, "refresh", False),
        skip_players=getattr(args, "skip_player", []),
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2, default=str))
    return 0


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m almanac",
        description="Snooker Almanac: fixtures -> SQLite -> static pages + ICS",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="command")

    ingest = subparsers.add_parser(
        "ingest", help="import a JSON snapshot (default) or run a guarded live sync"
    )
    ingest.add_argument("--fixture", metavar="PATH", help="JSON snapshot to import")
    ingest.add_argument("--db", default=DEFAULT_DB, metavar="PATH")
    ingest.add_argument(
        "--live",
        action="store_true",
        help="emergency live sync (requires SNOOKER_LIVE=1 and SNOOKER_REQUESTED_BY)",
    )
    ingest.add_argument("--season", type=int, help="season for --live (default: current year)")
    ingest.add_argument("--event-id", type=int, help="specific event for --live")
    ingest.add_argument("--quiet", action="store_true")
    ingest.set_defaults(func=cmd_ingest)

    snapshot_parser = subparsers.add_parser(
        "snapshot", help="offline snapshot operations (the preferred import path)"
    )
    snapshot_sub = snapshot_parser.add_subparsers(dest="snapshot_command", metavar="action")
    snapshot_import = snapshot_sub.add_parser(
        "import", help="import a fixture/JSON snapshot into SQLite"
    )
    snapshot_import.add_argument("--fixture", required=True, metavar="PATH")
    snapshot_import.add_argument("--db", default=DEFAULT_DB, metavar="PATH")
    snapshot_import.add_argument("--quiet", action="store_true")
    snapshot_import.set_defaults(func=cmd_snapshot_import)
    snapshot_parser.set_defaults(func=lambda args: (_ for _ in ()).throw(
        CliError("choose an action: `snapshot import`")
    ))

    prod = subparsers.add_parser(
        "import-production",
        help="build a snapshot from the existing production players API + ICS feeds (never calls snooker.org)",
    )
    prod.add_argument("--base-url", default="https://snookerapis.arkady14.fun")
    prod.add_argument("--ics-dir", default="/tmp/prod-ics", metavar="DIR")
    prod.add_argument("--players-json", default=None, metavar="PATH")
    prod.add_argument("--out", default="fixtures/production_snapshot.json", metavar="PATH")
    prod.add_argument("--db", default="data/prod.db", metavar="PATH")
    prod.add_argument("--site-out", default=None, metavar="DIR")
    prod.add_argument("--site-base", default="https://snookeralmanac.arkady14.site")
    prod.add_argument("--season", type=int, default=2026)
    prod.add_argument("--no-retry-missing", action="store_true")
    prod.add_argument("--refresh", action="store_true", help="re-fetch every player ICS")
    prod.add_argument("--skip-player", action="append", type=int, default=[], metavar="ID")
    prod.set_defaults(func=cmd_import_production)

    legacy = subparsers.add_parser(
        "legacy-shadow",
        help="publish old-UID feeds under /static/ and /api-calendar/ staging paths",
    )
    legacy.add_argument("--db", default="data/prod.db", metavar="PATH")
    legacy.add_argument("--shadow-dir", required=True, metavar="DIR")
    legacy.add_argument("--out", required=True, metavar="DIR")
    legacy.add_argument(
        "--base-url",
        default="https://snookerapis.arkady14.fun/almanac-legacy",
        help="staging base URL baked into index.html",
    )
    legacy.set_defaults(func=cmd_legacy_shadow)

    build_parser = subparsers.add_parser("build", help="render the static site and ICS feeds")
    build_parser.add_argument("--db", default=DEFAULT_DB, metavar="PATH")
    build_parser.add_argument("--out", default=DEFAULT_DIST, metavar="DIR")
    build_parser.add_argument(
        "--base-url",
        default=None,
        help=f"absolute site URL (default: {build.DEFAULT_BASE_URL})",
    )
    build_parser.set_defaults(func=cmd_build)

    serve = subparsers.add_parser("serve", help="preview a build with http.server")
    serve.add_argument("--dir", default=DEFAULT_DIST, metavar="DIR")
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve.add_argument("--bind", default="127.0.0.1")
    serve.set_defaults(func=cmd_serve)

    doctor = subparsers.add_parser("doctor", help="offline health checks (never calls upstream)")
    doctor.add_argument("--db", default=DEFAULT_DB, metavar="PATH")
    doctor.add_argument("--fixture", default=DEFAULT_FIXTURE, metavar="PATH")
    doctor.set_defaults(func=cmd_doctor)

    return parser


def main(argv: Iterable[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not getattr(args, "command", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
    except (
        CliError,
        build.BuildError,
        snapshot.SnapshotError,
        snapshot.LiveDisabledError,
        snapshot.RateLimitExceeded,
        snapshot.UpstreamError,
        FileNotFoundError,
        sqlite3.Error,
        ValueError,
        OSError,
        RuntimeError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


__all__ = ["CliError", "build_parser", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
