import { Modal } from '../Modal'
import { LlmKeyPanel } from './LlmKeyPanel'
import { AsrKeyPanel } from './AsrKeyPanel'

const TITLES = {
  llm: '模型 API Key 设置',
  asr: '语音转写设置',
}

/**
 * 428 缺凭据快捷弹窗（D11）：按缺失项精准展示对应表单，不再内置 Tab 切换，避免弹窗高度跳动。
 * 完整管理统一收敛在「账号与设置 -> 模型与语音凭据」（/settings?tab=credentials）。
 * @param {{
 *   open: boolean,
 *   onClose: () => void,
 *   isDemo?: boolean,
 *   initialTab?: 'llm'|'asr',
 *   onOpenSettings?: () => void,
 * }} props
 */
export function APIKeyModal({ open, onClose, isDemo = false, initialTab = 'llm', onOpenSettings }) {
  const mode = initialTab === 'asr' ? 'asr' : 'llm'

  return (
    <Modal open={open} onClose={onClose} title={TITLES[mode]} size="md">
      {mode === 'asr' ? <AsrKeyPanel /> : <LlmKeyPanel isDemo={isDemo} />}
      {onOpenSettings ? (
        <div className="mt-4 border-t border-gray-100 pt-3 text-right">
          <button
            type="button"
            onClick={onOpenSettings}
            className="text-xs font-medium text-primary-600 transition-colors hover:text-primary-700 hover:underline"
          >
            前往设置页管理全部凭据 →
          </button>
        </div>
      ) : null}
    </Modal>
  )
}
