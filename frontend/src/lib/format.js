import { format } from 'date-fns'

/**
 * 日期时间格式化；空值/非法值返回「—」。
 * @param {string|number|Date|null|undefined} value
 * @returns {string}
 */
export function formatDateTime(value) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return format(date, 'yyyy-MM-dd HH:mm')
}

/**
 * 数字千分位格式化。
 * @param {number|string|null|undefined} value
 * @returns {string}
 */
export function formatNumber(value) {
  return new Intl.NumberFormat('zh-CN').format(Number(value) || 0)
}

/**
 * 字节大小格式化（B / KB / MB）。
 * @param {number|null|undefined} size
 * @returns {string}
 */
export function formatFileSize(size) {
  if (!size && size !== 0) return '—'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(1)} MB`
}

/**
 * Token 数量紧凑格式化（k / M）。
 * @param {number|string|null|undefined} n
 * @returns {string}
 */
export function formatTokens(n) {
  const num = Number(n)
  if (!Number.isFinite(num)) return '0'
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(2)}M`
  if (num >= 1_000) return `${(num / 1_000).toFixed(1)}k`
  return String(Math.round(num))
}

/**
 * UUID / 长标识短显示。
 * @param {string|null|undefined} value
 * @param {number} [length=8]
 * @returns {string}
 */
export function shortId(value, length = 8) {
  if (!value) return '—'
  return String(value).slice(0, length)
}

/** 统一 Recharts 浮层样式（编辑部暖纸风格）。 */
export const EDITORIAL_TOOLTIP = {
  background: '#FAF8F3',
  border: '1px solid #D5CFC0',
  borderRadius: 2,
  fontSize: 12,
  fontFamily: 'monospace',
  color: '#17160F',
  boxShadow: '0 8px 24px -12px rgba(23, 22, 15, 0.16)',
}
