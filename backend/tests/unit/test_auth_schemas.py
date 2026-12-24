"""认证与密码复杂度 Schema 单元测试。"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.auth import (
    LoginRequest,
    PasswordResetRequest,
    RegisterRequest,
    SetPasswordRequest,
)
from app.schemas.user import PasswordChangeRequest


@pytest.mark.parametrize("weak_password", ["short1", "abcdefgh", "12345678", "ABCDEFGH!"])
def test_register_rejects_weak_passwords(weak_password: str) -> None:
    with pytest.raises(ValidationError, match="密码|at least 8 characters"):
        RegisterRequest(email="user@example.com", password=weak_password)


@pytest.mark.parametrize("weak_password", ["short1", "abcdefgh", "12345678"])
def test_reset_set_and_change_password_reject_weak_passwords(weak_password: str) -> None:
    with pytest.raises(ValidationError):
        PasswordResetRequest(
            email="user@example.com",
            verification_code="123456",
            new_password=weak_password,
        )
    with pytest.raises(ValidationError):
        SetPasswordRequest(new_password=weak_password)
    with pytest.raises(ValidationError):
        PasswordChangeRequest(current_password="legacy", new_password=weak_password)


@pytest.mark.parametrize("strong_password", ["secret123", "StrongPass123!"])
def test_schemas_accept_alphanumeric_passwords(strong_password: str) -> None:
    assert (
        RegisterRequest(email="user@example.com", password=strong_password).password
        == strong_password
    )
    assert (
        PasswordResetRequest(
            email="user@example.com",
            verification_code="123456",
            new_password=strong_password,
        ).new_password
        == strong_password
    )
    assert SetPasswordRequest(new_password=strong_password).new_password == strong_password
    assert (
        PasswordChangeRequest(current_password="legacy", new_password=strong_password).new_password
        == strong_password
    )


def test_login_request_keeps_accepting_legacy_password() -> None:
    req = LoginRequest(email="user@example.com", password="legacy")
    assert req.password == "legacy"
