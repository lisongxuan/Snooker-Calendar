# 全季 snooker.org 自取数（1.0.0）

> **状态：代码与 fake 测试完成，尚未实际请求 snooker.org，也未部署。**
>
> 本文是运行手册，不是“已经跑过”的记录。`docs/SELF-INGEST.md` 落地于
> 1.0.0；生产数据、旧 poller、旧 API 与站点均未改动。

## 0. 实跑记录（2026-12-04）

- **Smoke 成功**：7 次请求、2 赛事（China Open Qualifiers / Wuhan Open Qualifiers）、210 场、246 球员、128 排名；生成 `/tmp/self-smoke.json`，构建出 150 球员/2 赛事/210 场页面。
- **Batch 50 成功**：checkpoint 续跑，50 赛事 / 551 场 / 312 球员 / 128 排名；27 请求。
- **Batch 92 checkpoint 快照**：92 赛事 / 2,092 场 / 678 球员 / 128 排名；build 为 223 球员/92 赛事/314 ICS/318 页。
- **Legacy UID parity**：2,307 / 3,117 old UIDs 覆盖（74.0%），extra=0；缺 442 由剩余 64 个赛事解释。UID/SEQUENCE 层无新增错误。
- **全季尝试在第 93 个赛事再次收到 HTTP 403**；已停止，checkpoint 保住 93 个赛事文件；没有写 partial 快照、没有发布。旧 scheduler 已按授权暂停到 21:00，旧 API 保持 200。
- **Batch 123**：123 赛事 / 2,766 场 / 756 球员；build 为 243 球员/123 赛事/365 ICS/369 页。
- **Legacy UID parity**：2,883 / 3,117（92.5%），extra=0；缺 123 由剩余 33 个赛事解释。
- **修复**：上游同一球员占位行按行跳过，不再让整个赛事失败；t=6 返回非 JSON 的赛事仍记录并继续。
- **checkpoint 当前 128 个文件**；剩余需要等 403 冷却。
- 结论：单次 smoke 证明真实映射；全季需要冷却窗口、分批 `--event-id` 补洞或后续 checkpoint 功能。本轮未把 partial 当完整数据发布。

## 1. 目标与边界

目标是用本仓库自己的最小取数路径，按赛季拉取 `t=5`（赛季赛事列表）和
`t=6`（单赛事比赛列表），合并成一个合法快照，再走既有的
`snapshot.ingest_snapshot` → SQLite → `build` 流程，降低对旧 backend
一次性导出的依赖。

本轮已实现 t=10/t=12/rankings；明确不做：

- 不实际调用 snooker.org（配额 2 req/min，生产 poller 仍在跑）。
- 不部署、不 push、不改旧 backend / 旧 API / fixture / 站点。
- 不实现自动调度、增量续跑、后台 poller。
- 不抓 `t=9` event players；`t=10`/`t=12`/rankings 已实现，但未实际运行。
- 不自动 `build`：快照和数据库生成后由人工复核再构建。

相关代码：

| 文件 | 作用 |
| --- | --- |
| `almanac/ingest_season.py` | `SeasonRateLimiter`、`SeasonAdapter`、seed 读取与合并 |
| `almanac/snapshot.py` | `snapshot_from_live()` 单赛事构建器（与应急适配器共用）、`acquire_gate_slot()` 文件闸门 |
| `almanac/cli.py` | `python -m almanac ingest-season` |
| `tests/test_ingest_season.py` | 全部 fake fetch，绝不联网 |

## 2. API 请求计划

| 步骤 | 请求 | 次数 |
| --- | --- | --- |
| 1 | `GET ?t=5&s={season}` 赛季赛事 | 1 |
| 2 | `GET ?t=6&e={event_id}` 每赛事比赛 | N |
| 3 | `GET ?t=10&st=p&s={season}` 职业球员 | 1 |
| 4 | `GET ?t=10&st=a&s={season}` 业余球员 | 1 |
| 5 | `GET ?t=12&s={season}` 轮次/局制 | 1 |
| 6 | `GET ?rt=MoneyRankings&s={season}` 排名 | 1 |
| 合计 | `1 + N + 4` | — |

以 2026 赛季现有 production 快照的 **83 个赛事** 估算：

- 请求数：`1 + 83 + 4 = 88`
- 闸门间隔：31 s（83 个间隔）
- 最短耗时：`87 × 31 = 2697 s ≈ 44.9 min`
- 加上网络/解析时间，实际预计 **46–58 分钟**
- `--max-requests` 默认 500，足够全季；超出即 `RateLimitExceeded`，不会静默截断

`--max-events N` 只取 `t=5` 返回顺序的前 N 个赛事，用于配额内 smoke；默认不
限制，但必须显式传 `--max-events` 才会缩减全量。`--event-id` 可重复，用于
只跑指定赛事或在部分失败后补洞。

每次请求仍带 `X-Requested-By`（从 `SNOOKER_REQUESTED_BY` 读取）。日志、
错误和快照都不记录该头的值。

## 3. 安全闸门

`SeasonRateLimiter`：

- 跨进程 `fcntl.flock` 闸门，锁内 sleep，两个进程共享同一个文件时串行。
- 默认 `interval=31s`；**硬下限 30s**，调用方只能调慢，不能调快。
- 默认 `max_requests=500`；`used` / `remaining` 可查，超额抛
  `RateLimitExceeded`。
- 默认与应急 live 共用 `SNOOKER_GATE_PATH` /
  `/tmp/snooker-almanac-gate.lock`。如果有旧 poller 自己的闸门文件，用
  `--gate` 指向它，才能和旧进程真正互斥。
- `--gate` 路径在 dry-run 与真实运行的输出里都会显示。

**没有重试。** 一次失败就记入 `errors` 并继续下一个赛事；这样不会在配额
紧张时形成重试风暴。代价是单个赛事的瞬时故障需要靠补跑解决（见 §7）。

## 4. 命令

### 4.1 断点续跑（推荐）

```bash
python -m almanac ingest-season --season 2026 --live   --seed-players fixtures/production_snapshot.json   --checkpoint /tmp/season-ckpt
```

每个成功事件写入 `checkpoint/events/{event_id}.json`；t=5 列表、players、rounds、rankings 也缓存。上游 403/超时后，下一次同一命令会跳过已完成事件；不要删除 checkpoint，除非要强制刷新。

### 4.2 只看计划（不联网）

```bash
python -m almanac ingest-season \
  --season 2026 --dry-run \
  --seed-players fixtures/production_snapshot.json
```

dry-run 只读本地文件，打印 `1 + N` 请求数、31 s 间隔、闸门路径、预算、
输出路径和 seed 球员数；**不需要** `--live` / `SNOOKER_LIVE` /
`SNOOKER_REQUESTED_BY`，也不会创建输出文件或数据库。它可以安全地放进
runbook 评审和变更单。

### 4.2 配额内 smoke（2 个赛事）

```bash
export SNOOKER_LIVE=1
export SNOOKER_REQUESTED_BY='<approved value>'

python -m almanac ingest-season \
  --season 2026 --live --max-events 2 \
  --seed-players fixtures/production_snapshot.json \
  --out /tmp/season-smoke.json \
  --db data/season-smoke.db \
  --gate /tmp/snooker-almanac-gate.lock

unset SNOOKER_LIVE SNOOKER_REQUESTED_BY
```

3 次请求，约 62 秒。用于验证 header、响应格式、seed 合并和 DB 导入，不要
把 smoke 结果当全季数据。

### 4.3 全季（人工，约 45 分钟）

```bash
export SNOOKER_LIVE=1
export SNOOKER_REQUESTED_BY='<approved value>'

python -m almanac ingest-season \
  --season 2026 --live \
  --seed-players fixtures/production_snapshot.json \
  --out data/season-2026.json \
  --gate /tmp/snooker-almanac-gate.lock \
  2>&1 | tee /tmp/season-2026.log

unset SNOOKER_LIVE SNOOKER_REQUESTED_BY
```

建议放在 `tmux` / `screen` 里跑；终端断开不会中断请求闸门，但会丢失进度
输出。命令成功后才写 `--out`，不会出现“半写 JSON”。

### 4.4 导入 SQLite（可选）

快照写完后，`--db` 会在同一条命令里导入并打印统计：

```bash
python -m almanac ingest-season ... --db data/season-2026.db
```

导入使用 `preserve_existing_players=True`：已有真实 profile 不被 seed/占位
覆盖；新库则全量插入。快照导入是事务性的，失败回滚。**不会自动 build、
部署或改线上目录。**

也可以事后离线导入同一份快照：

```bash
python -m almanac snapshot import \
  --fixture data/season-2026.json --db data/season-2026.db
```

### 4.5 seed 规则

- `--seed-players` 读取任意合法快照的 `players`；推荐
  `fixtures/production_snapshot.json`（246 人）。
- 合并后的球员集合 = seed 全员 ∪ 本次比赛实际出现的球员，按 id 去重。
  保留 seed 的姓名、国籍、履历和排名，避免“只抓了比赛、球员页全变
  placeholder”。
- 比赛里出现但 seed 没有的球员 → `Player {id}` placeholder；**绝不**用
  placeholder 覆盖 seed 或库里的真实 profile。
- seed 里的排名会一并写入 `rankings_history`，但这是快照时点的旧数据，
  不是 `t=10` 的最新排名。

## 5. Runbook

### 5.1 前置检查

1. **拿到人工批准**：这是 84 次请求、40+ 分钟的操作，不是后台任务。
2. 确认旧 poller 的轮询窗口和自己的闸门文件；优先选旧 poller 空闲的窗口。
3. 确认配额没有被其他 IP/进程大量占用；最近没有 403/429。
4. 备份当前数据库与快照：
   ```bash
   cp data/prod.db data/prod.db.bak-$(date +%Y%m%d-%H%M%S)
   cp fixtures/production_snapshot.json /tmp/production_snapshot.bak.json
   ```
5. 确认磁盘空间和 `data/` 可写。
6. `export SNOOKER_LIVE=1` 和 `SNOOKER_REQUESTED_BY` 只放在当前 shell，
   不进 git、不进 service 文件。
7. 先跑 §4.1 dry-run 和 §4.2 smoke。

### 5.2 全季执行

- 用 §4.3 的命令，保留完整日志（`tee`）。
- 每行进度显示 `[i/N] event_id name: k match(es)` 或 `FAILED`。
- 出现连续 403/429/HTML：**立即停止**（Ctrl+C），不要重试；等至少 15 分钟
  并检查旧 poller。已抓到的数据不会写成快照，但请求已经花掉。
- 单赛事 4xx/5xx 不会中断；最后统一打印 `WARNING` 和失败赛事列表。

### 5.3 完成后检查

```bash
# 1) 快照结构（离线）
python -m almanac doctor --db data/season-2026.db \
  --fixture data/season-2026.json

# 2) 行数与 meta
sqlite3 data/season-2026.db \
  "select * from sync_runs order by id desc limit 1; select key,value from meta;"

# 3) 与旧快照对比（示例）
python - <<'PY'
import json
new = json.load(open("data/season-2026.json"))
old = json.load(open("fixtures/production_snapshot.json"))
print("players", len(old["players"]), "->", len(new["players"]))
print("events", len(old["events"]), "->", len(new["events"]))
print("matches", len(old["matches"]), "->", len(new["matches"]))
PY
```

重点看：赛事数是否覆盖全季、比赛数是否明显低于旧快照（漏赛事/漏轮次）、
失败列表、`players` 是否仍为 246+（seed 生效）、有没有 `Player N` 变多。

### 5.4 构建（人工，不在本命令内）

确认数据后：

```bash
python -m almanac build --db data/season-2026.db --out dist-season \
  --base-url https://snookeralmanac.arkady14.site
python -m almanac doctor --db data/season-2026.db
```

先构建到独立目录并抽查，不直接覆盖 `dist-prod`；部署仍需单独的变更流程。

## 6. 与旧 poller / 旧 backend 协调

- 旧 poller 仍在线上运行，且**已占用部分 2 req/min 配额**。本仓库全季
  ingest 自己只占约 1.94 req/min，但不能假设旧 poller 为 0。
- 如果旧 poller 与本命令使用**同一个闸门文件**（默认命名或 `--gate` 指定），
  两者会串行，合计间隔仍受该文件约束；如果各自用不同文件，则只是“各自
  礼貌”，合计仍可能超过 2 req/min。跑之前必须确认闸门文件。
- 不要把全季 ingest 放进 cron/systemd/CI，也不要和旧 poller 同时启动。
- 不修改、不重启、不暂停旧 backend；需要窗口时由运维人工协调。
- 发生 403/429 时先停本命令，再确认旧 poller 是否也在请求；不要用重试
  掩盖配额冲突。

## 7. 失败、续跑、回滚

### 7.1 单赛事失败

`fetch_matches` 抛 `UpstreamError`（4xx/5xx/超时/非 JSON）时：

- 记入 `adapter.errors`：`phase`、`event_id`、`name`、`error`、`status`；
- 不生成该赛事的 event/match 行，不伪造数据；
- 继续下一个赛事；
- 最终快照仍合法（至少一个赛事成功），并在 stderr 打 `WARNING`。

如果 `t=5` 本身失败，无法知道赛事列表，直接抛错，不写快照。

### 7.2 全部失败

所有选中赛事都失败 → `SeasonIngestError`，CLI 退出码 2，**不写** `--out`，
不导入 DB。若传了已存在的 `--db`，失败会写一条 `sync_runs` 记录便于审计。

### 7.3 续跑 / 补洞

本轮**没有断点续跑**：中断后重跑会从头请求。两种补法：

1. 重跑全季（成本 84 次请求）。
2. 只补失败赛事：
   ```bash
   python -m almanac ingest-season --season 2026 --live \
     --event-id 2797 --event-id 2804 \
     --seed-players fixtures/production_snapshot.json \
     --out /tmp/season-gap.json --db data/season-2026.db
   ```
   导入是按 `(event_id, round, match_no)` upsert，tombstone 只作用于本次快照
   声明的赛事；因此补洞不会删除其他赛事的行。注意补洞快照只含指定赛事，
   不要拿它整体替换全季快照。

### 7.4 回滚

- 不自动 build/部署，所以线上不受影响。
- 数据回滚：保留旧 `data/prod.db.bak-*` 和旧快照；新库是独立文件
  （建议 `data/season-2026.db`），删掉/改名即可，不影响旧库。
- 若已用新库构建到独立目录，删掉该目录或改用旧库重建；不要覆盖
  `dist-prod`。
- 快照文件写失败时可能残留 `*.tmp`，可安全删除；`os.replace` 保证正式文件
  要么是旧的、要么是完整的新的。

## 8. 尚未完成 / 下一轮

| API | 当前处理 | 缺口 / 影响 |
| --- | --- | --- |
| `t=9` players | **不请求**；用 `--seed-players` 保留已知档案 | 新球员只有 `Player {id}` placeholder，没有国籍/生日/履历 |
| `t=10` rankings | **不请求**；seed 里的 `ranking` 原样导入 | 排名是 seed 时点（2026-12-03）的旧值，不是最新一期 |
| `t=12` rounds | **不请求**；轮次名来自 `snapshot.ROUND_NAMES` 静态映射，`distance` 为 `None` | 轮次元数据（奖金/积分/Best of N）不完整；页面可能不显示局数 |
| 重试/退避 | 无 | 瞬时 5xx 需要人工补跑 |
| 增量/断点 | 无 | 中断后重跑全量 |
| 多赛季/归档 | 未实现 | 一次一个赛季，输出一个快照 |
| 429 处理 | 记录错误后继续/停止 | 没有自动等待 Retry-After |

后续建议顺序：先用 seed 跑通全季并对比旧快照 → 再评估是否用 `t=12` 补
轮次元数据（会多 N 次请求）→ 最后再考虑 `t=9`/`t=10` 的增量刷新。
在这些完成前，**不要把本路径当作无人值守的生产 poller**。

## 9. 本轮验收

- `tests/test_ingest_season.py`：14 个 fake-fetch 测试，覆盖
  2 赛事合并、请求数、seed profile 保留、未知 placeholder、单赛事失败继续、
  全部失败抛错、t=5 失败、`--max-events`、`--event-id`、limiter 间隔/预算/
  跨实例共享、dry-run 无网络、guard 退出码 2、CLI `--db` 导入。
- 全仓 `162 passed`；`tests/conftest.py` 直接阻断 socket，测试不会联网。
- 未执行任何真实 HTTP 请求；没有把 `SNOOKER_REQUESTED_BY` 写入文件或日志。
