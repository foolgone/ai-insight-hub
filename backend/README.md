# AI Insight Hub - 后端

基于 **FastAPI + Celery + SQLAlchemy 2.0 + PostgreSQL(pgvector)** 构建的第三方 RAG 评测与客服对话分析后端。

## 目录与严格单向分层

```
api → tasks → services → application → agents → repositories → ports → models → schemas → core
                     ↑
              app/composition（组合根：任务执行器映射与唯一 .delay() 入队入口）
```

| 目录 | 说明 |
| --- | --- |
| `app/api/v1/` | REST 路由（19 个模块：auth/datasources/analysis/rag/qa_datasets/rag_targets/rag_evaluations/observability/reports 等）、RBAC、BYOK 守门 |
| `app/tasks/` | Celery 任务入口（仅转发给 service） |
| `app/services/` | 用例编排、事务边界、HTTP RAG Target 适配器、BYO-Traces 导入、Span 落库与 OTLP 导出 |
| `app/application/` | 无框架细节管线（ASR 转写、内容路由、任务取消查询） |
| `app/agents/` | 自研 `httpx` 多厂商 LLM 客户端与 Agent（cleaning/structure/evaluation/extraction/insight/rag_judge/report + workflow） |
| `app/repositories/` | SQLAlchemy 数据访问唯一入口 |
| `app/ports/` | 抽象 Protocol（`LLMPort` / `TranscriberPort` / `CredentialPort` / `SpanRecorderPort`） |
| `app/models/` `app/schemas/` | ORM 实体（16 个模块）与 Pydantic DTO |
| `app/core/` | 配置（`config.py`）、DB、安全/加密、领域异常（`exceptions.py`）、Redis、成本与降级、tracing 上下文 |
| `migrations/` | Alembic 数据库迁移（33 个迁移版本） |
| `prompts/` & `templates/` | 结构化 Prompt 资产库与报告模板 |
| `tests/` | `unit/`（无 DB 依赖）、`integration/`、`security/`、`prompt/`、`performance/` |

## 本地开发

```powershell
# 在 backend/ 目录下，使用 backend/venv
.\venv\Scripts\Activate.ps1
copy .env.example .env              # 按需配置 DEEPSEEK_API_KEY / ENCRYPTION_KEY / DB 地址
alembic upgrade head
uvicorn app.main:app --reload --port 8000
celery -A app.core.celery:celery_app worker -l info -Q clean,default --pool=solo
```

- Swagger API 文档：`http://localhost:8000/docs`
- 健康检查：`http://localhost:8000/api/v1/health` · Prometheus 指标：`http://localhost:8000/metrics`

## 测试与代码门禁

```bash
# 全量本地隔离测试（aiinsight_test + Redis DB 15，自动跳过需真实 Key 的 prompt 用例）
python scripts/run_tests_local.py

# 快速单测（不依赖 PostgreSQL）
pytest tests/unit -q

# 代码格式、静态检查与分层契约
black --check app tests
flake8 app tests
mypy app
lint-imports
```
