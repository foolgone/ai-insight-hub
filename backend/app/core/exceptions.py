"""领域异常体系（开发规范 §2.3 + API 设计 §12.2）。

约定：
- 所有领域异常继承 ``AIInsightHubException``；
- ``code`` 为 API §12.2 的业务错误码，HTTP 状态码由 ``ERROR_STATUS`` 推导；
- 全局 handler 在 ``app.main`` 注册，输出统一 ``{"error": {...}}`` 结构。
"""
from __future__ import annotations

from typing import Any

from app.core.errors import ERROR_STATUS, ErrorCode, FrameworkErrorCode


class AIInsightHubException(Exception):
    """业务异常基类。"""

    code: ErrorCode | FrameworkErrorCode = ErrorCode.INTERNAL_ERROR
    default_message: str = "Internal server error"

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        code: ErrorCode | FrameworkErrorCode | None = None,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.code = code or self.code
        self.message = message or self.default_message
        self.details = details
        self._status_code = status_code
        self.headers = headers
        super().__init__(self.message)

    @property
    def status_code(self) -> int:
        if self._status_code is not None:
            return self._status_code
        return ERROR_STATUS.get(self.code, 500)


# --------------------------------------------------------------------------- 认证 / 权限
class AuthenticationError(AIInsightHubException):
    code = ErrorCode.AUTH_INVALID_CREDENTIALS
    default_message = "Invalid email or password"


class TokenExpiredError(AIInsightHubException):
    code = ErrorCode.AUTH_TOKEN_EXPIRED
    default_message = "Access token expired or revoked"


class RefreshTokenInvalidError(AIInsightHubException):
    code = ErrorCode.AUTH_REFRESH_TOKEN_INVALID
    default_message = "Refresh token invalid or expired"


class EmailCodeInvalidError(AIInsightHubException):
    code = ErrorCode.EMAIL_CODE_INVALID
    default_message = "验证码无效或已过期"


class EmailSendFailedError(AIInsightHubException):
    code = ErrorCode.EMAIL_SEND_FAILED
    default_message = "邮件发送失败，请稍后重试"


class OAuthProviderUnsupportedError(AIInsightHubException):
    code = ErrorCode.OAUTH_PROVIDER_UNSUPPORTED
    default_message = "不支持或未启用该第三方登录方式"


class OAuthStateInvalidError(AIInsightHubException):
    code = ErrorCode.OAUTH_STATE_INVALID
    default_message = "第三方登录状态无效或已过期，请重新发起"


class OAuthAuthFailedError(AIInsightHubException):
    code = ErrorCode.OAUTH_AUTH_FAILED
    default_message = "第三方登录授权失败，请稍后重试"


class OAuthAccountConflictError(AIInsightHubException):
    code = ErrorCode.OAUTH_ACCOUNT_CONFLICT
    default_message = "第三方账号存在绑定冲突"


class LastLoginMethodError(AIInsightHubException):
    code = ErrorCode.AUTH_LAST_LOGIN_METHOD
    default_message = "无法解绑最后一个登录方式，请先设置登录密码或绑定其他方式"


class PermissionDeniedError(AIInsightHubException):
    code = ErrorCode.AUTH_FORBIDDEN
    default_message = "Permission denied"


class ApiKeyInvalidError(AIInsightHubException):
    code = ErrorCode.API_KEY_INVALID
    default_message = "API key invalid or revoked"


class ApiKeyScopeDeniedError(AIInsightHubException):
    code = ErrorCode.API_KEY_SCOPE_DENIED
    default_message = "API key scope denied"


# --------------------------------------------------------------------------- 资源不存在
class UserNotFoundError(AIInsightHubException):
    code = ErrorCode.USER_NOT_FOUND
    default_message = "User not found"


class DataSourceNotFoundError(AIInsightHubException):
    code = ErrorCode.DATASOURCE_NOT_FOUND
    default_message = "Data source not found"


class CleanedDataNotFoundError(AIInsightHubException):
    code = ErrorCode.CLEANED_DATA_NOT_FOUND
    default_message = "Cleaned data not found"


class TaskNotFoundError(AIInsightHubException):
    code = ErrorCode.TASK_NOT_FOUND
    default_message = "Task not found"


class FaqNotFoundError(AIInsightHubException):
    code = ErrorCode.FAQ_NOT_FOUND
    default_message = "FAQ not found"


class GapNotFoundError(AIInsightHubException):
    code = ErrorCode.GAP_NOT_FOUND
    default_message = "Knowledge gap not found"


class ReportNotFoundError(AIInsightHubException):
    code = ErrorCode.REPORT_NOT_FOUND
    default_message = "Report not found"


class ApiKeyNotFoundError(AIInsightHubException):
    code = ErrorCode.API_KEY_NOT_FOUND
    default_message = "API key not found"


class WebhookNotFoundError(AIInsightHubException):
    code = ErrorCode.WEBHOOK_NOT_FOUND
    default_message = "Webhook not found"


# --------------------------------------------------------------------------- 冲突
class UserEmailExistsError(AIInsightHubException):
    code = ErrorCode.USER_EMAIL_EXISTS
    default_message = "Email already registered"


class TaskAlreadyRunningError(AIInsightHubException):
    code = ErrorCode.TASK_ALREADY_RUNNING
    default_message = "A task of the same type is already running"


class TaskNotCancellableError(AIInsightHubException):
    code = ErrorCode.TASK_NOT_CANCELLABLE
    default_message = "Task already finished and cannot be cancelled"


class TaskNotRetryableError(AIInsightHubException):
    code = ErrorCode.TASK_NOT_RETRYABLE
    default_message = "Task is not in failed state and cannot be retried"


# --------------------------------------------------------------------------- 文件 / 校验
class FileTooLargeError(AIInsightHubException):
    code = ErrorCode.FILE_TOO_LARGE
    default_message = "Uploaded file exceeds the size limit"


class FileFormatInvalidError(AIInsightHubException):
    code = ErrorCode.FILE_FORMAT_INVALID
    default_message = "Unsupported file format"


class ReportFormatInvalidError(AIInsightHubException):
    code = ErrorCode.REPORT_FORMAT_INVALID
    default_message = "Invalid report type or format"


# --------------------------------------------------------------------------- 限流 / 配额 / 成本
class RateLimitExceededError(AIInsightHubException):
    code = ErrorCode.RATE_LIMIT_EXCEEDED
    default_message = "Too many requests"


class DataSourceQuotaExceededError(AIInsightHubException):
    code = ErrorCode.DATASOURCE_QUOTA_EXCEEDED
    default_message = "Data source quota exceeded"


class InsufficientCreditsError(AIInsightHubException):
    code = ErrorCode.INSUFFICIENT_CREDITS
    default_message = "Cost quota exhausted"


# --------------------------------------------------------------------------- BYOK 凭据
class LLMCredentialNotConfiguredError(AIInsightHubException):
    """未配置用户 Key 且未开启 fallback（428）。"""

    code = ErrorCode.LLM_CREDENTIAL_NOT_CONFIGURED
    default_message = "请先配置您自己的 DeepSeek API Key"


class LLMCredentialInvalidError(AIInsightHubException):
    """Key 格式非法 / 连通性校验失败 / 已标记 invalid（400）。"""

    code = ErrorCode.LLM_CREDENTIAL_INVALID
    default_message = "API Key 无效或已失效，请更新后再试"


class LLMCredentialDecryptError(AIInsightHubException):
    """加密密钥缺失/非法，或密文无法解密（500）。"""

    code = ErrorCode.LLM_CREDENTIAL_DECRYPT_FAILED
    default_message = "凭据解密失败，加密密钥可能已更换"


class AsrCredentialNotConfiguredError(AIInsightHubException):
    """未配置用户 ASR 转写配置却上传音视频（428）。"""

    code = ErrorCode.ASR_CREDENTIAL_NOT_CONFIGURED
    default_message = "请先在「语音转写设置」中配置 ASR 服务后再上传音视频"


class AsrCredentialInvalidError(AIInsightHubException):
    """ASR 配置非法（地址/格式/连通性校验失败）或已标记 invalid（400）。"""

    code = ErrorCode.ASR_CREDENTIAL_INVALID
    default_message = "语音转写配置无效或已失效，请更新后再试"


# --------------------------------------------------------------------------- 数据源类型字典
class DataSourceTypeNotFoundError(AIInsightHubException):
    code = ErrorCode.DATASOURCE_TYPE_NOT_FOUND
    default_message = "数据源类型不存在"


class DataSourceTypeInvalidError(AIInsightHubException):
    """类型标识非法/重复、内置类型不可删、引用了不存在或已停用的类型（400）。"""

    code = ErrorCode.DATASOURCE_TYPE_INVALID
    default_message = "数据源类型无效"


class DataSourceTypeInUseError(AIInsightHubException):
    """类型仍被数据源引用，禁止删除（409）。"""

    code = ErrorCode.DATASOURCE_TYPE_IN_USE
    default_message = "该类型仍被数据源使用，无法删除"


class QaDatasetNotFoundError(AIInsightHubException):
    """数据集 / 版本 / 条目不存在或无权访问（404）。"""

    code = ErrorCode.QA_DATASET_NOT_FOUND
    default_message = "数据集不存在"


class RagTraceNotFoundError(AIInsightHubException):
    """RAG trace 不存在（404）。"""

    code = ErrorCode.RAG_TRACE_NOT_FOUND
    default_message = "RAG Trace 不存在"


class RagEvaluationNotFoundError(AIInsightHubException):
    """评测 Run / 结果不存在（404）。"""

    code = ErrorCode.RAG_EVALUATION_NOT_FOUND
    default_message = "评测任务不存在"


class RagEvaluationInvalidError(AIInsightHubException):
    """评测请求不合法（400）：版本未发布/空数据集/指标不匹配等。"""

    code = ErrorCode.RAG_EVALUATION_INVALID
    default_message = "评测请求不合法"


class RagEvaluationConflictError(AIInsightHubException):
    """评测冲突（409）：已有子 Run、重复提交等。"""

    code = ErrorCode.RAG_EVALUATION_CONFLICT
    default_message = "评测冲突"


class QaDatasetImmutableError(AIInsightHubException):
    """已发布版本不可修改（409）。"""

    code = ErrorCode.QA_DATASET_IMMUTABLE
    default_message = "已发布的数据集版本不可修改，请创建新版本"


class QaDatasetImportInvalidError(AIInsightHubException):
    """导入校验失败（400），``details`` 携带逐行错误。"""

    code = ErrorCode.QA_DATASET_IMPORT_INVALID
    default_message = "导入数据校验失败"


class QaDatasetNameExistsError(AIInsightHubException):
    """同一用户下数据集重名（409）。"""

    code = ErrorCode.QA_DATASET_NAME_EXISTS
    default_message = "同名数据集已存在"


class RagTargetNotFoundError(AIInsightHubException):
    """外部被测目标不存在或无权访问（404）。"""

    code = ErrorCode.RAG_TARGET_NOT_FOUND
    default_message = "被测目标不存在"


class RagTargetInvalidError(AIInsightHubException):
    """外部被测目标配置非法或安全校验不通过（400）。"""

    code = ErrorCode.RAG_TARGET_INVALID
    default_message = "被测目标配置不合法"


class RagTargetNameExistsError(AIInsightHubException):
    """同一用户下被测目标重名（409）。"""

    code = ErrorCode.RAG_TARGET_NAME_EXISTS
    default_message = "同名被测目标已存在"


# --------------------------------------------------------------------------- 内部错误
class InternalError(AIInsightHubException):
    code = ErrorCode.INTERNAL_ERROR
    default_message = "Internal server error"


__all__ = [
    "AIInsightHubException",
    "ApiKeyInvalidError",
    "ApiKeyNotFoundError",
    "ApiKeyScopeDeniedError",
    "AsrCredentialInvalidError",
    "AsrCredentialNotConfiguredError",
    "AuthenticationError",
    "CleanedDataNotFoundError",
    "DataSourceNotFoundError",
    "DataSourceQuotaExceededError",
    "DataSourceTypeInUseError",
    "DataSourceTypeInvalidError",
    "DataSourceTypeNotFoundError",
    "EmailCodeInvalidError",
    "EmailSendFailedError",
    "FaqNotFoundError",
    "GapNotFoundError",
    "FileFormatInvalidError",
    "FileTooLargeError",
    "InsufficientCreditsError",
    "InternalError",
    "LLMCredentialDecryptError",
    "LLMCredentialInvalidError",
    "LLMCredentialNotConfiguredError",
    "LastLoginMethodError",
    "OAuthAccountConflictError",
    "OAuthAuthFailedError",
    "OAuthProviderUnsupportedError",
    "OAuthStateInvalidError",
    "PermissionDeniedError",
    "QaDatasetImmutableError",
    "QaDatasetImportInvalidError",
    "QaDatasetNameExistsError",
    "QaDatasetNotFoundError",
    "RagEvaluationConflictError",
    "RagEvaluationInvalidError",
    "RagEvaluationNotFoundError",
    "RagTargetInvalidError",
    "RagTargetNameExistsError",
    "RagTargetNotFoundError",
    "RagTraceNotFoundError",
    "RateLimitExceededError",
    "RefreshTokenInvalidError",
    "ReportFormatInvalidError",
    "ReportNotFoundError",
    "TaskAlreadyRunningError",
    "TaskNotCancellableError",
    "TaskNotFoundError",
    "TaskNotRetryableError",
    "TokenExpiredError",
    "UserEmailExistsError",
    "UserNotFoundError",
    "WebhookNotFoundError",
]
