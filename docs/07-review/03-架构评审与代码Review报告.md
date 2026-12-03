# AI Insight Hub 架构评审与代码 Review 报告

> **评审日期**：2026-12-02  
> **评审基线**：`main` 分支（最新提交 `c3eb8a3` — *feat(rag): 接入平台 pgvector 知识库真实检索适配器（路线 B-3）*）  
> **评审范围**：后端核心（`backend/app`）、AI Agent 与 Celery 异步管线、安全与多租户隔离、前端应用（`frontend/src`）、基础设施与 CI/CD（Docker / Nginx / GitHub Actions / 监控告警 / 备份恢复）  
> **评审方式**：全栈代码静态分析 + 实测门禁验证 + 四维深度架构审阅

---

## 1. 执行摘要（Executive Summary）

**总体结论：架构骨架优秀，具备良好的工程纪律与可演进性；但生产加固、多租户边界、并发事务一致性及边缘安全存在 6 项 P0 级阻断风险与 18 项 P1 级高风险，建议在对外规模化放量前完成 P0/P1 整改。**

`ai-insight-hub` 在代码分层治理上表现远超同类 FastAPI/React 项目：后端通过 `import-linter` 强制执行 10 层单向依赖契约且达到 **0 欠账**，前端采用内存 `access_token` + HttpOnly Cookie `refresh_token` 与 98 个测试文件的高覆盖率体系，运维侧也已落地带校验与演练脚本的备份机制。然而，随着 RAG 评测、多租户、媒体转写等复杂能力的快速迭代，系统在**跨租户权限边界、DB 事务与 Celery 队列竞态、生产配置防呆、容器与网络暴露面、可观测性闭环**上出现了明显的“工程债”和隐蔽缺陷。

### 1.1 架构健康度评分矩阵

| 评估维度 | 评分（10分制） | 核心亮点 | 主要短板 |
| --- | :---: | --- | --- |
| **分层与模块化** | **8.5** | 10 层依赖 `import-linter` 5/5 KEPT（0 欠账）；Ports + Composition Root 解耦清晰 | 15 个 Service 绕过 Repository 写 SQL；RAG 评测/Judge 出现千行 God Module |
| **AI / Agent 工程** | **7.0** | 移除重框架改自研 `LLMClient` + 编排器（ADR-001）；Prompt 资产 SHA-256 冻结校验 | `CostAwareRetryGuard` 空转；`adhoc:0` 成本覆盖；pgvector 混合检索走全表扫描 |
| **异步与可靠性** | **6.0** | 持久化 worker event loop（`async_task.py`）；`rag_evaluations` 已实践先提交再入队 | 8 个接口存在**先入队后提交**竞态；Celery prefork 连接池爆炸 + 每任务 `dispose_engine` |
| **安全与多租户** | **5.5** | BYOK Fernet 加密；统一领域异常与 Sentry 5xx 过滤；前端无 `dangerouslySetInnerHTML` | 多租户查询漏 `tenant_id`；WeKnora 路径注入与跨租户 IDOR；默认弱 JWT 密钥无启动拦截；XFF 限流绕过；XLSX 压缩炸弹 & 公式注入 |
| **前端架构与体验** | **7.5** | 内存 Token 方案安全；限流感知轮询；BYOK 428 全局拦截；ESLint 0 警告 | 纯 JSX 无静态类型校验；`useCoverageQuery` 缓存键缺参 bug；SSE 未接 Token 刷新；925 行巨型页面 |
| **基础设施与可观测性** | **5.5** | 后端非 root 容器；备份脚本带校验/演练/flock；CI 有路径过滤与分层门禁 | 生产 Compose 暴露 8000/9090/3000 且 Redis 无密码；Nginx 静态 DNS 缓存致 502；Alertmanager 未接入且飞书格式不兼容；Uvicorn 多进程 Prometheus 指标失真 |

---

## 2. 静态检查与代码库度量基线

### 2.1 自动化门禁实测结果

| 检查项 | 执行命令 | 结果 | 关键发现 |
| --- | --- | :---: | --- |
| 后端分层契约 | `lint-imports` | **PASS** | 扫描 194 文件、681 条依赖，5/5 契约 KEPT，0 欠账 |
| 后端代码规范 | `flake8 app tests` | **PASS** | 0 错误 |
| 后端静态类型 | `mypy app` | **PASS** | 194 文件 0 错误（提示 `embedding_service.py:52` 存在未标注函数体） |
| 后端单元测试 | `pytest tests/unit -q` | **3 FAIL** | 860+ 用例中 3 个 Prompt SHA-256 资产校验失败（Windows CRLF 换行符敏感，[`.gitattributes`](../../.gitattributes) 漏配） |
| 前端代码规范 | `npm run lint` | **PASS** | `--max-warnings 0`，0 错误 0 警告 |
| 敏感文件追踪检查 | `git ls-files secrets ...` | **PASS** | 本地 `secrets/`、`deploy-*.tar.gz` 未被 git 追踪（但 `.gitignore` 与 `.dockerignore` 存在泄漏隐患） |

### 2.2 代码规模与复杂度热点

后端 `backend/app` 共 192 个 Python 文件、约 **28,300 行**代码，其中 `services/` 占 **42.4%**（37 文件 / 11,988 行），呈现明显的“胖服务层”倾斜：

| 层级 / 模块 | 文件数 | 总行数 | Top 巨型文件（需重点关注拆分） |
| --- | :---: | :---: | --- |
| `backend/app/services` | 37 | 11,988 | [rag_judge_service.py](../../backend/app/services/rag_judge_service.py) (**1,241 行**)、[rag_evaluation_service.py](../../backend/app/services/rag_evaluation_service.py) (**915 行**)、[qa_dataset_service.py](../../backend/app/services/qa_dataset_service.py) (**752 行**)、[rag_evaluation_runner.py](../../backend/app/services/rag_evaluation_runner.py) (**713 行**) |
| `backend/app/agents` | 16 | 3,414 | [rag_judge_agent.py](../../backend/app/agents/rag_judge_agent.py) (**1,131 行**)、[base.py](../../backend/app/agents/base.py) (**501 行**) |
| `backend/app/api` | 20 | 3,021 | [datasources.py](../../backend/app/api/v1/datasources.py) (**477 行**，含 130 行上传编排) |
| `frontend/src/pages` | — | — | [QaDatasets/index.jsx](../../frontend/src/pages/QaDatasets/index.jsx) (**882 行**，17 个 `useState`)、[RagEvaluations/Compare.jsx](../../frontend/src/pages/RagEvaluations/Compare.jsx) (**569 行**)、[KnowledgeBase/index.jsx](../../frontend/src/pages/KnowledgeBase/index.jsx) (**545 行**) |

---

## 3. 架构全景与核心亮点

```mermaid
flowchart TD
    Client["React 18 SPA (Vite / TanStack Query / Zustand)"] -->|"HTTPS / REST + SSE"| Nginx["Nginx 反向代理"]
    Nginx -->|"HTTP/1.1"| API["FastAPI API (Uvicorn × 2)"]
    API -->|"依赖倒置 (Ports)"| Composition["Composition Root (enqueue / executors)"]
    Composition -->|"Celery Broker"| Redis[("Redis 7 (队列 / 限流 / 黑名单)")]
    Redis -->|"Prefork Workers"| Worker["Celery Worker & Beat"]
    API -->|"Async SQLAlchemy"| PG[("PostgreSQL 14 + pgvector")]
    Worker -->|"Persistent Event Loop"| PG
    API -->|"S3 API"| MinIO[("MinIO 对象存储")]
    Worker -->|"BYOK / OpenAI-Compat"| LLM["DeepSeek / ASR / WeKnora"]
```

### 值得肯定并坚持的工程实践
1. **严格的分层架构与零欠账门禁**：[`.importlinter`](../../backend/.importlinter) 将 `api → tasks → services → application → agents → repositories → ports → models → schemas → core` 的单向依赖纳入 CI 强门禁，并通过 `app/composition` 彻底解决循环依赖。
2. **务实的 AI 基础设施选型（ADR-001）**：果断移除 LangChain/LangGraph，采用轻量自研 `LLMClient` + 显式状态机编排器，显著降低依赖复杂度并提升可控性。
3. **前端认证存储安全基线**：`access_token` 仅存内存、`refresh_token` 走 `HttpOnly` Cookie 轮换，且全局无 `dangerouslySetInnerHTML`。
4. **高质量的测试文化**：后端 860+ 单元测试、前端 98 个测试文件（覆盖率门禁 80%）、真实后端 Playwright E2E 及 `ops/backup/drill.sh` 恢复演练脚本。

---

## 4. 分级缺陷与风险清单

> 严重度定义：**P0 阻断级**（安全漏洞、跨租户泄漏、数据丢失/任务卡死、生产不可用）；**P1 高风险**（核心功能 Bug、性能瓶颈、可靠性与防御纵深缺失）；**P2 中风险**（架构漂移、可维护性退化、次要性能问题）；**P3 低风险**（代码整洁度与最佳实践优化）。

---

### P0 — 阻断级（必须立即修复）

#### [P0-1] 多租户隔离绕过：`rag_evaluation` 仓储层遗漏 `tenant_id` 过滤
- **位置**：[rag_evaluation.py](../../backend/app/repositories/rag_evaluation.py#L46-L75)、[rag_evaluation.py](../../backend/app/repositories/rag_evaluation.py#L152-L182)
- **问题**：`list_runs()` 和 `list_runs_for_summary()` 方法签名接收了 `tenant_id: uuid.UUID | None = None`（由 `rag_evaluation_service.py:378` 传入），但 SQL 语句中**完全没有附加 `stmt.where(RagEvaluationRun.tenant_id == tenant_id)`**。
- **影响**：启用 `TENANT_ENFORCEMENT_ENABLED=True` 后，当 `platform_admin` 通过 `X-Tenant-Id` 切换特定租户视图（此时 `user_id=None`）时，会返回**全平台所有租户**的评测运行记录与汇总数据。
- **修复建议**：在两处查询中补齐 `if tenant_id is not None: stmt = stmt.where(RagEvaluationRun.tenant_id == tenant_id)`，并补充跨租户隔离集成测试。

#### [P0-2] WeKnora RAG 适配器存在路径穿越注入与跨租户 IDOR
- **位置**：[weknora.py](../../backend/app/services/rag/weknora.py#L53-L120)、[rag.py](../../backend/app/api/v1/rag.py#L108-L122)
- **问题**：
  1. **路径注入**：用户传入的 `config["knowledge_base_id"]` 未经正则校验或 URL 编码，直接拼接进 `f"/api/v1/knowledge-bases/{kb_id}/hybrid-search"`（`weknora.py:95`），构造 `../../admin/...#` 可借服务端 `X-API-Key` 请求 WeKnora 任意内部接口。
  2. **跨租户 IDOR**：全局共用单一 `WEKNORA_API_KEY` / `WEKNORA_TENANT_ID`，却允许任意租户在请求体中指定任意 `knowledge_base_id` / `agent_id`。
- **修复建议**：对 `kb_id` / `agent_id` 强制严格白名单正则（`^[a-zA-Z0-9_-]{1,128}$`）并 URL 编码；建立租户与 WeKnora KB/Agent 的绑定校验表（或租户级独立凭据）。

#### [P0-3] 生产环境弱默认 `JWT_SECRET_KEY` 等不安全默认值无启动期强校验
- **位置**：[config.py](../../backend/app/core/config.py#L29)、[config.py](../../backend/app/core/config.py#L108-L134)
- **问题**：`JWT_SECRET_KEY` 默认值为 `"your-jwt-secret-key-change-this"`，且 `DEBUG=True`、`AUTH_COOKIE_SECURE=False`、`MINIO_ACCESS_KEY/SECRET_KEY="minioadmin"`、`SEED_DEMO_PASSWORD="demo123"`。缺少启动期 `model_validator`，生产环境若漏配环境变量，攻击者可离线伪造任意 `platform_admin` JWT。
- **修复建议**：在 `Settings` 增加 Pydantic `model_validator`，当 `ENVIRONMENT in ("production", "staging")` 时，若 `JWT_SECRET_KEY` 为默认值或长度 `< 32`、或 `DEBUG=True`、或 `AUTH_COOKIE_SECURE=False`，直接拒绝启动（Fail-Fast）。

#### [P0-4] 8 个异步任务接口存在「先入队、后提交事务」竞态，导致任务永久卡死 `pending`
- **位置**：[datasources.py](../../backend/app/api/v1/datasources.py#L338)、[datasources.py](../../backend/app/api/v1/datasources.py#L403)、[datasources.py](../../backend/app/api/v1/datasources.py#L472)、[analysis.py](../../backend/app/api/v1/analysis.py#L81)、[analysis.py](../../backend/app/api/v1/analysis.py#L276)、[knowledge.py](../../backend/app/api/v1/knowledge.py#L57)、[reports.py](../../backend/app/api/v1/reports.py#L55)、[tasks.py](../../backend/app/api/v1/tasks.py#L184-L186)
- **问题**：上述 8 个接口仅 `session.flush()` 了 `Task` 记录就立即调用 `enqueue.enqueue_*()` 发送到 Redis，而真正的 `await session.commit()` 在路由返回后才由 `get_db()` 执行。低延迟场景下 Celery Worker 会先于事务提交查库，返回 `None` 并静默丢弃，导致任务永久停留在 `pending`。（注意：[rag_evaluations.py](../../backend/app/api/v1/rag_evaluations.py#L161-L163) 已修复此问题，但未推广到其余 8 个接口。）
- **修复建议**：抽象统一的 `commit_and_dispatch()` 辅助函数（先 `commit()` 落库，再入队，若 Broker 异常则回写 `failed`），替换所有 8 处调用。

#### [P0-5] 生产 Compose 将内部服务与未鉴权管理面直接暴露到 `0.0.0.0`
- **位置**：[docker-compose.prod.yml](../../docker-compose.prod.yml#L26)、[docker-compose.prod.yml](../../docker-compose.prod.yml#L85-L86)、[docker-compose.prod.yml](../../docker-compose.prod.yml#L176-L193)
- **问题**：
  - `api` 映射 `"8000:8000"`，完全绕过 Nginx TLS 与 `/docs`、`/metrics` IP 白名单；
  - `prometheus`（`9090:9090`）与 `grafana`（`3000:3000`，默认回退密码 `admin`）直接暴露公网；
  - `redis` 未配置 `--requirepass`，内部网络无鉴权。
- **修复建议**：移除 `api` 的宿主机端口映射（或仅绑定 `127.0.0.1`）；Prometheus/Grafana 绑定 `127.0.0.1` 且移除 `:-admin` 默认密码；Redis 启用 `--requirepass ${REDIS_PASSWORD:?required}`。

#### [P0-6] Nginx 静态 `upstream` DNS 缓存导致 `api` 重建后必然 502
- **位置**：[nginx.conf](../../nginx/nginx.conf#L36-L38)、[nginx.cloud.conf](../../nginx/nginx.cloud.conf#L36-L38)
- **问题**：`upstream aiinsight_api { server api:8000; }` 在启动时解析一次 IP 并永久缓存，导致每次重建 `api` 容器后 Nginx 持续 502 直到人工重启。
- **修复建议**：在 `http {}` 配置 Docker 内置 DNS `resolver 127.0.0.11 valid=10s ipv6=off;`，并在 `location` 中使用变量 `set $api_upstream http://api:8000; proxy_pass $api_upstream;` 彻底根除 502 陷阱。

---

### P1 — 高风险（下个版本发布前修复）

#### 后端核心与并发可靠性
1. **中间件注册顺序颠倒破坏 429 响应的 CORS & 限流预检请求** — [main.py](../../backend/app/main.py#L45-L57)、[rate_limit.py](../../backend/app/middleware/rate_limit.py#L42-L68)  
   FastAPI 中间件按 LIFO 执行，`CORSMiddleware` 注册在最先（最内层），导致 `RateLimitMiddleware` / `DegradationMiddleware` 短路返回 429 时缺失 CORS 头，浏览器直接报跨域错误；且 `OPTIONS` 和 `/api/v1/health` 未豁免。**建议**：将 `CORSMiddleware` 移至最后注册，跳过 `OPTIONS` 并豁免 `/api/v1/health`。
2. **`DegradationMiddleware` 每请求查库 + 熔断阻断控制面接口** — [degradation_middleware.py](../../backend/app/middleware/degradation_middleware.py#L54-L81)  
   每个认证请求都新开 `SessionLocal()` 对 `llm_calls` 做 `SUM(total_cost)` 聚合，连接池压力翻倍；且 `STOPPED` 状态连 `/auth/logout` 和 `/me/llm-credential`（用户配自己 BYOK Key 解锁的路径）都被 429 拦截。**建议**：Redis 缓存 30s 成本比例，且仅拦截 AI 触发类路由。
3. **Celery Prefork 连接池耗尽 + 每任务 `dispose_engine()` 反模式** — [database.py](../../backend/app/core/database.py#L38-L58)、[celery.py](../../backend/app/core/celery.py#L21-L33)、[cleaning_service.py](../../backend/app/services/cleaning_service.py#L720)  
   每进程默认 `pool_size=20, max_overflow=40`（最高 60 连接），prefork 4-8 并发即可打爆 PG `max_connections`；同时 4 个任务末尾调用 `await dispose_engine()` 销毁连接池，且 `@worker_process_init` 中每个子进程争抢同一 `WORKER_METRICS_PORT`。**建议**：Worker 使用小连接池并在 `@worker_process_init` 执行一次 `dispose_engine()`，移除任务内重复销毁。
4. **任务异常处理未先 `rollback()` 导致状态永久卡死 `running`** — [cleaning_service.py](../../backend/app/services/cleaning_service.py#L694-L706)、[report_service.py](../../backend/app/services/report_service.py#L623-L642)  
   发生 SQLAlchemy 异常后 session 已失效，`except` 块直接写 `task.status = "failed"` 并 `commit()` 会抛 `PendingRollbackError`。**建议**：先 `await session.rollback()` 或使用新 session 更新失败状态。
5. **FastAPI 异步事件循环中存在同步阻塞 I/O 与大文件全量读入内存** — [datasources.py](../../backend/app/api/v1/datasources.py#L275-L279)、[storage_service.py](../../backend/app/services/storage_service.py#L46-L119)  
   `upload_file` 在事件循环同步执行 `tmp_path.read_bytes()`（最高 100 MB）、`parsers.parse_upload` 及同步 `minio.Minio` HTTP 上传，单次上传阻塞整个 worker。**建议**：使用 `asyncio.to_thread` 并复用单例 MinIO 客户端。
6. **缺少 FastAPI `lifespan` 优雅停机清理** — [main.py](../../backend/app/main.py#L38-L42)  
   `dispose_engine()` 和 `close_redis()` 未注册到 `lifespan`，滚动重启时连接池无法平滑释放。
7. **`require_llm_credential` 忽略 `BYOK_ENABLED=False` 且遗漏 `POST /rag/evaluations`** — [deps.py](../../backend/app/api/v1/deps.py)（[deps.py](../../backend/app/api/deps.py#L153-L170)）、[rag_evaluations.py](../../backend/app/api/v1/rag_evaluations.py#L148-L165)  
   关闭 `BYOK_ENABLED` 但未开 `ALLOW_SERVER_KEY_FALLBACK` 会导致全员 428；而 `POST /rag/evaluations` 在 `query` 模式下会调 LLM Judge 却缺少该守门依赖。

#### 安全防御纵深
8. **限流中间件可被 `X-Forwarded-For` 伪造绕过、非原子计数且 Redis 抖动致全站 500** — [rate_limit.py](../../backend/app/middleware/rate_limit.py#L22-L54)  
   无条件信任 `X-Forwarded-For` 最左 IP；`INCR` + `EXPIRE` 非原子且无 `try/except` 降级；`PUT /me/llm-credential` 与 `PUT /me/asr-credential` 触发外发 HTTP 探测却未接入验签限流。**建议**：仅信任 `TRUSTED_PROXIES` 写入的 `X-Real-IP`，改用 Lua/Pipeline 原子计数并 Fail-Open，补齐登录防爆破与凭据验证限流。
9. **XLSX 压缩炸弹（Zip Bomb）OOM DoS & 缺少魔数校验** — [parsers.py](../../backend/app/services/parsers.py#L121-L151)、[datasources.py](../../backend/app/api/v1/datasources.py#L244-L277)  
   仅按扩展名校验；`_parse_xlsx` 解压前未检查 ZIP 解压后总大小与行列上限，百 KB 恶意 `.xlsx` 可撑爆内存。**建议**：解析前检查 `ZipFile.infolist()` 总解压字节数与压缩比，增加文件魔数校验。
10. **报告导出 Excel 公式注入 & PDF 元数据未转义** — [report_service.py](../../backend/app/services/report_service.py#L283-L308)、[report_service.py](../../backend/app/services/report_service.py#L387-L393)  
    `render_excel()` 未对 `=`, `+`, `-`, `@` 开头的单元格加 `'` 前缀；`render_pdf()` 拼接 `meta_parts` 漏调 `_pdf_escape()`。

#### AI / Agent 引擎
11. **`CostAwareRetryGuard` 实际为空转 & `adhoc:0` 幂等键冲突丢失成本记录** — [retry_guard.py](../../backend/app/utils/retry_guard.py#L26-L38)、[cost_tracker.py](../../backend/app/repositories/cost_tracker.py#L39-L53)、[cost_tracker.py](../../backend/app/repositories/cost_tracker.py#L190-L207)  
    - 没有任何 `LLMError` 设置 `total_tokens`，重试 Token 预算永远为 0，熔断永不触发；
    - `task_id=None` 且 `scope=None` 时幂等键固定为 `"adhoc:0"`，`ON CONFLICT DO UPDATE` 导致所有临时 LLM 调用互相覆盖；
    - `get_daily_cost()` 只统计 `status == "success"`，忽略了已扣费的失败/修复调用。
12. **`DegradationManager.model_for_level` 静默覆盖 Agent 自定义模型** — [base.py](../../backend/app/agents/base.py#L292)、[degradation_manager.py](../../backend/app/agents/degradation_manager.py#L47-L50)  
    未降级时强行返回 `settings.DEFAULT_LLM_MODEL`，导致任何 `AgentConfig.model` 配置失效。

#### 前端关键缺陷
13. **知识库覆盖率时间周期选择器失效（`queryKey` 缺失 `params`）** — [useKnowledge.js](../../frontend/src/hooks/useKnowledge.js#L9)、[useKnowledge.js](../../frontend/src/hooks/useKnowledge.js#L66-L72)  
    切换 7/14/30/90 天周期时，React Query 命中同一缓存键 `['knowledge', 'coverage', datasourceId]`，不会重新拉取数据。
14. **SSE 任务流绕过 Token 刷新（首屏竞态 + 过期死循环）与 CRLF 分帧 Bug** — [taskStream.js](../../frontend/src/lib/taskStream.js#L62-L86)  
    直接用原生 `fetch` 读内存 `accessToken`，刷新页面或 Token 过期后陷入 401 死循环；且仅按 `\n\n` 分帧，遇 `\r\n\r\n` 会导致缓冲区无限增长。
15. **Axios 401 拦截器边界漏洞 & 跨账号数据源 ID 残留** — [client.js](../../frontend/src/api/client.js#L79-L140)、[auth.js](../../frontend/src/api/auth.js#L10-L22)、[useAuth.js](../../frontend/src/hooks/useAuth.js#L37-L47)  
    登录请求缺 `withCredentials: true`（跨域部署将丢失 Refresh Cookie）；登录 401 未排除出刷新拦截；登出时未清理 `useDatasourceStore`，同浏览器切换账号会短暂携带上个账号的 `datasourceId`。
16. **Markdown 行内代码渲染损坏（`react-markdown` v9 移除 `inline` 属性）** — [Markdown.jsx](../../frontend/src/components/common/Markdown.jsx#L21-L33)  
    所有行内代码全部落入块级代码样式，破坏报告与 FAQ 排版。
17. **前端 `toCsv()` 缺少公式注入转义 & 登录页开放重定向边界** — [download.js](../../frontend/src/lib/download.js#L11-L18)、[Login/index.jsx](../../frontend/src/pages/Login/index.jsx#L58-L60)  
    `qaDatasetExport.js` 做了防公式注入，但公共 `toCsv()` 未做；`returnUrl.startsWith('/')` 允许 `//evil.com` 协议相对跳转。

#### 基础设施与可观测性
18. **多容器并发执行 `alembic upgrade head` 竞态 + 生产默认开启 Demo Seed** — [docker-entrypoint.sh](../../backend/scripts/docker-entrypoint.sh#L5-L13)  
    `api`/`worker`/`beat` 并行启动同时跑 DDL 迁移，存在锁冲突与崩溃重启风险。**建议**：拆出独立一次性 `migrate` 容器，生产默认 `SEED_DEMO_DATA_ON_START=0`。
19. **告警链路完全未接通 + Uvicorn 多进程 Prometheus 指标失真** — [prometheus.yml](../../ops/prometheus/prometheus.yml)、[alertmanager.yml](../../monitoring/alertmanager/alertmanager.yml#L25-L33)、[Dockerfile](../../backend/Dockerfile#L55)、[main.py](../../backend/app/main.py#L113)  
    - `prometheus.yml` 未挂载 `alerts.yml`、`docker-compose.prod.yml` 无 `alertmanager` 服务，且 `alertmanager.yml` 将原始 JSON 直连飞书 Webhook（飞书会直接拒收）；
    - `uvicorn --workers 2` 未启用 `PROMETHEUS_MULTIPROC_DIR`，每次抓取命中随机进程导致指标跳变失真；同时缺少 HTTP RED（Rate/Errors/Duration）指标。
20. **容器无资源限制/日志轮转、缺少安全头与 CI 安全扫描、忽略文件泄漏风险** — [docker-compose.prod.yml](../../docker-compose.prod.yml)、[nginx.cloud.conf](../../nginx/nginx.cloud.conf#L40-L61)、[test.yml](../../.github/workflows/test.yml)、[`.gitignore`](../../.gitignore#L42-L108)、[`.dockerignore`](../../.dockerignore#L1-L12)  
    - 无 `mem_limit` 与 `json-file` 日志轮转（PyTorch + FFmpeg 易 OOM）；MinIO 使用 `:latest`；后端单阶段镜像残留 `build-essential`；
    - Nginx 缺 `server_tokens off`、HSTS/CSP/X-Frame-Options/X-Content-Type-Options 及边缘限流；
    - CI 无 `pip-audit`/`npm audit`/`bandit`/`gitleaks`，且 `requirements.txt` 固定了有已知 CVE 的 `python-jose==3.3.0` 与 `python-multipart==0.0.6`；
    - `.gitignore` 未匹配 `*.local.md` 和 `.env.production`；根 `.dockerignore` 未排除 `secrets/` 和 `deploy-*.tar.gz`（每次前端构建都将本地密钥与 9 个 tarball 传进 Docker daemon）；云端 compose 与仓库漂移。

---

### P2 — 中风险（计划排期优化）

| 编号 | 领域 | 问题摘要与位置 | 建议方案 |
| :---: | --- | --- | --- |
| **P2-1** | 后端架构 | 15 个 Service 与 2 个 API 模块绕过 Repository 直接写 SQL（[tasks.py](../../backend/app/api/v1/tasks.py#L58)、[rag_evaluations.py](../../backend/app/api/v1/rag_evaluations.py#L44)） | 补齐 `task`/`datasource`/`user`/`report` Repository，CI 增加 `api/` 禁止直接 import `sqlalchemy.select` 门禁 |
| **P2-2** | 数据库 | 分页查询缺省 `sort` 时无 `ORDER BY` 导致翻页重复/漏行（[pagination.py](../../backend/app/repositories/pagination.py#L31-L45)）；`Task` ORM 约束漏 `'rag_eval'`（[task.py](../../backend/app/models/task.py#L34-L37)）；`RagEvaluationRun.dataset_id` 缺索引；`raw_data` 列表无分页且拉取 200KB JSONB | `paginate()` 增加必选或默认 `default_sort`（含 `id` tie-breaker）；同步 ORM 约束；补索引并延迟加载大字段 |
| **P2-3** | AI / RAG | `pgvector` 混合检索公式排序导致无法命中 HNSW 索引、全表扫描（[knowledge_base.py](../../backend/app/repositories/knowledge_base.py#L128-L153)）；`embedding_service._get_model()` 懒加载非线程安全（[embedding_service.py](../../backend/app/services/embedding_service.py#L26-L61)）；`parse_with_repair` 绕过重试与降级模型（[base.py](../../backend/app/agents/base.py#L306-L329)） | 混合检索改为两阶段 CTE（向量 Top-K 走索引 + 词法 Top-K，再 RRF 融合）；`_get_model()` 加双检锁；修复调用接入 `async_retry` 与降级模型 |
| **P2-4** | 异步 / 媒体 | 音视频转写将整文件读入内存且切片循环无取消检查（[media_service.py](../../backend/app/services/media_service.py#L242-L404)）；SSE 每客户端每秒轮询 PG（[tasks.py](../../backend/app/api/v1/tasks.py#L94-L139)）且过 `BaseHTTPMiddleware` | 流式 `fget_object` 落盘，每切片检查 `is_cancelled()`；SSE 改 Redis Pub/Sub 并定期复检 Token 有效性；中间件改纯 ASGI |
| **P2-5** | 安全细节 | 刷新 Token 轮换存在并发 TOCTOU（[auth_service.py](../../backend/app/services/auth_service.py#L108-L126)）；`url_guard.py` 在事件循环同步 DNS 解析且未防 DNS Rebinding；本地存储路径缺 `is_relative_to` 校验（[storage_service.py](../../backend/app/services/storage_service.py#L72-L76)） | 刷新改用 Redis `SET NX EX` 原子消费；DNS 放 `to_thread`；增加 `_safe_local_path` 边界断言 |
| **P2-6** | 模块拆分 | 后端 [rag_judge_service.py](../../backend/app/services/rag_judge_service.py) (1,241 行)、[rag_judge_agent.py](../../backend/app/agents/rag_judge_agent.py) (1,131 行) 与前端 [QaDatasets/index.jsx](../../frontend/src/pages/QaDatasets/index.jsx) (882 行) 过于庞大 | 后端拆分为 `services/rag_judge/` 子包；前端拆分面板组件并将裸 API 调用迁回 `useQaDatasets` hooks |
| **P2-7** | 前端性能与健壮性 | `main.jsx` 空闲时无差别预加载全部 15 个路由（含未登录页）；`vite.config.js` 无 `manualChunks`；`framer-motion` 仅用于 3 处简单淡入却打入首屏；Dashboard 每 30s 发 5 个请求（含 3×100 行全量拉取且超百条静默截断）；缺少路由级 `ErrorBoundary`；无 TypeScript/checkJs | 改为侧边栏 Hover 预加载 + `manualChunks`；评估用 CSS 替换 `framer-motion`；后端提供 `/dashboard/summary`；`<Outlet />` 外套独立 `ErrorBoundary`；先以 `jsconfig.json + checkJs` 渐进引入类型检查 |
| **P2-8** | 运维与迁移 | 迁移脚本 `023`/`026` 在大表上非 `CONCURRENTLY` 建索引且 CI 未测 `alembic downgrade`；备份脚本通过命令行传 `MC_HOST_local` 凭据且无备份失败告警；Nginx `/metrics` 漏 `172.16.0.0/12` 且 SSE 缺 `proxy_http_version 1.1` | 后续大表索引走 `CONCURRENTLY`；CI 增 `downgrade -1 && upgrade head`；备份凭据走 0600 `env-file` 并输出心跳指标 |

---

### P3 — 低风险（持续改进与工程卫生）

1. **Windows 换行符导致 Prompt 资产 SHA-256 单测失败**：[`.gitattributes`](../../.gitattributes) 补充 `backend/app/agents/** text eol=lf`（或在校验函数内统一标准化 `\r\n` → `\n`），消除跨平台测试误报。
2. **后端代码整洁度**：清理跨模块私有调用 `_datasource_or_404`（[analysis.py](../../backend/app/api/v1/analysis.py#L60)、[knowledge.py](../../backend/app/api/v1/knowledge.py#L50)）；统一 `READ_ROLES`/`WRITE_ROLES` 与 `_now_naive()`；替换请求路径中的 `assert` 为领域异常。
3. **前端与测试卫生**：移除 [vitest.config.js](../../frontend/vitest.config.js#L24) 遗留的 `passWithNoTests: true`；为 `QaDatasets` / `RagEvaluations` 补齐冒烟级 E2E；优化 `Table.jsx` 排序 `useMemo` 与选中集合 `Set`。
4. **GitHub Actions 加固**：添加 `permissions: { contents: read }`、`concurrency` 取消组、统一 CI 与 Dockerfile 的 Node 22 版本，并增加 `nginx -t` / `promtool check rules` 校验。

---

## 5. 分阶段整改路线图

```mermaid
flowchart LR
    P0["Phase 0: 止血修复 (1-2 天)\n• P0-1 补 tenant_id 过滤\n• P0-2 WeKnora 校验与隔离\n• P0-3 生产配置启动校验\n• P0-4 8 接口先提交再入队\n• P0-5 收敛暴露端口+Redis 密码\n• P0-6 Nginx 动态 DNS 解析"]
    P1["Phase 1: 生产加固 (1 周)\n• CORSMiddleware 排序 & 限流加固\n• Celery 连接池治理 & rollback 修复\n• XLSX 炸弹防护 & 导出防公式注入\n• 前端 5 项 P1 修复\n• 独立 migrate 容器 & 告警闭环\n• 修复 .gitignore/.dockerignore"]
    P2["Phase 2: 架构演进 (2-4 周)\n• RAG Judge / QaDatasets 巨型模块拆分\n• pgvector 混合检索走索引\n• CI 安全扫描 + 镜像不可变发布\n• Dashboard 聚合接口 + 路由级 ErrorBoundary"]
    P3["Phase 3: 长期治理 (持续)\n• 前端渐进 TypeScript 化\n• 补齐核心 Repository 门禁\n• SSE 迁 Redis Pub/Sub\n• MultiFernet 密钥轮换"]

    P0 --> P1 --> P2 --> P3
```

---

> **架构师总结建议**：本项目已经跨过了“能跑起来”的 MVP 阶段，具备非常扎实的底层架构骨架。当前 ROI 最高的投入不是继续堆砌新功能，而是用 **1~1.5 周**集中清零 **P0（6 项）+ P1 核心安全/可靠性/观测项**，把工程质量从“开发期高分”真正提升到“生产级可托付”。

---

## 6. 整改进度台账（实时更新）

| 阶段 | 覆盖项 | 对应 PR / 提交 | 状态 | 备注 |
| --- | --- | --- | :---: | --- |
| **Phase 0（止血修复）** | P0-1 ~ P0-6（全部 6 项） | PR #75 (`cf8ba74`) | ✅ 已验收 | 多租户过滤、WeKnora 路径白名单与 IDOR 防护、生产 Fail-Fast、8 接口先提交再入队、Compose 端口收敛与 Redis 密码、Nginx 动态 DNS |
| **Phase 1-A（前端 P1）** | P1-13 ~ P1-17（全部 5 项） | PR #76 (`f5416e4`) | ✅ 已验收 | 覆盖率 `queryKey`、SSE 单飞刷新与 CRLF 分帧、登录 `withCredentials` & 登出清 `datasourceId`、Markdown v9 行内代码、CSV 防公式注入与防开放重定向 |
| **Phase 1-B（后端 P1）** | P1-1 ~ P1-10（全部 10 项） | PR #77 (`fcb8127`) | ✅ 已验收 | CORS LIFO 顺序、`lifespan`、降级中间件缓存与控制面放行、Celery 连接池清理、异常 `rollback()`、上传 `to_thread`、BYOK 守门、原子 Lua 限流 + Fail-Open、XLSX 压缩炸弹与报告导出安全 |
| **Phase 1-C（AI 与基建）** | P1-11 / 12 / 18 / 19 / 20 | PR #78 (`8878637`) + PR #79 (`51e8542`) | ✅ 已验收 | 重试 Token 保守计费、`adhoc` 唯一 scope、保留 Agent 自定义模型、独立 `migrate` 容器、容器限额与日志轮转、Nginx 安全头 snippet 与 Prometheus `alerts.yml` 挂载修正 |
| **Phase 1-D（观测与安全扫描）** | P1-19 / P1-20 尾项 | PR #80 (`5e6c011`) | ✅ 已验收 | Uvicorn `PROMETHEUS_MULTIPROC_DIR` 聚合、纯 ASGI HTTP RED 指标、`python-jose==3.4.0` / `python-multipart==0.0.20` 升级、CI `Bandit` / `pip-audit` / `npm audit`（Bandit 0 告警） |
| **Phase 2-A（检索与 DB）** | P2-2 / P2-3 + 2 项多进程微调 | PR #81 (`e96397a`) | ✅ 已合入 | `pgvector` 两阶段 CTE 混合检索、`_get_model()` 双检锁、`parse_with_repair` 重试/降级模型、`paginate()` `id` tie-breaker（含 `qa_dataset.list_items` 默认 `item_key` 排序）、`Task` ORM `'rag_eval'` 约束、`mark_process_dead` 与 worker/beat/migrate 置空多进程目录 |
| **Phase 2-B（前端性能与容错）** | P2-3 / P2-4 | PR #82 | ✅ 已合入 | Vite `manualChunks` 拆包（主包 157.9 kB，消除 >500 kB 告警）、按登录态门控 `preloadRoutes()`、`AppLayout` 路由级 `<ErrorBoundary resetKey={pathname} compact>`、`vitest.config.js` 清理 |
| **Phase 2-C（认证与 SSRF 细节）** | P2-5 | PR #83 (`ee5446b`) | ✅ 已合入 | Refresh Token 原子消费（`consume_token_once` 基于 Redis `SET NX EX` 防并发 TOCTOU 重放）、`url_guard.assert_safe_base_url_async`（`asyncio.to_thread` 卸载阻塞 DNS 解析，避免阻塞 FastAPI 事件循环） |
| **Phase 2-D（核心仓储与门禁）** | P2-1 | PR #84 (`1405a63`) | ✅ 已合入 | 新增 `task`/`datasource`/`report`/`user` 4 个核心仓储，清空 `app/api` 全部直写 `sqlalchemy.select`，并在 `.github/workflows/test.yml` 新增 API 禁直写 SQL CI 门禁 |
| **Phase 2-E（聚合接口与流式存储）** | P2-7 / P2-2 / P2-4 / P2-5 | PR #85 (`918ca6c`) | ✅ 已合入 | 新增 `GET /api/v1/dashboard/summary` SQL 聚合接口（无百条截断）、迁移 027 补齐 `rag_evaluation_runs.dataset_id` 索引、`storage_service` 全路径 `_safe_local_path` 边界校验与 `download_to_path` 流式落盘（媒体转写不再整文件读入内存） |
| **Phase 2-F（巨型模块拆分）** | P2-6 | PR #86 (`d4ed0d9`) | ✅ 已合入 | 1,332 行 `rag_judge_service.py` 拆分为 `app/services/rag_judge/` 子包（`models.py` / `faithfulness_v2.py` / `faithfulness_v3.py` / `runner.py`），原模块保留 80 行兼容门面零破坏迁移 |
| **Phase 2-G（P2-4/P2-8/P3 尾项）** | P2-4 / P2-8 / P3 | PR #87 (`0e3a569`) | ✅ 已合入 | 音视频转写切片循环接入 `should_cancel`（`MediaCancelledError` 中止续跑）、SSE 接入 Redis Pub/Sub 唤醒 + 定期复检 Token 有效性、CI 增加 `alembic downgrade -1 && upgrade head` 回滚验证、`.gitattributes` 统一 `backend/app/agents/**` LF 换行 |
| **Phase 2-H（前端聚合 & 巨型拆分收口）** | P2-7 / P2-6 | PR #88 (`f124b89`) + PR #89 + PR #90 | ✅ 已完成 | 前端 `useDashboard` 切换为单请求 `GET /api/v1/dashboard/summary`；后端 1,201 行 `rag_judge_agent.py` 拆分为 `app/agents/rag_judge/` 子包；前端 925 行 `QaDatasets/index.jsx` 拆分为 `components/` 子组件（主文件降至 360 行） |
