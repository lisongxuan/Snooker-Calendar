"""Display-only Chinese labels.

The database keeps upstream English names and statuses.  These helpers are used
by the HTML templates only, so data, slugs, feeds and UIDs stay untouched.
"""
from __future__ import annotations

import datetime as _dt
import re
import unicodedata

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


# Generic event types (the production snapshot leaves this field empty, so the
# templates fall back to "Snooker").  Unknown values stay in English rather
# than inventing a translation; event names and venues are never changed.
_EVENT_TYPE_ZH = {
    "snooker": "斯诺克",
    "ranking": "排名赛",
    "ranked": "排名赛",
    "invitational": "邀请赛",
    "women's snooker": "女子斯诺克",
    "womens snooker": "女子斯诺克",
    "seniors": "元老赛",
    "amateur": "业余赛",
    "team": "团体赛",
    "qualifier": "资格赛",
    "qualifying": "资格赛",
    "exhibition": "表演赛",
}


def event_type_zh(value: str | None) -> str:
    """Chinese label for the generic event type shown in the page eyebrow."""
    text = (value or "").strip()
    if not text:
        return _EVENT_TYPE_ZH["snooker"]
    return _EVENT_TYPE_ZH.get(text.casefold(), text)


# Country/region names are display-only.  The database keeps the upstream
# English value; unknown places deliberately fall back to that English text so
# a new federation never shows a wrong or blank location.
_COUNTRY_ZH = {
    # Home nations and neighbours
    "china": "中国",
    "chn": "中国",
    "pr china": "中国",
    "people's republic of china": "中国",
    "england": "英格兰",
    "eng": "英格兰",
    "scotland": "苏格兰",
    "sco": "苏格兰",
    "wales": "威尔士",
    "wal": "威尔士",
    "northern ireland": "北爱尔兰",
    "nir": "北爱尔兰",
    "ireland": "爱尔兰",
    "republic of ireland": "爱尔兰",
    "irl": "爱尔兰",
    "united kingdom": "英国",
    "great britain": "英国",
    "uk": "英国",
    "gbr": "英国",
    "jersey": "泽西",
    "isle of man": "马恩岛",
    "guernsey": "根西",
    # Europe
    "belgium": "比利时",
    "bel": "比利时",
    "germany": "德国",
    "ger": "德国",
    "france": "法国",
    "fra": "法国",
    "netherlands": "荷兰",
    "holland": "荷兰",
    "ned": "荷兰",
    "spain": "西班牙",
    "esp": "西班牙",
    "italy": "意大利",
    "ita": "意大利",
    "portugal": "葡萄牙",
    "por": "葡萄牙",
    "poland": "波兰",
    "pol": "波兰",
    "ukraine": "乌克兰",
    "ukr": "乌克兰",
    "latvia": "拉脱维亚",
    "lat": "拉脱维亚",
    "lithuania": "立陶宛",
    "ltu": "立陶宛",
    "estonia": "爱沙尼亚",
    "est": "爱沙尼亚",
    "finland": "芬兰",
    "fin": "芬兰",
    "sweden": "瑞典",
    "swe": "瑞典",
    "norway": "挪威",
    "nor": "挪威",
    "denmark": "丹麦",
    "den": "丹麦",
    "iceland": "冰岛",
    "isl": "冰岛",
    "switzerland": "瑞士",
    "sui": "瑞士",
    "austria": "奥地利",
    "aut": "奥地利",
    "czech republic": "捷克",
    "czechia": "捷克",
    "cze": "捷克",
    "slovakia": "斯洛伐克",
    "svk": "斯洛伐克",
    "hungary": "匈牙利",
    "hun": "匈牙利",
    "romania": "罗马尼亚",
    "rou": "罗马尼亚",
    "bulgaria": "保加利亚",
    "bul": "保加利亚",
    "croatia": "克罗地亚",
    "cro": "克罗地亚",
    "serbia": "塞尔维亚",
    "srb": "塞尔维亚",
    "slovenia": "斯洛文尼亚",
    "slo": "斯洛文尼亚",
    "bosnia and herzegovina": "波黑",
    "bih": "波黑",
    "moldova": "摩尔多瓦",
    "mda": "摩尔多瓦",
    "belarus": "白俄罗斯",
    "blr": "白俄罗斯",
    "russia": "俄罗斯",
    "rus": "俄罗斯",
    "georgia": "格鲁吉亚",
    "geo": "格鲁吉亚",
    "armenia": "亚美尼亚",
    "arm": "亚美尼亚",
    "greece": "希腊",
    "gre": "希腊",
    "turkey": "土耳其",
    "tur": "土耳其",
    "cyprus": "塞浦路斯",
    "cyp": "塞浦路斯",
    "malta": "马耳他",
    "mlt": "马耳他",
    "luxembourg": "卢森堡",
    "lux": "卢森堡",
    "monaco": "摩纳哥",
    "mco": "摩纳哥",
    # Asia
    "thailand": "泰国",
    "tha": "泰国",
    "india": "印度",
    "ind": "印度",
    "iran": "伊朗",
    "irn": "伊朗",
    "pakistan": "巴基斯坦",
    "pak": "巴基斯坦",
    "qatar": "卡塔尔",
    "qat": "卡塔尔",
    "saudi arabia": "沙特阿拉伯",
    "ksa": "沙特阿拉伯",
    "uae": "阿联酋",
    "united arab emirates": "阿联酋",
    "bahrain": "巴林",
    "bhr": "巴林",
    "kuwait": "科威特",
    "kuw": "科威特",
    "oman": "阿曼",
    "omn": "阿曼",
    "jordan": "约旦",
    "jor": "约旦",
    "lebanon": "黎巴嫩",
    "lib": "黎巴嫩",
    "iraq": "伊拉克",
    "irq": "伊拉克",
    "israel": "以色列",
    "isr": "以色列",
    "japan": "日本",
    "jpn": "日本",
    "south korea": "韩国",
    "korea": "韩国",
    "kor": "韩国",
    "hong kong": "香港",
    "hkg": "香港",
    "macau": "澳门",
    "macao": "澳门",
    "mac": "澳门",
    "taiwan": "台湾",
    "chinese taipei": "台湾",
    "tpe": "台湾",
    "malaysia": "马来西亚",
    "mas": "马来西亚",
    "mys": "马来西亚",
    "singapore": "新加坡",
    "sgp": "新加坡",
    "philippines": "菲律宾",
    "phi": "菲律宾",
    "vietnam": "越南",
    "vie": "越南",
    "indonesia": "印尼",
    "ina": "印尼",
    "kazakhstan": "哈萨克斯坦",
    "kaz": "哈萨克斯坦",
    "uzbekistan": "乌兹别克斯坦",
    "uzb": "乌兹别克斯坦",
    "mongolia": "蒙古",
    "mng": "蒙古",
    "nepal": "尼泊尔",
    "nep": "尼泊尔",
    "bangladesh": "孟加拉国",
    "ban": "孟加拉国",
    "sri lanka": "斯里兰卡",
    "sri": "斯里兰卡",
    # Oceania / Americas / Africa
    "australia": "澳大利亚",
    "aus": "澳大利亚",
    "new zealand": "新西兰",
    "nzl": "新西兰",
    "united states": "美国",
    "united states of america": "美国",
    "usa": "美国",
    "america": "美国",
    "canada": "加拿大",
    "can": "加拿大",
    "mexico": "墨西哥",
    "mex": "墨西哥",
    "brazil": "巴西",
    "bra": "巴西",
    "argentina": "阿根廷",
    "arg": "阿根廷",
    "chile": "智利",
    "chi": "智利",
    "colombia": "哥伦比亚",
    "col": "哥伦比亚",
    "peru": "秘鲁",
    "per": "秘鲁",
    "south africa": "南非",
    "rsa": "南非",
    "egypt": "埃及",
    "egy": "埃及",
    "morocco": "摩洛哥",
    "mar": "摩洛哥",
    "tunisia": "突尼斯",
    "tun": "突尼斯",
    "nigeria": "尼日利亚",
    "nga": "尼日利亚",
    "kenya": "肯尼亚",
    "ken": "肯尼亚",
}

# Latin characters that NFKD does not decompose.  They are common in player
# names (Michał, Nüßle) and would otherwise never match a plain-ASCII query.
_FOLD_CHARS = str.maketrans(
    {
        "ł": "l",
        "Ł": "L",
        "ø": "o",
        "Ø": "O",
        "đ": "d",
        "Đ": "D",
        "ð": "d",
        "Ð": "D",
        "þ": "th",
        "Þ": "Th",
        "ß": "ss",
        "æ": "ae",
        "Æ": "AE",
        "œ": "oe",
        "Œ": "OE",
        "ı": "i",
    }
)


def human_date_zh(value: str | None) -> str:
    """``2026-12-03`` -> ``2026年12月3日``; unknown dates stay unchanged."""
    text = str(value or "").strip()[:10]
    try:
        day = _dt.date.fromisoformat(text)
    except ValueError:
        return text
    return f"{day.year}年{day.month}月{day.day}日"


def date_range_zh(start: str | None, end: str | None = None) -> str:
    """Chinese date range used on event cards and event pages."""
    first = human_date_zh(start)
    last = human_date_zh(end)
    if first and last and first != last:
        return f"{first} – {last}"
    return first or last


def country_zh(value: str | None) -> str:
    """Chinese display name for a country/region, English when unknown."""
    text = (value or "").strip()
    if not text:
        return ""
    return _COUNTRY_ZH.get(text.casefold(), text)


def search_key(value: str | None) -> str:
    """Normalised haystack for the client-side filters.

    The JS filter applies the same folding to the query.  Accents, apostrophes
    and punctuation are ignored, so ``michal szubarczyk`` matches
    ``Michał Szubarczyk`` and ``o connor`` matches ``Joe O'Connor``.  NFKC runs
    first so full-width letters/digits fold too.  CJK text is kept intact.
    """
    text = unicodedata.normalize(
        "NFKD", unicodedata.normalize("NFKC", str(value or ""))
    ).translate(_FOLD_CHARS)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = " ".join(
        "".join(ch if ch.isalnum() else " " for ch in text).casefold().split()
    )
    return text


__all__ = [
    "best_of_zh",
    "country_zh",
    "date_range_zh",
    "event_type_zh",
    "human_date_zh",
    "round_name_zh",
    "search_key",
    "status_zh",
]
