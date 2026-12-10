# Snooker Calendar · 斯诺克日历

**在线测试预览（服务器，非本地，每日 23:30 CST 自动更新）：<https://snookerapis.arkady14.fun/almanac/>**

[English](README.md) · **中文**

一个**静态**斯诺克日历网站，提供球员资料、赛事签表和比分，以及可订阅的 ICS 日历。构建时读取离线快照，运行时**不调用任何上游 API**，不需要数据库服务，也不需要前端框架。

- 数据来源：snooker.org（经现有生产日历的 ICS / 球员 API 反推）
- 站点：纯静态 HTML + 一份 CSS，小屏/暗色/打印都有适配
- 日历：每个球员、每个赛事一条 ICS；同一场比赛 UID 稳定，更新不重复
- 许可：非商业使用，页面保留 snooker.org 署名

`backend/` 继续提供旧订阅服务，`frontend/` 保留原版 Vue 页面，
`almanac/` 负责构建新版静态站。后端使用 `backend/requirements.lock`，
新版构建使用根目录 `requirements.txt`，请分别安装在两个 Python 环境中。
参见[原版项目说明](docs/legacy-calendar.md)和[发布及订阅迁移方案](docs/MIGRATION.md)。

## 预览独立新版前端

```bash
python -m almanac snapshot import --fixture fixtures/production_snapshot.json --db data/frontend-preview.db
python -m almanac build --frontend new --db data/frontend-preview.db --out build/frontend-v2
python -m almanac serve --dir build/frontend-v2
```

打开 <http://127.0.0.1:8091/>。首页提供世界排名、球员和赛事搜索，以及 Google 日历、Apple 日历和复制订阅链接。页面支持简体中文、英文和手机浏览。部署时用公开 HTTPS 地址（含部署子路径）作为 `--base-url`，让日历客户端能够读取订阅。

首页「查找球员日历」旁的「查看月历」可打开实验月视图。月历按北京时间归档比赛，选择任意日期可查看当天的完整清单。缺少开赛时间的比赛另列为待定。

在发布任务的环境中设置 `SNOOKER_ALMANAC_FRONTEND=new`，后续更新即可持续发布新版。默认构建经典版，也可以通过 `--frontend classic` 显式选择。替换旧网页时，保留旧域名上 `/static/{player_id}.ics` 和 `/api/calendar/{player_id}` 的现有路由及更新任务。日历后端的切换见[迁移方案](docs/MIGRATION.md)。

## 当前真实数据（2026-12-03 快照）

| 指标 | 数量 |
|---|---|
| 快照球员 | 247（发布 246；过滤 TBD/无名重复） |
| 赛事 | 83 |
| 比赛 | 1,675 |
| 世界排名 | 128（来自生产 players API） |
| ICS | 328 |
| 静态文件 | 约 666 |

生产数据链路：**现有生产日历 → `/api/players?limit=200` + `/api/calendar/{id}` → 去重/解析 → 快照 → SQLite → 静态站**。

**不调用 snooker.org**，因此不会和线上日历争抢 2 次/分钟的配额。日常更新建议每天只读生产端点一次，失败则保留上一版。

## 中文名、绰号与搜索

`almanac/name_zh.py` 是人工整理的中文展示/搜索层：**114 名球员**（排名前 64 的男球员、快照内全部中国大陆/香港球员、女子名将）和 **29 项基础赛事**（另自动派生资格赛/小组赛）。例如 `Ronnie O'Sullivan` → 罗尼·奥沙利文（火箭）、`Judd Trump` → 贾德·特鲁姆普（小特）、`Ding Junhui` → 丁俊晖、`UK Championship` → 英锦赛、`International Championship` → 国锦赛。

- 每条都有 `source`（`人工整理` / `Wikipedia` / `官方中文名`）；不确定的新人不写，页面保留英文，不猜译。
- 构建时只做**内存注入**：不写 SQLite、不改 slug/UID/ICS、不覆盖英文主名；生产数量保持 246 球员 / 83 赛事 / 1,675 场 / 328 条 ICS。
- 英文仍是 `<title>`、`<h1>`、JSON-LD `name` 的主名；中文作为 h1 副标题、卡片中文行、meta description 提示和 JSON-LD `alternateName`。
- 搜索归一化 NFKC（全角）/ NFKD（变音）/ 大小写 / 空白，并自动加入无间隔号别名，输入 `罗尼奥沙利文` 也能命中 `罗尼·奥沙利文`；火箭、小特、塞大师、巫师、金左手、萝卜、魔术师、小钢炮、比利时子弹、囧哥，以及英锦赛、国锦赛、世锦赛等中文简称，在首页、排行榜、赛事筛选都可命中。原有 12+12 折叠在搜索时自动展开的行为保持不变。

## 移动端体验

- 球员页 ≤620px：近期比赛/完整赛程改为静态紧凑行，日期、对手、比分、状态同屏显示，比分不依赖 JS；桌面端保留完整表格列，球员页重复的横滑提示不再出现。
- 首页 ≤620px：球员搜索框吸顶，展开全部 246 人后仍能随时筛选；列表尾部新增“↑ 回到顶部”，原“收起”保留。12+12 折叠、搜索自动展开、无 JS 时的全量列表行为不变。
- 排行榜在 ≤620px 隐藏已无溢出的横滑提示；赛事页 hero 的中文类型与地点独立显示（如 `赛事 · 2026 · 斯诺克`、`York · 英格兰`），英文数据名保持原样。
- 首页在订阅说明之后新增**今晚 / 本周（北京时间 UTC+8）**：今晚为今天 18:00 至次日 06:00、本周为今天起 7 个自然日，均只取未开始/进行中的比赛并按时间排序（各最多 12 场）；时间在构建时固定为北京时间，不受设备时区或页首切换影响，手机端纵向卡片不横滑。

## 快速开始

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 方式 A：从生产端点反推（需要网络；只读生产，不碰 snooker.org）
.venv/bin/python -m almanac.cli import-production \
  --base-url https://snookerapis.arkady14.fun \
  --ics-dir /tmp/prod-ics \
  --players-json /tmp/prod-players.json \
  --out fixtures/production_snapshot.json \
  --db data/prod.db --site-out dist-prod

# 方式 B：完全离线，用仓库里的快照重建
.venv/bin/python -m almanac.cli snapshot import \
  --fixture fixtures/production_snapshot.json --db data/prod.db
.venv/bin/python -m almanac.cli build \
  --db data/prod.db --out dist-prod \
  --base-url https://snookeralmanac.arkady14.site

# 预览（ICS 以 text/calendar 提供）
.venv/bin/python -m almanac.cli serve --dir dist-prod --port 8091
```

打开 <http://127.0.0.1:8091/>。首页支持球员筛选；空球员/空赛事不展示订阅按钮；未知路径显示自定义 404。

## 常用命令

```bash
# 导入 JSON 快照（幂等）
python -m almanac.cli snapshot import --fixture fixtures/production_snapshot.json --db data/prod.db

# 渲染静态站 + ICS
python -m almanac.cli build --db data/prod.db --out dist-prod --base-url https://snookeralmanac.arkady14.site

# 本地预览
python -m almanac.cli serve --dir dist-prod --port 8091

# 离线健康检查（不联网）
python -m almanac.cli doctor --db data/prod.db

# 手动全季自取数：只打印计划，不联网（真实运行见 docs/SELF-INGEST.md）
python -m almanac ingest-season --season 2026 --dry-run \
  --seed-players fixtures/production_snapshot.json

# 从生产日历反推（只读生产 endpoints）
python -m almanac.cli import-production --ics-dir /tmp/prod-ics --players-json /tmp/prod-players.json \
  --out fixtures/production_snapshot.json --db data/prod.db --site-out dist-prod
```

## 部署

`deploy/` 已备好：

- `nginx.conf`：静态站点 + `/ics/` 的 `text/calendar` + 安全响应头
- `snooker-almanac-build.service` / `.timer`：每日构建（默认 04:30 UTC）
- `update-snapshot.sh`：导入快照 → 构建 → 原子切换 `current`
- `healthcheck.sh`：检查首页、sitemap、一条 ICS
- `DATA-PIPELINE.md`：数据链路、cron、回滚

**上线前需要人工确认**：DNS、TLS 证书、nginx 目录、cron 时间、生产端点只读权限。部署包本身不包含生产变更。

## 架构

```
snapshot JSON / production endpoints
        ↓  almanac.snapshot.ingest_snapshot
SQLite (data/prod.db)
        ↓  almanac.build.build_site
dist-prod/  index.html · rankings.html · players/*.html · events/*.html · ics/*.ics · sitemap.xml
```

- `almanac/import_prod.py`：生产 ICS/players → 快照
- `almanac/snapshot.py`：快照校验/幂等导入
- `almanac/build.py`：页面、排行榜、JSON-LD、sitemap、robots、404
- `almanac/name_zh.py`：人工整理中文名/绰号/赛事别名（每条带 source）
- `almanac/ics.py`：稳定 UID/SEQUENCE 的 ICS
- `almanac/templates/`、`almanac/static/`：Jinja2 + 单 CSS

## ICS 约定

- 每个球员/赛事一个 feed；空 feed 不再生成/展示。
- 同一场比赛在赛事/球员 feed 中共用 UID；内容哈希相同则字节一致。
- `SEQUENCE` 随比赛变更递增；时间为 UTC，客户端本地化。
- `REFRESH-INTERVAL` / `X-PUBLISHED-TTL` 为 6 小时。

## 测试

```bash
.venv/bin/python -m pytest -q
```

当前 **162 passed**：真实 UK fixture、快照幂等、页面/JSON-LD、ICS 解析与一致 UID、排行榜/并列、订阅链接与复制回退、详情页中文标签、空态、404、生产快照解析（不联网），以及 top 64/中国球员/女子/赛事中文覆盖、NFKC/NFD 搜索归一化、绰号命中、英文主标题 + 中文副标题、JSON-LD `alternateName`、移动端表格/吸顶搜索回归、北京时间今晚/本周窗口与上限，以及完整生产构建（246/1,675/328）。

## 限制

- 这是**静态快照**，不是实时比分；默认不做 live 同步。
- 全季自取数（`ingest-season`）是**人工、配额受限**路径，0.9.0 尚未实际运行；
  使用前请读 [`docs/SELF-INGEST.md`](docs/SELF-INGEST.md)。
- 排名只来自生产 players API 的 top 128；资格赛球员无排名。
- 导航与详情页静态标签已双语；上游球员/赛事名保留英文主名，`almanac/name_zh.py` 有人工确认条目时显示中文副标题/别名；不确定的新人不猜译。
- 中文名/绰号只做展示与搜索别名，不替代英文主名，也不作为页面唯一标题。
- 未实际部署；DNS/证书/cron 需要人工审查。
- 非商业 + 署名；snooker.org 数据版权归其所有。

## 目录

```
almanac/            # CLI、快照、构建、ICS、模板、静态资源
fixtures/           # 真实/示例快照
tests/              # 162 个离线测试
deploy/             # nginx/systemd/更新/健康检查/数据管线
dist-prod/          # 构建产物（gitignore）
```
