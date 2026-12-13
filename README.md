# AI Insight Hub

> 第三方 RAG 体检与优化工作台 + 客服对话数据分析中台

**当前状态**：Phase 1–4 已上线 `main`（主线：QA 数据集 → 外部/内置 RAG Target → 黑盒/灰盒自适应评测 → Playground 单题调试 & 回归对比 & Judge 校准 → Observability 链路追踪；配套：对话清洗、5 维质量评估、洞察与报告、BYOK 多厂商模型密钥管理、多租户与防篡改审计）。  
**在线演示**：`https://bjwplus.dpdns.org:8443`（体验账号：`demo@example.com` / `demo123`）

> 架构与开发约束见 [AGENTS.md](./AGENTS.md) 与 [docs/03-architecture/06-分层架构图.svg](./docs/03-architecture/06-分层架构图.svg)。

---

## 核心能力

### 1. RAG 体检与优化主线（外部被测系统通用化）

- **考题准备**：数据源上传（CSV / JSON / XLSX / TXT / 音视频双声道转写）→ AI 清洗与质量筛选 → QA 数据集（版本管理、拒答负样本标记、多轮与人工复核）。
- **被测目标与自适应评测**：支持外部 HTTP RAG Target（自定义适配器 + 预置模板，黑盒 `query + answer` / 灰盒 `+ retrieved_contexts` 自动降级）与 **BYO-Traces 离线导入**；内置 `knowledge_base` 仅作示范 Target。
- **回归、Playground 与闭环诊断**：基线不可变对比、Badcase 单题 Playground 即时调参重跑、6 类根因标注与 Badcase 回流、Judge 校准看板。
- **Agent 监控与链路追踪（Observability）**：`agent_spans` 瀑布流、Token / 成本 / 时延统计、Trace 跳转关联与可选轻量 OTLP 导出。

### 2. 历史业务质检与治理

- **质量评估与洞察**：5 维对话质量打分（准确性、完整性、语气、合规性、清晰度）、意图/情感/痛点洞察、Badcase 沉淀至 QA 数据集。
- **报告与系统治理**：按需生成 Markdown / Excel / PDF 报告；BYOK（用户自带多厂商 API Key 加密存储）、多租户隔离、PostgreSQL `append-only` 审计日志与 Prometheus 指标。

---

## 技术栈

- **后端**：Python 3.11+ · FastAPI · SQLAlchemy 2.0 · Celery · PostgreSQL 14 (pgvector) · Redis 7 · MinIO；自研 `httpx` OpenAI 兼容多厂商 LLM 客户端（无 LangChain/LangGraph，见 [ADR-001](./docs/04-development/13-ADR-001-移除LangChain与LangGraph.md)）。
- **前端**：React 18 · Vite 5 · TailwindCSS 3 · Radix UI · TanStack React Query v5 · Zustand 4 · Recharts · Vitest · Playwright。
- **可观测与运维**：Loguru · `agent_spans` / `llm_calls` · Prometheus (`/metrics`) · Sentry · Task SSE (`/api/v1/tasks/stream`)。

---

## 快速开始

### 1. 准备环境与数据库

```bash
git clone https://github.com/foolgone/ai-insight-hub.git
cd ai-insight-hub
cp backend/.env.example backend/.env      # 填入 DEEPSEEK_API_KEY / ENCRYPTION_KEY 等
cp frontend/.env.example frontend/.env
```

- **方式 A（默认，本地 VM）**：连接本地虚拟机 `192.168.150.100` 的 PostgreSQL(`5433`) 与 Redis(`6379`)，详见 [`docs/00-本地VM数据库接入.md`](./docs/00-本地VM数据库接入.md)。
- **方式 B（本机 Docker 备选）**：根目录执行 `docker-compose up -d`（启动 PG `5432` / Redis `6379` / MinIO `9000`），并同步修改 `backend/.env`。

### 2. 一键启动或手动启动

```powershell
# Windows 一键启动（迁移 + API + Celery Worker + Vite）
powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
```

手动启动（后端进入 `backend/` 使用 `backend/venv`）：

```bash
alembic upgrade head
uvicorn app.main:app --reload --port 8000
celery -A app.core.celery:celery_app worker -l info -Q clean,default --pool=solo
```

```bash
# 前端（在 frontend/）
npm install && npm run dev   # http://localhost:5173（/api 代理到 localhost:8000）
```

> 本地生产编排：`docker compose -f docker-compose.prod.yml up -d --build`（含 Nginx 反向代理与 SPA 回退）。

---

## 测试与质量门禁

```bash
# 后端（在 backend/ 使用 backend/venv）
python scripts/run_tests_local.py        # 全量（隔离 aiinsight_test + Redis DB 15，跳过需真实 Key 的 prompt 用例）
pytest tests/unit -q                     # 单元测试（不依赖数据库）
black --check app tests && flake8 app tests && mypy app
lint-imports                             # 5 条单向分层契约（0 豁免）

# 前端（在 frontend/）
npm run lint && npm run test:coverage && npm run build
npm run test:e2e                         # 需前后端已就绪
```

---

## 目录结构

```text
ai-insight-hub/
├── AGENTS.md                    # AI 助手速览与硬性工程约束
├── docker-compose.yml           # 本机备选基础设施编排
├── docker-compose.prod.yml      # 生产容器编排
├── nginx/nginx.conf             # 前端 SPA 与 /api 反向代理
├── backend/                     # FastAPI + Celery 后端（严格 10 层 + composition 组合根）
│   ├── app/                     # api → tasks → services → application → agents → repositories → ports → models → schemas → core
│   ├── migrations/versions/     # Alembic 数据库迁移（33 个版本）
│   └── tests/                   # unit / integration / security / prompt / performance
├── frontend/                    # React 18 + Vite 前端（17 个页面模块）
│   ├── src/pages/               # Dashboard / DataSources / DataCleaning / QaDatasets / RagEvaluations / Observability / ...
│   └── e2e/                     # Playwright E2E
├── ops/                         # Grafana / 告警规则 / 备份与验收脚本
└── docs/                        # 架构、需求、开发手册、Phase 3/4/5 方案与测试策略
```

---

## 核心文档索引

- **开发与分层规范**：[AGENTS.md](./AGENTS.md) · [06-分层架构图.svg](./docs/03-architecture/06-分层架构图.svg)
- **架构与产品定位**：[01-产品概述.md](./docs/01-requirements/01-产品概述.md) · [01-系统架构.md](./docs/03-architecture/01-系统架构.md) · [03-数据库设计.md](./docs/03-architecture/03-数据库设计.md)
- **RAG 评测与可观测方案**：[24-Phase3A-Agent监控与链路追踪底座方案.md](./docs/04-development/24-Phase3A-Agent监控与链路追踪底座方案.md) · [25-Phase3B-RAG评测飞轮闭环方案.md](./docs/04-development/25-Phase3B-RAG评测飞轮闭环方案.md) · [26-Phase4-第三方RAG知识库体检与优化框架方案.md](./docs/04-development/26-Phase4-第三方RAG知识库体检与优化框架方案.md)
- **部署与测试策略**：[14-部署与运维手册.md](./docs/04-development/14-部署与运维手册.md) · [00-测试策略总览.md](./docs/06-testing/00-测试策略总览.md)

## 许可证

[MIT License](./LICENSE)
