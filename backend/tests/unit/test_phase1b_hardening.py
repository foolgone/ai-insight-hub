"""Phase 1-B（P1-1 ~ P1-10）后端并发可靠性与安全防御纵深单元测试。"""
from __future__ import annotations

import io
import zipfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.api.deps import require_llm_credential
from app.core.config import settings
from app.main import app
from app.middleware.degradation_middleware import _is_control_plane
from app.middleware.rate_limit import _client_ip
from app.services import parsers, report_service


def test_p1_1_cors_middleware_is_outermost():
    # FastAPI user_middleware[0] 是最后 add_middleware 的（最外层，最先执行）
    assert app.user_middleware[0].cls.__name__ == "CORSMiddleware"


def test_p1_2_degradation_allows_control_plane_routes():
    assert _is_control_plane("/api/v1/auth/logout") is True
    assert _is_control_plane("/api/v1/me/llm-credential") is True
    assert _is_control_plane("/api/v1/users/me") is True
    assert _is_control_plane("/api/v1/datasources/123/clean") is False


def test_p1_8_rate_limit_ignores_spoofed_xff_from_untrusted_client():
    untrusted_req = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.99"),
        headers={"x-forwarded-for": "1.2.3.4", "x-real-ip": "5.6.7.8"},
    )
    assert _client_ip(untrusted_req) == "203.0.113.99"

    trusted_req = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.5"),
        headers={"x-forwarded-for": "1.1.1.1, 198.51.100.7", "x-real-ip": "198.51.100.7"},
    )
    assert _client_ip(trusted_req) == "198.51.100.7"


@pytest.mark.asyncio
async def test_p1_7_require_llm_credential_respects_byok_disabled(monkeypatch):
    monkeypatch.setattr(settings, "BYOK_ENABLED", False)
    monkeypatch.setattr(settings, "ALLOW_SERVER_KEY_FALLBACK", False)
    user = SimpleNamespace(id="u-1")
    result = await require_llm_credential(user=user, session=AsyncMock())
    assert result is user


def test_p1_9_xlsx_rejects_bad_magic_and_zip_bomb():
    with pytest.raises(parsers.ParseError, match="文件头校验失败"):
        parsers.parse_upload(b"NOT_A_ZIP_FILE", "evil.xlsx")

    # 构造高压缩比（> 100x）ZIP 压缩炸弹：5MB 全 0 压缩后仅 ~5KB（压缩比 ~1000x）
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"0" * (5 * 1024 * 1024))
    with pytest.raises(parsers.ParseError, match="压缩比异常"):
        parsers.parse_upload(buf.getvalue(), "bomb.xlsx")


def test_p1_10_excel_formula_injection_neutralized():
    assert report_service._excel_safe('=HYPERLINK("http://evil")') == '\'=HYPERLINK("http://evil")'
    assert report_service._excel_safe("+1+2") == "'+1+2"
    assert report_service._excel_safe("-SUM(A1)") == "'-SUM(A1)"
    assert report_service._excel_safe("@cmd") == "'@cmd"
    assert report_service._excel_safe("正常标题") == "正常标题"
    assert report_service._excel_safe(42) == 42
