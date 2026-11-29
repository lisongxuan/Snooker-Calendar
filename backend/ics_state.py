"""ics_state.py — ICS 事件级状态持久化（逐事件 SEQUENCE / content_hash）

背景
----
`commit 203e4e2` 的 SEQUENCE 是「日历级」：任一事件变化 → 全部 VEVENT 共用同一个
SEQUENCE 值并一起 +1。RFC 5545 §3.8.7.4 期望的是「逐事件」递增，客户端只需要
重同步真正变化的那一场。此外，SEQUENCE 只存在 ICS 文件里时，一旦文件丢失/从备份
恢复，SEQUENCE 会回退到 0，客户端可能忽略后续更新。

本模块把「UID → (事件内容指纹, SEQUENCE, LAST-MODIFIED)」持久化到 MySQL 表
`ics_event_state`：

    uid           VARCHAR(190) 主键（= VEVENT 的 UID）
    content_hash  CHAR(64)      事件级 SHA-256（序列化时排除 DTSTAMP/LAST-MODIFIED/SEQUENCE）
    sequence      INT           该事件当前 SEQUENCE
    last_modified DATETIME      naive UTC；用于「内容未变的事件继承旧时间戳」
    updated_at    DATETIME      naive UTC；最后一次写入本表的时间

设计约束
--------
* 复用 `query_data.engine`（不在本模块另建 engine，避免又多一个连接池）。
* **DB 不可用时绝不崩溃**：所有函数捕获异常、打印一次 WARN 并退化为空结果；
  调用方（player_matches_to_ics.build_calendar）在拿不到 DB 状态时退回解析旧 ICS
  文件，功能不受影响。
* `build_calendar(state_store=...)` 允许注入 fake 对象（测试用），本模块的函数
  集合本身即可直接当作默认 store 使用：
      load_states(uids) -> {uid: {...}}
      save_states(states) -> int
      is_available() -> bool
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone

import sqlalchemy as sqla
from sqlalchemy.dialects.mysql import insert as mysql_insert

TABLE_NAME = 'ics_event_state'

# 注意：uid 用 VARCHAR(190) 是为了留出 utf8mb4 索引长度余量（190*4<=767，兼容旧
# InnoDB 行格式）；我们实际生成的 UID 远短于此。
_CREATE_SQL = """
CREATE TABLE IF NOT EXISTS ics_event_state (
    uid VARCHAR(190) NOT NULL,
    content_hash CHAR(64) NOT NULL,
    sequence INT NOT NULL DEFAULT 0,
    last_modified DATETIME NULL,
    updated_at DATETIME NULL,
    PRIMARY KEY (uid)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

_metadata = sqla.MetaData()
ics_event_state = sqla.Table(
    TABLE_NAME,
    _metadata,
    sqla.Column('uid', sqla.String(190), primary_key=True),
    sqla.Column('content_hash', sqla.CHAR(64), nullable=False),
    sqla.Column('sequence', sqla.Integer, nullable=False, default=0),
    sqla.Column('last_modified', sqla.DateTime, nullable=True),
    sqla.Column('updated_at', sqla.DateTime, nullable=True),
    mysql_engine='InnoDB',
    mysql_charset='utf8mb4',
)

_ensure_lock = threading.Lock()
_ensure_state = None  # None=尚未探测, True=表可用, False=不可用（本次进程内不再重试）
_warned = set()


def _warn(key: str, message: str) -> None:
    """同一类告警每进程只打印一次，避免 129 个球员刷屏。"""
    if key in _warned:
        return
    _warned.add(key)
    print(f"[ics_state] WARN: {message}")


def _get_engine():
    """延迟导入 query_data.engine：避免循环 import，也便于测试整体替换。"""
    from query_data import engine  # noqa: WPS433 (intentional late import)
    return engine


def reset_for_tests() -> None:
    """仅测试使用：清空表探测缓存与告警去重集合。"""
    global _ensure_state
    with _ensure_lock:
        _ensure_state = None
    _warned.clear()


def _to_naive_utc(value):
    """datetime → naive UTC（MySQL DATETIME 不带时区）。"""
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def ensure_table() -> bool:
    """确保 ics_event_state 表存在；返回是否可用。结果按进程缓存。"""
    global _ensure_state
    with _ensure_lock:
        if _ensure_state is not None:
            return _ensure_state
        try:
            engine = _get_engine()
            with engine.begin() as conn:
                conn.execute(sqla.text(_CREATE_SQL))
            _ensure_state = True
        except Exception as exc:  # DB 断连 / 权限不足 / 驱动缺失 …
            _ensure_state = False
            _warn(
                'ensure',
                f'{TABLE_NAME} 不可用（{type(exc).__name__}: {exc}）；'
                '逐事件 SEQUENCE 将退回「解析旧 ICS」模式，功能不受影响',
            )
        return _ensure_state


def is_available() -> bool:
    return ensure_table()


def load_states(uids) -> dict:
    """按 UID 批量读取状态。

    Returns:
        {uid: {'uid': str, 'content_hash': str, 'sequence': int,
               'last_modified': datetime|None}}
        DB 不可用或查询失败时返回 {}（不抛异常）。
    """
    uids = [str(u) for u in (uids or []) if u]
    if not uids:
        return {}
    if not is_available():
        return {}
    result = {}
    try:
        engine = _get_engine()
        with engine.connect() as conn:
            for start in range(0, len(uids), 500):  # 单次 IN 列表上限，避免 SQL 过长
                chunk = uids[start:start + 500]
                stmt = sqla.select(
                    ics_event_state.c.uid,
                    ics_event_state.c.content_hash,
                    ics_event_state.c.sequence,
                    ics_event_state.c.last_modified,
                ).where(ics_event_state.c.uid.in_(chunk))
                for row in conn.execute(stmt).mappings():
                    result[row['uid']] = {
                        'uid': row['uid'],
                        'content_hash': row['content_hash'],
                        'sequence': int(row['sequence'] or 0),
                        'last_modified': row['last_modified'],
                    }
    except Exception as exc:
        _warn('load', f'读取 {TABLE_NAME} 失败（{type(exc).__name__}: {exc}），退回旧 ICS 解析')
        return {}
    return result


def save_states(states) -> int:
    """批量 upsert 事件状态（MySQL INSERT ... ON DUPLICATE KEY UPDATE）。

    Args:
        states: 可迭代的 dict，每个至少包含 uid/content_hash/sequence，
                可选 last_modified（datetime，naive UTC 或 aware）与 updated_at。

    Returns:
        写入（含更新）的行数；DB 不可用或失败时返回 0（不抛异常）。
    """
    rows = []
    now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
    for state in states or []:
        if not isinstance(state, dict):
            continue
        uid = state.get('uid')
        content_hash = state.get('content_hash')
        if not uid or not content_hash:
            continue
        rows.append({
            'uid': str(uid)[:190],
            'content_hash': str(content_hash)[:64],
            'sequence': int(state.get('sequence') or 0),
            'last_modified': _to_naive_utc(state.get('last_modified')),
            'updated_at': _to_naive_utc(state.get('updated_at')) or now_naive,
        })
    if not rows:
        return 0
    if not is_available():
        return 0
    saved = 0
    try:
        engine = _get_engine()
        with engine.begin() as conn:
            for start in range(0, len(rows), 200):
                chunk = rows[start:start + 200]
                stmt = mysql_insert(ics_event_state).values(chunk)
                stmt = stmt.on_duplicate_key_update(
                    content_hash=stmt.inserted.content_hash,
                    sequence=stmt.inserted.sequence,
                    last_modified=stmt.inserted.last_modified,
                    updated_at=stmt.inserted.updated_at,
                )
                conn.execute(stmt)
                saved += len(chunk)
    except Exception as exc:
        _warn('save', f'写入 {TABLE_NAME} 失败（{type(exc).__name__}: {exc}），本次不落库')
        return 0
    return saved


__all__ = [
    'TABLE_NAME',
    'ensure_table',
    'is_available',
    'load_states',
    'save_states',
    'reset_for_tests',
]
