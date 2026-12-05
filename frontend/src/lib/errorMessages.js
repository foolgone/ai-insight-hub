import { MAX_UPLOAD_LABEL } from './mediaFile'

/** 21 个 MVP 可达业务错误码 → 中文文案（F-105）。 */
const MESSAGES = {
  AUTH_INVALID_CREDENTIALS: '邮箱或密码错误',
  AUTH_TOKEN_EXPIRED: '登录已过期，请重新登录',
  AUTH_REFRESH_TOKEN_INVALID: '登录已失效，请重新登录',
  AUTH_FORBIDDEN: '没有权限执行该操作',
  EMAIL_CODE_INVALID: '验证码错误或已过期，请重新获取',
  EMAIL_CODE_RATE_LIMITED: '验证码发送过于频繁，请稍后再试',
  EMAIL_SEND_FAILED: '邮件发送失败，请稍后重试',
  OAUTH_PROVIDER_UNSUPPORTED: '不支持的第三方登录方式',
  OAUTH_STATE_INVALID: '第三方登录状态无效或已过期，请重新发起',
  OAUTH_EXCHANGE_FAILED: '第三方登录授权失败，请重试',
  OAUTH_IDENTITY_CONFLICT: '该第三方账号已绑定其他用户',
  AUTH_LAST_LOGIN_METHOD: '这是您唯一的登录方式，请先设置密码后再解绑',
  USER_NOT_FOUND: '用户不存在',
  USER_EMAIL_EXISTS: '该邮箱已注册',
  DATASOURCE_NOT_FOUND: '数据源不存在',
  DATASOURCE_QUOTA_EXCEEDED: '数据源数量已达配额上限',
  CLEANED_DATA_NOT_FOUND: '清洗数据不存在',
  FILE_TOO_LARGE: `文件超过 ${MAX_UPLOAD_LABEL} 限制`,
  FILE_FORMAT_INVALID: '文件格式不支持（CSV/JSON/XLSX/TXT/音视频）',
  TASK_NOT_FOUND: '任务不存在',
  TASK_ALREADY_RUNNING: '已有同类任务在运行，请稍后再试',
  TASK_NOT_CANCELLABLE: '任务已结束，无法取消',
  TASK_NOT_RETRYABLE: '任务不是失败态，无法重试',
  FAQ_NOT_FOUND: '知识条目不存在',
  REPORT_NOT_FOUND: '报告不存在',
  REPORT_FORMAT_INVALID: '报告类型或格式不受支持',
  INSUFFICIENT_CREDITS: '当日/当月成本额度已用尽',
  RATE_LIMIT_EXCEEDED: '请求过于频繁，请稍后再试',
  LLM_CREDENTIAL_NOT_CONFIGURED: '请先配置自己的 API Key 后再使用 AI 功能',
  LLM_CREDENTIAL_INVALID: 'API Key 无效或已失效，请更新',
  LLM_CREDENTIAL_DECRYPT_FAILED: '凭据解密失败，请联系管理员重新配置',
  ASR_CREDENTIAL_NOT_CONFIGURED: '请先在「语音转写设置」中配置 ASR 服务',
  ASR_CREDENTIAL_INVALID: '语音转写配置无效或已失效，请更新',
  DATASOURCE_TYPE_NOT_FOUND: '数据源类型不存在',
  DATASOURCE_TYPE_INVALID: '数据源类型无效（标识重复或已被停用）',
  DATASOURCE_TYPE_IN_USE: '该类型仍被数据源使用，无法删除',
  QA_DATASET_NOT_FOUND: '数据集不存在或无权访问',
  QA_DATASET_IMMUTABLE: '已发布的数据集版本不可修改，请创建新版本',
  QA_DATASET_IMPORT_INVALID: '导入数据校验失败，请检查错误明细',
  QA_DATASET_NAME_EXISTS: '同名数据集已存在，请换一个名称',
  RAG_TRACE_NOT_FOUND: 'RAG Trace 不存在或无权访问',
  RAG_EVALUATION_NOT_FOUND: '评测任务或结果不存在或无权访问',
  RAG_EVALUATION_INVALID: '评测请求不合法（版本为空、指标与模式不匹配等）',
  RAG_EVALUATION_CONFLICT: '评测状态冲突（版本未发布、已有重试或已结束）',
  INTERNAL_ERROR: '服务器异常，请稍后重试',
}

/** 4 个 Phase 2 错误码（MVP 不触发，保留文案） */
const PHASE2_MESSAGES = {
  API_KEY_NOT_FOUND: 'API Key 不存在',
  API_KEY_INVALID: 'API Key 无效或已吊销',
  API_KEY_SCOPE_DENIED: 'API Key 权限不足',
  WEBHOOK_NOT_FOUND: 'Webhook 配置不存在',
}

/**
 * 把 axios 归一化错误转换成用户可读文案。
 * @param {{ code?: string, status?: number, message?: string, isNetworkError?: boolean }|null|undefined} error
 * @returns {string}
 */
export function getErrorMessage(error) {
  if (!error) return '操作失败，请稍后重试'
  const retryAfterSec = Number(error.retryAfter)
  if (
    (error.status === 429 || error.code === 'RATE_LIMIT_EXCEEDED') &&
    Number.isFinite(retryAfterSec) &&
    retryAfterSec > 0
  ) {
    return `请求过于频繁，请在 ${Math.ceil(retryAfterSec)} 秒后再试`
  }
  if (error.code && MESSAGES[error.code]) return MESSAGES[error.code]
  if (error.code && PHASE2_MESSAGES[error.code]) return PHASE2_MESSAGES[error.code]

  if (error.isNetworkError) return '网络异常，请检查网络后重试'
  if (error.status === 429) return '请求过于频繁，请稍后再试'
  if (typeof error.status === 'number' && error.status >= 500) {
    return '服务器异常，请稍后重试'
  }
  return error.message || '操作失败，请稍后重试'
}

export const ERROR_MESSAGES = MESSAGES
export const PHASE2_ERROR_MESSAGES = PHASE2_MESSAGES
