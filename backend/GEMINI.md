# Backend Guidelines (Python / FastAPI)

## Tooling & Style

- 包管理与运行统一使用 `uv`（禁止直接全局 `pip install`）。
- 严格遵守 `ruff` 格式与 Lint 规范；所有函数签名必须补全 Python 3.12+ 类型注解（如 `str | None`，不使用旧式 `Optional`）。
- 使用 Pydantic v2 语法（`model_validate`、`model_dump`、`ConfigDict`），禁止使用已废弃的 v1 写法（`.dict()`、`class Config:`）。

## Architecture & Async Safety

- 分层结构：`routers/`（仅处理 HTTP 入参出参、鉴权） → `services/`（核心业务逻辑） → `repositories/` 或 `models/`（数据库操作）。
- **严禁阻塞事件循环**: 在 `async def` 路由或服务中，禁止使用同步阻塞库（如 `requests`、`time.sleep`、同步数据库驱动）；若必须调用同步阻塞代码，使用 `asyncio.to_thread()` 包装。
- 错误处理：统一抛出业务异常或 `HTTPException` 并返回一致的错误结构，不要直接裸露数据库堆栈给前端。

## Database & Migrations

- ORM 统一使用 SQLAlchemy 2.0 `select()` 语法，禁止使用 1.x `session.query()` 风格。
- 涉及表结构变更时，**必须生成 Alembic 迁移脚本**（`uv run alembic revision --autogenerate -m "..."`），并在执行前检查生成的脚本是否有误删列风险。

## Completion Criteria

- 完成修改后，必须运行 `uv run ruff check .` 与 `uv run pytest` 确保全部通过。
