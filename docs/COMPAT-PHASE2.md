# Phase 2 内容 / SEQUENCE 对齐报告

> 状态：**UID 100%、missing=0、extra=0、TBD 18 个整条保留；未变化事件的 content diff=0；只有 2 场真实比分更新被 bump。51 次旧 walkover 结果（28 个唯一 UID）因快照丢失 walkover 标志而保留旧内容，单独列为数据质量警告。**
>
> 本轮只改 `almanac/legacy_ics.py` / `tests/test_legacy_ics.py` / 本文件；不碰 `build.py`、`ics.py`、fixture、服务器、旧 URL。

## 0. 产物与 pin

| 项 | 值 |
|---|---|
| 生成器 | `almanac/legacy_ics.py` |
| 测试 | `tests/test_legacy_ics.py` |
| fixture pin | 提交 `2ca4abf`，SHA-256 `ea7901eba2a41e3cdbe6e90efc54d45694a127445ff640b82e62c6789495f499` |
| 快照规模 | 246 players / 128 ranked / 83 events / 1,673 matches |
| 旧 feed | `/tmp/legacy-ics/{player_id}.ics`，128/128 可用 |
| shadow 输出 | `/tmp/legacy-shadow/{player_id}.ics`，128 个文件 |
| shadow 报告 | `/tmp/legacy-shadow-report.json` |

复跑：

```bash
rm -rf /tmp/legacy-shadow
.venv/bin/python -m almanac.legacy_ics \
  --snapshot fixtures/production_snapshot.json \
  --players all \
  --ics-dir /tmp/legacy-ics \
  --out /tmp/legacy-shadow \
  --report /tmp/legacy-shadow-report.json
```

## 1. 本轮规则

对每个旧 VEVENT（同 UID）：

1. **语义未变化**（球员、轮次、比分、胜者、cancelled/unfinished 状态、DTSTART/DTEND 均一致）：
   - 原样复用旧 VEVENT，包括 `SUMMARY` / `DESCRIPTION` / `DTEND` / `LOCATION` / `URL` / `DTSTAMP` / `SEQUENCE`；
   - 不重渲染、不 bump；格式差异不算变化。
2. **真实语义变化**：用旧格式重渲染，`SEQUENCE = old + 1`，并在报告里写明原因（score/winner/walkover/status/time/player/round）。
3. **walkover 数据丢失例外**：旧 feed 是 `Winner: X, Walkover: X`，快照 `winner_id=0` 且 `walkover1/2=false`。这不是比赛结果变化，而是快照表示能力回退；保留旧 VEVENT，标记 `walkover_preserved`，不 bump、不计为 content change。
4. **TBD**：整条复制旧 VEVENT（UID/DTSTART/SUMMARY/DESCRIPTION/SEQUENCE 原样）。
5. **新 UID**：按旧格式渲染，`SEQUENCE = 1`；本轮实际为 0 个。
6. 任何情况下生成 SEQUENCE 不小于旧值。

## 2. 128 feed 结果

| 指标 | 值 |
|---|---:|
| feed 请求 / 生成 / 失败 | 128 / 128 / 0 |
| 旧 VEVENT | 3,114 |
| 生成 VEVENT | 3,114 |
| 交集 | 3,114 |
| 覆盖率 | **100.0%** |
| missing | **0** |
| extra | **0** |
| TBD 合成 | **18** |
| **unchanged** | **3,094** |
| **changed** | **2** |
| new | 0 |
| walkover preserved | **51**（28 唯一 UID） |
| sequence bumped | 2 |
| sequence mismatches | **0** |
| content changed | **2** |
| unchanged content diffs | **0** |
| UID 完全一致 feed | 128 / 128 |
| 内容完全一致 feed | 126 / 128 |
| 有内容变化 feed | 2 / 128 |

### 2.1 2 场 changed（真实比分更新）

| 球员 | 旧 UID | 旧比分 → 新比分 | SEQUENCE |
|---|---|---|---:|
| 224 Ding Junhui | `snooker-e2561-r8-p224-p2469@snooker-calendar` | 1-2 → 1-1 | 3 → 4 |
| 1038 Joe O'Connor | `snooker-e2561-r8-p12-p1038@snooker-calendar` | 2-1 → 0-1 | 3 → 4 |

两场都是 UK Championship 进行中的比赛；旧 feed 是较早的 partial score，快照是较新的 partial score。分类：`score=2`；没有 winner/status/time/player/round 变化。内容 diff：`DESCRIPTION=2`、`SUMMARY=2`，符合真实比分更新。

### 2.2 51 次 walkover 保留（28 个唯一 UID，不计 changed）

旧 feed 的 51 个 VEVENT 有：

```text
Status: Winner: <name>, Walkover: <name>
```

快照中对应 `winner_id=0`、`walkover1/2=false`。如果按快照重渲染，会向订阅者推送“删除胜者”的更新；因此保留旧 VEVENT：

- 不计入 `changed`；
- 不 bump SEQUENCE；
- 记入 `walkover_preserved`（51 次 / 28 个唯一 UID）；
- 这是 snapshot/importer 的数据质量缺口，不是比赛变化。

### 2.3 TBD 18 个

- 16 个 German Masters（event 2763）；
- 2 个 UK Championship QF（event 2561）。

| 球员 | 旧 UID |
|---|---|
| 5 Ronnie O'Sullivan | `snooker-e2561-r13-p5-p376@snooker-calendar` |
| 20 Jimmy White | `snooker-e2763-r8-p20-p376@snooker-calendar` |
| 22 Anthony McGill | `snooker-e2763-r8-p22-p376@snooker-calendar` |
| 30 Stuart Bingham | `snooker-e2763-r8-p30-p376@snooker-calendar` |
| 32 Daniel Wells | `snooker-e2763-r8-p32-p376@snooker-calendar` |
| 67 David Grace | `snooker-e2763-r8-p67-p376@snooker-calendar` |
| 81 Zhang Anda | `snooker-e2763-r8-p81-p376@snooker-calendar` |
| 85 Jack Lisowski | `snooker-e2763-r8-p85-p376@snooker-calendar` |
| 97 Shaun Murphy | `snooker-e2561-r13-p97-p376@snooker-calendar` |
| 101 Luca Brecel | `snooker-e2763-r8-p101-p376@snooker-calendar` |
| 118 David Gilbert | `snooker-e2763-r8-p118-p376@snooker-calendar` |
| 224 Ding Junhui | `snooker-e2763-r8-p224-p376@snooker-calendar` |
| 546 Gary Wilson | `snooker-e2763-r8-p376-p546@snooker-calendar` |
| 608 Elliot Slessor | `snooker-e2763-r8-p376-p608@snooker-calendar` |
| 906 Zhou Yuelong | `snooker-e2763-r8-p376-p906@snooker-calendar` |
| 1108 Yuan Sijun | `snooker-e2763-r8-p376-p1108@snooker-calendar` |
| 1417 Fan Zhengyi | `snooker-e2763-r8-p376-p1417@snooker-calendar` |
| 1982 Si Jiahui | `snooker-e2763-r8-p376-p1982@snooker-calendar` |

校验：18/18 的 `UID/DTSTART/DTEND/SUMMARY/DESCRIPTION/SEQUENCE` 与旧 feed 逐属性一致。

## 3. 内容 diff

| 指标 | 值 |
|---|---:|
| 未变化事件 content diff | **0** |
| changed 事件 content diff | 2 |
| `DESCRIPTION` 差异 | 2 |
| `SUMMARY` 差异 | 2 |
| `DTEND` 差异 | 0 |
| `DTSTART` / `STATUS` / `LOCATION` / `URL` 差异 | 0 |

未变化事件直接复用旧 VEVENT，因此旧 feed 的 `surname_first` 名称格式、`Prize Money`、`World Ranking` 等格式差异不会造成任何 content diff；这解决了上一版 3,096 个格式差异。

## 4. SEQUENCE

- 旧 feed 分布：`0:3070, 1:6, 2:20, 3:12, 4:6`
- 生成分布：`0:3070, 1:6, 2:20, 3:10, 4:8`
- 只有 2 个 changed 事件从 3 → 4；其余保持旧基线。
- 51 次（28 个唯一 UID）walkover preserved 保持旧 SEQUENCE。
- `sequence mismatches = 0`；没有递减。
- 新 UID 规则 `SEQUENCE=1` 未在本轮真实数据触发，由单元测试覆盖。

## 5. 能否进三客户端 shadow

### 5.1 已达成的门槛

- ✅ 128/128 feed 生成；
- ✅ UID 集合 100% 一致：missing=0 / extra=0；
- ✅ 18 个 TBD 全部保留，UID/DTSTART/内容不漂移；
- ✅ 未变化内容 diff=0；
- ✅ 只有真实比分变化才 changed + bump（2 场）；
- ✅ SEQUENCE 无回退、0 mismatch；
- ✅ 不触碰生产 build/ICS/fixture/服务器。

### 5.2 可以进入三客户端 shadow

**可以开始 Apple / Google / Outlook 的客户端 shadow 验证。** 建议球员：

- 224 Ding Junhui / 1038 Joe O'Connor：覆盖 2 场真实 changed；
- 5 Ronnie O'Sullivan 或 97 Shaun Murphy：覆盖 TBD；
- 1 Mark Williams / 946 Zhao Xintong：覆盖 unchanged 大量事件。

验证点：

- 无删除风暴、无重复 UID；
- changed 事件的比分与 SEQUENCE 正确；
- TBD 占位仍在；
- unchanged 事件没有内容变化；
- 空 feed（player 18）客户端不报错。

### 5.3 仍不能进 Phase 3 灰度

- 51 个 walkover 数据丢失是 snapshot/importer 问题，兼容层只是保留旧内容；新站页面/未来重建仍需修。
- 三客户端实际导入尚未完成；3 天连续 shadow diff 尚未验证。
- nginx/staging 尚未接。

**结论：三客户端 shadow 可以进；Phase 3 灰度暂不进。** 先修/决策 51 个 walkover，再完成客户端 3 天验证。

## 6. 测试

`tests/test_legacy_ics.py` 覆盖：

- unchanged：旧 SUMMARY/DESCRIPTION/DTEND/LOCATION/URL 原样复用，SEQUENCE 保持，content diff 0；
- changed score：重渲染且 old+1，`changed_by_reason={"score":1}`；
- 格式差异：不 bump、内容仍用旧 VEVENT；
- walkover：旧 winner/walkover 保留，不 bump，标记 `walkover_preserved`；
- TBD：整条复制，不漂移；
- 新 UID：SEQUENCE=1；
- 非 TBD missing 不合成；
- 128 聚合报告/文件写出；
- CLI 缓存离线运行。

执行：`pytest tests/test_legacy_ics.py -q` → **9 passed**；全仓 `pytest -q` → **110 passed**（本轮）。

## 7. 明确没有做什么

- 没有改 `almanac/build.py`、`almanac/ics.py`、fixture；
- 没有写服务器/nginx、没有动旧 URL；
- 没有调用 snooker.org；
- 没有修复 snapshot 的 walkover 丢失；
- 没有做三客户端实际导入。
