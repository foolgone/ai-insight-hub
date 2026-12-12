import { Badge } from '../Badge'
import { Drawer } from '../Drawer'
import {
  DEFAULT_GATE_THRESHOLDS,
  DIAGNOSTIC_METRIC_GUIDE,
  RETRIEVAL_METRICS,
  formatScore,
  metricLayerMeta,
  metricMeta,
} from '../../lib/ragEvaluation'

const GENERATION_METRICS = [
  'faithfulness',
  'faithfulness_strict',
  'answer_correctness',
  'answer_relevancy',
]

function MetricGuideItem({ name }) {
  const meta = metricMeta(name)
  const layer = metricLayerMeta(meta.layer)
  const threshold = DEFAULT_GATE_THRESHOLDS[name]

  return (
    <div className="rounded-md border border-gray-200 bg-white p-3.5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-gray-900">
            {meta.zhName}
            <span className="ml-2 font-mono text-xs font-normal text-gray-500">
              {meta.enName} ({meta.short})
            </span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant={layer.variant} size="sm">
            {layer.label}
          </Badge>
          {typeof threshold === 'number' ? (
            <Badge variant="default" size="sm">
              默认阈值 ≥ {formatScore(threshold, 2)}
            </Badge>
          ) : null}
        </div>
      </div>
      <p className="mt-1.5 text-xs text-gray-700">{meta.summary}</p>
      <dl className="mt-2 space-y-1 border-t border-gray-100 pt-2 text-[11px] text-gray-500">
        <div>
          <dt className="inline font-medium text-gray-600">计算口径：</dt>
          <dd className="inline">{meta.formula}</dd>
        </div>
        <div>
          <dt className="inline font-medium text-gray-600">适用条件：</dt>
          <dd className="inline">
            {meta.requires} · {meta.range}
          </dd>
        </div>
      </dl>
    </div>
  )
}

/**
 * RAG 评测指标完整说明抽屉：解释黑盒/灰盒降级原则，按检索层、生成层与规则/校准分组列出全部指标。
 */
export function MetricGuideDrawer({ open, onClose }) {
  return (
    <Drawer open={open} onClose={onClose} title="RAG 评测指标说明" size="lg">
      <div className="space-y-6">
        <div className="rounded-md border border-primary-200 bg-primary-50/60 p-3.5 text-xs leading-relaxed text-gray-700">
          <p className="font-semibold text-gray-900">黑盒 vs 灰盒自适应降级与评分方向</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-4">
            <li>
              <strong>自适应降级不造假</strong>：当被测目标仅返回最终回答（黑盒，无{' '}
              <code className="rounded bg-white px-1 py-0.5 font-mono text-[11px]">
                retrieved_contexts
              </code>
              ）时，检索层指标与忠实度（Faithfulness）会自动跳过并标为{' '}
              <code className="rounded bg-white px-1 py-0.5 font-mono text-[11px]">skipped</code>
              ，绝不伪造 0 分；灰盒或平台知识库可测全量检索 + 生成指标。
            </li>
            <li>
              <strong>评分方向</strong>：检索与生成核心指标均为 <strong>0–1（越高越好）</strong>
              ；仅「正常误拒率」「Judge 误判率」「人工分对齐 MAE」越低越好。
            </li>
          </ul>
        </div>

        <section className="space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-gray-900">
              一、检索层指标（5 项 · 确定性匹配，0 LLM 费用）
            </h3>
            <span className="text-[11px] text-gray-500">用于定位漏召回与排序问题</span>
          </div>
          <div className="space-y-2.5">
            {RETRIEVAL_METRICS.map(name => (
              <MetricGuideItem key={name} name={name} />
            ))}
          </div>
        </section>

        <section className="space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-gray-900">
              二、生成层指标（LLM Judge 语义核查 · 4 项）
            </h3>
            <span className="text-[11px] text-gray-500">用于定位幻觉、错答与答非所问</span>
          </div>
          <div className="space-y-2.5">
            {GENERATION_METRICS.map(name => (
              <MetricGuideItem key={name} name={name} />
            ))}
          </div>
        </section>

        <section className="space-y-2.5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-gray-900">
              三、规则防线、拒答与人工校准指标
            </h3>
            <span className="text-[11px] text-gray-500">黑盒 / 灰盒通用防线与裁判可信度</span>
          </div>
          <div className="space-y-2.5">
            <MetricGuideItem name="assertion_pass" />
            {DIAGNOSTIC_METRIC_GUIDE.map(item => (
              <div key={item.key} className="rounded-md border border-gray-200 bg-white p-3.5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <p className="text-sm font-semibold text-gray-900">
                    {item.zhName}
                    <span className="ml-2 font-mono text-xs font-normal text-gray-500">
                      {item.enName}
                    </span>
                  </p>
                  <Badge variant="default" size="sm">
                    {item.direction}
                  </Badge>
                </div>
                <p className="mt-1.5 text-xs text-gray-700">{item.summary}</p>
                <p className="mt-2 border-t border-gray-100 pt-2 text-[11px] text-gray-500">
                  <span className="font-medium text-gray-600">计算口径：</span>
                  {item.formula}
                </p>
              </div>
            ))}
          </div>
        </section>
      </div>
    </Drawer>
  )
}
