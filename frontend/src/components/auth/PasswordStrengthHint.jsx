import { LuCheck } from 'react-icons/lu'

function evaluatePassword(password) {
  const value = password || ''
  const hasMinLength = value.length >= 8
  const hasLetterAndNumber = /[A-Za-z]/.test(value) && /\d/.test(value)
  const hasMixedOrSpecial =
    (/[a-z]/.test(value) && /[A-Z]/.test(value)) || /[^A-Za-z0-9]/.test(value)

  const score = [hasMinLength, hasLetterAndNumber, hasMixedOrSpecial].filter(Boolean).length

  let level = { label: '弱', textClass: 'text-error-700', barClass: 'bg-error-500', bars: 1 }
  if (score === 2) {
    level = { label: '中', textClass: 'text-warning-700', barClass: 'bg-warning-500', bars: 2 }
  } else if (score === 3) {
    level = { label: '强', textClass: 'text-success-700', barClass: 'bg-success-500', bars: 3 }
  }

  return {
    rules: [
      { key: 'length', label: '至少 8 位字符（必填）', met: hasMinLength },
      { key: 'alnum', label: '包含字母和数字（建议）', met: hasLetterAndNumber },
      { key: 'complex', label: '包含大小写或特殊字符（建议）', met: hasMixedOrSpecial },
    ],
    level,
  }
}

/**
 * 密码规则常驻提示与实时强度条（注册与重置密码复用）。
 * @param {{ password?: string }} props
 */
export function PasswordStrengthHint({ password = '' }) {
  const { rules, level } = evaluatePassword(password)
  const showStrength = password.length > 0

  return (
    <div className="mt-2 space-y-2 rounded-lg border border-gray-200 bg-gray-50/80 p-2.5">
      {showStrength ? (
        <div className="flex items-center justify-between gap-2">
          <div className="grid flex-1 grid-cols-3 gap-1" aria-hidden="true">
            {[1, 2, 3].map(idx => (
              <span
                key={idx}
                className={`h-1.5 rounded-full transition-colors ${
                  idx <= level.bars ? level.barClass : 'bg-gray-200'
                }`}
              />
            ))}
          </div>
          <span className={`text-xs font-medium ${level.textClass}`}>密码强度：{level.label}</span>
        </div>
      ) : null}

      <ul className="space-y-1 text-xs" aria-label="密码规则">
        {rules.map(rule => (
          <li
            key={rule.key}
            className={`flex items-center gap-1.5 ${
              rule.met ? 'text-success-700' : 'text-gray-600'
            }`}
          >
            {rule.met ? (
              <LuCheck className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            ) : (
              <span
                className="mx-1 inline-block h-1.5 w-1.5 shrink-0 rounded-full bg-gray-400"
                aria-hidden="true"
              />
            )}
            <span>{rule.label}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
