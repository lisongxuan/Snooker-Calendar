# Phase 2 兼容影子生成器（旧 UID / TBD / SEQUENCE）

> 状态：**128/128 个旧 feed 的 UID 集合已达到 100% 覆盖；missing=0、extra=0、TBD 18 个全部合成、SEQUENCE 无回退。内容仍有 3,096 个事件与新渲染器不同，暂不能灰度。**
>
> 本阶段只写 `/tmp/legacy-shadow/`，不接旧 URL、不改 nginx、不改 `build.py`/`ics.py`/fixture。

## 0. 产物与 pin

| 项 | 值 |
|---|---|
| 生成器 | `almanac/legacy_ics.py` |
| 测试 | `tests/test_legacy_ics.py` |
| fixture pin | 提交 `2ca4abf`，SHA-256 `ea7901eba2a41e3cdbe6e90efc54d45694a127445ff640b82e62c6789495f499` |
| 快照规模 | 246 players / 128 ranked / 83 events / 1,673 matches |
| 旧 feed | `/tmp/legacy-ics/{player_id}.ics`，128/128 可用（player 18 为空 ICS） |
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

## 1. 实现

### 1.1 `almanac/legacy_ics.py`

- `build_player_shadow(snapshot, old_ics_bytes, player_id)`：
  - 从快照取该球员的比赛，按 `almanac.compat.legacy_uid()` 生成旧 UID；
  - 旧格式 SUMMARY/DTSTART/DTEND/DESCRIPTION/STATUS；
  - 对旧 feed 中存在、但快照派生不出的 **TBD VEVENT**，从旧 ICS **整条复制**（UID/DTSTART/SUMMARY/DESCRIPTION/SEQUENCE 原样），保证占位不漂移；
  - 非 TBD 的缺失不合成，只进入 `missing` 报告。
- `generate_shadow(snapshot, feeds, out_dir)`：
  - 生成 128 个 `{player_id}.ics`；
  - 按球员汇总 old/generated/intersection/missing/extra/TBD/sequence/content diff；
  - 输出 JSON 报告。
- `main()`：串行读取旧 feed（缓存优先），支持 `--players all`、`--out`、`--report`、`--bump-changed`。
- 不 import `almanac.build` / `almanac.ics`，不写 DB/服务器。

### 1.2 SEQUENCE 规则

1. 对旧 feed 中存在的同 UID：读取旧 VEVENT 的 `SEQUENCE` 作为基线，生成值 **等于**基线（默认）或 `+1`（仅 `--bump-changed` 且内容指纹变化时）。
2. 对旧 feed 中不存在的新 UID：`SEQUENCE = 1`。
3. 任何情况下生成值不得小于旧值；`sequence_mismatches` 单独报告。
4. 内容指纹排除 `DTSTAMP`/`LAST-MODIFIED`/`SEQUENCE`；`content_changed` 只报告，不默认递增。

本轮 128 个 feed 的旧 SEQUENCE 分布：`0:3070, 1:6, 2:20, 3:12, 4:6`；生成分布完全一致，**sequence mismatches = 0**。真实运行没有“新 UID”，因此 `>=1` 规则由测试覆盖。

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
| sequence mismatches | **0** |
| 内容变化事件 | 3,096 |
| UID 完全一致 feed | 128 / 128 |
| 内容完全一致 feed | 1 / 128（player 18 空日历） |
| 有内容变化 feed | 127 / 128 |

### 2.1 TBD 18 个（全部从旧 feed 复制）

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

校验：18/18 的 `UID/DTSTART/DTEND/SUMMARY/DESCRIPTION/SEQUENCE` 与旧 feed 逐属性一致；没有 TBD 被重新渲染。

### 2.2 内容 diff

| 属性 | 不同的事件数 | 说明 |
|---|---:|---|
| `DESCRIPTION` | 3,096 | 新渲染器加了 `World Ranking`/`Note`，旧 feed 的 `Prize Money` 不在快照里 |
| `SUMMARY` | 1,405 | 旧 feed 的 `surname_first` 名称（如 `Zhang, Anda`）vs 快照 `display_name`（`Zhang Anda`） |
| `DTEND` | 49 | 快照 `ended_at` 与旧 DTEND 差约 3 小时（需逐场核） |
| `DTSTART` | 0 | 全部对齐 |
| `STATUS` | 0 | 全部对齐 |
| `LOCATION` | 0 | 全部对齐 |

注意：3,096 个内容变化覆盖了全部非 TBD 事件，属于**渲染格式差异**（DESCRIPTION/SUMMARY）而非赛果变化；但客户端如果看到 SEQUENCE 递增，会把它们当成更新。默认 shadow 保留旧 SEQUENCE 基线，正是为了避免这种“全量内容刷新”。

## 3. 是否达到 missing=0 / 能否进 Phase 3

### 3.1 已达到

- ✅ 128/128 个旧 feed 的 UID 集合完全一致；
- ✅ missing = 0；
- ✅ extra = 0；
- ✅ 18 个 TBD 全部用旧 UID/旧内容合成；
- ✅ SEQUENCE 无回退，0 mismatch；
- ✅ 不触碰生产 build/ICS/fixture/服务器。

### 3.2 未达到 / 不能灰度

- ❌ 3,096 个事件内容与旧 feed 不同（DESCRIPTION/SUMMARY/DTEND）；
- ❌ 尚未确定内容变化时 SEQUENCE 是否递增（默认不递增，仅报告）；
- ❌ 尚未做 Apple/Google/Outlook 实际导入和 3 天 shadow diff；
- ❌ 尚未接 staging / nginx。

**结论：UID 层已满足 Phase 2 影子发布条件，可以进入客户端 shadow 验证；但内容 diff 未清零，不能进 Phase 3 灰度。**

### 3.3 下一步

1. **名称格式对齐**：按旧 feed 的 `surname_first` 规则渲染 SUMMARY，目标把 1,405 个 SUMMARY diff 清零。
2. **DESCRIPTION 对齐**：决定是否保留 `Prize Money`、`World Ranking`、`Note`；建议先用旧 feed 的字段模板逐项对比，不要直接复制旧 DESCRIPTION（会掩盖真实数据变化）。
3. **DTEND 49 个**逐场核对 `ended_at` 与旧 DTEND；修数据或改渲染规则。
4. **内容变化 -> SEQUENCE 策略**：若内容 diff 仍存在，使用 `--bump-changed` 生成，并确认客户端不会因 3,096 个更新产生风暴；若不能接受，先保持旧内容/旧 SEQUENCE 直到格式对齐。
5. **3 客户端 shadow**：至少 player 1、946、5（TBD）；连续 3 天 diff=0 或只有可解释新增。
6. 通过后再做 nginx 单球员灰度，保留旧服务回滚。

## 4. 测试

`tests/test_legacy_ics.py` 覆盖：

- 同 UID 的 SEQUENCE 基线保留（旧 5 → 新 5）；
- TBD 整条复制：UID/DTSTART/SUMMARY/DESCRIPTION/SEQUENCE 对齐；
- 新 UID SEQUENCE=1，并作为 extra 报告；
- `--bump-changed` 只加 1，不回退；
- 非 TBD missing 不合成（避免把过期比赛伪装成已覆盖）；
- 128 聚合报告/文件写出；
- CLI 用缓存离线运行。

执行：`pytest tests/test_legacy_ics.py -q` → **7 passed**；全仓 `pytest -q` → **98 passed**（本轮）。

## 5. 明确没有做什么

- 没有改 `almanac/build.py`、`almanac/ics.py`、`fixtures/production_snapshot.json`；
- 没有写服务器、没有改 nginx、没有动旧 URL；
- 没有调用 snooker.org；
- 没有把 shadow 文件接到生产路径；
- 没有实现内容模板完全对齐（仅报告 diff）。
