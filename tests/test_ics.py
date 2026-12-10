from __future__ import annotations

import copy
from dataclasses import replace

import pytest
from icalendar import Calendar

from almanac import db, ics
from almanac.models import Player


def _site_data(conn):
    return db.load_site_data(conn)


def _contexts_for(data, player_id):
    return [context for context in data.contexts if context.has_player(player_id)]


def _feed_map(payload: bytes) -> dict[str, object]:
    calendar = Calendar.from_ical(payload)
    return {str(event["UID"]): event for event in calendar.walk("VEVENT")}


def test_player_feed_is_valid_rfc5545(ingested):
    data = _site_data(ingested.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    contexts = _contexts_for(data, player.id)
    payload = ics.build_player_feed(player, contexts, season_label=data.season_label)
    calendar = Calendar.from_ical(payload)
    assert str(calendar.get("PRODID")).startswith("-//Snooker Almanac")
    assert str(calendar.get("VERSION")) == "2.0"
    assert calendar.get("REFRESH-INTERVAL") is not None
    events = calendar.walk("VEVENT")
    assert len(events) == 3
    uids = [str(event["UID"]) for event in events]
    assert len(uids) == len(set(uids)) == 3
    for event in events:
        assert event["DTSTART"].dt.tzinfo is not None
        assert event["DTSTART"].dt.utcoffset().total_seconds() == 0
        assert event["DTEND"].dt > event["DTSTART"].dt
        assert int(event["SEQUENCE"]) >= 0
        assert str(event["STATUS"]) == "CONFIRMED"
        assert "Data source: snooker.org" in str(event["DESCRIPTION"])
        assert "World Ranking" not in str(event["DESCRIPTION"])
        assert "Ranking Titles" not in str(event["DESCRIPTION"])


def test_event_and_player_feeds_share_the_same_vevent(site):
    player_payload = (site.dist / "ics" / "ding-junhui.ics").read_bytes()
    event_payload = (site.dist / "ics" / "event-2026-uk-championship.ics").read_bytes()
    player_events = _feed_map(player_payload)
    event_events = _feed_map(event_payload)
    shared = set(player_events) & set(event_events)
    assert len(shared) == 2
    for uid in shared:
        left = player_events[uid]
        right = event_events[uid]
        assert left.to_ical() == right.to_ical()
        assert int(left["SEQUENCE"]) == int(right["SEQUENCE"])


def test_sequence_bumps_once_and_rebuild_is_stable(ingested):
    data = _site_data(ingested.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    before = ics.build_player_feed(
        player, _contexts_for(data, player.id), season_label=data.season_label
    )
    again = ics.build_player_feed(
        player, _contexts_for(data, player.id), season_label=data.season_label
    )
    assert before == again
    assert all(int(event["SEQUENCE"]) == 0 for event in _feed_map(before).values())

    changed = copy.deepcopy(ingested.data)
    for match in changed["matches"]:
        if (match["event_id"], match["round"], match["match_no"]) == (2797, 13, 2):
            match["score1"] = 3
            match["score2"] = 1
            match["status"] = 1
    from almanac import snapshot

    snapshot.ingest_snapshot(ingested.conn, changed, source="fixture")
    data = _site_data(ingested.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    after = ics.build_player_feed(
        player, _contexts_for(data, player.id), season_label=data.season_label
    )
    after_map = _feed_map(after)
    assert int(after_map["snooker-2026-uk-championship-r13-m2@snooker-calendar"]["SEQUENCE"]) == 1
    assert int(after_map["snooker-2026-uk-championship-r9-m2@snooker-calendar"]["SEQUENCE"]) == 0
    # A second build does not bump anything.
    rebuilt = ics.build_player_feed(
        player, _contexts_for(data, player.id), season_label=data.season_label
    )
    assert rebuilt == after


def test_ranking_changes_do_not_change_ics_bytes(ingested):
    from almanac import snapshot

    data = _site_data(ingested.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    before = ics.build_player_feed(
        player, _contexts_for(data, player.id), season_label=data.season_label
    )
    changed = copy.deepcopy(ingested.data)
    for item in changed["players"]:
        item["ranking"]["position"] = 2
        item["ranking"]["points"] = 1
    snapshot.ingest_snapshot(ingested.conn, changed, source="fixture")
    data = _site_data(ingested.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    after = ics.build_player_feed(
        player, _contexts_for(data, player.id), season_label=data.season_label
    )
    assert before == after
    assert b"World Ranking" not in after
    assert b"Ranking Titles" not in after


def test_ics_contains_table_time_score_and_location(ingested):
    data = _site_data(ingested.conn)
    event_payload = ics.build_event_feed(
        next(event for event in data.events if event.slug == "2026-uk-championship"),
        [context for context in data.contexts if context.event.slug == "2026-uk-championship"],
    )
    events = _feed_map(event_payload)
    target = events["snooker-2026-uk-championship-r9-m2@snooker-calendar"]
    assert "Ding Junhui" in str(target["SUMMARY"])
    assert "6-4" in str(target["SUMMARY"])
    assert "Table 2" in str(target["LOCATION"])
    assert "Score: 6-4" in str(target["DESCRIPTION"])
    assert "Table: 2" in str(target["DESCRIPTION"])


def test_cancelled_match_gets_cancelled_status(ingested):
    from almanac import snapshot

    changed = copy.deepcopy(ingested.data)
    for match in changed["matches"]:
        if (match["event_id"], match["round"], match["match_no"]) == (2797, 9, 2):
            match["note"] = "Match cancelled by the referee."
    snapshot.ingest_snapshot(ingested.conn, changed, source="fixture")
    data = _site_data(ingested.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    payload = ics.build_player_feed(
        player, _contexts_for(data, player.id), season_label=data.season_label
    )
    target = _feed_map(payload)["snooker-2026-uk-championship-r9-m2@snooker-calendar"]
    assert str(target["STATUS"]) == "CANCELLED"
    assert str(target["SUMMARY"]).startswith("[CANCELLED]")
    assert "Match status: Cancelled" in str(target["DESCRIPTION"])


def test_empty_player_feed_is_valid():
    player = Player(id=999, slug="nobody", display_name="Nobody")
    payload = ics.build_player_feed(player, [])
    calendar = Calendar.from_ical(payload)
    assert len(calendar.walk("VEVENT")) == 0
    assert str(calendar.get("X-WR-CALNAME")) == "Snooker Calendar — Nobody"


def test_duplicate_uid_is_rejected(ingested):
    data = _site_data(ingested.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    context = _contexts_for(data, player.id)[0]
    duplicate = replace(context, match=replace(context.match, uid=context.uid))
    with pytest.raises(ics.IcsError):
        ics.build_player_feed(player, [context, duplicate])


def test_make_uid_includes_match_number():
    first = ics.make_uid("2026-uk-championship", 13, 1)
    second = ics.make_uid("2026-uk-championship", 13, 2)
    assert first != second
    assert "-r13-m1@" in first
    assert "-r13-m2@" in second
    assert first.endswith("@snooker-calendar")


def test_deleted_match_is_published_as_cancelled(site):
    data = _site_data(site.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    contexts = _contexts_for(data, player.id)
    original = contexts[0]
    cancelled = replace(original, match=replace(original.match, is_deleted=True))
    payload = ics.build_player_feed(
        player, [ctx for ctx in contexts if ctx.uid != cancelled.uid], cancelled=[cancelled]
    )
    events = _feed_map(payload)
    event = events[cancelled.uid]
    assert str(event["STATUS"]) == "CANCELLED"
    assert "Cancelled" in str(event["X-SNOOKER-STATUS"])
    assert int(event["SEQUENCE"]) >= 1


def test_cancelled_summary_is_labelled(site):
    data = _site_data(site.conn)
    player = next(player for player in data.players if player.slug == "ding-junhui")
    context = _contexts_for(data, player.id)[0]
    cancelled = replace(context, match=replace(context.match, is_deleted=True))
    payload = ics.build_player_feed(player, [], cancelled=[cancelled])
    event = _feed_map(payload)[cancelled.uid]
    assert str(event["SUMMARY"]).startswith("[CANCELLED]")
