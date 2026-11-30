"""ICS 生成 / 状态 / 原子写 / GC / 去重 的 hermetic 单元测试

运行方式（无需数据库、无需网络）：

    /tmp/impl-snooker/venv/bin/python -m pytest backend/test_ics_generation.py -q

覆盖（对应 2026-11 维护需求 12 项中的 1-8、11）：
    a. 同数据生成两次 → 第二次返回旧字节（未变跳过）
    b. 改 1 场比赛比分 → 该事件 SEQUENCE+1，其余事件 SEQUENCE 不变（逐事件）
    c. 稳定 UID：match.ID 变化不影响 UID；同一场比赛在双方日历中 UID 相同
    d. REFRESH-INTERVAL 存在、类型为 vDuration、序列化为 PT3H
    e. CANCELLED / CONFIRMED（Note/ExtendedNote 关键词）
    f. _calendar_refresh_hours 从 [database] 段读取（回退 [api] / 默认 180）
    g. atomic_write 内容正确、无残留 tmp；cleanup_stale_tmp 只清超龄 tmp
    h. gc_orphan_calendars 删除孤儿、保留在册、非数字文件不碰、dry_run
    i. 球员去重（batch / fetch_players / query_data 三处）
    其他：DB 不可用降级、旧 ICS 状态继承、新事件 seq=0、排序、指纹排除易变字段、
          损坏旧文件不崩溃。

所有 DB / API 访问都被 `_hermetic_db` autouse fixture 替换成 stub：本测试文件
永远不连生产库、不调用 api.snooker.org。
"""
import os
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from icalendar import Calendar, vDuration

import batch_ics_generator as batch
import ics_io
import ics_state
import player_matches_to_ics as pm
from fetch_players import _dedupe_rankings
from query_data import _dedupe_ranking_players

NOW = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
LATER = NOW + timedelta(hours=3)

PLAYER_INFOS = {
    1: {
        'type': 1, 'firstname': 'Alpha', 'lastname': 'One', 'surname_first': False,
        'nationality': 'England', 'born': '1990-01-01', 'num_ranking_titles': 2,
    },
    2: {
        'type': 1, 'firstname': 'Beta', 'lastname': 'Two', 'surname_first': False,
        'nationality': 'Scotland', 'born': '1992-02-02', 'num_ranking_titles': 1,
    },
}

EVENT_INFO = {
    'name': 'Test Open', 'season': 2026, 'venue': 'Test Arena',
    'city': 'London', 'country': 'England',
}
ROUND_INFO = {
    'round_name': 'Round 2', 'distance': 9, 'note': None,
    'actual_money': None, 'currency': None,
}


# ---------------------------------------------------------------------------
# 测试基线数据 / 工具
# ---------------------------------------------------------------------------

def _make_match(**overrides):
    """构造一个假的 snooker Match 对象（api.snooker.org Match 模型字段）。"""
    data = dict(
        ID=9001,
        EventID=501,
        Round=2,
        Number=3,
        Player1ID=1,
        Player2ID=2,
        Score1=0,
        Score2=0,
        WinnerID=0,
        StartDate=None,
        EndDate=None,
        ScheduledDate='2026-01-15T12:00:00Z',
        Estimated=False,
        DetailsUrl='https://api.snooker.org/?t=5&m=9001',
        Note=None,
        ExtendedNote=None,
        TableNo=1,
        Unfinished=False,
        Walkover1=False,
        Walkover2=False,
        LiveUrl=None,
    )
    data.update(overrides)
    return SimpleNamespace(**data)


def _raise_network(*args, **kwargs):  # pragma: no cover - 触发即测试失败
    raise AssertionError('hermetic test attempted DB/API access')


class FakeStateStore:
    """ics_event_state 的内存替身（可断言 load/save 行为）。"""

    def __init__(self, initial=None):
        self.states = {uid: dict(state) for uid, state in (initial or {}).items()}
        self.loaded_uids = []
        self.saved = []

    def is_available(self):
        return True

    def load_states(self, uids):
        self.loaded_uids.append(list(uids))
        return {uid: dict(self.states[uid]) for uid in uids if uid in self.states}

    def save_states(self, states):
        for state in states:
            self.states[state['uid']] = dict(state)
            self.saved.append(dict(state))
        return len(states)


class BrokenStateStore:
    """模拟 DB 故障：load/save 都抛异常，生成必须仍然成功。"""

    def is_available(self):
        raise RuntimeError('db down')

    def load_states(self, uids):
        raise RuntimeError('db down')

    def save_states(self, states):
        raise RuntimeError('db down')


@pytest.fixture(autouse=True)
def _hermetic_db(monkeypatch):
    """把 create_match_event 内部的所有 DB/网络查询替换成固定数据。"""
    monkeypatch.setattr(pm, 'get_player_info', lambda pid: PLAYER_INFOS.get(pid))
    monkeypatch.setattr(pm, 'query_event_info', lambda event_id: dict(EVENT_INFO))
    monkeypatch.setattr(pm, 'query_round_info', lambda event_id, round_no: dict(ROUND_INFO))
    monkeypatch.setattr(pm, 'query_player_ranking', lambda pid: {'position': pid, 'sum_value': 0})
    monkeypatch.setattr(pm, 'fetch_single_player', _raise_network)
    monkeypatch.setattr(pm, 'query_player_info', lambda pid: PLAYER_INFOS.get(pid))


def _parse(data):
    return Calendar.from_ical(data)


def _events(data):
    return list(_parse(data).walk('VEVENT'))


def _events_by_uid(data):
    return {str(event['UID']): event for event in _events(data)}


def _int_prop(event, name):
    return int(str(event[name]))


def _write_ics(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _build(matches, *, store=None, previous=None, now=NOW, year=2026):
    return pm.build_calendar(
        matches,
        PLAYER_INFOS[1],
        year,
        previous_ics_path=str(previous) if previous else None,
        state_store=store if store is not None else FakeStateStore(),
        now=now,
    )


# ===========================================================================
# a. 同数据生成两次 → 第二次返回旧字节（未变跳过）
# ===========================================================================

def test_unchanged_regeneration_returns_previous_bytes(tmp_path):
    store = FakeStateStore()
    matches = [_make_match(), _make_match(ID=9002, Number=4,
                                          ScheduledDate='2026-02-10T12:00:00Z')]

    first = _build(matches, store=store)
    path = _write_ics(tmp_path, '1.ics', first)

    second = _build(matches, store=store, previous=path, now=LATER)

    assert second == first, 'content unchanged must return previous bytes verbatim'
    # 文件未重写的前提：日历级哈希一致
    hash_line = [line for line in first.decode().splitlines()
                 if line.startswith('X-SNOOKER-CONTENT-HASH:')]
    assert len(hash_line) == 1


def test_calendar_hash_ignores_generation_time():
    matches = [_make_match()]
    a = _build(matches, store=FakeStateStore(), now=NOW)
    b = _build(matches, store=FakeStateStore(), now=LATER)
    assert (a == b) is False  # DTSTAMP 不同 → 字节不同
    hash_of = lambda data: [line for line in data.decode().splitlines()
                            if line.startswith('X-SNOOKER-CONTENT-HASH:')][0]
    assert hash_of(a) == hash_of(b)
    assert a.count(b'DTSTAMP:') == 1 and b.count(b'DTSTAMP:') == 1


# ===========================================================================
# b. 逐事件 SEQUENCE（改 1 场只 +1 该事件）
# ===========================================================================

def test_only_changed_event_increments_sequence(tmp_path):
    store = FakeStateStore()
    # 不同对手 → 不同稳定 UID（UID 由 EventID+Round+PlayerID 对派生）
    m1 = _make_match(ID=9001, Number=3, Player2ID=2, ScheduledDate='2026-01-15T12:00:00Z')
    m2 = _make_match(ID=9002, Number=4, Player2ID=3, ScheduledDate='2026-02-10T12:00:00Z')
    m3 = _make_match(ID=9003, Number=5, Player2ID=4, ScheduledDate='2026-03-05T12:00:00Z')
    matches = [m1, m2, m3]

    first = _build(matches, store=store)
    path = _write_ics(tmp_path, '1.ics', first)
    old_events = _events_by_uid(first)
    assert sorted(_int_prop(event, 'SEQUENCE') for event in old_events.values()) == [0, 0, 0]

    # 只改中间那场的比分
    m2.Score1, m2.Score2 = 5, 4
    second = _build(matches, store=store, previous=path, now=LATER)
    new_events = _events_by_uid(second)

    changed_uid = pm._stable_uid(m2)
    assert _int_prop(new_events[changed_uid], 'SEQUENCE') == 1
    for uid in old_events:
        if uid == changed_uid:
            continue
        assert _int_prop(new_events[uid], 'SEQUENCE') == 0, \
            f'unrelated event {uid} must keep SEQUENCE 0'
        # 未变事件继承旧时间戳
        assert new_events[uid]['DTSTAMP'].dt == old_events[uid]['DTSTAMP'].dt
        assert new_events[uid]['LAST-MODIFIED'].dt == old_events[uid]['LAST-MODIFIED'].dt

    # 变化事件的时间戳刷新
    assert new_events[changed_uid]['DTSTAMP'].dt == LATER
    assert new_events[changed_uid]['LAST-MODIFIED'].dt == LATER

    # 状态已落库：只有变化事件 sequence=1
    assert store.states[changed_uid]['sequence'] == 1


def test_sequence_is_monotonic_on_repeated_changes(tmp_path):
    store = FakeStateStore()
    match = _make_match()
    path = None
    seen_sequences = []
    for score1, score2 in ((0, 0), (1, 0), (2, 0), (0, 0)):
        match.Score1, match.Score2 = score1, score2
        data = _build([match], store=store, previous=path, now=NOW)
        path = _write_ics(tmp_path, '1.ics', data)
        seen_sequences.append(_int_prop(_events(data)[0], 'SEQUENCE'))
    assert seen_sequences == [0, 1, 2, 3], 'revert must not reset SEQUENCE'


def test_new_event_starts_at_zero_and_existing_events_unchanged(tmp_path):
    store = FakeStateStore()
    m1 = _make_match(ID=9001, Number=3, ScheduledDate='2026-01-15T12:00:00Z')
    m2 = _make_match(ID=9002, Number=4, Player2ID=3,
                     ScheduledDate='2026-02-10T12:00:00Z')
    first = _build([m1], store=store)
    path = _write_ics(tmp_path, '1.ics', first)
    old_event = _events(first)[0]

    second = _build([m1, m2], store=store, previous=path, now=LATER)
    by_uid = _events_by_uid(second)
    assert len(by_uid) == 2
    assert _int_prop(by_uid[pm._stable_uid(m1)], 'SEQUENCE') == 0
    assert by_uid[pm._stable_uid(m1)]['DTSTAMP'].dt == old_event['DTSTAMP'].dt
    assert _int_prop(by_uid[pm._stable_uid(m2)], 'SEQUENCE') == 0
    assert by_uid[pm._stable_uid(m2)]['DTSTAMP'].dt == LATER


# ===========================================================================
# c. 稳定 UID
# ===========================================================================

def test_stable_uid_ignores_match_id():
    base = dict(EventID=501, Round=2, Number=3, Player1ID=1, Player2ID=2)
    uid_a = pm._stable_uid(_make_match(ID=111, **base))
    uid_b = pm._stable_uid(_make_match(ID=999999, **base))
    assert uid_a == uid_b
    assert uid_a.startswith('snooker-') and uid_a.endswith('@snooker-calendar')


def test_stable_uid_same_for_both_players_calendars():
    match = _make_match()
    first = _build([match], store=FakeStateStore())
    # 换成球员 2 的日历（PLAYER_INFOS[2]）——同样一场比赛，UID 必须一致
    second = pm.build_calendar(
        [match], PLAYER_INFOS[2], 2026,
        previous_ics_path=None, state_store=FakeStateStore(), now=NOW,
    )
    uids_first = [str(event['UID']) for event in _events(first)]
    uids_second = [str(event['UID']) for event in _events(second)]
    assert uids_first == uids_second == [pm._stable_uid(match)]


def test_stable_uid_player_order_symmetric():
    a = _make_match(Player1ID=1, Player2ID=2)
    b = _make_match(Player1ID=2, Player2ID=1)
    assert pm._stable_uid(a) == pm._stable_uid(b)


def test_stable_uid_falls_back_to_event_round_number():
    uid = pm._stable_uid(_make_match(Player2ID=0, Number=7))
    assert uid == 'snooker-e501-r2-n7@snooker-calendar'
    # 这种情况下 match.ID 变化不影响 UID
    assert uid == pm._stable_uid(_make_match(Player2ID=0, Number=7, ID=123456))


def test_stable_uid_falls_back_to_match_id_when_nothing_else():
    uid = pm._stable_uid(_make_match(EventID=None, Player1ID=0, Player2ID=0, Number=None))
    assert uid == 'snooker-m9001@snooker-calendar'


# ===========================================================================
# d. REFRESH-INTERVAL（RFC 7986，vDuration，跨 icalendar 6/7 通用写法）
# ===========================================================================

def test_refresh_interval_is_duration_property():
    data = _build([_make_match()])
    assert b'REFRESH-INTERVAL;VALUE=DURATION:PT3H' in data
    calendar = _parse(data)
    prop = calendar.get('REFRESH-INTERVAL')
    assert prop is not None, 'REFRESH-INTERVAL must not be silently dropped'
    # icalendar 解析未知属性时给 vText，但 VALUE=DURATION 与值必须是 PT3H
    assert prop.to_ical() == b'PT3H'
    assert str(prop) == 'PT3H'
    assert str(calendar.get('X-PUBLISHED-TTL')) == 'PT3H'


def test_refresh_interval_uses_configured_hours(monkeypatch):
    monkeypatch.setattr(pm, 'db_config', {'generate_interval_minutes': '240'})
    monkeypatch.setattr(pm, 'api_config', {})
    data = _build([_make_match()])
    assert b'REFRESH-INTERVAL;VALUE=DURATION:PT4H' in data


def test_refresh_interval_construction_survives_icalendar_7x():
    """icalendar 7.x 用字符串会 TypeError；vDuration(timedelta) 是通用写法。

    本仓库主 venv 固定 icalendar 6.3.2；7.x 的对照由外层隔离 venv 执行同一
    `ics_attrs.add_refresh_interval`（见实现日志 §测试）：7.3.2 输出同样是
    `REFRESH-INTERVAL;VALUE=DURATION:PT3H`。这里在内存日历上断言写入的
    属性对象是 vDuration（而不是 7.x 会抛错的字符串路径）。
    """
    import ics_attrs
    calendar = Calendar()
    calendar.add('version', '2.0')
    ics_attrs.add_refresh_interval(calendar, 3)
    prop = calendar.get('REFRESH-INTERVAL')
    assert isinstance(prop, vDuration)
    assert prop.dt == timedelta(hours=3)
    raw = calendar.to_ical()
    assert b'REFRESH-INTERVAL;VALUE=DURATION:PT3H' in raw


# ===========================================================================
# e. 取消语义 CANCELLED / CONFIRMED
# ===========================================================================

@pytest.mark.parametrize('note, extended_note, expected', [
    ('Match cancelled due to weather', None, 'CANCELLED'),
    (None, 'Abandoned - venue issue', 'CANCELLED'),
    ('Void', None, 'CANCELLED'),
    ('Scratched from the draw', None, 'CANCELLED'),
    ('Cancellation confirmed by WST', None, 'CANCELLED'),
    (None, None, 'CONFIRMED'),
    ('Postponed to a later date', None, 'CONFIRMED'),
])
def test_status_cancelled_or_confirmed(note, extended_note, expected):
    match = _make_match(Note=note, ExtendedNote=extended_note)
    data = _build([match])
    event = _events(data)[0]
    assert str(event['STATUS']) == expected
    summary = str(event['SUMMARY'])
    if expected == 'CANCELLED':
        assert summary.startswith('[CANCELLED] ')
    else:
        assert not summary.startswith('[CANCELLED] ')


# ===========================================================================
# f. _calendar_refresh_hours 从 [database] 段读取
# ===========================================================================

def test_calendar_refresh_hours_prefers_database_section(monkeypatch, capsys):
    monkeypatch.setattr(pm, 'db_config', {'generate_interval_minutes': '120'})
    monkeypatch.setattr(pm, 'api_config', {'generate_interval_minutes': '999'})
    assert pm._calendar_refresh_hours() == 2
    out = capsys.readouterr().out
    assert '120 min' in out and '[database]' in out


def test_calendar_refresh_hours_falls_back_to_api_section(monkeypatch, capsys):
    monkeypatch.setattr(pm, 'db_config', {})
    monkeypatch.setattr(pm, 'api_config', {'generate_interval_minutes': '240'})
    assert pm._calendar_refresh_hours() == 4
    assert '[api]' in capsys.readouterr().out


def test_calendar_refresh_hours_defaults_to_180(monkeypatch):
    monkeypatch.setattr(pm, 'db_config', {})
    monkeypatch.setattr(pm, 'api_config', {})
    assert pm._calendar_refresh_hours() == 3


def test_calendar_refresh_hours_ignores_invalid_value(monkeypatch):
    monkeypatch.setattr(pm, 'db_config', {'generate_interval_minutes': 'not-a-number'})
    monkeypatch.setattr(pm, 'api_config', {'generate_interval_minutes': '60'})
    assert pm._calendar_refresh_hours() == 1


# ===========================================================================
# g. atomic_write / cleanup_stale_tmp
# ===========================================================================

def test_atomic_write_writes_exact_bytes_without_tmp_leftover(tmp_path):
    target = tmp_path / 'nested' / '1.ics'
    payload = b'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nEND:VCALENDAR\r\n'
    returned = ics_io.atomic_write(target, payload)
    assert os.path.abspath(returned) == os.path.abspath(target)
    assert target.read_bytes() == payload
    leftovers = [name for name in os.listdir(tmp_path / 'nested') if '.tmp' in name]
    assert leftovers == []


def test_atomic_write_accepts_text(tmp_path):
    target = tmp_path / '1.ics'
    ics_io.atomic_write(target, 'BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n')
    assert b'BEGIN:VCALENDAR' in target.read_bytes()


def test_atomic_write_cleans_tmp_when_replace_fails(tmp_path, monkeypatch):
    def _boom(*args, **kwargs):
        raise OSError('simulated rename failure')

    monkeypatch.setattr(ics_io.os, 'replace', _boom)
    with pytest.raises(OSError):
        ics_io.atomic_write(tmp_path / '1.ics', b'x')
    assert list(tmp_path.iterdir()) == []


def test_cleanup_stale_tmp_only_removes_old_tmp(tmp_path):
    now_ts = 1_800_000_000.0
    old_tmp = tmp_path / '1.ics.abcdef.tmp'
    old_tmp.write_bytes(b'x')
    os.utime(old_tmp, (now_ts - 7200, now_ts - 7200))
    fresh_tmp = tmp_path / '2.ics.abcdef.tmp'
    fresh_tmp.write_bytes(b'x')
    os.utime(fresh_tmp, (now_ts - 60, now_ts - 60))
    real_ics = tmp_path / '3.ics'
    real_ics.write_bytes(b'x')
    os.utime(real_ics, (now_ts - 7200, now_ts - 7200))

    removed = ics_io.cleanup_stale_tmp(tmp_path, max_age_seconds=3600, now=now_ts)

    assert removed == ['1.ics.abcdef.tmp']
    assert not old_tmp.exists()
    assert fresh_tmp.exists()
    assert real_ics.exists()


def test_cleanup_stale_tmp_missing_dir_returns_empty(tmp_path):
    assert ics_io.cleanup_stale_tmp(tmp_path / 'does-not-exist') == []


# ===========================================================================
# h. gc_orphan_calendars
# ===========================================================================

def test_gc_orphan_calendars_archives_only_orphans(tmp_path):
    for name in ('1.ics', '2.ics', '129.ics', 'notes.txt', 'x.ics', 'tmp.tmp'):
        (tmp_path / name).write_bytes(b'x')

    archive = tmp_path / 'archive'
    removed = batch.gc_orphan_calendars(str(tmp_path), [1, 2], archive_dir=str(archive))

    assert removed == ['129.ics']
    assert (tmp_path / '1.ics').exists()
    assert (tmp_path / '2.ics').exists()
    # 被清出排名的 ICS 不再留在服务目录，但归档保留（不硬删）
    assert not (tmp_path / '129.ics').exists()
    archived = list(archive.rglob('129.ics'))
    assert len(archived) == 1 and archived[0].read_bytes() == b'x'
    # 非「纯数字.ics」的文件一律不碰
    assert (tmp_path / 'notes.txt').exists()
    assert (tmp_path / 'x.ics').exists()
    assert (tmp_path / 'tmp.tmp').exists()


def test_gc_orphan_calendars_can_delete_when_archive_disabled(tmp_path):
    (tmp_path / '1.ics').write_bytes(b'x')
    (tmp_path / '999.ics').write_bytes(b'x')
    removed = batch.gc_orphan_calendars(str(tmp_path), [1], archive=False)
    assert removed == ['999.ics']
    assert not (tmp_path / '999.ics').exists()
    assert not (tmp_path / '_orphan').exists()


def test_gc_orphan_calendars_dry_run_keeps_files(tmp_path):
    (tmp_path / '1.ics').write_bytes(b'x')
    (tmp_path / '77.ics').write_bytes(b'x')

    removed = batch.gc_orphan_calendars(str(tmp_path), [1], dry_run=True)

    assert removed == ['77.ics']
    assert (tmp_path / '77.ics').exists()


def test_gc_orphan_calendars_empty_dir(tmp_path):
    assert batch.gc_orphan_calendars(str(tmp_path), [1]) == []


# ===========================================================================
# i. 球员去重
# ===========================================================================

def test_dedupe_players_keeps_first_and_drops_duplicates():
    players = [
        {'player_id': 4223, 'firstname': 'Mina', 'lastname': 'Awad'},
        {'player_id': 4223, 'firstname': 'Mina', 'lastname': 'Awad'},
        {'player_id': 7, 'firstname': 'Judd', 'lastname': 'Trump'},
        {'firstname': 'NoId', 'lastname': 'Player'},
    ]
    deduped = batch._dedupe_players(players)
    assert [player.get('player_id') for player in deduped] == [4223, 7, None]
    assert deduped[0]['lastname'] == 'Awad'


def test_dedupe_rankings_by_player_id():
    rankings = [
        SimpleNamespace(PlayerID=4223, Position=1),
        SimpleNamespace(PlayerID=4223, Position=88),
        SimpleNamespace(PlayerID=5, Position=2),
    ]
    deduped = _dedupe_rankings(rankings)
    assert [ranking.PlayerID for ranking in deduped] == [4223, 5]
    assert deduped[0].Position == 1  # 保留首条


def test_dedupe_ranking_players_query_layer():
    players = [
        {'player_id': 1, 'position': 1},
        {'player_id': 1, 'position': 99},
        {'player_id': 2, 'position': 2},
    ]
    deduped = _dedupe_ranking_players(players)
    assert [player['player_id'] for player in deduped] == [1, 2]
    assert deduped[0]['position'] == 1
    assert _dedupe_ranking_players(None) is None
    assert _dedupe_ranking_players([]) == []


# ===========================================================================
# DB 不可用 / 旧文件降级 / 其他健壮性
# ===========================================================================

def test_db_state_preserves_sequence_when_ics_file_is_lost(tmp_path):
    """旧 ICS 文件丢失时，逐事件 SEQUENCE 依赖 DB 状态继续单调递增（07b N-7）。"""
    store = FakeStateStore()
    match = _make_match()
    first = _build([match], store=store)
    assert _int_prop(_events(first)[0], 'SEQUENCE') == 0

    # 文件丢失：previous_ics_path=None，只能靠 DB 状态
    match.Score1, match.Score2 = 1, 0
    second = _build([match], store=store, previous=None, now=LATER)
    assert _int_prop(_events(second)[0], 'SEQUENCE') == 1

    match.Score1, match.Score2 = 2, 0
    third = _build([match], store=store, previous=None, now=LATER + timedelta(hours=1))
    assert _int_prop(_events(third)[0], 'SEQUENCE') == 2


def test_db_state_failure_falls_back_to_previous_ics(tmp_path):
    """DB store 全挂时：生成不崩，且逐事件 SEQUENCE 仍能从旧 ICS 继承。"""
    match = _make_match()
    first = _build([match], store=BrokenStateStore())
    path = _write_ics(tmp_path, '1.ics', first)
    assert _int_prop(_events(first)[0], 'SEQUENCE') == 0

    match.Score1, match.Score2 = 3, 1
    second = _build([match], store=BrokenStateStore(), previous=path, now=LATER)
    assert _int_prop(_events(second)[0], 'SEQUENCE') == 1


def test_corrupt_previous_ics_does_not_crash(tmp_path):
    path = _write_ics(tmp_path, '1.ics', b'this is not an ics file')
    data = _build([_make_match()], previous=path)
    assert b'BEGIN:VCALENDAR' in data
    assert len(_events(data)) == 1


def test_ics_state_module_tolerates_db_outage(monkeypatch):
    def _boom(*args, **kwargs):
        raise RuntimeError('db down')

    ics_state.reset_for_tests()
    try:
        monkeypatch.setattr(ics_state, '_get_engine', _boom)
        assert ics_state.is_available() is False
        assert ics_state.load_states(['snooker-x@snooker-calendar']) == {}
        assert ics_state.save_states([{
            'uid': 'snooker-x@snooker-calendar',
            'content_hash': 'a' * 64,
            'sequence': 1,
        }]) == 0
    finally:
        ics_state.reset_for_tests()
        monkeypatch.undo()


def test_ics_state_empty_inputs_short_circuit(monkeypatch):
    monkeypatch.setattr(ics_state, '_get_engine', _raise_network)
    ics_state.reset_for_tests()
    try:
        assert ics_state.load_states([]) == {}
        assert ics_state.save_states([]) == 0
        # 字段不全的行被跳过，不会触发 DB
        assert ics_state.save_states([{}, {'uid': 'u'}, {'content_hash': 'x'}]) == 0
    finally:
        ics_state.reset_for_tests()


def test_event_fingerprint_excludes_volatile_props(monkeypatch):
    event = pm.create_match_event(_make_match())
    fingerprint_before = pm._event_fingerprint(event)
    event.add('dtstamp', LATER)
    event.add('last-modified', LATER)
    event.add('sequence', 9)
    assert pm._event_fingerprint(event) == fingerprint_before


def test_events_sorted_by_dtstart():
    late = _make_match(ID=9002, Number=4, Player2ID=3,
                       ScheduledDate='2026-03-01T12:00:00Z')
    early = _make_match(ID=9001, Number=3, Player2ID=2,
                        ScheduledDate='2026-01-01T12:00:00Z')
    data = _build([late, early])
    starts = [event['DTSTART'].dt for event in _events(data)]
    assert starts == sorted(starts)
    assert starts[0].month == 1 and starts[1].month == 3


def test_uids_unique_for_distinct_matches():
    matches = [
        _make_match(ID=9001, Number=3, Player2ID=2,
                    ScheduledDate='2026-01-01T12:00:00Z'),
        _make_match(ID=9002, Number=4, Player2ID=3,
                    ScheduledDate='2026-02-01T12:00:00Z'),
        _make_match(ID=9003, Number=5, Player2ID=4,
                    ScheduledDate='2026-03-01T12:00:00Z'),
    ]
    data = _build(matches)
    uids = [str(event['UID']) for event in _events(data)]
    assert len(uids) == 3 and len(set(uids)) == 3


def test_duplicate_uid_collision_is_warned(capsys):
    """稳定键在极端数据下可能碰撞（同赛事同轮同对手两场）：只告警不崩溃。"""
    matches = [
        _make_match(ID=9001, Number=3, ScheduledDate='2026-01-01T12:00:00Z'),
        _make_match(ID=9002, Number=4, ScheduledDate='2026-02-01T12:00:00Z'),
    ]
    data = _build(matches)
    assert len(_events(data)) == 2
    assert 'duplicate VEVENT UID' in capsys.readouterr().out


def test_explicit_status_present_on_every_event():
    matches = [
        _make_match(ID=9001, Number=3, Player2ID=2,
                    ScheduledDate='2026-01-01T12:00:00Z'),
        _make_match(ID=9002, Number=4, Player2ID=3, Note='cancelled',
                    ScheduledDate='2026-02-01T12:00:00Z'),
    ]
    data = _build(matches)
    statuses = [str(event['STATUS']) for event in _events(data)]
    assert 'CONFIRMED' in statuses and 'CANCELLED' in statuses
    assert len(statuses) == 2


def test_finished_match_with_actual_times_and_fields():
    """已结束比赛走 StartDate/EndDate + Winner/Walkover 分支，不能崩溃且字段正确。"""
    match = _make_match(
        WinnerID=1, Score1=10, Score2=7,
        StartDate='2026-02-01T18:00:00Z',
        EndDate='2026-02-01T21:30:00Z',
        TableNo=4, Estimated=True,
        LiveUrl='https://live.example/match/9001',
        Walkover1=False, Unfinished=False,
    )
    data = _build([match])
    event = _events(data)[0]
    assert event['DTSTART'].dt == datetime(2026, 2, 1, 18, 0, tzinfo=timezone.utc)
    assert event['DTEND'].dt == datetime(2026, 2, 1, 21, 30, tzinfo=timezone.utc)
    assert str(event['LOCATION']) == 'Table 4'
    description = str(event['DESCRIPTION'])
    assert 'Winner: Alpha One' in description
    assert 'TIME IS ESTIMATED' in description
    assert 'Live: https://live.example/match/9001' in description
    assert 'World Ranking:' not in description  # 已结束比赛不写动态排名


def test_finished_match_walkover_and_unfinished_branches():
    walkover = _make_match(ID=9001, WinnerID=1, Walkover1=True,
                           StartDate='2026-02-01T18:00:00Z',
                           EndDate='2026-02-01T21:30:00Z')
    unfinished = _make_match(ID=9002, Player2ID=3, Unfinished=True,
                             StartDate='2026-02-02T18:00:00Z',
                             EndDate='2026-02-02T19:00:00Z')
    data = _build([walkover, unfinished])
    descriptions = {str(event['UID']): str(event['DESCRIPTION'])
                    for event in _events(data)}
    assert 'Walkover: Alpha One' in descriptions[pm._stable_uid(walkover)]
    assert 'Match Unfinished' in descriptions[pm._stable_uid(unfinished)]
