# 29 · Phase 5：可配置交互式平台 Copilot 探索与演进计划

> **状态**：Phase 5A / 5B 已上线，Phase 5C 已实现（技术栈：**方案 A — 全自研薄 ReAct 循环 + HITL 确认动作卡片 + 对话内 Playground 实测求证**）  
> **日期**：2026-12-17  
> **关联**：[`13-ADR-001-移除LangChain与LangGraph.md`](./13-ADR-001-移除LangChain与LangGraph.md)、[`24-Phase3A-Agent监控与链路追踪底座方案.md`](./24-Phase3A-Agent监控与链路追踪底座方案.md)、[`25-Phase3B-RAG评测飞轮闭环方案.md`](./25-Phase3B-RAG评测飞轮闭环方案.md)、[`26-Phase4-第三方RAG知识库体检与优化框架方案.md`](./26-Phase4-第三方RAG知识库体检与优化框架方案.md)、[`AGENTS.md`](../../AGENTS.md)  
> **背景**：Phase 1–4 已建成「QA 考题集 → 通用外部接入（黑盒/灰盒 HTTP + BYO-Traces + 第三方 OpenAI 兼容 BYOK）→ 自适应指标与诊断 → Playground 单题重跑与纵向回归 → Observability 链路追踪」的完整底座。本文基于产品边界拍板、业界标杆调研及技术栈重估，沉淀面向 **数据清洗 + RAG 评测** 的可配置交互式 Copilot 演进方案。

---

## 1. 产品定位与已拍板边界

不做贴在侧边的空白聊天框，而是建设 **「一套通用交互底座 + 模块化可插拔技能包（Skill Profiles）」的平台级 Copilot**：

1. **两大核心使用场景**：
   - **数据清洗模块（`/data-cleaning`）**：面向数据准备人员，用真实统计与抽样明细回答「这批数据质量如何、问题分布在哪、哪些样本值得沉淀为 RAG 考题」。
   - **RAG 评测模块（`/rag-evaluations/:runId` 及 `/rag-evaluations/compare`）**：面向调优与交付人员，跳过逐条翻表，直接输出 **「系统瓶颈定性 + 按优先级排序的优化方案（知识库 / 检索 / Prompt / 拒答）+ 可点证据锚点」**。
2. **模块化可配置**：用户可在全局设置及抽屉顶部按模块开关助手、切换权限模式（只读 / HITL 确认动作卡片）、填写业务补充指令、配置抽样深度与快捷提问。
3. **按业务对象独立存历史**：
   - RAG 评测：按 `run_id` 独立保存聊天记录（重进自动恢复，支持一键清空）；
   - 数据清洗：按 `datasource_id` 独立保存聊天记录（与页面数据源切换心智一致）。
4. **明确不做（Non-Goals）**：
   - 不做复杂报告导出，不耦合「报告中心」；
   - 不做无人工确认的静默改库、自动修改外部 RAG 系统或自动发布考卷；
   - 不允许在黑盒模式（`has_contexts=False`）下臆测“漏召回 / 切片太碎”。

---

## 2. 业界标杆调研与设计借鉴

| 标杆产品 | 核心定位 | 关键交互与能力亮点 | 对本项目的直接启发 |
| --- | --- | --- | --- |
| **Braintrust Loop** | 评测与 Prompt 优化内置助手 | 自然语言查实验失败模式、跨 Run 对比归因、基于错题生成 Prompt 修订建议、将失败日志转为评测数据集 | 评测助手的核心价值不是“播报分数”，而是从 Badcase 直接推导“改哪里（知识/检索/Prompt）” |
| **LangSmith Polly + Insights Agent** | 全工作台嵌入式调试助手 + 自动聚类引擎 | 右侧常驻抽屉随页面上下文自动切换；Insights Agent 聚出高频失败模式，Polly 支持多轮追问与执行动作 | 必须解决冷启动不知道问什么：**一键触发高频诊断（自动聚合）+ 多轮追问深挖** |
| **Arize Alyx** | AI 工程师调试 Agent | 自动解析嵌套 Trace 树，区分 RAG 瓶颈（语料缺失 vs 召回噪声 vs 生成合成失败），减少人工翻 JSON | 结合现有灰盒/黑盒分层指标，必须做严格定责与黑盒边界保护 |
| **Databricks Assistant / Hex Magic** | 数据清洗与质量分析 Copilot | **对话式数据画像**：锚定真实 Schema 与异常标签查分布、定位脏数据样本并支持表格/抽屉实时核验 | 数据清洗助手绝不让 LLM “估数”——统计全走确定性查询工具，LLM 只解读异常并带出可核验原记录 |

结合业界 Agentic UX 共识，交互上统一采用 **4 个标准模式**：
1. **工具调用透明化（Legible Tool Calls）**：可折叠实时步骤条替代黑盒 `Thinking...`；
2. **内联可点击证据（Verifiable Citations）**：回答中的题号/记录渲染为可点击胶囊，点击直达详情或 Playground；
3. **高风险动作人工门禁（HITL Confirmation Cards）**：写库/入队操作仅输出结构化确认卡片，用户可编辑并点击「确认执行」才生效；
4. **可配置技能包（Configurable Skills）**：按模块隔离并挂载工具集，避免工具过多导致选错与 Token 浪费。

---

## 3. 模块化能力与交互设计（数据清洗 + RAG 评测）

### 3.1 双模块能力矩阵

| 维度 | 模块 A：数据清洗助手 | 模块 B：RAG 评测调优助手 |
| --- | --- | --- |
| **挂载页面** | `/data-cleaning`（数据清洗页） | `/rag-evaluations/:runId`（Run 详情页）与 `/rag-evaluations/compare`（基线对比页） |
| **会话绑定粒度** | `scope_type='cleaning_datasource'`，`scope_id=datasource_id` | `scope_type='rag_run'`，`scope_id=run_id`（对比页绑定 `target_run_id`） |
| **L1 只读工具集（确定性查库，0 副作用）** | 1. `get_cleaning_overview`（总数、分数段分布、复核占比）<br>2. `get_issue_breakdown`（`duplicate` / `pii_redacted` / `empty_ai_response` / `structure_unparsed` 等统计）<br>3. `sample_cleaned_records`（按分数段/问题类型/关键词抽样）<br>4. `get_cleaned_record_detail`（单条清洗前后原文与打分理由）<br>5. `get_cleaning_tasks_summary`（最近清洗/转写任务失败原因与进度） | 1. `get_run_summary`（全量指标、黑盒/灰盒模式、结论边界声明）<br>2. `list_badcases`（按指标/阈值/探针类型/根因筛选低分样本）<br>3. `get_case_detail`（单题 `query`、`answer`、`retrieved_contexts`、`gold_evidence`、Judge 评语）<br>4. `compare_runs`（与基线 Run 逐题涨跌 Diff）<br>5. `get_calibration_and_gaps`（人工复核校准偏差与历史知识缺口） |
| **核心输出结构** | 用真实数据说明质量分布、异常结构与高价值考题候选样本 | ① **核心瓶颈定性**（严守黑盒/灰盒边界）<br>② **P0–P2 系统优化方案**（补知识口径 / 调检索 `top_k` 与重排 / 改 Prompt 片段 / 补拒答规则 + 预计覆盖错题数）<br>③ **可点证据锚点** |
| **内置快捷提问** | • `总结这批数据的整体质量与异常分布`<br>• `挑出最值得人工复核的 10 条低分/异常对话`<br>• `归纳高频业务问题，推荐适合沉淀为 RAG 考题的样本` | • `直接给出本次评测的 Top 3 系统优化方案`<br>• `拆分检索层与生成层问题，各自该怎么改？`<br>• `对比基线，这次改动哪些提升了、哪些退化了？`<br>• `专项排查拒答异常与越界回答` |
| **证据点击联动** | 点击 `[清洗记录 #id · 42分]` → 左侧直接打开 `CleanedDataDrawer` | 点击 `[Q-014 · F=0.20]` → 跳转 `CaseDetail` 或一键带入 `Playground` 单题重跑 |
| **二期 HITL 确认动作卡片** | • `批量标记复核状态`（展示命中条件与条数）<br>• `提炼选中样本为 QA 考题草稿`（写入 `draft` 版本） | • `发起 Badcase 专项重跑`（预填题目与建议参数）<br>• `补充拒答/边界探针考题草稿`<br>• `登记知识库缺口条目` |

### 3.2 可配置体系（双入口：设置页全局默认 + 抽屉顶部即时微调）

1. **设置页「AI 助手配置」Tab（全局默认）**：
   - 模块开关：独立开启/关闭 `数据清洗助手`、`RAG 评测助手`（关闭后隐藏对应页面入口）；
   - 权限模式：`仅只读分析（默认）` / `允许生成确认动作卡片（HITL）`；
   - 按模块独立配置 **业务补充指令（Custom Instructions）**（如场景术语、优先关注的指标与改写风格）；
   - 自定义快捷提问 Chips；
   - 预算与抽样上限：`sample_limit`（默认 `20`，可调 `10–50`）、`max_steps`（默认 `6`，可调 `3–10`）。
2. **抽屉顶部小齿轮（即时微调）**：支持在当前页快速切换权限档位、临时覆盖抽样条数并查看当前上下文边界。

---

## 4. 工程架构与分层落点（对齐 `AGENTS.md`）

严格保持 `api → tasks → services → application → agents → repositories → ports → models → schemas → core` 单向分层与 `lint-imports` 0 违约：

1. **LLM 工具调用扩展**（`app/core/llm.py`）：
   - 为自研 `LLMClient` 补齐 OpenAI 标准 `tools` 入参与 `tool_calls` 响应解析（非流式与流式），复用现有第三方 OpenAI 兼容 BYOK 能力；
   - **弱模型自动降级兜底**：当部分第三方小模型不支持原生 `tools`（返回 400）时，自动降级为「服务端预拉取当前模块核心摘要 + 单轮流式解读」，保证任意第三方模型均可用。
2. **数据模型（迁移 `034`，3 张表，零侵入旧表）**：
   - `copilot_configs`：按 `user_id` 存模块开关、权限档位、Custom Instructions、预算配置与自定义快捷提问（JSONB）；
   - `copilot_sessions`：`UNIQUE (user_id, scope_type, scope_id)`，绑定 `cleaning_datasource` 或 `rag_run`；
   - `copilot_messages`：存 `role`、`content`、`tool_calls`（轨迹摘要）、`citations`（证据锚点 JSONB）、`action_cards`（待确认/已执行/已取消状态）与 Token 消耗。
3. **分层模块落点**：
   - `app/ports/copilot.py`：定义 `CopilotToolPort` Protocol 与统一 Tool Schema（`agents` 不直接依赖 `services` / DB）；
   - `app/agents/copilot_agent.py`：继承 `BaseAgent`，复用 BYOK 解析、重试、成本统计、限额降级与 `agent_spans` 链路追踪（`/observability` 可见完整瀑布流）；
   - `app/services/copilot/`：`registry.py`（技能包注册表）、`cleaning_tools.py`、`rag_eval_tools.py`、`copilot_service.py`（配置、会话、SSE 推送与 HITL 动作执行）；
   - `app/api/v1/copilot.py`：
     - `GET / PUT /api/v1/copilot/config`
     - `GET / DELETE /api/v1/copilot/sessions/{scope_type}/{scope_id}`
     - `POST /api/v1/copilot/sessions/{scope_type}/{scope_id}/messages`（SSE：`tool_start` / `tool_result` / `token` / `citations` / `action_card` / `done`）
     - `POST /api/v1/copilot/actions/{action_id}/confirm`（Phase 5B）
4. **前端组件**：
   - 新增通用 `CopilotDrawer` 组件（步骤条、流式 Markdown + 证据胶囊、快捷 Chips、HITL 确认卡片、设置弹层），挂载于 `DataCleaning/index.jsx`、`RagEvaluations/Detail.jsx`、`RagEvaluations/Compare.jsx` 与 `Settings/index.jsx`。

---

## 5. 技术选型评估：是否引入 LangChain / LangGraph（对照 ADR-001 §7）

根据 [`13-ADR-001-移除LangChain与LangGraph.md`](./13-ADR-001-移除LangChain与LangGraph.md) 第 7 节，此前约定「出现 **ReAct 多轮工具调用** 或 **长时人工中断恢复（HITL checkpoint）**」时可重新评估是否引入 LangGraph。结合本仓库现状评估如下：

| 方案 | LangChain（LLM 客户端 / 链） | LangGraph（图状态机） | 优点 | 代价与风险 | 结论 |
| --- | --- | --- | --- | --- | --- |
| **完全不引入 LangChain** | ❌ 不引入 | — | 保留已落地的多厂商第三方 BYOK、SSRF 防护、usage 直读、cost 统计与 `LLMClient` | 需在 `LLMClient` 补 ~60 行 `tools`/`tool_calls` 解析 | **必选：绝不回退引入 LangChain** |
| **方案 A：全自研薄 ReAct 循环** | ❌ | ❌ | 0 新增依赖；~120 行代码完成有界 Tool 循环 + PG `copilot_sessions`/`action_cards` 持久化（HITL 本质是待确认卡片状态流转，不需要跨进程挂起恢复 Python 栈帧）；完全贴合 1.9 GB 云机与 `lint-imports` 契约 | 若未来要做“多 Agent 自由路由 + 长时分支回溯/时间旅行”，扩展性弱于状态图 | **推荐（Phase 5A / 5B 首选）** |
| **方案 B：仅引 LangGraph 作内部编排** | ❌ | ✅（仅 `langgraph`，不引 `langchain-deepseek` 等） | 原生 `StateGraph` / `interrupt()` / `PostgresSaver`，适合未来多子 Agent 协作与简历/技术展示标准图编排 | 需新增 `langgraph` + `langchain-core` 依赖（~30MB 镜像体积），`PostgresSaver` 需与现有 Alembic/异步 `AsyncSession` 隔离或同步配置，且需新增 `ADR-002` | **备选（若明确希望用 LangGraph，仅封装在 `app/agents/copilot_graph.py` 内部）** |

**落地建议**：
- **无论选 A 还是 B，都不应再引入 `langchain` 模型封装**（会破坏刚完成的第三方 BYOK、`BaseAgent` 成本统计与测试桩）。
- 仅就本系统 Phase 5A/5B 而言，**方案 A（零框架自研薄循环）性价比最高**；若团队或项目有明确诉求要把“LangGraph 有状态编排 + HITL”跑进生产，应采用 **方案 B（`LLMClient` + `langgraph` 最小图编排，封装在 `agents/` 内部不泄露契约）**。

---

## 6. 分阶段演进路线与落地护栏

### 演进里程碑

- **Phase 5A（可配置双模块交互 MVP）**：
  - `LLMClient` 补齐 `tools` / `tool_calls` 及弱模型自动降级兜底；
  - 迁移 `034`（`copilot_configs`、`copilot_sessions`、`copilot_messages`）+ `CopilotAgent` + 数据清洗 & RAG 评测 10 个只读工具 + SSE 接口；
  - 前端 `CopilotDrawer` 挂载数据清洗页与 RAG 评测详情/对比页，支持按对象独立历史、可点证据跳转与设置页模块配置。
- **Phase 5B（HITL 确认动作卡片闭环）**：
  - 上线确认动作卡片与 `actions/{id}/confirm` 接口：评测页支持「发起 Badcase 专项重跑 / 补充拒答考题草稿 / 记知识缺口」，清洗页支持「批量标记复核 / 提炼 QA 考题草稿」。
- **Phase 5C（对话内 Playground 自动调参求证）**：
  - 接入受预算保护的 `run_playground_probe` 工具，针对代表性 Badcase 自动试跑 2–3 组参数（`top_k` / 检索模式 / Prompt），以实测对比结论支持优化建议。

### 四条关键避坑护栏

1. **按模块严格隔离工具集**：清洗页仅暴露清洗工具，评测页仅暴露评测工具，避免模型在 10+ 工具间误选并降低 Token 成本。
2. **统计靠 SQL、归因靠 LLM**：总量、占比、均值、分组分布由后端工具确定性计算，LLM 只接收精确摘要与分层抽样明细，杜绝模型“心算编数”。
3. **黑盒边界下沉到工具返回**：黑盒 Run 的工具直接返回 `epistemic_boundary: "blackbox_only"` 与禁止推断清单，防止多轮追问下越界归因到检索层。
4. **第三方模型工具调用兼容兜底**：通过 `BaseAgent` + 自定义 `LLMClient` 应对不同第三方模型对 `tools` 支持度差异，确保任意已接入模型稳定可用。
