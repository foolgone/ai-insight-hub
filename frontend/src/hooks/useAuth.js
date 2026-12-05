import { useCallback } from 'react'
import * as authApi from '../api/auth'
import { queryClient } from '../lib/queryClient'
import { useAuthStore } from '../stores/authStore'
import { useDatasourceStore } from '../stores/datasourceStore'

/**
 * 认证动作（F-103/F-104）：登录写会话，登出清会话。
 * @returns {{
 *   user: Object|null,
 *   remember: boolean,
 *   isAuthenticated: boolean,
 *   login: (params: { email: string, password: string, remember?: boolean }) => Promise<Object>,
 *   logout: () => Promise<void>,
 * }}
 */
export function useAuth() {
  const user = useAuthStore(state => state.user)
  const remember = useAuthStore(state => state.remember)
  const setSession = useAuthStore(state => state.setSession)
  const clearSession = useAuthStore(state => state.clearSession)

  const applySession = useCallback(
    ({ user: nextUser, accessToken, remember: rememberMe = true }) => {
      // 换账号前清空上一个用户的缓存与选中数据源
      queryClient.clear()
      useDatasourceStore.getState().clearCurrentId()
      setSession({
        user: nextUser,
        accessToken,
        remember: rememberMe,
      })
      return nextUser
    },
    [setSession]
  )

  const login = useCallback(
    async ({ email, password, remember: rememberMe = false }) => {
      const data = await authApi.login({ email, password })
      return applySession({
        user: data.user,
        accessToken: data.access_token,
        remember: rememberMe,
      })
    },
    [applySession]
  )

  const completeOAuthLogin = useCallback(
    async (code, { remember: rememberMe = true } = {}) => {
      const data = await authApi.exchangeOAuthCode(code)
      return applySession({
        user: data.user,
        accessToken: data.access_token,
        remember: rememberMe,
      })
    },
    [applySession]
  )

  const logout = useCallback(async () => {
    try {
      // refresh token 在 HttpOnly Cookie 中，前端无需传参
      await authApi.logout()
    } catch {
      // 登出接口失败不阻塞本地清理（token 可能已过期）
    }
    clearSession()
    useDatasourceStore.getState().clearCurrentId()
    // 清空缓存，避免下一个登录用户看到上一个用户的数据
    queryClient.clear()
  }, [clearSession])

  return {
    user,
    remember,
    isAuthenticated: Boolean(user),
    login,
    completeOAuthLogin,
    logout,
  }
}
