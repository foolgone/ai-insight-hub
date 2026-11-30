# P0-C Beta / known issues 演示话术

> 状态：`accepted`（2026-11-30，owner 签收；lint / vitest 9 passed / vite build 通过）
> 范围：前端文案 + 演示话术；**不新增后端、不新增 migration**。
> 目标：RAG 列表、Run 详情、对比页、报告提示口径一致；演示不夸大、不承诺 target 通过率。

## 1. 30 秒开场

> “这块是 RAG 评测。Judge 评分目前是 **beta（v1.2.5 frozen / inactive）**，分数用于发现问题、辅助人工复核，不是质量验收结论。invalid、skipped 和失败会原样展示，不会隐藏；同配置或同输入的两条 Run 也可能有 ±0.2 波动，所以 delta 不是因果结论。我们今天主要验证链路和可解释性，不承诺 target 通过率。”

## 2. 可以这样说 / 不要这样说

| 可以这样说 | 不要这样说 |
|---|---|
| Judge 是 beta，结果需要人工复核 | Judge 已经验收了回答质量 |
| 这次链路跑通，说明数据集→评测→对比→报告可用 | 这次分数证明模型效果变好了 |
| invalid / skipped 是已知限制，页面原样展示 | invalid 就是 0 分 / 模型能力不行 |
| 同配置也可能 ±0.2 波动，建议重复 3 次 | 这 0.06 的提升就是优化效果 |
| mock 适配器验证的是链路，不是真实知识库质量 | mock 跑通等于真实知识库质量已验收 |
| 对比页只做描述性 delta，不做显著性检验 | 这个 delta 有统计显著性 |

## 3. invalid / skipped / 噪声口径

| 现象 | 解释 | 演示动作 |
|---|---|---|
| `invalid` | Judge 输出不符合约定/证据不足，结果不可用；不是 0 分 | 打开 Run 详情 → Known issues，说明原样展示 |
| `skipped` | 没有足够可判定 claims，或输入不满足条件 | 说明跳过原因，不补 0 分 |
| `failed` | 执行失败，保留错误原因 | 说明失败可见、不阻塞其他 Case |
| 同配置 ±0.2 | Judge 评分噪声；delta 不是因果 | 对比页会显示 β 噪声提示；建议重复 3 次 |
| 不同 top_k | 只说明检索配置不同；delta 仍需人工判断 | 不把它写成“top_k 越大越好” |

## 4. 页面与报告一致性

- `RagBetaNotice` 统一出现在 RAG 列表、Run 详情、对比页；
- 展开「查看已知限制与演示口径」可看到 beta、invalid/skipped、±0.2、mock 口径；
- Run 详情有 `Known issues` 计数与原因；
- 对比页有 `Judge β 噪声提示`，同配置时升级为强警告；
- Run 对比报告包含「说明与噪声提示」章节，明确 delta 不代表因果、建议重复 3 次；
- 报告和页面都不承诺 target 通过率。

## 5. 推荐演示顺序

1. RAG 列表：先读 Beta 提示，说明 Judge 是 beta、结果需人工复核。
2. 打开一个 Run 详情：指出 F/C/R 指标、invalid/skipped 计数和 Known issues。
3. 打开对比页：指出 Base/Target、不同 top_k、β 噪声提示。
4. 导出 CSV / 生成对比报告：指出报告里的「说明与噪声提示」与页面一致。
5. 收尾：再次强调“链路可用，不等于质量已验收；target 通过率不承诺；人类可用性测试仍是 P1”。

## 6. 已知问题入口

- 页面：`RagBetaNotice` →「查看已知限制与演示口径」；
- Run 详情：`Known issues` 区块；
- 对比页：`Judge β 噪声提示`；
- 报告：`说明与噪声提示` 章节；
- 文档：本文件 + `docs/releases/p0b-e2e-demo-runbook.md` 第 6 节。

## 7. 边界

- 不新增后端接口/字段/migration；
- 不把 Judge beta 写成“质量已验收”；
- 不承诺 target 通过率；
- 不把 mock 结果写成真实知识库效果；
- 外部客户演示/生产前仍需补人类可用性测试（P1）。
