# AGENTS.md

> 给 AI 编码助手的仓库速览。账号、IP 与密钥见本地 `OPS-CHEATSHEET.local.md`（不入库）。

## 这是什么

**第三方 RAG 体检与优化工作台 + 客服对话数据分析中台**（Phase 1–4 已上线 `main`）：
- **RAG 评测主线**：考题准备（数据源 → AI 清洗 → QA 数据集）→ 接入外部/内置 RAG Target（黑盒/灰盒 HTTP 适配器与 BYO-Traces 离线导入）→ 批量评测 / 单题 Playground / 基线回归对比 / Judge 校准 / Agent 链路观测（Observability）。
- **历史业务质检**：对话转写、质量评估、知识提取、洞察与报告。
- **技术栈**：FastAPI + Celery + PostgreSQL(pgvector) + Redis + MinIO；自研 `httpx` 多厂商 LLM 客户端（BYOK）；React 18 + Vite 5 + Radix UI。

## 本地怎么跑

```powershell
# 1. 一键启动（Windows，默认连接本地 VM 192.168.150.100 PG:5433 / Redis:6379）
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
# 若改用本机容器：docker-compose up -d（PG:5432/Redis:6379/MinIO:9000，并改 backend/.env）

# 2. 手动分步（backend/ 下使用 backend/venv）
backend\venv\Scripts\alembic.exe upgrade head
uvicorn app.main:app --reload --port 8000
celery -A app.core.celery:celery_app worker -l info -Q clean,default --pool=solo

# 3. 前端（frontend/ 下）
npm run dev   # http://localhost:5173（/api 代理到 8000）
```

## 怎么跑测试与门禁

```bash
# 后端（在 backend/ 下用 backend/venv）
python scripts/run_tests_local.py   # 全量：隔离 aiinsight_test + Redis DB 15，跳过 prompt 真实 Key 用例
pytest tests/unit -q                # 单测（无数据库依赖）
black --check app tests && flake8 app tests && mypy app
lint-imports                        # 5 条分层契约（0 豁免）

# 前端（在 frontend/ 下）
npm run lint && npm run test:coverage && npm run build
```

## 目录与分层（**严格单向，CI 强制校验**）

```
api → tasks → services → application → agents → repositories → ports → models → schemas → core
                     ↑
              app/composition（组合根，调 .delay() 与装配依赖，不被 services import）
```

| 目录 | 职责 | 禁止 |
| --- | --- | --- |
| `app/api/` | 路由、JWT/RBAC、BYOK 守门、分页参数 | 直接写库、直接 import `tasks` |
| `app/tasks/` | Celery 入口，转发给 service | 放业务逻辑 |
| `app/services/` | 用例编排、事务边界（`flush`）、归属校验 | 持有 Celery 对象、写裸 SQL |
| `app/application/` | 无框架管线（转写、内容路由、取消查询） | 依赖 services / FastAPI |
| `app/agents/` | LLM 能力（BYOK、重试、成本、降级、结构化输出） | 依赖 services |
| `app/repositories/` | SQL 唯一入口（含分页执行） | 放业务规则 |
| `app/ports/` | Protocol 接口（`LLMPort` / `TranscriberPort` / `SpanRecorderPort` 等） | 依赖实现或厂商 SDK |
| `app/models/` `app/schemas/` | ORM 实体 / Pydantic DTO | 依赖上层 |
| `app/core/` | 配置、DB、安全、错误码、Redis、tracing 上下文 | 依赖业务层 |

## 关键开发与发布规则

1. **数据库与事务**：`api/` 与 `application/` 禁写 `session.add/delete`，走 `app/repositories/`；入队统一经 `app/composition/enqueue.py` 先提交后 `.delay()`。
2. **端口与异常**：外部依赖先在 `app/ports/` 建 Protocol，实现放 `services/` 由 `composition/` 注入；业务错误抛 `app/core/exceptions.py` 领域异常（不用裸 `ValueError`）；`SpanRecorderPort` 需独立短事务写库并静默降级。
3. **CI / PR 门禁**：`main` 受保护，需通过 `后端测试` 与 `前端测试`；只改 `docs/**` 时两项跳过。禁止给 `test.yml` 加 workflow 级 `paths-ignore`（会导致 required check 永不触发）。
4. **部署**：云端/VM 的 compose 不覆盖；改 `nginx/**` 需重建前端镜像；`api` 重建后重启 `nginx`；构建或热补丁后在容器内验证新符号存在。

## 核心文档索引

- 架构与分层：[01-系统架构.md](docs/03-architecture/01-系统架构.md) · [06-分层架构图.svg](docs/03-architecture/06-分层架构图.svg)
- 测试与部署：[00-测试策略总览.md](docs/06-testing/00-测试策略总览.md) · [14-部署与运维手册.md](docs/04-development/14-部署与运维手册.md)
