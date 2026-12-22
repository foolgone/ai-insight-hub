"""音视频转写服务单测（不依赖 ffmpeg / 真实 ASR）。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from app.core.config import settings
from app.services import media_service
from app.services.asr_service import AsrConfig
from app.services.media_service import AsrResult, AsrSegment

pytestmark = pytest.mark.unit

CONFIG = AsrConfig(
    base_url="https://asr.example.com/v1",
    api_key="test-key-1234",
    model="whisper-1",
    language="zh",
)


def test_pair_dialogues_lr() -> None:
    left = [
        AsrSegment(start=0.0, end=2.0, text="我的订单怎么还没发货？", speaker="L"),
        AsrSegment(start=10.0, end=12.0, text="还有别的办法吗？", speaker="L"),
    ]
    right = [
        AsrSegment(start=3.0, end=5.0, text="您好，我帮您查一下。", speaker="R"),
        AsrSegment(start=13.0, end=14.0, text="可以申请补偿。", speaker="R"),
    ]

    records = media_service._pair_dialogues(left, right, anchor=datetime(2026, 11, 8, 10, 0, 0))

    assert len(records) == 2
    assert records[0]["user_message"] == "我的订单怎么还没发货？"
    assert records[0]["ai_response"] == "您好，我帮您查一下。"
    assert records[0]["source"] == "asr"
    assert records[0]["speaker_pair"] == "L/R"
    assert records[0]["quality_score"] is None
    assert "asr_transcript" in records[0]["issues"]
    assert records[0]["timestamp"] == "2026-11-08T10:00:00"
    assert records[0]["source_order"] == 1
    assert records[1]["user_message"] == "还有别的办法吗？"
    assert records[1]["source_order"] == 2


def test_pair_dialogues_agent_starts_first() -> None:
    left = [AsrSegment(start=5.0, end=6.0, text="嗯嗯", speaker="L")]
    right = [
        AsrSegment(start=0.0, end=2.0, text="您好，请问有什么可以帮您？", speaker="R"),
        AsrSegment(start=7.0, end=8.0, text="好的。", speaker="R"),
    ]

    records = media_service._pair_dialogues(left, right, anchor=datetime(2026, 11, 8, 10, 0, 0))

    assert len(records) == 1
    assert records[0]["user_message"] == "嗯嗯"
    assert "您好" in records[0]["ai_response"]
    assert "好的" in records[0]["ai_response"]


def test_pair_dialogues_empty() -> None:
    assert media_service._pair_dialogues([], [], anchor=datetime(2026, 11, 8)) == []


def test_mono_records() -> None:
    result = AsrResult(
        text="客户：我想退货。客服：好的。",
        segments=[],
        language="zh",
        duration=3.0,
        cost_estimate=0.0,
    )

    records = media_service._mono_records(result, anchor=datetime(2026, 11, 8, 10, 0, 0))

    assert len(records) == 1
    assert records[0]["speaker_pair"] == "mono"
    assert records[0]["source_order"] == 1
    assert records[0]["ai_response"] == ""
    assert "mono_speaker_unknown" in records[0]["issues"]


@pytest.mark.asyncio
async def test_transcribe_track_merges_segments(monkeypatch) -> None:
    async def fake_chunk(path: Path, seconds: int):
        return [(path, 0.0)]

    async def fake_transcribe(path: Path, config: AsrConfig, *, offset: float = 0.0):
        return AsrResult(
            text="hello",
            segments=[AsrSegment(start=0.0 + offset, end=1.0 + offset, text="hello")],
            language="zh",
            duration=1.0,
            cost_estimate=0.0,
        )

    monkeypatch.setattr(media_service, "chunk_audio", fake_chunk)
    monkeypatch.setattr(media_service, "_transcribe_file", fake_transcribe)

    result, chunks = await media_service._transcribe_track(
        Path("left.mp3"), CONFIG, speaker="L", progress=None
    )

    assert chunks == 1
    assert result.segments[0].speaker == "L"
    assert result.text == "hello"


class _FakeResponse:
    def __init__(self, status_code: int, payload: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = "error"

    def json(self):
        return self._payload


class _FakeClient:
    responses: list[_FakeResponse] = []
    calls: int = 0
    last: dict = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def post(self, url, **kwargs):
        _FakeClient.calls += 1
        _FakeClient.last = {"url": url, **kwargs}
        return _FakeClient.responses.pop(0)


@pytest.mark.asyncio
async def test_transcribe_file_parses_segments(tmp_path: Path, monkeypatch) -> None:
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"fake")
    _FakeClient.calls = 0
    _FakeClient.responses = [
        _FakeResponse(
            200,
            {
                "text": "你好 世界",
                "language": "zh",
                "duration": 2.0,
                "segments": [
                    {"start": 0.0, "end": 1.0, "text": "你好"},
                    {"start": 1.0, "end": 2.0, "text": "世界"},
                ],
            },
        )
    ]
    monkeypatch.setattr(media_service.httpx, "AsyncClient", _FakeClient)

    result = await media_service._transcribe_file(audio, CONFIG, offset=10.0)

    assert result.text == "你好 世界"
    assert result.segments[0].start == 10.0
    assert result.segments[1].end == 12.0
    assert _FakeClient.calls == 1
    # 地址 / Key / 模型全部来自用户配置，不再读 .env
    assert _FakeClient.last["url"] == "https://asr.example.com/v1/audio/transcriptions"
    assert _FakeClient.last["headers"]["Authorization"] == "Bearer test-key-1234"
    assert _FakeClient.last["data"]["model"] == "whisper-1"


@pytest.mark.asyncio
async def test_transcribe_file_does_not_retry_4xx(tmp_path: Path, monkeypatch) -> None:
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"fake")
    _FakeClient.calls = 0
    _FakeClient.responses = [_FakeResponse(401), _FakeResponse(200, {"segments": []})]
    monkeypatch.setattr(media_service.httpx, "AsyncClient", _FakeClient)

    with pytest.raises(media_service.AsrRequestError):
        await media_service._transcribe_file(audio, CONFIG)

    assert _FakeClient.calls == 1


@pytest.mark.asyncio
async def test_transcribe_file_omits_language_when_auto(tmp_path: Path, monkeypatch) -> None:
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"fake")
    _FakeClient.calls = 0
    _FakeClient.responses = [_FakeResponse(200, {"text": "hi", "duration": 1.0, "segments": []})]
    monkeypatch.setattr(media_service.httpx, "AsyncClient", _FakeClient)

    auto = AsrConfig(
        base_url="https://asr.example.com/v1",
        api_key="k-1234567",
        model="whisper-1",
        language="auto",
    )
    await media_service._transcribe_file(audio, auto)

    assert "language" not in _FakeClient.last["data"]
    assert settings.ASR_TIMEOUT > 0


QWEN_CONFIG = AsrConfig(
    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
    api_key="sk-test",
    model="qwen3-asr-flash",
    language="zh",
)


@pytest.mark.asyncio
async def test_transcribe_file_chat_audio(tmp_path: Path, monkeypatch) -> None:
    """千问：走 chat/completions + base64，无时间戳时用切片偏移构造 segment。"""
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"fake-mp3")
    _FakeClient.calls = 0
    _FakeClient.last = {}
    _FakeClient.responses = [
        _FakeResponse(
            200,
            {
                "choices": [
                    {
                        "message": {
                            "content": "你好世界",
                            "annotations": [{"type": "audio_info", "language": "zh"}],
                        }
                    }
                ],
                "usage": {"seconds": 3, "total_tokens": 60},
            },
        )
    ]
    monkeypatch.setattr(media_service.httpx, "AsyncClient", _FakeClient)

    result = await media_service._transcribe_file(audio, QWEN_CONFIG, offset=120.0)

    assert result.text == "你好世界"
    assert result.language == "zh"
    assert result.duration == 3.0
    assert result.segments[0].start == 120.0
    assert result.segments[0].end == 123.0

    assert _FakeClient.last["url"] == (
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    )
    body = _FakeClient.last["json"]
    assert body["model"] == "qwen3-asr-flash"
    assert body["asr_options"] == {"enable_itn": True, "language": "zh"}
    data_uri = body["messages"][0]["content"][0]["input_audio"]["data"]
    assert data_uri.startswith("data:audio/mpeg;base64,")


@pytest.mark.asyncio
async def test_transcribe_chat_audio_empty_text_raises(tmp_path: Path, monkeypatch) -> None:
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"fake-mp3")
    _FakeClient.calls = 0
    _FakeClient.responses = [
        _FakeResponse(200, {"choices": [{"message": {"content": "  "}}], "usage": {}})
    ]
    monkeypatch.setattr(media_service.httpx, "AsyncClient", _FakeClient)

    with pytest.raises(media_service.AsrRequestError):
        await media_service._transcribe_file(audio, QWEN_CONFIG)


def test_chunk_seconds_by_protocol() -> None:
    assert media_service._chunk_seconds(media_service.PROTOCOL_CHAT_AUDIO) <= 240
    assert media_service._chunk_seconds("transcriptions") == settings.ASR_CHUNK_SECONDS


class _Proc:
    def __init__(self, returncode: int, stderr: str = "") -> None:
        self.returncode = returncode
        self.stderr = stderr


@pytest.mark.asyncio
async def test_channels_duplicated_detects_dual_mono(monkeypatch) -> None:
    """左右同源（桌面录制）：L-R 差分接近静音。"""
    monkeypatch.setattr(
        media_service,
        "_run",
        lambda *args, **kwargs: _Proc(0, "RMS level dB: -85.685888\n"),
    )
    assert await media_service.channels_duplicated(Path("x.m4a")) is True


@pytest.mark.asyncio
async def test_channels_duplicated_detects_real_stereo(monkeypatch) -> None:
    monkeypatch.setattr(
        media_service,
        "_run",
        lambda *args, **kwargs: _Proc(0, "RMS level dB: -23.224764\n"),
    )
    assert await media_service.channels_duplicated(Path("x.m4a")) is False


@pytest.mark.asyncio
async def test_channels_duplicated_handles_inf_and_failure(monkeypatch) -> None:
    monkeypatch.setattr(
        media_service,
        "_run",
        lambda *args, **kwargs: _Proc(0, "RMS level dB: -inf\n"),
    )
    assert await media_service.channels_duplicated(Path("x.m4a")) is True

    monkeypatch.setattr(
        media_service,
        "_run",
        lambda *args, **kwargs: _Proc(1, "boom"),
    )
    assert await media_service.channels_duplicated(Path("x.m4a")) is False
