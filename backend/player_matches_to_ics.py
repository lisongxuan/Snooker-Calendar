#!/usr/bin/env python3
"""
Script to convert snooker player matches to ICS calendar format

RFC 5545 / RFC 7986 相关实现要点（2026-11 维护更新）
----------------------------------------------------
1. **稳定 UID**：api.snooker.org 官方 help 明确 Match ID "change every time a
   match is changed"，因此 UID 不能直接用 match.ID。本文件用
   `EventID + Round + 排序后的 PlayerID 对` 派生稳定键（见 `_stable_uid`），
   改期/改分后 UID 不变，客户端不会把同一场比赛当成「删除 + 新增」。
2. **逐事件 SEQUENCE**：每个 VEVENT 用「事件内容指纹」（序列化时排除
   DTSTAMP/LAST-MODIFIED/SEQUENCE）与 `ics_event_state` 表中的旧状态比较：
   变化 → sequence=旧+1 且 DTSTAMP=LAST-MODIFIED=now；未变 → 沿用旧 sequence
   并从旧状态继承时间戳。DB 不可用时退回解析旧 ICS 文件，功能不受影响。
3. **日历级 X-SNOOKER-CONTENT-HASH**：由「所有事件 (uid, 事件指纹) 排序后」
   计算，用于「内容未变 → 直接返回旧字节」（ICS 文件不重写 → /static 的
   ETag/mtime 稳定 → 客户端 304）。
4. **REFRESH-INTERVAL**：RFC 7986 DURATION，用 `vDuration(timedelta(...))`
   构造（icalendar 6.x/7.x 通用，见 ics_attrs.py）。
"""
import configparser
import hashlib
import os
import re
import snooker_compat  # noqa: F401  统一请求节流 + 容错解析（见 snooker_compat.py）
import sys
import time
from datetime import datetime, timedelta, timezone
from snooker.api import SnookerOrgApi
from icalendar import Calendar, Event, vText
import pytz
import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from query_data import query_player_info, query_event_info, query_round_info, query_player_ranking
from fetch_players import fetch_single_player
import ics_attrs
import ics_io
import ics_state


def load_config(filename='config.txt'):
    config = configparser.ConfigParser()
    config.read(filename)

    # Load database configuration
    db_config = {key: value for key, value in config['database'].items()}

    # Load API configuration
    api_config = {key: value for key, value in config['api'].items()}

    return db_config, api_config


db_config, api_config = load_config()

# ---------------------------------------------------------------------------
# RFC 5545 相关辅助
# ---------------------------------------------------------------------------
# 在 VCALENDAR 上记录「事件内容（不含 DTSTAMP/SEQUENCE 等易变字段）」的指纹，用于：
#   1) 内容未变化时不重写文件，保持 mtime/ETag 稳定（日历客户端拿到 304）；
#   2) 内容变化时把「变化的那几个 VEVENT」的 SEQUENCE 递增（逐事件语义）。
_CONTENT_HASH_PROP = 'X-SNOOKER-CONTENT-HASH'

_UID_PREFIX = 'snooker-'
_UID_SUFFIX = '@snooker-calendar'
_UID_MAX_LEN = 190  # 与 ics_state.ics_event_state.uid VARCHAR(190) 对齐

# 事件指纹计算时需要排除的易变属性（判断「内容是否变化」时不应包含它们）
_VOLATILE_EVENT_PROPS = {b'DTSTAMP', b'LAST-MODIFIED', b'SEQUENCE'}

# 取消语义：Match 模型只有 Status/Walkover/Unfinished/Note/ExtendedNote，没有显式
# cancelled 字段，只能从 Note/ExtendedNote 的关键词推断。postponed（延期）刻意
# 不算 cancelled：延期通常仍会重新排期，客户端应保留原事件。
_CANCELLED_RE = re.compile(
    r'\b(?:cancel(?:led|ed|lation)?|void(?:ed)?|abandon(?:ed)?|scratched)\b',
    re.IGNORECASE,
)


def _int_or_none(value):
    """尽量把 API/对象字段转成 int；失败返回 None。"""
    if value is None or value == '':
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_utc(value):
    """把 aware/naive datetime 统一成 aware UTC；非 datetime 返回 None。"""
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _stable_uid(match):
    """派生「改期/改分后仍然稳定、且双方日历中一致」的 VEVENT UID。

    规则（按优先级）：
      1. 有 EventID 且双方 PlayerID 都有效 → `e{EventID}-r{Round}-p{min}-p{max}`
         （两个 PlayerID 排序后拼接，保证同一场比赛在双方日历里 UID 相同）；
      2. 任一方 PlayerID 缺失/为 0 → `e{EventID}-r{Round}-n{Number}`
         （Number 是 API 的 Match.Number，同一赛事同一轮内唯一）；
      3. 上述字段都不足 → 退化为 `m{match.ID}`（最不稳定，仅兜底）。

    最终格式固定为 `snooker-<key>@snooker-calendar`，保持与旧 UID 相同的
    `snooker-...@snooker-calendar` 外形，UI/兼容性不变。

    注意：UID 变更是一次性迁移——旧 `snooker-match-{ID}` 事件会在客户端表现为
    「删除 + 新增」，之后即稳定。
    """
    event_id = _int_or_none(getattr(match, 'EventID', None))
    round_no = _int_or_none(getattr(match, 'Round', None))
    player1_id = _int_or_none(getattr(match, 'Player1ID', None)) or 0
    player2_id = _int_or_none(getattr(match, 'Player2ID', None)) or 0

    key = None
    if event_id is not None and player1_id > 0 and player2_id > 0:
        low, high = sorted((player1_id, player2_id))
        key = f"e{event_id}-r{round_no if round_no is not None else 0}-p{low}-p{high}"
    else:
        number = None
        for attr in ('Number', 'MatchNo', 'MatchNumber', 'MatchID'):
            number = _int_or_none(getattr(match, attr, None))
            if number is not None:
                break
        if event_id is not None and number is not None:
            key = f"e{event_id}-r{round_no if round_no is not None else 0}-n{number}"
        else:
            match_id = getattr(match, 'ID', None)
            key = f"m{match_id if match_id is not None else 'unknown'}"

    uid = f"{_UID_PREFIX}{key}{_UID_SUFFIX}"
    if len(uid) > _UID_MAX_LEN:  # 防御：超长 UID 无法入库，折叠成哈希
        digest = hashlib.sha256(key.encode('utf-8')).hexdigest()[:32]
        uid = f"{_UID_PREFIX}h{digest}{_UID_SUFFIX}"
    return uid


def _is_cancelled(match):
    """从 Note / ExtendedNote 关键词判断比赛是否已取消。

    Match 模型没有显式 cancelled 字段（Status 只表达 0/1/2/3 进度），
    这里只认明确的取消/作废类关键词；`postponed`（延期）不算取消。
    """
    notes = []
    for attr in ('Note', 'ExtendedNote'):
        value = getattr(match, attr, None)
        if value:
            notes.append(str(value))
    if not notes:
        return False
    return bool(_CANCELLED_RE.search(' '.join(notes)))


def _event_fingerprint(event):
    """计算单个 VEVENT 的内容指纹（SHA-256 hex，64 字符）。

    序列化后剔除 DTSTAMP / LAST-MODIFIED / SEQUENCE 三类易变属性，其余属性行
    排序后做哈希。这样：
      * 同一份比赛数据即使重新生成多次 → 指纹相同；
      * 比分/时间/地点/摘要任一变化 → 指纹变化 → 该事件 SEQUENCE+1。
    旧 ICS 中的 VEVENT 也可以用同一函数算出指纹（因为易变行被剔除）。
    """
    raw = event.to_ical()
    lines = []
    for line in raw.split(b'\r\n'):
        if not line:
            continue
        prop_name = line.split(b':', 1)[0].split(b';', 1)[0].upper()
        if prop_name in _VOLATILE_EVENT_PROPS:
            continue
        lines.append(line)
    lines.sort()
    return hashlib.sha256(b'\r\n'.join(lines)).hexdigest()


def _calendar_content_hash(uid_fingerprints):
    """日历级内容指纹：所有事件 (uid, 事件指纹) 排序后做 SHA-256（取前 16 位）。

    用于「内容未变 → 返回旧字节」。因为只依赖逐事件指纹，不受 DTSTAMP/
    SEQUENCE/生成时间影响。
    """
    payload = '\n'.join(f'{uid}:{fingerprint}' for uid, fingerprint in sorted(uid_fingerprints))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


def _read_previous_calendar(path):
    """解析上一次生成的 ICS，用于「未变跳过」与逐事件状态继承。

    Returns:
        (raw_bytes|None, calendar_hash|None, {uid: state})
        其中 state = {'uid', 'content_hash', 'sequence', 'last_modified', 'dtstamp'}
        文件不存在/不可读时返回 (None, None, {})；能读到字节但解析失败时返回
        (raw, None, {})，让调用方按「内容已变化」处理。
    """
    if not path:
        return None, None, {}
    try:
        with open(path, 'rb') as file_handle:
            raw = file_handle.read()
    except OSError:
        return None, None, {}

    try:
        calendar = Calendar.from_ical(raw)
    except Exception as exc:
        print(f"  Warning - Failed to parse previous ICS ({type(exc).__name__}); regenerating")
        return raw, None, {}

    calendar_hash = None
    try:
        hash_prop = calendar.get(_CONTENT_HASH_PROP)
        if hash_prop is not None:
            calendar_hash = str(hash_prop).strip()
    except Exception:
        calendar_hash = None

    events = {}
    try:
        for component in calendar.walk('VEVENT'):
            uid_prop = component.get('UID')
            if uid_prop is None:
                continue
            uid = str(uid_prop)
            sequence = _int_or_none(component.get('SEQUENCE')) or 0
            last_modified = _as_utc(getattr(component.get('LAST-MODIFIED'), 'dt', None))
            dtstamp = _as_utc(getattr(component.get('DTSTAMP'), 'dt', None))
            events[uid] = {
                'uid': uid,
                'content_hash': _event_fingerprint(component),
                'sequence': sequence,
                'last_modified': last_modified,
                'dtstamp': dtstamp,
            }
    except Exception as exc:
        print(f"  Warning - Failed to parse previous VEVENTs ({type(exc).__name__})")
    return raw, calendar_hash, events


def _calendar_refresh_hours():
    """按 ICS 生成间隔（分钟）换算成客户端刷新提示的小时数。

    配置口径统一为 `[database] generate_interval_minutes`（与
    scheduler.py:main() 读取的键一致）；兼容回退到 `[api]` 段，最后默认 180。
    会打印实际取值来源与换算结果，避免「配置改了但提示没变」的静默问题。
    """
    candidates = (
        ('database', db_config),
        ('api', api_config),
    )
    for section, section_config in candidates:
        if not isinstance(section_config, dict):
            continue
        raw_value = section_config.get('generate_interval_minutes')
        if raw_value is None:
            continue
        try:
            minutes = int(raw_value)
        except (TypeError, ValueError):
            print(f"  Warning - Invalid generate_interval_minutes={raw_value!r} in [{section}], ignored")
            continue
        hours = max(1, minutes // 60)
        print(f"  [ics] refresh interval: {minutes} min (from [{section}]) -> PT{hours}H")
        return hours

    hours = max(1, 180 // 60)
    print(f"  [ics] refresh interval: default 180 min -> PT{hours}H")
    return hours


def _add_refresh_interval(calendar, hours):
    """添加 RFC 7986 REFRESH-INTERVAL；失败时记录 WARN 而不是静默吞异常。"""
    try:
        ics_attrs.add_refresh_interval(calendar, hours)
        return True
    except Exception as exc:
        print(f"  Warning - Failed to set REFRESH-INTERVAL via vDuration: {type(exc).__name__}: {exc}")
    try:
        # 兜底：旧 icalendar 6.x 的字符串写法（7.x 会 TypeError，所以只作兜底）
        calendar.add('refresh-interval', ics_attrs.published_ttl_value(hours),
                     parameters={'VALUE': 'DURATION'})
        return True
    except Exception as exc:
        print(f"  Warning - Failed to set REFRESH-INTERVAL fallback: {type(exc).__name__}: {exc}")
        return False


def _event_start(event):
    """VEVENT 排序键；缺失 DTSTART 时排到最后。"""
    dtstart = event.get('DTSTART')
    if dtstart is None:
        return datetime.max.replace(tzinfo=timezone.utc)
    return dtstart.dt


def get_player_info(player_id):
    """Get player info from database, fetching from API if needed"""
    try:
        player_info = query_player_info(player_id)
        if not player_info:
            # Timeout for single player fetch is 10 seconds
            fetch_single_player(player_id)
        player_info = query_player_info(player_id)
        return player_info
    except Exception as e:
        print(f"  Warning - Failed to get player info for {player_id}: {type(e).__name__}")
        return None


def create_match_event(match, player_id=None):
    """
    Create an ICS event for a single match

    Args:
        match: Match object from the API
        player_id: 保留参数（兼容旧调用）；事件内容只依赖 match 本身

    Returns:
        Event: ICS calendar event
    """
    event = Event()

    # Query additional information
    player1_info = get_player_info(match.Player1ID)
    player2_info = get_player_info(match.Player2ID)
    event_info = query_event_info(match.EventID)
    round_info = query_round_info(match.EventID, match.Round)

    # Check if this is a future match
    is_future_match = match.WinnerID == 0
    cancelled = _is_cancelled(match)

    # Format player names
    def format_player_name(player_info, player_id_val):
        if player_info:
            if player_info.get('surname_first', False):
                return f"{player_info['lastname']}, {player_info['firstname']}"
            else:
                return f"{player_info['firstname']} {player_info['lastname']}"
        return f"Player {player_id_val}"

    player1_name = format_player_name(player1_info, match.Player1ID)
    player2_name = format_player_name(player2_info, match.Player2ID)

    # Format event name
    event_name = event_info['name'] if event_info else f"Event {match.EventID}"

    # Format round name
    round_name = round_info['round_name'] if round_info else f"Round {match.Round}"

    # Create summary/title with player names and event info
    summary_parts = [
        f"{player1_name} vs {player2_name}",
        f"{match.Score1} - {match.Score2}",
        f"{event_name}",
        f"{round_name}"
    ]
    summary = ' | '.join(summary_parts)
    if cancelled:
        # 取消的比赛在标题上直接可见（客户端列表里一眼能看出来）
        summary = f"[CANCELLED] {summary}"
    event.add('summary', summary)

    # Create description
    description_parts = []

    # Add player details
    if player1_info:
        description_parts.append(f"Player 1: {player1_name}")
        if player1_info.get('nationality'):
            description_parts.append(f"Nationality: {player1_info['nationality']}")
        if player1_info.get('born'):
            description_parts.append(f"Born: {player1_info['born']}")

        # Add ranking information for future matches only
        if is_future_match:
            if player1_info.get('num_ranking_titles') and player1_info['num_ranking_titles'] > 0:
                description_parts.append(f"Ranking Titles: {player1_info['num_ranking_titles']}")
            player1_ranking = query_player_ranking(match.Player1ID)
            if player1_ranking:
                description_parts.append(f"World Ranking: {player1_ranking['position']}")

    description_parts.append("")  # Empty line for separation

    if player2_info:
        description_parts.append(f"Player 2: {player2_name}")
        if player2_info.get('nationality'):
            description_parts.append(f"Nationality: {player2_info['nationality']}")
        if player2_info.get('born'):
            description_parts.append(f"Born: {player2_info['born']}")

        # Add ranking information for future matches only
        if is_future_match:
            if player2_info.get('num_ranking_titles') and player2_info['num_ranking_titles'] > 0:
                description_parts.append(f"Ranking Titles: {player2_info['num_ranking_titles']}")
            player2_ranking = query_player_ranking(match.Player2ID)
            if player2_ranking:
                description_parts.append(f"World Ranking: {player2_ranking['position']}")

    description_parts.append("")  # Empty line for separation

    # Add event details
    if event_info:
        description_parts.append(f"Event: {event_name}")
        if event_info.get('season'):
            description_parts.append(f"Season: {event_info['season']}")
        if event_info.get('venue'):
            description_parts.append(f"Venue: {event_info['venue']}")
        if event_info.get('city') and event_info.get('country'):
            description_parts.append(f"Location: {event_info['city']}, {event_info['country']}")
        elif event_info.get('city'):
            description_parts.append(f"City: {event_info['city']}")
        elif event_info.get('country'):
            description_parts.append(f"Country: {event_info['country']}")

    description_parts.append("")  # Empty line for separation
    duration_hours = 3  # Default match duration in hours
    # Add round details
    if round_info:
        description_parts.append(f"Round: {round_name}")
        if round_info.get('note'):
            description_parts.append(f"Round Note: {round_info['note']}")
        if round_info.get('actual_money') and round_info['currency']:
            description_parts.append(f"Prize Money: {round_info['actual_money']} {round_info['currency']}")
        if round_info.get('distance'):
            description_parts.append(f"Match Distance: {round_info['distance']} frames")
            # Estimate match duration based on distance (assuming average 30 minutes per frame)
            duration_hours = round_info['distance'] * 0.5

    # Add estimated time note if applicable
    if match.Estimated:
        description_parts.append("TIME IS ESTIMATED")

    # Add URLs and notes
    if match.DetailsUrl:
        description_parts.append(f"Details: {match.DetailsUrl}")

    if match.Note:
        description_parts.append(f"Note: {match.Note}")

    if match.ExtendedNote:
        description_parts.append(f"Extended Note: {match.ExtendedNote}")

    # Add match status info
    status_info = []
    if match.WinnerID > 0:
        winner_name = player1_name if match.WinnerID == match.Player1ID else player2_name
        status_info.append(f"Winner: {winner_name}")
    elif match.Unfinished:
        status_info.append("Match Unfinished")

    if match.Walkover1 or match.Walkover2:
        walkover_name = player1_name if match.Walkover1 else player2_name
        status_info.append(f"Walkover: {walkover_name}")

    if status_info:
        description_parts.append("Status: " + ", ".join(status_info))

    # Add live URL if available
    if match.LiveUrl:
        description_parts.append(f"Live: {match.LiveUrl}")
    description_parts.append("Data source: snooker.org")
    event.add('description', '\n'.join(description_parts))

    # Add stable unique identifier（改期/改分后不变；双方日历一致）
    event.add('uid', _stable_uid(match))

    # RFC 5545 STATUS：明确取消语义（取消 → CANCELLED；其余显式 CONFIRMED）
    event.add('status', 'CANCELLED' if cancelled else 'CONFIRMED')

    # Set location if table number is available
    if match.TableNo > 0:
        event.add('location', f"Table {match.TableNo}")

    # Determine start and end times
    if match.StartDate and match.EndDate:
        # Use actual start and end dates if available
        start_time = datetime.fromisoformat(match.StartDate.replace('Z', '+00:00'))
        end_time = datetime.fromisoformat(match.EndDate.replace('Z', '+00:00'))
    else:
        # Use scheduled date and assume 3 hours duration
        scheduled_time = datetime.fromisoformat(match.ScheduledDate.replace('Z', '+00:00'))
        start_time = scheduled_time
        end_time = scheduled_time + timedelta(hours=duration_hours)

    # Ensure timezone awareness
    if start_time.tzinfo is None:
        start_time = pytz.utc.localize(start_time)
    if end_time.tzinfo is None:
        end_time = pytz.utc.localize(end_time)

    # Set event times
    event.add('dtstart', start_time)
    event.add('dtend', end_time)

    return event


def _build_calendar_header(calendar, player_info, year, refresh_hours, content_hash):
    """填充 VCALENDAR 级固定属性（顺序固定，保证同样输入字节稳定）。"""
    calendar.add('prodid', '-//Snooker Calendar Generator//snooker-calendar//')
    calendar.add('version', '2.0')
    calendar.add('calscale', 'GREGORIAN')
    calendar.add('method', 'PUBLISH')
    if player_info:
        if player_info.get('surname_first', False):
            player_name = f"{player_info['lastname']}, {player_info['firstname']}"
        else:
            player_name = f"{player_info['firstname']} {player_info['lastname']}"
        calendar.add('name', f'Snooker Matches - {player_name} ({year})')
        calendar.add('x-wr-calname', f'Snooker Matches - {player_name} ({year})')
        # RFC 5545 的 VCALENDAR 未定义 DESCRIPTION 属性：改用事实标准
        # X-WR-CALDESC（Google/Apple 均识别），且内容保持稳定（不含时间戳）。
        calendar.add('x-wr-caldesc', f'Snooker matches for {player_name}. Data source: snooker.org')

    # 提示订阅客户端刷新周期（RFC 7986 REFRESH-INTERVAL；X-PUBLISHED-TTL 兼容
    # 只认 Google 扩展属性的客户端）。
    _add_refresh_interval(calendar, refresh_hours)
    calendar.add('x-published-ttl', ics_attrs.published_ttl_value(refresh_hours))
    calendar.add(_CONTENT_HASH_PROP, content_hash)


def _timestamps_from_state(state):
    """从状态 dict 取 (last_modified, dtstamp)，统一 aware UTC。"""
    if not state:
        return None, None
    last_modified = _as_utc(state.get('last_modified'))
    dtstamp = _as_utc(state.get('dtstamp')) or last_modified
    return last_modified, dtstamp


def build_calendar(matches, player_info, year, *, previous_ics_path=None,
                   state_store=None, now=None):
    """由 match 列表构建 ICS 字节（纯函数：不做网络请求、不写文件）。

    Args:
        matches: snooker Match 对象列表（校验/事件构建会查询 DB，测试可 monkeypatch）。
        player_info: 球员信息 dict（用于日历名），可为 None。
        year: 赛季/年份，仅用于日历名。
        previous_ics_path: 上一次生成的 ICS 路径。传入后启用：
            * 日历级哈希未变 → 直接返回旧字节（不重写文件）；
            * 逐事件状态继承（旧 ICS 中同 UID 事件的 SEQUENCE/时间戳）。
        state_store: 事件状态存储，默认 `ics_state` 模块；测试可注入 fake，
            需提供 `load_states(uids)` / `save_states(states)`（可选 `is_available()`）。
        now: 测试注入的「当前时间」（aware/naive datetime）；默认 UTC now。

    Returns:
        bytes: ICS 内容（CRLF + RFC 5545 folding）。
    """
    if now is None:
        now = datetime.now(timezone.utc)
    now = _as_utc(now) or datetime.now(timezone.utc)
    store = ics_state if state_store is None else state_store

    # 1) 构建全部事件（不含 DTSTAMP/LAST-MODIFIED/SEQUENCE 等易变属性）
    events = []
    for match in matches or []:
        try:
            events.append(create_match_event(match))
        except Exception as exc:
            match_id = getattr(match, 'ID', '?')
            print(f"  Warning - Error processing match {match_id}: {type(exc).__name__}")
            continue

    try:
        events.sort(key=_event_start)
    except Exception as exc:
        print(f"  Warning - Failed to sort events by DTSTART: {type(exc).__name__}")

    # 2) 逐事件指纹 + 日历级哈希（与生成时间/序列号无关）
    event_records = []
    for event in events:
        uid = str(event.get('UID'))
        event_records.append((event, uid, _event_fingerprint(event)))
    content_hash = _calendar_content_hash([(uid, fingerprint) for _, uid, fingerprint in event_records])

    # 防御：极端情况下同一球员在同一赛事同一轮跟同一对手出现两场（稳定键碰撞），
    # 客户端会按 UID 合并事件。这里只告警不阻断，便于运维发现数据异常。
    seen_uids = set()
    duplicate_uids = sorted({uid for _, uid, _ in event_records
                             if uid in seen_uids or seen_uids.add(uid)})
    if duplicate_uids:
        print(f"  Warning - duplicate VEVENT UID in calendar (stable-key collision): "
              f"{len(duplicate_uids)} uid(s), e.g. {duplicate_uids[:3]}")

    # 3) 上一次输出：内容未变则直接返回旧字节（保持 mtime/ETag 稳定 → 304）
    previous_raw, previous_hash, previous_events = _read_previous_calendar(previous_ics_path)
    if previous_raw is not None and previous_hash == content_hash:
        print(f"  = Calendar content unchanged (hash {content_hash}); keeping previous file")
        return previous_raw

    # 4) 载入 DB 中的逐事件状态；DB 不可用/失败时退回旧 ICS 解析（不影响生成）
    db_states = {}
    if store is not None and hasattr(store, 'load_states'):
        try:
            db_states = store.load_states([uid for _, uid, _ in event_records]) or {}
        except Exception as exc:
            print(f"  Warning - Failed to load ICS event state from DB "
                  f"({type(exc).__name__}); falling back to previous ICS")
            db_states = {}

    # 5) 逐事件决定 SEQUENCE / DTSTAMP / LAST-MODIFIED，并收集需要落库的变更
    calendar = Calendar()
    _build_calendar_header(calendar, player_info, year, _calendar_refresh_hours(), content_hash)

    changed_states = []
    for event, uid, fingerprint in event_records:
        db_state = db_states.get(uid)
        old_state = previous_events.get(uid)
        base = db_state or old_state

        if base is not None and str(base.get('content_hash') or '') == fingerprint:
            # 内容未变：沿用旧 SEQUENCE，时间戳从旧状态继承（无旧状态时用 now）
            sequence = int(base.get('sequence') or 0)
            last_modified, dtstamp = _timestamps_from_state(base)
            if last_modified is None and old_state is not None:
                last_modified, dtstamp = _timestamps_from_state(old_state)
            last_modified = last_modified or now
            dtstamp = dtstamp or last_modified
            changed = False
        elif base is not None:
            # 内容变化：SEQUENCE 单调 +1。DB 与旧 ICS 可能因迁移/恢复不同步，
            # 取两者较大值再 +1，避免 SEQUENCE 回退导致客户端忽略更新。
            sequence = int(base.get('sequence') or 0) + 1
            if db_state is not None and old_state is not None:
                sequence = max(sequence, int(old_state.get('sequence') or 0) + 1)
            last_modified = dtstamp = now
            changed = True
        else:
            # 全新事件：SEQUENCE 从 0 开始（RFC 5545 惯例）
            sequence = 0
            last_modified = dtstamp = now
            changed = True

        event.add('dtstamp', dtstamp)        # RFC 5545: VEVENT 必填
        event.add('last-modified', last_modified)  # 帮助客户端判断是否更新
        event.add('sequence', sequence)
        calendar.add_component(event)

        # 变更/新事件必须落库；另外把「DB 中还没有、但能从旧 ICS 继承」的事件补录，
        # 让 DB 在首次升级后自动补齐状态。
        if changed or db_state is None:
            changed_states.append({
                'uid': uid,
                'content_hash': fingerprint,
                'sequence': sequence,
                'last_modified': last_modified,
            })

    # 6) 保存事件状态（失败不阻塞：下次会退回旧 ICS 解析）
    if changed_states and store is not None and hasattr(store, 'save_states'):
        try:
            saved = store.save_states(changed_states)
            if saved:
                print(f"  ↑ Saved ICS event state: {saved} row(s)")
        except Exception as exc:
            print(f"  Warning - Failed to save ICS event state "
                  f"({type(exc).__name__}); generation continues")

    # 返回 bytes 以保留 CRLF 行尾和 RFC 5545 folding
    return calendar.to_ical()


def generate_player_calendar(player_id, year, headers=None, max_retries=3, timeout=15,
                             previous_ics_path=None, state_store=None):
    """
    Generate ICS calendar file for a player's matches in a given year

    Args:
        player_id (int): Player ID
        year (int): Year to fetch matches for
        headers (dict): Optional headers for API requests
        max_retries (int): Maximum number of retry attempts
        timeout (int): HTTP request timeout in seconds (default: 15)
        previous_ics_path (str): 上一次生成的 ICS 路径。传入后：内容未变化时
            直接返回旧字节；内容变化时逐事件递增 SEQUENCE（DB 状态优先）。
        state_store: 事件状态存储（测试注入用），默认 ics_state 模块。

    Returns:
        bytes: ICS calendar content as bytes (CRLF + RFC 5545 folding)
    """
    # Initialize API client with timeout
    if headers is None:
        headers = {'X-Requested-By': api_config['x_requested_by']}

    # Create a requests session with timeout
    session = requests.Session()
    retry_strategy = Retry(
        total=0,  # No automatic retries at requests level (we handle it below)
        backoff_factor=0,
        status_forcelist=[],
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    # Note: SnookerOrgApi doesn't expose timeout, so we'll handle it in retry logic
    client = SnookerOrgApi(headers=headers)

    # Fetch matches with retry logic and timeout protection
    matches = None
    last_error = None

    for attempt in range(max_retries):
        try:
            # Use timeout to prevent infinite waiting
            # This is implemented at the requests layer
            matches = client.player_matches(player_id, year)
        except requests.Timeout:
            last_error = "Timeout"
            if attempt < max_retries - 1:
                wait_time = 2 ** (attempt + 1)  # Exponential backoff: 2s, 4s, 8s
                print(f"  Attempt {attempt + 1}/{max_retries} failed: Timeout. Retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                print(f"  All {max_retries} attempts failed (timeouts). Skipping player.")
                return None
        except requests.exceptions.JSONDecodeError:
            last_error = "Invalid JSON response"
            if attempt < max_retries - 1:
                wait_time = 2 ** (attempt + 1)
                print(f"  Attempt {attempt + 1}/{max_retries} failed: Invalid response. Retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                print(f"  All {max_retries} attempts failed (invalid responses). Skipping player.")
                return None
        except Exception as e:
            last_error = e
            if attempt < max_retries - 1:
                wait_time = 2 ** (attempt + 1)  # Exponential backoff: 2s, 4s, 8s
                print(f"  Attempt {attempt + 1}/{max_retries} failed: {type(e).__name__}. Retrying in {wait_time}s...")
                time.sleep(wait_time)
            else:
                print(f"  All {max_retries} attempts failed. Skipping player. Last error: {type(e).__name__}")
                return None  # Return None instead of raising exception

        if matches is not None:
            break  # Got a usable result (non-empty match list)

        # The snooker library returns None both when the API is rate-limited
        # (403.502 HTML page -> JSON decoding fails) and when the player has no
        # matches for the season. Wait out the rate-limit window before retrying
        # (api.snooker.org allows roughly 2 requests/minute per IP).
        if attempt < max_retries - 1:
            wait_time = 65 if attempt == 0 else 2 ** (attempt + 1)
            print(f"  Attempt {attempt + 1}/{max_retries} returned no data (likely API rate-limit); retrying in {wait_time}s...")
            time.sleep(wait_time)
            continue

        print(f"  No data after {max_retries} attempts (rate-limited or no matches this season).")

    if not matches:
        return None

    print(f"Found {len(matches)} matches")
    player_info = query_player_info(player_id)

    return build_calendar(
        matches,
        player_info,
        year,
        previous_ics_path=previous_ics_path,
        state_store=state_store,
    )


def main():
    """
    Main function to handle command line arguments and generate calendar
    """
    if len(sys.argv) < 3:
        print("Usage: python player_matches_to_ics.py <player_id> <year> [output_file.ics]")
        print("Example: python player_matches_to_ics.py 5 2025 ronnie_osullivan_2025.ics")
        sys.exit(1)

    player_id = int(sys.argv[1])
    year = int(sys.argv[2])
    output_file = sys.argv[3] if len(sys.argv) > 3 else f"player_{player_id}_{year}.ics"

    try:
        # Generate calendar (bytes); 若目标文件已存在则传入以启用
        # "内容未变则复用旧文件 + 逐事件 SEQUENCE 递增" 逻辑。
        previous_path = output_file if os.path.exists(output_file) else None
        ics_bytes = generate_player_calendar(player_id, year, previous_ics_path=previous_path)

        if ics_bytes is None:
            print("No matches found, exiting.")
            sys.exit(1)

        # 原子写，避免读者拿到半截文件
        ics_io.atomic_write(output_file, ics_bytes)

        print(f"Successfully created calendar file: {output_file}")
        # Count VEVENT occurrences in bytes
        print(f"Calendar contains events for {ics_bytes.count(b'BEGIN:VEVENT')} matches")

    except Exception as e:
        print(f"Error generating calendar: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()
