# Snooker Almanac — 开发计划（v0.1）

> 状态：**v0.1 已实现并通过本地验收**（2026-12-03）。
> 详细限流策略见 [`docs/RATE-LIMIT.md`](RATE-LIMIT.md)，架构决策见
> [`docs/ADR-0001-static-sqlite.md`](ADR-0001-static-sqlite.md)。

## 产品目标

把「球员日历生成器」升级为可浏览、可订阅的斯诺克数据站：

- **球员页**：排名、赛季战绩、最近/ upcoming 比赛、交手记录、订阅 ICS。
- **赛事页**：轮次/比分、参赛球员、赛事 ICS。
- **赛事级 ICS**：一个赛事一个 feed；与球员级 feed 共用同一 VEVENT/UID/SEQUENCE。
- **静态优先**：页面与 ICS 在构建时生成；运行时 0 上游调用。

## 非目标（v0.1）

实时单杆/直播、票务/赔率、账号体系、付费墙、球员照片/赛事 logo（版权）、
全站多语言（先中英字段，页面英文优先）、逐帧比分、签表 SVG 树、增量构建。

## 客观约束

- **snooker.org 限流极低**：**2 次/分钟（2026-12-03 收紧）**；
  `X-Requested-By` 必须 approved；**线上 calendar 已占用配额**。
- 因此：**页面/ICS 绝不实时调上游**；开发/测试默认 fixture，**不得发真实请求**；
  live 仅 `--live` + `SNOOKER_LIVE=1` 双重开关 + 共享 30s 闸门 + 单轮 ≤2 次；
  默认以离线快照导入为主。
- 许可：非商业免费 + 署名；商用需书面许可。本项目默认非商业，页脚署名
  `Data source: snooker.org`。

## 技术方案（已落地）

- Python 3.11 + SQLite（stdlib）+ Jinja2 静态生成 + `icalendar`；
  不引入 FastAPI/外部服务，预览用 `http.server`。
- 独立仓库（从现有 Snooker-Calendar 复制代码作参考，但新历史）；
  不修改原仓库 main，不部署。
- 目录：

  ```
  almanac/
    db.py        # schema / PRAGMA user_version migrations / read projections
    models.py    # 纯 dataclass + 时间/状态/slug 辅助
    snapshot.py  # fixture 校验/事务 upsert + live 适配器 + 30s 文件闸门
    ics.py       # 唯一 VEVENT 生成器 + 球员/赛事 feed
    build.py     # 页面 / JSON-LD / sitemap / robots / assets
    cli.py       # ingest / snapshot import / build / serve / doctor
    templates/
    static/
  fixtures/sample_season.json
  tests/         # 网络被 conftest 硬阻断
  docs/
  ```

- 数据表：`players` / `events` / `rounds` / `matches` / `rankings_history` /
  `sync_runs` / `meta`；`matches` 为单一事实源。
- 稳定键：`(event_id, round, match_no)`；
  UID `snooker-{event_slug}-r{round}-m{match_no}@snooker-calendar`。
- SEQUENCE：内容指纹变化才 +1，存 DB；重跑不 bump；改比分只 bump 该场。
- 内容指纹：渲染后的 VEVENT 去掉 `DTSTAMP`/`LAST-MODIFIED`/`SEQUENCE` 后排序
  SHA-256；**排名/排名赛冠军数不进入 VEVENT**，因此不参与 hash。
- 事件 ICS：与球员 ICS 使用同一 `render_match_vevent()`（同一 UID/SEQUENCE），
  只是筛选集合与日历级元数据不同。
- 构建产物：`dist/index.html`、`dist/players/*.html`、`dist/events/*.html`、
  `dist/ics/*.ics`、`sitemap.xml`、`robots.txt`、`assets/style.css`。

## 阶段进度

1. **M1 — 数据层** ✅
   - [x] SQLite schema v1 + `PRAGMA user_version` migrations
   - [x] fixture 校验 + 事务 upsert + tombstone
   - [x] `content_hash` / `sequence` / `uid` 落库
   - [x] 幂等、只 bump 改比分场次、排名变化不 bump 的测试
2. **M2 — 页面与事件 ICS** ✅
   - [x] 首页 / 球员页 / 赛事页模板与响应式样式
   - [x] 球员页与赛事页互链
   - [x] 事件级 ICS + 球员级 ICS 共用 VEVENT
   - [x] JSON-LD（Person / SportsEvent / WebSite）
   - [x] sitemap.xml / robots.txt / 页脚署名
3. **M3 — live 适配器 / CLI / 文档** ✅
   - [x] 跨进程 `flock` + timestamp 闸门（≥30s）
   - [x] 单轮 ≤2 次请求；`X-Requested-By` 从 `SNOOKER_REQUESTED_BY` 读取
   - [x] `--live` + `SNOOKER_LIVE=1` 双重开关；默认禁用
   - [x] `ingest` / `snapshot import` / `build` / `serve` / `doctor`
   - [x] README / ADR / RATE-LIMIT / PLAN
4. **M4 — 示例数据 / 验收** ✅
   - [x] `fixtures/sample_season.json`：6 球员、2 赛事、每赛事 2 轮、8 场比赛
   - [x] 49 个 pytest 用例（含 CLI smoke、JSON-LD、sitemap、限流器单测）
   - [x] `doctor` 检查 UID/哈希/序列/feed 一致性
   - [x] 实际运行 ingest → build → serve 抽查
5. **M5 — 真实数据 QA / fixture 固化** ✅
   - [x] 用 2026 UK Championship 真实快照（t=5/6/9/12）构建 `dist-real` 并抽查
     UK 页 22 场、ICS、球员页、sitemap/JSON-LD、4 个空赛事页
   - [x] 裁剪 `fixtures/real_uk_2026.json`：12 球员 / 1 赛事 / 8 场，
     保留真实 ID、名字、比分、轮次与时间；无 ranking
   - [x] `tests/test_real_snapshot.py`：ingest 幂等、真实比分进 HTML、
     ICS 可解析且球员/赛事 VEVENT 一致、无排名页、空态、占位球员过滤
   - [x] 修复：rankings 缺失文案、`Distance` 语义（6 → Best of 11）、
     球员页赛事状态、TBD 占位页、live 计数与 live/upcoming 列表、
     `<time>` 语义
   - [x] 58 个 pytest 用例全绿

## 验收（已实际运行）

- [x] `.venv/bin/python -m pytest -q` 全绿（58 passed，含真实快照测试）。
- [x] `python -m almanac ingest --fixture fixtures/sample_season.json --db data/dev.db`
      产出 6 players / 2 events / 4 rounds / 8 matches；重复执行 8 unchanged。
- [x] `python -m almanac build --db data/dev.db --out dist`
      产出完整 dist（页面、8 个 ICS、sitemap、robots、assets）。
- [x] `python -m almanac serve --dir dist --port 8091` 可访问；
      `.ics` 以 `text/calendar` 返回。
- [x] 事件 ICS 与球员 ICS 中同一场比赛 UID/SEQUENCE 一致（测试逐字节比较 VEVENT）。
- [x] 页面含 JSON-LD、sitemap、署名；构建路径不触发上游。
- [x] `git log --oneline` ≥3 个提交；`git status` 干净；dist/data/.venv 已忽略。
- [x] 真实快照抽查：UK 页 22 场真实比分/轮次/球员链接；事件 ICS 22 个
      VEVENT、UID/SEQUENCE 唯一且与球员 ICS 逐字节一致；无 ranking 球员页
      显示明确的“本快照无排名数据”；4 个空赛事页空态合理。

## 验收命令（可复现）

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m almanac ingest \
  --fixture fixtures/sample_season.json --db data/dev.db
.venv/bin/python -m almanac build \
  --db data/dev.db --out dist \
  --base-url https://snookeralmanac.arkady14.site
.venv/bin/python -m almanac serve --dir dist --port 8091
.venv/bin/python -m almanac doctor

# 真实快照（12 球员 / 1 赛事 / 8 场，无网络）
.venv/bin/python -m almanac ingest \
  --fixture fixtures/real_uk_2026.json --db data/real-qa.db
.venv/bin/python -m almanac build \
  --db data/real-qa.db --out dist-real \
  --base-url https://snookeralmanac.arkady14.site
```

## 限流策略（live，2026-12-03 修订）

- **上游约 2 次/分钟，且线上 calendar 已占用配额**；本仓库默认完全禁用 live。
- 只有同时满足以下三条才允许发请求：
  1. 显式 `--live`；
  2. `SNOOKER_LIVE=1`；
  3. `SNOOKER_REQUESTED_BY` 为 approved 值。
- 跨进程共享闸门（文件锁 + timestamp）：请求开始间隔 **≥30s**；
  单轮最多 **2 次**请求；间隔与预算均为硬上限，调用方不能调低/调高。
- 先 `t=5` 取赛季事件，再取**一个**赛事 `t=6`；失败最多重试 1 次，
  重试会消耗第 2 个槽位，因此可能放弃赛事请求。
- 任何页面/ICS/build 请求都不触发上游；只读 SQLite。
- 测试与 CI 不联网；`tests/conftest.py` 直接阻断 socket。
- 不做 cron/systemd/APScheduler 调度；live 是人工应急路径。
- 详细运行手册与失败处理见 [`docs/RATE-LIMIT.md`](RATE-LIMIT.md)。

## 已知限制 / v0.2 候选

- 数据新鲜度取决于最后导入的快照，没有按请求刷新。
- 全量构建；未做脏 feed 增量构建。
- 多赛季归档、中文 UI、排名历史曲线、签表 SVG、OG 图均未实现。
- SQLite 单写者；并发 ingest 需由运维串行化。
- live 适配器只更新单个赛事，不补球员档案/轮次元数据。
- `dist-real` 由本地真实快照生成，未纳入版本库；可重复性由
  `fixtures/real_uk_2026.json` 与对应测试保证。
- 生产 canonical/sitemap/webcal 必须显式传 `--base-url`；默认
  `http://127.0.0.1:8091` 仅用于本地预览。

## 参考

- `_audit-reports/17a-snooker-球员页赛事页ICS.md`
- `_audit-reports/11b-snooker-复审.md`（3 个 P1 的修复口径）
- [ADR-0001](ADR-0001-static-sqlite.md)
- [RATE-LIMIT.md](RATE-LIMIT.md)
