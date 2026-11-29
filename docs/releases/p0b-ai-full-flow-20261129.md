# P0-B AI 全流程实测记录（owner-authorized）

> 状态：`ACCEPTED_WITH_WAIVER (functional)`
> 测试者：**AI agent（owner 指定，Playwright 浏览器操作）**；不是人类，不冒充独立验收。
> 背景：owner 决定本轮由 AI 替代人类复测；本记录只作为 owner 验收依据，不自行标 accepted。
> 执行时间：2026-11-29 18:07:50–18:09:29 Asia/Shanghai（99 秒，AI 执行时间，不是人类耗时）
> 环境：`aiinsight_demo` 空库；`RATE_LIMIT_ENABLED=true`；离线 embedding；RAG mock；flag=false。
> 证据目录：`docs/releases/evidence/p0b-ai-full-20261129/`

## 1. 环境确认

| 项 | 结果 |
|---|---|
| DB | `aiinsight_demo`，从空库开始 |
| Redis | 6/7/8 已清空 |
| Storage | `backend/.storage/demo-p0b`，已清空 |
| 限流 | 默认开启，本轮 **0 次 429** |
| Embedding | `offline=true`，`ready=true`，本地 cache 可用 |
| RAG | mock |
| 隔离 | 未写 `aiinsight_preprod`，未碰生产 |
| 时钟说明 | demo VM 显示时间为 2026-11-27 20:27（数据时间戳）；host 执行时间为 2026-11-29 18:07；不影响链路，但记录时不要混用 |

## 2. 7 项空状态 CTA

| # | 页面 | 验证 | 结果 |
|---|---|---|---|
| 1 | 数据清洗 | 「新建数据源 / 去数据源管理」可见；新建清洗任务禁用；点击「新建数据源」打开 Drawer | PASS |
| 2 | 质量评估 | 「去数据源管理」→ `/data-sources` | PASS |
| 3 | 知识库 | 「去数据源管理」→ `/data-sources` | PASS |
| 4 | 报告中心 | 「去数据源管理」→ `/data-sources` | PASS |
| 5 | QA 数据集 | 「新建数据集」打开弹窗 | PASS |
| 6 | RAG 评测 | 「新建评测」打开弹窗；「QA 数据集」链接可达 | PASS |
| 7 | 对比入口 | 「对比 Run」→ 空态“至少需要两个 completed Run” | PASS |

截图：`01`–`13`。

## 3. 主流程与耗时

| 步骤 | 结果 | AI 耗时 |
|---|---|---|
| 登录 | 进入 Dashboard | 2s |
| 7 项空状态 CTA | 全部通过 | 4s |
| 数据源创建 + 上传 | 成功，进入数据清洗 | 1s |
| 清洗完成 | **结果自动出现**，未点刷新 | 7s |
| 质量评估 | **结果自动出现**，未点刷新 | 21s |
| 知识提取 | **FAQ 自动出现**，未整页刷新 | 29s |
| 数据集创建 / 草稿 / 导入 5 条 / 发布 | 显示“已发布 · 不可变” | 1s |
| Run1 `top_k=3` | completed，5/5 已评分 | 含在总时长 |
| Run2 `top_k=5` | completed，5/5 已评分 | 含在总时长 |
| 对比 + CSV | 指标对比可见；未出现 same-config 强警告；CSV 下载成功 | 1s |
| 报告 + 下载 | Markdown 报告 completed；下载成功 | 1s |
| Beta 提示 | RAG 列表可见 | <1s |

**总耗时：99 秒**（AI 自动化执行；不是人类操作时间，不能据此证明人类 ≤30 分钟）。

## 4. 证据 ID

| 项 | 值 |
|---|---|
| 数据源 | `34fe64f1-ab87-4839-ab2c-9cbaa7c89fa7`（`P0B AI 全流程数据源 mx1oea2y`） |
| 清洗 Task | `8cff81fd-855d-449e-bb64-704e06df6629`（completed，5 条） |
| 质量 Task | `f51f19b6-15fe-4de3-9051-4214b154baec`（completed，5 条，平均 72.0） |
| 知识提取 Task | `4e1b73e7-cd88-4c88-8dfb-67ee0dc46f80`（completed，5 条 FAQ） |
| QA 数据集 | `a607d044-63eb-4083-96de-db58f1d24933` |
| 版本 | `379289fc-e1e0-4b42-84fa-6613ec779153`（v1，published，5 条） |
| Run1 | `3b2aaaae-cf78-46e3-bbac-1b0380399896`，`top_k=3`，5/5；F 0.60 / C 0.30 / R 0.62 |
| Run2 | `67b74a02-d8c6-45a7-84bd-211cc2ece1fd`，`top_k=5`，5/5；F 0.60 / C 0.30 / R 0.56 |
| 对比 CSV | `compare.csv`；base/target 为上述两条 Run；无 same-config 强警告 |
| Report | `7d2781d9-e44f-433e-8e73-8e77daefbdd1`（Markdown，2.4 KB，completed） |
| 报告下载 | `report.md` |
| 原始执行记录 | `record.json` |

## 5. 验收检查

- [x] 7 项空状态 CTA 全部通过；
- [x] 清洗完成后结果自动出现；
- [x] 质量完成后结果自动出现；
- [x] 知识提取完成后 FAQ 自动出现；
- [x] 数据集创建/导入/发布；
- [x] 发布后发起评测，版本预选；
- [x] 两个不同 `top_k` 的 Run（3 / 5）；
- [x] 对比 + CSV；
- [x] 报告 + 下载；
- [x] Beta 提示可见；
- [x] 默认限流下 0 次 429；
- [x] 未写 preprod / 未碰生产；
- [x] 测试期间 API/Vite 未退出（本轮 99 秒内）；
- [ ] 人类真实耗时 ≤30 分钟：**未验证**，本轮是 AI 执行；
- [ ] 独立非开发者验收：**未验证**，本轮是 owner 授权的 AI 执行。

## 6. 结论

**AI 全流程功能测试通过，owner 已书面豁免独立人类测试，P0-B 记为 accepted_with_waiver（功能验收）。**

首轮脚本曾因“导入 JSON”按钮选择器 ambiguous 中断；修正选择器后从空库重跑，非产品缺陷。

> 本记录不是独立人类可用性测试；人类可用性测试仍为 P1，外部客户演示/生产前必须补。


## 7. Owner waiver

**P0-B accepted_with_waiver：owner 豁免独立人类测试；本轮为 owner-authorized AI 全流程，不冒充人类验收；人类可用性测试仍为 P1。**

| 项 | 结论 |
|---|---|
| 验收性质 | 功能链路通过；不是人类可用性验收 |
| 已证明 | 7/7 CTA、三处自动刷新、完整链路、默认限流 0 次 429、无重启、环境隔离、CI 绿 |
| 未证明 | 真实人类 ≤30 分钟、独立非开发者可用性 |
| 后续 | 人类可用性测试保留 P1；外部客户演示/生产前必须补 |
| P0-C | 可以开始 |
| Merge / 生产 | 仍不批准 |
