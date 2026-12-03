# 兼容层第一阶段审计报告：旧 Snooker Calendar UID 覆盖

> 状态：**只读审计完成；不建议按当前快照切换或进入灰度。**
>
> 审计日期：2026-12-04（Asia/Shanghai）
> 范围：只读旧 API / 旧 ICS；未部署、未改服务器、未改 `build.py`、未改 ICS 生成器、未改 fixture。
> 代码：`almanac/compat.py`、`tests/test_compat.py`（本报告是唯一文档产出）。

## 0. 可复现性（先读）

本报告中的所有数字，只对下面这个 **fixture blob** 可复现：

| 项 | 值 |
|---|---|
| 提交 | `3746016` |
| 文件 | `fixtures/production_snapshot.json` |
| SHA-256 | `53cba3025080dc5e65b2a7938ba2c1a3770817fdf917e3b6d3fb95c9d3bd57b7` |
| 规模 | 218 players / 128 ranked / 83 events / 1,636 matches |
| `generated_at` | `2026-12-03T17:25:04Z` |
| 旧 feed 抓取 | 2026-12-04 01:00–01:03 +08，串行、低并发 |

`fixtures/production_snapshot.json` 后续仍会随导入修复/重新生成而变化。**跑出不同数字时，先核对 blob hash**；重跑命令见 §1.3。旧 feed 也会随时间变化（旧 scheduler 会重写 ICS），所以这是一次“快照对快照”的审计，不是永久契约。

---

## 1. 实现

### 1.1 `legacy_uid`：严格复刻旧规则

`almanac/compat.py::legacy_uid(event_id, round_no, player1_id, player2_id, number=None, match_id=None)` 按旧
`backend/player_matches_to_ics.py::_stable_uid` 的优先级实现：

1. `EventID` 有效且双方 `PlayerID > 0`：
   `snooker-e{EventID}-r{Round}-p{low}-p{high}@snooker-calendar`，low/high 排序，保证双方日历一致。
2. 任一球员缺失/为 0，但 `EventID` 与 `Number` 有效：
   `snooker-e{EventID}-r{Round}-n{Number}@snooker-calendar`。
3. 仍不足：
   `snooker-m{MatchID}@snooker-calendar`；`MatchID=None` 时兜底 `munknown`。
4. `Round` 缺失按旧代码写 `r0`。
5. UID 长度 **严格大于 190** 才折叠：
   `snooker-h{sha256(key)[:32]}@snooker-calendar`；恰好 190 不折叠（旧代码是 `>`，不是 `>=`）。

`parse_legacy_uid()` 反向解析 `p/n/m/h` 四种形态，审计只用它做归类和证据，不用来“修正”UID。

### 1.2 `audit_player_feed`：单 feed 集合对比

`audit_player_feed(snapshot, old_ics_bytes, player_id)`：

- 用 `icalendar` 解析旧 feed 的全部 `VEVENT`，保留 `UID/SUMMARY/DTSTART/DTEND/SEQUENCE/STATUS/DESCRIPTION`。
- 从快照中取 `player1_id` 或 `player2_id` 等于目标球员的比赛，按旧规则派生 UID。
- 输出：
  - 计数：`old/new/intersection/missing/extra`；
  - 列表：`old_uids/new_uids/intersection_uids`；
  - 明细：`missing_events/extra_events`，每条含旧摘要、开始时间、event/round、球员 ID/姓名、原因；
  - 质量标记：`duplicate_old_uids`、`duplicate_new_uids`、`unparsed_old_uids`。
- 候选匹配：同 event/round、开始时间窗口 ±120 秒、比分相同；优先共享球员 ID。它只用于解释差异，不改变集合结果。
- 快照的 `match_no` 是导入时按 round 重新编号的合成值，不是旧 API 的 `Match.Number`；审计**不会**把它当作 `n{Number}` fallback。只有快照显式提供 `number`/`match_id` 时才使用对应 fallback；当前快照所有比赛都有双方 ID，因此都走 `p{low}-p{high}`。

### 1.3 CLI：可重复跑 128 个 feed

```bash
# 只审计 3 个球员；--ics-dir 是只读缓存，缺失时才访问旧 API
.venv/bin/python -m almanac.compat \
  --snapshot fixtures/production_snapshot.json \
  --base-url https://snookerapis.arkady14.fun \
  --players 1,5,946 \
  --ics-dir /tmp/legacy-ics \
  --out /tmp/compat.json

# 全部 128 个 rankings 球员（--players all 会先读 /api/players?limit=200）
# 先把本报告 pin 的 fixture blob 固定下来，保证数字可复现：
git show 3746016:fixtures/production_snapshot.json > /tmp/snapshot-audited-3746016.json
sha256sum /tmp/snapshot-audited-3746016.json   # 53cba3025080dc5e65b2a7938ba2c1a3770817fdf917e3b6d3fb95c9d3bd57b7
.venv/bin/python -m almanac.compat \
  --snapshot /tmp/snapshot-audited-3746016.json \
  --players all \
  --ics-dir /tmp/legacy-ics \
  --timeout 8 --retries 1 \
  --out /tmp/compat-3746016.json
```

行为约定：

- 串行抓取；`--delay` 默认 0.15 秒；`--retries` 只对传输错误/5xx 重试。
- 只 GET 旧 `api/players` 与 `api/calendar/{id}`；不调用 snooker.org，不写旧服务。
- 不打印 secrets；报告只记录 base URL（会去掉 userinfo）和 HTTP 状态/异常类型。
- `--json` 打印完整 JSON；`--out` 写完整 JSON；默认 stdout 是摘要，进度写 stderr。
- 单个 feed 失败会记录为 unavailable，不会让整份报告失败；本报告中 player 18 即属于此类。

### 1.4 测试

新增 `tests/test_compat.py`，覆盖：

- 旧规则固定案例（排序、字符串 ID、n/m fallback、`munknown`、`r0`）；
- 190/191 长度边界与超长哈希的确定性；
- `parse_legacy_uid` 四种形态；
- 单 feed 的 old/new/intersection/missing/extra；
- TBD fallback、event 缺失、未知 UID、feed 内重复 UID；
- 聚合层的 alias remap / alias collapse / old_feed_incomplete 标签；
- CLI 用本地缓存离线运行（conftest 禁止网络）。

执行结果：`pytest tests/test_compat.py -q` → **15 passed**。

---

## 2. 128 个旧 feed 的审计数字

### 2.1 总量

| 指标 | 数值 |
|---|---:|
| 旧 feed 请求 / 成功 | 128 / 127 |
| 旧 feed 不可用 | 1（player 18，HTTP 504 / Timeout） |
| 旧 VEVENT 出现次数 | 3114 |
| 旧 UID 去重后 | 1691 |
| 新快照派生 UID 出现次数 | 3105 |
| 新 UID 去重后 | 1636 |
| 交集（出现次数） | 3011 |
| 交集（去重） | 1,589 |
| 旧 UID 覆盖率（出现次数） | 96.7% |
| missing（旧有、新无） | 103（去重 102） |
| extra（新有、旧无） | 94（去重 47） |
| 完全一致 feed | 64 / 127 |
| 有缺口 feed | 63 / 127 |

补充：128 个请求中 **127 个成功、1 个失败**。失败的是 player 18（Igor Figueiredo，rank 128），`/api/calendar/18` 在多次重试中返回 504 / 读取超时；该球员在当前快照里 **0 场比赛**，所以不影响 UID 缺口统计，但说明旧侧本身存在不可用 feed，切换前应单独确认。

去重后的口径：

- 旧 UID：1,691 个；新派生 UID：1,636 个；交集：1,589 个。
- missing：103 次出现 / 102 个唯一 UID（其中一个 UID 同时出现在 175 和 1485 两个 feed）。
- extra：94 次出现 / 47 个唯一 UID；每个唯一 extra UID 恰好出现在 2 个 feed 中（双方球员各一次）。

**96.7% 的旧 VEVENT 能被新快照覆盖，但缺口集中在 63/127 个 feed 上；“总体覆盖率”不能作为可切换的依据。**

### 2.2 每个球员的 missing / extra

状态：`clean` = UID 集合一致；`G` = 有 missing 或 extra；`U` = feed 不可用。

| ID | 球员 | old | new | ∩ | missing | extra | 状态 |
|---:|---|---:|---:|---:|---:|---:|---|
| 1 | Mark Williams | 31 | 31 | 31 | 0 | 0 | clean |
| 2 | Stephen Maguire | 25 | 25 | 25 | 0 | 0 | clean |
| 4 | Marco Fu | 27 | 27 | 25 | 2 | 2 | G |
| 5 | Ronnie O'Sullivan | 18 | 16 | 16 | 2 | 0 | G |
| 8 | Tom Ford | 19 | 19 | 19 | 0 | 0 | clean |
| 9 | Matthew Stevens | 18 | 18 | 18 | 0 | 0 | clean |
| 10 | Jamie Jones | 21 | 21 | 21 | 0 | 0 | clean |
| 12 | Judd Trump | 31 | 31 | 31 | 0 | 0 | clean |
| 16 | Barry Hawkins | 21 | 21 | 21 | 0 | 0 | clean |
| 17 | Mark Selby | 34 | 34 | 34 | 0 | 0 | clean |
| 18 | Igor Figueiredo | — | — | — | — | — | U (504) |
| 19 | Ben Woollaston | 18 | 18 | 17 | 1 | 1 | G |
| 20 | Jimmy White | 21 | 20 | 19 | 2 | 1 | G |
| 21 | Alfie Burden | 23 | 23 | 23 | 0 | 0 | clean |
| 22 | Anthony McGill | 26 | 24 | 24 | 2 | 0 | G |
| 24 | Xiao Guodong | 19 | 19 | 19 | 0 | 0 | clean |
| 25 | Andrew Higginson | 20 | 20 | 19 | 1 | 1 | G |
| 30 | Stuart Bingham | 24 | 23 | 22 | 2 | 1 | G |
| 32 | Daniel Wells | 30 | 29 | 28 | 2 | 1 | G |
| 39 | Kyren Wilson | 42 | 42 | 42 | 0 | 0 | clean |
| 45 | Liam Highfield | 30 | 30 | 30 | 0 | 0 | clean |
| 47 | Matthew Selt | 26 | 26 | 25 | 1 | 1 | G |
| 49 | Mitchell Mann | 22 | 22 | 22 | 0 | 0 | clean |
| 58 | Jordan Brown | 25 | 25 | 23 | 2 | 2 | G |
| 62 | Ricky Walden | 27 | 27 | 27 | 0 | 0 | clean |
| 67 | David Grace | 29 | 28 | 28 | 1 | 0 | G |
| 68 | Ryan Day | 21 | 21 | 21 | 0 | 0 | clean |
| 81 | Zhang Anda | 35 | 34 | 34 | 1 | 0 | G |
| 85 | Jack Lisowski | 28 | 27 | 26 | 2 | 1 | G |
| 87 | Ian Burns | 22 | 20 | 18 | 4 | 2 | G |
| 89 | Zak Surety | 24 | 24 | 24 | 0 | 0 | clean |
| 90 | Jak Jones | 36 | 36 | 35 | 1 | 1 | G |
| 93 | Jimmy Robertson | 25 | 25 | 25 | 0 | 0 | clean |
| 96 | Robbie Williams | 22 | 22 | 22 | 0 | 0 | clean |
| 97 | Shaun Murphy | 30 | 29 | 29 | 1 | 0 | G |
| 101 | Luca Brecel | 26 | 25 | 25 | 1 | 0 | G |
| 106 | Jamie Clarke | 27 | 27 | 27 | 0 | 0 | clean |
| 109 | Sam Craigie | 27 | 26 | 26 | 1 | 0 | G |
| 118 | David Gilbert | 35 | 34 | 34 | 1 | 0 | G |
| 120 | Martin O'Donnell | 21 | 21 | 21 | 0 | 0 | clean |
| 125 | Michael Holt | 28 | 28 | 27 | 1 | 1 | G |
| 128 | Stuart Carrington | 17 | 17 | 17 | 0 | 0 | clean |
| 131 | Craig Steadman | 20 | 20 | 20 | 0 | 0 | clean |
| 146 | Oliver Brown | 20 | 20 | 20 | 0 | 0 | clean |
| 154 | Neil Robertson | 25 | 25 | 25 | 0 | 0 | clean |
| 158 | Ali Carter | 28 | 28 | 28 | 0 | 0 | clean |
| 175 | Reanne Evans | 48 | 45 | 43 | 5 | 2 | G |
| 202 | Mark Allen | 10 | 14 | 9 | 1 | 5 | G |
| 208 | Noppon Saengkham | 28 | 28 | 27 | 1 | 1 | G |
| 216 | Thanawat Tirapongpaiboon | 24 | 24 | 23 | 1 | 1 | G |
| 217 | Thepchaiya Un-Nooh | 21 | 21 | 21 | 0 | 0 | clean |
| 224 | Ding Junhui | 24 | 23 | 23 | 1 | 0 | G |
| 237 | John Higgins | 22 | 22 | 22 | 0 | 0 | clean |
| 239 | Alexander Ursenbacher | 16 | 15 | 13 | 3 | 2 | G |
| 546 | Gary Wilson | 22 | 33 | 20 | 2 | 13 | G |
| 550 | Phil O'Kane | 17 | 17 | 17 | 0 | 0 | clean |
| 552 | Sean O'Sullivan | 17 | 17 | 17 | 0 | 0 | clean |
| 592 | Oliver Lines | 21 | 21 | 21 | 0 | 0 | clean |
| 593 | Hammad Miah | 18 | 18 | 18 | 0 | 0 | clean |
| 605 | Steven Hallworth | 24 | 22 | 22 | 2 | 0 | G |
| 608 | Elliot Slessor | 29 | 28 | 27 | 2 | 1 | G |
| 666 | Hossein Vafaei | 32 | 32 | 32 | 0 | 0 | clean |
| 680 | Mateusz Baranowski | 23 | 23 | 21 | 2 | 2 | G |
| 724 | Ashley Carty | 24 | 24 | 24 | 0 | 0 | clean |
| 894 | Scott Donaldson | 26 | 26 | 26 | 0 | 0 | clean |
| 898 | Ross Muir | 24 | 24 | 24 | 0 | 0 | clean |
| 905 | Lyu Haotian | 26 | 25 | 24 | 2 | 1 | G |
| 906 | Zhou Yuelong | 31 | 33 | 29 | 2 | 4 | G |
| 946 | Zhao Xintong | 33 | 48 | 32 | 1 | 16 | G |
| 998 | David Lilley | 18 | 18 | 18 | 0 | 0 | clean |
| 1038 | Joe O'Connor | 22 | 22 | 22 | 0 | 0 | clean |
| 1044 | Chris Wakelin | 33 | 33 | 33 | 0 | 0 | clean |
| 1045 | Louis Heathcote | 23 | 23 | 23 | 0 | 0 | clean |
| 1108 | Yuan Sijun | 29 | 28 | 28 | 1 | 0 | G |
| 1149 | Huang Jiahao | 22 | 22 | 22 | 0 | 0 | clean |
| 1160 | Yao Pengcheng | 29 | 29 | 29 | 0 | 0 | clean |
| 1231 | Zhao Hanyang | 20 | 20 | 19 | 1 | 1 | G |
| 1257 | Pang Junxu | 31 | 31 | 30 | 1 | 1 | G |
| 1261 | Long Zehuang | 22 | 22 | 21 | 1 | 1 | G |
| 1323 | Ashley Hugill | 22 | 21 | 21 | 1 | 0 | G |
| 1383 | He Guoqiang | 25 | 25 | 24 | 1 | 1 | G |
| 1407 | Xu Si | 26 | 26 | 25 | 1 | 1 | G |
| 1417 | Fan Zhengyi | 34 | 34 | 32 | 2 | 2 | G |
| 1465 | Antoni Kowalski | 22 | 22 | 22 | 0 | 0 | clean |
| 1485 | Onyee Ng | 41 | 36 | 34 | 7 | 2 | G |
| 1835 | Florian Nüßle | 20 | 20 | 18 | 2 | 2 | G |
| 1889 | Iulian Boiko | 28 | 28 | 27 | 1 | 1 | G |
| 1893 | Cheung Ka Wai | 26 | 26 | 26 | 0 | 0 | clean |
| 1923 | Ben Mertens | 24 | 23 | 23 | 1 | 0 | G |
| 1981 | Chang Bingyu | 39 | 39 | 38 | 1 | 1 | G |
| 1982 | Si Jiahui | 26 | 25 | 25 | 1 | 0 | G |
| 2046 | Paul Norris | 14 | 14 | 14 | 0 | 0 | clean |
| 2066 | Ishpreet Chadha | 21 | 21 | 19 | 2 | 2 | G |
| 2103 | Xu Yichen | 19 | 19 | 19 | 0 | 0 | clean |
| 2166 | Jackson Page | 28 | 28 | 28 | 0 | 0 | clean |
| 2317 | Fergal Quinn | 15 | 15 | 14 | 1 | 1 | G |
| 2320 | Dylan Emery | 33 | 32 | 31 | 2 | 1 | G |
| 2379 | Luo Zetao | 24 | 24 | 23 | 1 | 1 | G |
| 2438 | Liam Davies | 36 | 36 | 36 | 0 | 0 | clean |
| 2439 | Liam Graham | 18 | 17 | 17 | 1 | 0 | G |
| 2469 | Wu Yize | 27 | 27 | 27 | 0 | 0 | clean |
| 2470 | Aaron Hill | 29 | 29 | 29 | 0 | 0 | clean |
| 2498 | Lei Peifan | 24 | 24 | 24 | 0 | 0 | clean |
| 2533 | Panchaya Channoi | 25 | 23 | 23 | 2 | 0 | G |
| 2607 | Gao Yang | 27 | 27 | 27 | 0 | 0 | clean |
| 2611 | Liu Hongyu | 29 | 29 | 29 | 0 | 0 | clean |
| 2616 | Bai Yulu | 34 | 31 | 29 | 5 | 2 | G |
| 2628 | Deng Haohui | 19 | 19 | 18 | 1 | 1 | G |
| 2634 | Gong Chenzhi | 25 | 25 | 25 | 0 | 0 | clean |
| 2640 | Jiang Jun | 25 | 25 | 25 | 0 | 0 | clean |
| 2746 | Connor Benzey | 13 | 13 | 13 | 0 | 0 | clean |
| 2754 | Julien Leclercq | 25 | 25 | 25 | 0 | 0 | clean |
| 2758 | Stan Moody | 27 | 27 | 27 | 0 | 0 | clean |
| 2767 | Anton Kazakov | 18 | 18 | 18 | 0 | 0 | clean |
| 2778 | Liam Pullen | 21 | 21 | 19 | 2 | 2 | G |
| 2797 | Oliver Sykes | 23 | 23 | 22 | 1 | 1 | G |
| 2887 | Chatchapong Nasa | 23 | 23 | 22 | 1 | 1 | G |
| 2888 | Leone Crowley | 20 | 20 | 20 | 0 | 0 | clean |
| 3071 | Mahmoud El Hareedy | 16 | 16 | 16 | 0 | 0 | clean |
| 3151 | Liu Wenwei | 18 | 18 | 16 | 2 | 2 | G |
| 3192 | Michał Szubarczyk | 17 | 17 | 16 | 1 | 1 | G |
| 3461 | Wang Xinbo | 31 | 31 | 30 | 1 | 1 | G |
| 3528 | Michael Larkov | 17 | 17 | 17 | 0 | 0 | clean |
| 3534 | Artemijs Zizins | 28 | 28 | 28 | 0 | 0 | clean |
| 3832 | Sahil Nayyar | 17 | 17 | 16 | 1 | 1 | G |
| 4148 | Lan Yuhao | 18 | 18 | 18 | 0 | 0 | clean |
| 4199 | Liu Yang | 16 | 16 | 15 | 1 | 1 | G |
| 4223 | Mina Awad | 8 | 8 | 8 | 0 | 0 | clean |

### 2.3 缺口最大的球员

| 球员 | old | new | missing | extra | 示例 missing | 示例 extra |
|---|---:|---:|---:|---:|---|---|
| 946 Zhao Xintong | 33 | 48 | 1 | 16 | `snooker-e2547-r10-p48-p946@snooker-calendar` | `snooker-e2547-r8-p58-p946@snooker-calendar` |
| 546 Gary Wilson | 22 | 33 | 2 | 13 | `snooker-e2763-r8-p376-p546@snooker-calendar` | `snooker-e2547-r8-p546-p4199@snooker-calendar` |
| 1485 Onyee Ng | 41 | 36 | 7 | 2 | `snooker-e2642-r13-p1485-p2132@snooker-calendar` | `snooker-e2642-r15-p175-p1485@snooker-calendar` |
| 2616 Bai Yulu | 34 | 31 | 5 | 2 | `snooker-e2759-r1-p37-p2616@snooker-calendar` | `snooker-e2759-r1-p1417-p2616@snooker-calendar` |
| 175 Reanne Evans | 48 | 45 | 5 | 2 | `snooker-e2642-r14-p175-p1485@snooker-calendar` | `snooker-e2642-r15-p175-p1485@snooker-calendar` |
| 906 Zhou Yuelong | 31 | 33 | 2 | 4 | `snooker-e2763-r8-p376-p906@snooker-calendar` | `snooker-e2574-r7-p20-p906@snooker-calendar` |
| 202 Mark Allen | 10 | 14 | 1 | 5 | `snooker-e2574-r7-p92-p202@snooker-calendar` | `snooker-e2759-r1-p202-p2379@snooker-calendar` |
| 87 Ian Burns | 22 | 20 | 4 | 2 | `snooker-e2574-r7-p48-p87@snooker-calendar` | `snooker-e2574-r7-p87-p946@snooker-calendar` |
| 239 Alexander Ursenbacher | 16 | 15 | 3 | 2 | `snooker-e2759-r1-p239-p448@snooker-calendar` | `snooker-e2759-r1-p239-p546@snooker-calendar` |
| 3151 Liu Wenwei | 18 | 18 | 2 | 2 | `snooker-e2771-r1-p3151-p3182@snooker-calendar` | `snooker-e2771-r1-p4-p3151@snooker-calendar` |
| 2778 Liam Pullen | 21 | 21 | 2 | 2 | `snooker-e2759-r2-p741-p2778@snooker-calendar` | `snooker-e2759-r1-p1485-p2778@snooker-calendar` |
| 2066 Ishpreet Chadha | 21 | 21 | 2 | 2 | `snooker-e2767-r1-p26-p2066@snooker-calendar` | `snooker-e2767-r1-p906-p2066@snooker-calendar` |

### 2.4 对 `docs/MIGRATION.md` 实测表的修正

`MIGRATION.md` 的 2026-12-04 表把 player 946 的 16 写成“旧有但新缺”，这与本次审计不一致：

| 球员 | 旧 VEVENT | 新可派生 | 交集 | 旧有但新缺（missing） | 新有但旧无（extra） |
|---|---:|---:|---:|---:|---:|
| 1 | 31 | 31 | 31 | 0 | 0 |
| 5 | 18 | 16 | 16 | 2（TBD） | 0 |
| 946 | 33 | 48 | 32 | **1** | **16** |

player 946 的 16 不是“新快照缺了 16 场”，而是“新快照多出 16 个 alias 替换后的 UID”；旧 feed 只少了 1 个 `e2547-r10-p48-p946`。这 16 个 extra 会在切换时变成“新增事件”，同时旧 UID 被删除——这正是要避免的删除/新增风暴。

---

## 3. 缺口类型与根因

| missing 类型 | 次数 | 去重 | 含义 |
|---|---:|---:|---|
| `alias_collapse` | 12 | 12 | 旧 UID 两端被别名映射到同一 canonical ID，快照按 `p1==p2` 丢弃 |
| `snapshot_id_remap` | 51 | 51 | 同一时间/比分的位置上，快照把非 Top128 对手替换成另一个 Top128 ID |
| `snapshot_missing` | 19 | 18 | 快照里根本没有这场比赛（有 1 场双方都是 Top128，见正文） |
| `snapshot_other_match` | 3 | 3 | 同时间/比分位置上有另一场无关比赛，旧事件仍消失 |
| `tbd_placeholder` | 2 | 2 | 旧 feed 的 TBD 占位 VEVENT；快照没有对应行 |
| `event_missing` | 16 | 16 | 旧 feed 有、快照完全没有该 event（16 场全是 German Masters TBD） |
| **合计** | **103** | **102** | |

| extra 类型 | 次数 | 去重 | 含义 |
|---|---:|---:|---|
| `alias_substitution` | 94 | 47 | 快照多出的 UID；全部可在旧 feed 找到同时间/同比分、仅换了一个球员的对应事件 |
| **合计** | **94** | **47** | |

### 3.1 TBD 占位：18 次 missing

- 16 次来自 **German Masters（event 2763）**：旧 feed 里是 `TBD vs 球员` / `球员 vs TBD` 的 Round 2 占位，UID 形如 `e2763-r8-p{player}-p376`。快照完全没有 event 2763（只有 TBD，没有可导入的真实比赛），所以整个 event 缺失。
- 2 次来自 **UK Championship（event 2561）Quarterfinals**：`e2561-r13-p5-p376` 与 `e2561-r13-p97-p376`；event 存在，但快照没有 TBD 行。

这不是“两个非 Top128 球员”的覆盖问题，而是 **TBD 行被快照丢弃**。旧订阅者客户端里这 18 个占位事件会消失。兼容发布必须做一个产品决定：

1. 继续合成旧 UID 的 TBD 占位（推荐；客户端无删除感）；或
2. 接受删除并在切换前通知用户；或
3. 等 TBD 落位后再切换该部分。

### 3.2 根因：UID 的球员 ID 是有序的，DESCRIPTION 的球员顺序不是

旧 `_stable_uid` 对球员 ID 做了 `sorted()`，所以 UID 里的 `p{low}-p{high}` 是**按 ID 排序**的；但旧 `DESCRIPTION` 的 `Player 1/Player 2` 保持比赛的真实先后顺序。`almanac/import_prod.py::parse_ics` 从 UID 取 ID（审计时 `parse_ics` 内 188-189 行），却从 DESCRIPTION 取姓名（审计时 238-239 行），两者在约 40% 的比赛里顺序相反。

量化（本次 127 个旧 feed、2,846 场双方 ID 都在 Top128 名单中的比赛）：

- DESCRIPTION Player 1 = 低 ID：1,700 场；
- DESCRIPTION Player 1 = 高 ID：**1,146 场（40.3%）**。

随后 `build_snapshot` 的 `ensure_player`（审计时 318 行起）用**规范化姓名**把未知 ID 合并到已有 Top128 ID。例如：

- 旧 `e2547-r8-p48-p58`（Mark Joyce vs Jordan Brown）→ 48 的“幽灵姓名”被建成 Zhao Xintong → `ensure_player(48, "Zhao Xintong")` 合并到 946；
- 旧 `e2762-r8-p32-p448`（Daniel Wells vs Duane Jones）→ 448 → 546（Gary Wilson）；
- 旧 `e2759-r2-p92-p1261`（Long Zehuang vs Robert Milkins）→ 92 → 202（Mark Allen）；
- 旧 `e2574-r7-p20-p26`（Allan Taylor vs Jimmy White）→ 26 → 906（Zhou Yuelong）。

本次审计反推出来的 alias 映射（仅用于解释，不写回数据）：

| 旧 ID | 快照 ID | alias 目标姓名 | remap missing | collapse missing | 合计 |
|---:|---:|---|---:|---:|---:|
| 48 | 946 | Zhao Xintong | 16 | 1 | 17 |
| 448 | 546 | Gary Wilson | 15 | 1 | 16 |
| 26 | 906 | Zhou Yuelong | 6 | 1 | 7 |
| 92 | 202 | Mark Allen | 5 | 1 | 6 |
| 1829 | 175 | Reanne Evans | 2 | 2 | 4 |
| 37 | 1417 | Fan Zhengyi | 2 | 1 | 3 |
| 163 | 1383 | He Guoqiang | 1 | 1 | 2 |
| 621 | 2066 | Ishpreet Chadha | 1 | 1 | 2 |
| 741 | 2778 | Liam Pullen | 1 | 1 | 2 |
| 936 | 1889 | Iulian Boiko | 1 | 1 | 2 |
| 3182 | 4 | Marco Fu | 1 | 1 | 2 |
| | | **合计** | **51** | **12** | **63** |

后果分两类：

- **alias remap（51 次 missing + 94 次 extra）**：对手被替换成 alias 目标，旧 UID 消失、新 UID 出现；94 次 extra 去重后 47 个 UID，每个在双方 feed 各出现一次。51 个 remap missing 中有 47 个正好对应这 47 个 extra；其余 4 个的 alias 目标 UID 在旧 feed 中已经存在（旧 feed 同时携带旧行和当前行），所以只表现为 missing，不再产生 extra。
- **alias collapse（12 次 missing）**：映射后两端变成同一个 ID，`build_snapshot` 的 `p1 == p2` 保护直接丢弃该场。例：
  - `e2574-r7-p92-p202`（Mark Allen vs Robert Milkins）→ `[202, 202]`；
  - `e2814-r19-p26-p906`（Zhou Yuelong vs Allan Taylor）→ `[906, 906]`；
  - `e2815-r19-p448-p546`（Gary Wilson vs Duane Jones）→ `[546, 546]`。

这解释了为什么 player 946 的 16 个 extra 都带 `p946`，而旧 feed 里对应的是 `p48`；也解释了 player 546 的 13 个 extra。**这不是 Top128 覆盖不足，而是快照导入的 ID/姓名错配。**

### 3.3 快照确实没有的比赛：19 次 missing

排除 alias/TBD 后，仍缺失的 19 次（18 个唯一 UID）：

- 17 次是“一个 Top128 + 一个非 Top128 对手”，快照没有对应行（例如 `e2803-r19-p87-p143`、`e2862-r13-p2121-p2616`）；
- 1 个唯一 UID 出现 2 次：`e2642-r14-p175-p1485`（Reanne Evans vs Onyee Ng，Australian Women's Open 半决赛），双方都是 Top128，快照仍没有——这是最明确的“数据不一致”案例。

这类缺口不能靠“Top128 已覆盖”解释：Top128 球员自己的 feed 里明明有这场；可能是导入时缓存/抓取批次不同、旧 feed 过期或 reconcile 逻辑丢失。需要 Phase 1 全量取数或重新抓取后复跑。

另有 3 次 `snapshot_other_match`：同 event/round、同时间/比分的位置上有另一场无关比赛，旧事件仍消失（例如 `e2755-r16-p22-p1705`）。这类需要按 event/round 做人工/全量对账。

### 3.4 Top128 覆盖到底影响了什么？

本次 **没有出现 `non_top128_pair` 类型的 missing**。原因很直接：每个旧 feed 都属于一个 Top128 球员，所以旧 feed 中的每场比赛至少有一端是 Top128；只要解析正确，快照都“有机会”看到它。当前 103 次 missing 中没有一场是“双方都非 Top128、所以旧 feed 也没有”的情况。

Top128 覆盖的真实限制是**前瞻性的**：如果一场比赛双方都不在 Top128，旧 feed 也不会出现；新快照同样不会出现，因此不会破坏现有订阅，但会成为新站的覆盖缺口。要补齐它只能靠 Phase 1 全量取数，而不是继续抓 Top128 ICS。

因此：

- **当前缺口的主因：alias/ID 错配（63 次）+ TBD（18 次）+ 快照缺行/数据不一致（22 次）。**
- **Top128 覆盖对当前旧 UID 集合的直接影响：0 次。**

### 3.5 extra：94 次全部是 alias 替换

94 次 extra 去重后 47 个 UID；每一个都能在旧 feed 中找到“同 event/round、同开始时间、同比分、只换了一个球员 ID”的对应事件。它们不是新比赛、不是新增赛程，而是 alias remap 的另一面。分类结果：`alias_substitution=94`，`snapshot_only=0`，`old_feed_incomplete=0`。

这意味着：如果直接把快照按旧 UID 渲染出去，旧订阅者会看到 **47 个新 UID**（每个在双方日历里各一次），内容还是错的对手——比“新增真实比赛”严重得多。

### 3.6 旧 feed 本身也不完全一致

审计中能看到旧 feed 之间的漂移，例如：

- player 946 自己的旧 feed 没有 event 2774 的 UK Championship Qualifiers 行；
- player 1407 的旧 feed 有 `e2774-r3-p48-p1407`（Xu Si vs Mark Joyce），快照里对应的是 `e2774-r3-p946-p1407`（Zhao Xintong vs Xu Si）；
- 旧 feed 的 `DTSTAMP` 多为 2026-11-29，但不同球员的缓存/生成批次并不完全一致。

这带来两个结论：

1. 兼容层不能只信“某一个球员的旧 feed”；应以**全量旧 feed 的 UID 并集**做对账（本 CLI 已按球员逐个对比，聚合时再用跨 feed 证据）。
2. 修复 importer 后仍应重跑全部 128 个 feed，不能只抽查 player 1/5/946。

---

## 4. 兼容发布是否可行？能否进入 Phase 2？

### 4.1 结论

**按当前快照，不能进入 Phase 2 的“shadow diff = 0”门槛，更不能进入 Phase 3 灰度。**

- 直接发布会导致 63/127 个 feed 出现 UID 集合变化：删除 103 个旧事件（其中 63 个是 alias 造成、18 个是 TBD、22 个是快照缺行），新增 94 个 alias 幽灵 UID（47 个唯一）。
- 这与“客户端不出现删除风暴/重复事件”的目标直接冲突。
- 96.7% 的总体覆盖率具有误导性：任何单个受影响 feed 都可能是 100% 删除/新增，而不是“整体只差 3%”。

**可以做的：** 并行搭建 Phase 1（全量取数）和 Phase 2 的 shadow 生成器/对账工具；但不要把这些文件接到旧 URL，也不要把当前 diff 当作 Phase 2 的通过证据。

### 4.2 进入 Phase 2 门槛前必须完成的修复

1. **修 importer 的 ID/姓名映射**（本报告不修，按要求不改现有 build/ICS 行为）：
   - 用旧 feed 的 owner `source_player_id` 判定 UID 中哪个 ID 是 owner，另一个是对手；或
   - 用 DESCRIPTION 姓名反查双方 ID，但必须结合 owner 校验，不能按位置直接配对；
   - 重新评估 `ensure_player` 的按姓名 alias：非 Top128 的未知 ID 不应仅因同名就合并到 Top128 ID；至少要有强证据（同一场比赛双方 ID 对不上、或上游明确别名）。
2. **或直接走 Phase 1 全量取数**：从 snooker.org 取 events/matches/players/rounds/rankings，用权威 PlayerID，不再从 ICS 文本反推 ID。2 req/min 全局单写者，旧 scheduler 暂停/错峰。
3. **重跑本审计**，目标：
   - `missing = 0`，或仅剩一份显式 allowlist（TBD 占位）；
   - `extra = 0`，或只有真实新增比赛且能逐条解释；
   - 每个 feed 的 `intersection == old`（非 TBD 部分）；
   - alias map 为空，或每个映射都有上游证据。
4. **补内容/SEQUENCE 审计**：UID 集合相同不代表 SUMMARY/DESCRIPTION/DTSTART/STATUS 相同；旧订阅者还会看内容变化和 SEQUENCE 单调。需要从旧 `ics_event_state` 或旧 ICS 的 UID→SEQUENCE 建立基线，新状态从 `max(old+1, now_timestamp)` 起步。
5. **TBD 决策**：18 个占位事件是保留（推荐，合成旧 UID）还是接受删除；event 2763 的 event/round 元数据可从旧 feed 保留。
6. **客户端验证**：Apple/Google/Outlook 各导入至少 1 个受影响球员（建议 946、546、175/1485），验证无重复、无删除风暴、日期/比分/TBD 与旧 feed 一致、SEQUENCE 单调；连续 3 天 shadow diff 为 0 或只有可解释新增。

### 4.3 建议的下一步顺序

| 顺序 | 动作 | 门槛/产出 |
|---:|---|---|
| 1 | 修 `import_prod.parse_ics` 的 owner/ID/姓名映射，收紧 alias | 单测覆盖 40.3% 反序案例；不再产生 `p48→946` 这类 phantom alias |
| 2 | 重新生成 fixture（或 Phase 1 全量快照） | 新 blob + hash |
| 3 | 重跑 `python -m almanac.compat --players all` | missing/extra 只剩可解释项；alias map 为空或极小 |
| 4 | 内容/SEQUENCE 影子对比 | UID 交集内字段 diff = 0；SEQUENCE 单调 |
| 5 | staging 兼容 ICS + 3 客户端 | 无删除/重复；3 天 shadow |
| 6 | nginx 单球员灰度 | 可一行回滚；旧服务只读保留 |

---

## 5. 风险清单

| 风险 | 影响 | 缓解 |
|---|---|---|
| 当前快照 alias 错配 | 删除 + 幽灵新增；错误对手姓名 | 先修 importer；本报告作为回归基线 |
| 96.7% 覆盖率误判 | 单 feed 可能全量变化 | 以“每个 feed 的 missing/extra”为门槛，不看总体百分比 |
| TBD 行被丢弃 | 18 个旧事件删除 | 合成 TBD 占位或显式产品决策 |
| 旧 feed 自身漂移/18 504 | 审计基准不稳定；切换后行为不可预测 | 全量并集 + 重抓；18 单独确认 |
| 内容差异未审 | UID 相同但摘要/时间/状态变化，客户端仍会改动 | Phase 2 前补 content fingerprint |
| SEQUENCE 未建 | 客户端可能不刷新或重复提示 | 迁移旧 state；从 max(old+1, now) 起步 |
| 同轮同对两次 | 旧 UID 不含 match number，可能重复/冲突 | 生成器加重复 UID 检测；必要时单独设计兼容例外 |
| fixture 持续变化 | 报告数字过期 | 报告 pin blob hash；每次重建后重跑 |
| 误操作旧服务 | 违反只读约束 | 本模块只 GET；无写方法；不部署 |

---

## 6. 本阶段没有做什么

- 没有调用 snooker.org；没有改服务器/nginx/旧项目；没有部署。
- 没有改 `almanac/build.py`、`almanac/ics.py`、fixture 或现有测试。
- 没有实现兼容 ICS 生成器/SEQUENCE/nginx 切换；这些属于 Phase 2/3。
- 没有修复 importer；根因和修复建议已记录，等待单独变更。

---

## 附录 A：逐球员缺口明细

<details>
<summary>展开 63 个有缺口球员的 missing/extra UID</summary>

### 4 Marco Fu

- old=27 new=27 intersection=25 missing=2 extra=2
- missing:
  - `snooker-e2768-r3-p4-p3182@snooker-calendar` (alias_collapse; 2026-09-28; Dong, Zihao vs Marco Fu | 1 - 5 | Shenzhen Open Qualifiers | Qual Round 3)
  - `snooker-e2839-r19-p4-p48@snooker-calendar` (snapshot_id_remap; 2026-07-13; Marco Fu vs Mark Joyce | 3 - 0 | Championship League Stage Two Group F | Round-Robin)
- extra:
  - `snooker-e2771-r1-p4-p3151@snooker-calendar` (alias_substitution; 2026-10-31; International Championship Qualifiers / Qual Round 1)
  - `snooker-e2839-r19-p4-p946@snooker-calendar` (alias_substitution; 2026-07-13; Championship League Stage Two Group F / Round-Robin)

### 5 Ronnie O'Sullivan

- old=18 new=16 intersection=16 missing=2 extra=0
- missing:
  - `snooker-e2561-r13-p5-p376@snooker-calendar` (tbd_placeholder; 2026-12-04; TBD   vs Ronnie O'Sullivan | 0 - 0 | UK Championship | Quarterfinals)
  - `snooker-e2801-r13-p5-p170@snooker-calendar` (snapshot_missing; 2026-12-27; Ken Doherty vs Ronnie O'Sullivan | 0 - 0 | British Seniors Open | Quarterfinals)

### 19 Ben Woollaston

- old=18 new=18 intersection=17 missing=1 extra=1
- missing:
  - `snooker-e2774-r2-p19-p48@snooker-calendar` (snapshot_id_remap; 2026-11-23; Ben Woollaston vs Mark Joyce | 5 - 6 | UK Championship Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2774-r2-p19-p946@snooker-calendar` (alias_substitution; 2026-11-23; UK Championship Qualifiers / Qual Round 2)

### 20 Jimmy White

- old=21 new=20 intersection=19 missing=2 extra=1
- missing:
  - `snooker-e2574-r7-p20-p26@snooker-calendar` (snapshot_id_remap; 2026-12-09; Allan Taylor vs Jimmy White | 0 - 0 | Shoot Out | Round 1)
  - `snooker-e2763-r8-p20-p376@snooker-calendar` (event_missing; 2027-01-26; Jimmy White vs TBD   | 0 - 0 | German Masters | Round 2)
- extra:
  - `snooker-e2574-r7-p20-p906@snooker-calendar` (alias_substitution; 2026-12-09; Shoot Out / Round 1)

### 22 Anthony McGill

- old=26 new=24 intersection=24 missing=2 extra=0
- missing:
  - `snooker-e2755-r16-p22-p1705@snooker-calendar` (snapshot_other_match; 2026-08-08; Wu, Shengguang vs Anthony McGill | 0 - 6 | China Open | Wild Card Round)
  - `snooker-e2763-r8-p22-p376@snooker-calendar` (event_missing; 2027-01-27; Anthony McGill vs TBD   | 0 - 0 | German Masters | Round 2)

### 25 Andrew Higginson

- old=20 new=20 intersection=19 missing=1 extra=1
- missing:
  - `snooker-e2774-r1-p25-p163@snooker-calendar` (snapshot_id_remap; 2026-11-21; Andrew Higginson vs Farakh Ajaib | 5 - 6 | UK Championship Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2774-r1-p25-p1383@snooker-calendar` (alias_substitution; 2026-11-21; UK Championship Qualifiers / Qual Round 1)

### 30 Stuart Bingham

- old=24 new=23 intersection=22 missing=2 extra=1
- missing:
  - `snooker-e2763-r8-p30-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs Stuart Bingham | 0 - 0 | German Masters | Round 2)
  - `snooker-e2812-r19-p30-p48@snooker-calendar` (snapshot_id_remap; 2026-07-06; Stuart Bingham vs Mark Joyce | 1 - 3 | Championship League Stage One Group 11 | Round-Robin)
- extra:
  - `snooker-e2812-r19-p30-p946@snooker-calendar` (alias_substitution; 2026-07-06; Championship League Stage One Group 11 / Round-Robin)

### 32 Daniel Wells

- old=30 new=29 intersection=28 missing=2 extra=1
- missing:
  - `snooker-e2762-r8-p32-p448@snooker-calendar` (snapshot_id_remap; 2026-11-01; Daniel Wells vs Duane Jones | 6 - 5 | International Championship | Round 2)
  - `snooker-e2763-r8-p32-p376@snooker-calendar` (event_missing; 2027-01-26; TBD   vs Daniel Wells | 0 - 0 | German Masters | Round 2)
- extra:
  - `snooker-e2762-r8-p32-p546@snooker-calendar` (alias_substitution; 2026-11-01; International Championship / Round 2)

### 47 Matthew Selt

- old=26 new=26 intersection=25 missing=1 extra=1
- missing:
  - `snooker-e2769-r2-p47-p448@snooker-calendar` (snapshot_id_remap; 2026-07-26; Matthew Selt vs Duane Jones | 4 - 3 | English Open Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2769-r2-p47-p546@snooker-calendar` (alias_substitution; 2026-07-26; English Open Qualifiers / Qual Round 2)

### 58 Jordan Brown

- old=25 new=25 intersection=23 missing=2 extra=2
- missing:
  - `snooker-e2547-r8-p48-p58@snooker-calendar` (snapshot_id_remap; 2026-09-01; Mark Joyce vs Jordan Brown | 4 - 0 | British Open | Round 2)
  - `snooker-e2812-r19-p48-p58@snooker-calendar` (snapshot_id_remap; 2026-07-06; Jordan Brown vs Mark Joyce | 0 - 3 | Championship League Stage One Group 11 | Round-Robin)
- extra:
  - `snooker-e2547-r8-p58-p946@snooker-calendar` (alias_substitution; 2026-09-01; British Open / Round 2)
  - `snooker-e2812-r19-p58-p946@snooker-calendar` (alias_substitution; 2026-07-06; Championship League Stage One Group 11 / Round-Robin)

### 67 David Grace

- old=29 new=28 intersection=28 missing=1 extra=0
- missing:
  - `snooker-e2763-r8-p67-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs David Grace | 0 - 0 | German Masters | Round 2)

### 81 Zhang Anda

- old=35 new=34 intersection=34 missing=1 extra=0
- missing:
  - `snooker-e2763-r8-p81-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs Zhang, Anda | 0 - 0 | German Masters | Round 2)

### 85 Jack Lisowski

- old=28 new=27 intersection=26 missing=2 extra=1
- missing:
  - `snooker-e2763-r8-p85-p376@snooker-calendar` (event_missing; 2027-01-26; Jack Lisowski vs TBD   | 0 - 0 | German Masters | Round 2)
  - `snooker-e2774-r4-p48-p85@snooker-calendar` (snapshot_id_remap; 2026-11-26; Jack Lisowski vs Mark Joyce | 6 - 4 | UK Championship Qualifiers | Qual Round 4)
- extra:
  - `snooker-e2774-r4-p85-p946@snooker-calendar` (alias_substitution; 2026-11-26; UK Championship Qualifiers / Qual Round 4)

### 87 Ian Burns

- old=22 new=20 intersection=18 missing=4 extra=2
- missing:
  - `snooker-e2574-r7-p48-p87@snooker-calendar` (snapshot_id_remap; 2026-12-09; Mark Joyce vs Ian Burns | 0 - 0 | Shoot Out | Round 1)
  - `snooker-e2769-r1-p87-p448@snooker-calendar` (snapshot_id_remap; 2026-07-22; Ian Burns vs Duane Jones | 0 - 0 | English Open Qualifiers | Qual Round 1)
  - `snooker-e2803-r19-p79-p87@snooker-calendar` (snapshot_missing; 2026-06-23; Ian Burns vs Jamie O'Neill | 3 - 0 | Championship League Stage One Group 2 | Round-Robin)
  - `snooker-e2803-r19-p87-p143@snooker-calendar` (snapshot_missing; 2026-06-23; Ian Burns vs Jeff Cundy | 3 - 0 | Championship League Stage One Group 2 | Round-Robin)
- extra:
  - `snooker-e2574-r7-p87-p946@snooker-calendar` (alias_substitution; 2026-12-09; Shoot Out / Round 1)
  - `snooker-e2769-r1-p87-p546@snooker-calendar` (alias_substitution; 2026-07-22; English Open Qualifiers / Qual Round 1)

### 90 Jak Jones

- old=36 new=36 intersection=35 missing=1 extra=1
- missing:
  - `snooker-e2839-r19-p48-p90@snooker-calendar` (snapshot_id_remap; 2026-07-13; Jak Jones vs Mark Joyce | 2 - 2 | Championship League Stage Two Group F | Round-Robin)
- extra:
  - `snooker-e2839-r19-p90-p946@snooker-calendar` (alias_substitution; 2026-07-13; Championship League Stage Two Group F / Round-Robin)

### 97 Shaun Murphy

- old=30 new=29 intersection=29 missing=1 extra=0
- missing:
  - `snooker-e2561-r13-p97-p376@snooker-calendar` (tbd_placeholder; 2026-12-04; Shaun Murphy vs TBD   | 0 - 0 | UK Championship | Quarterfinals)

### 101 Luca Brecel

- old=26 new=25 intersection=25 missing=1 extra=0
- missing:
  - `snooker-e2763-r8-p101-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs Luca Brecel | 0 - 0 | German Masters | Round 2)

### 109 Sam Craigie

- old=27 new=26 intersection=26 missing=1 extra=0
- missing:
  - `snooker-e2768-r3-p109-p5242@snooker-calendar` (snapshot_missing; 2026-09-28; Su, Jinxiong vs Sam Craigie | 2 - 5 | Shenzhen Open Qualifiers | Qual Round 3)

### 118 David Gilbert

- old=35 new=34 intersection=34 missing=1 extra=0
- missing:
  - `snooker-e2763-r8-p118-p376@snooker-calendar` (event_missing; 2027-01-27; TBD   vs David Gilbert | 0 - 0 | German Masters | Round 2)

### 125 Michael Holt

- old=28 new=28 intersection=27 missing=1 extra=1
- missing:
  - `snooker-e2759-r2-p48-p125@snooker-calendar` (snapshot_id_remap; 2026-06-11; Michael Holt vs Mark Joyce | 6 - 1 | China Open Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2759-r2-p125-p946@snooker-calendar` (alias_substitution; 2026-06-11; China Open Qualifiers / Qual Round 2)

### 175 Reanne Evans

- old=48 new=45 intersection=43 missing=5 extra=2
- missing:
  - `snooker-e2642-r14-p175-p1485@snooker-calendar` (snapshot_missing; 2026-10-19; Reanne Evans vs Onyee Ng | 3 - 4 | Australian Women's Open | Semifinals)
  - `snooker-e2872-r13-p175-p4139@snooker-calendar` (snapshot_missing; 2026-11-29; Narucha Phoemphul vs Reanne Evans | 0 - 3 | Irish Women's Open | Quarterfinals)
  - `snooker-e2872-r15-p175-p1829@snooker-calendar` (alias_collapse; 2026-11-29; Reanne Evans vs Mink Nutcharut | 0 - 4 | Irish Women's Open | Final)
  - `snooker-e2872-r7-p175-p2171@snooker-calendar` (snapshot_missing; 2026-11-28; Ho, Yee Ki vs Reanne Evans | 1 - 3 | Irish Women's Open | Round 1)
  - `snooker-e2873-r15-p175-p1829@snooker-calendar` (alias_collapse; 2026-10-27; Mink Nutcharut vs Reanne Evans | 0 - 5 | Women's Snooker Open | Final)
- extra:
  - `snooker-e2642-r15-p175-p1485@snooker-calendar` (alias_substitution; 2026-10-20; Australian Women's Open / Final)
  - `snooker-e2872-r14-p175-p2616@snooker-calendar` (alias_substitution; 2026-11-29; Irish Women's Open / Semifinals)

### 202 Mark Allen

- old=10 new=14 intersection=9 missing=1 extra=5
- missing:
  - `snooker-e2574-r7-p92-p202@snooker-calendar` (alias_collapse; 2026-12-09; Mark Allen vs Robert Milkins | 0 - 0 | Shoot Out | Round 1)
- extra:
  - `snooker-e2759-r1-p202-p2379@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)
  - `snooker-e2759-r2-p202-p1261@snooker-calendar` (alias_substitution; 2026-06-12; China Open Qualifiers / Qual Round 2)
  - `snooker-e2810-r19-p202-p2778@snooker-calendar` (alias_substitution; 2026-06-30; Championship League Stage One Group 9 / Round-Robin)
  - `snooker-e2810-r19-p202-p3151@snooker-calendar` (alias_substitution; 2026-06-30; Championship League Stage One Group 9 / Round-Robin)
  - `snooker-e2810-r19-p202-p608@snooker-calendar` (alias_substitution; 2026-06-30; Championship League Stage One Group 9 / Round-Robin)

### 208 Noppon Saengkham

- old=28 new=28 intersection=27 missing=1 extra=1
- missing:
  - `snooker-e2758-r3-p208-p448@snooker-calendar` (snapshot_id_remap; 2026-06-17; Noppon Saengkham vs Duane Jones | 5 - 2 | Wuhan Open Qualifiers | Qual Round 3)
- extra:
  - `snooker-e2758-r3-p208-p546@snooker-calendar` (alias_substitution; 2026-06-17; Wuhan Open Qualifiers / Qual Round 3)

### 216 Thanawat Tirapongpaiboon

- old=24 new=24 intersection=23 missing=1 extra=1
- missing:
  - `snooker-e2771-r2-p216-p448@snooker-calendar` (snapshot_id_remap; 2026-09-19; Duane Jones vs Thanawat Tirapongpaiboon | 6 - 3 | International Championship Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2771-r2-p216-p546@snooker-calendar` (alias_substitution; 2026-09-19; International Championship Qualifiers / Qual Round 2)

### 224 Ding Junhui

- old=24 new=23 intersection=23 missing=1 extra=0
- missing:
  - `snooker-e2763-r8-p224-p376@snooker-calendar` (event_missing; 2027-01-27; Ding, Junhui vs TBD   | 0 - 0 | German Masters | Round 2)

### 239 Alexander Ursenbacher

- old=16 new=15 intersection=13 missing=3 extra=2
- missing:
  - `snooker-e2759-r1-p239-p448@snooker-calendar` (snapshot_id_remap; 2026-06-11; Alexander Ursenbacher vs Duane Jones | 5 - 6 | China Open Qualifiers | Qual Round 1)
  - `snooker-e2767-r1-p239-p448@snooker-calendar` (snapshot_id_remap; 2026-07-24; Alexander Ursenbacher vs Duane Jones | 0 - 4 | British Open Qualifiers | Qual Round 1)
  - `snooker-e2815-r19-p239-p448@snooker-calendar` (snapshot_id_remap; 2026-06-26; Alexander Ursenbacher vs Duane Jones | 2 - 2 | Championship League Stage One Group 14 | Round-Robin)
- extra:
  - `snooker-e2759-r1-p239-p546@snooker-calendar` (alias_substitution; 2026-06-11; China Open Qualifiers / Qual Round 1)
  - `snooker-e2767-r1-p239-p546@snooker-calendar` (alias_substitution; 2026-07-24; British Open Qualifiers / Qual Round 1)

### 546 Gary Wilson

- old=22 new=33 intersection=20 missing=2 extra=13
- missing:
  - `snooker-e2763-r8-p376-p546@snooker-calendar` (event_missing; 2027-01-27; Gary Wilson vs TBD   | 0 - 0 | German Masters | Round 2)
  - `snooker-e2815-r19-p448-p546@snooker-calendar` (alias_collapse; 2026-06-26; Gary Wilson vs Duane Jones | 3 - 1 | Championship League Stage One Group 14 | Round-Robin)
- extra:
  - `snooker-e2547-r8-p546-p4199@snooker-calendar` (alias_substitution; 2026-09-01; British Open / Round 2)
  - `snooker-e2547-r9-p546-p905@snooker-calendar` (alias_substitution; 2026-09-02; British Open / Round 3)
  - `snooker-e2574-r7-p546-p1231@snooker-calendar` (alias_substitution; 2026-12-09; Shoot Out / Round 1)
  - `snooker-e2758-r1-p546-p2628@snooker-calendar` (alias_substitution; 2026-06-15; Wuhan Open Qualifiers / Qual Round 1)
  - `snooker-e2758-r2-p546-p3192@snooker-calendar` (alias_substitution; 2026-06-16; Wuhan Open Qualifiers / Qual Round 2)
  - `snooker-e2758-r3-p208-p546@snooker-calendar` (alias_substitution; 2026-06-17; Wuhan Open Qualifiers / Qual Round 3)
  - `snooker-e2759-r1-p239-p546@snooker-calendar` (alias_substitution; 2026-06-11; China Open Qualifiers / Qual Round 1)
  - `snooker-e2759-r2-p546-p2320@snooker-calendar` (alias_substitution; 2026-06-12; China Open Qualifiers / Qual Round 2)
  - `snooker-e2762-r8-p32-p546@snooker-calendar` (alias_substitution; 2026-11-01; International Championship / Round 2)
  - `snooker-e2767-r1-p239-p546@snooker-calendar` (alias_substitution; 2026-07-24; British Open Qualifiers / Qual Round 1)
  - `snooker-e2769-r1-p87-p546@snooker-calendar` (alias_substitution; 2026-07-22; English Open Qualifiers / Qual Round 1)
  - `snooker-e2769-r2-p47-p546@snooker-calendar` (alias_substitution; 2026-07-26; English Open Qualifiers / Qual Round 2)
  - `snooker-e2771-r2-p216-p546@snooker-calendar` (alias_substitution; 2026-09-19; International Championship Qualifiers / Qual Round 2)

### 605 Steven Hallworth

- old=24 new=22 intersection=22 missing=2 extra=0
- missing:
  - `snooker-e2803-r19-p143-p605@snooker-calendar` (snapshot_missing; 2026-06-23; Steven Hallworth vs Jeff Cundy | 3 - 1 | Championship League Stage One Group 2 | Round-Robin)
  - `snooker-e2803-r19-p79-p605@snooker-calendar` (snapshot_missing; 2026-06-23; Steven Hallworth vs Jamie O'Neill | 0 - 3 | Championship League Stage One Group 2 | Round-Robin)

### 608 Elliot Slessor

- old=29 new=28 intersection=27 missing=2 extra=1
- missing:
  - `snooker-e2763-r8-p376-p608@snooker-calendar` (event_missing; 2027-01-27; TBD   vs Elliot Slessor | 0 - 0 | German Masters | Round 2)
  - `snooker-e2810-r19-p92-p608@snooker-calendar` (snapshot_id_remap; 2026-06-30; Elliot Slessor vs Robert Milkins | 3 - 1 | Championship League Stage One Group 9 | Round-Robin)
- extra:
  - `snooker-e2810-r19-p202-p608@snooker-calendar` (alias_substitution; 2026-06-30; Championship League Stage One Group 9 / Round-Robin)

### 680 Mateusz Baranowski

- old=23 new=23 intersection=21 missing=2 extra=2
- missing:
  - `snooker-e2767-r1-p48-p680@snooker-calendar` (snapshot_id_remap; 2026-08-31; Mark Joyce vs Mateusz Baranowski | 4 - 1 | British Open Qualifiers | Qual Round 1)
  - `snooker-e2812-r19-p48-p680@snooker-calendar` (snapshot_id_remap; 2026-07-06; Mateusz Baranowski vs Mark Joyce | 3 - 1 | Championship League Stage One Group 11 | Round-Robin)
- extra:
  - `snooker-e2767-r1-p680-p946@snooker-calendar` (alias_substitution; 2026-08-31; British Open Qualifiers / Qual Round 1)
  - `snooker-e2812-r19-p680-p946@snooker-calendar` (alias_substitution; 2026-07-06; Championship League Stage One Group 11 / Round-Robin)

### 905 Lyu Haotian

- old=26 new=25 intersection=24 missing=2 extra=1
- missing:
  - `snooker-e2547-r9-p448-p905@snooker-calendar` (snapshot_id_remap; 2026-09-02; Lyu, Haotian vs Duane Jones | 4 - 3 | British Open | Round 3)
  - `snooker-e2815-r19-p448-p905@snooker-calendar` (snapshot_id_remap; 2026-06-26; Lyu, Haotian vs Duane Jones | 2 - 2 | Championship League Stage One Group 14 | Round-Robin)
- extra:
  - `snooker-e2547-r9-p546-p905@snooker-calendar` (alias_substitution; 2026-09-02; British Open / Round 3)

### 906 Zhou Yuelong

- old=31 new=33 intersection=29 missing=2 extra=4
- missing:
  - `snooker-e2763-r8-p376-p906@snooker-calendar` (event_missing; 2027-01-27; Zhou, Yuelong vs TBD   | 0 - 0 | German Masters | Round 2)
  - `snooker-e2814-r19-p26-p906@snooker-calendar` (alias_collapse; 2026-07-06; Zhou, Yuelong vs Allan Taylor | 3 - 1 | Championship League Stage One Group 13 | Round-Robin)
- extra:
  - `snooker-e2574-r7-p20-p906@snooker-calendar` (alias_substitution; 2026-12-09; Shoot Out / Round 1)
  - `snooker-e2759-r1-p906-p1835@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)
  - `snooker-e2767-r1-p906-p2066@snooker-calendar` (alias_substitution; 2026-07-23; British Open Qualifiers / Qual Round 1)
  - `snooker-e2772-r1-p906-p2887@snooker-calendar` (alias_substitution; 2026-09-20; Scottish Open Qualifiers / Qual Round 1)

### 946 Zhao Xintong

- old=33 new=48 intersection=32 missing=1 extra=16
- missing:
  - `snooker-e2547-r10-p48-p946@snooker-calendar` (alias_collapse; 2026-09-03; Zhao, Xintong vs Mark Joyce | 4 - 2 | British Open | Round 4)
- extra:
  - `snooker-e2547-r8-p58-p946@snooker-calendar` (alias_substitution; 2026-09-01; British Open / Round 2)
  - `snooker-e2547-r9-p946-p1257@snooker-calendar` (alias_substitution; 2026-09-02; British Open / Round 3)
  - `snooker-e2574-r7-p87-p946@snooker-calendar` (alias_substitution; 2026-12-09; Shoot Out / Round 1)
  - `snooker-e2759-r1-p946-p3461@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)
  - `snooker-e2759-r2-p125-p946@snooker-calendar` (alias_substitution; 2026-06-11; China Open Qualifiers / Qual Round 2)
  - `snooker-e2767-r1-p680-p946@snooker-calendar` (alias_substitution; 2026-08-31; British Open Qualifiers / Qual Round 1)
  - `snooker-e2774-r1-p946-p3832@snooker-calendar` (alias_substitution; 2026-11-22; UK Championship Qualifiers / Qual Round 1)
  - `snooker-e2774-r2-p19-p946@snooker-calendar` (alias_substitution; 2026-11-23; UK Championship Qualifiers / Qual Round 2)
  - `snooker-e2774-r3-p946-p1407@snooker-calendar` (alias_substitution; 2026-11-24; UK Championship Qualifiers / Qual Round 3)
  - `snooker-e2774-r4-p85-p946@snooker-calendar` (alias_substitution; 2026-11-26; UK Championship Qualifiers / Qual Round 4)
  - `snooker-e2812-r19-p30-p946@snooker-calendar` (alias_substitution; 2026-07-06; Championship League Stage One Group 11 / Round-Robin)
  - `snooker-e2812-r19-p58-p946@snooker-calendar` (alias_substitution; 2026-07-06; Championship League Stage One Group 11 / Round-Robin)
  - `snooker-e2812-r19-p680-p946@snooker-calendar` (alias_substitution; 2026-07-06; Championship League Stage One Group 11 / Round-Robin)
  - `snooker-e2839-r19-p4-p946@snooker-calendar` (alias_substitution; 2026-07-13; Championship League Stage Two Group F / Round-Robin)
  - `snooker-e2839-r19-p90-p946@snooker-calendar` (alias_substitution; 2026-07-13; Championship League Stage Two Group F / Round-Robin)
  - `snooker-e2839-r19-p946-p1981@snooker-calendar` (alias_substitution; 2026-07-13; Championship League Stage Two Group F / Round-Robin)

### 1108 Yuan Sijun

- old=29 new=28 intersection=28 missing=1 extra=0
- missing:
  - `snooker-e2763-r8-p376-p1108@snooker-calendar` (event_missing; 2027-01-26; TBD   vs Yuan, Sijun | 0 - 0 | German Masters | Round 2)

### 1231 Zhao Hanyang

- old=20 new=20 intersection=19 missing=1 extra=1
- missing:
  - `snooker-e2574-r7-p448-p1231@snooker-calendar` (snapshot_id_remap; 2026-12-09; Duane Jones vs Zhao, Hanyang | 0 - 0 | Shoot Out | Round 1)
- extra:
  - `snooker-e2574-r7-p546-p1231@snooker-calendar` (alias_substitution; 2026-12-09; Shoot Out / Round 1)

### 1257 Pang Junxu

- old=31 new=31 intersection=30 missing=1 extra=1
- missing:
  - `snooker-e2547-r9-p48-p1257@snooker-calendar` (snapshot_id_remap; 2026-09-02; Pang, Junxu vs Mark Joyce | 0 - 4 | British Open | Round 3)
- extra:
  - `snooker-e2547-r9-p946-p1257@snooker-calendar` (alias_substitution; 2026-09-02; British Open / Round 3)

### 1261 Long Zehuang

- old=22 new=22 intersection=21 missing=1 extra=1
- missing:
  - `snooker-e2759-r2-p92-p1261@snooker-calendar` (snapshot_id_remap; 2026-06-12; Long, Zehuang vs Robert Milkins | 6 - 3 | China Open Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2759-r2-p202-p1261@snooker-calendar` (alias_substitution; 2026-06-12; China Open Qualifiers / Qual Round 2)

### 1323 Ashley Hugill

- old=22 new=21 intersection=21 missing=1 extra=0
- missing:
  - `snooker-e2774-r1-p1018-p1323@snooker-calendar` (snapshot_other_match; 2026-11-21; Ashley Hugill vs Aaron Busuttil | 6 - 4 | UK Championship Qualifiers | Qual Round 1)

### 1383 He Guoqiang

- old=25 new=25 intersection=24 missing=1 extra=1
- missing:
  - `snooker-e2774-r2-p163-p1383@snooker-calendar` (alias_collapse; 2026-11-22; He, Guoqiang vs Farakh Ajaib | 6 - 2 | UK Championship Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2774-r1-p25-p1383@snooker-calendar` (alias_substitution; 2026-11-21; UK Championship Qualifiers / Qual Round 1)

### 1407 Xu Si

- old=26 new=26 intersection=25 missing=1 extra=1
- missing:
  - `snooker-e2774-r3-p48-p1407@snooker-calendar` (snapshot_id_remap; 2026-11-24; Xu, Si vs Mark Joyce | 5 - 6 | UK Championship Qualifiers | Qual Round 3)
- extra:
  - `snooker-e2774-r3-p946-p1407@snooker-calendar` (alias_substitution; 2026-11-24; UK Championship Qualifiers / Qual Round 3)

### 1417 Fan Zhengyi

- old=34 new=34 intersection=32 missing=2 extra=2
- missing:
  - `snooker-e2759-r2-p37-p1417@snooker-calendar` (alias_collapse; 2026-06-12; Fan, Zhengyi vs Peter Lines | 6 - 4 | China Open Qualifiers | Qual Round 2)
  - `snooker-e2763-r8-p376-p1417@snooker-calendar` (event_missing; 2027-01-27; Fan, Zhengyi vs TBD   | 0 - 0 | German Masters | Round 2)
- extra:
  - `snooker-e2759-r1-p1417-p2616@snooker-calendar` (alias_substitution; 2026-06-11; China Open Qualifiers / Qual Round 1)
  - `snooker-e2774-r1-p1417-p2797@snooker-calendar` (alias_substitution; 2026-11-22; UK Championship Qualifiers / Qual Round 1)

### 1485 Onyee Ng

- old=41 new=36 intersection=34 missing=7 extra=2
- missing:
  - `snooker-e2642-r13-p1485-p2132@snooker-calendar` (snapshot_missing; 2026-10-19; Jessica Woods vs Onyee Ng | 1 - 3 | Australian Women's Open | Quarterfinals)
  - `snooker-e2642-r14-p175-p1485@snooker-calendar` (snapshot_missing; 2026-10-19; Reanne Evans vs Onyee Ng | 3 - 4 | Australian Women's Open | Semifinals)
  - `snooker-e2642-r15-p1485-p1829@snooker-calendar` (snapshot_id_remap; 2026-10-20; Mink Nutcharut vs Onyee Ng | 3 - 4 | Australian Women's Open | Final)
  - `snooker-e2642-r7-p1485-p2606@snooker-calendar` (snapshot_missing; 2026-10-18; Agnes Kimura vs Onyee Ng | 0 - 3 | Australian Women's Open | Round 1)
  - `snooker-e2759-r1-p741-p1485@snooker-calendar` (snapshot_id_remap; 2026-06-10; Onyee Ng vs Ryan Thomerson | 4 - 6 | China Open Qualifiers | Qual Round 1)
  - `snooker-e2862-r13-p1485-p1829@snooker-calendar` (snapshot_other_match; 2026-09-06; Onyee Ng vs Mink Nutcharut | 3 - 1 | UK Women's Championship | Quarterfinals)
  - `snooker-e2876-r19-p1485-p3519@snooker-calendar` (snapshot_missing; 2026-10-18; Kathy Blunden vs Onyee Ng | 0 - 2 | Australian Women's Open - Group C | Round-Robin)
- extra:
  - `snooker-e2642-r15-p175-p1485@snooker-calendar` (alias_substitution; 2026-10-20; Australian Women's Open / Final)
  - `snooker-e2759-r1-p1485-p2778@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)

### 1835 Florian Nüßle

- old=20 new=20 intersection=18 missing=2 extra=2
- missing:
  - `snooker-e2759-r1-p26-p1835@snooker-calendar` (snapshot_id_remap; 2026-06-10; Florian Nüßle vs Allan Taylor | 6 - 2 | China Open Qualifiers | Qual Round 1)
  - `snooker-e2774-r1-p621-p1835@snooker-calendar` (snapshot_id_remap; 2026-11-22; Florian Nüßle vs Sanderson Lam | 0 - 6 | UK Championship Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2759-r1-p906-p1835@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)
  - `snooker-e2774-r1-p1835-p2066@snooker-calendar` (alias_substitution; 2026-11-22; UK Championship Qualifiers / Qual Round 1)

### 1889 Iulian Boiko

- old=28 new=28 intersection=27 missing=1 extra=1
- missing:
  - `snooker-e2759-r2-p936-p1889@snooker-calendar` (alias_collapse; 2026-06-12; Iulian Boiko vs Zhang, Yang | 6 - 1 | China Open Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2759-r1-p1889-p2317@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)

### 1923 Ben Mertens

- old=24 new=23 intersection=23 missing=1 extra=0
- missing:
  - `snooker-e2814-r19-p26-p1923@snooker-calendar` (snapshot_id_remap; 2026-07-06; Ben Mertens vs Allan Taylor | 0 - 3 | Championship League Stage One Group 13 | Round-Robin)

### 1981 Chang Bingyu

- old=39 new=39 intersection=38 missing=1 extra=1
- missing:
  - `snooker-e2839-r19-p48-p1981@snooker-calendar` (snapshot_id_remap; 2026-07-13; Chang, Bingyu vs Mark Joyce | 3 - 0 | Championship League Stage Two Group F | Round-Robin)
- extra:
  - `snooker-e2839-r19-p946-p1981@snooker-calendar` (alias_substitution; 2026-07-13; Championship League Stage Two Group F / Round-Robin)

### 1982 Si Jiahui

- old=26 new=25 intersection=25 missing=1 extra=0
- missing:
  - `snooker-e2763-r8-p376-p1982@snooker-calendar` (event_missing; 2027-01-27; Si, Jiahui vs TBD   | 0 - 0 | German Masters | Round 2)

### 2066 Ishpreet Chadha

- old=21 new=21 intersection=19 missing=2 extra=2
- missing:
  - `snooker-e2767-r1-p26-p2066@snooker-calendar` (snapshot_id_remap; 2026-07-23; Allan Taylor vs Ishpreet Chadha | 3 - 4 | British Open Qualifiers | Qual Round 1)
  - `snooker-e2774-r2-p621-p2066@snooker-calendar` (alias_collapse; 2026-11-23; Ishpreet Chadha vs Sanderson Lam | 6 - 1 | UK Championship Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2767-r1-p906-p2066@snooker-calendar` (alias_substitution; 2026-07-23; British Open Qualifiers / Qual Round 1)
  - `snooker-e2774-r1-p1835-p2066@snooker-calendar` (alias_substitution; 2026-11-22; UK Championship Qualifiers / Qual Round 1)

### 2317 Fergal Quinn

- old=15 new=15 intersection=14 missing=1 extra=1
- missing:
  - `snooker-e2759-r1-p936-p2317@snooker-calendar` (snapshot_id_remap; 2026-06-10; Fergal Quinn vs Zhang, Yang | 3 - 6 | China Open Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2759-r1-p1889-p2317@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)

### 2320 Dylan Emery

- old=33 new=32 intersection=31 missing=2 extra=1
- missing:
  - `snooker-e2574-r7-p2320-p5315@snooker-calendar` (snapshot_missing; 2026-12-10; Dermot Kelly vs Dylan Emery | 0 - 0 | Shoot Out | Round 1)
  - `snooker-e2759-r2-p448-p2320@snooker-calendar` (snapshot_id_remap; 2026-06-12; Dylan Emery vs Duane Jones | 6 - 1 | China Open Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2759-r2-p546-p2320@snooker-calendar` (alias_substitution; 2026-06-12; China Open Qualifiers / Qual Round 2)

### 2379 Luo Zetao

- old=24 new=24 intersection=23 missing=1 extra=1
- missing:
  - `snooker-e2759-r1-p92-p2379@snooker-calendar` (snapshot_id_remap; 2026-06-10; Luo, Zetao vs Robert Milkins | 4 - 6 | China Open Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2759-r1-p202-p2379@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)

### 2439 Liam Graham

- old=18 new=17 intersection=17 missing=1 extra=0
- missing:
  - `snooker-e2814-r19-p26-p2439@snooker-calendar` (snapshot_id_remap; 2026-07-06; Liam Graham vs Allan Taylor | 2 - 2 | Championship League Stage One Group 13 | Round-Robin)

### 2533 Panchaya Channoi

- old=25 new=23 intersection=23 missing=2 extra=0
- missing:
  - `snooker-e2862-r7-p2533-p2799@snooker-calendar` (snapshot_missing; 2026-09-05; Sophie Nix vs Panchaya Channoi | 0 - 3 | UK Women's Championship | Round 1)
  - `snooker-e2886-r19-p2170-p2533@snooker-calendar` (snapshot_missing; 2026-10-25; Panchaya Channoi vs Chu, Pui Ying | 2 - 1 | Women's Snooker Open- Group E | Round-Robin)

### 2616 Bai Yulu

- old=34 new=31 intersection=29 missing=5 extra=2
- missing:
  - `snooker-e2759-r1-p37-p2616@snooker-calendar` (snapshot_id_remap; 2026-06-11; Bai, Yulu vs Peter Lines | 3 - 6 | China Open Qualifiers | Qual Round 1)
  - `snooker-e2862-r13-p2121-p2616@snooker-calendar` (snapshot_missing; 2026-09-06; Bai, Yulu vs Rebecca Kenna | 3 - 0 | UK Women's Championship | Quarterfinals)
  - `snooker-e2872-r14-p1829-p2616@snooker-calendar` (snapshot_id_remap; 2026-11-29; Mink Nutcharut vs Bai, Yulu | 4 - 3 | Irish Women's Open | Semifinals)
  - `snooker-e2873-r8-p2616-p4751@snooker-calendar` (snapshot_missing; 2026-10-26; Natcharin Sornprasert vs Bai, Yulu | 1 - 3 | Women's Snooker Open | Round 2)
  - `snooker-e2889-r19-p2117-p2616@snooker-calendar` (snapshot_missing; 2026-10-25; Bai, Yulu vs Katrina Wan | 2 - 0 | Women's Snooker Open- Group H | Round-Robin)
- extra:
  - `snooker-e2759-r1-p1417-p2616@snooker-calendar` (alias_substitution; 2026-06-11; China Open Qualifiers / Qual Round 1)
  - `snooker-e2872-r14-p175-p2616@snooker-calendar` (alias_substitution; 2026-11-29; Irish Women's Open / Semifinals)

### 2628 Deng Haohui

- old=19 new=19 intersection=18 missing=1 extra=1
- missing:
  - `snooker-e2758-r1-p448-p2628@snooker-calendar` (snapshot_id_remap; 2026-06-15; Duane Jones vs Deng, Haohui | 5 - 3 | Wuhan Open Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2758-r1-p546-p2628@snooker-calendar` (alias_substitution; 2026-06-15; Wuhan Open Qualifiers / Qual Round 1)

### 2778 Liam Pullen

- old=21 new=21 intersection=19 missing=2 extra=2
- missing:
  - `snooker-e2759-r2-p741-p2778@snooker-calendar` (alias_collapse; 2026-06-12; Liam Pullen vs Ryan Thomerson | 6 - 5 | China Open Qualifiers | Qual Round 2)
  - `snooker-e2810-r19-p92-p2778@snooker-calendar` (snapshot_id_remap; 2026-06-30; Liam Pullen vs Robert Milkins | 3 - 1 | Championship League Stage One Group 9 | Round-Robin)
- extra:
  - `snooker-e2759-r1-p1485-p2778@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)
  - `snooker-e2810-r19-p202-p2778@snooker-calendar` (alias_substitution; 2026-06-30; Championship League Stage One Group 9 / Round-Robin)

### 2797 Oliver Sykes

- old=23 new=23 intersection=22 missing=1 extra=1
- missing:
  - `snooker-e2774-r1-p37-p2797@snooker-calendar` (snapshot_id_remap; 2026-11-22; Oliver Sykes vs Peter Lines | 6 - 2 | UK Championship Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2774-r1-p1417-p2797@snooker-calendar` (alias_substitution; 2026-11-22; UK Championship Qualifiers / Qual Round 1)

### 2887 Chatchapong Nasa

- old=23 new=23 intersection=22 missing=1 extra=1
- missing:
  - `snooker-e2772-r1-p26-p2887@snooker-calendar` (snapshot_id_remap; 2026-09-20; Chatchapong Nasa vs Allan Taylor | 4 - 1 | Scottish Open Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2772-r1-p906-p2887@snooker-calendar` (alias_substitution; 2026-09-20; Scottish Open Qualifiers / Qual Round 1)

### 3151 Liu Wenwei

- old=18 new=18 intersection=16 missing=2 extra=2
- missing:
  - `snooker-e2771-r1-p3151-p3182@snooker-calendar` (snapshot_id_remap; 2026-10-31; Liu, Wenwei vs Dong, Zihao | 6 - 5 | International Championship Qualifiers | Qual Round 1)
  - `snooker-e2810-r19-p92-p3151@snooker-calendar` (snapshot_id_remap; 2026-06-30; Liu, Wenwei vs Robert Milkins | 3 - 0 | Championship League Stage One Group 9 | Round-Robin)
- extra:
  - `snooker-e2771-r1-p4-p3151@snooker-calendar` (alias_substitution; 2026-10-31; International Championship Qualifiers / Qual Round 1)
  - `snooker-e2810-r19-p202-p3151@snooker-calendar` (alias_substitution; 2026-06-30; Championship League Stage One Group 9 / Round-Robin)

### 3192 Michał Szubarczyk

- old=17 new=17 intersection=16 missing=1 extra=1
- missing:
  - `snooker-e2758-r2-p448-p3192@snooker-calendar` (snapshot_id_remap; 2026-06-16; Michał Szubarczyk vs Duane Jones | 3 - 5 | Wuhan Open Qualifiers | Qual Round 2)
- extra:
  - `snooker-e2758-r2-p546-p3192@snooker-calendar` (alias_substitution; 2026-06-16; Wuhan Open Qualifiers / Qual Round 2)

### 3461 Wang Xinbo

- old=31 new=31 intersection=30 missing=1 extra=1
- missing:
  - `snooker-e2759-r1-p48-p3461@snooker-calendar` (snapshot_id_remap; 2026-06-10; Wang, Xinbo vs Mark Joyce | 3 - 6 | China Open Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2759-r1-p946-p3461@snooker-calendar` (alias_substitution; 2026-06-10; China Open Qualifiers / Qual Round 1)

### 3832 Sahil Nayyar

- old=17 new=17 intersection=16 missing=1 extra=1
- missing:
  - `snooker-e2774-r1-p48-p3832@snooker-calendar` (snapshot_id_remap; 2026-11-22; Sahil Nayyar vs Mark Joyce | 1 - 6 | UK Championship Qualifiers | Qual Round 1)
- extra:
  - `snooker-e2774-r1-p946-p3832@snooker-calendar` (alias_substitution; 2026-11-22; UK Championship Qualifiers / Qual Round 1)

### 4199 Liu Yang

- old=16 new=16 intersection=15 missing=1 extra=1
- missing:
  - `snooker-e2547-r8-p448-p4199@snooker-calendar` (snapshot_id_remap; 2026-09-01; Liu, Yang vs Duane Jones | 2 - 4 | British Open | Round 2)
- extra:
  - `snooker-e2547-r8-p546-p4199@snooker-calendar` (alias_substitution; 2026-09-01; British Open / Round 2)

</details>
