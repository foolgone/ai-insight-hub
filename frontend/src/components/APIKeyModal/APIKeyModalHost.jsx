import { useNavigate } from 'react-router-dom'
import { APIKeyModal } from './APIKeyModal'
import { useCredentialGate } from '../../lib/credentialGate'
import { useAuth } from '../../hooks/useAuth'
import { isDemoUser } from '../../lib/demoAccount'

/**
 * 全局唯一凭据弹窗宿主（D11）：挂在 AppLayout 上，
 * 由 `credentialGate` 状态驱动（428 拦截器自动弹出）。
 * `tab` 决定弹出「模型 API Key」还是「语音转写」。
 */
export function APIKeyModalHost() {
  const navigate = useNavigate()
  const open = useCredentialGate(state => state.open)
  const tab = useCredentialGate(state => state.tab)
  const closeModal = useCredentialGate(state => state.closeModal)
  const { user } = useAuth()

  const handleOpenSettings = () => {
    closeModal()
    navigate('/settings?tab=credentials')
  }

  return (
    <APIKeyModal
      open={open}
      onClose={closeModal}
      isDemo={isDemoUser(user)}
      initialTab={tab}
      onOpenSettings={handleOpenSettings}
    />
  )
}
