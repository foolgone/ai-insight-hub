import { useState } from 'react'
import { LuChevronDown, LuChevronRight, LuDownload, LuFileText } from 'react-icons/lu'
import { exportCleanedData } from '../../api/datasources'
import { Button } from '../Button'
import { downloadBlobFile } from '../../lib/download'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

const DEFAULT_FORMATS = [
  { value: 'md', label: 'Markdown (.md)' },
  { value: 'csv', label: 'CSV (.csv)' },
  { value: 'xlsx', label: 'Excel (.xlsx)' },
  { value: 'jsonl', label: 'JSONL (.jsonl)' },
]

const ZONE_LABELS = {
  green: '绿区（高质量）',
  gray: '灰区（待复核）',
  red: '红区（异常/低分）',
}

const REVIEW_LABELS = {
  pending: '待审核',
  approved: '已通过',
  discarded: '已丢弃',
}

function buildFilterChips(filters = {}, includeOriginal = false) {
  const chips = []
  if (filters.triage_zone) {
    chips.push(`三区：${ZONE_LABELS[filters.triage_zone] || filters.triage_zone}`)
  }
  if (filters.review_status) {
    chips.push(`状态：${REVIEW_LABELS[filters.review_status] || filters.review_status}`)
  }
  if (filters.quality_score_min != null && filters.quality_score_max != null) {
    chips.push(`分数：${filters.quality_score_min}–${filters.quality_score_max}`)
  } else if (filters.quality_score_min != null) {
    chips.push(`分数 ≥ ${filters.quality_score_min}`)
  } else if (filters.quality_score_max != null) {
    chips.push(`分数 ≤ ${filters.quality_score_max}`)
  }
  if (filters.has_issues === true) chips.push('仅含问题')
  if (filters.has_issues === false) chips.push('仅无问题')
  if (filters.issue) chips.push(`标签：${filters.issue}`)
  if (filters.search) chips.push(`关键词：${filters.search}`)
  if (includeOriginal) chips.push('含原文对照')
  return chips
}

/**
 * 数据清洗助手多格式导出卡片：支持一键切换 md / csv / xlsx / jsonl 下载与 Markdown 预览。
 */
export function CopilotExportCard({ artifact }) {
  const formats =
    Array.isArray(artifact?.available_formats) && artifact.available_formats.length > 0
      ? artifact.available_formats
      : DEFAULT_FORMATS
  const initialFmt = formats.some(f => f.value === artifact?.format) ? artifact.format : 'md'
  const [selectedFormat, setSelectedFormat] = useState(initialFmt)
  const [downloading, setDownloading] = useState(false)
  const [previewOpen, setPreviewOpen] = useState(false)

  if (!artifact?.datasource_id) return null

  const activeFormatObj = formats.find(f => f.value === selectedFormat) || formats[0]
  const filterChips = buildFilterChips(artifact.filters, artifact.include_original)
  const countBadge = artifact.truncated
    ? `导出 ${artifact.export_count}/${artifact.matched_count} 条`
    : `共 ${artifact.export_count ?? artifact.matched_count ?? 0} 条`

  const handleDownload = async () => {
    setDownloading(true)
    try {
      const filters = artifact.filters || {}
      const params = {
        format: selectedFormat,
        ...(filters.triage_zone ? { triage_zone: filters.triage_zone } : {}),
        ...(filters.review_status ? { review_status: filters.review_status } : {}),
        ...(filters.quality_score_min != null
          ? { quality_score_min: filters.quality_score_min }
          : {}),
        ...(filters.quality_score_max != null
          ? { quality_score_max: filters.quality_score_max }
          : {}),
        ...(typeof filters.has_issues === 'boolean' ? { has_issues: filters.has_issues } : {}),
        ...(filters.issue ? { issue: filters.issue } : {}),
        ...(filters.search ? { search: filters.search } : {}),
        ...(artifact.include_original ? { include_original: true } : {}),
        ...(artifact.limit ? { limit: artifact.limit } : {}),
      }
      const { blob, filename } = await exportCleanedData(artifact.datasource_id, params)
      downloadBlobFile(filename, blob)
      notify.success(`已开始下载 ${filename}`)
    } catch (err) {
      notify.error(getErrorMessage(err))
    } finally {
      setDownloading(false)
    }
  }

  return (
    <div className="mt-3 rounded-lg border border-primary-200/80 bg-primary-50/30 p-3 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 font-semibold text-gray-900">
          <LuFileText className="h-3.5 w-3.5 text-primary-600" aria-hidden="true" />
          清洗数据导出 · {artifact.datasource_name || '当前数据源'}
        </span>
        <span className="rounded bg-primary-100 px-1.5 py-0.5 font-medium text-primary-700">
          {countBadge}
        </span>
      </div>

      {filterChips.length > 0 ? (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {filterChips.map(chip => (
            <span
              key={chip}
              className="rounded border border-gray-200 bg-white px-1.5 py-0.5 text-[11px] text-gray-600"
            >
              {chip}
            </span>
          ))}
        </div>
      ) : (
        <p className="mt-1.5 text-[11px] text-gray-500">范围：当前数据源全部清洗记录</p>
      )}

      <div className="mt-2.5 flex flex-wrap gap-1.5" role="group" aria-label="选择导出格式">
        {formats.map(fmt => {
          const active = fmt.value === selectedFormat
          return (
            <button
              key={fmt.value}
              type="button"
              aria-pressed={active}
              onClick={() => setSelectedFormat(fmt.value)}
              className={`rounded border px-2 py-1 text-[11px] font-medium transition-colors ${
                active
                  ? 'border-primary-600 bg-primary-600 text-white'
                  : 'border-gray-200 bg-white text-gray-700 hover:border-primary-300 hover:text-primary-700'
              }`}
            >
              {fmt.label}
            </button>
          )
        })}
      </div>

      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-primary-100 pt-2">
        {artifact.preview_md ? (
          <button
            type="button"
            onClick={() => setPreviewOpen(v => !v)}
            className="inline-flex items-center gap-1 text-[11px] font-medium text-gray-600 hover:text-gray-900"
          >
            {previewOpen ? (
              <LuChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <LuChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            {previewOpen ? '收起 Markdown 预览' : '查看 Markdown 预览'}
          </button>
        ) : (
          <span />
        )}
        <Button size="sm" onClick={handleDownload} loading={downloading} disabled={downloading}>
          <LuDownload className="h-3.5 w-3.5" aria-hidden="true" />
          下载 {activeFormatObj.label}
        </Button>
      </div>

      {previewOpen && artifact.preview_md ? (
        <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap rounded border border-gray-200 bg-white p-2.5 font-mono text-[11px] leading-relaxed text-gray-700">
          {artifact.preview_md}
        </pre>
      ) : null}
    </div>
  )
}
