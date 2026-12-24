import { useEffect, useState } from 'react'
import { fetchOAuthProviders } from '../api/auth'

export const OAUTH_PROVIDERS_CACHE_KEY = 'aiih.oauth_providers'

function readCachedProviders() {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.sessionStorage.getItem(OAUTH_PROVIDERS_CACHE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed)) return null
    return parsed
  } catch {
    return null
  }
}

function writeCachedProviders(list) {
  if (typeof window === 'undefined') return
  try {
    window.sessionStorage.setItem(OAUTH_PROVIDERS_CACHE_KEY, JSON.stringify(list))
  } catch {
    // 忽略隐私模式或配额限制导致的写入失败
  }
}

/** 清理会话级 OAuth 提供商缓存（主要用于测试隔离）。 */
export function clearOAuthProvidersCache() {
  if (typeof window === 'undefined') return
  try {
    window.sessionStorage.removeItem(OAUTH_PROVIDERS_CACHE_KEY)
  } catch {
    // 忽略存储不可用
  }
}

/**
 * 查询后端已启用的第三方 OAuth 提供商；供登录/注册页副标题与按钮区共用。
 * 优先使用 sessionStorage 缓存避免刷新时首帧闪断与布局位移，同时后台重新校验。
 * @param {boolean} [enabled=true]
 * @returns {{ providers: Array<{ provider: string, name: string }>, loading: boolean }}
 */
export function useOAuthProviders(enabled = true) {
  const [state, setState] = useState(() => {
    if (!enabled) return { providers: [], loading: false }
    const cached = readCachedProviders()
    if (cached !== null) return { providers: cached, loading: false }
    return { providers: [], loading: true }
  })

  useEffect(() => {
    if (!enabled) {
      setState({ providers: [], loading: false })
      return undefined
    }
    let active = true
    if (typeof fetchOAuthProviders !== 'function') {
      setState({ providers: [], loading: false })
      return undefined
    }
    Promise.resolve()
      .then(() => fetchOAuthProviders())
      .then(data => {
        if (!active) return
        if (Array.isArray(data?.providers)) {
          writeCachedProviders(data.providers)
          setState({ providers: data.providers, loading: false })
        } else {
          setState(prev => ({ ...prev, loading: false }))
        }
      })
      .catch(() => {
        // 第三方登录列表拉取失败时静默降级，不阻塞邮箱密码登录，也不缓存失败结果
        if (active) setState(prev => ({ ...prev, loading: false }))
      })
    return () => {
      active = false
    }
  }, [enabled])

  return state
}
