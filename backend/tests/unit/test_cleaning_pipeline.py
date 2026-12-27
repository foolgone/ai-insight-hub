"""清洗流水线纯函数测试：状态机、清洗输入取值。"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.schemas.agents.cleaning import CleaningState
from app.services.cleaning_service import (
    _advance_state,
    _current_state,
    _raw_text,
)

pytestmark = pytest.mark.unit


def _task(current_step: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(current_step=current_step)


# --------------------------------------------------------------------------- 状态机


def test_state_machine_happy_path_across_two_records() -> None:
    task = _task("pending")

    for state, detail in [
        (CleaningState.PARSING, "loading raw data"),
        (CleaningState.NORMALIZING, "1/2"),
        (CleaningState.DEDUPLICATING, "1/2"),
        (CleaningState.VALIDATING, "1/2"),
        (CleaningState.NORMALIZING, "2/2"),
        (CleaningState.DEDUPLICATING, "2/2"),
        (CleaningState.VALIDATING, "2/2"),
        (CleaningState.COMPLETED, None),
    ]:
        _advance_state(task, state, detail=detail)

    assert task.current_step == "completed"


def test_state_machine_rejects_illegal_transition() -> None:
    task = _task("pending")

    with pytest.raises(ValueError, match="illegal cleaning state transition"):
        _advance_state(task, CleaningState.COMPLETED)


def test_state_machine_allows_failed_record_then_next_record() -> None:
    """某条记录清洗失败时走 VALIDATING，下一条仍能回到 NORMALIZING。"""
    task = _task("pending")
    _advance_state(task, CleaningState.PARSING, detail="loading raw data")
    _advance_state(task, CleaningState.NORMALIZING, detail="1/2")
    _advance_state(task, CleaningState.VALIDATING, detail="1/2")  # 第 1 条失败
    _advance_state(task, CleaningState.NORMALIZING, detail="2/2")
    _advance_state(task, CleaningState.DEDUPLICATING, detail="2/2")
    _advance_state(task, CleaningState.VALIDATING, detail="2/2")
    _advance_state(task, CleaningState.COMPLETED)

    assert task.current_step == "completed"


def test_state_machine_allows_failure_from_any_active_state() -> None:
    task = _task("deduplicating 1/1")

    _advance_state(task, CleaningState.FAILED)

    assert task.current_step == "failed"


def test_current_state_parses_detail_suffix_and_legacy_values() -> None:
    assert _current_state(_task("validating 3/10")) is CleaningState.VALIDATING
    assert _current_state(_task("normalizing")) is CleaningState.NORMALIZING
    assert _current_state(_task("loading_raw_data")) is None
    assert _current_state(_task(None)) is None


# --------------------------------------------------------------------------- 清洗输入取值


def test_raw_text_prefers_text_then_records_then_metadata() -> None:
    text_raw = SimpleNamespace(raw_content={"text": "user_message,ai_response", "format": "csv"})
    assert _raw_text(text_raw) == "user_message,ai_response"

    records_raw = SimpleNamespace(
        raw_content={"text": "", "format": "xlsx", "records": [{"user_message": "你好"}]}
    )
    assert '"user_message": "你好"' in _raw_text(records_raw)

    meta_raw = SimpleNamespace(raw_content={"text": "", "format": "xlsx", "record_count": 0})
    assert "xlsx" in _raw_text(meta_raw)
