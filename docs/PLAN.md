# Snooker Almanac — 开发计划（v0.1）

## 产品目标

把「球员日历生成器」升级为可浏览、可订阅的斯诺克数据站：

- **球员页**：排名、赛季战绩、最近/ upcoming 比赛、交手记录、订阅 ICS。
- **赛事页**：签表/轮次/比分、参赛球员、赛事 ICS。
- **赛事级 ICS**：一个赛事一个 feed；与球员级 feed 共用同一 VEVENT/UID/SEQUENCE。
- **静态优先**：页面与 ICS 在构建时生成；运行时 0 上游调用。

## 非目标（v0.1）

实时单杆/直播、票务/赔率、账号体系、付费墙、球员照片/赛事 logo（版权）、全站多语言（先中英字段，页面英文优先）。

## 客观约束

- **snooker.org 限流极低**：**2 次/分钟（2026-12-03 收紧）**；`X-Requested-By` 必须 approved；线上 calendar 已占用配额。
- 因此：**页面/ICS 绝不实时调上游**；开发/测试默认 fixture，**不得发真实请求**；live 仅 `--live` + `SNOOKER_LIVE=1` 双重开关 + 共享 30s 闸门 + 单轮≤2 次；默认以离线快照导入为主。
- 许可：非商业免费 + 署名；商用需书面许可。本项目默认非商业，页脚署名 `Data source: snooker.org`。

## 技术方案

- Python 3.11 + SQLite（stdlib）+ Jinja2 静态生成 + `icalendar`。
- 独立仓库（从现有 Snooker-Calendar 复制代码，但新历史）；不修改原仓库 main，不部署。
- 目录：
  ```
  almanac/
    db.py        # schema/migrations
    models.py    # dataclasses
    snapshot.py  # fixture/live ingestion（限流）
    ics.py       # 球员/赛事 ICS
    build.py     # 页面/sitemap/JSON-LD
    cli.py       # ingest/build/serve/doctor
    templates/
  fixtures/sample_season.json
  tests/
  ```
- 数据表：players/events/matches/rankings_history；`matches` 为单一事实源。
- 稳定键：`(event_id, round, match_no)`；UID `snooker-{event_slug}-r{round}-m{match_no}@snooker-calendar`。
- SEQUENCE：按 `content_hash` 变化 +1，存 DB；重跑不 bump。
- 事件 ICS：与球员 ICS 使用同一 VEVENT 生成器（同一 UID/SEQUENCE），只是筛选集合不同。
- 构建产物：`dist/index.html`、`dist/players/*.html`、`dist/events/*.html`、`dist/ics/*.ics`、`sitemap.xml`、`robots.txt`、`assets/style.css`。

## 阶段

1. **M1**：schema + fixture ingest + 测试（幂等、hash、sequence）。
2. **M2**：球员/赛事页 + 事件 ICS + sitemap/JSON-LD。
3. **M3**：live 适配器（限流、header、错误计账）+ CLI/serve + 文档。
4. **M4**：示例数据/性能/可访问性/验收。

## 验收

- `pytest` 全绿；`python -m almanac build` 产出完整 dist；`serve` 可浏览。
- 重跑 ingest 不产生重复/不必要 SEQUENCE；改比分只 bump 该场。
- 事件 ICS 与球员 ICS 中同一场比赛 UID/SEQUENCE 一致。
- 页面含 JSON-LD、sitemap、署名；无实时上游调用。

## 限流策略（live）

- 单例文件锁 + 跨进程共享 timestamp 文件；请求间隔 ≥30s（2/min，不留余量）；单轮最多 2 次请求；`--live` 必须同时设置 `SNOOKER_LIVE=1`，且文档明确「线上 calendar 已占用配额，默认不要开」。
- 先 `t=5` 取赛季事件，再逐事件 `t=6` 取比赛；结果落库；失败重试 2 次、指数退避。
- 任何页面/ICS 请求都不触发上游；只读 SQLite。
