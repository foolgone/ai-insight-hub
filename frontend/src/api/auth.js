import { apiClient } from './client'
import { API_PREFIX, endpoints } from './endpoints'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || API_PREFIX

/**
 * 登录（POST /auth/login）。
 * 响应只有 access_token；refresh token 由后端写入 HttpOnly Cookie（T4），前端不可读。
 * @param {{ email: string, password: string }} credentials
 * @returns {Promise<{ user: Object, access_token: string, token_type: string, expires_in: number, refresh_expires_in: number }>}
 */
export async function login({ email, password }) {
  const { data } = await apiClient.post(
    endpoints.auth.login,
    { email, password },
    { withCredentials: true }
  )
  return data
}

/**
 * 邮箱注册（POST /auth/register）。
 * @param {{ email: string, password: string, name?: string, verification_code?: string }} payload
 */
export async function register({ email, password, name, verification_code }) {
  const body = { email, password }
  if (name) body.name = name
  if (verification_code) body.verification_code = verification_code
  const { data } = await apiClient.post(endpoints.auth.register, body)
  return data
}

/**
 * 发送邮箱 6 位验证码（POST /auth/email-codes）。
 * @param {{ email: string, purpose: 'register'|'reset_password'|'bind_email' }} payload
 * @returns {Promise<{ message: string, expires_in: number, cooldown: number }>}
 */
export async function sendEmailCode({ email, purpose }) {
  const { data } = await apiClient.post(endpoints.auth.emailCodes, { email, purpose })
  return data
}

/**
 * 邮箱验证码重置密码（POST /auth/password/reset）。
 * @param {{ email: string, verification_code: string, new_password: string }} payload
 */
export async function resetPassword({ email, verification_code, new_password }) {
  const { data } = await apiClient.post(endpoints.auth.passwordReset, {
    email,
    verification_code,
    new_password,
  })
  return data
}

/**
 * 已登录用户设置或修改密码（POST /auth/password/set）。
 * @param {{ current_password?: string, new_password: string }} payload
 */
export async function setOrChangePassword({ current_password, new_password }) {
  const body = { new_password }
  if (current_password) body.current_password = current_password
  const { data } = await apiClient.post(endpoints.auth.passwordSet, body)
  return data
}

/**
 * 查询已启用的第三方 OAuth 登录提供商（GET /auth/oauth/providers）。
 * @returns {Promise<{ providers: Array<{ provider: string, name: string }> }>}
 */
export async function fetchOAuthProviders() {
  const { data } = await apiClient.get(endpoints.auth.oauthProviders)
  return data
}

/**
 * 构造第三方 OAuth 登录跳转 URL。
 * @param {string} provider
 * @returns {string}
 */
export function getOAuthAuthorizeUrl(provider) {
  return `${API_BASE_URL}${endpoints.auth.oauthAuthorize(provider)}`
}

/**
 * 用 OAuth 回调的一次性 exchange_code 换取登录态与 HttpOnly refresh cookie（POST /auth/oauth/exchange）。
 * @param {string} code
 */
export async function exchangeOAuthCode(code) {
  const { data } = await apiClient.post(
    endpoints.auth.oauthExchange,
    { code },
    { withCredentials: true }
  )
  return data
}

/**
 * 查询当前账号绑定信息与密码状态（GET /auth/identities）。
 */
export async function fetchAccountIdentities() {
  const { data } = await apiClient.get(endpoints.auth.identities)
  return data
}

/**
 * 已登录用户获取第三方账号绑定跳转 URL（POST /auth/oauth/{provider}/bind-url）。
 * @param {string} provider
 * @returns {Promise<{ authorize_url: string }>}
 */
export async function createOAuthBindUrl(provider) {
  const { data } = await apiClient.post(endpoints.auth.oauthBindUrl(provider), {})
  return data
}

/**
 * 解绑第三方登录身份（DELETE /auth/identities/{provider}）。
 * @param {string} provider
 */
export async function unbindOAuthIdentity(provider) {
  const { data } = await apiClient.delete(endpoints.auth.identityByProvider(provider))
  return data
}

/**
 * 登出（POST /auth/logout）：后端吊销 access + Cookie 中的 refresh token 并清除 Cookie。
 * @returns {Promise<{ message: string }>}
 */
export async function logout() {
  const { data } = await apiClient.post(endpoints.auth.logout, {}, { withCredentials: true })
  return data
}

/**
 * 当前用户信息（GET /users/me）。
 * @returns {Promise<{ id: string, email: string, name: string, role: string }>}
 */
export async function fetchCurrentUser() {
  const { data } = await apiClient.get(endpoints.users.me)
  return data
}
