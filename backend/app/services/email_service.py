"""异步邮件发送服务（实现 ``EmailSenderPort``，基于 ``aiosmtplib``）。

- 兼容 465 隐式 SSL（QQ / 163 / 阿里云邮件推送）与 587 STARTTLS（Gmail / Resend 等）；
- 开发/测试环境未配置 SMTP 时降级打印到日志并返回 ``False``，不阻断本地调试；
- 生产环境未配置 SMTP 或发送失败时抛出 ``EmailSendFailedError``（503）。
"""
from __future__ import annotations

from email.message import EmailMessage

import aiosmtplib
from loguru import logger

from app.core.config import settings
from app.core.exceptions import EmailSendFailedError


def smtp_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD)


class SmtpEmailSender:
    """基于 ``aiosmtplib`` 的异步 SMTP 发信器。"""

    async def send(
        self,
        *,
        to: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
    ) -> bool:
        if not smtp_configured():
            if settings.ENVIRONMENT == "production":
                raise EmailSendFailedError("邮件服务未配置，请联系管理员")
            logger.warning(
                "[DEV EMAIL] SMTP 未配置，跳过真实发信 to={} subject={} body={}",
                to,
                subject,
                text_body,
            )
            return False

        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = settings.SMTP_FROM or settings.SMTP_USER
        message["To"] = to
        message.set_content(text_body)
        if html_body:
            message.add_alternative(html_body, subtype="html")

        use_tls = bool(settings.SMTP_USE_SSL or settings.SMTP_PORT == 465)
        start_tls = not use_tls

        try:
            await aiosmtplib.send(
                message,
                hostname=settings.SMTP_HOST,
                port=settings.SMTP_PORT,
                username=settings.SMTP_USER,
                password=settings.SMTP_PASSWORD,
                use_tls=use_tls,
                start_tls=start_tls,
                timeout=settings.SMTP_TIMEOUT,
            )
            logger.info("email sent to={} subject={}", to, subject)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.opt(exception=exc).error("email send failed to={} subject={}", to, subject)
            raise EmailSendFailedError("验证码邮件发送失败，请稍后重试") from exc


default_email_sender = SmtpEmailSender()

__all__ = ["SmtpEmailSender", "default_email_sender", "smtp_configured"]
