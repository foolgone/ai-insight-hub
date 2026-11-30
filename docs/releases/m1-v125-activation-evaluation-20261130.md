# M1 RAG Judge v1.2.5 激活评估报告

> **评估日期**：2026-11-30  
> **评估对象**：`backend/app/prompts/rag_judge/v1.2.5`（`rubric_version=v1.2.0`、`schema_version=rag_judge_schema_v3`）  
> **当前状态**：`frozen` / `active=false` / `runtime_active=false`（运行时默认仍为 `v1.0.0`）  
> **评估结论**：**NO-GO（维持 `frozen / inactive`，不切换为默认版本）**

---

## 1. 结论摘要

基于现有全部静态校验与诊断运行证据，**不建议在当前阶段将 M1 Judge `v1.2.5` 激活为默认版本**，原因如下：

1. **默认模型（`qwen-max`）结构化输出失效率不可接受**：在 10 条失败模式诊断中 Faithfulness（F）失效率达 **30%（3/10 invalid）**，在 Q23×3 单案例诊断中为 **0/3 valid**（`failed_no_valid_runs`）；失败分散在 `initial_schema_invalid`（`factual_claim + absence` 组合越界）与 `patch_null`（`evidence_refs: null` 违反列表类型），不是单一确定性缺陷。
2. **正式门禁尚未执行**：`v1.2.5` 仅完成了诊断性抽测（diagnostic only），**未执行正式 10 条门禁（含 Human Gold repeats）与 40 条 Human Gold 回归**，不满足 `MANIFEST.json` 中定义的激活前置条件。
3. **目标区间未定稿**：`Q17` / `Q21` 存在持续的 target miss（`qwen-max` 与 `qwen3.8-flash` 均未命中），对应目标修订草案 `target v1.0.3`（`docs/repair/62-m1d6-target-v1.0.3-draft.md`）尚未批准。
4. **模型相关性已证实，具备明确的后续激活路径**：在 `qwen3.8-flash`（no thinking）5 案例对比中，`v1.2.5` 取得 **5/5 valid、0 invalid、0 截断**，`Q23/Q35/Q36` 全部命中 target。因此问题主要在于模型对 v3 严苛 Schema 的遵循能力，而非 Prompt 逻辑失效。

---

## 2. 证据汇总

| 维度 | 证据来源 | 结果 | 状态 |
|---|---|---|---|
| **资产冻结与静态校验** | `docs/repair/phase3e/m1d7-prompt-v1.2.5-validation.json` | 28/28 检查通过；C/R Prompt SHA 与 v1.2.4 一致 | PASS |
| **数据泄漏审计** | `docs/repair/phase3e/m1d7-prompt-leakage-audit.json` | `findings=0`，`non_whitelisted=0`（min_chars=12） | PASS |
| **C 单案例诊断（`qwen-max`）** | `docs/repair/56-m1d6-v1.2.5-c-single-case-results.md` | `failed_no_valid_runs`；Q23 F 0/3 valid；Q21/Q11 F invalid；成本 CNY 0.184 | FAIL |
| **10 条失败模式诊断（`qwen-max`）** | `docs/repair/58-m1d6-v1.2.5-failure-mode-diagnostic-results.md` | 7/10 valid，**3/10 F invalid**（`Q23`/`Q35` initial schema，`Q36` patch null）；F target hit 4/6；C/R 稳定；成本 CNY 0.375 | FAIL |
| **5 条模型对比（`qwen3.8-flash`）** | `docs/repair/60-m1d6-v1.2.5-model-comparison-flash-results.md` | **5/5 valid、0 invalid**；`Q23=0.4` / `Q35=1.0` / `Q36=1.0` target hit；`Q17=0.5` / `Q21=0.75` target miss；上界成本 CNY 0.158 | DIAGNOSTIC PASS |
| **正式 10 条 / 40 条 HG 验收** | 无 | 尚未批准执行 | NOT RUN |

### 关键指纹（不可变资产）

- `MANIFEST.json` SHA256：`2e4ef8bf93f4a6f39a96eeee49e75b4939ca8e3242e12f3028c9b3d8733930c1`
- `faithfulness.txt` SHA256：`9c80d4d5cd60ea7c95ad02c71f97ab566cc2fd82e2a2230124ee4b21247b9d8e`
- `answer_correctness.txt` SHA256：`ca489fcf39691e9a71aec004a01938fb6c70b7b17da3c55fb0ada066e1d24968`
- `answer_relevancy.txt` SHA256：`f3efe431683ed26ba0a7338e6e2b5841d65d42dadde5cac30b8340e2ca95dfdc`
- `rag_judge_patch_v125.py` schema SHA256：`bfc71529c4ef057dec7256c35ad31341cc31924f5a2784469721323f74547f33`

---

## 3. 决策与后续激活路径

### 当前决策
- **保持 `v1.0.0` 作为默认 `RAG_JUDGE_PROMPT_VERSION`**；
- **保持 `v1.2.5` 为 `frozen / active=false`**（仅允许显式指定用于诊断对比）；
- 前端 `RagBetaNotice` / `JudgeNoiseNotice` 口径保持不变。

### 未来重新发起激活的 4 项准入门槛（缺一不可）
1. **模型选型定稿**：明确默认 Judge 模型（推荐以 `qwen3.8-flash` 或更高结构化输出遵循率模型为基准；若仍需兼容 `qwen-max`，须单开 `v1.2.6` 契约修复 `evidence_refs: null -> []` 与 `factual_claim + absence` 归一化，不得修改已冻结的 `v1.2.5`）。
2. **Target 审批**：评审并定稿 `Q17` / `Q21` 目标区间（`target v1.0.3`）。
3. **正式 10 条 + 40 条 Human Gold 验收**：在选定模型上完成全量 40 条 Human Gold 评测，满足：
   - 总体 `invalid` 率 `< 2%`；
   - Human Gold 组无未解释下降 `> 0.10`；
   - 成本与延迟在预算范围内。
4. **灰度与回滚开关**：通过环境变量 `RAG_JUDGE_PROMPT_VERSION` 灰度切换，保留一键回退至 `v1.0.0` 的能力。
