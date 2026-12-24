const HAS_LETTER = /[A-Za-z]/
const HAS_DIGIT = /\d/
const HAS_UPPER = /[A-Z]/
const HAS_LOWER = /[a-z]/
const HAS_SPECIAL = /[^A-Za-z0-9]/

/**
 * 评估密码规则命中情况与强度等级（供提示条与强度展示复用）。
 * 必填：至少 8 位且同时包含字母和数字；建议：包含大小写或特殊字符。
 * @param {string} [password]
 */
export function evaluatePassword(password = '') {
  const value = password || ''
  const hasMinLength = value.length >= 8
  const hasLetterAndNumber = HAS_LETTER.test(value) && HAS_DIGIT.test(value)
  const hasMixedOrSpecial =
    (HAS_LOWER.test(value) && HAS_UPPER.test(value)) || HAS_SPECIAL.test(value)

  let level = { label: '弱', textClass: 'text-error-700', barClass: 'bg-error-500', bars: 1 }
  if (hasMinLength && hasLetterAndNumber) {
    level = hasMixedOrSpecial
      ? { label: '强', textClass: 'text-success-700', barClass: 'bg-success-500', bars: 3 }
      : { label: '中', textClass: 'text-warning-700', barClass: 'bg-warning-500', bars: 2 }
  }

  return {
    rules: [
      {
        key: 'length',
        label: '至少 8 位字符（必填）',
        compactLabel: '至少 8 位（必填）',
        met: hasMinLength,
        required: true,
      },
      {
        key: 'alnum',
        label: '包含字母和数字（必填）',
        compactLabel: '含字母和数字（必填）',
        met: hasLetterAndNumber,
        required: true,
      },
      {
        key: 'complex',
        label: '包含大小写或特殊字符（建议）',
        compactLabel: '大小写或符号（建议）',
        met: hasMixedOrSpecial,
        required: false,
      },
    ],
    level,
  }
}

/**
 * 校验密码是否满足必填规则（非空、至少 8 位、同时包含字母和数字）。
 * @param {string} password
 * @param {{ fieldLabel?: string }} [options]
 * @returns {string | undefined}
 */
export function validatePassword(password, { fieldLabel = '密码' } = {}) {
  if (!password) return `请输入${fieldLabel}`
  if (password.length < 8) return `${fieldLabel}至少 8 位`
  if (!(HAS_LETTER.test(password) && HAS_DIGIT.test(password))) {
    return `${fieldLabel}需同时包含字母和数字`
  }
  return undefined
}
