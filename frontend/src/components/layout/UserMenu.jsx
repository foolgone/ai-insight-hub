import * as DropdownMenu from '@radix-ui/react-dropdown-menu'
import { useNavigate } from 'react-router-dom'
import { LuKey, LuLogOut, LuMic, LuShield } from 'react-icons/lu'
import { useAuth } from '../../hooks/useAuth'
import { useCredentialStatusQuery } from '../../hooks/useLlmCredential'
import { useCredentialGate } from '../../lib/credentialGate'
import { notify } from '../../lib/toast'

const ROLE_LABELS = {
  admin: '管理员',
  user: '普通用户',
  viewer: '访客',
}

/**
 * 用户头像菜单（F-104/F-106）：显示用户信息与退出登录。
 */
export function UserMenu() {
  const navigate = useNavigate()
  const { user, logout } = useAuth()
  const openCredentialModal = useCredentialGate(state => state.openModal)
  const { data: credentialStatus } = useCredentialStatusQuery({ enabled: Boolean(user) })

  if (!user) return null

  const displayName = user.name || user.email
  const roleLabel = ROLE_LABELS[user.role] || user.role
  // 后端关闭 BYOK 时隐藏入口（默认显示，功能由后端守门兜底）
  const showCredentialEntry = credentialStatus?.byok_enabled !== false

  const handleLogout = async () => {
    await logout()
    notify.success('已退出登录')
    navigate('/login', { replace: true })
  }

  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          aria-label="打开用户菜单"
          className="flex shrink-0 items-center gap-2 px-1 py-1 transition-colors hover:text-gray-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500"
        >
          <span
            className="grid h-8 w-8 place-items-center rounded-full border border-primary-200 bg-primary-50 font-display text-xs font-semibold leading-none text-primary-600"
            aria-hidden="true"
          >
            {displayName.slice(0, 1).toUpperCase()}
          </span>
          <span className="hidden max-w-32 truncate text-xs font-medium text-gray-700 md:inline">
            {displayName}
          </span>
        </button>
      </DropdownMenu.Trigger>

      <DropdownMenu.Portal>
        <DropdownMenu.Content
          sideOffset={8}
          align="end"
          className="z-50 min-w-52 rounded-xl border border-gray-200 bg-white p-1.5 shadow-lg focus:outline-none"
        >
          <div className="border-b border-gray-100 px-3 py-2">
            <p className="truncate font-display text-sm text-gray-900">{displayName}</p>
            <p className="mt-0.5 font-mono text-[10px] uppercase tracking-[0.14em] text-gray-500">
              {roleLabel}
            </p>
            {user.email ? (
              <p className="mt-1 truncate font-mono text-[10px] text-gray-400">{user.email}</p>
            ) : null}
          </div>
          <DropdownMenu.Item
            onSelect={() => navigate('/settings')}
            className="flex cursor-pointer items-center gap-2 rounded px-3 py-2 text-sm text-gray-700 outline-none focus:bg-gray-100"
          >
            <LuShield className="h-4 w-4" aria-hidden="true" />
            账号与安全
          </DropdownMenu.Item>
          {showCredentialEntry ? (
            <DropdownMenu.Item
              onSelect={() => openCredentialModal('llm')}
              className="flex cursor-pointer items-center gap-2 rounded px-3 py-2 text-sm text-gray-700 outline-none focus:bg-gray-100"
            >
              <LuKey className="h-4 w-4" aria-hidden="true" />
              API Key 管理
            </DropdownMenu.Item>
          ) : null}
          <DropdownMenu.Item
            onSelect={() => navigate('/settings')}
            className="flex cursor-pointer items-center gap-2 rounded px-3 py-2 text-sm text-gray-700 outline-none focus:bg-gray-100"
          >
            <LuShield className="h-4 w-4" aria-hidden="true" />
            账号与安全
          </DropdownMenu.Item>
          {showCredentialEntry ? (
            <DropdownMenu.Item
              onSelect={() => openCredentialModal('asr')}
              className="flex cursor-pointer items-center gap-2 rounded px-3 py-2 text-sm text-gray-700 outline-none focus:bg-gray-100"
            >
              <LuMic className="h-4 w-4" aria-hidden="true" />
              语音转写设置
            </DropdownMenu.Item>
          ) : null}
          <DropdownMenu.Item
            onSelect={handleLogout}
            className="flex cursor-pointer items-center gap-2 rounded px-3 py-2 text-sm text-error-600 outline-none focus:bg-error-50"
          >
            <LuLogOut className="h-4 w-4" aria-hidden="true" />
            退出登录
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  )
}
