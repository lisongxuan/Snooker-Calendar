## 1.1.2 — 2026-12-04

- 自取数：同一球员占位行按行跳过，不再整赛事失败；已恢复 UK Championship/Q Tour/Shoot Out/Scottish Open 等。
- 123 赛事 checkpoint：2,766 场，2,883/3,117 old UID 覆盖（92.5%），extra=0。
## 1.1.1 — 2026-12-04

- 未开赛比分显示 `—`，轮空显示 `w/o`，不再全站 `0–0`。
- 赛事/首页 Live/最近比赛在 620px 以下改为卡片，Score/Status 不再被横向裁掉。
## 1.1.0 — 2026-12-04

- Season ingest checkpoint: t=5 event list, t=10/t=12/rankings aux, per-event documents; `--checkpoint DIR` resumes without re-fetching. 17 ingest tests.
- Live smoke 2 events passed; full 156 attempt stopped at 53 on HTTP 403; scheduler resumed.
## 1.0.0 — 2026-12-04

- 自建全季取数补齐 t=10 players（p+a）、t=12 rounds、MoneyRankings；请求计划变为 1+N+4，支持 --no-players/--no-rounds/--no-rankings/--strict。
- 站点版本 1.0.0；未实际请求 snooker.org。
## 0.9.0 — 2026-12-04

- 新增 **全季 snooker.org 自取数**（手动、配额受限，尚未实际运行）：
  - `almanac/ingest_season.py`：`SeasonRateLimiter`（跨进程 flock，默认 31s、
    硬下限 30s、默认 500 次预算、记录 used/remaining）与 `SeasonAdapter`
    （`t=5` 赛季 events + 每赛事 `t=6` matches，合并 players/events/matches/
    rounds，记录 requests/errors）。
  - 复用 `snapshot.snapshot_from_live()` 构建单赛事 doc 后合并；抽出
    `snapshot.acquire_gate_slot()` 供应急 2 次/轮闸门与全季闸门共用。
  - 单赛事 4xx/5xx 记录 error 后继续，不伪造数据；全部失败抛
    `SeasonIngestError`；输出前过 `validate_snapshot`。
  - `--seed-players fixtures/production_snapshot.json` 保留 246 名已知球员的
    姓名/国籍/履历/排名，未知球员保留 placeholder，placeholder 不覆盖真实
    profile；导入 SQLite 使用 `preserve_existing_players=True`。
- 新增 CLI `python -m almanac ingest-season --season 2026`：`--max-events`、
  `--event-id`、`--out`、`--db`、`--seed-players`、`--gate`、
  `--max-requests`、`--dry-run`；真实运行必须 `--live` +
  `SNOOKER_LIVE=1` + `SNOOKER_REQUESTED_BY`，否则 exit 2；dry-run 不联网。
  成功后可选手动导入 SQLite，不自动 build/部署。
- 新增 `docs/SELF-INGEST.md`：API 计划（1+N；83 赛事约 84 次、31s 间隔约
  42.9 分钟）、配额/闸门、runbook、与旧 poller 协调、失败/续跑/回滚，
  以及 players/rankings/rounds 的后续缺口。
- 新增 `tests/test_ingest_season.py`（14 个 fake-fetch 测试，绝不联网）：
  合并与请求数、seed/placeholder、单赛事失败继续、全失败抛错、t=5 失败、
  limiter 间隔/预算/共享、dry-run 无网络、guard exit 2、`--max-events` 与
  `--db` 导入；全仓 **162 passed**。
- 版本 0.9.0；**未实际请求 snooker.org、未部署、未 push、未改旧 backend/
  fixture/站点**。

## 0.8.1 — 2026-12-04

- 刷新 production 快照：UK Championship QF 真实对阵（Judd vs Ronnie）补入，1,673 → 1,675 场。
- 发布 `/almanac-legacy/` staging 兼容层（旧 `/static`、旧 UID、旧 `/api-calendar` 形态），不改生产旧 URL。
## 0.8.0 — 2026-12-04

- 首页新增 **今晚 / 本周（北京时间 UTC+8）** 区块，位于订阅说明之后、Live & upcoming 之前：
  - 「今晚」= 北京时间今天 18:00（含）至次日 06:00（不含）内、`is_upcoming or is_live` 且开始时间不早于构建时刻的比赛，按开始时间排序，最多 12 场；显示 `HH:MM` 北京时间、球员、赛事、轮次、状态。无比赛显示“今晚没有已排比赛”。
  - 「本周」= 从北京时间今天起 7 个自然日，每天 `[00:00, 24:00)` 内的同类比赛，按时间排序，每天最多 12 场；空日期跳过，7 天全空显示“本周没有已排比赛”。
  - 时间在构建时一次性换算，模板与设备时区无关；`data-tz="fixed"` 明确让页首 UTC/本地切换不重写该区块。移动端卡片纵向排列，不横滑，中英 span 与现有页面一致。
- 新增 `tests/test_tonight.py`（11 个回归）：18:00/次日 06:00 半开窗口、构建时刻前后、已结束/取消/过期过滤、北京日期与 `HH:MM` 格式、今晚与每日 12 场上限、7 天分组、空态、模板位置与固定时区、移动端布局 CSS；全仓 **147 passed**。
- 版本 0.8.0；生产构建保持 246 球员 / 83 赛事 / 1,673 场 / 328 ICS（本次实测 666 files）。

## 0.7.1 — 2026-12-04

- 球员页 ≤620px：近期比赛与完整赛程由横向表格改成静态紧凑行，日期、对手、比分、状态同屏可见；比分写在 HTML 中，不依赖 JS 才显示。球员页每张表重复的“↔ 横向滑动”提示移除，桌面端完整列不变；交手记录四列在手机宽度内自适应。
- 首页移动端：球员搜索框在 ≤620px 吸顶（隐藏说明文案，保留输入、计数与即时结果），展开“显示全部 246 名”后长列表仍可随时筛选；球员列表尾部新增“↑ 回到顶部”，原“收起”保留。12+12 折叠、搜索自动展开、无 JS 全量列表均保持不变。
- 排行榜：≤620px 隐藏已无溢出的横滑提示（364px 实测无提示、无横向滚动）。
- 赛事页：hero 中文行独立输出中文类型（`赛事 · 2026 · 斯诺克/排名赛`），不再混入大写 `SNOOKER`；地点中文行去掉重复场馆，显示 `York · 英格兰`；`.facts` 仅对标签大写，场馆/地点等数据名保留原始大小写，英文数据名未改。
- 新增移动端 DOM/CSS 回归测试：球员表格重排与静态比分、吸顶筛选与回到顶部、排行榜提示、赛事 hero 中文文案、`event_type_zh` fallback；全仓 **136 passed**；生产构建保持 246 球员 / 83 赛事 / 1,673 场 / 328 ICS。

## 0.7.0 — 2026-12-04

- 新增 `almanac/name_zh.py`：人工整理 **114 名球员**（排名前 64、全部中国大陆/香港球员、女子名将）与 **29 项基础赛事** 的简体中文名、常用绰号和搜索别名，每条带 `source`；不确定的新人留空，不猜译。
- 构建时内存注入 `name_zh` / `search_aliases`（新增字段），不写 SQLite、不改 slug/UID/ICS/英文主名；球员/赛事/排行榜 JSON-LD 增加 `alternateName`，`<title>` 与 `<h1>` 仍以英文为主，中文作副标题/描述。
- 首页球员/赛事卡片显示中文行；`data-search` 注入中文、绰号和无间隔号别名（罗尼奥沙利文可命中罗尼·奥沙利文）；NFKC/NFKD/大小写/空白归一化同步到首页、排行榜和赛事筛选；无结果提示改为建议中文名/绰号；12+12 折叠与搜索自动展开保持。
- 赛事名支持资格赛/小组赛确定性派生（英锦赛资格赛、英国女子锦标赛 A组等）；`UK Championship` 主中文名采用球迷常用的“英锦赛”（英国锦标赛作别名）。
- 新增 13 个回归测试：top 64/中国/女子/赛事覆盖、真实快照变体（Mark J Williams、Last, First）、派生赛事名、搜索归一化、页面英文主名 + 中文副标题、JSON-LD、无结果提示、12+12 行为和生产构建 246/1,673/328；全仓 **131 passed**。

## 0.6.1 — 2026-12-04

- 首页球员/赛事默认 12+12，显示全部/收起；搜索归一化（大小写/变音/中文别名）并自动展开匹配。
- 订阅入口首屏化、下载降级为次级；订阅三步中文化并移到 hero 下。
- 排行榜 390px 积分/国家可见、搜索、删除重复 128 大卡；国家中文映射。
- Walkover 解析修复（逗号姓名/标志/胜者），shadow changed 仅 6 个真实更新。
## 0.6.0 — 2026-12-04

- 新增 `/rankings.html`：128 名有排名球员按 position 排序，T126 并列正确，直链球员页；`ItemList` JSON-LD、导航、首页 Ranked 入口、sitemap 与明确空态。
- 球员/赛事页订阅产品化：Google Calendar 一键链接、原生 JS 复制 feed URL（剪贴板不可用时自动选中回退）、Apple/Google/Outlook 订阅说明；无第三方脚本，语言切换与复制脚本隔离。
- 中文详情页收尾：球员页 Next/Live、Head-to-head P/W–L/Last；赛事页 Round N / 四分之一决赛 / Best of N / 状态 pill / 订阅说明 / 面包屑；全部用模板 span + `data-lang`，不触碰根元素。
- 新增回归测试覆盖订阅链接、复制按钮回退、排行榜并列、中文标签与排行榜 sitemap；仅有已排期比赛的球员也显示订阅入口；108 passed。

## 0.5.1 — 2026-12-04

- 女子组 Round-Robin 标 Best of 3（Championship League 仍 Best of 4）；compat 0.5.0 审计 99.4%/missing18 TBD。
## 0.5.0 — 2026-12-04

- 修复「已知一方 + 未知一方」时未知方拿错 UID ID 的问题；恢复 43 场被误丢的比赛，数据回到 246 球员 / 1,673 场。
- 0 重名、0 自战、0 跨轮幽灵冲突；此前 0.4.x 的 225/1,630 是过度丢弃。
- 迁移审计：extra 已 0，missing 预计仅剩 TBD/少量边界；fixture 与 live 同步。
## 0.4.3 — 2026-12-04

- Shoot Out VEVENT 使用 15 分钟，即使源 DTEND 是 3 小时 session；RANKED 仍按实际排名行数。
## 0.4.2 — 2026-12-04

- RANKED 只统计有 position 的已发布球员；Shoot Out 日历事件固定 15 分钟；Round-Robin 标 Best of 4。
## 0.4.1 — 2026-12-04

- in-progress 比赛不再计入 Played/Drawn；RANKED 改为实际发布排名数；sitemap 纳入有排名的无比赛球员。
- 球员页 Date/Live match 中文；无履历球员不再渲染空 facts 列表。
## 0.4.0 — 2026-12-04

- **修复球员 ID/姓名错位**：旧 UID 的 `p<low>-p<high>` 是排序 ID，DESCRIPTION 是比赛顺序；按姓名映射到 API 球员，消除 40% 的幽灵配对/错位比分。
- 修复后 225 球员 / 83 赛事 / 1,630 场；0 重名、0 自战、0 跨轮幽灵冲突。
- no-result（0–0）不计 Finished/Drawn；cancelled tombstone 有 CANCELLED 状态/前缀。
- 比分本人视角、Drawn、胜率口径、过期 Next、未来赛事排序、根 robots、移动端表格、并列排名 T126。
- 事件缺失无结果行显示 No result；fixture 与线上同步。
## 0.3.4 — 2026-12-04

- 恢复 in-progress 三态：部分比分且未完成、结束时间后 6h 内仍显示 In progress；首屏 Live 恢复。
- 无国籍球员不再显示 `International` 段；移动端横滑提示只在小屏/中文显示。
- 跨轮同 pair 冲突保留较晚结果并在事件页标 conflict；no_result_count 传入事件模板。
- fixture 218/83/1636；新增 no-result/quarantine/cancelled 回归测试（75）。
## 0.3.3 — 2026-12-04

- 取消 tombstone 的 VEVENT 增加 CANCELLED 状态/摘要；删除 self-match 取消项。
- Shoot Out 按 15 分钟场次生成，不再重叠 3 小时。
- 排名并列显示 T126；根 robots/sitemap、No result、移动端 grid 修复。
- 详情页关键表头/按钮中文；fixture 218/83/1634。
## 0.3.2 — 2026-12-04

- 无结果 0–0 不再算 Finished/平局：`has_result/is_no_result`、No result 文案、战绩排除、事件计数。
- 跨轮同 pair 冲突 quarantine（UK Women's / Australian Women's），不再发布不可能的重复对阵。
- 更新 production fixture 到 218/83/1634。
## 0.3.0 — 2026-12-04

- **P0 中文白屏**：语言切换类从 `<html>` 改为 `data-lang`，避免 `.lang-zh{display:none}` 隐藏根元素；中文/英文/切换/持久化实测通过。
- **P0 数据真实性**：只在源有明确 `Winner:` 时判定完赛；`Match Unfinished` 保留 Live；已结束的 2–2 平局计入 Draw；不再从部分比分推断胜者。
- **P0 重复比赛**：球员 ID alias 合并后按 event/round/pair 二次去重；Championship League 同组重复行不再发布。
- **P0 过期 Next/假空态**：Next/On the table 使用构建时刻 + 事件日期过滤；未来赛事排到已结束赛事之前。
- **球员页**：比分按本人视角输出，补 Drawn、胜率口径、最高排名留空；详情页关键中文标签。
- **已结束赛事**：无结果行显示 No result，不再显示 Scheduled；隐藏空 Table 列、单复数、Defending champion 0。
- **SEO/运维**：根 `/robots.txt` 指向 `/almanac/sitemap.xml`；HTML no-store、静态资源 1h 缓存；每日 23:30 cron + health/smoke。
- **数据管线**：production fixture 与 live 同步（218/83/1638/300）；UTC `as_of`。

# Changelog

## Unreleased

- Added `fixtures/real_uk_2026.json`, a 12-player / 1-event / 8-match trimmed
  snapshot of the real 2026 UK Championship, and end-to-end tests against it.
- Fixed the missing-ranking copy: player pages now say "No ranking data in this
  snapshot" instead of implying the player is unranked; empty rank badges are
  omitted from index/event cards.
- Fixed round labels: snooker.org `Distance` is frames-to-win, so `6` is now
  rendered as "Best of 11" (HTML and ICS) instead of "Best of 6".
- Fixed player-page event status (a knocked-out player no longer sees
  "Completed" for a live event), added live counts and live/upcoming rows,
  clear empty-event states, `<time>` semantics, and filtered synthetic
  `TBD`/`Player N` rows out of pages, feeds, counts and the sitemap.
- 58 pytest tests; CI imports and builds both fixtures.

## 0.1.0 — 2026-12-03

- Offline snapshot ingestion into SQLite (`matches` as the single source of truth).
- Player pages, event pages, index, sitemap/robots, Person/SportsEvent JSON-LD.
- Player-level and event-level ICS feeds share one canonical VEVENT (UID/SEQUENCE).
- SEQUENCE changes only when a match's content hash changes; re-runs do not bump.
- Live mode is disabled by default; it requires `--live` + `SNOOKER_LIVE=1` +
  `SNOOKER_REQUESTED_BY`, a cross-process 30s gate, and at most 2 requests per round
  because snooker.org now allows ~2 req/min and production already uses the quota.
- 49 pytest tests; static-only build; no runtime upstream calls.
