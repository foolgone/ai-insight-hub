import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { PageLoading } from '../../components/common/PageLoading'
import { useAuth } from '../../hooks/useAuth'
import { getErrorMessage } from '../../lib/errorMessages'
import { notify } from '../../lib/toast'

/**
 * 第三方 OAuth 回调中转页（/auth/callback）。
 * 读取一次性 exchange_code 并向后端换取 access_token + HttpOnly refresh cookie。
 */
export default function AuthCallback() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const { completeOAuthLogin } = useAuth()

  const code = searchParams.get('code')
  const errorCode = searchParams.get('error')
  const errorDetail = searchParams.get('message')

  const [errorMessage, setErrorMessage] = useState(() => {
    if (errorCode) {
      return getErrorMessage({ code: errorCode, message: errorDetail })
    }
    if (!code) {
      return '缺少登录授权凭证，请重新发起第三方登录'
    }
    return ''
  })

  // 防止 React 18 StrictMode 重复消费一次性 exchange_code
  const exchangedRef = useRef(false)

  useEffect(() => {
    if (errorCode || !code || exchangedRef.current) return
    exchangedRef.current = true

    completeOAuthLogin(code, { remember: true })
      .then(() => {
        notify.success('登录成功')
        navigate('/dashboard', { replace: true })
      })
      .catch(error => {
        const message = getErrorMessage(error)
        setErrorMessage(message)
        notify.error(message)
      })
  }, [code, errorCode, completeOAuthLogin, navigate])

  if (errorMessage) {
    return (
      <div className="grid min-h-screen place-items-center bg-gray-50 px-6">
        <div className="w-full max-w-md border border-gray-300 bg-white p-8">
          <p className="eyebrow">OAuth / 授权失败</p>
          <h1 className="mt-3 font-display text-2xl text-gray-900">无法完成第三方登录</h1>
          <div
            role="alert"
            className="mt-4 border border-error-200 bg-error-50 px-3 py-2.5 text-sm text-error-700"
          >
            {errorMessage}
          </div>
          <div className="mt-6 flex items-center gap-4">
            <Link
              to="/login"
              className="inline-flex items-center justify-center bg-gray-900 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-gray-800"
            >
              返回登录页
            </Link>
            <Link
              to="/settings"
              className="text-sm text-gray-600 underline underline-offset-4 hover:text-gray-900"
            >
              前往账号设置
            </Link>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="grid min-h-screen place-items-center bg-gray-50">
      <PageLoading label="正在完成第三方登录..." />
    </div>
  )
}
