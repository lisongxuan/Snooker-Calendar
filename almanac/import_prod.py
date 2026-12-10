"""Build a Snooker Almanac snapshot from the existing production calendar.

The production calendar already talks to snooker.org and pays its low rate
limit. This importer never calls snooker.org: it reads the production players
API and the per-player ICS feeds, de-duplicates by UID, and emits the same
snapshot schema as `fixtures/sample_season.json`.

Usage:
    python -m almanac.cli import-production \
        --base-url https://snookerapis.arkady14.fun \
        --ics-dir /tmp/prod-ics \
        --out fixtures/production_snapshot.json \
        --db data/prod.db --build
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from icalendar import Calendar

from . import build, db, snapshot

USER_AGENT = "snooker-almanac-import/0.2 (+https://snookeralmanac.arkady14.site)"
UID_RE = re.compile(r"^snooker-e(?P<event>\d+)-r(?P<round>\d+)-p(?P<p1>\d+)-p(?P<p2>\d+)@")
SUMMARY_RE = re.compile(
    r"^(?P<p1>.+?)\s+vs\s+(?P<p2>.+?)\s*\|\s*(?:(?P<s1>\d+)\s*-\s*(?P<s2>\d+)\s*\|\s*)?(?P<event>.+?)\s*\|\s*(?P<round>.+)$"
)
WINNER_RE = re.compile(r"Winner:\s*(.*?)(?:,\s*Walkover:|\n|$)", re.I)
WALKOVER_RE = re.compile(r"Walkover:\s*(.*?)(?:\n|$)", re.I)


def _unescape(value: str) -> str:
    return value.replace("\\,", ",").replace("\\;", ";").replace("\\n", "\n").strip()


def _get(url: str, timeout: float = 30.0, retries: int = 2) -> bytes:
    last: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return response.read()
        except Exception as exc:  # noqa: BLE001 - retry all transport failures
            last = exc
            if attempt + 1 < retries:
                time.sleep(1.5)
    raise RuntimeError(f"GET {url} failed: {last}") from last


def fetch_production(
    base_url: str,
    ics_dir: Path,
    *,
    retry_missing: bool = True,
    players_json: Path | None = None,
    refresh: bool = False,
    skip_players: Iterable[int] = (),
) -> tuple[list[dict[str, Any]], dict[int, bytes]]:
    base_url = base_url.rstrip("/")
    if players_json is not None:
        players = json.loads(players_json.read_text(encoding="utf-8"))
    else:
        players = json.loads(_get(f"{base_url}/api/players?limit=200"))
    if not isinstance(players, list) or not players:
        raise RuntimeError("production players API returned no players")
    ics_dir.mkdir(parents=True, exist_ok=True)
    blobs: dict[int, bytes] = {}
    missing: list[int] = []
    skipped = {int(value) for value in skip_players}
    for player in players:
        player_id = int(player["player_id"])
        if player_id in skipped:
            continue
        path = ics_dir / f"{player_id}.ics"
        if not refresh and path.is_file() and path.stat().st_size > 100:
            blobs[player_id] = path.read_bytes()
            continue
        try:
            body = _get(f"{base_url}/api/calendar/{player_id}", timeout=20)
            if body.lstrip().startswith(b"BEGIN:VCALENDAR"):
                path.write_bytes(body)
                blobs[player_id] = body
            elif path.is_file():
                blobs[player_id] = path.read_bytes()
            else:
                missing.append(player_id)
        except Exception:
            if path.is_file() and path.stat().st_size > 100:
                blobs[player_id] = path.read_bytes()
            else:
                missing.append(player_id)
    if retry_missing and missing:
        for player_id in list(missing):
            try:
                body = _get(f"{base_url}/api/calendar/{player_id}", timeout=30)
                if body.lstrip().startswith(b"BEGIN:VCALENDAR"):
                    (ics_dir / f"{player_id}.ics").write_bytes(body)
                    blobs[player_id] = body
                    missing.remove(player_id)
            except Exception:
                pass
    if missing:
        print(f"warning: {len(missing)} player feeds unavailable: {missing[:10]}")
    return players, blobs


def _player_full_name(player: dict[str, Any]) -> str:
    first = str(player.get("firstname") or "").strip()
    last = str(player.get("lastname") or "").strip()
    if player.get("surname_first"):
        return " ".join(part for part in (last, first) if part)
    return " ".join(part for part in (first, last) if part)


def _slug(name: str) -> str:
    import unicodedata

    value = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return value or "player"


def _norm_name(name: str) -> str:
    import unicodedata

    value = unicodedata.normalize("NFKD", name or "").casefold()
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "", value)


def _parse_description(event: Any) -> dict[str, str]:
    raw = event.get("DESCRIPTION")
    text = str(raw or "")
    # icalendar exposes escaped newlines as real newlines; be defensive.
    lines = [line.strip() for line in text.replace("\\n", "\n").splitlines()]
    data: dict[str, str] = {}
    for line in lines:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip()
        value = value.strip()
        if key and value:
            data[key] = _unescape(value)
    return data


def parse_ics(blob: bytes, source_player_id: int) -> list[dict[str, Any]]:
    calendar = Calendar.from_ical(blob)
    matches: list[dict[str, Any]] = []
    for component in calendar.walk():
        if component.name != "VEVENT":
            continue
        uid = str(component.get("UID") or "").strip()
        match = UID_RE.match(uid)
        if not match:
            continue
        summary = _unescape(str(component.get("SUMMARY") or ""))
        summary_match = SUMMARY_RE.match(summary)
        desc = _parse_description(component)
        score1 = int(summary_match.group("s1")) if summary_match and summary_match.group("s1") else 0
        score2 = int(summary_match.group("s2")) if summary_match and summary_match.group("s2") else 0
        start = component.get("DTSTART")
        end = component.get("DTEND")
        start_dt = start.dt if start is not None else None
        end_dt = end.dt if end is not None else None
        if isinstance(start_dt, datetime):
            start_iso = start_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        else:
            start_iso = ""
        if isinstance(end_dt, datetime):
            end_iso = end_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        else:
            end_iso = ""
        status_text = desc.get("Status", "")
        winner_name = ""
        winner_match = WINNER_RE.search(status_text)
        if winner_match:
            winner_name = _unescape(winner_match.group(1)).strip()
        walkover_name = ""
        walkover_match = WALKOVER_RE.search(status_text)
        if walkover_match:
            walkover_name = _unescape(walkover_match.group(1)).strip()
        p1_id = int(match.group("p1"))
        p2_id = int(match.group("p2"))
        winner_id = 0
        if winner_name:
            p1_name = desc.get("Player 1", "")
            p2_name = desc.get("Player 2", "")
            if _norm_name(winner_name) == _norm_name(p1_name):
                winner_id = p1_id
            elif _norm_name(winner_name) == _norm_name(p2_name):
                winner_id = p2_id
        now = datetime.now(timezone.utc)
        unfinished = "unfinished" in status_text.casefold()
        if winner_name:
            # Only an explicit Winner line is authoritative. A partial 0-1
            # score during a live match must not become a "finished" result.
            status = 3
        elif unfinished:
            # A live partial score can outlast DTEND briefly (delays). Keep it
            # in progress for up to 6 hours; old unfinished 0-0 rows fall back.
            if end_dt is None:
                status = 1
            elif end_dt >= now:
                status = 1
            elif score1 + score2 > 0 and end_dt + timedelta(hours=6) >= now:
                status = 1
            else:
                status = 0
        elif score1 + score2 > 0 and (end_dt is None or end_dt < now):
            # A finished draw (e.g. 2-2 in Championship League) has no Winner
            # line but is past its scheduled end.
            status = 3
        elif start_dt is not None and end_dt is not None and start_dt <= now <= end_dt:
            status = 1
        else:
            status = 0
        distance_match = re.search(r"(\d+)\s*frames?", desc.get("Match Distance", ""), re.I)
        distance = int(distance_match.group(1)) if distance_match else 0
        event_name = desc.get("Event") or (summary_match.group("event") if summary_match else "")
        round_name = desc.get("Round") or (summary_match.group("round") if summary_match else "")
        location = desc.get("Location", "")
        city, country = (location.split(",", 1) + [""])[:2] if location else ("", "")
        matches.append(
            {
                "uid": uid,
                "event_id": int(match.group("event")),
                "round": int(match.group("round")),
                "round_name": round_name,
                "distance": distance,
                "player1_id": p1_id,
                "player2_id": p2_id,
                "player1_name": desc.get("Player 1", ""),
                "player2_name": desc.get("Player 2", ""),
                "score1": score1,
                "score2": score2,
                "winner_id": winner_id,
                "winner_name": winner_name,
                "walkover_name": walkover_name,
                "status": status,
                "scheduled_at": start_iso,
                "started_at": start_iso,
                "ended_at": end_iso,
                "event_name": event_name,
                "season": desc.get("Season", ""),
                "venue": desc.get("Venue", ""),
                "city": city.strip(),
                "country": country.strip(),
                "location": location,
                "details_url": desc.get("Details", ""),
                "live_url": desc.get("Live", ""),
                "source_player_id": source_player_id,
            }
        )
    return matches


def build_snapshot(
    players: Iterable[dict[str, Any]], matches: Iterable[dict[str, Any]], *, season: int
) -> tuple[dict[str, Any], dict[str, int]]:
    player_rows: dict[int, dict[str, Any]] = {}
    name_to_id: dict[str, int] = {}
    id_alias: dict[int, int] = {}
    for player in players:
        pid = int(player["player_id"])
        name = _player_full_name(player)
        key = _norm_name(name)
        # The production API occasionally overlaps with qualifier-only rows from
        # the ICS feed; keep one canonical row per normalized name.
        if key and key in name_to_id:
            id_alias[pid] = name_to_id[key]
            continue
        position = int(player.get("position") or 0)
        row = {
            "id": pid,
            "slug": _slug(name),
            "first_name": str(player.get("firstname") or ""),
            "last_name": str(player.get("lastname") or ""),
            "display_name": name,
            "name_zh": "",
            "nationality": str(player.get("nationality") or ""),
            "country_code": "",
            "born": str(player.get("born") or ""),
            "turned_pro": 0,
            "highest_rank": 0,
            "num_ranking_titles": int(player.get("num_ranking_titles") or 0),
            "num_maximums": 0,
            "wikipedia_url": "",
            "ranking": {
                "position": position,
                "points": float(player.get("sum_value") or 0),
                "ranking_type": "MoneyRankings",
                "captured_on": str(player.get("last_updated") or "")[:10] or date.today().isoformat(),
            },
        }
        player_rows[pid] = row
        id_alias[pid] = pid
        if key:
            name_to_id[key] = pid
    # De-duplicate by UID; merge names across feeds.
    unique: dict[str, dict[str, Any]] = {}
    for item in matches:
        uid = item["uid"]
        if uid not in unique:
            unique[uid] = item
        else:
            current = unique[uid]
            for key in ("player1_name", "player2_name", "details_url", "live_url"):
                if not current.get(key) and item.get(key):
                    current[key] = item[key]
    # Qualifiers and non-ranked entrants are not in the top-128 players API.
    # Keep their matches by materialising a minimal player row from the ICS
    # description, instead of silently dropping the match.
    taken_slugs = {row["slug"] for row in player_rows.values()}
    def ensure_player(player_id: int, name: str) -> int | None:
        if player_id in id_alias:
            return id_alias[player_id]
        if not name.strip():
            return None
        if re.fullmatch(r"(?i)tbd|tba|unknown|bye|vacant", name.strip()):
            return None
        key = _norm_name(name)
        if key and key in name_to_id:
            id_alias[player_id] = name_to_id[key]
            return name_to_id[key]
        base_slug = _slug(name)
        slug = base_slug
        suffix = 2
        while slug in taken_slugs:
            slug = f"{base_slug}-{suffix}"
            suffix += 1
        taken_slugs.add(slug)
        player_rows[player_id] = {
            "id": player_id,
            "slug": slug,
            "first_name": "",
            "last_name": "",
            "display_name": name,
            "name_zh": "",
            "nationality": "",
            "country_code": "",
            "born": "",
            "turned_pro": 0,
            "highest_rank": 0,
            "num_ranking_titles": 0,
            "num_maximums": 0,
            "wikipedia_url": "",
        }
        id_alias[player_id] = player_id
        if key:
            name_to_id[key] = player_id
        return player_id

    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    canonical_matches: dict[tuple[int, int, int, int], dict[str, Any]] = {}
    for item in unique.values():
        raw_p1 = item["player1_id"]
        raw_p2 = item["player2_id"]
        # The legacy UID stores p<low>-p<high> (sorted IDs), while DESCRIPTION
        # keeps the actual Player 1/Player 2 order. Resolve by name where
        # possible; otherwise fall back to the UID IDs.
        name1 = _norm_name(item.get("player1_name", ""))
        name2 = _norm_name(item.get("player2_name", ""))
        p1 = name_to_id.get(name1) if name1 else None
        p2 = name_to_id.get(name2) if name2 else None
        if p1 is None and p2 is not None:
            # Pick the UID ID on the other side so an unknown qualifier cannot
            # collapse onto the already-resolved opponent (p1 == p2).
            candidate = raw_p1 if raw_p1 != p2 else raw_p2
            p1 = ensure_player(candidate, item.get("player1_name", ""))
        elif p2 is None and p1 is not None:
            candidate = raw_p2 if raw_p2 != p1 else raw_p1
            p2 = ensure_player(candidate, item.get("player2_name", ""))
        else:
            if p1 is None:
                p1 = ensure_player(raw_p1, item.get("player1_name", ""))
            if p2 is None:
                p2 = ensure_player(raw_p2, item.get("player2_name", ""))
        if p1 is None or p2 is None:
            continue
        if p1 == p2:
            continue
        item["player1_id"] = p1
        item["player2_id"] = p2
        walkover_name = _norm_name(str(item.get("walkover_name", "")))
        if walkover_name and walkover_name == name1:
            item["walkover1"] = True
        if walkover_name and walkover_name == name2:
            item["walkover2"] = True
        winner_name = _norm_name(str(item.get("winner_name", "")))
        if winner_name and winner_name in name_to_id:
            item["winner_id"] = name_to_id[winner_name]
        elif item.get("winner_id") == raw_p1:
            item["winner_id"] = p1
        elif item.get("winner_id") == raw_p2:
            item["winner_id"] = p2
        elif item.get("winner_id") not in (0, None):
            # Winner name did not map; do not invent it from a score.
            item["winner_id"] = 0
        if re.fullmatch(r"(?i)tbd|tba|unknown|bye|vacant", (item.get("player1_name") or "").strip()):
            continue
        if re.fullmatch(r"(?i)tbd|tba|unknown|bye|vacant", (item.get("player2_name") or "").strip()):
            continue
        if p1 == p2:
            continue
        if not item.get("scheduled_at"):
            continue
        # Different source feeds can expose the same real match under different
        # raw UIDs after a player-ID alias merge. Collapse by event/round/pair.
        key = (item["event_id"], item["round"], min(p1, p2), max(p1, p2))
        current = canonical_matches.get(key)
        if current is None:
            canonical_matches[key] = item
        else:
            # Prefer the copy that has an explicit result; otherwise keep the
            # richer naming/details copy.
            if item.get("winner_id") and not current.get("winner_id"):
                canonical_matches[key] = item
            else:
                for field in ("player1_name", "player2_name", "details_url", "live_url"):
                    if not current.get(field) and item.get(field):
                        current[field] = item[field]
    # A player cannot meet the same opponent twice in one knockout event.
    # Two such source rows (different rounds, conflicting winners) are data
    # conflicts, not fixtures; quarantine the pair rather than publish one.
    pair_rounds: dict[tuple[int, int, int], set[int]] = defaultdict(set)
    for item in canonical_matches.values():
        pair_rounds[
            (item["event_id"], min(item["player1_id"], item["player2_id"]), max(item["player1_id"], item["player2_id"]))
        ].add(item["round"])
    conflicted = {pair for pair, rounds in pair_rounds.items() if len(rounds) > 1}
    conflict_events: set[int] = set()
    quarantined: list[dict[str, Any]] = []
    by_pair: dict[tuple[int, int, int], list[dict[str, Any]]] = defaultdict(list)
    for item in canonical_matches.values():
        pair = (
            item["event_id"],
            min(item["player1_id"], item["player2_id"]),
            max(item["player1_id"], item["player2_id"]),
        )
        by_pair[pair].append(item)
    for pair, rows in by_pair.items():
        if pair not in conflicted:
            continue
        # Keep the later-round result (normally the final) as the canonical row;
        # quarantine the earlier contradictory row instead of deleting both.
        rows.sort(
            key=lambda item: (
                int(item.get("round") or 0),
                item.get("scheduled_at") or "",
                int(item.get("winner_id") or 0),
            ),
            reverse=True,
        )
        kept = rows[0]
        grouped[kept["event_id"]].append(kept)
        conflict_events.add(kept["event_id"])
        quarantined.extend(rows[1:])
    for item in canonical_matches.values():
        pair = (
            item["event_id"],
            min(item["player1_id"], item["player2_id"]),
            max(item["player1_id"], item["player2_id"]),
        )
        if pair not in conflicted:
            grouped[item["event_id"]].append(item)
    events: list[dict[str, Any]] = []
    event_meta: dict[int, dict[str, Any]] = {}
    for event_id, rows in grouped.items():
        names = Counter(row["event_name"] for row in rows if row["event_name"])
        name = names.most_common(1)[0][0] if names else f"Event {event_id}"
        rows.sort(key=lambda row: (row["round"], row["scheduled_at"]))
        starts = [row["scheduled_at"][:10] for row in rows if row["scheduled_at"]]
        ends = [row["ended_at"][:10] for row in rows if row["ended_at"]]
        rounds = []
        by_round: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            by_round[row["round"]].append(row)
        for round_no, round_rows in sorted(by_round.items()):
            round_name = Counter(r["round_name"] for r in round_rows if r["round_name"]).most_common(1)
            distances = Counter(r.get("distance") or 0 for r in round_rows if r.get("distance"))
            rounds.append(
                {
                    "round": round_no,
                    "name": round_name[0][0] if round_name else f"Round {round_no}",
                    "main_event": 1,
                    "distance": distances.most_common(1)[0][0] if distances else 0,
                    "num_matches": len(round_rows),
                }
            )
        venue = Counter(row["venue"] for row in rows if row["venue"]).most_common(1)
        city = Counter(row["city"] for row in rows if row["city"]).most_common(1)
        country = Counter(row["country"] for row in rows if row["country"]).most_common(1)
        season_value = Counter(row["season"] for row in rows if row["season"]).most_common(1)
        event = {
            "id": event_id,
            "slug": _slug(name) + "-" + str(season_value[0][0] if season_value else season),
            "name": name,
            "short_name": name,
            "name_zh": "",
            "season": int(season_value[0][0]) if season_value and str(season_value[0][0]).isdigit() else season,
            "start_date": min(starts) if starts else "",
            "end_date": max(ends) if ends else (max(starts) if starts else ""),
            "venue": venue[0][0] if venue else "",
            "city": city[0][0] if city else "",
            "country": country[0][0] if country else "",
            "type": "",
            "ranking_type": "",
            "format": "",
            "num_competitors": 0,
            "num_upcoming": sum(1 for row in rows if row["status"] == 0),
            "num_active": sum(1 for row in rows if row["status"] == 1),
            "num_results": sum(1 for row in rows if row["status"] == 3),
            "defending_champion": 0,
            "previous_edition": 0,
            "tour": "Main Tour",
            "data_conflict": event_id in conflict_events,
            "url": "https://www.snooker.org/",
            "rounds": rounds,
        }
        events.append(event)
        event_meta[event_id] = event
    match_rows: list[dict[str, Any]] = []
    counters: dict[tuple[int, int], int] = defaultdict(int)
    for event_id, rows in grouped.items():
        rows.sort(key=lambda row: (row["round"], row["scheduled_at"], row["uid"]))
        for row in rows:
            key = (event_id, row["round"])
            counters[key] += 1
            match_rows.append(
                {
                    "event_id": event_id,
                    "round": row["round"],
                    "match_no": counters[key],
                    "player1_id": row["player1_id"],
                    "player2_id": row["player2_id"],
                    "score1": row["score1"],
                    "score2": row["score2"],
                    "winner_id": row["winner_id"],
                    "status": row["status"],
                    "table_no": 0,
                    "walkover1": bool(row.get("walkover1", False)),
                    "walkover2": bool(row.get("walkover2", False)),
                    "estimated": False,
                    "scheduled_at": row["scheduled_at"],
                    "started_at": row["started_at"],
                    "ended_at": row["ended_at"],
                    "note": row.get("round_name", ""),
                    "extended_note": "",
                    "details_url": row.get("details_url", ""),
                    "live_url": row.get("live_url", ""),
                }
            )
    snapshot_doc = {
        "schema_version": 1,
        "source": "production calendar ICS + players API (no snooker.org call)",
        "season": season,
        "season_label": f"{season}/{str(season + 1)[-2:]}",
        "as_of": datetime.now(timezone.utc).date().isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "players": list(player_rows.values()),
        "events": sorted(events, key=lambda event: (event["start_date"], event["name"])),
        "matches": match_rows,
    }
    stats = {
        "players": len(player_rows),
        "quarantined_pair_conflicts": len(conflicted),
        "quarantined_matches": len(quarantined),
        "conflict_events": len(conflict_events),
        "events": len(events),
        "matches": len(match_rows),
        "unique_uids": len(unique),
        "dropped_unknown_players": sum(
            1 for item in unique.values()
            if item["player1_id"] not in player_rows or item["player2_id"] not in player_rows
        ),
    }
    return snapshot_doc, stats


def import_production(
    *,
    base_url: str,
    ics_dir: Path,
    out: Path,
    db_path: Path,
    site_out: Path | None = None,
    site_base: str | None = None,
    season: int = 2026,
    players_json: Path | None = None,
    retry_missing: bool = True,
    refresh: bool = False,
    skip_players: Iterable[int] = (),
) -> dict[str, Any]:
    players, blobs = fetch_production(
        base_url,
        ics_dir,
        retry_missing=retry_missing,
        players_json=players_json,
        refresh=refresh,
        skip_players=skip_players,
    )
    all_matches: list[dict[str, Any]] = []
    for player_id, blob in blobs.items():
        all_matches.extend(parse_ics(blob, player_id))
    snapshot_doc, stats = build_snapshot(players, all_matches, season=season)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(db_path)
    try:
        db.migrate(conn)
        ingested = snapshot.ingest_snapshot(
            conn, snapshot_doc, source="production_ics", target=str(out)
        )
        from dataclasses import asdict
        stats["ingested"] = asdict(ingested)
    finally:
        conn.close()
    if site_out is not None:
        build.build_site(
            db_path,
            site_out,
            base_url=site_base or "https://snookeralmanac.arkady14.site",
            sitemap=True,
        )
        stats["site"] = str(site_out)
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import the production Snooker calendar snapshot")
    parser.add_argument("--base-url", default="https://snookerapis.arkady14.fun")
    parser.add_argument("--ics-dir", default="/tmp/prod-ics")
    parser.add_argument("--out", default="fixtures/production_snapshot.json")
    parser.add_argument("--db", default="data/prod.db")
    parser.add_argument("--site-out", default=None)
    parser.add_argument("--site-base", default="https://snookeralmanac.arkady14.site")
    parser.add_argument("--season", type=int, default=2026)
    parser.add_argument("--players-json", default=None, help="cached players JSON (skip players API)")
    parser.add_argument("--no-retry-missing", action="store_true")
    parser.add_argument("--refresh", action="store_true", help="re-fetch every player ICS; keep cache only as fallback")
    parser.add_argument("--skip-player", action="append", type=int, default=[], metavar="ID")
    args = parser.parse_args(argv)
    stats = import_production(
        base_url=args.base_url,
        ics_dir=Path(args.ics_dir),
        out=Path(args.out),
        db_path=Path(args.db),
        site_out=Path(args.site_out) if args.site_out else None,
        site_base=args.site_base,
        season=args.season,
        players_json=Path(args.players_json) if args.players_json else None,
        retry_missing=not args.no_retry_missing,
        refresh=args.refresh,
        skip_players=args.skip_player,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
