"""Curated Simplified Chinese names and search aliases.

The snapshot keeps upstream English names.  This module is a **display/search
overlay only**: :mod:`almanac.build` copies the matching ``name_zh`` and
``search_aliases`` onto the in-memory ``Player``/``Event`` objects, but it never
writes to SQLite, never changes slugs, UIDs or ICS titles, and never overrides
the English name.

Editorial rules
---------------
* Only names with a well-known, stable Chinese rendering are listed.  Ambiguous
  newcomers are deliberately left out (the build then falls back to the English
  name) rather than guessed.
* ``source`` records where the rendering comes from: ``Wikipedia``,
  ``官方中文名`` or ``人工整理`` (manual compilation of mainstream Chinese
  snooker media usage).
* Aliases are fan-facing: common transliteration variants plus established
  nicknames (火箭, 小特, 塞大师, 囧哥, ...).  Nicknames are **never** used as
  the primary heading; the English name stays the canonical page name.
* Event names are matched exactly first, then a small set of deterministic
  suffixes (``Qualifiers``, ``Group A``, ``Stage One Group 24``) is translated
  from the matched base event.  Anything else returns ``None`` and is shown in
  English.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable

SOURCE_MANUAL = "人工整理"
SOURCE_WIKIPEDIA = "Wikipedia"
SOURCE_OFFICIAL = "官方中文名"


@dataclass(frozen=True)
class NameEntry:
    """A Chinese display name plus searchable variants."""

    name_zh: str
    aliases: tuple[str, ...] = ()
    source: str = SOURCE_MANUAL
    # Alternative romanisations that appear in upstream snapshots, e.g.
    # ``Ng On Yee`` for ``Onyee Ng`` or an ASCII spelling of a diacritic name.
    english_aliases: tuple[str, ...] = ()


def _p(
    name_zh: str,
    aliases: Iterable[str] = (),
    source: str = SOURCE_MANUAL,
    english: Iterable[str] = (),
) -> NameEntry:
    return NameEntry(
        name_zh=name_zh,
        aliases=tuple(aliases),
        source=source,
        english_aliases=tuple(english),
    )


def _e(
    name_zh: str,
    aliases: Iterable[str] = (),
    source: str = SOURCE_MANUAL,
) -> NameEntry:
    return NameEntry(name_zh=name_zh, aliases=tuple(aliases), source=source)


# ---------------------------------------------------------------------------
# Players
# ---------------------------------------------------------------------------
# Keys are the upstream English display names.  The top 64 of the 2026/27
# snapshot are all covered; Chinese/Hong Kong players and leading women players
# are added even when they sit outside that cut.
PLAYER_ENTRIES: dict[str, NameEntry] = {
    # --- top 16 ---------------------------------------------------------
    "Zhao Xintong": _p("赵心童", ("赵公子",), SOURCE_OFFICIAL),
    "Wu Yize": _p("吴宜泽", (), SOURCE_OFFICIAL),
    "Neil Robertson": _p("尼尔·罗伯逊", ("萝卜", "罗伯逊"), SOURCE_WIKIPEDIA),
    "Mark Selby": _p("马克·塞尔比", ("塞大师", "莱斯特小丑", "塞尔比"), SOURCE_WIKIPEDIA),
    "Judd Trump": _p("贾德·特鲁姆普", ("小特", "特朗普", "特鲁姆普"), SOURCE_WIKIPEDIA),
    "John Higgins": _p("约翰·希金斯", ("巫师", "希金斯"), SOURCE_WIKIPEDIA),
    "Shaun Murphy": _p("肖恩·墨菲", ("魔术师", "墨菲"), SOURCE_WIKIPEDIA),
    "Kyren Wilson": _p("凯伦·威尔逊", ("囧哥", "威尔逊"), SOURCE_WIKIPEDIA),
    "Mark Williams": _p(
        "马克·威廉姆斯",
        ("金左手", "威廉姆斯"),
        SOURCE_WIKIPEDIA,
        english=("Mark J Williams",),
    ),
    "Barry Hawkins": _p("巴里·霍金斯", ("霍金斯",), SOURCE_WIKIPEDIA),
    "Mark Allen": _p("马克·艾伦", ("小钢炮", "艾伦"), SOURCE_WIKIPEDIA),
    "Chris Wakelin": _p("克里斯·韦克林", ("韦克林",), SOURCE_MANUAL),
    "Ronnie O'Sullivan": _p(
        "罗尼·奥沙利文",
        ("火箭", "奥沙利文", "罗尼"),
        SOURCE_WIKIPEDIA,
    ),
    "Xiao Guodong": _p("肖国栋", ("果冻",), SOURCE_OFFICIAL),
    "Ali Carter": _p("阿里·卡特", ("机长", "卡特"), SOURCE_WIKIPEDIA),
    "Chang Bingyu": _p("常冰玉", (), SOURCE_OFFICIAL),
    # --- top 17-32 ------------------------------------------------------
    "Jak Jones": _p("杰克·琼斯", ("琼斯",), SOURCE_MANUAL),
    "Zhou Yuelong": _p("周跃龙", (), SOURCE_OFFICIAL),
    "Jack Lisowski": _p("杰克·利索夫斯基", ("利索夫斯基",), SOURCE_WIKIPEDIA),
    "Stuart Bingham": _p("斯图尔特·宾汉姆", ("宾汉姆",), SOURCE_WIKIPEDIA),
    "Zhang Anda": _p("张安达", (), SOURCE_OFFICIAL),
    "Thepchaiya Un-Nooh": _p(
        "塔猜亚·乌诺",
        ("塔猜亚", "乌诺"),
        SOURCE_MANUAL,
        english=("Thepchaiya Un Nooh",),
    ),
    "Ding Junhui": _p("丁俊晖", ("小丁",), SOURCE_WIKIPEDIA),
    "Elliot Slessor": _p("埃利奥特·斯莱塞", ("斯莱塞",), SOURCE_MANUAL),
    "Si Jiahui": _p("斯佳辉", (), SOURCE_OFFICIAL),
    "Yuan Sijun": _p("袁思俊", (), SOURCE_OFFICIAL),
    "Lei Peifan": _p("雷佩凡", (), SOURCE_OFFICIAL),
    "Gary Wilson": _p("加里·威尔逊", ("威尔逊",), SOURCE_MANUAL),
    "Pang Junxu": _p("庞俊旭", (), SOURCE_OFFICIAL),
    "Hossein Vafaei": _p("侯赛因·瓦菲", ("瓦菲",), SOURCE_MANUAL),
    "Stephen Maguire": _p("斯蒂芬·马奎尔", ("马奎尔",), SOURCE_WIKIPEDIA),
    "Joe O'Connor": _p("乔·奥康纳", ("奥康纳",), SOURCE_MANUAL),
    # --- top 33-48 ------------------------------------------------------
    "Noppon Saengkham": _p("诺鹏·桑坎姆", ("诺庞·桑坎姆", "桑坎姆"), SOURCE_MANUAL),
    "David Gilbert": _p("大卫·吉尔伯特", ("愤怒的农夫", "吉尔伯特"), SOURCE_WIKIPEDIA),
    "Aaron Hill": _p("亚伦·希尔", ("希尔",), SOURCE_MANUAL),
    "Tom Ford": _p("汤姆·福德", ("福德",), SOURCE_MANUAL),
    "Anthony McGill": _p("安东尼·麦克吉尔", ("麦克吉尔",), SOURCE_WIKIPEDIA),
    "Jackson Page": _p("杰克逊·佩奇", ("佩奇",), SOURCE_MANUAL),
    "Luca Brecel": _p("卢卡·布雷切尔", ("比利时子弹", "布雷切尔"), SOURCE_WIKIPEDIA),
    "Michael Holt": _p("迈克尔·霍尔特", ("霍尔特",), SOURCE_MANUAL),
    "Jimmy Robertson": _p("吉米·罗伯逊", ("罗伯逊",), SOURCE_MANUAL),
    "Ryan Day": _p("瑞恩·戴", ("瑞恩戴",), SOURCE_WIKIPEDIA),
    "Zak Surety": _p("扎克·舒尔蒂", ("舒尔蒂",), SOURCE_MANUAL),
    "Stan Moody": _p("斯坦·穆迪", ("穆迪",), SOURCE_MANUAL),
    "Fan Zhengyi": _p("范争一", (), SOURCE_OFFICIAL),
    "Xu Si": _p("徐思", (), SOURCE_OFFICIAL),
    "Daniel Wells": _p("丹尼尔·威尔斯", ("威尔斯",), SOURCE_MANUAL),
    "Matthew Selt": _p("马修·塞尔特", ("塞尔特",), SOURCE_MANUAL),
    # --- top 49-64 ------------------------------------------------------
    "He Guoqiang": _p("贺国强", (), SOURCE_OFFICIAL),
    "Ricky Walden": _p("里奇·沃顿", ("沃顿",), SOURCE_WIKIPEDIA),
    "Ben Woollaston": _p("本·沃拉斯顿", ("沃拉斯顿",), SOURCE_MANUAL),
    "Matthew Stevens": _p("马修·史蒂文斯", ("史蒂文斯",), SOURCE_WIKIPEDIA),
    "Liu Hongyu": _p("刘宏宇", (), SOURCE_OFFICIAL),
    "Oliver Lines": _p("奥利弗·莱恩斯", ("莱恩斯",), SOURCE_MANUAL),
    "Robbie Williams": _p("罗比·威廉姆斯", ("罗比",), SOURCE_MANUAL),
    "Long Zehuang": _p("龙泽煌", (), SOURCE_OFFICIAL),
    "Martin O'Donnell": _p("马丁·奥唐奈", ("奥唐奈",), SOURCE_MANUAL),
    "David Lilley": _p("大卫·利利", ("利利",), SOURCE_MANUAL),
    "Scott Donaldson": _p("斯科特·唐纳森", ("唐纳森",), SOURCE_MANUAL),
    "Liam Highfield": _p("利亚姆·海菲尔德", ("海菲尔德",), SOURCE_MANUAL),
    "Jiang Jun": _p("江俊", (), SOURCE_OFFICIAL),
    "Ben Mertens": _p("本·默滕斯", ("默滕斯",), SOURCE_MANUAL),
    "Sam Craigie": _p("山姆·克雷吉", ("克雷吉",), SOURCE_MANUAL),
    "Jamie Jones": _p("杰米·琼斯", ("琼斯",), SOURCE_MANUAL),
    # --- Chinese / Hong Kong players (all nationalities in the snapshot) --
    "Lyu Haotian": _p(
        "吕昊天",
        (),
        SOURCE_OFFICIAL,
        english=("Lu Haotian", "Lü Haotian"),
    ),
    "Gao Yang": _p("高阳", (), SOURCE_OFFICIAL),
    "Yao Pengcheng": _p("姚朋成", (), SOURCE_OFFICIAL),
    "Lan Yuhao": _p("蓝裕豪", (), SOURCE_OFFICIAL),
    "Wang Xinbo": _p("王信伯", (), SOURCE_OFFICIAL),
    "Xu Yichen": _p("许医尘", (), SOURCE_OFFICIAL),
    "Zhao Hanyang": _p("赵翰洋", (), SOURCE_OFFICIAL),
    "Liu Wenwei": _p("刘文炜", (), SOURCE_OFFICIAL),
    "Huang Jiahao": _p("黄佳浩", (), SOURCE_OFFICIAL),
    "Luo Zetao": _p("罗泽涛", (), SOURCE_OFFICIAL),
    "Deng Haohui": _p("邓壕辉", (), SOURCE_OFFICIAL),
    "Gong Chenzhi": _p("巩晨智", (), SOURCE_OFFICIAL),
    "Liu Yang": _p("刘杨", (), SOURCE_OFFICIAL),
    "Zhang Yang": _p("张洋", (), SOURCE_OFFICIAL),
    "Chen Ruifu": _p("陈睿夫", (), SOURCE_OFFICIAL),
    "Guan Zhen": _p("管震", (), SOURCE_OFFICIAL),
    "Wu Shengguang": _p("武圣光", (), SOURCE_OFFICIAL),
    "Cheung Ka Wai": _p("张家玮", ("張家瑋",), SOURCE_OFFICIAL),
    "So Man Yan": _p("苏文欣", ("蘇文欣",), SOURCE_OFFICIAL),
    "Onyee Ng": _p(
        "吴安仪",
        ("吳安儀",),
        SOURCE_OFFICIAL,
        english=("Ng On Yee", "Ng On-yee"),
    ),
    "Marco Fu": _p("傅家俊", (), SOURCE_OFFICIAL),
    "Bai Yulu": _p("白雨露", (), SOURCE_OFFICIAL),
    # Extra Chinese names that are not in the current ranking cut but are
    # useful when a future snapshot promotes them.
    "Tian Pengfei": _p("田鹏飞", (), SOURCE_OFFICIAL),
    "Wang Yuchen": _p("王雨晨", (), SOURCE_OFFICIAL),
    # --- leading women players -----------------------------------------
    "Reanne Evans": _p(
        "瑞恩·埃文斯",
        ("瑞安·埃文斯", "瑞妮·埃文斯", "埃文斯"),
        SOURCE_WIKIPEDIA,
    ),
    "Mink Nutcharut": _p(
        "明克·努查鲁特",
        ("明克·努查鲁", "努查鲁特", "努查鲁·旺哈鲁泰", "旺哈鲁泰"),
        SOURCE_WIKIPEDIA,
        english=("Nutcharut Wongharuthai",),
    ),
    "Rebecca Kenna": _p("丽贝卡·肯纳", ("肯纳",), SOURCE_MANUAL),
    "Jessica Woods": _p("杰西卡·伍兹", ("伍兹",), SOURCE_MANUAL),
    # --- selected veterans / extras -------------------------------------
    "Jimmy White": _p("吉米·怀特", ("怀特",), SOURCE_WIKIPEDIA),
    "Ken Doherty": _p("肯·达赫迪", ("达赫迪",), SOURCE_WIKIPEDIA),
    "Joe Perry": _p("乔·佩里", ("佩里",), SOURCE_WIKIPEDIA),
    "Robert Milkins": _p("罗伯特·米尔金斯", ("米尔金斯",), SOURCE_MANUAL),
    "Ishpreet Chadha": _p("伊什普里特·查达", ("查达",), SOURCE_MANUAL),
    "Louis Heathcote": _p("路易斯·希斯科特", ("希斯科特",), SOURCE_MANUAL),
    "Dylan Emery": _p("迪伦·埃默里", ("埃默里",), SOURCE_MANUAL),
    "Liam Pullen": _p("利亚姆·普伦", ("普伦",), SOURCE_MANUAL),
    "Iulian Boiko": _p("尤利安·博伊科", ("博伊科",), SOURCE_MANUAL),
    "David Grace": _p("大卫·格雷斯", ("格雷斯",), SOURCE_MANUAL),
    "Steven Hallworth": _p("史蒂文·霍尔沃斯", ("霍尔沃斯",), SOURCE_MANUAL),
    "Liam Davies": _p("利亚姆·戴维斯", ("戴维斯",), SOURCE_MANUAL),
    "Ian Burns": _p("伊恩·伯恩斯", ("伯恩斯",), SOURCE_MANUAL),
    "Ross Muir": _p("罗斯·缪尔", ("缪尔",), SOURCE_MANUAL),
    "Michał Szubarczyk": _p(
        "米哈乌·苏巴尔奇克",
        ("苏巴尔奇克",),
        SOURCE_MANUAL,
        english=("Michal Szubarczyk",),
    ),
    "Mateusz Baranowski": _p("马特乌什·巴拉诺夫斯基", ("巴拉诺夫斯基",), SOURCE_MANUAL),
    "Mitchell Mann": _p("米切尔·曼恩", ("曼恩",), SOURCE_MANUAL),
    "Liam Graham": _p("利亚姆·格雷厄姆", ("格雷厄姆",), SOURCE_MANUAL),
    "Ashley Carty": _p("阿什利·卡蒂", ("卡蒂",), SOURCE_MANUAL),
    "Jamie Clarke": _p("杰米·克拉克", ("克拉克",), SOURCE_MANUAL),
    "Julien Leclercq": _p("朱利安·勒克莱尔", ("勒克莱尔",), SOURCE_MANUAL),
    "Jordan Brown": _p("乔丹·布朗", ("布朗",), SOURCE_MANUAL),
}


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------
EVENT_ENTRIES: dict[str, NameEntry] = {
    "World Championship": _e(
        "世界锦标赛", ("世锦赛", "世界斯诺克锦标赛"), SOURCE_WIKIPEDIA
    ),
    "UK Championship": _e(
        "英锦赛", ("英国锦标赛", "英国斯诺克锦标赛"), SOURCE_WIKIPEDIA
    ),
    "Masters": _e("大师赛", ("斯诺克大师赛", "温布利大师赛"), SOURCE_WIKIPEDIA),
    "Champion of Champions": _e("冠中冠", ("冠中冠邀请赛",), SOURCE_WIKIPEDIA),
    "Shanghai Masters": _e("上海大师赛", (), SOURCE_OFFICIAL),
    "Wuhan Open": _e("武汉公开赛", (), SOURCE_OFFICIAL),
    "International Championship": _e("国锦赛", ("国际锦标赛",), SOURCE_WIKIPEDIA),
    "China Open": _e("中国公开赛", (), SOURCE_OFFICIAL),
    "Xi'an Grand Prix": _e(
        "西安大奖赛", ("西安斯诺克大奖赛",), SOURCE_OFFICIAL
    ),
    "Shoot Out": _e(
        "单局限时赛", ("限时赛", "斯诺克单局限时赛"), SOURCE_WIKIPEDIA
    ),
    "Championship League": _e("冠军联赛", ("斯诺克冠军联赛",), SOURCE_WIKIPEDIA),
    "Tour Championship": _e("巡回锦标赛", (), SOURCE_WIKIPEDIA),
    "Players Championship": _e("球员锦标赛", (), SOURCE_WIKIPEDIA),
    "World Grand Prix": _e("世界大奖赛", (), SOURCE_WIKIPEDIA),
    "German Masters": _e("德国大师赛", (), SOURCE_WIKIPEDIA),
    "European Masters": _e("欧洲大师赛", (), SOURCE_WIKIPEDIA),
    "British Open": _e("英国公开赛", (), SOURCE_WIKIPEDIA),
    "English Open": _e("英格兰公开赛", (), SOURCE_WIKIPEDIA),
    "Scottish Open": _e("苏格兰公开赛", (), SOURCE_WIKIPEDIA),
    "Welsh Open": _e("威尔士公开赛", (), SOURCE_WIKIPEDIA),
    "Northern Ireland Open": _e("北爱尔兰公开赛", (), SOURCE_WIKIPEDIA),
    "Saudi Arabia Masters": _e(
        "沙特大师赛", ("沙特阿拉伯大师赛",), SOURCE_WIKIPEDIA
    ),
    "Shenzhen Open": _e("深圳公开赛", (), SOURCE_OFFICIAL),
    "British Seniors Open": _e("英国元老公开赛", ("英国常青公开赛",), SOURCE_MANUAL),
    "World Seniors Championship": _e("世界元老锦标赛", (), SOURCE_MANUAL),
    "Australian Women's Open": _e("澳大利亚女子公开赛", ("澳洲女子公开赛",), SOURCE_MANUAL),
    "UK Women's Championship": _e("英国女子锦标赛", ("女子英锦赛",), SOURCE_MANUAL),
    "Irish Women's Open": _e("爱尔兰女子公开赛", (), SOURCE_MANUAL),
    "Women's Snooker Open": _e("女子斯诺克公开赛", ("女子公开赛",), SOURCE_MANUAL),
}


# ---------------------------------------------------------------------------
# Lookup normalisation
# ---------------------------------------------------------------------------
_APOSTROPHES = str.maketrans(
    {
        "\u2019": "'",
        "\u2018": "'",
        "\u02bc": "'",
        "\u00b4": "'",
        "`": "'",
    }
)
_SPACE_RE = re.compile(r"\s+")
_QUALIFIERS_RE = re.compile(r"^(?P<base>.+?)\s+Qualifiers$", re.IGNORECASE)
_STAGE_GROUP_RE = re.compile(
    r"^(?P<base>Championship League)\s+Stage\s+(?P<stage>One|Two|Three)\s+"
    r"Group\s+(?P<group>[A-Za-z0-9]+)$",
    re.IGNORECASE,
)
_GROUP_RE = re.compile(
    r"^(?P<base>.+?)(?:\s*-\s*|\s+)Group\s+(?P<group>[A-Za-z0-9]+)$",
    re.IGNORECASE,
)
_STAGE_ZH = {"one": "一", "two": "二", "three": "三"}


def _normalise(value: str | None) -> str:
    """Case/width/apostrophe/whitespace-insensitive lookup key.

    This is deliberately *not* the same as :func:`almanac.labels.search_key`:
    lookup needs to keep apostrophes so ``o'sullivan`` stays one token, while
    search needs to split punctuation.  Both fold NFKC and case.
    """
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = text.translate(_APOSTROPHES).casefold()
    text = text.replace(".", " ")
    text = _SPACE_RE.sub(" ", text).strip()
    return text


def _candidate_keys(value: str | None) -> Iterable[str]:
    """Yield lookup keys, including ``Last, First`` and middle-initial forms."""
    raw = str(value or "").strip()
    if not raw:
        return
    yield _normalise(raw)
    if "," in raw:
        last, first = (part.strip() for part in raw.split(",", 1))
        # Upstream mixes Western "Last, First" and Chinese-family-first order,
        # so both readings are checked.
        yield _normalise(f"{first} {last}")
        yield _normalise(f"{last} {first}")
    tokens = _normalise(raw).split()
    if len(tokens) >= 3:
        # "Mark J Williams" -> "mark williams"; never drop the first/last token.
        shortened = [tokens[0], *[t for t in tokens[1:-1] if len(t) > 1], tokens[-1]]
        if len(shortened) < len(tokens):
            yield " ".join(shortened)


def _build_index(entries: dict[str, NameEntry]) -> dict[str, NameEntry]:
    index: dict[str, NameEntry] = {}
    for canonical, entry in entries.items():
        for alias in (canonical, *entry.english_aliases):
            key = _normalise(alias)
            if key:
                index.setdefault(key, entry)
    return index


_PLAYER_INDEX = _build_index(PLAYER_ENTRIES)
_EVENT_INDEX = _build_index(EVENT_ENTRIES)


def player_entry(name: str | None) -> NameEntry | None:
    """Return the curated entry for an upstream English player name."""
    for key in _candidate_keys(name):
        entry = _PLAYER_INDEX.get(key)
        if entry is not None:
            return entry
    return None


def event_entry(name: str | None) -> NameEntry | None:
    """Return the curated entry for an event name.

    Exact names win.  Qualifier and group variants inherit the base event's
    Chinese name plus a deterministic suffix; unknown events return ``None``.
    """
    raw = str(name or "").strip()
    if not raw:
        return None
    for key in _candidate_keys(raw):
        entry = _EVENT_INDEX.get(key)
        if entry is not None:
            return entry

    match = _STAGE_GROUP_RE.match(raw)
    if match:
        base = _EVENT_INDEX.get(_normalise(match.group("base")))
        if base is not None:
            stage = _STAGE_ZH[match.group("stage").casefold()]
            group = match.group("group")
            name_zh = f"{base.name_zh} 第{stage}阶段 第{group}组"
            aliases = (
                f"{base.name_zh}第{group}组",
                f"{base.name_zh} {group}组",
                *base.aliases,
            )
            return _e(name_zh, aliases, f"{base.source}（派生）")

    match = _QUALIFIERS_RE.match(raw)
    if match:
        base = _EVENT_INDEX.get(_normalise(match.group("base")))
        if base is not None:
            name_zh = f"{base.name_zh}资格赛"
            aliases = (f"{base.name_zh} 资格赛", *base.aliases)
            return _e(name_zh, aliases, f"{base.source}（派生）")

    match = _GROUP_RE.match(raw)
    if match:
        base = _EVENT_INDEX.get(_normalise(match.group("base")))
        if base is not None:
            group = match.group("group")
            name_zh = f"{base.name_zh} {group}组"
            aliases = (f"{base.name_zh}{group}组", *base.aliases)
            return _e(name_zh, aliases, f"{base.source}（派生）")
    return None


def player_name_zh(name: str | None) -> str:
    entry = player_entry(name)
    return entry.name_zh if entry else ""


def event_name_zh(name: str | None) -> str:
    entry = event_entry(name)
    return entry.name_zh if entry else ""


def coverage() -> dict[str, int]:
    """Small transparent count for docs/health checks."""
    return {"players": len(PLAYER_ENTRIES), "events": len(EVENT_ENTRIES)}


__all__ = [
    "EVENT_ENTRIES",
    "NameEntry",
    "PLAYER_ENTRIES",
    "SOURCE_MANUAL",
    "SOURCE_OFFICIAL",
    "SOURCE_WIKIPEDIA",
    "coverage",
    "event_entry",
    "event_name_zh",
    "player_entry",
    "player_name_zh",
]
