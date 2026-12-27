import { useState } from 'react'
import { Input } from '../Input'
import { Button } from '../Button'
import { getErrorMessage } from '../../lib/errorMessages'

export const CREDENTIAL_LABEL_CLASS =
  'mb-1 block font-mono text-[10px] uppercase tracking-[0.14em] text-gray-500'

/**
 * BYOK 凭据配置面板公共骨架（LLM / ASR 复用）：
 * 统一处理状态卡、删除二次确认、服务商预设栏、API Key 显隐切换与保存/删除错误反馈。
 */
export function ProviderCredentialPanel({
  intro,
  notice = null,
  status,
  saveMutation,
  deleteMutation,
  deleteConfirmTitle,
  deleteConfirmDesc,
  deleteButtonLabel,
  renderStatusHeader,
  renderStatusMeta,
  presets,
  isPresetActive,
  onSelectPreset,
  fields,
  apiKeyInputId,
  apiKey,
  onApiKeyChange,
  apiKeyHelperText,
  toggleKeyLabels,
  footerNote = null,
  canSave,
  onSave,
}) {
  const [showKey, setShowKey] = useState(false)
  const [confirmingDelete, setConfirmingDelete] = useState(false)

  const handleSave = async () => {
    try {
      await onSave()
      onApiKeyChange('')
    } catch {
      // 错误就地展示（保留输入便于修正）
    }
  }

  const handleDelete = async () => {
    try {
      await deleteMutation.mutateAsync()
      onApiKeyChange('')
      setShowKey(false)
      setConfirmingDelete(false)
    } catch {
      // 失败文案在状态卡下方展示
    }
  }

  return (
    <div>
      <p className="mb-3 text-sm text-gray-600">{intro}</p>

      {notice}

      {status?.configured ? (
        confirmingDelete ? (
          <div className="mb-4 border border-error-200 bg-error-50 px-3 py-2.5">
            <p className="text-sm font-medium text-error-700">{deleteConfirmTitle}</p>
            <p className="mt-1 text-xs text-error-600">{deleteConfirmDesc}</p>
            <div className="mt-2.5 flex gap-2">
              <Button
                variant="danger"
                size="sm"
                loading={deleteMutation.isPending}
                onClick={handleDelete}
              >
                确认删除
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={deleteMutation.isPending}
                onClick={() => setConfirmingDelete(false)}
              >
                取消
              </Button>
            </div>
          </div>
        ) : (
          <div className="mb-4 border border-gray-200 bg-gray-50 px-3 py-2.5">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  {renderStatusHeader(status)}
                  <span
                    className={
                      status.status === 'active'
                        ? 'bg-green-100 px-2 py-0.5 text-[11px] text-green-700'
                        : 'bg-red-100 px-2 py-0.5 text-[11px] text-red-700'
                    }
                  >
                    {status.status === 'active' ? '正常' : '无效'}
                  </span>
                </div>
                <p className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-gray-500">
                  {renderStatusMeta(status)}
                </p>
              </div>
              <Button
                variant="danger"
                size="sm"
                className="shrink-0"
                onClick={() => setConfirmingDelete(true)}
              >
                {deleteButtonLabel}
              </Button>
            </div>
          </div>
        )
      ) : null}

      {deleteMutation.error ? (
        <p className="mb-3 text-xs text-error-600">{getErrorMessage(deleteMutation.error)}</p>
      ) : null}

      <div className="space-y-3">
        <div>
          <span className={CREDENTIAL_LABEL_CLASS}>服务商预设（一键填充地址与推荐模型）</span>
          <div className="flex flex-wrap gap-1.5">
            {presets.map(preset => {
              const active = isPresetActive(preset)
              return (
                <button
                  key={preset.key}
                  type="button"
                  onClick={() => onSelectPreset(preset)}
                  className={
                    active
                      ? 'rounded border border-primary-600 bg-primary-50 px-2.5 py-1 text-xs font-medium text-primary-700'
                      : 'rounded border border-gray-200 bg-white px-2.5 py-1 text-xs text-gray-700 transition-colors hover:border-gray-400 hover:bg-gray-50'
                  }
                >
                  {preset.label}
                </button>
              )
            })}
          </div>
        </div>

        {fields}

        <div>
          <label htmlFor={apiKeyInputId} className={CREDENTIAL_LABEL_CLASS}>
            API Key
          </label>
          <div className="flex items-start gap-2">
            <Input
              id={apiKeyInputId}
              type={showKey ? 'text' : 'password'}
              value={apiKey}
              onChange={onApiKeyChange}
              placeholder="sk-xxxxxxxxxxxxxxxx"
              autoComplete="new-password"
              helperText={apiKeyHelperText}
              error={saveMutation.error ? getErrorMessage(saveMutation.error) : undefined}
            />
            <Button
              variant="outline"
              size="md"
              aria-label={showKey ? toggleKeyLabels.hide : toggleKeyLabels.show}
              onClick={() => setShowKey(value => !value)}
            >
              {showKey ? '隐藏' : '显示'}
            </Button>
          </div>
        </div>
      </div>

      {footerNote}

      <footer className="mt-6 flex flex-col-reverse gap-2 border-t border-gray-100 pt-4 sm:flex-row sm:justify-end">
        <Button size="sm" loading={saveMutation.isPending} disabled={!canSave} onClick={handleSave}>
          验证并保存
        </Button>
      </footer>
    </div>
  )
}
