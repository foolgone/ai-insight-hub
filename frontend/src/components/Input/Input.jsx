import { useId, useState } from 'react'
import clsx from 'clsx'
import { LuEye, LuEyeOff, LuSearch } from 'react-icons/lu'

/**
 * 输入框（02 §2.2）：`onChange` 只回传值；错误/辅助文本自动关联 aria；
 * `type="password"` 默认内置可访问的显示/隐藏切换按钮。
 * @param {{
 *   type?: 'text'|'email'|'password'|'number'|'search',
 *   value?: string,
 *   onChange?: (value: string) => void,
 *   placeholder?: string,
 *   error?: string,
 *   helperText?: string,
 *   prefix?: React.ReactNode,
 *   suffix?: React.ReactNode,
 *   showPasswordToggle?: boolean,
 *   disabled?: boolean,
 *   required?: boolean,
 *   id?: string,
 *   name?: string,
 *   className?: string,
 * }} props
 */
export function Input({
  type = 'text',
  value,
  onChange,
  placeholder,
  error,
  helperText,
  prefix = null,
  suffix = null,
  showPasswordToggle = true,
  disabled = false,
  required = false,
  id,
  name,
  className,
  ...rest
}) {
  const autoId = useId()
  const inputId = id || autoId
  const messageId = `${inputId}-message`
  const hasError = Boolean(error)
  const showSearchIcon = type === 'search' && !prefix
  const isPassword = type === 'password'
  const [passwordVisible, setPasswordVisible] = useState(false)
  const resolvedType = isPassword && passwordVisible ? 'text' : type
  const shouldRenderPasswordToggle = isPassword && showPasswordToggle

  return (
    <div className="w-full">
      <div
        className={clsx(
          'flex h-10 items-center gap-2 rounded-lg border bg-white px-3 transition-all focus-within:ring-2',
          hasError
            ? 'border-error-400 focus-within:border-error-500 focus-within:ring-error-100'
            : 'border-gray-300 hover:border-gray-400 focus-within:border-primary-500 focus-within:ring-primary-100',
          disabled && 'cursor-not-allowed bg-gray-50 opacity-60'
        )}
      >
        {showSearchIcon ? (
          <LuSearch className="h-4 w-4 shrink-0 text-gray-500" aria-hidden="true" />
        ) : null}
        {prefix ? (
          <span className="shrink-0 text-gray-500" aria-hidden="true">
            {prefix}
          </span>
        ) : null}
        <input
          id={inputId}
          name={name}
          type={resolvedType}
          value={value}
          onChange={event => onChange?.(event.target.value)}
          placeholder={placeholder}
          disabled={disabled}
          required={required}
          aria-invalid={hasError || undefined}
          aria-describedby={error || helperText ? messageId : undefined}
          className={clsx(
            'h-full w-full min-w-0 bg-transparent text-sm text-gray-900 placeholder:text-[var(--text-placeholder)]',
            'focus:outline-none disabled:cursor-not-allowed',
            className
          )}
          {...rest}
        />
        {shouldRenderPasswordToggle ? (
          <button
            type="button"
            disabled={disabled}
            aria-label={passwordVisible ? '隐藏密码' : '显示密码'}
            aria-pressed={passwordVisible}
            onClick={() => setPasswordVisible(prev => !prev)}
            className="shrink-0 rounded p-1 text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {passwordVisible ? (
              <LuEyeOff className="h-4 w-4" aria-hidden="true" />
            ) : (
              <LuEye className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        ) : null}
        {suffix ? <span className="shrink-0 text-gray-500">{suffix}</span> : null}
      </div>
      {error || helperText ? (
        <p
          id={messageId}
          role={hasError ? 'alert' : undefined}
          className={clsx('mt-1 text-xs', hasError ? 'text-error-600' : 'text-gray-600')}
        >
          {error || helperText}
        </p>
      ) : null}
    </div>
  )
}
