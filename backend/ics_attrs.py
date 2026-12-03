"""ics_attrs.py — RFC 7986 日历级属性值的跨版本兼容构造

为什么单独一个模块
------------------
`REFRESH-INTERVAL` 的值必须是 RFC 5545 DURATION（例如 `PT3H`）。`icalendar` 的
行为在两个大版本间不兼容（07b 复审 §3.4 实测）：

* 6.3.2（生产版本）：`cal.add('refresh-interval', 'PT3H', parameters={'VALUE': 'DURATION'})`
  输出合法；但直接传 `timedelta` 会输出非法的 `3:00:00`。
* 7.3.2：传字符串直接 `TypeError: You must use datetime, date, timedelta ...`，
  被上层 `except: pass` 吞掉后属性静默消失；传 `vDuration(timedelta(...))` 才合法。

结论：唯一在两个版本都正确的写法是 `vDuration(timedelta(hours=n))`。本模块把
这段「版本敏感」逻辑独立出来，既让生产代码只有一处实现，也方便用 icalendar 7.x
的隔离 venv 直接导入本模块验证（见 `test_ics_generation.py` 的说明与实现日志）。
"""
from __future__ import annotations

from datetime import timedelta

from icalendar import vDuration


def refresh_interval_value(hours):
    """把小时数构造成 RFC 7986 REFRESH-INTERVAL 的 DURATION 值。"""
    return vDuration(timedelta(hours=int(hours)))


def published_ttl_value(hours) -> str:
    """X-PUBLISHED-TTL（Google 扩展）的字符串值，与 REFRESH-INTERVAL 保持一致。"""
    return f'PT{int(hours)}H'


def add_refresh_interval(calendar, hours):
    """在 VCALENDAR 上添加 REFRESH-INTERVAL;VALUE=DURATION:PT{n}H。

    注意：这里刻意不捕获异常——真出问题时应该让调用方记录 WARN 并继续生成，
    而不是像旧实现那样 `except Exception: pass` 静默丢属性。
    """
    calendar.add(
        'refresh-interval',
        refresh_interval_value(hours),
        parameters={'VALUE': 'DURATION'},
    )
    return True


__all__ = ['refresh_interval_value', 'published_ttl_value', 'add_refresh_interval']
