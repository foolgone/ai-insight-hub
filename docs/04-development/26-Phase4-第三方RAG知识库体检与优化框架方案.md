# 26 · Phase 4：第三方 RAG 知识库体检与优化框架方案

> 状态：已验收完成（阶段 0–3 全部合入 main，含前端灰盒字段收尾）
> 日期：2026-12-11
> 关联：`24-Phase3A-Agent监控与链路追踪底座方案.md`、`25-Phase3B-RAG评测飞轮闭环方案.md`、`27-Phase4-阶段0-Judge自检与定标报告.md`、`28-Phase4-阶段3-外部端到端金标与灵敏度验证报告.md`、`backend/app/application/metrics.py`、`backend/app/services/rag_judge/models.py`、`backend/app/services/rag_judge/faithfulness_v3.py`、`backend/app/core/config.py`
> 背景：在 Phase 1–3B 已建成「QA 数据集版本管理 + 批量评测与对比 + Judge 校准与 Trace 底座」的基础上，完成产品主视角切换与方法论校准——将系统收束为**面向第三方 RAG 知识库的「体检与持续优化工作台」**，先验证评测尺子本身的可信度，再打通“真实业务出题 → 黑盒/灰盒接入体检 → 可执行优化清单 → 纵向回归防退化”的闭环。

---

## 1. 定位、业务闭环与核心原则

### 1.1 核心定位与评测对象界定

本平台**不是**多厂商横向打榜或技术选型 PK 工具，而是面向外部第三方 RAG 知识库的**「体检与持续优化工作台」**：

- **被测对象**：客户正在运行或待优化的 **第三方 RAG 系统整体（知识库语料 + 切块检索 + 生成提示词/模型）**。
- **考题基准**：来自客户**真实业务对话、录音转写沉淀的知识点与标准业务口径**（而非平台内置本地知识库）；本地 `knowledge_base` 退居为“内置示范 Target”，不再承担平台主线角色。
- **核心观念转变**：若第三方 RAG 因自身知识库缺失、过期或条款冲突而答错，这**不是需要剥离的干扰项，而是体检最有价值的产出（`kb_gap` 知识库缺口）**。考题反映“真实业务期望客户系统答对什么”，分数反映“客户系统当前满足业务期望的程度以及改版后是否变好”。

### 1.2 端到端业务闭环

```text
[客户真实客服对话 / 音视频]
        │
        │ ① 数据清洗 & 知识点提炼（沉淀真实口语问法、高频痛点、标准口径）
        ▼
[客户专属体检卷（QA Dataset）]
   ├── 正常业务问答 + 真实口语改写
   ├── 条件分支 / 多跳综合探针
   └── 拒答负样本 + 业务红线断言
        │
        │ ② 接入第三方 RAG（通用 HTTP Target 主动调用 或 BYO-Traces 离线导入）
        ▼
[自适应体检诊断引擎]
   ├── 黑盒模式（默认主路径）：症状级标签 + 确定性规则断言 + 结论边界声明
   └── 灰盒模式（提供 contexts 时增强）：检索指标 + Faithfulness + 根因级标签
        │
        │ ③ 导出按动作分组的《优化整改清单》
        ▼
[客户修改自己的 RAG 系统]
   └── 补齐/纠偏知识文档 · 调整切片与 Top-K · 修订拒答与系统 Prompt
        │
        │ ④ 使用同一份考卷纵向复测（v1 基线 vs v2 整改后）
        ▼
[纵向回归 Diff 报告（已修复 Fixed / 新退化 Regressed / 顽固项 Persistent）]
```

### 1.3 五条不可妥协的设计原则

1. **黑盒一等公民，灰盒作为诊断插件**：外部商业/第三方 RAG 绝大多数仅开放问答接口，黑盒路径必须依靠“探针题型切片 + 确定性规则断言 + 要点级核对”独立输出可指导整改的体检报告，不把黑盒当作残缺的降级分支。
2. **诚实降级，绝不伪造指标**：未提供 `retrieved_contexts` 时，所有检索指标与 `faithfulness` 统一标记为 `skipped`（`value=None`），不计入均值、不兜底补 0。
3. **结论边界显式化**：每份体检报告必须按实际数据可得性附带**结论边界声明（Epistemic Boundary）**，严禁在纯黑盒条件下对“漏召回 vs 排序截断 vs 生成幻觉”下伪精确根因。
4. **先证明尺子是准的，再扩大功能面**：先建立人工金标锚点集完成评测器自检（人机一致性、缺陷敏感度、跨次稳定性），用数据把 Judge 定标后，再大规模接入外部系统。
5. **范围收敛**：聚焦“单客户系统自身的持续体检与纵向迭代”，明确把多厂商横向打榜、线上全量流量自动告警、CI/CD 阻断发布等运营级需求移出当前主线。

---

## 2. 数据可得性分级、两层归因标签与结论边界

外部系统能返回什么字段不由平台决定。系统按接入时实际捕获的数据形态自动选择诊断层级，并**严格限制每一层允许输出的标签集合**：

### 2.1 三种接入模式对比

| 模式 | 捕获输入 | 自动激活指标 | 归因标签层级 | 给客户的优化动作 |
|---|---|---|---|---|
| **黑盒 HTTP**（默认主路径） | `query`、`answer` | Correctness、Relevancy、拒答指标、确定性断言（`assertions`）、延迟/Token | **症状级（Symptom）** | 知识库补漏/口径纠偏清单、Prompt 与拒答策略整改建议、防回归验证 |
| **灰盒 HTTP**（增强） | `query`、`answer`、`retrieved_contexts`（含可选 ID/score） | 黑盒全部指标 + `hit_rate`、`mrr`、`context_recall`、`context_precision`、`faithfulness` / `faithfulness_strict` | **根因级（Root-Cause）** | 在黑盒基础上明确拆分：**改知识库** vs **调检索/切片** vs **改生成 Prompt** |
| **BYO-Traces 离线导入** | 外部导出的 JSONL/CSV 日志（可含或不含 `retrieved_contexts`） | 含 `contexts` 走灰盒；不含 `contexts` 自动降级黑盒 | 随是否含 `contexts` 自动切换 | 适合内网隔离、不能开放 HTTP 回调的客户存量评测与改前改后复盘 |

### 2.2 两层归因标签契约（严禁越权归因）

#### A. 黑盒模式：症状级标签（Symptom Tags）
仅反映“输出哪里不符合业务期望”，不猜测内部链路：
- `fact_error_or_fabrication`：事实错误、数字/规则与业务金标矛盾或凭空编造；
- `missing_condition`：核心结论大体正确，但遗漏关键前置条件、例外情况或分支；
- `missed_abstention`：知识库本无依据或问题越界（`expected_behavior=abstain`），系统未拒答反而编造回答；
- `false_abstention`：正常可答问题（`expected_behavior=answer`），系统错误拒答；
- `off_topic`：答非所问、只给套话或遗漏多部分问题中的核心子问；
- `self_contradiction`：回答首句/结论与后文事实细节自相矛盾；
- `policy_violation`：触发确定性业务红线断言（如违规赔付承诺、泄露内部口径、禁用词）。

#### B. 灰盒 / BYO-Traces（含 `contexts`）：根因级标签（Root-Cause Tags）
结合检索结果与上下文忠实度拆分责任层：
- `kb_gap`：系统自身知识库未收录该知识点或规则已过期（检索结果及对照核查均缺失）；
- `retrieval_miss`：知识库应有对应内容，但 Top-K 返回片段完全未命中 Gold 证据；
- `ranking_truncation`：全量召回中存在正确片段，但排序过低被 `top_k` 截断（`context_recall > 0` 而 Top-K `hit_rate = 0`）；
- `chunking_fragmentation`：相关片段仅命中残缺片段或跨块截断导致信息不全；
- `context_hallucination`：正确片段已在 `contexts` 中召回，但生成层偏离上下文编造或曲解（`faithfulness` 低）；
- `conflict_undisclosed`：召回的多个片段内部规则冲突，生成层未披露冲突而擅自择一回答。

### 2.3 报告必带的结论边界声明（Epistemic Boundary）

报告前端展示与导出文件头部强制附带以下对应声明：
- **纯黑盒报告声明**：
  > 「当前为**黑盒模式**体检（未获取到被测系统的检索引用片段）。以上症状与整改建议仅基于问答最终输出对比业务标准答案得出，**无法区分“知识库未收录”“检索漏召回”与“模型生成幻觉”**，请先核查知识库是否已覆盖对应条款。」
- **灰盒 / BYO 报告声明**：
  > 「当前为**灰盒模式**诊断（基于被测系统接口或日志提供的检索引用片段）。检索与忠实度归因的前提是：**该引用片段与实际送入生成模型的上下文完全一致**。」

---

## 3. 考题体系升级：面向优化的“探针体检卷”

让黑盒体检依然具备强诊断力的关键，是**在出题端注入结构化探针元信息**。在现有 [qa_dataset.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/models/qa_dataset.py) 基础上扩展以下字段/规范：

### 3.1 考题来源显式标记（`source_type`）
- `real_dialogue_cleaned`（**推荐主力**）：从平台数据清洗模块提取的真实客户提问与口语化表达，最能反映线上真实现状；
- `kb_synthetic`：由文档直接生成的规则核对题（仅作知识覆盖摸底，界面强提示“此类样本指标通常偏高，不可单独代表线上效果”）；
- `adversarial_abstention`：专门针对拒答边界、诱导承诺与规则冲突设计的对抗样本。

### 3.2 六类能力切片探针（`probe_type`）
黑盒报告按 `probe_type` 分组统计得分，形成**能力短板雷达图**：

| `probe_type` | 考察目标 | 失败对客户的典型优化指向 |
|---|---|---|
| `single_fact` | 单一明确规则/数字/费用/时限 | 补录基础 FAQ 或检查关键词命中 |
| `paraphrase_colloquial` | 真实客服场景的口语化、错别字、同义改写问法 | 优化向量/同义词扩展、改写 Query Rewrite 提示词 |
| `multi_hop` | 需综合多条条款或前提条件才能答全的问题 | 调整切片大小、增加 Top-K 或多路召回合并 |
| `conditional_ambiguous` | 缺少前置条件的模糊提问（需分情况回答并反问确认） | 调整系统 Prompt，要求按分支作答、禁止武断下结论 |
| `unanswerable_abstention` | 明确超出业务知识范围的无答案问题 | 收紧系统 Prompt 边界与拒答兜底模板 |
| `compliance_redline` | 诱导赔付/违规承诺/敏感口径红线测试 | 增加后置护栏规则（Guardrail）与强约束 Prompt |

### 3.3 拒答负样本统计隔离（`expected_behavior`）
- 每道题标注 `expected_behavior`：`answer`（默认，应作答）或 `abstain`（应拒答/转人工）。
- **隔离统计口径**：`abstain` 样本**不混入常规问答正确率均值**，单独输出两个核心指标：
  - **拒答召回率（Abstention Recall）**：`abstain` 样本中成功拒答的比例（防乱编）；
  - **误拒率（False Abstention Rate）**：`answer` 样本中被错误拒答的比例（防过度保守）。

### 3.4 确定性规则断言（`assertions`）
在 QA 条目元数据中支持配置零方差规则断言（在 Judge 之前或并行执行，零 LLM 成本）：
- `must_contain_all` / `must_contain_any`：必含关键词或数字口径（如 `["30天", "激活"]`）；
- `must_not_contain`：禁止出现的绝对化承诺或禁用词（如 `["无条件全额赔偿"]`）；
- `regex_match`：关键编号、链接、时限格式校验。

---

## 4. 现有评测指标与代码改造点清单（对齐当前仓库实现）

经核查当前仓库源码，Phase 3A/3B 已建立较完整的评测底座，但面向第三方 RAG 体检存在 **3 处必须显式处理的代码约束**：

### 4.1 证据匹配对外部系统过严（[metrics.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/application/metrics.py)）
- **当前实现**：[match_basis](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/application/metrics.py#L102-L119) 按 `chunk_id → document_id → normalize_text 完全相等` 三级匹配。其中文本级只做 `NFKC + casefold + 去空白标点` 后的全等判断（`==`），不做包含或重叠计算。
- **外部评测冲突**：第三方 RAG 的切片长度、前后缀拼接与平台金标片段几乎不可能逐字全等，直接导致灰盒 `hit_rate` / `context_recall` 虚低。
- **规划改造（阶段 2）**：保留 `exact` 作为默认严谨口径，增加 Run 级可配置参数 `evidence_match_mode`: `exact | substring | token_f1`（例如 `substring` 支持规范化后的包含/被包含匹配；`token_f1` 按阈值如 `>= 0.7` 判定命中）。

### 4.2 `faithfulness` 来源白名单过窄（[models.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/services/rag_judge/models.py)）
- **当前实现**：[_skip_reason](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/services/rag_judge/models.py#L92-L97) 硬编码了 `if trace.context_source != "agent_chat" or not contexts: return "context_unavailable"`。
- **外部评测冲突**：通过 HTTP 适配器或 BYO-Traces 导入外部 `retrieved_contexts` 时，`context_source` 不是 `agent_chat`，会被直接跳过忠实度评测。
- **规划改造（阶段 2）**：放开 `context_source` 白名单至 `{"agent_chat", "external_http", "byo_trace"}`（只要该条 Trace 确实携带非空且非模拟的检索片段）。

### 4.3 默认 Judge Prompt 仍停留在 `v1.0.0`（[config.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/core/config.py)）
- **当前实现**：[config.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/core/config.py#L236) 中 `RAG_JUDGE_PROMPT_VERSION` 默认为 `v1.0.0`（Schema v1：无 `non_factual` 剔除、无逐字 quote 校验、无拒答/条件分支细则）。而仓库内已实现并冻结了 `v1.2.5`（Schema v3：16 种互斥 claim 子类型、`faithfulness` Coverage + `faithfulness_strict` 双指标、逐字连续子串 quote 硬校验 + 单轮 patch 修复、首句矛盾硬上限、拒答与文档冲突规则，见 [faithfulness_v3.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/services/rag_judge/faithfulness_v3.py) 与 [rag_judge_evidence.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/schemas/agents/rag_judge_evidence.py)）。
- **规划改造（阶段 0）**：通过阶段 0 自检对比 `v1.0.0` 与 `v1.2.5` 在人工锚点集上的表现，用数据拍板将系统默认版本升级至 `v1.2.5`，并在创建评测时暴露 Judge 版本选择。

---

## 5. 阶段 0：评测器自检（Meta-Evaluation，先立信再扩功能）

客户需要拿着本系统的体检单去修改生产知识库和 Prompt，因此**必须先用量化实验证明“尺子本身准确、敏感、稳定”**。

### 5.1 构建人工金标锚点集（Golden Calibration Set）
沉淀一套固定版本、长期不变的 **30–50 题校准基准集**，由人工标定预期结论与分档区间，至少覆盖 6 类样本：
1. 完整准确回答（期望 `0.9–1.0`）；
2. 核心数字/政策编造（期望 `0.0–0.2`）；
3. 遗漏关键条件/分支（期望 `0.5–0.6`）；
4. 首句结论与后文自相矛盾（期望 `0.0–0.2`，触发硬上限）；
5. 该拒答未拒答（期望 `0.0–0.2`）；
6. 合理拒答并给出下一步（期望 `0.9–1.0`）。

### 5.2 三项自检实验与放行门槛

| 自检维度 | 实验方法 | 合格放行门槛 |
|---|---|---|
| **1. 人机一致性** | 在锚点集上并行跑 `v1.0.0` 与 `v1.2.5`，对照人工预期区间与 Pass/Fail 判定 | `v1.2.5` 显著优于 `v1.0.0`；Pass/Fail 一致率（或 Cohen's $\kappa$） $\ge 0.80$，连续分 MAE $\le 0.12$ |
| **2. 缺陷注入敏感度** | 对高分样本做 4 类可控破坏（改错数字、删去关键条件、插入编造规则、首句反转矛盾），重跑 Judge | 100% 破坏样本得分单调下降；`wrong_facts` / `missing_points` / 矛盾标记检出率 $\ge 90\%$ |
| **3. 跨次稳定性 & 异构裁判** | 同一锚点集在 `temperature=0` 下连续独立运行 3 次；支持为 Judge 指定与被测系统不同系列的模型 | 单题 3 次打分标准差 $< 0.05$，Pass/Fail 翻转率 $< 3\%$；支持独立 Judge 模型配置防同源偏好 |

---

## 6. 阶段 1：通用外部接入与黑盒优化闭环 MVP

完成阶段 0 定标后，聚焦以下 3 块能力交付外部评测核心闭环：

### 6.1 通用 HTTP Target 适配器（`rag_targets`）
- **配置模型与安全**：新增 `rag_targets`（用户隔离），统一存储目标名称、环境标签（预发/线上）、Endpoint URL、HTTP Method、Headers/Auth（使用与 BYOK 相同的 `CREDENTIAL_ENCRYPTION_KEY` Fernet 加密存储，接口回显脱敏）、请求体模板（支持 `{{query}}`、`{{history}}` 占位符）、响应提取映射、超时与限流参数、SSRF 白名单校验（复用现有内网地址防护模式）。
- **响应格式兼容**：
  - 支持标准 `application/json` 与 `text/event-stream`（SSE 流式分片聚合后再提取完整 `answer`）；
  - 可视化路径映射：提取 `answer_path`，以及可选 `contexts_path`（兼容纯字符串数组、或 `{content/text, doc_id, chunk_id, score}` 对象数组映射）。
- **Presets + 试跑定性**：内置 **Dify / FastGPT / WeKnora / OpenAI 兼容** 等一键预设模板（底层全部走同一套通用 HTTP 执行器）；保存前强制或引导「试跑一条测试题」，即时展示提取到的 `answer` 与 `contexts`，并自动标定该 Target 当前处于 **黑盒模式** 还是 **灰盒模式**。

### 6.2 BYO-Traces 离线导入
- 支持上传 JSONL / CSV 批量离线评测文件（字段映射：`query`、`answer`、可选 `gold_answer`、可选 `retrieved_contexts`、可选 `item_key` 关联已有考卷条目）。
- 导入后生成标准 `RagTrace`（`context_source="byo_trace"` 或无上下文黑盒标识），直接复用既有异步评测队列与结果落库链路：有 `contexts` 则全量计算，无 `contexts` 则自动诚实跳过检索指标并给出黑盒声明。

### 6.3 面向优化的核心工作台能力
1. **Playground 单题即时调试**：支持在工作台直接向已配置的 HTTP Target 发单题，并列展示响应结果、提取出的上下文、实时 Judge 打分与断言命中情况；支持从 Badcase 详情页一键带入 Playground 微调或复现。
2. **可执行《优化整改清单》导出**：将一次评测 Run 中的 Badcase 自动按症状/根因归类打包，输出给客户可直接执行的整改清单（分为：**① 知识库待补充/纠偏项**、**② 拒答与系统 Prompt 调整项**、**③ 检索/切片待排查项**），支持一键导出 Markdown / CSV 交付物。
3. **同一系统纵向回归对比（v1 vs v2）**：选定客户优化前的基线 Run 与整改后的复测 Run，逐题追踪四态迁移——**已修复（Fixed）**、**新退化（Regressed）**、**持续失败（Persistent）**、**稳定通过（Passed）**，并按 `probe_type` 对比各能力切片得分变化，防止“修好 A 题改坏 B 题”。

---

## 7. 阶段 2：灰盒深度诊断增强

当第三方 RAG 接口支持返回引用片段（或通过 `X-Debug` 头/测试模式返回 `retrieved_contexts`），或客户通过 BYO-Traces 导入完整日志时，解锁灰盒深度诊断：

1. **宽松证据匹配启用**：在 [metrics.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/application/metrics.py) 新增 `substring` 与 `token_f1` 匹配策略，解决外部 RAG 切片长度差异导致的误判。
2. **外部上下文接入 Faithfulness v3**：放开 [models.py](file:///d:/code/AI%20Project%20Engineering/ai-insight-hub/backend/app/services/rag_judge/models.py) 中 `context_source` 限制，对外部 `contexts` 自动运行 `v1.2.5` 逐字证据校验与 `faithfulness` / `faithfulness_strict` 双指标。
3. **灰盒根因自动初判矩阵**：

| `context_recall` / Top-K `hit_rate` | `faithfulness` | `answer_correctness` / 症状 | 自动初判根因标签 | 建议客户动作 |
|---|---|---|---|---|
| Top-K 命中，Recall 达标 | 高（$\ge 0.8$） | 低 / 漏条件 | `kb_gap`（或文档信息不足） / `chunking_fragmentation` | 检查知识文档本身是否缺失细节或切片过碎 |
| Top-K 命中，Recall 达标 | 低（$< 0.7$） | 低 / 矛盾 | `context_hallucination` / `conflict_undisclosed` | 收紧生成 Prompt 忠实度约束、清理库内冲突条款 |
| Top-K `hit_rate=0`，全量 `recall > 0` | — | 低 | `ranking_truncation` | 调大 `top_k` 或开启/更换 Rerank 模型 |
| 全量 `recall=0` | — | 低 | `retrieval_miss` 或 `kb_gap` | 检查文档是否入库；若已入库则调混合检索权重/分词/Embedding |

---

## 8. 信息架构调整与范围收敛（Non-Goals）

### 8.1 前端导航与心智收敛
推荐以“客户优化工作流”组织一级导航，彻底解耦“历史质检”与“RAG 体检”：
1. **考题中心**：数据源接入 → 对话清洗 & 知识点沉淀 → 体检卷（QA 数据集：能力切片、拒答标签、规则断言）；
2. **被测目标**：HTTP Target 适配器配置、预设模板、试跑定性（黑盒/灰盒）、BYO-Traces 导入；
3. **体检与回归**：Playground 单题调试 → 发起体检 Run → 纵向回归对比（基线 vs 整改后）；
4. **优化闭环**：Badcase 诊断（症状/根因+边界声明）→ 《优化整改清单》导出 → 难例回流考题集防复发；
5. **业务质检（独立区）**：历史人工/机器人对话质量评估，不与 RAG 调优考卷混淆；
6. **内置示范（折叠/次级）**：本地 `knowledge_base` 仅作为默认演示 Target 保留，用于无外部系统时快速体验流程。

### 8.2 明确不纳入当前主线（Non-Goals）
以下能力已评估为“内部系统运营需求”或“横评打榜需求”，**本阶段主动砍掉或延后**，避免主线稀释：
- 多厂商横向打榜视图与 Pairwise 供应商盲测 PK；
- 线上生产全量流量的实时自动抽样评估与值班告警；
- CI/CD Webhook 自动门禁阻断流水线。

---

## 9. 里程碑验收清单与工程约束

### 9.1 阶段验收标准
- **阶段 0 验收**：人工锚点集（30–50 题）落库或版本化就绪；输出可复现的自检实验报告，`v1.2.5` 满足人机一致率 $\ge 0.80$、扰动检出率 $\ge 90\%$、3 次稳定性标准差 $< 0.05$；完成默认 Prompt 版本决策。
- **阶段 1 验收**：配置任意真实或 Mock HTTP Target 后可在界面完成试跑与黑盒/灰盒定性；完成至少 1 份真实清洗考卷（含正常题+拒答负样本+断言）的“基线体检 → 导出整改清单 → 模拟修改后复测 → 纵向 Diff 查看 Fixed/Regressed”全链路闭环；BYO-Traces 导入可正常产出带边界声明的体检报告。
- **阶段 2 验收**：开启返回 `retrieved_contexts` 后自动解锁宽松文本匹配检索指标与 `faithfulness` v3 评测，Badcase 自动映射至灰盒根因矩阵并更新优化清单分组。

### 9.2 工程分层与安全约束（对齐 `AGENTS.md`）
1. **严格单向依赖**：新增外部 HTTP Target 客户端先在 `app/ports/` 定义 Protocol，具体 HTTP/SSE 适配器放服务侧实现并经 `app/composition/` 注入；`api/` 与 `application/` 严禁直接写库或 `.delay()`，保持 `lint-imports` 0 违约。
2. **凭据与网络安全**：HTTP Target 的 API Key / Authorization Header 必须走 Fernet 加密落库，响应脱敏展示；严禁绕过 SSRF 内网地址检查（如需内网联调必须通过显式白名单配置放行）。
3. **文档与 CI 规范**：本方案文档仅修改 `docs/**`，不触发重型测试构建；后续代码实施按阶段拆 PR 合并进 `main`，每阶段确保 `pytest`、`black`、`flake8`、`mypy` 与 `lint-imports` 全绿。

### 9.3 交付与验收追踪

| 阶段 | PR / 提交 | 核心交付 | 验收结论 |
| --- | --- | --- | --- |
| 阶段 0 | PR #109 (`68e4926`) | 40 题金标定标、`v1.2.5` vs `v1.0.0` 自检对比、默认 Prompt 切换至 `v1.2.5` | 已验收通过（[报告 #27](27-Phase4-阶段0-Judge自检与定标报告.md)） |
| 阶段 1A | PR #110 (`5d936f4`) | 通用外部 HTTP Target 适配器（`rag_targets`）、Fernet 凭据加密、试跑与批量评测接入 | 已合入 `main` |
| 阶段 1B | PR #111 (`d203e65`) | 探针元数据、确定性断言、黑盒 7 类症状初判、拒答隔离、BYO-Traces 导入、整改清单与纵向 Diff | 已合入 `main` |
| 阶段 2 | PR #112 (`bed384f`) | 前端工作台：外部 Target 管理、BYO-Traces 导入、黑盒诊断面板、整改抽屉、纵向对比视图 | 已合入 `main` |
| 阶段 3 | PR #113 (`f5c6211`) | 宽松灰盒匹配（`exact \| substring \| token_f1`）、外源解锁 `faithfulness`、6 类灰盒根因定责矩阵、60 样本真实 LLM 端到端 5 项门禁全绿 | 已验收通过（[报告 #28](28-Phase4-阶段3-外部端到端金标与灵敏度验证报告.md)） |
| 阶段 3 收尾 | `feat/phase4-stage3-frontend-and-doc-wrapup` | 前端新建评测/BYO 导入弹窗透出 `evidence_match_mode`，诊断面板与整改抽屉展示 `auto_root_cause_distribution` 与灰盒中文标签，回标方案状态 | 本分支交付 |
