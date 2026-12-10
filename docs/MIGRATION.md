# 替代旧 Snooker Calendar 的长期迁移方案

## 合库后的首次网页发布

首发范围为新版静态网页与月历。旧 FastAPI、MySQL、旧 ICS 更新任务及原有订阅域名继续提供日历更新。

1. 在预发布环境用生产快照构建 `--frontend new`，并核对首页、排名、月历及手机上的订阅入口。正式构建时，采用 `https://snookercalendar.arkady14.site` 作为站点 base URL，定时发布环境设置 `SNOOKER_ALMANAC_FRONTEND=new`。
2. 数据更新任务从旧服务已生成的 ICS 与排名数据构建发布快照。优先读取已有文件或只读的 `/static/{id}.ics`。现有脚本使用 `/api/calendar/{id}`，该接口在文件缺失时会现场生成，因此上线前要确认发布任务对已有文件只读。显式传入当前赛季，快照刷新失败时继续使用上一次成功发布。
3. 只切换网页域名所用的静态发布目录，保留上一份网页发布以便回滚。订阅域名上 `/static/{id}.ics`、`/api/calendar/{id}` 以及已公开的 `/almanac/ics/*.ics` 继续可读。
4. 切换前后都检查代表性旧订阅地址的 HTTP 响应与 ICS 内容，并在一轮实际更新后验证变化赛事的 UID 连续、SEQUENCE 不回退。网页回滚通过恢复前一发布目录完成。

以下各阶段适用于后续旧订阅后端迁移。

## 1. 现状：almanac 是旧站的镜像，不是替代品

```
旧 snooker.org 取数 / MySQL / scheduler / FastAPI
        ↓ /api/players + /api/calendar/{id}
almanac import-production → snapshot → static pages + NEW ICS
        ↑
现有订阅者实际仍用旧站 /static/{id}.ics 与 /api/calendar/{id}
```

- 当前快照只从 **Top128 球员的 ICS** 反推，不能保证覆盖「两个非 Top128 球员」的比赛。
- 新 ICS UID 是 `snooker-<event-slug>-r<round>-m<match>@snooker-calendar`；
  旧站是 `snooker-e<EventID>-r<Round>-p<low>-p<high>@snooker-calendar`。
- 直接把 `/static/{id}.ics` 切到新文件，会让客户端把旧事件当成删除、新事件当成新增。

### 实测进度（2026-12-04 0.5.0）

- 旧 feed 128/128 成功；旧/新 VEVENT 3,117/3,117，交集 3,117，覆盖率 **100%**。
- `missing=0`，`extra=0`；未变化内容 diff=0，changed=0（刷新后的 UK QF 已对齐）。
- 128/128 feed UID 完全一致；`/almanac-legacy/` staging 已发布。
- 因此数据/UID 层可进入 Phase 2 影子工程；staging 已发布在 `https://snookerapis.arkady14.fun/almanac-legacy/`，三客户端 shadow 进行中。


| 球员 | 旧 feed VEVENT | 新快照可派生旧 UID | 交集 | 旧有但新缺 |
|---|---|---|---|---|
| 1 | 31 | 31 | 31 | 0 |
| 5 | 18 | 16 | 16 | 2（TBD 占位比赛） |
| 946 | 33 | 48 | 32 | 16（多为非 Top128 对手） |

player 946 的缺口来自仅抓 Top128 feed：旧 feed 有一场 `e2547-r10-p48-p946`，
但 p48 不在当前抓取的球员集合里。**因此必须先做全量取数，不能只改 URL。**

## 2. 目标架构：静态优先 + 兼容 ICS 发布层

```
snooker.org API（新服务自己取数，2 req/min，全局单写者）
        ↓
SQLite / 快照（players, events, rounds, matches, rankings, feed_state）
        ↓  构建
dist/
  players/*.html · events/*.html · sitemap ...
  static/<player_id>.ics          # 旧 UID，旧 URL
  api-calendar/<player_id>.ics    # 旧 /api/calendar 的响应
        ↓ nginx
/static/<id>.ics  → 新 ICS（同 UID）
/api/calendar/<id> → 新 ICS（同 UID）
/almanac/...       → 新前端
```

- **不对每个订阅请求跑 Python/DB**：每天生成兼容 ICS 文件，nginx 直接返回；服务宕机也不影响已生成订阅。
- **旧 URL 不变**：
  - `webcal://snookerapis.arkady14.fun/static/{player_id}.ics`
  - `https://snookerapis.arkady14.fun/api/calendar/{player_id}`
- **旧 UID 不变**：`snooker-e{EventID}-r{Round}-p{min}-p{max}@snooker-calendar`；
  TBD/无球员 ID 时使用旧 fallback（`n{Number}` / `m{MatchID}`）。
- **SEQUENCE 不回退**：首次迁移读取旧 `ics_event_state`（或旧 ICS 的 UID→SEQUENCE），
  新状态从 `max(old+1, now_timestamp)` 起步；之后只对内容变化的事件 +1。
- **内容可以更新，但不能改变 UID 集合语义**：旧订阅者最多看到真实比赛更新，
  不会因为换栈而「全部删除再新增」。
- 新前端和旧订阅解耦：旧 URL 由静态兼容层保住，新页面可独立迭代。

## 3. 分阶段迁移（每阶段有 go/no-go 门槛）

### Phase 0 — 契约冻结（当前）
- 记录旧 URL、UID、SEQUENCE、字段、刷新头、时区、TBD 规则。
- 建立 `compat` 审计：对全部 128 个旧 feed 对比 UID 集合/内容，输出缺口。
- **门槛**：所有旧 feed 的 UID 集合都能被新数据覆盖；缺失项有明确处理（补全或保留旧事件）。

### Phase 1 — 新全量取数（shadow）
- 新服务自己调用 snooker.org：events `t=5`、matches `t=6`、players `t=9`、rounds `t=12`、rankings `t=10`。
- 全局 2 req/min 闸门；单写者；幂等 upsert；失败保留上一版。
- 生产旧 scheduler 暂停（用户已授权暂停 API 请求）或错峰，禁止双取数争配额。
- **门槛**：shadow 快照覆盖旧 feed 的 UID 集合；关键球员（含非 Top128）无缺失。

### Phase 2 — 兼容 ICS 影子发布
- 生成旧 UID 的 `/static` 文件到 **staging 路径**，不动旧 URL。
- 用 Apple/Google/Outlook 实际导入 3 个球员（含一个非 Top128 对手），检查：
  - 无重复/无删除风暴；
  - 日期/比分/场馆/TBD 行为与旧 feed 一致；
  - SEQUENCE 单调。
- **门槛**：连续 3 天 shadow diff 为 0 或只存在可解释的新增。

### Phase 3 — 灰度切换
- nginx 仅把 1 个球员的 `/static/{id}.ics` 与 `/api/calendar/{id}` 指向新文件；
  旧 FastAPI 仍保留，其他球员不动。
- 观察 24–48h 的客户端访问日志/用户反馈；回滚只需改 nginx 一行。
- 扩到 10% → 全部，旧 scheduler 只读/停止取数。

### Phase 4 — 退役
- 新层稳定 2 周后，停止旧 scheduler；
- 保留旧 API/ICS 至少 30 天作为只读回退；
- 迁移 `/api/players` 或旧前端路由，最终下线 MySQL/FastAPI；
- 旧域名/DNS 不变，避免订阅 URL 失效。

## 4. 现有订阅为什么不会失效

1. URL 不动：`/static`、`/api/calendar` 都由 nginx 同路径返回。
2. UID 不动：兼容生成器按旧规则输出；TBD 也按旧 feed 保留。
3. SEQUENCE 只增不减：迁移时从旧状态/时间戳起步。
4. 影子对比先行：不通过 diff 不切。
5. 旧服务保留：nginx 可一键回滚，旧进程/数据库不先删除。

## 5. 为什么不继续用旧 API

- 旧 API/MySQL/scheduler 形成单点技术债；新前端/新订阅耦合。
- 旧代码按 Top128 生成 ICS，天然缺非排名球员比赛；新全量取数才能补齐。
- 新服务可把静态页面、兼容 ICS、数据质量检查统一到一条流水线。

## 6. 近期实现顺序

1. `almanac/compat.py`：旧 UID 生成 + 旧/新 feed 对比（只读，不切线上）。
2. `almanac ingest-full`：从 snooker.org 全量取季，SQLite 存储，2 req/min。
3. 兼容 ICS 生成器 + `feed_state`（旧 UID、SEQUENCE）。
4. staging `/almanac-legacy/` 影子 feed；真实日历客户端验证。
5. nginx 灰度切换；旧服务保留回滚。
