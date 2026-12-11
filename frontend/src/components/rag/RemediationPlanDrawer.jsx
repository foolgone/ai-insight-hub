import { useMemo, useState } from 'react'
import { LuDownload, LuFileText } from 'react-icons/lu'
import { AsyncState } from '../common/AsyncState'
import { Badge } from '../Badge'
import { Button } from '../Button'
import { Drawer } from '../Drawer'
import { Tabs } from '../Tabs'
import { EpistemicBoundaryBanner } from './EpistemicBoundaryBanner'
import { getRagRemediationPlan } from '../../api/ragEvaluations'
import { useRagRemediationPlanQuery } from '../../hooks/useRagEvaluations'
import { downloadTextFile } from '../../lib/download'
import { getErrorMessage } from '../../lib/errorMessages'
import { rootCauseLabel, shortId, symptomTagLabel } from '../../lib/ragEvaluation'

/**
 * 可交付给第三方 RAG 团队的《优化整改清单》抽屉（支持 JSON 分桶浏览 + Markdown / CSV 导出）。
 */
export function RemediationPlanDrawer({ open, onClose, runId, datasetName }) {
  const [bucketTab, setBucketTab] = useState('kb_content_fixes')
  const [exportingFormat, setExportingFormat] = useState('')
  const [exportError, setExportError] = useState('')

  const query = useRagRemediationPlanQuery(runId, { enabled: open && Boolean(runId) })
  const plan = query.data || null

  const tabItems = useMemo(() => {
    const summary = plan?.summary || {}
    return [
      {
        key: 'kb_content_fixes',
        label: '知识库补漏 / 纠偏',
        count: summary.kb_content_fixes_count ?? (plan?.kb_content_fixes?.length || 0),
      },
      {
        key: 'prompt_and_abstention_fixes',
        label: '拒答与 Prompt 调整',
        count:
          summary.prompt_and_abstention_fixes_count ??
          (plan?.prompt_and_abstention_fixes?.length || 0),
      },
      {
        key: 'retrieval_and_chunking_fixes',
        label: '检索与切片排查',
        count:
          summary.retrieval_and_chunking_fixes_count ??
          (plan?.retrieval_and_chunking_fixes?.length || 0),
      },
    ]
  }, [plan])

  const activeEntries = useMemo(() => {
    if (!plan) return []
    return Array.isArray(plan[bucketTab]) ? plan[bucketTab] : []
  }, [plan, bucketTab])

  const autoRootCauseEntries = useMemo(
    () => Object.entries(plan?.summary?.auto_root_cause_distribution || {}),
    [plan]
  )

  const handleDownload = async format => {
    if (!runId) return
    setExportError('')
    setExportingFormat(format)
    try {
      const content = await getRagRemediationPlan(runId, format)
      const ext = format === 'markdown' ? 'md' : 'csv'
      const mime = format === 'markdown' ? 'text/markdown;charset=utf-8' : 'text/csv;charset=utf-8'
      downloadTextFile(`remediation-${shortId(runId)}.${ext}`, String(content || ''), mime)
    } catch (err) {
      setExportError(getErrorMessage(err))
    } finally {
      setExportingFormat('')
    }
  }

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={`优化整改清单 · ${datasetName || shortId(runId)}`}
      size="lg"
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              loading={exportingFormat === 'markdown'}
              disabled={!plan}
              icon={<LuFileText className="h-3.5 w-3.5" />}
              onClick={() => handleDownload('markdown')}
            >
              导出 Markdown (.md)
            </Button>
            <Button
              size="sm"
              variant="outline"
              loading={exportingFormat === 'csv'}
              disabled={!plan}
              icon={<LuDownload className="h-3.5 w-3.5" />}
              onClick={() => handleDownload('csv')}
            >
              导出 CSV (.csv)
            </Button>
          </div>
          <Button variant="outline" size="sm" onClick={onClose}>
            关闭
          </Button>
        </div>
      }
    >
      <AsyncState
        loading={query.isLoading}
        error={query.isError ? query.error : null}
        onRetry={() => query.refetch()}
      >
        {plan ? (
          <div className="space-y-4">
            <EpistemicBoundaryBanner boundary={plan.epistemic_boundary} />

            {exportError ? (
              <p role="alert" className="text-xs text-error-600">
                {exportError}
              </p>
            ) : null}

            <div className="grid grid-cols-4 gap-2 text-xs">
              <div className="rounded border border-gray-200 bg-gray-50 p-2.5">
                <p className="text-[11px] text-gray-500">待整改 Badcase</p>
                <p className="mt-1 text-lg font-bold text-gray-900">
                  {plan.summary?.total_badcases ?? 0}
                </p>
              </div>
              <div className="rounded border border-gray-200 bg-gray-50 p-2.5">
                <p className="text-[11px] text-gray-500">知识库补漏</p>
                <p className="mt-1 text-lg font-bold text-gray-900">
                  {plan.summary?.kb_content_fixes_count ?? 0}
                </p>
              </div>
              <div className="rounded border border-gray-200 bg-gray-50 p-2.5">
                <p className="text-[11px] text-gray-500">Prompt / 拒答</p>
                <p className="mt-1 text-lg font-bold text-gray-900">
                  {plan.summary?.prompt_and_abstention_fixes_count ?? 0}
                </p>
              </div>
              <div className="rounded border border-gray-200 bg-gray-50 p-2.5">
                <p className="text-[11px] text-gray-500">检索 / 切片</p>
                <p className="mt-1 text-lg font-bold text-gray-900">
                  {plan.summary?.retrieval_and_chunking_fixes_count ?? 0}
                </p>
              </div>
            </div>

            {autoRootCauseEntries.length > 0 ? (
              <div className="flex flex-wrap items-center gap-2 rounded border border-gray-200 bg-gray-50/70 px-3 py-2 text-xs">
                <span className="font-medium text-gray-700">灰盒自动定责分布：</span>
                {autoRootCauseEntries.map(([cause, count]) => (
                  <Badge key={cause} variant="info" size="sm">
                    {rootCauseLabel(cause)} · {count}
                  </Badge>
                ))}
              </div>
            ) : null}

            <Tabs items={tabItems} value={bucketTab} onChange={setBucketTab} />

            {activeEntries.length === 0 ? (
              <p className="rounded border border-dashed border-gray-200 p-6 text-center text-xs text-gray-500">
                该行动分类下暂无待整改条目。
              </p>
            ) : (
              <div className="space-y-3">
                {activeEntries.map(entry => (
                  <article
                    key={entry.dataset_item_id || entry.item_key}
                    className="space-y-2 rounded-md border border-gray-200 bg-white p-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-mono font-semibold text-gray-900">
                        {entry.item_key || shortId(entry.dataset_item_id)}
                      </span>
                      <div className="flex flex-wrap gap-1.5">
                        {entry.symptom_tag ? (
                          <Badge variant="warning" size="sm">
                            {entry.symptom_label || symptomTagLabel(entry.symptom_tag)}
                          </Badge>
                        ) : null}
                        {entry.root_cause ? (
                          <Badge variant="info" size="sm">
                            {rootCauseLabel(entry.root_cause)}
                          </Badge>
                        ) : null}
                      </div>
                    </div>
                    <p className="font-medium text-gray-900">{entry.query}</p>
                    <p className="rounded bg-primary-50/70 px-2.5 py-1.5 text-primary-900">
                      <strong>建议动作：</strong>
                      {entry.suggested_action}
                    </p>
                    {entry.gold_answer ? (
                      <p className="text-gray-600">
                        <strong>标准口径：</strong>
                        {entry.gold_answer}
                      </p>
                    ) : null}
                    {entry.actual_answer ? (
                      <p className="text-gray-600">
                        <strong>当前回答：</strong>
                        {entry.actual_answer}
                      </p>
                    ) : null}
                    {entry.wrong_facts?.length ? (
                      <p className="text-error-700">
                        <strong>错误 / 编造点：</strong>
                        {entry.wrong_facts.join('；')}
                      </p>
                    ) : null}
                    {entry.missing_points?.length ? (
                      <p className="text-warning-700">
                        <strong>遗漏要点：</strong>
                        {entry.missing_points.join('；')}
                      </p>
                    ) : null}
                  </article>
                ))}
              </div>
            )}
          </div>
        ) : null}
      </AsyncState>
    </Drawer>
  )
}
