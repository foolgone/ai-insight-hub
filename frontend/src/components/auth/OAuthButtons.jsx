import { getOAuthAuthorizeUrl } from '../../api/auth'
import { useOAuthProviders } from '../../hooks/useOAuthProviders'

function GitHubIcon({ className = 'h-4 w-4' }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" className={className} aria-hidden="true">
      <path
        fillRule="evenodd"
        clipRule="evenodd"
        d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.53 1.032 1.53 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z"
      />
    </svg>
  )
}

function ProviderIcon({ provider }) {
  if (provider === 'github') return <GitHubIcon />
  return null
}

/**
 * 动态第三方登录按钮：按后端 `GET /auth/oauth/providers` 返回列表渲染。
 * 加载期间渲染等高占位避免页面高度跳变，确定未配置后静默隐藏。
 * @param {{ actionLabel?: string, providers?: Array<{ provider: string, name: string }>, loading?: boolean, compact?: boolean }} props
 */
export function OAuthButtons({
  actionLabel = '登录',
  providers: externalProviders,
  loading: externalLoading,
  compact = false,
}) {
  const hasExternal = Array.isArray(externalProviders)
  const { providers: fetchedProviders, loading: fetchedLoading } = useOAuthProviders(!hasExternal)
  const providers = hasExternal ? externalProviders : fetchedProviders
  const loading = hasExternal ? Boolean(externalLoading) : fetchedLoading

  const wrapperClass = compact ? 'mt-3.5' : 'mt-6'
  const dividerClass = compact
    ? 'relative flex items-center py-1'
    : 'relative flex items-center py-2'
  const listClass = compact ? 'mt-2 space-y-2' : 'mt-3 space-y-2.5'
  const btnHeightClass = compact ? 'min-h-[38px] py-2' : 'min-h-[42px] py-2.5'

  if (providers.length === 0 && loading) {
    return (
      <div
        className={wrapperClass}
        data-testid="oauth-placeholder"
        aria-busy="true"
        aria-label="加载第三方登录方式"
      >
        <div className={dividerClass}>
          <div className="flex-grow border-t border-gray-200" />
          <span className="mx-3 shrink-0 text-xs font-medium text-gray-400">或使用第三方账号</span>
          <div className="flex-grow border-t border-gray-200" />
        </div>

        <div className={listClass}>
          <div
            className={`flex w-full animate-pulse items-center justify-center rounded-lg border border-gray-200 bg-gray-100 px-4 text-sm ${btnHeightClass}`}
          >
            <span className="h-4 w-28 rounded bg-gray-200" />
          </div>
        </div>
      </div>
    )
  }

  if (providers.length === 0) return null

  return (
    <div className={wrapperClass}>
      <div className={dividerClass}>
        <div className="flex-grow border-t border-gray-200" />
        <span className="mx-3 shrink-0 text-xs font-medium text-gray-500">或使用第三方账号</span>
        <div className="flex-grow border-t border-gray-200" />
      </div>

      <div className={listClass}>
        {providers.map(item => (
          <a
            key={item.provider}
            href={getOAuthAuthorizeUrl(item.provider)}
            className={`flex w-full items-center justify-center gap-2.5 rounded-lg border border-gray-300 bg-white px-4 text-sm font-medium text-gray-800 shadow-sm transition-all hover:border-primary-400 hover:bg-primary-50/40 hover:text-primary-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 ${btnHeightClass}`}
          >
            <ProviderIcon provider={item.provider} />
            <span>
              使用 {item.name} {actionLabel}
            </span>
          </a>
        ))}
      </div>
    </div>
  )
}
