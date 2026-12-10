# 兼容层复跑报告：walkover parser 修复后仍只剩 TBD 缺口

> 状态：**非 TBD missing = 0，extra = 0；只剩 18 个 TBD 占位。**
>
> 审计日期：2026-12-04（Asia/Shanghai）
> 范围：只读旧 API / 旧 ICS；未部署、未改服务器、未改 `build.py`、未改 ICS 生成器、未改 fixture。
> 本轮只更新本报告；`almanac/compat.py` 与 `tests/test_compat.py` 沿用已提交版本。

## 0. 可复现性（pin 到 walkover parser 修复后的 fixture）

| 项 | 值 |
|---|---|
| 提交 | `89991f4`（fix walkover names/flags；fixture 246/1,673） |
| 文件 | `fixtures/production_snapshot.json` |
| SHA-256 | `fab066ed3f4ff377e4b4e697fed2c2b787db46a2b928fd1d65863bea98c79446` |
| 规模 | 246 players / 128 ranked / 83 events / **1,673 matches** |
| `generated_at` | `2026-12-03T19:09:28Z` |
| 旧 feed | **128 请求，128 成功**（player 18 现在返回空 ICS，0 VEVENT） |
| 旧 feed 抓取 | 其余 127 个于 2026-12-04 01:00–01:03 +08 串行抓取；player 18 于本轮补抓（空 ICS） |

```bash
.venv/bin/python -m almanac.compat \
  --snapshot fixtures/production_snapshot.json \
  --players all \
  --ics-dir /tmp/legacy-ics \
  --timeout 15 --retries 2 \
  --out /tmp/compat-walkover.json
```

报告数字只对这个 blob 可复现；fixture 再变时先核对 SHA-256。

walkover parser 修复（`89991f4`）只改变 VEVENT 内容，不改变 UID 集合；与 `2ca4abf` 相比，本报告的 UID 数字完全一致：`3,114 / 3,096 / 18 / 0`（old/new/missing/extra），128/128 feed、110 clean、18 个 TBD gap。

## 1. 结论先行

- **old VEVENT：3,114；新派生：3,096；交集：3,096；覆盖率 99.4%。**
- **missing：18；extra：0。**
- **18 个 missing 全部是 TBD**：
  - 16 个 German Masters（event 2763，快照完全没有该 event）；
  - 2 个 UK Championship（event 2561）Quarterfinals 的 TBD 行。
- **非 TBD missing = 0**：没有真实比赛/已落位比赛在新快照里丢失。
- **alias_map 为空**；上一版的 alias collapse/remap/substitution 已全部消失。
- 128/128 个旧 feed 可用；player 18 是空 ICS（0 VEVENT，0 missing/0 extra）。
- 110/128 个 feed UID 集合完全一致；18 个 feed 各缺 **1 个 TBD 占位**。

## 2. 三轮对比

| 指标 | 0.3.4 / 3746016 | 0.4.0 / 6f94420 | 0.5.0 / 2ca4abf |
|---|---:|---:|---:|
| players / ranked / matches | 218 / 128 / 1,636 | 225 / 128 / 1,630 | **246 / 128 / 1,673** |
| 旧 feed 成功 | 127 / 128 | 127 / 128 | **128 / 128** |
| 旧 VEVENT 出现次数 | 3,114 | 3,114 | 3,114 |
| 新快照派生 | 3,105 | 3,053 | 3,096 |
| 交集 | 3,011 | 3,053 | **3,096** |
| 旧 UID 覆盖率 | 96.7% | 98.0% | **99.4%** |
| missing | 103 | 61 | **18** |
| extra | 94 | 0 | **0** |
| 完全一致 feed | 64 / 127 | 84 / 127 | **110 / 128** |
| 有缺口 feed | 63 / 127 | 43 / 127 | **18 / 128** |
| alias_map | 11 项 | 空 | 空 |

演进说明：

- 0.3.4：96.7%，missing 103 / extra 94；alias 11 项。
- 0.4.0：98.0%，missing 61 / extra 0；alias 清零，剩 name-fallback + fixture 漂移。
- 0.5.0：**99.4%，missing 18 / extra 0；只剩 TBD**；128/128 feed 可用。

## 3. 每个球员的 missing / extra

状态：`clean` = UID 集合一致；`G` = 有 missing（本轮全部是 TBD）；`U` = 不可用（本轮无）。

| ID | 球员 | old | new | ∩ | missing | extra | 状态 |
|---:|---|---:|---:|---:|---:|---:|---|
| 1 | Mark Williams | 31 | 31 | 31 | 0 | 0 | clean |
| 2 | Stephen Maguire | 25 | 25 | 25 | 0 | 0 | clean |
| 4 | Marco Fu | 27 | 27 | 27 | 0 | 0 | clean |
| 5 | Ronnie O'Sullivan | 18 | 17 | 17 | 1 | 0 | G |
| 8 | Tom Ford | 19 | 19 | 19 | 0 | 0 | clean |
| 9 | Matthew Stevens | 18 | 18 | 18 | 0 | 0 | clean |
| 10 | Jamie Jones | 21 | 21 | 21 | 0 | 0 | clean |
| 12 | Judd Trump | 31 | 31 | 31 | 0 | 0 | clean |
| 16 | Barry Hawkins | 21 | 21 | 21 | 0 | 0 | clean |
| 17 | Mark Selby | 34 | 34 | 34 | 0 | 0 | clean |
| 18 | Igor Figueiredo | 0 | 0 | 0 | 0 | 0 | clean |
| 19 | Ben Woollaston | 18 | 18 | 18 | 0 | 0 | clean |
| 20 | Jimmy White | 21 | 20 | 20 | 1 | 0 | G |
| 21 | Alfie Burden | 23 | 23 | 23 | 0 | 0 | clean |
| 22 | Anthony McGill | 26 | 25 | 25 | 1 | 0 | G |
| 24 | Xiao Guodong | 19 | 19 | 19 | 0 | 0 | clean |
| 25 | Andrew Higginson | 20 | 20 | 20 | 0 | 0 | clean |
| 30 | Stuart Bingham | 24 | 23 | 23 | 1 | 0 | G |
| 32 | Daniel Wells | 30 | 29 | 29 | 1 | 0 | G |
| 39 | Kyren Wilson | 42 | 42 | 42 | 0 | 0 | clean |
| 45 | Liam Highfield | 30 | 30 | 30 | 0 | 0 | clean |
| 47 | Matthew Selt | 26 | 26 | 26 | 0 | 0 | clean |
| 49 | Mitchell Mann | 22 | 22 | 22 | 0 | 0 | clean |
| 58 | Jordan Brown | 25 | 25 | 25 | 0 | 0 | clean |
| 62 | Ricky Walden | 27 | 27 | 27 | 0 | 0 | clean |
| 67 | David Grace | 29 | 28 | 28 | 1 | 0 | G |
| 68 | Ryan Day | 21 | 21 | 21 | 0 | 0 | clean |
| 81 | Zhang Anda | 35 | 34 | 34 | 1 | 0 | G |
| 85 | Jack Lisowski | 28 | 27 | 27 | 1 | 0 | G |
| 87 | Ian Burns | 22 | 22 | 22 | 0 | 0 | clean |
| 89 | Zak Surety | 24 | 24 | 24 | 0 | 0 | clean |
| 90 | Jak Jones | 36 | 36 | 36 | 0 | 0 | clean |
| 93 | Jimmy Robertson | 25 | 25 | 25 | 0 | 0 | clean |
| 96 | Robbie Williams | 22 | 22 | 22 | 0 | 0 | clean |
| 97 | Shaun Murphy | 30 | 29 | 29 | 1 | 0 | G |
| 101 | Luca Brecel | 26 | 25 | 25 | 1 | 0 | G |
| 106 | Jamie Clarke | 27 | 27 | 27 | 0 | 0 | clean |
| 109 | Sam Craigie | 27 | 27 | 27 | 0 | 0 | clean |
| 118 | David Gilbert | 35 | 34 | 34 | 1 | 0 | G |
| 120 | Martin O'Donnell | 21 | 21 | 21 | 0 | 0 | clean |
| 125 | Michael Holt | 28 | 28 | 28 | 0 | 0 | clean |
| 128 | Stuart Carrington | 17 | 17 | 17 | 0 | 0 | clean |
| 131 | Craig Steadman | 20 | 20 | 20 | 0 | 0 | clean |
| 146 | Oliver Brown | 20 | 20 | 20 | 0 | 0 | clean |
| 154 | Neil Robertson | 25 | 25 | 25 | 0 | 0 | clean |
| 158 | Ali Carter | 28 | 28 | 28 | 0 | 0 | clean |
| 175 | Reanne Evans | 48 | 48 | 48 | 0 | 0 | clean |
| 202 | Mark Allen | 10 | 10 | 10 | 0 | 0 | clean |
| 208 | Noppon Saengkham | 28 | 28 | 28 | 0 | 0 | clean |
| 216 | Thanawat Tirapongpaiboon | 24 | 24 | 24 | 0 | 0 | clean |
| 217 | Thepchaiya Un-Nooh | 21 | 21 | 21 | 0 | 0 | clean |
| 224 | Ding Junhui | 24 | 23 | 23 | 1 | 0 | G |
| 237 | John Higgins | 22 | 22 | 22 | 0 | 0 | clean |
| 239 | Alexander Ursenbacher | 16 | 16 | 16 | 0 | 0 | clean |
| 546 | Gary Wilson | 22 | 21 | 21 | 1 | 0 | G |
| 550 | Phil O'Kane | 17 | 17 | 17 | 0 | 0 | clean |
| 552 | Sean O'Sullivan | 17 | 17 | 17 | 0 | 0 | clean |
| 592 | Oliver Lines | 21 | 21 | 21 | 0 | 0 | clean |
| 593 | Hammad Miah | 18 | 18 | 18 | 0 | 0 | clean |
| 605 | Steven Hallworth | 24 | 24 | 24 | 0 | 0 | clean |
| 608 | Elliot Slessor | 29 | 28 | 28 | 1 | 0 | G |
| 666 | Hossein Vafaei | 32 | 32 | 32 | 0 | 0 | clean |
| 680 | Mateusz Baranowski | 23 | 23 | 23 | 0 | 0 | clean |
| 724 | Ashley Carty | 24 | 24 | 24 | 0 | 0 | clean |
| 894 | Scott Donaldson | 26 | 26 | 26 | 0 | 0 | clean |
| 898 | Ross Muir | 24 | 24 | 24 | 0 | 0 | clean |
| 905 | Lyu Haotian | 26 | 26 | 26 | 0 | 0 | clean |
| 906 | Zhou Yuelong | 31 | 30 | 30 | 1 | 0 | G |
| 946 | Zhao Xintong | 33 | 33 | 33 | 0 | 0 | clean |
| 998 | David Lilley | 18 | 18 | 18 | 0 | 0 | clean |
| 1038 | Joe O'Connor | 22 | 22 | 22 | 0 | 0 | clean |
| 1044 | Chris Wakelin | 33 | 33 | 33 | 0 | 0 | clean |
| 1045 | Louis Heathcote | 23 | 23 | 23 | 0 | 0 | clean |
| 1108 | Yuan Sijun | 29 | 28 | 28 | 1 | 0 | G |
| 1149 | Huang Jiahao | 22 | 22 | 22 | 0 | 0 | clean |
| 1160 | Yao Pengcheng | 29 | 29 | 29 | 0 | 0 | clean |
| 1231 | Zhao Hanyang | 20 | 20 | 20 | 0 | 0 | clean |
| 1257 | Pang Junxu | 31 | 31 | 31 | 0 | 0 | clean |
| 1261 | Long Zehuang | 22 | 22 | 22 | 0 | 0 | clean |
| 1323 | Ashley Hugill | 22 | 22 | 22 | 0 | 0 | clean |
| 1383 | He Guoqiang | 25 | 25 | 25 | 0 | 0 | clean |
| 1407 | Xu Si | 26 | 26 | 26 | 0 | 0 | clean |
| 1417 | Fan Zhengyi | 34 | 33 | 33 | 1 | 0 | G |
| 1465 | Antoni Kowalski | 22 | 22 | 22 | 0 | 0 | clean |
| 1485 | Onyee Ng | 41 | 41 | 41 | 0 | 0 | clean |
| 1835 | Florian Nüßle | 20 | 20 | 20 | 0 | 0 | clean |
| 1889 | Iulian Boiko | 28 | 28 | 28 | 0 | 0 | clean |
| 1893 | Cheung Ka Wai | 26 | 26 | 26 | 0 | 0 | clean |
| 1923 | Ben Mertens | 24 | 24 | 24 | 0 | 0 | clean |
| 1981 | Chang Bingyu | 39 | 39 | 39 | 0 | 0 | clean |
| 1982 | Si Jiahui | 26 | 25 | 25 | 1 | 0 | G |
| 2046 | Paul Norris | 14 | 14 | 14 | 0 | 0 | clean |
| 2066 | Ishpreet Chadha | 21 | 21 | 21 | 0 | 0 | clean |
| 2103 | Xu Yichen | 19 | 19 | 19 | 0 | 0 | clean |
| 2166 | Jackson Page | 28 | 28 | 28 | 0 | 0 | clean |
| 2317 | Fergal Quinn | 15 | 15 | 15 | 0 | 0 | clean |
| 2320 | Dylan Emery | 33 | 33 | 33 | 0 | 0 | clean |
| 2379 | Luo Zetao | 24 | 24 | 24 | 0 | 0 | clean |
| 2438 | Liam Davies | 36 | 36 | 36 | 0 | 0 | clean |
| 2439 | Liam Graham | 18 | 18 | 18 | 0 | 0 | clean |
| 2469 | Wu Yize | 27 | 27 | 27 | 0 | 0 | clean |
| 2470 | Aaron Hill | 29 | 29 | 29 | 0 | 0 | clean |
| 2498 | Lei Peifan | 24 | 24 | 24 | 0 | 0 | clean |
| 2533 | Panchaya Channoi | 25 | 25 | 25 | 0 | 0 | clean |
| 2607 | Gao Yang | 27 | 27 | 27 | 0 | 0 | clean |
| 2611 | Liu Hongyu | 29 | 29 | 29 | 0 | 0 | clean |
| 2616 | Bai Yulu | 34 | 34 | 34 | 0 | 0 | clean |
| 2628 | Deng Haohui | 19 | 19 | 19 | 0 | 0 | clean |
| 2634 | Gong Chenzhi | 25 | 25 | 25 | 0 | 0 | clean |
| 2640 | Jiang Jun | 25 | 25 | 25 | 0 | 0 | clean |
| 2746 | Connor Benzey | 13 | 13 | 13 | 0 | 0 | clean |
| 2754 | Julien Leclercq | 25 | 25 | 25 | 0 | 0 | clean |
| 2758 | Stan Moody | 27 | 27 | 27 | 0 | 0 | clean |
| 2767 | Anton Kazakov | 18 | 18 | 18 | 0 | 0 | clean |
| 2778 | Liam Pullen | 21 | 21 | 21 | 0 | 0 | clean |
| 2797 | Oliver Sykes | 23 | 23 | 23 | 0 | 0 | clean |
| 2887 | Chatchapong Nasa | 23 | 23 | 23 | 0 | 0 | clean |
| 2888 | Leone Crowley | 20 | 20 | 20 | 0 | 0 | clean |
| 3071 | Mahmoud El Hareedy | 16 | 16 | 16 | 0 | 0 | clean |
| 3151 | Liu Wenwei | 18 | 18 | 18 | 0 | 0 | clean |
| 3192 | Michał Szubarczyk | 17 | 17 | 17 | 0 | 0 | clean |
| 3461 | Wang Xinbo | 31 | 31 | 31 | 0 | 0 | clean |
| 3528 | Michael Larkov | 17 | 17 | 17 | 0 | 0 | clean |
| 3534 | Artemijs Zizins | 28 | 28 | 28 | 0 | 0 | clean |
| 3832 | Sahil Nayyar | 17 | 17 | 17 | 0 | 0 | clean |
| 4148 | Lan Yuhao | 18 | 18 | 18 | 0 | 0 | clean |
| 4199 | Liu Yang | 16 | 16 | 16 | 0 | 0 | clean |
| 4223 | Mina Awad | 8 | 8 | 8 | 0 | 0 | clean |

## 4. 剩余 18 个 missing：全部 TBD

| missing 类型 | 次数 | 去重 | 含义 |
|---|---:|---:|---|
| `event_missing` | 16 | 16 | event 2763 German Masters 不在快照；16 场全是 TBD 占位 |
| `tbd_placeholder` | 2 | 2 | event 2561 UK Championship QF 的 TBD 占位 |
| **合计** | **18** | **18** | **全部 18 个都是 TBD；非 TBD missing = 0** |

| extra 类型 | 次数 | 去重 |
|---|---:|---:|
| — | **0** | **0** |

### 4.1 明细

| 球员 | 旧 UID | event | round | 日期 | 旧 SUMMARY |
|---|---|---:|---|---|---|
| 5 Ronnie O'Sullivan | `snooker-e2561-r13-p5-p376@snooker-calendar` | 2561 | Quarterfinals | 2026-12-04 | TBD   vs Ronnie O'Sullivan \| 0 - 0 \| UK Championship \| Quarterfinals |
| 20 Jimmy White | `snooker-e2763-r8-p20-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-26 | Jimmy White vs TBD   \| 0 - 0 \| German Masters \| Round 2 |
| 22 Anthony McGill | `snooker-e2763-r8-p22-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | Anthony McGill vs TBD   \| 0 - 0 \| German Masters \| Round 2 |
| 30 Stuart Bingham | `snooker-e2763-r8-p30-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | TBD   vs Stuart Bingham \| 0 - 0 \| German Masters \| Round 2 |
| 32 Daniel Wells | `snooker-e2763-r8-p32-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-26 | TBD   vs Daniel Wells \| 0 - 0 \| German Masters \| Round 2 |
| 67 David Grace | `snooker-e2763-r8-p67-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | TBD   vs David Grace \| 0 - 0 \| German Masters \| Round 2 |
| 81 Zhang Anda | `snooker-e2763-r8-p81-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | TBD   vs Zhang, Anda \| 0 - 0 \| German Masters \| Round 2 |
| 85 Jack Lisowski | `snooker-e2763-r8-p85-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-26 | Jack Lisowski vs TBD   \| 0 - 0 \| German Masters \| Round 2 |
| 97 Shaun Murphy | `snooker-e2561-r13-p97-p376@snooker-calendar` | 2561 | Quarterfinals | 2026-12-04 | Shaun Murphy vs TBD   \| 0 - 0 \| UK Championship \| Quarterfinals |
| 101 Luca Brecel | `snooker-e2763-r8-p101-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | TBD   vs Luca Brecel \| 0 - 0 \| German Masters \| Round 2 |
| 118 David Gilbert | `snooker-e2763-r8-p118-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | TBD   vs David Gilbert \| 0 - 0 \| German Masters \| Round 2 |
| 224 Ding Junhui | `snooker-e2763-r8-p224-p376@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | Ding, Junhui vs TBD   \| 0 - 0 \| German Masters \| Round 2 |
| 546 Gary Wilson | `snooker-e2763-r8-p376-p546@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | Gary Wilson vs TBD   \| 0 - 0 \| German Masters \| Round 2 |
| 608 Elliot Slessor | `snooker-e2763-r8-p376-p608@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | TBD   vs Elliot Slessor \| 0 - 0 \| German Masters \| Round 2 |
| 906 Zhou Yuelong | `snooker-e2763-r8-p376-p906@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | Zhou, Yuelong vs TBD   \| 0 - 0 \| German Masters \| Round 2 |
| 1108 Yuan Sijun | `snooker-e2763-r8-p376-p1108@snooker-calendar` | 2763 | Round 2 | 2027-01-26 | TBD   vs Yuan, Sijun \| 0 - 0 \| German Masters \| Round 2 |
| 1417 Fan Zhengyi | `snooker-e2763-r8-p376-p1417@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | Fan, Zhengyi vs TBD   \| 0 - 0 \| German Masters \| Round 2 |
| 1982 Si Jiahui | `snooker-e2763-r8-p376-p1982@snooker-calendar` | 2763 | Round 2 | 2027-01-27 | Si, Jiahui vs TBD   \| 0 - 0 \| German Masters \| Round 2 |

### 4.2 为什么重要

这 18 个不是“数据没抓到”，而是 **TBD 行被快照丢弃**：

- event 2763（German Masters）在旧 feed 里只有 `TBD vs 球员` / `球员 vs TBD` 的 Round 2 占位，没有可导入的真实比赛，所以整个 event 不在快照里；
- event 2561（UK Championship）存在，但 Quarterfinals 的 TBD 行没有进入快照。

旧订阅者客户端里，这 18 个事件会表现为**删除**。兼容发布必须做显式决策：

1. **合成旧 UID 的 TBD 占位**（推荐）：保留 `e{event}-r{round}-p{player}-p376`，SUMMARY/DESCRIPTION 按旧格式输出；客户端无删除感；
2. **接受删除**：把 18 个 UID 放进 allowlist，并通知用户；
3. **等 TBD 落位后再切换该部分**：只对非 TBD 事件先切，TBD 事件继续由旧文件提供。

无论选哪种，都需要在 Phase 2 shadow 中把这 18 个单独标记，不能混在“已覆盖”里。

### 4.3 非 TBD 缺口

**0 个。** 上一版报告的 43 个非 TBD 缺口（34 个 name-fallback 自配对 + 9 个 fixture 重建漂移）均已消失：

- `alias_collapse=0`；
- `snapshot_id_remap=0`；
- `snapshot_missing=0`；
- `snapshot_other_match=0`；
- `extra=0`。

## 5. Top128 覆盖结论

本轮 18 个 missing 全部是 TBD；**没有一场是“双方都非 Top128”**，也没有“Top128 球员的真实比赛缺失”。

旧 feed 都属于 128 个 rankings 球员，所以旧 feed 内每场至少一端是 Top128；0.5.0/0.6.x 已能把非 Top128 对手 materialize 出来。Top128 覆盖的真实限制只剩前瞻性的新比赛（双方都非 Top128），不影响现有订阅兼容。

## 6. 能否进入 Phase 2

### 6.1 门槛判断

| 门槛 | 状态 |
|---|---|
| `extra = 0` | ✅ 已达成 |
| 非 TBD `missing = 0` | ✅ 已达成 |
| `missing = 0`（字面） | ⚠️ 18 个 TBD；取决于 TBD 策略 |
| alias map 为空 | ✅ 已达成 |
| 128/128 feed 可用 | ✅ 已达成 |
| 内容/SEQUENCE 对比 | ❌ 尚未做 |
| 3 客户端 shadow | ❌ 尚未做 |

**结论：数据/UID 层已经可以进入 Phase 2 的 shadow 工程；但不能直接灰度。** 把 18 个 TBD 按 4.2 的方案处理（合成/allowlist/延后）后，UID 集合可以达到 100% 兼容（或 100% 显式 allowlist）。在此之前不要声称“missing=0”。

### 6.2 Phase 2 前还差什么

1. **TBD 策略落地**：合成旧 UID 占位，或 allowlist；不能静默删除。
2. **内容对比**：3,096 个交集 UID 的 SUMMARY/DESCRIPTION/DTSTART/DTEND/STATUS 与旧 feed 对比；UID 相同不代表内容相同。
3. **SEQUENCE 基线**：从旧 `ics_event_state` 或旧 ICS 的 UID→SEQUENCE 建立基线；新状态从 `max(old+1, now_timestamp)` 起步，只增不减。
4. **兼容 ICS 生成器**：旧 UID、旧 URL、旧 `REFRESH-INTERVAL` 形态；先写 staging 路径。
5. **3 客户端验证**：Apple/Google/Outlook 导入至少 3 个球员（含 TBD 球员 5/97、非 TBD 正常球员 1/946），检查无重复/无删除风暴、日期/比分/TBD/SEQUENCE 一致。
6. **连续 3 天 shadow diff = 0 或只有可解释新增**，再谈 nginx 单球员灰度。

### 6.3 下一步顺序

| 顺序 | 动作 | 验收 |
|---:|---|---|
| 1 | 决定 18 个 TBD 的处理方式 | 合成/allowlist/延后三选一，写入兼容生成器 |
| 2 | 实现兼容 ICS 生成器（旧 UID/旧 URL/staging） | 只写 staging；不碰线上 |
| 3 | 内容 + SEQUENCE diff | UID 交集内字段一致；SEQUENCE 单调 |
| 4 | 3 客户端 shadow | 无删除/重复；TBD 行为一致 |
| 5 | 3 天连续 shadow | diff=0 或只有可解释新增 |
| 6 | nginx 单球员灰度 | 一行回滚；旧服务保留 |

## 7. 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| TBD 被静默删除 | 18 个旧事件消失 | 合成占位/allowlist/延后切换 |
| 只看 99.4% 覆盖率 | 18 个 TBD 被忽略 | 以 UID 集合 + TBD allowlist 为门槛 |
| 内容差异未审 | UID 相同但摘要/时间/状态变化 | Phase 2 前补 content fingerprint |
| SEQUENCE 未建 | 客户端不刷新/重复提示 | 迁移旧 state；max(old+1, now) |
| player 18 空 ICS | 空日历客户端行为未知 | 单独验证空 feed；0 事件不应报错 |
| fixture 再变 | 报告数字过期 | pin SHA-256；每次重建后复跑 |
| 旧 feed 自身漂移 | 同 event/round 版本不一致 | shadow diff + 全量并集 |
| 同轮同对两次 | 旧 UID 不含 match number | 生成器加重复 UID 检测 |

## 8. 本轮没有做什么

- 没有改 `almanac/compat.py` / 测试；
- 没有改 `build.py`、`ics.py`、fixture；
- 没有调用 snooker.org；没有写服务器/旧 API；没有部署；
- 没有实现兼容 ICS 生成器 / TBD 合成 / SEQUENCE；
- 没有做内容 diff 和客户端验证。

## 附录：审计命令与实现

`almanac/compat.py` 的 `legacy_uid()` 严格复刻旧 UID：球员对排序、`n{Number}` / `m{MatchID}` fallback、`r0`、>190 字符的 `h{sha256[:32]}`。`audit_player_feed()` 解析旧 VEVENT 与快照，输出 `old/new/intersection/missing/extra` 及明细；`build_report()` 聚合并用跨 feed 证据解释 alias。

测试：`pytest tests/test_compat.py` 15 passed；全仓 `pytest -q` 118 passed（本轮复跑时）。
