# 24 · Phase 3A：Agent 监控与链路追踪底座方案

> 状态：待实施（已吸收架构评审 P0/P1 修订定稿）
> 日期：2026-12-07
> 关联：`09-可观测与成本监控.md`、`20-内容路由与架构分层计划.md`、`AGENTS.md`
> 背景：对照 Langfuse / Arize Phoenix / LangSmith / Braintrust 与 OpenTelemetry `gen_ai.*` / OpenInference 主流实践，结合当前仓库 2 核 1.9 GB 云端部署与单向分层契约，补齐全链路 Span 瀑布图与 Prompt/输出回放能力。

---

## 1. 目标与非目标

### 本期目标（Phase 3A）

1. **统一轻量链路追踪底座**：新建 `agent_spans` 表，覆盖全平台 7 个业务 Agent（清洗、评估、提取、洞察、报告、结构化、RAG Judge）与 RAG 检索/生成链路，实现 `任务 → Workflow → Agent → Retrieval / Tool → LLM` 的树状耗时瀑布图。
2. **打通与 `rag_traces` 的链路关联契约**：在线单次 RAG 查询复用 `rag_traces.id` 作为 `agent_spans.trace_id`；批量评测 Run（`1 Task = 1 Trace`）在子 Span 的可空索引列 `rag_trace_id` 记录对应 `rag_traces.id`，消除 `CaseDetail.jsx` 跳转到 `/observability` 的 ID 语义断层。
3. **标准兼容与零侵入关联**：`attributes` 对齐 OpenTelemetry `gen_ai.*` 语义规范；通过 `trace_id` / `task_id` 与既有 `llm_calls`、`rag_traces`、`tasks` 关联，不破坏现有 Prometheus 指标与成本对账契约。
4. **独立短事务 + 资源安全护栏**：`DbSpanRecorder` 使用独立短事务（非业务 `AsyncSession`）+ 静默降级，确保主事务回滚不丢失 `error` Span；适配 2 核 1.9 GB 云端环境，采用「1 Task = 1 Trace + 分级载荷留存 + 16KB 截断 + PII/密钥脱敏 + 30 天 TTL PG 分批清理」。
5. **可选轻量 OTLP/HTTP JSON 异步导出**：复用既有 `httpx` 实现 OTLP/HTTP JSON 异步导出（禁止引入重型 `opentelemetry-sdk` + `grpcio`），配置 `OTEL_EXPORTER_OTLP_ENDPOINT` 后以有界队列（`maxsize=500`）异步对接 Langfuse 或 Arize Phoenix，默认关闭零开销。
6. **独立监控工作台 `/observability`**：提供聚合指标概览（调用量、成功率、按 Agent / Root 划分的 P50/P95 延迟、Token、成本趋势）、两阶段分页的 Trace 列表检索、Span 瀑布图回放，以及从 RAG Case/任务列表一键直达链路视图。

### 非目标（留待 Phase 3B / Phase 4）

- 不在本期同机部署 Langfuse / ClickHouse 等重型外部基础设施。
- Trace → QA 评测集回流、Badcase 专项回归、多轮趋势与 Judge 校准看板归入 `25-Phase3B-RAG评测飞轮闭环方案.md`。
- 自动化告警 Webhook 与 Reranker 接入不在本期范围。

---

## 2. 总体架构与分层设计

严格遵循 `AGENTS.md` 规定的单向依赖约束：

```text
api → tasks → services → application → agents → repositories → ports → models → schemas → core
                                           ↑
                                    app/composition（组合根）
```

| 分层 | 新增 / 改造文件 | 职责 |
| --- | --- | --- |
| `app/ports/` | `app/ports/tracing.py` | 定义 `SpanRecorderPort` 抽象协议（`record_span` / `flush`），不依赖具体存储或外部协议 |
| `app/core/` | `app/core/tracing.py` | **纯无外部实现依赖工具**：`contextvars` 链路上下文传播（`trace_id`、`parent_span_id`、`rag_trace_id`）、分级留存采样判定、16KB UTF-8 安全截断、PII/API Key 正则脱敏（禁止引用 `app.ports`、SQLAlchemy 或 `httpx`） |
| `app/models/` | `app/models/agent_span.py`（导出至 `app/models/__init__.py`） | `AgentSpan` ORM 实体（映射 `agent_spans` 表） |
| `app/schemas/` | `app/schemas/observability.py` | `ObservabilityOverviewRead`、`TraceListItem`、`TraceDetailRead`、`AgentSpanRead` 等 Pydantic DTO |
| `app/repositories/` | `app/repositories/agent_spans.py` | `agent_spans` 幂等批量写入（`ON CONFLICT (trace_id, span_id) DO NOTHING`）、总览统计、两阶段分页 Trace 查询、Trace 详情树查询、PG 标准子查询 TTL 分批清理 |
| `app/services/` | `app/services/tracing/`（`db_recorder.py`、`otlp_exporter.py`、`composite.py`）+ `app/services/observability_service.py` + `app/services/rag/execute.py` | `DbSpanRecorder` 使用独立短事务 `SessionLocal()` 写库并静默降级；`OtlpSpanExporter` 使用既有 `httpx` + 有界队列异步推送 OTLP/HTTP JSON；`observability_service` 负责查询编排与归属校验 |
| `app/composition/` | `app/composition/tracing.py` | 组合根：按配置装配 `CompositeSpanRecorder(DbSpanRecorder, OtlpSpanExporter?)` 并注入 `BaseAgent` / 任务 / RAG 执行链 |
| `app/agents/` | `app/agents/base.py`、`app/agents/workflow.py` | 在 `BaseAgent.invoke` 与多步 `workflow.py` 通过 `SpanRecorderPort` 记录 Agent / Step / LLM Span |
| `app/tasks/` | Celery 任务入口包装与 TTL 清理任务 | 入口绑定 `1 Task = 1 Trace` 根上下文；Beat 定时分批清理超过 TTL 的历史 Span |
| `app/api/v1/` | `app/api/v1/observability.py` | 暴露 `/api/v1/observability/*` 接口与 RBAC 鉴权 |

> 硬约束：`app/services/` 与 `app/api/` 禁止手写裸 SQL 替代仓储；`app/core/tracing.py` 不得依赖 `app.ports`；`app/agents/` 禁止反向依赖 `app/services/`；`lint-imports` 5 条契约必须保持全绿。

---

## 3. 数据模型与迁移 `032`

### 3.1 `agent_spans` 表结构

迁移文件：`backend/migrations/versions/202612xx_xxxx_xxxxxxxxxxxx_032_agent_spans.py`

| 字段 | 类型 | 约束 / 说明 |
| --- | --- | --- |
| `id` | `UUID` | 主键，`gen_random_uuid()` |
| `trace_id` | `UUID` | 链路 ID（一次 Task 或单次在线 RAG 查询共用同一 `trace_id`；在线单次 RAG 查询直接复用 `rag_traces.id`） |
| `span_id` | `VARCHAR(32)` | Span 唯一 ID（hex 16/32 位） |
| `parent_span_id` | `VARCHAR(32)` | 父 Span ID；Root Span 为 `NULL` |
| `task_id` | `UUID` | 可选，关联 `tasks.id`（逻辑外键，避免任务清理阻塞） |
| `rag_trace_id` | `UUID` | 可选，关联 `rag_traces.id`（逻辑外键；用于从 RAG CaseDetail 一键反查所属 Trace 并高亮对应 Case 子树） |
| `user_id` | `UUID` | 外键 `users.id`（`ON DELETE SET NULL`），用于权限隔离 |
| `datasource_id` | `UUID` | 可选，外键 `data_sources.id`（`ON DELETE SET NULL`） |
| `span_kind` | `VARCHAR(24)` | CHECK 约束：`('workflow', 'agent', 'retrieval', 'llm', 'tool')` |
| `name` | `VARCHAR(160)` | 节点名称（如 `cleaning_agent.invoke`、`rag.retrieve`、`llm.chat`） |
| `agent_name` | `VARCHAR(64)` | 可选枚举标识（如 `cleaning` / `evaluation` / `rag_judge` 等） |
| `model` | `VARCHAR(100)` | 可选模型名 |
| `status` | `VARCHAR(20)` | CHECK 约束：`('ok', 'error', 'cancelled')` |
| `started_at` | `TIMESTAMP` | 开始时间 |
| `ended_at` | `TIMESTAMP` | 结束时间 |
| `duration_ms` | `INTEGER` | 耗时（毫秒） |
| `input_tokens` | `INTEGER` | 默认 `0` |
| `output_tokens` | `INTEGER` | 默认 `0` |
| `cost_usd` | `NUMERIC(12, 8)` | 默认 `0` |
| `attributes` | `JSONB` | OTel `gen_ai.*` 与业务属性（`gen_ai.system`、`gen_ai.request.model`、`rag.top_k`、`rag.retrieval_mode`、`rag_trace_id`、`key_source` 等） |
| `input_payload` | `TEXT` | 截断且脱敏后的输入摘要（未采集载荷时为 `NULL`） |
| `output_payload` | `TEXT` | 截断且脱敏后的输出摘要（未采集载荷时为 `NULL`） |
| `payload_captured` | `BOOLEAN` | 默认 `false`，标记是否留存正文载荷 |
| `payload_truncated` | `BOOLEAN` | 默认 `false`，标记是否触发 16KB 截断 |
| `error_type` | `VARCHAR(120)` | 异常类名 |
| `error_message` | `TEXT` | 异常摘要（截断至 2KB 并脱敏） |
| `created_at` | `TIMESTAMP` | 默认 `now()` |

### 3.2 索引与唯一约束设计

- `uk_agent_spans_trace_span`: `UNIQUE (trace_id, span_id)` — 防止 Celery 重投递或重试写入重复节点破坏前端树渲染（写入端统一 `ON CONFLICT DO NOTHING`）
- `idx_agent_spans_root_user_started`: `(user_id, started_at DESC) WHERE parent_span_id IS NULL` — 部分索引，支撑 Trace 列表两阶段分页第一阶段
- `idx_agent_spans_trace_started`: `(trace_id, started_at)` — 链路详情树查询与第二阶段聚合
- `idx_agent_spans_rag_trace_id`: `(rag_trace_id) WHERE rag_trace_id IS NOT NULL` — 部分索引，支撑从 `CaseDetail.jsx` 按 `rag_trace_id` 反查所属 `trace_id`
- `idx_agent_spans_agent_status_started`: `(agent_name, status, started_at DESC)` — 总览聚合与错误过滤
- `idx_agent_spans_task_id`: `(task_id)` — 从任务直接反查 Trace
- `idx_agent_spans_created_at`: `(created_at)` — TTL 定时清理分批扫描

### 3.3 关联与测试契约

- 在 `backend/tests/unit/test_models_schema.py` 的 `EXPECTED_TABLES` 中登记 `"agent_spans"` 并更新表总数校验。
- **ID 统一映射契约**：
  - 在线单次 RAG 查询（`/api/v1/rag/query` 等）：在 `services/rag/execute.py` 先生成/确定 `rag_trace.id`，令根 `agent_spans.trace_id = rag_trace.id` 且子 Span 写入 `rag_trace_id = rag_trace.id`。
  - 批量评测 Run（`rag_evaluation_runner`）：整批任务共享根 `trace_id = run_root_trace_id`（`1 Task = 1 Trace`），每条样本的检索/生成/Judge 子 Span 均写入 `rag_trace_id = trace.id`（同时在 `attributes["rag_trace_id"]` 留存）。
- 既有的 `llm_calls` 表可通过 `task_id` 与 Span 串联，保留 Prometheus 与成本日限逻辑零改动。

---

## 4. 批处理聚合、独立事务写库、留存与脱敏策略

### 4.1 批处理聚合规则（`1 Task = 1 Trace`）

- Celery 异步批处理任务（清洗、评估、知识提取、洞察、报告、RAG 批量评测 Run）在入口生成唯一 `trace_id`，创建 Root Span（`span_kind = "workflow"`，`parent_span_id = NULL`）。
- 批内逐条调用生成的子 Span（`agent` / `retrieval` / `llm` / `tool`）通过 `contextvars` 自动绑定 `trace_id` 与 `parent_span_id`；单次在线 RAG 查询单独生成一条独立 Trace（`trace_id = rag_trace.id`）。

### 4.2 独立短事务写库与载荷分级留存

**独立短事务隔离（P0 必守）**：

- `DbSpanRecorder` **严禁复用主业务 `AsyncSession`**。
- 每次落库（或批内缓冲区 flush）通过独立的 `AsyncSessionLocal()` 开启短暂事务写入并提交，外层包裹 `try/except Exception` 静默降级（打 warn 日志并累加监控丢弃计数）。
- 效果：**主业务/DB 异常触发 `session.rollback()` 时，`status='error'` Span 依然完整落库；反之，Span 写库抖动或超时绝不污染、阻塞或拖垮主业务事务**。

**载荷分级留存策略**：

所有 Span 100% 记录结构化元数据（耗时、状态、Token、成本、`attributes`、`rag_trace_id`），`input_payload / output_payload` 按以下优先级决定是否落库（`payload_captured = true`）：

| 场景 | 载荷采集率 | 说明 |
| --- | --- | --- |
| 在线 / 离线 RAG 链路（`rag.*`、`rag_judge`） | **100%** | 支撑问题/上下文/答案排查与 Phase 3B 回流评测集 |
| 任意失败（`status = 'error'`）或慢调用（`duration_ms >= OBSERVABILITY_SLOW_SPAN_MS`，默认 `8000`） | **100%** | 保证坏例与性能瓶颈必然可回放 |
| 正常批处理 Agent 调用（清洗/评估/提取等） | **10% 抽样**（`OBSERVABILITY_BATCH_PAYLOAD_SAMPLE_RATE = 0.1`） | 控制 2 核 2G 云机存储与写库放大 |

### 4.3 截断、脱敏与 PostgreSQL 标准 TTL 清理

- **长度上限**：单字段最大 `16384` 字节（16KB，按 UTF-8 字符边界安全截断），超出时置 `payload_truncated = true`。
- **脱敏器**：入库及 OTLP 导出前统一经过正则脱敏管线，替换：
  - API Key / Bearer Token（`sk-...`、`Bearer ...`、`api_key=...`）→ `[REDACTED_KEY]`
  - 手机号、邮箱、身份证号 → 掩码（如 `138****1234`）
- **PostgreSQL 标准分批 TTL 清理**：Celery Beat 每日低峰任务执行标准 PG 子查询分批删除（PG 不支持 `DELETE ... LIMIT`），循环直至本批删除行数 `< 2000`，避免长事务锁表与 WAL 暴涨：

```sql
DELETE FROM agent_spans
WHERE id IN (
  SELECT id
  FROM agent_spans
  WHERE created_at < :cutoff
  ORDER BY created_at
  LIMIT 2000
);
```

---

## 5. 全链路埋点与轻量 OTLP 导出清单

### 5.1 埋点覆盖点

1. **Celery 入口包装（`app/tasks/`）**：在 Task 启动时开启 Root `workflow` Span（`parent_span_id = NULL`），结束或异常时通过独立短事务 `DbSpanRecorder.flush()` 确保首尾闭环。
2. **`BaseAgent.invoke`（[base.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/agents/base.py)）**：统一包住全 7 个业务 Agent（`cleaning`、`evaluation`、`extraction`、`insight`、`report`、`structure`、`rag_judge`），无论成功还是捕获异常返回 `AgentResult(success=False)`，均独立落库 Span，自动采集 `agent_name`、`model`、`input_tokens`、`output_tokens`、`cost_usd`、`duration_ms`、`status`、`error_type`，并将 `gen_ai.system` / `gen_ai.request.model` / `gen_ai.usage.*` 写入 `attributes`。
3. **`workflow.py`（[workflow.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/agents/workflow.py)）**：为多步工作流节点生成 `workflow` / `tool` 子 Span。
4. **RAG 检索与生成链（`services/rag/execute.py`）**：
   - 绑定当前 `rag_trace_id = trace.id`（在线单次查询同时设 `trace_id = trace.id`）。
   - 检索步骤记录 `span_kind = "retrieval"`，`attributes` 记录 `rag.top_k`、`rag.retrieval_mode`、`rag.hybrid_alpha`、`rag.score_threshold`、`rag.hit_count`、`rag_trace_id`。
   - 生成步骤记录 `span_kind = "llm"` 或 `synthesis_mode = extractive`。

### 5.2 可选轻量 OTLP/HTTP JSON 异步导出（零重依赖护栏）

- 环境变量：
  - `OTEL_EXPORTER_OTLP_ENDPOINT`（默认空串：关闭，推荐指向 `/v1/traces`）
  - `OTEL_EXPORTER_OTLP_HEADERS`（如 Langfuse Basic Auth / Phoenix API Key，默认空）
  - `OTEL_SERVICE_NAME`（默认 `ai-insight-hub`）
- **依赖与内存护栏（适配 1.9 GB 云机）**：
  - **禁止**引入重型 `opentelemetry-sdk` + `grpcio`。
  - 直接复用项目既有 `httpx` 实现轻量 `OtlpSpanExporter`（序列化为标准 OTLP/HTTP JSON `resourceSpans` 格式发送）。
  - 内置有界队列（`asyncio.Queue` / `collections.deque(maxlen=500)`，上限 `500` 条）；远端不可达或队列满时**直接丢弃并记录 warn 日志与丢弃计数**，绝不因积压导致内存泄漏，也绝不阻塞主业务与 Celery 任务。

---

## 6. API 契约与 RBAC 权限

前缀：`/api/v1/observability`（所有读取接口开放给 `admin`、`user`、`viewer`；非 `admin` 仅能查看 `user_id == current_user.id` 的链路，管理员可全局查看并按 `user_id` 筛选）。

| 接口 | 查询参数、实现口径与响应结构 |
| --- | --- |
| `GET /api/v1/observability/overview` | 参数：`hours`（默认 `24`，支持 `24/168/720`）、`agent_name`（可选）、`latency_scope`（`agent` \| `root` \| `llm`，默认 `agent`）。**P50/P95 口径明确按选定粒度统计**（默认统计 `span_kind = 'agent'`，避免分钟级批处理 `workflow` 根 Span 与秒级单次调用混算失真）。返回：总调用量、Trace 数、成功率、P50/P95 延迟（ms）、总 Token、总成本（USD）、按 `agent_name` 分组聚合、按小时/天时间序列桶。 |
| `GET /api/v1/observability/traces` | 标准分页（`page` / `limit`）+ 过滤（`agent_name`、`status`、`task_id`、`rag_trace_id`、`min_duration_ms`、`q`、`start_at`、`end_at`）。**两阶段分页查询**：① 先利用部分索引 `idx_agent_spans_root_user_started`（或 `rag_trace_id` / `task_id` 定位对应根 `trace_id`）分页取出本页最多 `limit` 个 `trace_id`；② 仅针对这几个 `trace_id` 聚合 `span_count`、`error_count`、`total_tokens`、`total_cost`（防止全表 `GROUP BY trace_id` 随数据量增长退化）。 |
| `GET /api/v1/observability/traces/{trace_id}` | 归属校验通过后返回整条 Trace 元数据与按层级排序的 `spans[]`（含 `rag_trace_id` 及脱敏后 `input_payload` / `output_payload` / `attributes` / `error_message`）。 |

---

## 7. 前端 `/observability` 工作台设计

1. **路由与导航**：在 [router.jsx](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/frontend/src/router.jsx) 与左侧导航菜单新增 `/observability`（「Agent 监控与链路」）。
2. **顶部监控概览区**：
   - 时间窗切换（24h / 7 天 / 30 天）+ Agent 筛选 + 延迟统计粒度切换（默认 `Agent 调用`）。
   - 4 张核心 KPI 卡：总调用与成功率、P50 / P95 延迟、总 Token 消耗、累计成本。
   - 双趋势图：延迟/成功率时间趋势 + 按 Agent 耗时与成本分布。
3. **Trace 列表与 Span 瀑布图抽屉**：
   - 列表筛选：Agent、状态（全部 / 仅看错误）、耗时下限（慢查询）、Task ID / Trace ID / `rag_trace_id` 搜索。
   - 瀑布图详情（Timeline Waterfall）：
     - 按 `parent_span_id` 渲染缩进树与相对时间进度条。
     - **大批量折叠优化**：同一父节点下超过 10 个同类正常子 Span 时默认折叠汇总（如「批量清洗 ×184（点击展开）」），**`error` 与慢节点始终展开并高亮**，防止 DOM 渲染卡顿。
     - 若 URL 带 `?rag_trace_id=...`，自动定位到所属 Trace 并展开高亮匹配 `rag_trace_id` 的对应 Case 子树。
     - 选中节点在右侧 Inspector 展示 `attributes`（OTel `gen_ai.*`）、输入 Prompt、输出内容、检索召回片段与报错堆栈；明确标注 `payload_captured=false`（抽样未采集）与 `payload_truncated=true`（16KB 截断）提示。
4. **跨页面跳转串联**：
   - [CaseDetail.jsx](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/frontend/src/pages/RagEvaluations/CaseDetail.jsx) 增加「查看链路 Trace」按钮，携带真实参数跳转 `/observability?rag_trace_id=${traceId}`（支持在线与批量两种形态无缝定位）。
   - 数据清洗 / 质量评估等任务状态处支持按 `task_id` 跳转 `/observability?task_id=...`。

---

## 8. 测试验收与云端上线清单

### 验收标准

1. **后端校验**：`black`、`flake8`、`mypy app`（0 错误）、`lint-imports`（5 条契约全 KEPT）、新增单元测试覆盖「主事务 rollback 后 error Span 仍落库」、截断/脱敏/采样率/Span 树构建/两阶段分页/权限隔离/OTLP 有界队列丢弃护栏、Postgres 集成测试验证迁移 `032`（含 PG CTE TTL 清理与 `uk_agent_spans_trace_span` 幂等）及 `/api/v1/observability/*` 接口；整体覆盖率 ≥ 80%。
2. **前端校验**：`eslint` 0 警告、Vitest 单测覆盖 KPI/筛选/瀑布图折叠/`rag_trace_id` 高亮定位/脱敏提示组件且全局函数覆盖率 ≥ 80%、`vite build` 成功。
3. **资源护栏**：2 核 1.9 GB 云端环境压测 200 条批处理清洗任务，确认载荷抽样生效、内存无显著爬升、独立短事务写 Span 不拖慢或污染主任务。

### 云端部署注意事项

- 上线前必做 `pg_dump` 迁前备份（`/opt/ai-insight-hub/backups/aiinsight-pre-032.dump`）。
- 热更新后端镜像时同步拷贝 `/app/app` 与 `/app/migrations`，确认 `alembic current` 抵达 `032` head，且 `api` / `worker` / `beat` 与重建后的 `nginx` 均健康在线。
