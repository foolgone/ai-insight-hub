# 25 · Phase 3B：RAG 评测飞轮闭环方案

> 状态：待实施（依赖 Phase 3A；已吸收架构评审 P0/P1 修订定稿）
> 日期：2026-12-07
> 关联：`24-Phase3A-Agent监控与链路追踪底座方案.md`、`21-m2-p0-rag-evaluation-workbench.md`、`22-m3-p0-run-comparison.md`、`qa_dataset.py`、`rag_evaluation_runner.py`
> 背景：在 Phase 1（全链路参数可调 + 检索/生成双层指标）、Phase 2（验收门禁 + Case 人工复核归因 + 一键转 `knowledge_gaps`）及 Phase 3A（全链路 Trace 底座）基础上，打通「线上 Trace 回流 → 评测集扩充 → Badcase 低成本专项回归 → 多轮趋势与 Judge 校准」的完整飞轮。

---

## 1. 飞轮全景与目标

```text
   [ 线上 / 任务 Trace (/observability) ]
                  │
                  │ ① 一键回流异常样本（严格映射 query / evidence_text / TRACE-{id}）
                  ▼
      [ QA 评测集草稿版 → 发布新版本 ]
                  │
                  │ ② 调参 / 补齐知识库后仅针对 Badcase 全新执行重跑验证
                  ▼
  [ Badcase 专项回归 Run (scope=gate_failed|review_failed) ]
                  │
                  │ ③ 全量主线趋势（隔离局部子集）+ 人工复核 Judge 校准
                  ▼
     [ 多轮迭代趋势 & Judge 校准看板 ]
```

### Phase 3B 三大核心能力

1. **Trace → QA 评测集一键回流（Online-to-Offline，零迁移强幂等）**：从 `/observability` 的 RAG Trace 直接将线上真实难例/异常样本沉淀到指定 QA 数据集的草稿版本，复用既有 `uk_qa_dataset_items_version_key` 实现数据库级幂等去重。
2. **Badcase 专项回归（Targeted Regression）**：从任意已完成的评测 Run 发起「仅重跑 Badcase」子 Run，解除与 `retry_run` 在 `rag_evaluation_runner.py` 与 `list_child_runs` 上的冲突，保证调整后的参数真正生效、不静默复用旧 Trace，以极低 Token 成本验证修复效果。
3. **多轮迭代趋势与 Judge 校准看板**：默认隔离局部 Badcase 子集 Run，避免趋势线失真；基于 `rag_case_reviews` 与 `rag_evaluation_results` 明确单指标校准对齐口径，计算 Judge 误判率、MAE 与系统偏差。

---

## 2. 能力一 · Trace → QA 评测集一键回流（零迁移强幂等）

### 2.1 字段精确映射与幂等键契约（对齐 `QaDatasetItem`）

核对 [qa_dataset.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/models/qa_dataset.py)，`qa_dataset_items` 真实模型契约如下：
- 问题列名为 **`query`**（非 `question`）；
- `gold_evidence` 数组元素结构为 **`[{document_id, chunk_id, evidence_text, page_number, metadata}]`**，正文键名为 **`evidence_text`**（非 `content`，若写错会导致检索证据匹配失效）；
- 已自带 `source`（`String(50)`）、`item_metadata`（DB 列名 `metadata JSONB`）与唯一约束 **`uk_qa_dataset_items_version_key(version_id, item_key)`**（`item_key` 为 `String(80)`）。

因此回流采用**零迁移确定性写入规范**：
- `item_key = f"TRACE-{trace_id}"`（42 字符 ≤ 80 字符上限，同版本内天然满足数据库唯一约束强幂等去重；可选按 `rag_trace_id` 精细定位时对应子片段也映射为 `f"TRACE-{rag_trace_id}"`）。
- `query`: 来自人工确认或 Trace/RAG 输入问题文本。
- `gold_evidence`: 映射所选检索上下文为 `{"document_id": ..., "chunk_id": ..., "evidence_text": ..., "page_number": ..., "metadata": ...}`。
- `source = "observability_trace"`，`item_metadata = {"source_trace_id": str(trace_id), "source_rag_trace_id": str(rag_trace_id) if rag_trace_id else None}`。

### 2.2 后端接口与规则

- **路由**：`POST /api/v1/observability/traces/{trace_id}/promote-dataset-item`（写权限：`admin` / `user`，校验 Trace 与目标 `dataset` 双重归属）
- **请求体**：
  - `dataset_id`: `UUID`（目标 QA 数据集）
  - `version_id`: `UUID | None`（可选；未指定时自动查找该数据集下最新的 `draft` 版本；若无 `draft` 且 `auto_create_draft=true` 则自动基于最新 `published` 版本复制新建草稿，否则明确抛错提示）
  - `rag_trace_id`: `UUID | None`（当来源是批量 Trace 时用于定位特定 Case 的上下文）
  - `query`: `str | None`（默认从 Trace / `rag_traces.query` 提取，允许弹窗编辑）
  - `gold_answer`: `str | None`（人工修订后的标准答案，可选）
  - `gold_evidence`: `list[dict] | None`（映射 `evidence_text`）
  - `category`: `str | None`
  - `split`: `Literal["train", "valid", "test"]`（默认 `"test"`）
- **核心约束**：**严格禁止向 `published` 版本直接插入样本**（确保已发布版本快照冻结不可变）。

### 2.3 前端交互（`/observability`）

- 当选中一条含 `retrieval` 或 `rag` 节点的 Trace（或展开带 `rag_trace_id` 的 Case 子树）时，Inspector 展示 **「加入 QA 评测集」** 按钮。
- 弹窗预填问题 `query`、Trace 生成的回答（供参考修改为 `gold_answer`）与检索到的候选 Contexts（勾选自动映射为 `evidence_text` 结构），选择目标数据集/草稿版本与 `split` 后一键提交；若已存在同 `TRACE-*` 键则幂等提示已入库。

---

## 3. 能力二 · Badcase 专项回归（Targeted Regression）

### 3.1 解除与既有 `retry_run` 的两处代码冲突（P0 必修）

对照既有代码：
1. **冲突 1（[rag_evaluation_runner.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/services/rag_evaluation_runner.py) 第 110 行与第 481 行）**：当前执行引擎只要看到 `run.parent_run_id is not None`，就会无条件复用父 Run 的 `rag_traces`（`_resolve_trace`）和父指标结果（`parent_results`）。如果不改条件，直接挂 `parent_run_id` 的 `rerun-badcases` 会**静默复用旧 Trace，导致用户新调整的 `top_k` / `hybrid_alpha` / `prompt_template` 完全不生效**！
2. **冲突 2（`rag_evaluation_service.py` `retry_run` 与 [rag_evaluation.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/models/rag_evaluation.py) CHECK 约束）**：`retry_run` 只要 `list_child_runs(parent.id)` 非空就会报 409；且 ORM 约束限定 `retry_scope IN ('all', 'failed_only')`。

**修订方案（零表结构变更）**：
- 在 `rag_evaluation_runner.py` 第 110 行与第 481 行将复用条件收紧为：
  `if run.parent_run_id is not None and run.retry_scope == "failed_only":`
  从而保证：**仅故障恢复型 `retry_run`（`retry_scope="failed_only"`）复用父 Trace/结果；而专项回归（`retry_scope="all"` + `item_selection["mode"] == "badcase_rerun"`）必须按新参数全量重新执行检索与生成**。
- 在 `retry_run` 的重复检查与 `repo.list_child_runs` 中增加 `retry_scope == "failed_only"` 过滤，允许同一基准 Run 下派生**多次不同参数实验的 `rerun-badcases`**。

### 3.2 后端接口、BYOK 与入队契约

- **路由**：`POST /api/v1/rag/evaluations/{run_id}/rerun-badcases`（写权限：`admin` / `user`）
- **BYOK 守门与入队一致性（P1）**：
  - 与 `POST /api/v1/rag/evaluations` 保持一致：确定本次运行的 `effective_mode`（默认继承原 Run 的 `execution_mode`），**仅当 `effective_mode == "query"` 时触发 BYOK 凭证守门**（`retrieve` 模式无需 LLM Key）。
  - 创建 Run 与 Task 行后，严格通过 **`enqueue.commit_and_dispatch(session, task, enqueue.enqueue_rag_evaluation, dispatch_id=str(run.id), extra_targets=(run,))`** 提交后再入队，杜绝 Worker 抢跑竞态。
- **请求体（`RagBadcaseRerunRequest`）**：
  - `scope`: `Literal["gate_failed", "review_failed", "both"]`（默认 `"both"`：包含未达门禁或人工确认 `fail` 且未被人工改为 `pass` 的样本）
  - `item_ids`: `list[UUID] | None`（可选显式指定子集；为空时由服务端按 `scope` 计算）
  - 可选覆盖参数：`top_k`、`retrieval_mode`、`hybrid_alpha`、`score_threshold`、`synthesis_mode`、`temperature`、`prompt_template`、`system_prompt`、`thresholds`（未传字段沿用原 Run 快照）。
- **落库规范**：
  - 新建 `RagEvaluationRun`：`parent_run_id = 原 run.id`，`retry_scope = "all"`，`attempt = 1`，`item_selection = {"mode": "badcase_rerun", "scope": scope, "item_ids": [...]}`。
  - 若命中的 Badcase 为空，抛出领域异常 `RagEvaluationInvalidError("原 Run 当前没有符合条件的 Badcase")`。

### 3.3 前端交互（`Detail.jsx`）

- 在 [Detail.jsx](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/frontend/src/pages/RagEvaluations/Detail.jsx) 「验收门禁与 Badcase 归因」卡片增加 **「Badcase 专项回归」** 按钮。
- 点击弹窗实时显示命中的 Badcase 条数（支持切换 `both` / `gate_failed` / `review_failed`），允许调整 `top_k`、`hybrid_alpha`、`score_threshold`、`prompt_template` 等关键参数后提交；创建后支持直达新 Run 详情，或在 [Compare.jsx](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/frontend/src/pages/RagEvaluations/Compare.jsx) 对比修复率。

---

## 4. 能力三 · 多轮迭代趋势与 Judge 校准看板

### 4.1 多轮迭代趋势接口与防失真设计（P1）

- **接口**：`GET /api/v1/rag/evaluations/trends`
  - 权限隔离：非 `admin` 仅聚合 `user_id == current_user.id` 的 Run；`admin` 可查看全局或按条件过滤。
  - 参数：`dataset_id`（必填）、`dataset_version_id`（可选）、`adapter`（可选）、**`include_subset_runs: bool = False`**（**默认仅聚合全量 Run，过滤掉 `badcase_rerun` 局部子集 Run，防止最难子集的低分混入全量曲线制造“假性暴跌”**）、`limit`（默认 `20`，最多 `50`）。
  - 返回按 `created_at` 升序排列的序列：
    - `run_id`、`created_at`、`execution_mode`、`adapter`、`selection_mode`（`"all"` \| `"badcase_rerun"`）、`total_items`
    - 关键指标均值：`hit_rate`、`mrr`、`context_recall`、`faithfulness`、`answer_correctness`、`answer_relevancy`
    - 门禁通过率：`gate_pass_rate`（历史无门禁配置的 Run 返回 `null`）
    - 参数快照摘要：`top_k`、`retrieval_mode`、`synthesis_mode`、`prompt_template`
- **前端视图**：在 RAG 评测列表页增加「数据集迭代趋势」折线图区，默认展示全量 Run 主线，并提供可选开关对照局部子集验证结果。

### 4.2 Judge 校准看板接口与单指标对齐口径（P1）

依托 Phase 2 落库的 `rag_case_reviews`（`verdict`、`root_cause`、`human_score`）与 `rag_evaluation_results`：

- **接口**：`GET /api/v1/rag/evaluations/calibration`
  - 权限隔离：非 `admin` 仅聚合本人名下 Run 的复核与结果记录。
  - 参数：`dataset_id`（可选，空则返回用户全局汇总）、`metric_name`（可选：`answer_correctness` / `faithfulness` / `answer_relevancy`）、`days`（默认 `30`）。
  - **单指标对齐规则（`score_alignment`）**：
    - 当指定 `metric_name` 时，将 `human_score` 与该指标的已评分结果配对计算。
    - 默认未指定 `metric_name` 时：**优先对齐同一 Case 的 `answer_correctness` 分数；若该 Case 无 `answer_correctness`（如仅跑局部指标），则回退取主 Judge 指标（`faithfulness`、`answer_correctness`、`answer_relevancy`）均值，严格排除派生指标（如 `faithfulness_strict`）**。
  - 返回指标：
    - `total_reviews`：累计人工复核条数
    - `verdict_counts`：`pass` / `fail` / `pending` 分布
    - `root_cause_counts`：6 类根因分布（`kb_gap`、`retrieval_miss`、`ranking_low`、`hallucination`、`judge_error`、`other`）
    - `judge_error_rate`：`judge_error` 占已确认复核样本的比例（监控 Judge 可靠度）
    - `score_alignment`：`paired_count`（配对样本数）、`aligned_metric`、`mae`（平均绝对误差）、`mean_bias`（`mean(Judge - Human)`，正值代表裁判偏宽、负值代表偏严；样本为 0 时返回 `null`）
- **前端视图**：在趋势区旁展示「Judge 校准与 Badcase 根因分布」卡片，直观暴露知识库 vs 检索 vs 模型幻觉的瓶颈占比与裁判偏差。

---

## 5. 分层边界与零迁移收口约束

1. **SQL 全部归仓**：`trends` 与 `calibration` 聚合查询统一封装在 `app/repositories/rag_evaluation.py`（或只读统计仓储），`rag_evaluation_service.py` 不得写裸 SQL；遵循 `AGENTS.md` 5 条 `import-linter` 契约。
2. **零额外数据库迁移**：借助 `QaDatasetItem.item_key = f"TRACE-{trace_id}"` + `uk_qa_dataset_items_version_key` 实现回流幂等，借助 `item_selection["mode"] = "badcase_rerun"` + `retry_scope = "all"` 区分专项回归与故障重试，**Phase 3B 无需新增任何数据库迁移**。
3. **空态语义诚实**：无门禁配置、无配对 `human_score` 或复核样本不足时，对应数值返回 `null` 并在 UI 明确展示「暂无样本」，绝不伪装为 `0`。

---

## 6. 测试验收与后续 Phase 4 演进预留

### 验收标准

1. **后端测试**：
   - `rag_evaluation_runner` 单元测试 + 集成测试验证：`rerun-badcases`（`retry_scope="all"`）调整 `top_k` / `prompt_template` 后确实重新执行检索生成而非复用父 Trace；原 `retry_run`（`failed_only`）仍复用父 Trace 且不受多轮 `rerun-badcases` 阻塞；`retrieve` 模式不触发 BYOK；统一经 `commit_and_dispatch` 入队。
   - Trace 回流 QA 集成测试验证：`query` / `evidence_text` 映射正确、同 `TRACE-{id}` 重复提交幂等、禁止向 `published` 版本插入、越权拦截。
   - `trends` 与 `calibration` 集成测试验证：默认过滤 `badcase_rerun`、`score_alignment` 优先对齐 `answer_correctness` 并排除派生指标、多租户隔离。
   - 全套 `black` / `flake8` / `mypy app` / `lint-imports` 与覆盖率 ≥ 80%。
2. **前端测试**：`eslint` 0 警告 + Vitest（回流弹窗、Badcase 专项回归弹窗、趋势隔离切换、校准空态/指标卡）全部通过且全局覆盖率 ≥ 80% + `vite build` 成功。

### 后续 Phase 4 演进预留（按需触发）

- **Grid Sweep 实验矩阵**：一次勾选多组 `top_k × hybrid_alpha × prompt_template` 批量生成 Run 并横向排榜。
- **检索层 Reranker 接入**：引入重排模型并暴露 `rerank_enabled` / `rerank_top_n` 调参项。
- **Webhook 门禁与异常告警**：RAG 门禁跌破阈值或 Agent 失败率/P95 延迟超标时主动通知。
