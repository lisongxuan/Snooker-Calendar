"""Display-only Chinese labels.

The database keeps upstream English names and statuses.  These helpers are used
by the HTML templates only, so data, slugs, feeds and UIDs stay untouched.
"""
from __future__ import annotations

import re

_ROUND_NAMES_ZH = {
    "round-robin": "循环赛",
    "round robin": "循环赛",
    "quarterfinal": "四分之一决赛",
    "quarterfinals": "四分之一决赛",
    "quarter-final": "四分之一决赛",
    "quarter-finals": "四分之一决赛",
    "semifinal": "半决赛",
    "semifinals": "半决赛",
    "semi-final": "半决赛",
    "semi-finals": "半决赛",
    "final": "决赛",
    "finals": "决赛",
    "last 16": "16 强",
    "last 32": "32 强",
    "last 64": "64 强",
    "last 128": "128 强",
    "wild card round": "外卡轮",
    "wildcard round": "外卡轮",
    "qualifying": "资格赛",
    "qualifiers": "资格赛",
}

_ROUND_RE = re.compile(r"^(qual\s+)?round\s+(\d+)$", re.IGNORECASE)
_BEST_OF_RE = re.compile(r"^best\s+of\s+(\d+)$", re.IGNORECASE)

_STATUS_ZH = {
    "scheduled": "已排期",
    "in progress": "进行中",
    "live": "进行中",
    "interval": "局间休息",
    "finished": "已结束",
    "completed": "已结束",
    "upcoming": "即将开始",
    "cancelled": "已取消",
    "canceled": "已取消",
    "no result": "无结果",
    "walkover": "不战而胜",
    "unknown": "未知",
}


def round_name_zh(name: str | None) -> str:
    """Chinese label for a round name such as ``Round 1`` or ``Quarterfinals``.

    Unknown names are returned unchanged: showing upstream English is better
    than inventing a wrong translation for an unusual round.
    """
    text = (name or "").strip()
    if not text:
        return ""
    match = _ROUND_RE.match(text)
    if match:
        prefix = "资格赛第" if match.group(1) else "第"
        return f"{prefix} {match.group(2)} 轮"
    return _ROUND_NAMES_ZH.get(text.casefold(), text)


def best_of_zh(value: str | None) -> str:
    """``Best of 11`` -> ``11 局制`` (Chinese frame-format label)."""
    text = (value or "").strip()
    if not text:
        return ""
    match = _BEST_OF_RE.match(text)
    if match:
        return f"{match.group(1)} 局制"
    return text


def status_zh(value: str | None) -> str:
    """Chinese label for event/match statuses used in pills and table cells."""
    text = (value or "").strip()
    return _STATUS_ZH.get(text.casefold(), text)


__all__ = ["best_of_zh", "round_name_zh", "status_zh"]
