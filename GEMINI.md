# PharmRadar（药研雷达）— 全栈项目总览
# Project Context & Architecture

本项目为前后端分离的 Python + React 全栈应用。
- `backend/`: Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic + PostgreSQL
- `frontend/`: React 19 + TypeScript + Vite + Tailwind CSS + TanStack Query

## Development & Verification Commands
- 启动后端: `cd backend && uv run uvicorn app.main:app --reload --port 8000`
- 启动前端: `cd frontend && pnpm dev` (默认运行在 http://localhost:5173)
- 后端检查: `cd backend && uv run ruff check . && uv run pytest`
- 前端检查: `cd frontend && pnpm typecheck && pnpm lint && pnpm test -- --run`

## Full-Stack Contract (关键契约，严禁破坏)
1. **API 代理**: 前端开发服务器通过 `frontend/vite.config.ts` 将 `/api` 请求代理至后端 `:8000`，前端代码中严禁硬编码 `http://localhost:8000`。
2. **前后端类型同步**: 后端接口变更（Pydantic Schema 或路由变化）后，必须同步更新前端对应的 TypeScript 类型定义（或执行 `pnpm generate:api` 从 OpenAPI 导出），禁止两边字段名/类型脱节。
3. **环境变量**: 新增环境变量时，必须同步更新 `.env.example`（只写键名与示例占位符，严禁提交真实密钥）。

## Hard Boundaries (红线规则)
- 不确定业务需求、数据库破坏性变更或依赖版本冲突时，**先停下来向我确认**，不要靠猜测强行生成代码。
- 禁止为了通过测试而跳过/删改现有断言，或使用 `# type: ignore` / `any` 掩盖类型错误。

## Browser & E2E Verification
- 每次修改涉及 UI 布局、交互或接口联调时，请主动调用 `chrome-devtools` MCP 打开 `http://localhost:5173`，检查 Console 报错与 Network 接口返回（确保无 4xx/5xx 或跨域报错），并截图确认桌面端与移动端渲染正常。

> 聚焦全球抗癌药研发管线、靶点竞争格局与多源情报追踪的全栈平台。

## 1. 目录结构（两层上下文隔离）

- `backend/` — Python 3.11 + FastAPI + SQLAlchemy 2.0 (SQLite WAL/FTS5) + Alembic + Typer CLI（读写此目录时加载 [backend/GEMINI.md](backend/GEMINI.md)）
- `frontend/` — React + TypeScript + Vite 前端应用（读写此目录时加载 [frontend/GEMINI.md](frontend/GEMINI.md)）
- `docs/` — 使用手册与架构文档（[USAGE.md](docs/USAGE.md)）
- `backend/数据信息源汇总.xlsx` — 精选抗癌药信源白名单

## 2. 前后端通信契约

- **Base URL**：开发期前端通过 Vite Proxy 将 `/api` 与 `/health` 转发至后端 `http://127.0.0.1:8000`
- **REST API 前缀**（均返回 JSON）：
  - `GET /health` — 服务与数据库健康检查
  - `/api/v1/drugs` — 抗癌药物主档、靶点与适应症检索
  - `/api/v1/trials` — 临床试验与变更历史（Changelog）
  - `/api/v1/approvals` — 监管获批记录（openFDA / EMA）
  - `/api/v1/intelligence` — 研判事件雷达与周报数据
  - `/api/v1/sources` — 多源采集配置与状态
- **统一错误格式**：所有 4xx/5xx 业务异常返回 `{"error_code": string, "message": string}`
- **SSR 过渡页面**：后端 `backend/templates/` 仍保留 Jinja2 看板路由（`/`, `/radar`, `/drugs`, `/trials`, `/evidence`, `/admin`）

## 3. 联合启动命令（PowerShell）

```powershell
# 终端 1：启动后端（端口 8000）
cd backend
uv run alembic upgrade head
uv run uvicorn src.main:app --reload --port 8000

# 终端 2：启动前端（端口 5173，待 frontend 初始化后执行）
cd frontend
npm run dev
```

## 4. 验收命令

```powershell
# 后端验收（测试 + 代码规范）
cd backend
uv run pytest
uv run ruff check src tests

# 前端验收（类型检查 + 构建，待 frontend 初始化后执行）
cd frontend
npm run build
npm run lint
```
