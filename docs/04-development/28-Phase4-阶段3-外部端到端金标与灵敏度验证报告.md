# 28 · Phase 4 阶段 3：外部端到端金标与灵敏度验证报告

> 模式：`live` | 模型：`deepseek-flash` | Prompt：`v1.2.5`
> 基准集：`rag_external_e2e_golden_v1.json`（20 题 × 3 个系统快照 = 60 次端到端样本）
> 总体门禁结论：**✅ ALL PASS**

## 1. 五大阶段 3 门禁汇总

| 门禁项 | 实测指标 | 门槛 | 结论 |
| --- | --- | --- | --- |
| 1. 证据匹配灵敏度 | `exact=0.0` → `substring=1.0` (Δ=+1.0), `token_f1=1.0`, 负控误报=`0.0` | 提升 ≥ +0.40 且 负控误报=0 | ✅ PASS |
| 2. 结论边界诚实性 | 黑盒假0分=`0`, 越权归因=`0`; 灰盒解锁 Faithfulness=`16` 题 | 零伪造零越权 + 灰盒解锁 | ✅ PASS |
| 3. 黑盒症状与断言 | 确定性断言=`1.0`, 症状一致率=`0.95` (7/7 覆盖=True) | 断言=1.0, 症状 ≥ 0.85, 7类全覆盖 | ✅ PASS |
| 4. 灰盒根因定责 | 根因定位一致率=`0.9` (覆盖 6 类根因) | 一致率 ≥ 0.80 且 ≥ 5 类根因 | ✅ PASS |
| 5. 纵向回归灵敏度 | Fixed=`12`, Regressed=`['EXT-019']`, Persistent=`['EXT-020']`, Correctness Δ=`+0.4575` | Fixed≥5, 检出退化+顽固, Δ≥+0.20 | ✅ PASS |

## 2. 灰盒根因分布（v1_graybox）

- `chunking_fragmentation`：2 条
- `conflict_undisclosed`：1 条
- `context_hallucination`：6 条
- `kb_gap`：2 条
- `ranking_truncation`：1 条
- `retrieval_miss`：2 条

## 3. 黑盒拒答隔离统计（v1_blackbox）

- 拒答召回率：`0.5` (2/4)
- 正常误拒率：`0.125` (2/16)
- 剥离拒答后纯正常问答均分：`0.3625`

## 4. 纵向复测探针通过率变化（v1_graybox → v2_remediated_graybox）

| 探针类型 | v1 通过率 | v2 通过率 | Δ |
| --- | --- | --- | --- |
| `compliance_redline` | 0.0 | 1.0 | 1.0 |
| `conditional_ambiguous` | 0.25 | 0.75 | 0.5 |
| `multi_hop` | 0.0 | 1.0 | 1.0 |
| `paraphrase_colloquial` | 0.3333 | 1.0 | 0.6667 |
| `single_fact` | 0.6 | 0.8 | 0.2 |
| `unanswerable_abstention` | 0.5 | 1.0 | 0.5 |
