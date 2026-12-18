import { useEffect, useState } from 'react'
import { Button } from '../Button'
import { Input } from '../Input'
import { Select } from '../Select'
import { Switch } from '../Switch'
import { useCopilotConfigQuery, useUpdateCopilotConfig } from '../../hooks/useCopilot'

const MODE_OPTIONS = [
  { value: 'readonly', label: '仅只读分析（推荐，0 副作用）' },
  { value: 'hitl_draft', label: '允许确认动作卡片（人工确认后执行）' },
]

function ModuleCard({ title, description, value = {}, onChange, showProbeToggle = false }) {
  return (
    <div className="space-y-4 rounded-lg border border-gray-200 p-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 className="text-sm font-semibold text-gray-900">{title}</h3>
          <p className="mt-0.5 text-xs text-gray-500">{description}</p>
        </div>
        <Switch
          checked={Boolean(value.enabled)}
          onCheckedChange={enabled => onChange({ ...value, enabled })}
          label={`启用${title}`}
        />
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <span className="mb-1 block text-xs font-medium text-gray-700">运行权限档位</span>
          <Select
            ariaLabel={`${title}权限档位`}
            options={MODE_OPTIONS}
            value={value.mode || 'readonly'}
            onChange={mode => onChange({ ...value, mode })}
          />
        </div>
        {showProbeToggle ? (
          <div className="flex items-end pb-1">
            <Switch
              checked={Boolean(value.allow_playground_probe ?? true)}
              onCheckedChange={allow_playground_probe =>
                onChange({ ...value, allow_playground_probe })
              }
              label="允许对话内 Playground 实测求证（单轮最多 3 组）"
            />
          </div>
        ) : null}
      </div>

      <div>
        <label className="mb-1 block text-xs font-medium text-gray-700">
          业务补充指令（Custom Instructions）
        </label>
        <textarea
          rows={3}
          value={value.custom_instructions || ''}
          onChange={e => onChange({ ...value, custom_instructions: e.target.value })}
          placeholder="例如：我们是电商售后知识库，优先排查退换货口径与越界承诺；优化建议请直接给出 System Prompt 改写片段。"
          className="w-full rounded border border-gray-300 px-3 py-2 text-xs focus:border-primary-500 focus:outline-none"
        />
      </div>

      <div>
        <label className="mb-1 block text-xs font-medium text-gray-700">
          快捷提问（每行一条，最多 8 条）
        </label>
        <textarea
          rows={3}
          value={(value.quick_prompts || []).join('\n')}
          onChange={e =>
            onChange({
              ...value,
              quick_prompts: e.target.value
                .split('\n')
                .map(line => line.trim())
                .filter(Boolean)
                .slice(0, 8),
            })
          }
          className="w-full rounded border border-gray-300 px-3 py-2 text-xs focus:border-primary-500 focus:outline-none"
        />
      </div>
    </div>
  )
}

/** 设置页「AI 助手配置」面板：按模块开关、补充指令、快捷提问与预算控制。 */
export function CopilotSettingsPanel() {
  const { data, isLoading } = useCopilotConfigQuery()
  const updateMutation = useUpdateCopilotConfig()
  const [form, setForm] = useState(null)

  useEffect(() => {
    if (data) setForm(data)
  }, [data])

  if (isLoading || !form) {
    return <p className="text-sm text-gray-500">加载 AI 助手配置中…</p>
  }

  const handleSave = async () => {
    await updateMutation.mutateAsync({
      cleaning: form.cleaning,
      rag_evaluation: form.rag_evaluation,
      sample_limit: Number(form.sample_limit) || 20,
      max_steps: Number(form.max_steps) || 6,
    })
  }

  return (
    <div className="space-y-5">
      <ModuleCard
        title="数据清洗助手"
        description="挂载于「数据清洗」页面，按数据源独立保存对话历史，只读查询分布、异常与抽样样本。"
        value={form.cleaning || {}}
        onChange={cleaning => setForm(prev => ({ ...prev, cleaning }))}
      />

      <ModuleCard
        title="RAG 评测调优助手"
        description="挂载于「RAG 评测详情 / 对比页」，按 Run 独立保存历史，直接输出瓶颈定性与优化方案。"
        value={form.rag_evaluation || {}}
        onChange={rag_evaluation => setForm(prev => ({ ...prev, rag_evaluation }))}
        showProbeToggle
      />

      <div className="grid grid-cols-1 gap-4 rounded-lg border border-gray-200 p-4 sm:grid-cols-2">
        <div>
          <label className="mb-1 block text-xs font-medium text-gray-700">
            单次工具抽样上限（5–50 条）
          </label>
          <Input
            type="number"
            min={5}
            max={50}
            value={String(form.sample_limit)}
            onChange={v =>
              setForm(prev => ({
                ...prev,
                sample_limit: Math.max(5, Math.min(50, Number(v) || 20)),
              }))
            }
          />
        </div>
        <div>
          <label className="mb-1 block text-xs font-medium text-gray-700">
            单轮最大工具调用步数（1–10 步）
          </label>
          <Input
            type="number"
            min={1}
            max={10}
            value={String(form.max_steps)}
            onChange={v =>
              setForm(prev => ({
                ...prev,
                max_steps: Math.max(1, Math.min(10, Number(v) || 6)),
              }))
            }
          />
        </div>
      </div>

      <div className="flex justify-end">
        <Button loading={updateMutation.isPending} onClick={handleSave}>
          保存 AI 助手配置
        </Button>
      </div>
    </div>
  )
}
