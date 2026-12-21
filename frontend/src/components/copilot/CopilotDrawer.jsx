import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  LuCheck,
  LuChevronDown,
  LuChevronRight,
  LuExternalLink,
  LuLoader,
  LuSend,
  LuSettings,
  LuSparkles,
  LuSquare,
  LuTrash2,
} from 'react-icons/lu'
import { streamCopilotMessage } from '../../api/copilot'
import { Button } from '../Button'
import { Drawer } from '../Drawer'
import { Popconfirm } from '../Popconfirm'
import { Select } from '../Select'
import { Switch } from '../Switch'
import { Markdown } from '../common/Markdown'
import { CopilotActionCard } from './CopilotActionCard'
import { CopilotExportCard } from './CopilotExportCard'
import { CopilotProbeCard } from './CopilotProbeCard'
import { copilotKeys, useClearCopilotSession, useCopilotSessionQuery } from '../../hooks/useCopilot'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'
import { useQueryClient } from '@tanstack/react-query'

function ToolTraceStrip({ traces = [], activeTools = [] }) {
  const [expanded, setExpanded] = useState(false)
  const items = [...traces, ...activeTools.map(t => ({ ...t, status: 'running' }))]
  if (items.length === 0) return null

  return (
    <div className="mb-2 rounded border border-gray-200/80 bg-gray-50/90 px-2.5 py-1.5 text-xs">
      <button
        type="button"
        onClick={() => setExpanded(v => !v)}
        className="flex w-full items-center justify-between gap-2 text-left font-medium text-gray-600 hover:text-gray-900"
      >
        <span className="flex items-center gap-1.5">
          {activeTools.length > 0 ? (
            <LuLoader className="h-3.5 w-3.5 animate-spin text-primary-600" aria-hidden="true" />
          ) : (
            <LuCheck className="h-3.5 w-3.5 text-success-600" aria-hidden="true" />
          )}
          {activeTools.length > 0
            ? `正在调用：${activeTools[activeTools.length - 1].label}`
            : `已执行 ${traces.length} 步数据查询`}
        </span>
        {expanded ? (
          <LuChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
        ) : (
          <LuChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        )}
      </button>
      {expanded ? (
        <ul className="mt-1.5 space-y-1 border-t border-gray-200/70 pt-1.5 text-[11px] text-gray-600">
          {items.map((item, idx) => (
            <li key={`${item.name}-${idx}`} className="flex items-start justify-between gap-2">
              <span className="min-w-0">
                <span className="font-medium text-gray-800">{item.label || item.name}</span>
                {item.summary ? (
                  <span className="ml-1.5 text-gray-500">· {item.summary}</span>
                ) : null}
              </span>
              {typeof item.duration_ms === 'number' ? (
                <span className="shrink-0 font-mono text-[10px] text-gray-400">
                  {item.duration_ms}ms
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

function CitationChips({ citations = [], onCitationClick }) {
  const [expanded, setExpanded] = useState(false)
  if (!citations || citations.length === 0) return null
  return (
    <div className="mt-2.5 rounded border border-gray-200/80 bg-gray-50/70 px-2.5 py-1.5 text-xs">
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setExpanded(v => !v)}
        className="flex w-full items-center justify-between gap-2 text-left font-medium text-gray-600 hover:text-gray-900"
      >
        <span className="flex items-center gap-1.5">
          <LuExternalLink className="h-3.5 w-3.5 text-primary-600" aria-hidden="true" />
          相关样本证据（共 {citations.length} 条）
        </span>
        <span className="flex items-center gap-1 text-[11px] text-gray-500">
          <span>{expanded ? '收起' : '展开'}</span>
          {expanded ? (
            <LuChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <LuChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
          )}
        </span>
      </button>
      {expanded ? (
        <div className="mt-2 flex max-h-48 flex-wrap gap-1.5 overflow-y-auto border-t border-gray-200/70 pt-2">
          {citations.map((cit, idx) => (
            <button
              key={`${cit.kind}-${cit.id}-${idx}`}
              type="button"
              onClick={() => onCitationClick?.(cit)}
              className="inline-flex items-center gap-1 rounded border border-primary-200 bg-primary-50/70 px-2 py-0.5 text-[11px] font-medium text-primary-700 transition-colors hover:bg-primary-100"
            >
              <span>{cit.label}</span>
              <LuExternalLink className="h-3 w-3" aria-hidden="true" />
            </button>
          ))}
        </div>
      ) : null}
    </div>
  )
}

/**
 * 平台通用可配置交互式 Copilot 抽屉（Phase 5A）。
 * 按 (scopeType, scopeId) 独立持久化历史对话。
 */
export function CopilotDrawer({
  open,
  onClose,
  scopeType,
  scopeId,
  compareRunId = null,
  title = 'AI 助手',
  onCitationClick,
}) {
  const queryClient = useQueryClient()
  const sessionQuery = useCopilotSessionQuery(scopeType, scopeId, {
    compareRunId,
    enabled: open,
  })
  const clearMutation = useClearCopilotSession(scopeType, scopeId)

  const [input, setInput] = useState('')
  const [streaming, setStreaming] = useState(false)
  const [pendingUserMsg, setPendingUserMsg] = useState('')
  const [streamContent, setStreamContent] = useState('')
  const [streamTraces, setStreamTraces] = useState([])
  const [activeTools, setActiveTools] = useState([])
  const [streamCitations, setStreamCitations] = useState([])
  const [streamActionCards, setStreamActionCards] = useState([])
  const [streamError, setStreamError] = useState('')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [modeOverride, setModeOverride] = useState(null)
  const [allowProbeOverride, setAllowProbeOverride] = useState(null)
  const [sampleLimitOverride, setSampleLimitOverride] = useState(null)
  const [maxStepsOverride, setMaxStepsOverride] = useState(null)

  const abortRef = useRef(null)
  const bottomRef = useRef(null)

  const sessionData = sessionQuery.data
  const messages = sessionData?.messages || []
  const quickPrompts = sessionData?.quick_prompts || []
  const contextSummary = sessionData?.context_summary || {}
  const effectiveMode = modeOverride ?? sessionData?.mode ?? 'readonly'
  const effectiveAllowProbe = allowProbeOverride ?? sessionData?.allow_playground_probe ?? true
  const effectiveSampleLimit = sampleLimitOverride ?? sessionData?.sample_limit ?? 20
  const effectiveMaxSteps = maxStepsOverride ?? sessionData?.max_steps ?? 6

  useEffect(() => {
    setModeOverride(null)
    setAllowProbeOverride(null)
    setSampleLimitOverride(null)
    setMaxStepsOverride(null)
    setStreamError('')
  }, [scopeType, scopeId])

  useEffect(() => {
    if (open && bottomRef.current && typeof bottomRef.current.scrollIntoView === 'function') {
      bottomRef.current.scrollIntoView({ behavior: 'smooth' })
    }
  }, [open, messages.length, streamContent, pendingUserMsg])

  useEffect(() => {
    return () => {
      abortRef.current?.abort()
    }
  }, [])

  const stopStreaming = () => {
    abortRef.current?.abort()
    abortRef.current = null
    setStreaming(false)
  }

  const sendMessage = async rawText => {
    const text = (rawText ?? input).trim()
    if (!text || streaming || !scopeType || !scopeId) return

    setInput('')
    setStreamError('')
    setPendingUserMsg(text)
    setStreamContent('')
    setStreamTraces([])
    setActiveTools([])
    setStreamCitations([])
    setStreamActionCards([])
    setStreaming(true)

    const controller = new AbortController()
    abortRef.current = controller

    try {
      await streamCopilotMessage(
        scopeType,
        scopeId,
        {
          content: text,
          ...(compareRunId ? { compare_run_id: compareRunId } : {}),
          ...(modeOverride ? { mode: modeOverride } : {}),
          ...(allowProbeOverride !== null ? { allow_playground_probe: allowProbeOverride } : {}),
          ...(sampleLimitOverride ? { sample_limit: sampleLimitOverride } : {}),
          ...(maxStepsOverride ? { max_steps: maxStepsOverride } : {}),
        },
        {
          signal: controller.signal,
          onEvent: ({ event, data }) => {
            if (event === 'tool_start') {
              setActiveTools(prev => [...prev, data])
            } else if (event === 'tool_result') {
              setActiveTools(prev => prev.filter(item => item.name !== data.name))
              setStreamTraces(prev => [...prev, data])
            } else if (event === 'token') {
              setStreamContent(prev => prev + (data?.text || ''))
            } else if (event === 'citations') {
              setStreamCitations(data?.citations || [])
            } else if (event === 'action_card') {
              if (data?.action_id) {
                setStreamActionCards(prev =>
                  prev.some(item => item.action_id === data.action_id) ? prev : [...prev, data]
                )
              }
            } else if (event === 'error') {
              setStreamError(data?.message || '助手执行失败')
            } else if (event === 'done') {
              if (data?.citations) setStreamCitations(data.citations)
              if (data?.action_cards) setStreamActionCards(data.action_cards)
              if (data?.content) setStreamContent(data.content)
            }
          },
        }
      )
      await queryClient.invalidateQueries({
        queryKey: copilotKeys.session(scopeType, scopeId, compareRunId),
      })
      setPendingUserMsg('')
      setStreamContent('')
      setStreamTraces([])
      setActiveTools([])
      setStreamCitations([])
      setStreamActionCards([])
    } catch (err) {
      if (err?.name !== 'AbortError') {
        const msg = getErrorMessage(err)
        setStreamError(msg)
        notify.error(msg)
      }
    } finally {
      abortRef.current = null
      setStreaming(false)
    }
  }

  const boundaryTag =
    scopeType === 'rag_run'
      ? contextSummary.epistemic_boundary === 'blackbox_only'
        ? '黑盒模式 · 仅分析答案/金标/规则'
        : '灰盒模式 · 支持检索与生成双层归因'
      : contextSummary.datasource_name
        ? `数据源 · ${contextSummary.datasource_name}`
        : '数据清洗作用域'

  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={
        <span className="flex items-center gap-2">
          <LuSparkles className="h-4 w-4 text-primary-600" aria-hidden="true" />
          <span>{title}</span>
        </span>
      }
      size="lg"
    >
      <div className="flex h-full min-h-0 flex-col">
        {/* 上下文状态栏 & 快捷操作 */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded bg-gray-100 px-2 py-0.5 font-mono text-[11px] text-gray-700">
              {boundaryTag}
            </span>
            <span
              className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                effectiveMode === 'hitl_draft'
                  ? 'bg-primary-50 text-primary-700'
                  : 'bg-gray-100 text-gray-600'
              }`}
            >
              {effectiveMode === 'hitl_draft' ? '动作确认' : '仅只读'}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            <Button
              variant="ghost"
              size="sm"
              icon={<LuSettings className="h-3.5 w-3.5" />}
              onClick={() => setSettingsOpen(v => !v)}
            >
              微调
            </Button>
            {messages.length > 0 ? (
              <Popconfirm
                title="清空当前对话记录？"
                description="仅删除当前数据源/Run 下的历史消息，不影响业务数据。"
                okText="确认清空"
                onConfirm={() => clearMutation.mutateAsync()}
              >
                <Button
                  variant="ghost"
                  size="sm"
                  icon={<LuTrash2 className="h-3.5 w-3.5" />}
                  loading={clearMutation.isPending}
                >
                  清空
                </Button>
              </Popconfirm>
            ) : null}
          </div>
        </div>

        {/* 抽屉内即时预算微调 */}
        {settingsOpen ? (
          <div className="mt-3 rounded border border-gray-200 bg-gray-50 p-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-medium text-gray-800">本次会话即时参数</span>
              <Link
                to="/settings?tab=copilot"
                className="text-primary-600 underline hover:text-primary-700"
              >
                前往设置页管理全局模块与指令 →
              </Link>
            </div>
            <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <span className="text-gray-600">本次权限档位</span>
                <div className="mt-1">
                  <Select
                    ariaLabel="本次会话权限档位"
                    options={[
                      { value: 'readonly', label: '仅只读分析' },
                      { value: 'hitl_draft', label: '动作确认（HITL）' },
                    ]}
                    value={effectiveMode}
                    onChange={setModeOverride}
                  />
                </div>
              </div>
              <label className="block">
                <span className="text-gray-600">单次抽样上限（5–50）</span>
                <input
                  type="number"
                  min={5}
                  max={50}
                  value={effectiveSampleLimit}
                  onChange={e =>
                    setSampleLimitOverride(Math.max(5, Math.min(50, Number(e.target.value) || 20)))
                  }
                  className="mt-1 w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs"
                />
              </label>
              <label className="block">
                <span className="text-gray-600">最大工具步数（1–10）</span>
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={effectiveMaxSteps}
                  onChange={e =>
                    setMaxStepsOverride(Math.max(1, Math.min(10, Number(e.target.value) || 6)))
                  }
                  className="mt-1 w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs"
                />
              </label>
            </div>
            {scopeType === 'rag_run' ? (
              <div className="mt-2.5 border-t border-gray-200/70 pt-2">
                <Switch
                  checked={Boolean(effectiveAllowProbe)}
                  onCheckedChange={setAllowProbeOverride}
                  label="允许对话内 Playground 实测求证（单轮最多 3 组）"
                />
              </div>
            ) : null}
          </div>
        ) : null}

        {/* 消息流 */}
        <div className="flex-1 space-y-4 overflow-y-auto py-4 pr-1">
          {sessionData && sessionData.enabled === false ? (
            <div className="rounded border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">
              当前模块的 AI 助手已停用。如需继续使用，请前往{' '}
              <Link to="/settings?tab=copilot" className="font-medium underline">
                设置 → AI 助手配置
              </Link>{' '}
              开启。
            </div>
          ) : null}

          {!sessionQuery.isLoading && messages.length === 0 && !pendingUserMsg ? (
            <div className="space-y-3 rounded-lg border border-dashed border-gray-200 bg-gray-50/70 p-4">
              <p className="text-sm font-medium text-gray-900">
                {scopeType === 'rag_run'
                  ? '直接基于当前评测数据给出可落地的优化方案'
                  : '基于当前数据源清洗统计与样本质量进行交互排查'}
              </p>
              <p className="text-xs text-gray-500">
                对话记录按当前业务对象独立保存。可点击下方高频提问，或直接输入问题：
              </p>
              <div className="flex flex-wrap gap-2">
                {quickPrompts.map(prompt => (
                  <button
                    key={prompt}
                    type="button"
                    disabled={streaming || sessionData?.enabled === false}
                    onClick={() => sendMessage(prompt)}
                    className="rounded-md border border-gray-200 bg-white px-3 py-1.5 text-left text-xs text-gray-700 transition-colors hover:border-primary-400 hover:bg-primary-50/50 hover:text-primary-700 disabled:opacity-50"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          {messages.map(msg =>
            msg.role === 'user' ? (
              <div key={msg.id} className="flex justify-end">
                <div className="max-w-[85%] rounded-lg bg-primary-600 px-3.5 py-2.5 text-sm text-white">
                  {msg.content}
                </div>
              </div>
            ) : (
              <div
                key={msg.id}
                className="rounded-lg border border-gray-200/80 bg-white p-3.5 shadow-sm"
              >
                <ToolTraceStrip traces={msg.tool_calls || []} />
                <Markdown>{msg.content}</Markdown>
                {(msg.action_cards || []).map(card => (
                  <CopilotActionCard key={card.action_id} card={card} />
                ))}
                {(msg.tool_calls || [])
                  .filter(t => t?.probe_report)
                  .map((t, idx) => (
                    <CopilotProbeCard key={`probe-${msg.id}-${idx}`} report={t.probe_report} />
                  ))}
                {(msg.tool_calls || [])
                  .filter(t => t?.export_artifact)
                  .map((t, idx) => (
                    <CopilotExportCard
                      key={`export-${msg.id}-${idx}`}
                      artifact={t.export_artifact}
                    />
                  ))}
                <CitationChips citations={msg.citations || []} onCitationClick={onCitationClick} />
              </div>
            )
          )}

          {pendingUserMsg ? (
            <div className="flex justify-end">
              <div className="max-w-[85%] rounded-lg bg-primary-600 px-3.5 py-2.5 text-sm text-white">
                {pendingUserMsg}
              </div>
            </div>
          ) : null}

          {streaming ||
          streamContent ||
          streamTraces.length > 0 ||
          activeTools.length > 0 ||
          streamActionCards.length > 0 ? (
            <div className="rounded-lg border border-primary-200/80 bg-white p-3.5 shadow-sm">
              <ToolTraceStrip traces={streamTraces} activeTools={activeTools} />
              {streamContent ? (
                <Markdown>{streamContent}</Markdown>
              ) : (
                <p className="flex items-center gap-2 text-xs text-gray-500">
                  <LuLoader className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  正在推理并整理结论…
                </p>
              )}
              {streamActionCards.map(card => (
                <CopilotActionCard
                  key={card.action_id}
                  card={card}
                  onCardChange={updated =>
                    setStreamActionCards(prev =>
                      prev.map(item => (item.action_id === updated.action_id ? updated : item))
                    )
                  }
                />
              ))}
              {streamTraces
                .filter(t => t?.probe_report)
                .map((t, idx) => (
                  <CopilotProbeCard key={`stream-probe-${idx}`} report={t.probe_report} />
                ))}
              {streamTraces
                .filter(t => t?.export_artifact)
                .map((t, idx) => (
                  <CopilotExportCard key={`stream-export-${idx}`} artifact={t.export_artifact} />
                ))}
              <CitationChips citations={streamCitations} onCitationClick={onCitationClick} />
            </div>
          ) : null}

          {streamError ? (
            <p
              role="alert"
              className="rounded border border-error-200 bg-error-50 px-3 py-2 text-xs text-error-700"
            >
              {streamError}
            </p>
          ) : null}

          <div ref={bottomRef} />
        </div>

        {/* 快捷 Chips（非空对话时折叠到输入区上方小行） */}
        {messages.length > 0 && quickPrompts.length > 0 ? (
          <div className="flex gap-1.5 overflow-x-auto border-t border-gray-100 py-2">
            {quickPrompts.slice(0, 3).map(prompt => (
              <button
                key={prompt}
                type="button"
                disabled={streaming || sessionData?.enabled === false}
                onClick={() => sendMessage(prompt)}
                className="shrink-0 rounded border border-gray-200 bg-gray-50 px-2 py-1 text-[11px] text-gray-600 hover:border-primary-300 hover:text-primary-700 disabled:opacity-50"
              >
                {prompt}
              </button>
            ))}
          </div>
        ) : null}

        {/* 底部输入栏 */}
        <div className="border-t border-gray-200 pt-3">
          <div className="flex items-end gap-2">
            <textarea
              rows={2}
              value={input}
              onChange={e => setInput(e.target.value)}
              onKeyDown={e => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  sendMessage()
                }
              }}
              placeholder={
                scopeType === 'rag_run'
                  ? '追问系统优化方案、具体错题原因或基线对比差异…（Enter 发送）'
                  : '追问清洗质量分布、异常原因或推荐考题样本…（Enter 发送）'
              }
              disabled={streaming || sessionData?.enabled === false}
              className="flex-1 resize-none rounded border border-gray-300 px-3 py-2 text-sm focus:border-primary-500 focus:outline-none disabled:bg-gray-50"
            />
            {streaming ? (
              <Button
                variant="outline"
                icon={<LuSquare className="h-3.5 w-3.5" />}
                onClick={stopStreaming}
              >
                停止
              </Button>
            ) : (
              <Button
                icon={<LuSend className="h-3.5 w-3.5" />}
                disabled={!input.trim() || sessionData?.enabled === false}
                onClick={() => sendMessage()}
              >
                发送
              </Button>
            )}
          </div>
        </div>
      </div>
    </Drawer>
  )
}
