import { LuCheck } from 'react-icons/lu'
import { evaluatePassword } from '../../lib/passwordRules'

/**
 * 密码规则常驻提示与实时强度条（注册、重置密码复用）。
 * @param {{ password?: string, compact?: boolean }} props
 */
export function PasswordStrengthHint({ password = '', compact = false }) {
  const { rules, level } = evaluatePassword(password)
  const showStrength = password.length > 0

  return (
    <div
      className={
        compact
          ? 'mt-1.5 space-y-1.5 rounded-lg border border-gray-200 bg-gray-50/80 px-2.5 py-1.5'
          : 'mt-2 space-y-2 rounded-lg border border-gray-200 bg-gray-50/80 p-2.5'
      }
    >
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

      <ul
        className={
          compact ? 'flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]' : 'space-y-1 text-xs'
        }
        aria-label="密码规则"
      >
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
            <span>{compact ? rule.compactLabel : rule.label}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
