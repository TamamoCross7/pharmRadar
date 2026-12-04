# PharmRadar（药研雷达）REST API 接口文档

> 本文档面向 **PharmRadar（药研雷达）** 前端 SPA 联调与第三方系统集成，完整描述基于 FastAPI 暴露的 `GET /health` 与全部 `/api/v1/*` 接口契约（共 20 个端点）。

---

## 1. 通用约定

### 1.1 Base URL 与开发代理

- **后端本地直连地址**：`http://127.0.0.1:8000`
- **前端开发期约定**：前端通过 `frontend/vite.config.ts` 将 `/api` 与 `/health` 代理转发至 `http://127.0.0.1:8000`，前端代码中使用相对路径（如 `/api/v1/drugs`），严禁硬编码 `http://localhost:8000`。
- **在线交互文档**（`ENVIRONMENT` 为 `local` 或 `staging` 时开放）：
  - Swagger UI：`GET /docs`
  - ReDoc：`GET /redoc`
  - OpenAPI 3.1 Schema：`GET /openapi.json`

### 1.2 数据格式与分页

- **编码**：请求与响应均采用 `application/json; charset=utf-8`（文件导出端点除外）。
- **时间与日期格式**：
  - `datetime`：统一序列化为 UTC ISO-8601 字符串，格式为 `YYYY-MM-DDTHH:MM:SSZ`（如 `2026-12-04T08:00:00Z`）。
  - `date`：`YYYY-MM-DD`（如 `2026-11-15`）。
- **分页参数**：列表接口采用 `limit` + `offset` 偏移分页，默认 `limit=20`（允许范围 `1..100`）、`offset=0`（`>= 0`），响应体统一为 `{"total": number, "items": [...]}`。

### 1.3 错误响应格式

- **业务异常**（`400` / `404` / `409` / `500`）：统一返回 `ErrorResponse` JSON：

```json
{
  "error_code": "DRUG_NOT_FOUND",
  "message": "Drug 999999 was not found."
}
```

常见业务错误码：
- `DRUG_NOT_FOUND`（404）：指定 `drug_id` 不存在。
- `TRIAL_NOT_FOUND`（404）：指定 `nct_id` 不存在。
- `BAD_REQUEST` / `CONFLICT` / `NOT_FOUND` / `INTERNAL_ERROR`。
- **参数校验失败（422 Unprocessable Entity）**：由 FastAPI / Pydantic V2 自动返回标准的 `{"detail": [...]}` 校验错误数组。

---

## 2. 端点总览

| 模块 | 方法 | 路径 | 用途 | 对应前端页面 |
| :--- | :--- | :--- | :--- | :--- |
| 系统 | `GET` | `/health` | 服务与数据库健康检查 | 全局 / 运维探活 |
| 首页大盘 | `GET` | `/api/v1/dashboard/overview` | 全球态势 KPI、图表分布、近期事件与信源健康度 | 全球态势概览 |
| 抗癌药物 | `GET` | `/api/v1/drugs` | 药物检索与多维筛选列表（FTS5 + 别名） | 抗癌药物资料库 |
| 抗癌药物 | `GET` | `/api/v1/drugs/{drug_id}` | 单药全维跨实体档案（靶点/别名/获批/试验/文献） | 单药全景档案 |
| 临床试验 | `GET` | `/api/v1/trials` | 临床试验检索与筛选列表（NCT/FTS5） | 临床试验追踪 |
| 临床试验 | `GET` | `/api/v1/trials/{nct_id}` | 试验详情、关联药物、变更历史与文献 | 临床试验详情 |
| 监管获批 | `GET` | `/api/v1/approvals` | FDA/EMA/NMPA/PMDA 监管获批记录列表 | 获批动态 / 单药档案 |
| 情报雷达 | `GET` | `/api/v1/intelligence/events` | 重大突破与安全性风险事件雷达筛选列表 | 重大突破与风险雷达 |
| 医学证据 | `GET` | `/api/v1/evidence` | 文献/预印本/披露文档全文检索列表 | 医学证据与终点 |
| 医学证据 | `GET` | `/api/v1/evidence/clinical-results` | 结构化临床疗效与安全性终点读出列表 | 医学证据与终点 |
| 数据源 | `GET` | `/api/v1/sources` | 已注册精选抗癌药数据源列表与状态 | 采集与复核管理 |
| 后台管理 | `GET` | `/api/v1/admin/overview` | 后台数据源、近期同步任务与待复核药物队列 | 采集与复核管理 |
| 后台管理 | `PATCH` | `/api/v1/admin/reviews/drugs/{drug_id}` | 人工复核药物实体状态（通过/驳回） | 采集与复核管理 |
| 后台管理 | `POST` | `/api/v1/admin/import/article` | 人工录入公众号/CDE/会议情报文章 | 采集与复核管理 |
| 后台管理 | `POST` | `/api/v1/admin/import/rss` | 按 RSS/Atom XML 链接实时抓取肿瘤文章 | 采集与复核管理 |
| 数据导出 | `GET` | `/api/v1/exports/drugs` | 导出筛选后的药物列表（CSV / XLSX） | 抗癌药物资料库 |
| 数据导出 | `GET` | `/api/v1/exports/trials` | 导出筛选后的临床试验列表（CSV / XLSX） | 临床试验追踪 |
| 数据导出 | `GET` | `/api/v1/exports/events` | 导出筛选后的情报雷达事件（CSV / XLSX） | 重大突破与风险雷达 |
| 数据导出 | `GET` | `/api/v1/drugs/{drug_id}/export.md` | 下载单药 Markdown 深度研判档案 | 单药全景档案 |
| 数据导出 | `GET` | `/api/v1/reports/weekly.md` | 下载自动聚合的中文肿瘤研发情报周报 | 全球态势概览 / 雷达 |

---

## 3. 分模块接口详情

### 3.1 系统健康检查

#### `GET /health`

检查 FastAPI 服务与底层数据库连通性。

- **响应示例（200）**：

```json
{
  "status": "ok",
  "database": "ok",
  "environment": "local"
}
```

---

### 3.2 首页大盘

#### `GET /api/v1/dashboard/overview`

返回全库实时统计 KPI、临床分期/药物模态/热门靶点/事件类型分布（可直接喂给 ECharts）、最新 8 条动态事件与启用信源的健康状态（服务端带 60 秒内存 TTL 缓存）。

- **Query 参数**：无
- **响应结构（`DashboardOverviewResponse`）**：
  - `counts` (`DashboardCounts`)：`drug_count`, `target_count`, `trial_count`, `event_count`, `approval_count`, `evidence_count`, `result_count`, `pending_review_count`（均为 `int`）
  - `phase_dist` (`ChartItem[]`)：`[{"name": "PHASE2", "value": 320}, ...]`
  - `modality_dist` (`ChartItem[]`)：`[{"name": "SMALL_MOLECULE", "value": 1200}, ...]`
  - `top_targets` (`ChartItem[]`)：按关联药物数排序 Top 12 HGNC 靶点
  - `event_type_dist` (`ChartItem[]`)：按事件类型统计分布
  - `recent_events` (`RdEventSummary[]`)：最新 8 条事件
  - `source_health` (`SourceHealthItem[]`)：`code`, `name`, `tier`, `collection_level`, `last_synced_at`, `latest_status`（无运行记录时为 `"NEVER_RUN"`）, `latest_fetched`

---

### 3.3 抗癌药物

#### `GET /api/v1/drugs`

支持 SQLite FTS5 全文搜索、药物别名字典（`entity_alias`）精准/模糊匹配，以及按模态、最高研发阶段、靶点符号、人工复核状态组合筛选，按关联临床试验数量降序分页返回。

- **Query 参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `q` | `string` | 否 | `null` | 搜索关键词（药物标准名 / INN / 研发代号 / 商品名，最大 128 字符） |
| `modality` | `string` | 否 | `null` | 药物模态过滤（见枚举 `DrugModality`，最大 64 字符） |
| `phase` | `string` | 否 | `null` | 最高研发阶段过滤（如 `APPROVED`、`PHASE3`，最大 64 字符） |
| `target` | `string` | 否 | `null` | HGNC 靶点符号精确匹配（忽略大小写，如 `ERBB2`、`EGFR`） |
| `review_status` | `ReviewStatus` | 否 | `null` | 复核状态过滤（`AUTO` / `PENDING` / `VERIFIED` / `REJECTED`） |
| `limit` | `integer` | 否 | `20` | 每页条数（`1..100`） |
| `offset` | `integer` | 否 | `0` | 偏移量（`>= 0`） |

- **响应示例（200，`DrugListResponse`）**：

```json
{
  "total": 1,
  "items": [
    {
      "id": 1,
      "canonical_name": "Trastuzumab deruxtecan",
      "inn_name": "trastuzumab deruxtecan",
      "modality": "ADC",
      "highest_phase": "APPROVED",
      "chembl_id": "CHEMBL4297524",
      "fda_unii": null,
      "pubchem_cid": null,
      "review_status": "VERIFIED",
      "updated_at": "2026-12-04T07:50:00Z",
      "trial_count": 42,
      "targets": ["ERBB2"]
    }
  ]
}
```

#### `GET /api/v1/drugs/{drug_id}`

获取单款药物的完整跨实体档案，串联靶点机制、别名、监管获批、临床试验、文献证据及拓展元数据（如 PubChem 理化属性、FDA Orange Book 专利与独占期等）。

- **Path 参数**：`drug_id` (`integer`) — 药物主键 ID
- **响应结构（200，`DrugDetail`，继承 `DrugSummary` 全部字段，另有）**：
  - `description` (`string | null`)
  - `extra_meta` (`object | null`)：扩展 JSON 元数据（如 `orange_book_patents`、`orange_book_exclusivity`、`pubchem` 等）
  - `created_at` (`datetime`)
  - `targets` (`TargetLinkOut[]`)：`id`, `hgnc_symbol`, `name`, `uniprot_accession`, `action_type`, `mechanism_of_action`, `is_primary`
  - `aliases` (`DrugAliasOut[]`)：`alias`, `alias_type`, `source_name`
  - `approvals` (`DrugApprovalOut[]`)：`agency`, `application_number`, `submission_number`, `brand_name`, `approval_type`, `approval_date`, `source_url`
  - `trials` (`DrugTrialLinkOut[]`)：`nct_id`, `brief_title`, `phase`, `overall_status`, `has_results`, `last_update_posted_date`
  - `evidence_docs` (`LinkedEvidenceOut[]`)：`id`, `doc_type`, `source_name`, `external_id`, `title`, `published_at`, `url`, `evidence_tier`, `is_preprint`
- **错误响应**：`404`（`error_code: "DRUG_NOT_FOUND"`）

---

### 3.4 临床试验

#### `GET /api/v1/trials`

按 `NCT` 编号前缀或 SQLite FTS5 标题/申办方关键词搜索临床试验，支持分期、招募状态、是否已公布结果筛选，按 `last_update_posted_date` 降序返回。

- **Query 参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `q` | `string` | 否 | `null` | `NCT` 编号前缀（如 `NCT03529`）或标题/申办方全文检索词（最大 128 字符） |
| `phase` | `string` | 否 | `null` | 试验分期（如 `PHASE1`、`PHASE2`、`PHASE3`，最大 64 字符） |
| `overall_status` | `string` | 否 | `null` | 招募状态（如 `RECRUITING`、`COMPLETED`、`TERMINATED`，最大 64 字符） |
| `has_results` | `boolean` | 否 | `null` | 是否已在 ClinicalTrials.gov 公布结果 |
| `limit` | `integer` | 否 | `20` | 每页条数（`1..100`） |
| `offset` | `integer` | 否 | `0` | 偏移量（`>= 0`） |

- **响应结构（200，`TrialListResponse`）**：
  - `total` (`int`)
  - `items` (`TrialSummary[]`)：`id`, `nct_id`, `registry_name`, `brief_title`, `phase`, `overall_status`, `enrollment_count`, `last_update_posted_date`, `has_results`, `lead_sponsor_name`, `updated_at`

#### `GET /api/v1/trials/{nct_id}`

获取单条临床试验详情，含研究设计、入组条件/干预措施/主要终点 JSON、关联药物、关键字段变更审计历史（Changelog）及关联文献。

- **Path 参数**：`nct_id` (`string`) — 临床试验注册号（如 `NCT03529110`）
- **响应结构（200，`TrialDetail`，继承 `TrialSummary` 全部字段，另有）**：
  - `official_title`, `study_type`, `start_date`, `primary_completion_date`, `completion_date`, `organization_id`
  - `conditions_json` (`string[] | null`)
  - `interventions_json` (`object[] | null`)
  - `primary_outcomes_json` (`object[] | null`)
  - `locations_json` (`object[] | null`)
  - `created_at` (`datetime`)
  - `drugs` (`TrialDrugOut[]`)：`drug_id`, `canonical_name`, `modality`, `intervention_name`, `arm_role`
  - `changelogs` (`TrialChangelogOut[]`)：`id`, `field_name`, `old_value`, `new_value`, `detected_at`
  - `evidence_docs` (`TrialEvidenceOut[]`)：`id`, `doc_type`, `source_name`, `external_id`, `title`, `published_at`, `url`, `evidence_tier`, `is_preprint`
- **错误响应**：`404`（`error_code: "TRIAL_NOT_FOUND"`）

---

### 3.5 监管获批

#### `GET /api/v1/approvals`

查询 FDA / EMA / NMPA / PMDA 的抗癌药获批记录，按 `approval_date`、`id` 降序分页返回。

- **Query 参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `agency` | `RegulatoryAgency` | 否 | `null` | 监管机构（`FDA` / `EMA` / `NMPA` / `PMDA`） |
| `drug_id` | `integer` | 否 | `null` | 按关联药物 ID 过滤（`>= 1`） |
| `limit` | `integer` | 否 | `20` | 每页条数（`1..100`） |
| `offset` | `integer` | 否 | `0` | 偏移量（`>= 0`） |

- **响应结构（200，`ApprovalListResponse`）**：
  - `total` (`int`)
  - `items` (`ApprovalSummary[]`)：`id`, `drug_id`, `agency`, `application_number`, `submission_number`, `brand_name`, `generic_name`, `approval_type`, `indication_summary`, `approval_date`, `source_url`, `updated_at`

---

### 3.6 情报雷达

#### `GET /api/v1/intelligence/events`

查询重大研发突破与风险预警事件雷达，按 `event_date`、`id` 降序返回。

- **Query 参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `event_type` | `EventType` | 否 | `null` | 事件类型（`risk_only=true` 时此参数被忽略） |
| `severity` | `EventSeverity` | 否 | `null` | 重要度分级（`P0` / `P1` / `P2`） |
| `evidence_tier` | `EvidenceTier` | 否 | `null` | 证据可靠性等级（`L1` / `L2` / `L3` / `L4`） |
| `risk_only` | `boolean` | 否 | `false` | 为 `true` 时仅返回终止与安全搁置类事件（`TRIAL_TERMINATED` / `SAFETY_HOLD`） |
| `q` | `string` | 否 | `null` | 模糊搜索事件英文标题、中文标题或中文摘要（最大 128 字符） |
| `date_from` | `date` | 否 | `null` | 起始事件日期（`YYYY-MM-DD`，含当日） |
| `date_to` | `date` | 否 | `null` | 截止事件日期（`YYYY-MM-DD`，含当日） |
| `limit` | `integer` | 否 | `20` | 每页条数（`1..100`） |
| `offset` | `integer` | 否 | `0` | 偏移量（`>= 0`） |

- **响应结构（200，`RdEventListResponse`）**：
  - `total` (`int`)
  - `items` (`RdEventSummary[]`)：`id`, `event_type`, `severity`, `title`, `zh_title`, `zh_summary`, `event_date`, `drug_id`, `clinical_trial_id`, `evidence_doc_id`, `evidence_tier`, `source_url`, `review_status`, `updated_at`

---

### 3.7 医学证据与终点

#### `GET /api/v1/evidence`

通过 SQLite FTS5 全文检索 PubMed 文献、预印本、监管与披露文档，按 `published_at` 降序分页返回。

- **Query 参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `q` | `string` | 否 | `null` | 文献/文档标题或摘要检索词（最大 128 字符） |
| `doc_type` | `string` | 否 | `null` | 文档类型过滤（见枚举 `DocType`，最大 32 字符） |
| `is_preprint` | `boolean` | 否 | `null` | 是否为预印本（`true` / `false`） |
| `limit` | `integer` | 否 | `20` | 每页条数（`1..100`） |
| `offset` | `integer` | 否 | `0` | 偏移量（`>= 0`） |

- **响应结构（200，`EvidenceListResponse`）**：
  - `total` (`int`)
  - `items` (`EvidenceDocOut[]`)：`id`, `doc_type`, `source_name`, `external_id`, `title`, `zh_title`, `abstract`, `zh_summary`, `published_at`, `url`, `evidence_tier`, `is_preprint`, `created_at`

#### `GET /api/v1/evidence/clinical-results`

获取近期结构化临床终点读出（如 `OS`、`PFS`、`ORR`、`HR`、`p_value`），并附带对应试验的 `nct_id`。

- **Query 参数**：
  - `limit` (`integer`, 可选, 默认 `20`, 范围 `1..100`)
- **响应结构（200，`ClinicalResultListResponse`）**：
  - `items` (`ClinicalResultOut[]`)：`id`, `clinical_trial_id`, `nct_id`, `endpoint_type`, `endpoint_title`, `arm_group`, `population_desc`, `metric_value`, `unit`, `hazard_ratio`, `p_value`, `time_frame`, `evidence_doc_id`, `raw_excerpt`, `created_at`

---

### 3.8 数据源目录

#### `GET /api/v1/sources`

查询系统注册的精选数据源白名单及最近同步时间戳。

- **Query 参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| `tier` | `SourceTier` | 否 | `null` | 优先级（`P0` / `P1` / `T1` / `T2`） |
| `collection_level` | `CollectionLevel` | 否 | `null` | 采集方式分级（`L1` / `L2` / `L3` / `L4`） |
| `is_enabled` | `boolean` | 否 | `null` | 是否启用 |

- **响应结构（200，`DataSourceListResponse`）**：
  - `total` (`int`)
  - `items` (`DataSourceSummary[]`)：`id`, `code`, `name`, `category`, `source_kind`, `collection_level`, `tier`, `operator`, `url`, `access_policy`, `description`, `is_enabled`, `last_synced_at`

---

### 3.9 后台管理与人工导入

#### `GET /api/v1/admin/overview`

一次性加载管理控制台所需的全部状态：所有数据源列表、最近 20 条同步任务记录（`SyncRun`）、前 50 条待人工复核的药物实体（`review_status == "PENDING"`）。

- **响应结构（200，`AdminOverviewResponse`）**：
  - `sources` (`DataSourceSummary[]`)
  - `runs` (`SyncRunOut[]`)：`id`, `data_source_id`, `source_name`, `status`, `started_at`, `finished_at`, `records_fetched`, `records_inserted`, `records_updated`, `events_generated`, `error_message`
  - `pending_drugs` (`DrugSummary[]`)

#### `PATCH /api/v1/admin/reviews/drugs/{drug_id}`

人工审核并更新药物实体的复核状态，成功后自动清理首页大盘缓存。

- **Path 参数**：`drug_id` (`integer`)
- **请求体（`DrugReviewUpdateRequest`）**：

```json
{
  "review_status": "VERIFIED"
}
```

> `review_status` 仅允许 `"VERIFIED"` 或 `"REJECTED"`（传其他值返回 `422`）。

- **响应（200）**：更新后的 `DrugSummary` 对象
- **错误响应**：`404`（`error_code: "DRUG_NOT_FOUND"`）

#### `POST /api/v1/admin/import/article`

人工粘贴导入公众号、CDE 公示或肿瘤会议快讯文章，自动执行药物别名/NCT 号匹配、写入 `EvidenceDoc` 与 `RdEvent`（按 URL 或内容摘要去重），可选触发 LLM 摘要与终点抽取。

- **请求体（`ManualArticleImportRequest`）**：

```json
{
  "title": "T-DXd 新辅助治疗肿瘤研究最新披露",
  "source_name": "医药魔方",
  "url": "https://news.example.com/tdxd-neoadjuvant",
  "evidence_tier": "L4",
  "content": "Trastuzumab deruxtecan 在乳腺癌研究中取得积极进展。",
  "use_llm": false
}
```

字段约束：
- `title`：`string`（必填，长度 `2..500`）
- `source_name`：`string`（默认 `"公众号人工导入"`，长度 `1..128`）
- `url`：`string | null`（默认 `null`，最大 512 字符）
- `evidence_tier`：`EvidenceTier`（默认 `"L4"`）
- `content`：`string`（必填，最小长度 `5`）
- `use_llm`：`boolean`（默认 `false`）

- **响应示例（200，`ManualArticleImportResponse`）**：

```json
{
  "created": true,
  "doc_id": 102,
  "event_created": true,
  "matched_drugs": 1,
  "endpoints_inserted": 0
}
```

#### `POST /api/v1/admin/import/rss`

实时拉取并解析标准 RSS 2.0 / Atom XML 订阅源，按肿瘤关键词过滤并入库去重。

- **请求体（`RssImportRequest`）**：

```json
{
  "feed_url": "https://www.fiercebiotech.com/rss/xml",
  "source_name": "FierceBiotech",
  "evidence_tier": "L4",
  "oncology_only": true
}
```

字段约束：
- `feed_url`：`string`（必填，长度 `8..512`）
- `source_name`：`string`（默认 `"RSS 订阅源"`，长度 `1..128`）
- `evidence_tier`：`EvidenceTier`（默认 `"L4"`）
- `oncology_only`：`boolean`（默认 `true`）

- **响应示例（200，`RssImportResponse`）**：

```json
{
  "items_parsed": 20,
  "matched_oncology": 6,
  "created": 4,
  "skipped": 2
}
```

---

### 3.10 数据导出与周报下载

以下端点均直接返回二进制文件流并附带 `Content-Disposition: attachment; filename="..."` 响应头，单次表格导出上限 **2000 行**：

| 端点 | 支持 Query 参数 | 返回文件名与 `Content-Type` |
| :--- | :--- | :--- |
| `GET /api/v1/exports/drugs` | `format` (`csv` \| `xlsx`, 默认 `csv`), `q`, `modality`, `phase`, `target` | `oncology_drugs.csv` (`text/csv`) / `oncology_drugs.xlsx` |
| `GET /api/v1/exports/trials` | `format` (`csv` \| `xlsx`, 默认 `csv`), `q`, `phase`, `overall_status`, `has_results` (`boolean`) | `oncology_trials.csv` / `oncology_trials.xlsx` |
| `GET /api/v1/exports/events` | `format` (`csv` \| `xlsx`, 默认 `csv`), `event_type`, `severity`, `evidence_tier`, `risk_only` (`boolean`) | `oncology_radar_events.csv` / `oncology_radar_events.xlsx` |
| `GET /api/v1/drugs/{drug_id}/export.md` | 无（不存在返回 404 `DRUG_NOT_FOUND`） | `drug_{drug_id}.md` (`text/markdown`) |
| `GET /api/v1/reports/weekly.md` | `days` (`integer`, 默认 `7`, 范围 `1..365`) | `oncology_weekly_{YYYY-MM-DD}.md` (`text/markdown`) |

> 注：XLSX 对应的 `Content-Type` 为 `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`。

---

## 4. 枚举字典速查

- **`DrugModality`（药物模态）**：`SMALL_MOLECULE` · `MONOCLONAL_ANTIBODY` · `BISPECIFIC` · `ADC` · `PROTAC` · `CELL_THERAPY` · `VACCINE` · `NUCLEIC_ACID` · `OTHER`
- **`ReviewStatus`（复核状态）**：`AUTO` · `PENDING` · `VERIFIED` · `REJECTED`
- **`RegulatoryAgency`（监管机构）**：`FDA` · `EMA` · `NMPA` · `PMDA`
- **`EventType`（事件类型）**：`APPROVAL` · `PHASE_ADVANCE` · `RESULT_READOUT` · `TRIAL_TERMINATED` · `SAFETY_HOLD` · `BD_DEAL` · `DISCOVERY`
- **`EventSeverity`（重要度）**：`P0` · `P1` · `P2`
- **`EvidenceTier`（证据等级）**：`L1`（官方监管）· `L2`（试验注册/顶刊）· `L3`（药企披露/财报）· `L4`（行业媒体/快讯）
- **`DocType`（文档类型）**：`PUBMED` · `PREPRINT` · `SEC_FILING` · `CONFERENCE` · `WECHAT_NEWS` · `REGULATORY` · `PATENT` · `HKEX_FILING` · `PIPELINE_SNAPSHOT`
- **`EndpointType`（临床终点）**：`OS` · `PFS` · `ORR` · `DOR` · `CR` · `TRAE` · `OTHER`
- **`SourceTier`（信源优先级）**：`P0` · `P1` · `T1` · `T2`
- **`CollectionLevel`（采集方式）**：`L1` · `L2` · `L3` · `L4`
- **`SyncStatus`（同步状态）**：`RUNNING` · `SUCCESS` · `PARTIAL` · `FAILED`
- **`ExportFormat`（导出格式）**：`csv` · `xlsx`

---

## 5. 前端联调与类型生成建议

1. **Vite 开发代理配置（`frontend/vite.config.ts`）**：

```ts
server: {
  port: 5173,
  proxy: {
    '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true },
    '/health': { target: 'http://127.0.0.1:8000', changeOrigin: true },
  },
}
```

2. **从 OpenAPI 自动导出 TypeScript 类型**：确保后端处于启动状态后，在 `frontend/` 下可使用 `openapi-typescript` 生成类型文件，保证前后端 Schema 100% 同步：

```powershell
npx openapi-typescript http://127.0.0.1:8000/openapi.json -o src/types/api.d.ts
```
