/**
 * RAG Judge beta / 已知限制统一口径。
 * 页面与报告演示话术共用，避免列表、详情、对比页各写一套。
 */
export const RAG_BETA_COPY = {
  title: 'Judge 评测为 beta，结果需结合人工复核',
  description:
    'v1.2.5 保持 frozen / inactive；invalid、skipped 与失败会原样展示，不隐藏、不阻塞平台。人工复核可以覆盖单条结论。',
  limitsLabel: '查看已知限制与演示口径',
  limits: [
    'Judge beta：分数不是质量验收，不承诺 target 通过率。',
    'invalid / skipped / 失败原样展示；不是 0 分，也不代表模型能力。',
    '同配置 / 同输入的两条 Run 也可能出现 ±0.2 波动；delta 不是因果结论。',
    'mock 适配器只验证产品链路，不代表真实知识库质量；演示时先说明限制。',
  ],
  noiseTitle: 'Judge 为 beta：同配置 / 同输入的两条 Run 也可能出现 ±0.2 波动',
  noiseBody:
    'delta 不代表因果变化。建议重复 3 次，或先确认 RAG 输入与配置确实不同，再判断“有没有变好”。',
  sameConfig:
    '同配置比较：两条 Run 的数据集/版本、adapter、mode、top_k 相同（或配置字段不可得）。当前 delta 主要反映 Judge 评分噪声，不能作为优化结论。',
}
