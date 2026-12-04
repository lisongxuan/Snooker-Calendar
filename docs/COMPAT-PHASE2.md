# Phase 2 内容 / SEQUENCE 对齐报告（walkover parser 修复后）

> 状态：**UID 100%、missing=0、extra=0、TBD 17 个整条保留；未变化事件 content diff=0；6 个 changed 全部是真实更新（2 场 live 开赛 + 2 场比分变化）。28 个 walkover 已与快照对齐，walkover preserved=0。**
>
> 本轮只改 docs/报告；`legacy_ics.py`、tests、build、ics、fixture、服务器均未改。

## 0. 产物与 pin

| 项 | 值 |
|---|---|
| 生成器 | `almanac/legacy_ics.py`（沿用已提交版本） |
| 测试 | `tests/test_legacy_ics.py`（沿用已提交版本） |
| fixture pin | 提交 `89991f4`，SHA-256 `fab066ed3f4ff377e4b4e697fed2c2b787db46a2b928fd1d65863bea98c79446` |
| 快照规模 | 246 players / 128 ranked / 83 events / 1,675 matches |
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

## 1. 规则

- 同 UID 且语义未变（球员/轮次/比分/胜者/status/time）→ 原样复用旧 VEVENT，不 bump，格式差异不计。
- 真实语义变化 → 旧格式重渲染，`SEQUENCE = old + 1`，报告原因。
- TBD → 整条复制旧 VEVENT。
- 新 UID → `SEQUENCE = 1`（本轮 0 个）。
- 任何情况下 SEQUENCE 不小于旧值。

## 2. 128 feed 结果

| 指标 | 值 |
|---|---:|
| feed 请求 / 生成 / 失败 | 128 / 128 / 0 |
| 旧 VEVENT | 3,117 |
| 生成 VEVENT | 3,117 |
| 交集 | 3,117 |
| 覆盖率 | **100.0%** |
| missing | **0** |
| extra | **0** |
| TBD 合成 | **18** |
| **unchanged** | **3,090** |
| **changed** | **6** |
| new | 0 |
| walkover preserved | **0** |
| sequence bumped | 6 |
| sequence mismatches | **0** |
| content changed | **6** |
| unchanged content diffs | **0** |
| UID 完全一致 feed | 128 / 128 |
| 内容完全一致 feed | 122 / 128 |
| 有内容变化 feed | 6 / 128 |

## 3. 6 个 changed 的原因

6 次出现 = 4 个唯一 UID（2 场 live 开赛各出现在 2 个 feed + 2 场比分变化各出现 1 次）。

| 球员 | UID | 原因 | 变化 | SEQUENCE |
|---|---|---|---|---:|
| 81 Zhang Anda | `snooker-e2561-r8-p81-p946` | status | 旧非 unfinished → 快照 status=1（live 开赛） | 0 → 1 |
| 946 Zhao Xintong | `snooker-e2561-r8-p81-p946` | status | 同上（另一侧 feed） | 0 → 1 |
| 202 Mark Allen | `snooker-e2561-r8-p202-p237` | status | 旧非 unfinished → 快照 status=1（live 开赛） | 0 → 1 |
| 237 John Higgins | `snooker-e2561-r8-p202-p237` | status | 同上（另一侧 feed） | 0 → 1 |
| 224 Ding Junhui | `snooker-e2561-r8-p224-p2469` | score | 1-2 → 1-1（UK Championship live partial） | 3 → 4 |
| 1038 Joe O'Connor | `snooker-e2561-r8-p12-p1038` | score | 2-1 → 0-1（UK Championship live partial） | 3 → 4 |

分类汇总：`score=2`、`status=4`。没有 winner/time/player/round 变化。

### 3.1 walkover：不再是 51 个警告

`89991f4` 修复后，快照有 28 个 walkover matches、51 个 feed 出现（同一比赛出现在双方 feed）：

- 旧 feed 的 `Winner: X, Walkover: X` 与快照 `winner_id` / `walkover1/2` 现在一致；
- 51 个 walkover 事件全部归入 **unchanged**，复用旧 VEVENT；
- `walkover_preserved = 0`，不再有 51 个数据质量警告；
- 它们**不是** changed 的 status 来源。

本轮 changed 的 `status=4` 是 2 场 UK Championship live 开赛（Zhang/Zhao、Allen/Higgins），每场出现在 2 个 feed，不是 walkover。这一点与“walkover 作为 status 变更加入 changed”的预期不同：修复后 walkover 语义已对齐，所以它是 unchanged；真正 changed 的是 live 开赛状态。

## 4. 内容 diff

| 指标 | 值 |
|---|---:|
| 未变化事件 content diff | **0** |
| changed 事件 content diff | 6 |
| `DESCRIPTION` 差异 | 6 |
| `SUMMARY` 差异 | 4 |
| `DTEND` / `DTSTART` / `STATUS` / `LOCATION` / `URL` 差异 | 0 |

`SUMMARY` 的 4 个差异 = 2 个比分变化 + 2 个 status 变化（`e2561-r8-p81-p946` 的双方 feed）。后两者重渲染时旧 `surname_first` 名称（`Zhao, Xintong` / `Zhang, Anda`）变成了快照显示名（`Zhao Xintong` / `Zhang Anda`）；这是 changed 事件重渲染的格式副作用，不是新的数据变化。若要求 changed 事件的 SUMMARY 也只体现真实变化，可在后续把旧名称格式带入重渲染；本轮未改代码。

未变化事件全部复用旧 VEVENT，因此旧 `surname_first`、`Prize Money`、`World Ranking` 等格式差异不会造成任何 content diff。

## 5. SEQUENCE

- 旧 feed 分布：`0:3070, 1:6, 2:20, 3:12, 4:6`
- 生成分布：`0:3066, 1:10, 2:20, 3:10, 4:8`
- 6 个 changed：4 个 0 → 1（status），2 个 3 → 4（score）。
- 其余保持旧基线；walkover unchanged 保持旧 SEQUENCE 0。
- `sequence mismatches = 0`；无递减。

## 6. 能否进三客户端 shadow

### 6.1 已达成

- ✅ 128/128 feed 生成；UID 100%；missing=0 / extra=0；
- ✅ 18 个 TBD 整条保留，UID/DTSTART/内容不漂移；
- ✅ 未变化事件 content diff=0；
- ✅ 只有真实变化才 changed + bump（6 次 / 4 个唯一 UID）；
- ✅ walkover 已对齐，0 个 warning；
- ✅ SEQUENCE 无回退、0 mismatch；
- ✅ 不触碰生产 build/ICS/fixture/服务器。

### 6.2 可以进入三客户端 shadow

**可以开始 Apple / Google / Outlook 的客户端 shadow 验证。** 建议：

- 81/946（status live 开赛）、202/237（status live 开赛）；
- 224/1038（2 场 score 更新）；
- 5/97（TBD）；
- 1/946（unchanged 样本）；
- 18（空 feed）。

验证点：无删除/重复；changed 的比分/status/SEQUENCE 正确；TBD 仍在；unchanged 无内容变化；空 feed 不报错。

### 6.3 仍不能进 Phase 3 灰度

- 三客户端实际导入尚未完成，连续 3 天 shadow 尚未验证；
- status changed 事件的 SUMMARY 名称格式副作用（2 个 feed）还需决定是否对齐；
- staging/nginx 尚未接。

**结论：三客户端 shadow 可以进；Phase 3 灰度暂不进。**

## 7. 测试

- `pytest tests/test_legacy_ics.py -q` → **9 passed**
- 全仓 `pytest -q` → **118 passed**

## 8. 明确没有做什么

- 没有改 `almanac/legacy_ics.py`、`tests/test_legacy_ics.py`、`build.py`、`ics.py`、fixture；
- 没有写服务器/nginx、没有动旧 URL；
- 没有调用 snooker.org；
- 没有做三客户端实际导入。

## 附录：TBD 17 个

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
