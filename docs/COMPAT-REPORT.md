# 兼容层复跑报告：0.4.0 importer 修复后的旧 UID 覆盖

> 状态：**extra 已清零；missing 尚未清零（61，其中 43 非 TBD）。可以继续修，但还不能通过 Phase 2 的 shadow-diff 门槛，更不能灰度。**
>
> 审计日期：2026-12-04（Asia/Shanghai）
> 范围：只读旧 API / 旧 ICS；未部署、未改服务器、未改 `build.py`、未改 ICS 生成器、未改 fixture。
> 本轮只更新本报告；`almanac/compat.py` 与 `tests/test_compat.py` 沿用已提交版本。

## 0. 可复现性（pin 到 0.4.0 fixture）

| 项 | 值 |
|---|---|
| 提交 | `6f94420`（0.4.0，legacy UID player order fix） |
| 文件 | `fixtures/production_snapshot.json` |
| SHA-256 | `9adf0b7c920c1e48a0e344eee577be835595d235919a926b09c8f4c6971017b0` |
| 规模 | 225 players / 128 ranked / 83 events / **1,630 matches** |
| `generated_at` | `2026-12-03T17:30:08Z` |
| 旧 feed | 128 请求，127 成功，player 18 不可用（504 / Timeout） |
| 旧 feed 抓取 | 2026-12-04 01:00–01:03 +08，串行、低并发 |

报告数字只对这个 blob 可复现。fixture 后续再变时，先核对 SHA-256，再按 §0 的命令重跑。

```bash
.venv/bin/python -m almanac.compat \
  --snapshot fixtures/production_snapshot.json \
  --players all \
  --ics-dir /tmp/legacy-ics \
  --timeout 8 --retries 1 \
  --out /tmp/compat-new.json
```

## 1. 与上一版报告（3746016）的对比

| 指标 | 旧 blob（3746016） | 新 blob（6f94420） | 变化 |
|---|---:|---:|---:|
| players / ranked / matches | 218 / 128 / 1,636 | 225 / 128 / 1,630 | +7 / 0 / -6 |
| 旧 VEVENT 出现次数 | 3,114 | 3,114 | 0 |
| 新快照派生 | 3,105 | 3,053 | -52 |
| 交集 | 3,011 | 3,053 | +42 |
| 旧 UID 覆盖率 | 96.7% | **98.0%** | +1.3pp |
| missing | 103 | **61** | -42 |
| extra | 94 | **0** | -94 |
| 完全一致 feed | 64 / 127 | **84 / 127** | +20 |
| 有缺口 feed | 63 / 127 | **43 / 127** | -20 |

**结论先行：**

- 0.4.0 修复了最危险的 **UID 球员对排序 / 姓名错配**；上一版的 `alias_collapse=12`、`snapshot_id_remap=51`、`alias_substitution=94` 全部消失，`alias_map` 为空。
- **extra 从 94 降到 0**：新快照派生出的 3,053 个 UID **全部**存在于旧 feed。也就是说，按当前快照发布不会凭空新增 UID，不会出现“新增幽灵事件”。
- **missing 从 103 降到 61**：旧 feed 有 61 个 VEVENT 在新快照里没有。这个方向仍然危险——切换时它们是“删除事件”。
- 84 个旧 feed 已完全一致，另有 1 个 unavailable；仍有 **43 个 feed 存在 missing**（没有 extra-only 的 feed）。
- 96.7% → **98.0%**，仍然不能说“总体只差 2%”；单个 feed 仍可能整场消失。

### 1.1 每个球员的 missing / extra

状态：`clean` = UID 集合一致；`G` = 有 missing 或 extra；`U` = feed 不可用。

| ID | 球员 | old | new | ∩ | missing | extra | 状态 |
|---:|---|---:|---:|---:|---:|---:|---|
| 1 | Mark Williams | 31 | 31 | 31 | 0 | 0 | clean |
| 2 | Stephen Maguire | 25 | 25 | 25 | 0 | 0 | clean |
| 4 | Marco Fu | 27 | 26 | 26 | 1 | 0 | G |
| 5 | Ronnie O'Sullivan | 18 | 16 | 16 | 2 | 0 | G |
| 8 | Tom Ford | 19 | 19 | 19 | 0 | 0 | clean |
| 9 | Matthew Stevens | 18 | 18 | 18 | 0 | 0 | clean |
| 10 | Jamie Jones | 21 | 21 | 21 | 0 | 0 | clean |
| 12 | Judd Trump | 31 | 31 | 31 | 0 | 0 | clean |
| 16 | Barry Hawkins | 21 | 21 | 21 | 0 | 0 | clean |
| 17 | Mark Selby | 34 | 34 | 34 | 0 | 0 | clean |
| 18 | Igor Figueiredo | — | — | — | — | — | U (504) |
| 19 | Ben Woollaston | 18 | 18 | 18 | 0 | 0 | clean |
| 20 | Jimmy White | 21 | 20 | 20 | 1 | 0 | G |
| 21 | Alfie Burden | 23 | 23 | 23 | 0 | 0 | clean |
| 22 | Anthony McGill | 26 | 24 | 24 | 2 | 0 | G |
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
| 85 | Jack Lisowski | 28 | 26 | 26 | 2 | 0 | G |
| 87 | Ian Burns | 22 | 21 | 21 | 1 | 0 | G |
| 89 | Zak Surety | 24 | 24 | 24 | 0 | 0 | clean |
| 90 | Jak Jones | 36 | 35 | 35 | 1 | 0 | G |
| 93 | Jimmy Robertson | 25 | 25 | 25 | 0 | 0 | clean |
| 96 | Robbie Williams | 22 | 22 | 22 | 0 | 0 | clean |
| 97 | Shaun Murphy | 30 | 29 | 29 | 1 | 0 | G |
| 101 | Luca Brecel | 26 | 25 | 25 | 1 | 0 | G |
| 106 | Jamie Clarke | 27 | 27 | 27 | 0 | 0 | clean |
| 109 | Sam Craigie | 27 | 26 | 26 | 1 | 0 | G |
| 118 | David Gilbert | 35 | 34 | 34 | 1 | 0 | G |
| 120 | Martin O'Donnell | 21 | 21 | 21 | 0 | 0 | clean |
| 125 | Michael Holt | 28 | 28 | 28 | 0 | 0 | clean |
| 128 | Stuart Carrington | 17 | 17 | 17 | 0 | 0 | clean |
| 131 | Craig Steadman | 20 | 20 | 20 | 0 | 0 | clean |
| 146 | Oliver Brown | 20 | 20 | 20 | 0 | 0 | clean |
| 154 | Neil Robertson | 25 | 25 | 25 | 0 | 0 | clean |
| 158 | Ali Carter | 28 | 28 | 28 | 0 | 0 | clean |
| 175 | Reanne Evans | 48 | 45 | 45 | 3 | 0 | G |
| 202 | Mark Allen | 10 | 9 | 9 | 1 | 0 | G |
| 208 | Noppon Saengkham | 28 | 28 | 28 | 0 | 0 | clean |
| 216 | Thanawat Tirapongpaiboon | 24 | 24 | 24 | 0 | 0 | clean |
| 217 | Thepchaiya Un-Nooh | 21 | 21 | 21 | 0 | 0 | clean |
| 224 | Ding Junhui | 24 | 23 | 23 | 1 | 0 | G |
| 237 | John Higgins | 22 | 22 | 22 | 0 | 0 | clean |
| 239 | Alexander Ursenbacher | 16 | 16 | 16 | 0 | 0 | clean |
| 546 | Gary Wilson | 22 | 20 | 20 | 2 | 0 | G |
| 550 | Phil O'Kane | 17 | 17 | 17 | 0 | 0 | clean |
| 552 | Sean O'Sullivan | 17 | 17 | 17 | 0 | 0 | clean |
| 592 | Oliver Lines | 21 | 21 | 21 | 0 | 0 | clean |
| 593 | Hammad Miah | 18 | 18 | 18 | 0 | 0 | clean |
| 605 | Steven Hallworth | 24 | 22 | 22 | 2 | 0 | G |
| 608 | Elliot Slessor | 29 | 27 | 27 | 2 | 0 | G |
| 666 | Hossein Vafaei | 32 | 32 | 32 | 0 | 0 | clean |
| 680 | Mateusz Baranowski | 23 | 23 | 23 | 0 | 0 | clean |
| 724 | Ashley Carty | 24 | 24 | 24 | 0 | 0 | clean |
| 894 | Scott Donaldson | 26 | 26 | 26 | 0 | 0 | clean |
| 898 | Ross Muir | 24 | 24 | 24 | 0 | 0 | clean |
| 905 | Lyu Haotian | 26 | 26 | 26 | 0 | 0 | clean |
| 906 | Zhou Yuelong | 31 | 29 | 29 | 2 | 0 | G |
| 946 | Zhao Xintong | 33 | 32 | 32 | 1 | 0 | G |
| 998 | David Lilley | 18 | 18 | 18 | 0 | 0 | clean |
| 1038 | Joe O'Connor | 22 | 22 | 22 | 0 | 0 | clean |
| 1044 | Chris Wakelin | 33 | 33 | 33 | 0 | 0 | clean |
| 1045 | Louis Heathcote | 23 | 23 | 23 | 0 | 0 | clean |
| 1108 | Yuan Sijun | 29 | 28 | 28 | 1 | 0 | G |
| 1149 | Huang Jiahao | 22 | 22 | 22 | 0 | 0 | clean |
| 1160 | Yao Pengcheng | 29 | 29 | 29 | 0 | 0 | clean |
| 1231 | Zhao Hanyang | 20 | 20 | 20 | 0 | 0 | clean |
| 1257 | Pang Junxu | 31 | 31 | 31 | 0 | 0 | clean |
| 1261 | Long Zehuang | 22 | 21 | 21 | 1 | 0 | G |
| 1323 | Ashley Hugill | 22 | 21 | 21 | 1 | 0 | G |
| 1383 | He Guoqiang | 25 | 24 | 24 | 1 | 0 | G |
| 1407 | Xu Si | 26 | 26 | 26 | 0 | 0 | clean |
| 1417 | Fan Zhengyi | 34 | 32 | 32 | 2 | 0 | G |
| 1465 | Antoni Kowalski | 22 | 22 | 22 | 0 | 0 | clean |
| 1485 | Onyee Ng | 41 | 37 | 37 | 4 | 0 | G |
| 1835 | Florian Nüßle | 20 | 19 | 19 | 1 | 0 | G |
| 1889 | Iulian Boiko | 28 | 27 | 27 | 1 | 0 | G |
| 1893 | Cheung Ka Wai | 26 | 26 | 26 | 0 | 0 | clean |
| 1923 | Ben Mertens | 24 | 23 | 23 | 1 | 0 | G |
| 1981 | Chang Bingyu | 39 | 38 | 38 | 1 | 0 | G |
| 1982 | Si Jiahui | 26 | 25 | 25 | 1 | 0 | G |
| 2046 | Paul Norris | 14 | 14 | 14 | 0 | 0 | clean |
| 2066 | Ishpreet Chadha | 21 | 20 | 20 | 1 | 0 | G |
| 2103 | Xu Yichen | 19 | 19 | 19 | 0 | 0 | clean |
| 2166 | Jackson Page | 28 | 28 | 28 | 0 | 0 | clean |
| 2317 | Fergal Quinn | 15 | 14 | 14 | 1 | 0 | G |
| 2320 | Dylan Emery | 33 | 32 | 32 | 1 | 0 | G |
| 2379 | Luo Zetao | 24 | 23 | 23 | 1 | 0 | G |
| 2438 | Liam Davies | 36 | 36 | 36 | 0 | 0 | clean |
| 2439 | Liam Graham | 18 | 18 | 18 | 0 | 0 | clean |
| 2469 | Wu Yize | 27 | 27 | 27 | 0 | 0 | clean |
| 2470 | Aaron Hill | 29 | 29 | 29 | 0 | 0 | clean |
| 2498 | Lei Peifan | 24 | 24 | 24 | 0 | 0 | clean |
| 2533 | Panchaya Channoi | 25 | 23 | 23 | 2 | 0 | G |
| 2607 | Gao Yang | 27 | 27 | 27 | 0 | 0 | clean |
| 2611 | Liu Hongyu | 29 | 29 | 29 | 0 | 0 | clean |
| 2616 | Bai Yulu | 34 | 30 | 30 | 4 | 0 | G |
| 2628 | Deng Haohui | 19 | 19 | 19 | 0 | 0 | clean |
| 2634 | Gong Chenzhi | 25 | 25 | 25 | 0 | 0 | clean |
| 2640 | Jiang Jun | 25 | 25 | 25 | 0 | 0 | clean |
| 2746 | Connor Benzey | 13 | 13 | 13 | 0 | 0 | clean |
| 2754 | Julien Leclercq | 25 | 25 | 25 | 0 | 0 | clean |
| 2758 | Stan Moody | 27 | 27 | 27 | 0 | 0 | clean |
| 2767 | Anton Kazakov | 18 | 18 | 18 | 0 | 0 | clean |
| 2778 | Liam Pullen | 21 | 19 | 19 | 2 | 0 | G |
| 2797 | Oliver Sykes | 23 | 22 | 22 | 1 | 0 | G |
| 2887 | Chatchapong Nasa | 23 | 23 | 23 | 0 | 0 | clean |
| 2888 | Leone Crowley | 20 | 20 | 20 | 0 | 0 | clean |
| 3071 | Mahmoud El Hareedy | 16 | 16 | 16 | 0 | 0 | clean |
| 3151 | Liu Wenwei | 18 | 17 | 17 | 1 | 0 | G |
| 3192 | Michał Szubarczyk | 17 | 17 | 17 | 0 | 0 | clean |
| 3461 | Wang Xinbo | 31 | 31 | 31 | 0 | 0 | clean |
| 3528 | Michael Larkov | 17 | 17 | 17 | 0 | 0 | clean |
| 3534 | Artemijs Zizins | 28 | 28 | 28 | 0 | 0 | clean |
| 3832 | Sahil Nayyar | 17 | 17 | 17 | 0 | 0 | clean |
| 4148 | Lan Yuhao | 18 | 18 | 18 | 0 | 0 | clean |
| 4199 | Liu Yang | 16 | 16 | 16 | 0 | 0 | clean |
| 4223 | Mina Awad | 8 | 8 | 8 | 0 | 0 | clean |

### 1.2 缺口最大的球员

| 球员 | old | new | missing | extra | 示例 missing |
|---|---:|---:|---:|---:|---|
| 2616 Bai Yulu | 34 | 30 | 4 | 0 | `snooker-e2759-r1-p37-p2616@snooker-calendar` |
| 1485 Onyee Ng | 41 | 37 | 4 | 0 | `snooker-e2642-r13-p1485-p2132@snooker-calendar` |
| 175 Reanne Evans | 48 | 45 | 3 | 0 | `snooker-e2872-r13-p175-p4139@snooker-calendar` |
| 2778 Liam Pullen | 21 | 19 | 2 | 0 | `snooker-e2759-r2-p741-p2778@snooker-calendar` |
| 2533 Panchaya Channoi | 25 | 23 | 2 | 0 | `snooker-e2862-r7-p2533-p2799@snooker-calendar` |
| 1417 Fan Zhengyi | 34 | 32 | 2 | 0 | `snooker-e2759-r2-p37-p1417@snooker-calendar` |
| 906 Zhou Yuelong | 31 | 29 | 2 | 0 | `snooker-e2763-r8-p376-p906@snooker-calendar` |
| 608 Elliot Slessor | 29 | 27 | 2 | 0 | `snooker-e2763-r8-p376-p608@snooker-calendar` |
| 605 Steven Hallworth | 24 | 22 | 2 | 0 | `snooker-e2803-r19-p143-p605@snooker-calendar` |
| 546 Gary Wilson | 22 | 20 | 2 | 0 | `snooker-e2763-r8-p376-p546@snooker-calendar` |
| 85 Jack Lisowski | 28 | 26 | 2 | 0 | `snooker-e2763-r8-p85-p376@snooker-calendar` |
| 22 Anthony McGill | 26 | 24 | 2 | 0 | `snooker-e2755-r16-p22-p1705@snooker-calendar` |

## 2. 剩余 61 个 missing 的构成

| missing 类型 | 次数 | 去重 | 含义 |
|---|---:|---:|---|
| `event_missing` | 16 | 16 | 旧 feed 有、快照完全没有该 event；本次 16 次全是 German Masters TBD |
| `tbd_placeholder` | 2 | 2 | 旧 feed 的 TBD 占位 VEVENT；快照没有对应行 |
| `snapshot_missing` | 34 | 34 | 快照没有该比赛；43 个非 TBD 中 34 个属于此类 |
| `snapshot_other_match` | 9 | 9 | 同 event/round、同时间/比分位置上有另一场无关比赛；旧事件仍消失 |
| **合计** | **61** | **61** | |

| extra 类型 | 次数 | 去重 |
|---|---:|---:|
| — | **0** | **0** |

### 2.1 TBD 占位：18 个（16 + 2）

- 16 个来自 **German Masters（event 2763）**：旧 feed 是 `TBD vs 球员` / `球员 vs TBD` 的 Round 2 占位，UID 形如 `e2763-r8-p{player}-p376`。快照完全没有 event 2763。
- 2 个来自 **UK Championship（event 2561）Quarterfinals**：`e2561-r13-p5-p376`、`e2561-r13-p97-p376`。

这 18 个不是“数据没抓到”，而是 **TBD 行被快照丢弃**。客户端会把它们当成删除。进入 Phase 2 前必须做产品决策：

1. 继续合成旧 UID 的 TBD 占位（推荐，客户端无删除感）；或
2. 显式接受删除并通知用户；或
3. 等 TBD 落位后再切换该部分。

### 2.2 非 TBD 的 43 个：34 个是 name-fallback 残余，9 个是 fixture 重建漂移

43 个非 TBD missing 全部是“一个 Top128 + 一个非 Top128/未落位对手”，没有一场是“双方都非 Top128”。所以 Top128 覆盖仍然不是当前缺口的主因。

对当前 importer 做内存重建（不写盘）后：

| 残余 non-TBD | 比赛双方都在快照 players | 只有一方在快照 players | 说明 |
|---|---:|---:|---|
| 当前 importer 内存重建会包含 | 9 | 0 | fixture 重建后应恢复（9 场） |
| 当前 importer 内存重建仍丢弃 | 2 | 32 | 34 场；主要是未知姓名 fallback 自配对（32 场） |

#### A. 34 个仍被当前 importer 丢弃：fallback 仍按 UID 的 low/high 取 ID

0.4.0 已经先用 DESCRIPTION 姓名映射（`build_snapshot` 中 `name1/name2 -> name_to_id`）。但只要**有一方姓名不在 `name_to_id`**，代码就退回 `ensure_player(raw_p1, name1)` / `ensure_player(raw_p2, name2)`；而 `raw_p1/raw_p2` 仍来自 UID 的 low/high 顺序，不是 DESCRIPTION 的 Player 1/Player 2 顺序。于是会出现：

```text
旧 UID:        e2768-r3-p109-p5242        # low=109 Sam Craigie, high=5242 Su Jinxiong
DESCRIPTION:   Player 1: Su Jinxiong      # 5242，未在 Top128 名单
               Player 2: Sam Craigie      # 109
name 映射:     p1(Su) 未知 -> ensure_player(109, "Su") 返回 109
               p2(Sam) 已知 -> 109
结果:          p1 == p2 -> 该场比赛被丢弃
```

同类例子：

- `e2801-r13-p5-p170`（Ken Doherty vs Ronnie O'Sullivan）→ `[5, 5]`；
- `e2803-r19-p79-p87`（Ian Burns vs Jamie O'Neill）→ `[87, 87]`；
- `e2803-r19-p143-p605`（Steven Hallworth vs Jeff Cundy）→ `[605, 605]`；
- `e2873-r15-p175-p1829`（Mink Nutcharut vs Reanne Evans）→ `[175, 175]`。

修复方向（不改本报告代码，属于 importer 变更）：**当一方姓名已知、另一方未知时，未知方应取 UID 中剩下的那个 ID，而不是同侧的 raw_p1/raw_p2**；或者直接用 `source_player_id`（旧 feed owner）确定哪一端是 owner，再把另一个 UID ID 给对手。这样 34 场应该能恢复。

#### B. 9 个 fixture 重建漂移：当前 importer 会包含，但 fixture 没有

这 9 场在当前 importer 的内存重建里存在，在 1,630-match 的 fixture 中不存在：

- `e2768-r3-p4-p3182`；
- `e2774-r4-p48-p85`；
- `e2839-r19-p48-p90`；
- `e2815-r19-p448-p546`；
- `e2814-r19-p26-p906` / `e2814-r19-p26-p1923`（Championship League 组内）；
- `e2547-r10-p48-p946`；
- `e2774-r2-p163-p1383`；
- `e2839-r19-p48-p1981`。

这不是新的成绩/对手错误，而是 fixture 生成批次与当前 feed 集合不完全一致。**重建 fixture 后再跑一次 compat 才能确认**这 9 个是否恢复；不要先手工改 fixture。

### 2.3 `snapshot_other_match` 9 个

同 event/round、同开始时间、同比分的位置上，快照有另一场无关比赛；旧 UID 仍消失。例：

- `e2755-r16-p22-p1705`（Wu Shengguang vs Anthony McGill）→ 快照同槽是 `e2755-r16-p666-p4710`；
- `e2774-r1-p1018-p1323`（Ashley Hugill vs Aaron Busuttil）→ 快照同槽是 `e2774-r1-p1231-p1485`；
- `e2759-r2-p37-p1417`（Fan Zhengyi vs Peter Lines）→ 快照同槽是 `e2759-r2-p1231-p2103`。

这类通常与旧 feed 缓存/比赛版本漂移有关；修复 A+B 后应优先复跑，若仍存在再逐场对账。

### 2.4 extra 已为 0

94 → 0。这个方向已经达标：新快照没有任何 UID 是旧 feed 没有的。因此：

- 不会新增“幽灵比赛”；
- 但仍有 61 个删除，不能直接切；
- 如果 importer 残余修复后仍有少量 old-only，可考虑**保留旧 VEVENT 的 union 策略**作为临时兼容层，但必须处理内容/SEQUENCE，不能把过期比赛永远保留。

## 3. Top128 覆盖到底影响了什么？

当前 61 个 missing 中，**没有一场是双方都非 Top128**（`non_top128_pair=0`）。每个旧 feed 都属于一个 Top128 球员，所以旧 feed 内每场至少一端是 Top128；只要 importer 正确把非 Top128 对手 materialize 出来，就能覆盖。

Top128 覆盖的真实限制仍是前瞻性的：双方都非 Top128 的新比赛不会出现在旧 feed，也不会出现在新快照；它不解释当前 61 个缺口。当前缺口是：

- **18 TBD**；
- **34 name-fallback 自配对**；
- **9 fixture 重建漂移**。

## 4. 能否进入 Phase 2？

### 4.1 门槛判断

| 门槛 | 状态 |
|---|---|
| `extra = 0` | ✅ 已达成 |
| `missing = 0`（非 TBD） | ❌ 43 个 |
| 所有 feed 的旧 UID 100% 覆盖 | ❌ 43/127 个 feed 有缺口 |
| alias map 为空 | ✅ 已达成 |
| 无幽灵新增 UID | ✅ 已达成 |

**结论：不能通过 Phase 2 的 shadow-diff 门槛，更不能进入 Phase 3 灰度。** 但已从“大面积 alias 错配”收敛为“一个明确的 fallback bug + 一次 fixture 重建 + TBD 策略”。

### 4.2 预计修复后的状态

如果只修 A（未知姓名取另一个 UID ID）并重建 fixture：

- 34 个 fallback 丢弃应恢复；
- 9 个 fixture 漂移应恢复；
- 剩余预计就是 **18 个 TBD**；
- extra 仍应为 0；alias map 仍为空。

这时门槛可以改为：

1. `missing` 只允许 TBD allowlist（18），且 TBD 有明确合成/保留方案；
2. 每个 feed 的 `intersection == old`（非 TBD 部分）；
3. 内容/SEQUENCE 对比通过；
4. 3 客户端 shadow 连续 3 天 diff 为 0 或只有可解释新增。

### 4.3 下一步顺序

| 顺序 | 动作 | 验收 |
|---:|---|---|
| 1 | 修 importer 的未知姓名 fallback（用剩余 UID ID / owner） | 32+2 个自配对消失 |
| 2 | 重建 fixture 并提交新 blob | 预计 1,673（1,630 + 43；以实际重建为准），记录 hash |
| 3 | 重跑 `compat --players all` | missing 只剩 18 TBD；extra=0 |
| 4 | TBD 决策/合成 | 18 个旧 UID 保留或显式 allowlist |
| 5 | 内容 + SEQUENCE 对比 | UID 交集内字段 diff=0；SEQUENCE 单调 |
| 6 | staging/3 客户端 | 无删除/重复；3 天 shadow |
| 7 | nginx 单球员灰度 | 一行回滚；旧服务保留 |

## 5. 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| fallback 仍按 UID 顺序取 ID | 43 场非 TBD 删除；其中 34 场由 fallback 导致 | 按 §2.2A 修复；单测覆盖“一方姓名未知” |
| fixture 与当前 feed 不同步 | 9 场误判为 missing | 重新生成并 pin hash |
| TBD 行丢弃 | 18 个删除 | 合成 TBD 或 allowlist |
| 只追求 extra=0 就切换 | 仍会删除 61 个事件 | missing 门槛独立于 extra |
| 内容/SEQUENCE 未审 | UID 相同但摘要/时间/状态变化 | Phase 2 前补审计 |
| 旧 feed 18 不可用 | 基线不完整 | 单独确认；该球员 0 场，当前不影响数字 |
| 旧 feed 自身漂移 | 同 event/round 版本不一致 | 全量并集 + 重抓；逐场对账 |

## 6. 本轮没有做什么

- 没有改 `almanac/compat.py` / 测试（沿用 24d6989）；
- 没有改 `build.py`、`ics.py`、fixture；
- 没有调用 snooker.org；没有写服务器/旧 API；没有部署；
- 没有修复 importer；修复建议见 §2.2A，等待单独变更后复跑。

## 附录 A：43 个有缺口球员的 missing 明细

<details>
<summary>展开 43 个球员的 61 个 missing UID</summary>

### 4 Marco Fu

- old=27 new=26 intersection=26 missing=1 extra=0
  - missing `snooker-e2768-r3-p4-p3182@snooker-calendar` (snapshot_missing; 2026-09-28; Dong, Zihao vs Marco Fu | 1 - 5 | Shenzhen Open Qualifiers | Qual Round 3)

### 5 Ronnie O'Sullivan

- old=18 new=16 intersection=16 missing=2 extra=0
  - missing `snooker-e2561-r13-p5-p376@snooker-calendar` (tbd_placeholder; 2026-12-04; TBD   vs Ronnie O'Sullivan | 0 - 0 | UK Championship | Quarterfinals)
  - missing `snooker-e2801-r13-p5-p170@snooker-calendar` (snapshot_missing; 2026-12-27; Ken Doherty vs Ronnie O'Sullivan | 0 - 0 | British Seniors Open | Quarterfinals)

### 20 Jimmy White

- old=21 new=20 intersection=20 missing=1 extra=0
  - missing `snooker-e2763-r8-p20-p376@snooker-calendar` (event_missing; 2027-01-26; Jimmy White vs TBD   | 0 - 0 | German Masters | Round 2)

### 22 Anthony McGill

- old=26 new=24 intersection=24 missing=2 extra=0
  - missing `snooker-e2755-r16-p22-p1705@snooker-calendar` (snapshot_other_match; 2026-08-08; Wu, Shengguang vs Anthony McGill | 0 - 6 | China Open | Wild Card Round)
  - missing `snooker-e2763-r8-p22-p376@snooker-calendar` (event_missing; 2027-01-27; Anthony McGill vs TBD   | 0 - 0 | German Masters | Round 2)

### 30 Stuart Bingham

- old=24 new=23 intersection=23 missing=1 extra=0
  - missing `snooker-e2763-r8-p30-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs Stuart Bingham | 0 - 0 | German Masters | Round 2)

### 32 Daniel Wells

- old=30 new=29 intersection=29 missing=1 extra=0
  - missing `snooker-e2763-r8-p32-p376@snooker-calendar` (event_missing; 2027-01-26; TBD   vs Daniel Wells | 0 - 0 | German Masters | Round 2)

### 67 David Grace

- old=29 new=28 intersection=28 missing=1 extra=0
  - missing `snooker-e2763-r8-p67-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs David Grace | 0 - 0 | German Masters | Round 2)

### 81 Zhang Anda

- old=35 new=34 intersection=34 missing=1 extra=0
  - missing `snooker-e2763-r8-p81-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs Zhang, Anda | 0 - 0 | German Masters | Round 2)

### 85 Jack Lisowski

- old=28 new=26 intersection=26 missing=2 extra=0
  - missing `snooker-e2763-r8-p85-p376@snooker-calendar` (event_missing; 2027-01-26; Jack Lisowski vs TBD   | 0 - 0 | German Masters | Round 2)
  - missing `snooker-e2774-r4-p48-p85@snooker-calendar` (snapshot_missing; 2026-11-26; Jack Lisowski vs Mark Joyce | 6 - 4 | UK Championship Qualifiers | Qual Round 4)

### 87 Ian Burns

- old=22 new=21 intersection=21 missing=1 extra=0
  - missing `snooker-e2803-r19-p79-p87@snooker-calendar` (snapshot_missing; 2026-06-23; Ian Burns vs Jamie O'Neill | 3 - 0 | Championship League Stage One Group 2 | Round-Robin)

### 90 Jak Jones

- old=36 new=35 intersection=35 missing=1 extra=0
  - missing `snooker-e2839-r19-p48-p90@snooker-calendar` (snapshot_missing; 2026-07-13; Jak Jones vs Mark Joyce | 2 - 2 | Championship League Stage Two Group F | Round-Robin)

### 97 Shaun Murphy

- old=30 new=29 intersection=29 missing=1 extra=0
  - missing `snooker-e2561-r13-p97-p376@snooker-calendar` (tbd_placeholder; 2026-12-04; Shaun Murphy vs TBD   | 0 - 0 | UK Championship | Quarterfinals)

### 101 Luca Brecel

- old=26 new=25 intersection=25 missing=1 extra=0
  - missing `snooker-e2763-r8-p101-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs Luca Brecel | 0 - 0 | German Masters | Round 2)

### 109 Sam Craigie

- old=27 new=26 intersection=26 missing=1 extra=0
  - missing `snooker-e2768-r3-p109-p5242@snooker-calendar` (snapshot_missing; 2026-09-28; Su, Jinxiong vs Sam Craigie | 2 - 5 | Shenzhen Open Qualifiers | Qual Round 3)

### 118 David Gilbert

- old=35 new=34 intersection=34 missing=1 extra=0
  - missing `snooker-e2763-r8-p118-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs David Gilbert | 0 - 0 | German Masters | Round 2)

### 175 Reanne Evans

- old=48 new=45 intersection=45 missing=3 extra=0
  - missing `snooker-e2872-r13-p175-p4139@snooker-calendar` (snapshot_missing; 2026-11-29; Narucha Phoemphul vs Reanne Evans | 0 - 3 | Irish Women's Open | Quarterfinals)
  - missing `snooker-e2872-r7-p175-p2171@snooker-calendar` (snapshot_missing; 2026-11-28; Ho, Yee Ki vs Reanne Evans | 1 - 3 | Irish Women's Open | Round 1)
  - missing `snooker-e2873-r15-p175-p1829@snooker-calendar` (snapshot_missing; 2026-10-27; Mink Nutcharut vs Reanne Evans | 0 - 5 | Women's Snooker Open | Final)

### 202 Mark Allen

- old=10 new=9 intersection=9 missing=1 extra=0
  - missing `snooker-e2574-r7-p92-p202@snooker-calendar` (snapshot_missing; 2026-12-09; Mark Allen vs Robert Milkins | 0 - 0 | Shoot Out | Round 1)

### 224 Ding Junhui

- old=24 new=23 intersection=23 missing=1 extra=0
  - missing `snooker-e2763-r8-p224-p376@snooker-calendar` (event_missing; 2027-01-27; Ding, Junhui vs TBD   | 0 - 0 | German Masters | Round 2)

### 546 Gary Wilson

- old=22 new=20 intersection=20 missing=2 extra=0
  - missing `snooker-e2763-r8-p376-p546@snooker-calendar` (event_missing; 2027-01-27; Gary Wilson vs TBD   | 0 - 0 | German Masters | Round 2)
  - missing `snooker-e2815-r19-p448-p546@snooker-calendar` (snapshot_missing; 2026-06-26; Gary Wilson vs Duane Jones | 3 - 1 | Championship League Stage One Group 14 | Round-Robin)

### 605 Steven Hallworth

- old=24 new=22 intersection=22 missing=2 extra=0
  - missing `snooker-e2803-r19-p143-p605@snooker-calendar` (snapshot_missing; 2026-06-23; Steven Hallworth vs Jeff Cundy | 3 - 1 | Championship League Stage One Group 2 | Round-Robin)
  - missing `snooker-e2803-r19-p79-p605@snooker-calendar` (snapshot_missing; 2026-06-23; Steven Hallworth vs Jamie O'Neill | 0 - 3 | Championship League Stage One Group 2 | Round-Robin)

### 608 Elliot Slessor

- old=29 new=27 intersection=27 missing=2 extra=0
  - missing `snooker-e2763-r8-p376-p608@snooker-calendar` (event_missing; 2027-01-27; TBD   vs Elliot Slessor | 0 - 0 | German Masters | Round 2)
  - missing `snooker-e2810-r19-p92-p608@snooker-calendar` (snapshot_missing; 2026-06-30; Elliot Slessor vs Robert Milkins | 3 - 1 | Championship League Stage One Group 9 | Round-Robin)

### 906 Zhou Yuelong

- old=31 new=29 intersection=29 missing=2 extra=0
  - missing `snooker-e2763-r8-p376-p906@snooker-calendar` (event_missing; 2027-01-27; Zhou, Yuelong vs TBD   | 0 - 0 | German Masters | Round 2)
  - missing `snooker-e2814-r19-p26-p906@snooker-calendar` (snapshot_missing; 2026-07-06; Zhou, Yuelong vs Allan Taylor | 3 - 1 | Championship League Stage One Group 13 | Round-Robin)

### 946 Zhao Xintong

- old=33 new=32 intersection=32 missing=1 extra=0
  - missing `snooker-e2547-r10-p48-p946@snooker-calendar` (snapshot_missing; 2026-09-03; Zhao, Xintong vs Mark Joyce | 4 - 2 | British Open | Round 4)

### 1108 Yuan Sijun

- old=29 new=28 intersection=28 missing=1 extra=0
  - missing `snooker-e2763-r8-p376-p1108@snooker-calendar` (event_missing; 2027-01-26; TBD   vs Yuan, Sijun | 0 - 0 | German Masters | Round 2)

### 1261 Long Zehuang

- old=22 new=21 intersection=21 missing=1 extra=0
  - missing `snooker-e2759-r2-p92-p1261@snooker-calendar` (snapshot_missing; 2026-06-12; Long, Zehuang vs Robert Milkins | 6 - 3 | China Open Qualifiers | Qual Round 2)

### 1323 Ashley Hugill

- old=22 new=21 intersection=21 missing=1 extra=0
  - missing `snooker-e2774-r1-p1018-p1323@snooker-calendar` (snapshot_other_match; 2026-11-21; Ashley Hugill vs Aaron Busuttil | 6 - 4 | UK Championship Qualifiers | Qual Round 1)

### 1383 He Guoqiang

- old=25 new=24 intersection=24 missing=1 extra=0
  - missing `snooker-e2774-r2-p163-p1383@snooker-calendar` (snapshot_missing; 2026-11-22; He, Guoqiang vs Farakh Ajaib | 6 - 2 | UK Championship Qualifiers | Qual Round 2)

### 1417 Fan Zhengyi

- old=34 new=32 intersection=32 missing=2 extra=0
  - missing `snooker-e2759-r2-p37-p1417@snooker-calendar` (snapshot_other_match; 2026-06-12; Fan, Zhengyi vs Peter Lines | 6 - 4 | China Open Qualifiers | Qual Round 2)
  - missing `snooker-e2763-r8-p376-p1417@snooker-calendar` (event_missing; 2027-01-27; Fan, Zhengyi vs TBD   | 0 - 0 | German Masters | Round 2)

### 1485 Onyee Ng

- old=41 new=37 intersection=37 missing=4 extra=0
  - missing `snooker-e2642-r13-p1485-p2132@snooker-calendar` (snapshot_missing; 2026-10-19; Jessica Woods vs Onyee Ng | 1 - 3 | Australian Women's Open | Quarterfinals)
  - missing `snooker-e2642-r7-p1485-p2606@snooker-calendar` (snapshot_missing; 2026-10-18; Agnes Kimura vs Onyee Ng | 0 - 3 | Australian Women's Open | Round 1)
  - missing `snooker-e2759-r1-p741-p1485@snooker-calendar` (snapshot_other_match; 2026-06-10; Onyee Ng vs Ryan Thomerson | 4 - 6 | China Open Qualifiers | Qual Round 1)
  - missing `snooker-e2876-r19-p1485-p3519@snooker-calendar` (snapshot_missing; 2026-10-18; Kathy Blunden vs Onyee Ng | 0 - 2 | Australian Women's Open - Group C | Round-Robin)

### 1835 Florian Nüßle

- old=20 new=19 intersection=19 missing=1 extra=0
  - missing `snooker-e2774-r1-p621-p1835@snooker-calendar` (snapshot_missing; 2026-11-22; Florian Nüßle vs Sanderson Lam | 0 - 6 | UK Championship Qualifiers | Qual Round 1)

### 1889 Iulian Boiko

- old=28 new=27 intersection=27 missing=1 extra=0
  - missing `snooker-e2759-r2-p936-p1889@snooker-calendar` (snapshot_other_match; 2026-06-12; Iulian Boiko vs Zhang, Yang | 6 - 1 | China Open Qualifiers | Qual Round 2)

### 1923 Ben Mertens

- old=24 new=23 intersection=23 missing=1 extra=0
  - missing `snooker-e2814-r19-p26-p1923@snooker-calendar` (snapshot_missing; 2026-07-06; Ben Mertens vs Allan Taylor | 0 - 3 | Championship League Stage One Group 13 | Round-Robin)

### 1981 Chang Bingyu

- old=39 new=38 intersection=38 missing=1 extra=0
  - missing `snooker-e2839-r19-p48-p1981@snooker-calendar` (snapshot_missing; 2026-07-13; Chang, Bingyu vs Mark Joyce | 3 - 0 | Championship League Stage Two Group F | Round-Robin)

### 1982 Si Jiahui

- old=26 new=25 intersection=25 missing=1 extra=0
  - missing `snooker-e2763-r8-p376-p1982@snooker-calendar` (event_missing; 2027-01-27; Si, Jiahui vs TBD   | 0 - 0 | German Masters | Round 2)

### 2066 Ishpreet Chadha

- old=21 new=20 intersection=20 missing=1 extra=0
  - missing `snooker-e2774-r2-p621-p2066@snooker-calendar` (snapshot_other_match; 2026-11-23; Ishpreet Chadha vs Sanderson Lam | 6 - 1 | UK Championship Qualifiers | Qual Round 2)

### 2317 Fergal Quinn

- old=15 new=14 intersection=14 missing=1 extra=0
  - missing `snooker-e2759-r1-p936-p2317@snooker-calendar` (snapshot_missing; 2026-06-10; Fergal Quinn vs Zhang, Yang | 3 - 6 | China Open Qualifiers | Qual Round 1)

### 2320 Dylan Emery

- old=33 new=32 intersection=32 missing=1 extra=0
  - missing `snooker-e2574-r7-p2320-p5315@snooker-calendar` (snapshot_missing; 2026-12-10; Dermot Kelly vs Dylan Emery | 0 - 0 | Shoot Out | Round 1)

### 2379 Luo Zetao

- old=24 new=23 intersection=23 missing=1 extra=0
  - missing `snooker-e2759-r1-p92-p2379@snooker-calendar` (snapshot_other_match; 2026-06-10; Luo, Zetao vs Robert Milkins | 4 - 6 | China Open Qualifiers | Qual Round 1)

### 2533 Panchaya Channoi

- old=25 new=23 intersection=23 missing=2 extra=0
  - missing `snooker-e2862-r7-p2533-p2799@snooker-calendar` (snapshot_missing; 2026-09-05; Sophie Nix vs Panchaya Channoi | 0 - 3 | UK Women's Championship | Round 1)
  - missing `snooker-e2886-r19-p2170-p2533@snooker-calendar` (snapshot_missing; 2026-10-25; Panchaya Channoi vs Chu, Pui Ying | 2 - 1 | Women's Snooker Open- Group E | Round-Robin)

### 2616 Bai Yulu

- old=34 new=30 intersection=30 missing=4 extra=0
  - missing `snooker-e2759-r1-p37-p2616@snooker-calendar` (snapshot_other_match; 2026-06-11; Bai, Yulu vs Peter Lines | 3 - 6 | China Open Qualifiers | Qual Round 1)
  - missing `snooker-e2862-r13-p2121-p2616@snooker-calendar` (snapshot_missing; 2026-09-06; Bai, Yulu vs Rebecca Kenna | 3 - 0 | UK Women's Championship | Quarterfinals)
  - missing `snooker-e2873-r8-p2616-p4751@snooker-calendar` (snapshot_missing; 2026-10-26; Natcharin Sornprasert vs Bai, Yulu | 1 - 3 | Women's Snooker Open | Round 2)
  - missing `snooker-e2889-r19-p2117-p2616@snooker-calendar` (snapshot_missing; 2026-10-25; Bai, Yulu vs Katrina Wan | 2 - 0 | Women's Snooker Open- Group H | Round-Robin)

### 2778 Liam Pullen

- old=21 new=19 intersection=19 missing=2 extra=0
  - missing `snooker-e2759-r2-p741-p2778@snooker-calendar` (snapshot_missing; 2026-06-12; Liam Pullen vs Ryan Thomerson | 6 - 5 | China Open Qualifiers | Qual Round 2)
  - missing `snooker-e2810-r19-p92-p2778@snooker-calendar` (snapshot_missing; 2026-06-30; Liam Pullen vs Robert Milkins | 3 - 1 | Championship League Stage One Group 9 | Round-Robin)

### 2797 Oliver Sykes

- old=23 new=22 intersection=22 missing=1 extra=0
  - missing `snooker-e2774-r1-p37-p2797@snooker-calendar` (snapshot_other_match; 2026-11-22; Oliver Sykes vs Peter Lines | 6 - 2 | UK Championship Qualifiers | Qual Round 1)

### 3151 Liu Wenwei

- old=18 new=17 intersection=17 missing=1 extra=0
  - missing `snooker-e2810-r19-p92-p3151@snooker-calendar` (snapshot_missing; 2026-06-30; Liu, Wenwei vs Robert Milkins | 3 - 0 | Championship League Stage One Group 9 | Round-Robin)

</details>
