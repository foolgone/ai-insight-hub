"""邮件发送抽象端口（不包含任何 SMTP / 厂商细节）。"""
from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class EmailSenderPort(Protocol):
    """异步邮件发送接口。"""

    async def send(
        self,
        *,
        to: str,
        subject: str,
        text_body: str,
        html_body: str | None = None,
    ) -> bool:
        """发送邮件；返回 True 表示已真实投递，False 表示开发环境降级日志输出。"""
        ...


__all__ = ["EmailSenderPort"]
