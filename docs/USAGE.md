# PharmRadar（药研雷达）使用手册

> 本手册面向开发者与日常情报运营人员，完整涵盖 **环境配置、多源增量/断点采集 CLI、LLM 研判配置、六大中文看板操作、数据导出以及 REST API 速查**。

---

## 1. 环境准备与 `.env` 配置

### 1.1 同步依赖与初始化数据库

确保已安装 Python `>=3.11` 与 `uv`（包管理器），在项目根目录执行：

```powershell
# 1. 安装所有依赖并自动生成 .venv
uv sync

# 2. 复制环境变量模板（若尚未创建 .env）
Copy-Item config\.env.example .env

# 3. 执行数据库迁移（创建全部 19 张核心表与 3 张 SQLite FTS5 全文索引）
uv run alembic upgrade head

# 4. 导入精选抗癌药白名单数据源（37 个精选库/监管源/公众号）
uv run python -m src.cli seed-sources --file 数据信息源汇总.xlsx
```

### 1.2 `.env` 环境变量详解

编辑根目录 `.env` 文件：

```ini
# 运行环境：local / staging 开启 /docs；production 自动隐藏 Swagger 文档
ENVIRONMENT=local

# 异步数据库连接串（默认本地 SQLite WAL；生产可无缝切换 postgresql+asyncpg://...）
DATABASE_URL=sqlite+aiosqlite:///./data/pharm_intelligence.db
LOG_LEVEL=INFO

# ===== OpenAI 兼容大模型配置（M4 LLM 摘要与终点抽取）=====
openai_baseurl=https://api.openai.com/v1
openai_apikey=your_api_key_here
model=gpt-4o-mini

# ===== 可选：NCBI PubMed API Key（不填限 3 req/s，免费申请填入后提速至 10 req/s）=====
# INGESTION_NCBI_API_KEY=your_ncbi_key
```

**常见兼容模型配置示例：**
- **DeepSeek**：`openai_baseurl=https://api.deepseek.com/v1`，`model=deepseek-chat`
- **通义千问 (DashScope)**：`openai_baseurl=https://dashscope.aliyuncs.com/compatible-mode/v1`，`model=qwen-plus`
- **本地 Ollama**：`openai_baseurl=http://127.0.0.1:11434/v1`，`openai_apikey=ollama`，`model=qwen2.5:14b`

---

## 2. 数据采集与日常运维（CLI 手册）

所有采集与报告命令统一通过 `uv run python -m src.cli` 调用，内置**水位线增量、断点续传、快照哈希跳过与事件指纹防重**，可随时中断并安全重复执行。

### 2.1 首次冷启动推荐顺序（5 步跑通全图谱）

```powershell
# Step 1：拉取近 90 天更新的肿瘤干预性临床试验（~1 万条，每页自动存断点）
uv run python -m src.cli sync clinical-trials --days 90

# Step 2：从临床试验中清洗提取抗癌药物、研发代号别名与申办机构
uv run python -m src.cli sync extract-drugs

# Step 3：按试验关联度对 Top 热门药物补充 ChEMBL ID、作用机制与 UniProt 靶点
uv run python -m src.cli sync chembl-uniprot --limit 100

# Step 4：拉取近 365 天 FDA NDA/BLA 抗癌药获批记录（生成 L1/P0 级雷达事件）
uv run python -m src.cli sync openfda --days 365

# Step 5：按优先级拉取相关 PubMed 文献题录与预印本标记
uv run python -m src.cli sync pubmed --limit 50
```

### 2.2 日常增量追新、断点续传与分阶段回填

```powershell
# 日常增量（不传参数：自动读取上次成功水位线并回叠 2 天防漏）
uv run python -m src.cli sync clinical-trials
uv run python -m src.cli sync extract-drugs
uv run python -m src.cli sync openfda

# 如果中途断网或 Ctrl+C 中断，从最后落盘的一页无缝继续
uv run python -m src.cli sync clinical-trials --resume

# 分阶段按历史时间切片补录（有 --to 封口，不会干扰日常追新水位线）
uv run python -m src.cli sync clinical-trials --from 2026-01-01 --to 2026-06-30

# 分批继续富集尚未查过 ChEMBL 的药物（已查过的自动跳过；加 --force 强制重查）
uv run python -m src.cli sync chembl-uniprot --limit 200
```

### 2.3 企业披露、药企新闻稿与专利到期日

药企跟踪名单统一维护在 `backend/config/pharma_watchlist.json`（涵盖美股礼来、默沙东、阿斯利康、BMS、辉瑞、强生、诺华、艾伯维、安进、吉利德、Moderna、百济神州，以及非美股/港股/A 股头部药企罗氏、第一三共、恒瑞医药、信达生物、康方生物、科伦博泰）。

```powershell
# 同步重点药企的 SEC EDGAR 8-K/6-K/10-Q 披露（L3 级证据；加 --include-annual 可同时抓取 10-K/20-F 年报）
uv run python -m src.cli sync sec-edgar --days 90
# uv run python -m src.cli sync sec-edgar --days 365 --include-annual --priority P0

# 批量拉取配置清单内药企官方 IR 与 Newswire RSS（自动按肿瘤词典/药物别名过滤并关联机构）
uv run python -m src.cli sync pharma-news
# 仅拉取港股 / 非美股药企或指定公司：
# uv run python -m src.cli sync pharma-news --market HKEX
# uv run python -m src.cli sync pharma-news --company roche --company daiichi_sankyo

# 同步港交所披露易（HKEXnews）18A 及两地上市抗癌药企自愿性/临床/BD 公告（百济、恒瑞、信达、康方、科伦博泰等）
uv run python -m src.cli sync hkexnews --days 90
# uv run python -m src.cli sync hkexnews --company innovent --company akeso

# 同步 FDA Orange Book 小分子专利到期日（支持在线下载或传入本地 --file）
uv run python -m src.cli sync orange-book
# uv run python -m src.cli sync orange-book --file data/orangebook.zip

# 接入任意临时 RSS / Atom XML 订阅源（默认过滤肿瘤关键词或已知抗癌药）
uv run python -m src.cli sync rss --url "https://example.com/feed.xml" --source "FierceBiotech"
# 不过滤全量导入可加 --all：
uv run python -m src.cli sync rss --url "https://example.com/feed.xml" --source "肿瘤资讯" --all
```

### 2.4 LLM 智能研判与周报自动生成

```powershell
# 对未经过 LLM 加工的高优先级事件生成中文标题/摘要，并抽取 OS/PFS/ORR/TRAE 终点
# （已处理事件自动打标跳过，不会重复消耗 Token；加 --force 可重跑）
uv run python -m src.cli report enrich-llm --limit 20

# 生成《全球抗癌药研发情报周报》（默认统计近 7 天，保存至 data/reports/weekly_YYYY-MM-DD.md）
uv run python -m src.cli report weekly --days 7

# 财报季 Pipeline 快照季度对账（比对上期快照与临床库，输出管线终止滞后/降期/静默移除预警报告）
uv run python -m src.cli report reconcile-pipeline --file config/pipeline_snapshot.example.json
# uv run python -m src.cli report reconcile-pipeline --file data/innovent_2026q1.json --previous data/innovent_2025q4.json
```

---

## 3. Web 六大中文看板与日常操作指南

### 3.1 启动 Web 服务

```powershell
# 开发模式启动（热重载）
uv run uvicorn src.main:app --reload

# 指定端口或局域网访问
uv run uvicorn src.main:app --host 0.0.0.0 --port 8000
```

启动后浏览器访问 **http://127.0.0.1:8000**。

### 3.2 六大页面功能说明

| 页面路径 | 名称 | 核心用途与操作提示 |
| :--- | :--- | :--- |
| `/` | **全球态势概览** | 查看在库药物/靶点/试验/FDA 获批/事件/文献核心大盘指标、阶段与模态分布图、Top 12 热门靶点图及启用信源健康状态。 |
| `/radar` | **重大突破与风险雷达** | 按事件类型、重要度（`P0/P1/P2`）、证据等级（`L1–L4`）筛选；勾选**“仅看失败/安全性风险”**聚焦试验终止/暂停；顶部支持一键**下载本周研报 (.md)** 及导出 CSV/Excel。 |
| `/drugs` | **抗癌药物资料库** | 支持 FTS5 全文检索 + 别名穿透（如输入 `AZD9291` 命中 `Osimertinib`、`DS-8201` 命中 `Trastuzumab Deruxtecan`），按模态、靶点基因过滤，支持列表导出 CSV/Excel。 |
| `/drugs/{id}` | **单药全景档案** | 穿透查看单个药物的 ChEMBL/UNII、作用靶点与 MoA、全部别名、FDA 获批历史、关联临床试验与 PubMed 文献；右上角可一键**下载 Markdown 单药调研档案**。 |
| `/trials` & `/trials/{nct_id}` | **临床试验追踪** | 输入 `NCT...` 直达或关键词全文搜索；详情页展示**字段变更 Diff 审计时间轴**（清晰对照前后状态变化）、关联药物及官方原文链接。 |
| `/evidence` | **医学证据与终点** | 全文检索 PubMed 文献与预印本（带预印本标签），并汇总 LLM 提取的结构化 `OS / PFS / ORR / HR / TRAE` 终点记录。 |
| `/admin` | **采集与复核管理** | ① **HITL 人工投喂**：粘贴公众号、CDE 截图文字或会议快讯直接入图谱（可选调用 LLM）；<br>② **RSS 抓取**：在线输入 RSS URL 即时拉取；<br>③ **人工复核队列**：对 ChEMBL 未命中的 `PENDING` 代号执行“确认有效”或“标记剔除”；<br>④ 查看近期 `sync_run` 日志与 37 个信源水位线。 |

---

## 4. REST API 速查表

在 `ENVIRONMENT=local` 或 `staging` 下，可直接访问 **http://127.0.0.1:8000/docs** 进行交互调试：

| 方法与路径 | 说明 | 常用查询参数 |
| :--- | :--- | :--- |
| `GET /health` | 服务与数据库连通性健康检查 | — |
| `GET /api/v1/sources` | 查询已注册的精选信源 | `tier` (`P0`/`P1`/`T1`/`T2`), `collection_level` (`L1`–`L4`), `is_enabled` |
| `GET /api/v1/drugs` | 全文检索抗癌药物列表 | `q`, `limit`, `offset` |
| `GET /api/v1/drugs/{drug_id}` | 单药全维穿透详情（含靶点/别名/审批/试验/文献） | — |
| `GET /api/v1/trials` | 分页查询临床试验列表 | `phase`, `overall_status`, `limit`, `offset` |
| `GET /api/v1/trials/{nct_id}` | 试验详情（含关联药物、变更 Diff、文献） | — |
| `GET /api/v1/approvals` | 查询监管获批记录 | `agency` (`FDA`/`EMA`/`NMPA`/`PMDA`), `drug_id`, `limit`, `offset` |
| `GET /api/v1/intelligence/events` | 查询雷达事件流 | `event_type`, `severity` (`P0`/`P1`/`P2`), `evidence_tier`, `limit`, `offset` |
| `GET /export/drugs` / `trials` / `events` | 导出表格文件（上限 2,000 行） | `format=csv` 或 `format=xlsx` + 页面同款筛选参数 |
| `GET /drugs/{drug_id}/export.md` | 下载单药 Markdown 档案 | — |
| `GET /reports/weekly.md` | 下载抗癌药研发周报 | `days`（默认 `7`） |

---

## 5. 日常维护与常见问题（FAQ）

### Q1：遇到 `LLM is not configured: set openai_apikey in .env first`？
`.env` 中的 `openai_apikey` 为空。M0–M3 的采集、检索、看板和周报基础聚合均**不需要**填写 API Key；仅在使用 `report enrich-llm` 或 `/admin` 勾选“调用已配置 LLM”时需要填入有效的 Key。

### Q2：同步 `PubMed` 时日志打印 `retryable status 429`？
NCBI 官方对无 API Key 的请求限制为 3 次/秒。系统内置指数退避重试，出现 429 会自动等待 1~2 秒后重发，无需人工干预。如需大批量加速，可在 NCBI 免费申请 Key 并写入 `.env` 的 `INGESTION_NCBI_API_KEY`。

### Q3：如何通过 Windows 任务计划程序实现每周自动更新与出周报？
可以创建一个批处理脚本（如 `weekly_job.bat`）交由 Windows Task Scheduler 每周定时执行：

```bat
@echo off
cd /d C:\Users\wujun\Documents\projects\pharm_intelligence
uv run python -m src.cli sync clinical-trials
uv run python -m src.cli sync extract-drugs
uv run python -m src.cli sync openfda
uv run python -m src.cli sync sec-edgar --days 14
uv run python -m src.cli report weekly --days 7
```

### Q4：二次开发如何运行测试与代码规范检查？

```powershell
# 运行全部异步单元与集成测试
uv run pytest -v

# 运行 Ruff 代码检查与自动格式化
uv run ruff check --fix src tests
uv run ruff format src tests

# 检查数据库迁移是否与模型定义一致
uv run alembic check
```
