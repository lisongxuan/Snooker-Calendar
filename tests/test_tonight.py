"""Home-page Tonight / This week block (Beijing time, UTC+8)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


from almanac import build, db
from almanac.models import Event, Match, MatchContext, Player

BEIJING = timezone(timedelta(hours=8))

EVENT = Event(id=1, slug="uk-championship", name="UK Championship", name_zh="英锦赛")
PLAYER1 = Player(id=1, slug="ding-junhui", display_name="Ding Junhui", name_zh="丁俊晖")
PLAYER2 = Player(id=2, slug="judd-trump", display_name="Judd Trump", name_zh="贾德·特鲁姆普")


def beijing(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=BEIJING)


def match_at(
    start: datetime | str,
    *,
    match_id: int = 1,
    status: int = 0,
    note: str = "",
    winner_id: int = 0,
    score1: int = 0,
    score2: int = 0,
) -> MatchContext:
    """A scheduled match starting at ``start`` (aware datetime or ISO text)."""
    if isinstance(start, str):
        parsed = datetime.fromisoformat(start)
        start = parsed if parsed.tzinfo else parsed.replace(tzinfo=BEIJING)
    scheduled = start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    match = Match(
        id=match_id,
        event_id=EVENT.id,
        round=1,
        match_no=match_id,
        player1_id=PLAYER1.id,
        player2_id=PLAYER2.id,
        status=status,
        scheduled_at=scheduled,
        note=note,
        winner_id=winner_id,
        score1=score1,
        score2=score2,
        uid=f"match-{match_id}",
    )
    return MatchContext(match=match, event=EVENT, player1=PLAYER1, player2=PLAYER2)


def test_tonight_window_is_half_open_1800_to_0600():
    # 04:00 Beijing: tonight's window has not opened yet today.
    now = beijing("2026-12-04T04:00:00")
    contexts = [
        match_at("2026-12-04T17:59:00", match_id=1),
        match_at("2026-12-04T18:00:00", match_id=2),
        match_at("2026-12-04T23:30:00", match_id=3),
        match_at("2026-12-05T05:59:00", match_id=4),
        match_at("2026-12-05T06:00:00", match_id=5),
        match_at("2026-12-05T12:00:00", match_id=6),
    ]

    tonight = build.home_schedule(contexts, now)["tonight"]

    assert [row["time"] for row in tonight] == ["18:00", "23:30", "05:59"]
    assert [row["date"] for row in tonight] == [
        "2026-12-04",
        "2026-12-04",
        "2026-12-05",
    ]


def test_tonight_excludes_matches_that_started_before_build_now():
    now = beijing("2026-12-04T20:00:00")
    contexts = [
        # Already started: live or not, it is not "upcoming" for this block.
        match_at("2026-12-04T18:00:00", match_id=1, status=1),
        match_at("2026-12-04T19:30:00", match_id=2),
        match_at("2026-12-04T20:00:00", match_id=3),
        match_at("2026-12-04T21:00:00", match_id=4),
    ]

    tonight = build.home_schedule(contexts, now)["tonight"]

    assert [row["time"] for row in tonight] == ["20:00", "21:00"]


def test_finished_cancelled_and_stale_rows_are_never_scheduled():
    now = beijing("2026-12-04T04:00:00")
    contexts = [
        match_at("2026-12-04T19:00:00", match_id=1, status=3, winner_id=1, score1=5, score2=3),
        match_at("2026-12-04T20:00:00", match_id=2, note="Match cancelled"),
        match_at("2026-12-03T20:00:00", match_id=3),
        match_at("2026-12-04T21:00:00", match_id=4),
    ]

    schedule = build.home_schedule(contexts, now)

    assert [row["time"] for row in schedule["tonight"]] == ["21:00"]
    assert sum(len(day["matches"]) for day in schedule["week_days"]) == 1


def test_beijing_time_format_and_display_fields():
    # 10:05 UTC is 18:05 in Beijing on the same day.
    now = beijing("2026-12-04T04:00:00")
    context = match_at("2026-12-04T10:05:00+00:00", match_id=1)

    row = build.home_schedule([context], now)["tonight"][0]

    assert row["time"] == "18:05"
    assert row["date"] == "2026-12-04"
    assert row["start_at"].endswith("Z")
    assert row["player1_name"] == "Ding Junhui"
    assert row["player2_name"] == "Judd Trump"
    assert row["event"].name == "UK Championship"
    assert row["round_en"] == "Round 1"
    assert row["round_zh"] == "第 1 轮"
    assert row["status_en"] == "Scheduled"
    assert row["status_zh"] == "已排期"


def test_tonight_and_each_week_day_are_capped_at_twelve():
    now = beijing("2026-12-04T04:00:00")
    contexts = [
        match_at(
            beijing("2026-12-04T18:00:00") + timedelta(minutes=5 * index),
            match_id=index + 1,
        )
        for index in range(15)
    ] + [
        match_at(
            beijing("2026-12-06T12:00:00") + timedelta(minutes=5 * index),
            match_id=100 + index,
        )
        for index in range(13)
    ]

    schedule = build.home_schedule(contexts, now)

    assert len(schedule["tonight"]) == 12
    assert schedule["tonight"][0]["time"] == "18:00"
    assert schedule["tonight"][-1]["time"] == "18:55"
    day_two = schedule["week_days"][2]
    assert len(day_two["matches"]) == 12
    assert day_two["matches"][0]["time"] == "12:00"
    assert day_two["matches"][-1]["time"] == "12:55"


def test_week_days_are_seven_beijing_dates_starting_today():
    now = beijing("2026-12-04T04:00:00")
    contexts = [
        match_at("2026-12-03T23:00:00", match_id=1),  # yesterday: excluded
        match_at("2026-12-04T12:00:00", match_id=2),
        match_at("2026-12-04T20:00:00", match_id=3),
        match_at("2026-12-10T23:59:00", match_id=4),  # day 6
        match_at("2026-12-11T00:00:00", match_id=5),  # day 7: excluded
    ]

    schedule = build.home_schedule(contexts, now)
    week = schedule["week_days"]

    assert len(week) == 7
    assert [day["date"] for day in week] == [
        "2026-12-04",
        "2026-12-05",
        "2026-12-06",
        "2026-12-07",
        "2026-12-08",
        "2026-12-09",
        "2026-12-10",
    ]
    assert [row["time"] for row in week[0]["matches"]] == ["12:00", "20:00"]
    assert week[0]["relative_zh"] == "今天"
    assert week[1]["relative_zh"] == "明天"
    assert week[1]["weekday_zh"] == "周六"
    assert [row["time"] for row in week[6]["matches"]] == ["23:59"]
    assert schedule["has_week_matches"] is True


def test_week_prefers_beijing_date_not_utc_date():
    # 17:30 UTC on 4 Dec is already 01:30 on 5 Dec in Beijing.
    now = beijing("2026-12-04T04:00:00")
    context = match_at("2026-12-04T17:30:00+00:00", match_id=1)

    schedule = build.home_schedule([context], now)

    assert [row["time"] for row in schedule["tonight"]] == ["01:30"]
    assert schedule["tonight"][0]["date"] == "2026-12-05"
    assert schedule["week_days"][0]["matches"] == []
    assert schedule["week_days"][1]["date"] == "2026-12-05"
    assert schedule["week_days"][1]["matches"][0]["time"] == "01:30"


def test_empty_schedule_has_empty_tonight_and_no_week_matches():
    schedule = build.home_schedule([], beijing("2026-12-04T04:00:00"))

    assert schedule["tonight"] == []
    assert len(schedule["week_days"]) == 7
    assert all(day["matches"] == [] for day in schedule["week_days"])
    assert schedule["has_week_matches"] is False


def test_home_page_renders_tonight_section_between_subscribe_and_upcoming(site):
    html = (site.dist / "index.html").read_text(encoding="utf-8")

    subscribe = html.index('id="subscribe"')
    tonight = html.index('id="tonight"')
    upcoming = html.index('id="upcoming-heading"')
    assert subscribe < tonight < upcoming
    assert "今晚 / 本周" in html
    assert "北京时间 UTC+8" in html
    section = html[tonight:upcoming]
    assert "今晚" in section and "本周" in section
    assert "北京" in section
    # The block is responsive cards, not another horizontally scrolling table.
    assert "tonight-layout" in section
    assert "table-wrap" not in section
    assert "data-table" not in section
    # The header UTC/local toggle must not rewrite the explicitly Beijing-time
    # clock into the visitor's device zone.
    assert 'data-tz="fixed"' in section
    assert "closest('[data-tz=\"fixed\"]')" in html


def test_home_page_empty_schedule_copy_is_bilingual(tmp_path):
    db_path = tmp_path / "empty.db"
    conn = db.init_db(db_path)
    conn.close()
    out = tmp_path / "dist"
    build.build_site(db_path, out, base_url="http://127.0.0.1:8091")

    html = (out / "index.html").read_text(encoding="utf-8")
    assert "今晚没有已排比赛" in html
    assert "No matches scheduled for tonight." in html
    assert "本周没有已排比赛" in html
    assert "No matches scheduled in the next 7 days." in html


def test_tonight_css_stacks_and_never_min_widths_the_schedule(site):
    css = (site.dist / "assets" / "style.css").read_text(encoding="utf-8")

    assert ".tonight-layout" in css
    assert "@media (max-width: 900px)" in css
    assert ".schedule-row" in css
    assert "grid-template-columns: 3.45rem minmax(0, 1fr);" in css
    # A min-width on a card/row would force horizontal scrolling on phones.
    tonight_css = css[css.index("Home: Tonight / This week") :]
    assert "min-width: 640px" not in tonight_css
