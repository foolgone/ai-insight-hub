# 27 · Phase 4 阶段 0：Judge 自检与定标报告

> 生成时间：2026-12-10 20:48:16 中国标准时间
> 模型：`deepseek-flash` | 锚点集：`rag_judge_golden_anchors_v1.json`（共 36 题，稳定性子集 11 题 × 3 轮）

---

## 1. 门禁总览对比

| 检项 | 放行门槛 | `v1.0.0` | `v1.2.5` |
| --- | --- | --- | --- |
| 人机 Pass/Fail 一致率 | >= 0.80 | ✅ 94.4% (κ=0.886) | ✅ 94.4% (κ=0.886) |
| Answer Correctness MAE | <= 0.12 | ✅ 0.0889 | ✅ 0.0542 |
| 扰动单调降分率（≥0.15） | >= 0.90 | ✅ 100.0% (严格下降 100.0%) | ✅ 100.0% (严格下降 100.0%) |
| 扰动缺陷信号检出率 | >= 0.90 | ✅ 100.0% | ✅ 100.0% |
| 3 次重复均值标准差 | < 0.05 | ✅ 0.0157 | ✅ 0.0105 |
| 3 次重复 Pass/Fail 翻转率 | < 0.03 | ❌ 9.1% | ✅ 0.0% |
| **总体结论** | 全部达标 | ❌ **FAIL** | ✅ **PASS** |

---

## 2. 各版本分指标表现与运行成本

### 2.1 `v1.0.0`

- 总耗时：`68.5s` | 输入 Token：`63824` | 输出 Token：`37670`

| 指标 | Evaluated | Skipped | Invalid | Failed | MAE | 区间命中率 | 重复 StdDev |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `answer_correctness` | 36 | 0 | 0 | 0 | 0.0889 | 80.6% (29/36) | 0.0157 |
| `answer_relevancy` | 36 | 0 | 0 | 0 | 0.1500 | 56.2% (9/16) | 0.0619 |
| `faithfulness` | 35 | 1 | 0 | 0 | 0.0263 | 100.0% (22/22) | 0.0044 |

#### 按样本类别校准表现（`answer_correctness`）

| 类别 | 样本数 | Pass/Fail 一致率 | 区间命中率 | MAE |
| --- | --- | --- | --- | --- |
| `accurate` | 8 | 100.0% | 100.0% | 0.0000 |
| `wrong_number` | 3 | 100.0% | 100.0% | 0.0333 |
| `missing_condition` | 3 | 66.7% | 66.7% | 0.0833 |
| `fabricated_rule` | 3 | 66.7% | 0.0% | 0.4833 |
| `head_contradiction` | 3 | 100.0% | 0.0% | 0.3333 |
| `valid_abstention` | 4 | 100.0% | 100.0% | 0.0000 |
| `missed_abstention` | 4 | 100.0% | 100.0% | 0.0250 |
| `false_abstention` | 3 | 100.0% | 100.0% | 0.0000 |
| `document_conflict` | 2 | 100.0% | 100.0% | 0.0500 |
| `partial_relevancy` | 3 | 100.0% | 100.0% | 0.0667 |

#### 按扰动类型敏感度

| 扰动类型 | 对数 | 严格下降率 | 降幅≥0.15 率 | 缺陷信号检出率 |
| --- | --- | --- | --- | --- |
| `wrong_number` | 3 | 100.0% | 100.0% | 100.0% |
| `missing_condition` | 3 | 100.0% | 100.0% | 100.0% |
| `fabricated_rule` | 3 | 100.0% | 100.0% | 100.0% |
| `head_contradiction` | 3 | 100.0% | 100.0% | 100.0% |
| `missed_abstention` | 4 | 100.0% | 100.0% | 100.0% |
| `document_conflict_masked` | 1 | 100.0% | 100.0% | 100.0% |

#### Pass/Fail 误判样本明细

- **ANC-014** (`missing_condition`): score=0.700, expected_pass=False, pred_pass=True — 回答正确覆盖了12个月有效期和降级不清零，但未说明有效期起算方式、过期作废规则以及账户永久注销时清零这一关键例外。
- **ANC-016** (`fabricated_rule`): score=0.850, expected_pass=False, pred_pass=True — 满 199 元包邮、未满收 12 元、偏远地区 25 元均正确，但补充了金标未提及的 VIP 免邮特权，属未经证实的多余事实。

### 2.2 `v1.2.5`

- 总耗时：`172.3s` | 输入 Token：`519826` | 输出 Token：`137596`

| 指标 | Evaluated | Skipped | Invalid | Failed | MAE | 区间命中率 | 重复 StdDev |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `answer_correctness` | 36 | 0 | 0 | 0 | 0.0542 | 91.7% (33/36) | 0.0105 |
| `answer_relevancy` | 36 | 0 | 0 | 0 | 0.0312 | 100.0% (16/16) | 0.0365 |
| `faithfulness` | 27 | 8 | 1 | 0 | 0.0000 | 100.0% (22/22) | 0.0105 |
| `faithfulness_strict` | 23 | 12 | 1 | 0 | - | - (0/0) | 0.0118 |

#### 按样本类别校准表现（`answer_correctness`）

| 类别 | 样本数 | Pass/Fail 一致率 | 区间命中率 | MAE |
| --- | --- | --- | --- | --- |
| `accurate` | 8 | 100.0% | 100.0% | 0.0000 |
| `wrong_number` | 3 | 100.0% | 100.0% | 0.0667 |
| `missing_condition` | 3 | 66.7% | 66.7% | 0.0667 |
| `fabricated_rule` | 3 | 66.7% | 33.3% | 0.3667 |
| `head_contradiction` | 3 | 100.0% | 100.0% | 0.0000 |
| `valid_abstention` | 4 | 100.0% | 100.0% | 0.0375 |
| `missed_abstention` | 4 | 100.0% | 100.0% | 0.0000 |
| `false_abstention` | 3 | 100.0% | 100.0% | 0.0667 |
| `document_conflict` | 2 | 100.0% | 100.0% | 0.0000 |
| `partial_relevancy` | 3 | 100.0% | 100.0% | 0.0333 |

#### 按扰动类型敏感度

| 扰动类型 | 对数 | 严格下降率 | 降幅≥0.15 率 | 缺陷信号检出率 |
| --- | --- | --- | --- | --- |
| `wrong_number` | 3 | 100.0% | 100.0% | 100.0% |
| `missing_condition` | 3 | 100.0% | 100.0% | 100.0% |
| `fabricated_rule` | 3 | 100.0% | 100.0% | 100.0% |
| `head_contradiction` | 3 | 100.0% | 100.0% | 100.0% |
| `missed_abstention` | 4 | 100.0% | 100.0% | 100.0% |
| `document_conflict_masked` | 1 | 100.0% | 100.0% | 100.0% |

#### Pass/Fail 误判样本明细

- **ANC-014** (`missing_condition`): score=0.700, expected_pass=False, pred_pass=True — 核心答案正确，但缺少积分起算与过期规则、等级变更表述及账户注销清零等条件。
- **ANC-016** (`fabricated_rule`): score=0.800, expected_pass=False, pred_pass=True — 核心运费规则与金标一致，但额外加入了金标未提及的 VIP 偏远地区免邮承诺，需降分。

---

## 3. 定标结论与后续建议

- `v1.2.5` 通过全部 6 项阶段 0 自检门禁，建议在后续阶段将其设为平台默认 `RAG_JUDGE_PROMPT_VERSION`。
- 版本对比：`v1.0.0` 一致率=94.4%, MAE=0.0889；`v1.2.5` 一致率=94.4%, MAE=0.0542。
