import { useEffect, useState } from 'react'
import { fetchOAuthProviders } from '../api/auth'

/**
 * 查询后端已启用的第三方 OAuth 提供商；供登录/注册页副标题与按钮区共用，避免重复请求。
 * @param {boolean} [enabled=true]
 * @returns {{ providers: Array<{ provider: string, name: string }>, loading: boolean }}
 */
export function useOAuthProviders(enabled = true) {
  const [providers, setProviders] = useState([])
  const [loading, setLoading] = useState(enabled)

  useEffect(() => {
    if (!enabled) {
      setLoading(false)
      return undefined
    }
    let active = true
    if (typeof fetchOAuthProviders !== 'function') {
      setLoading(false)
      return undefined
    }
    Promise.resolve()
      .then(() => fetchOAuthProviders())
      .then(data => {
        if (active && Array.isArray(data?.providers)) {
          setProviders(data.providers)
        }
      })
      .catch(() => {
        // 第三方登录列表拉取失败时静默降级，不阻塞邮箱密码登录
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [enabled])

  return { providers, loading }
}
