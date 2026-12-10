"""第三方 RAG 被测目标管理与试跑探测服务（Phase 4 1A）。

职责：
- Target CRUD + Fernet Header 加解密 + SSRF URL 校验；
- 预设模板（Dify / FastGPT / WeKnora / OpenAI 兼容 / 自定义）提供；
- 试跑单题探测黑盒 / 灰盒能力，并给批量评测 runner 构造 ``HttpGenericRAGAdapter``。
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.http_target_parser import TARGET_PRESETS, build_header_preview
from app.core.credential_encryption import decrypt, encrypt, ensure_encryption_ready
from app.core.exceptions import (
    RagTargetInvalidError,
    RagTargetNameExistsError,
    RagTargetNotFoundError,
)
from app.core.ownership import assert_owner
from app.core.pagination import PaginationParams
from app.core.url_guard import UnsafeUrlError, assert_safe_rag_target_url_async
from app.models import RagTarget, User
from app.repositories import rag_target as repo
from app.schemas.base import Pagination
from app.schemas.rag_target import (
    RagTargetCreate,
    RagTargetPreset,
    RagTargetTestDraftRequest,
    RagTargetTestRequest,
    RagTargetTestResponse,
    RagTargetUpdate,
    TargetCapability,
)
from app.services.rag.http_generic import (
    HttpGenericRAGAdapter,
    HttpTargetError,
    HttpTargetRuntimeConfig,
)


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clean_headers(raw: dict[str, str] | None) -> dict[str, str]:
    if not raw:
        return {}
    return {str(k).strip(): str(v) for k, v in raw.items() if str(k).strip()}


def _encrypt_headers(headers: dict[str, str]) -> tuple[str | None, list[dict[str, str]]]:
    cleaned = _clean_headers(headers)
    if not cleaned:
        return None, []
    ensure_encryption_ready()
    ciphertext = encrypt(json.dumps(cleaned, ensure_ascii=False))
    return ciphertext, build_header_preview(cleaned)


def _decrypt_headers(ciphertext: str | None) -> dict[str, str]:
    if not ciphertext:
        return {}
    raw = decrypt(ciphertext)
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        return {}
    return {str(k): str(v) for k, v in parsed.items()}


async def _validate_endpoint_url(url: str) -> str:
    try:
        return await assert_safe_rag_target_url_async(url)
    except UnsafeUrlError as exc:
        raise RagTargetInvalidError(f"目标地址不安全: {exc}") from exc


def list_presets() -> list[RagTargetPreset]:
    return [RagTargetPreset(**item) for item in TARGET_PRESETS]


async def create_target(
    session: AsyncSession,
    *,
    user: User,
    payload: RagTargetCreate,
) -> RagTarget:
    safe_url = await _validate_endpoint_url(payload.endpoint_url)
    existing = await repo.get_by_user_and_name(session, user_id=user.id, name=payload.name)
    if existing is not None:
        raise RagTargetNameExistsError(details={"name": payload.name})

    encrypted_headers, preview = _encrypt_headers(payload.headers)
    target = RagTarget(
        user_id=user.id,
        name=payload.name,
        description=payload.description,
        env_tag=payload.env_tag,
        preset_type=payload.preset_type,
        endpoint_url=safe_url,
        http_method=payload.http_method,
        encrypted_headers=encrypted_headers,
        header_keys_preview=preview,
        request_template=dict(payload.request_template),
        response_format=payload.response_format,
        answer_path=payload.answer_path,
        contexts_path=payload.contexts_path,
        context_field_map=dict(payload.context_field_map),
        sse_event_filter=payload.sse_event_filter,
        timeout_seconds=payload.timeout_seconds,
        max_retries=payload.max_retries,
    )
    return await repo.add_target(session, target)


async def list_targets(
    session: AsyncSession,
    *,
    user: User,
    env_tag: str | None = None,
    params: PaginationParams,
) -> tuple[list[RagTarget], Pagination]:
    owner_filter = None if user.role == "admin" else user.id
    return await repo.list_targets(
        session,
        user_id=owner_filter,
        env_tag=env_tag,
        params=params,
    )


async def get_target(
    session: AsyncSession,
    *,
    user: User,
    target_id: uuid.UUID,
) -> RagTarget:
    target = await repo.get_target(session, target_id)
    if target is None:
        raise RagTargetNotFoundError(details={"target_id": str(target_id)})
    assert_owner(target.user_id, user)
    return target


async def update_target(
    session: AsyncSession,
    *,
    user: User,
    target_id: uuid.UUID,
    payload: RagTargetUpdate,
) -> RagTarget:
    target = await get_target(session, user=user, target_id=target_id)
    data = payload.model_dump(exclude_unset=True)

    if "name" in data and data["name"] is not None:
        new_name = str(data["name"]).strip()
        if not new_name:
            raise RagTargetInvalidError("名称不能为空")
        if new_name != target.name:
            dup = await repo.get_by_user_and_name(session, user_id=target.user_id, name=new_name)
            if dup is not None and dup.id != target.id:
                raise RagTargetNameExistsError(details={"name": new_name})
        target.name = new_name

    if "endpoint_url" in data and data["endpoint_url"] is not None:
        target.endpoint_url = await _validate_endpoint_url(str(data["endpoint_url"]))

    if "headers" in data and data["headers"] is not None:
        encrypted_headers, preview = _encrypt_headers(data["headers"])
        target.encrypted_headers = encrypted_headers
        target.header_keys_preview = preview

    for field_name in (
        "description",
        "env_tag",
        "preset_type",
        "http_method",
        "request_template",
        "response_format",
        "answer_path",
        "contexts_path",
        "context_field_map",
        "sse_event_filter",
        "timeout_seconds",
        "max_retries",
    ):
        if field_name in data:
            val = data[field_name]
            if isinstance(val, str):
                val = (
                    val.strip() or None
                    if field_name
                    in {
                        "description",
                        "contexts_path",
                        "sse_event_filter",
                    }
                    else val.strip()
                )
            setattr(target, field_name, val)

    await session.flush()
    await session.refresh(target)
    return target


async def delete_target(
    session: AsyncSession,
    *,
    user: User,
    target_id: uuid.UUID,
) -> None:
    target = await get_target(session, user=user, target_id=target_id)
    await repo.delete_target(session, target)


def build_adapter_for_target(
    target: RagTarget,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> HttpGenericRAGAdapter:
    """将持久化 ``RagTarget`` 转为内存态运行适配器（解密 Headers）。"""
    headers = _decrypt_headers(target.encrypted_headers)
    runtime_cfg = HttpTargetRuntimeConfig(
        endpoint_url=target.endpoint_url,
        http_method=target.http_method,
        headers=headers,
        request_template=dict(target.request_template or {}),
        response_format=target.response_format,
        answer_path=target.answer_path,
        contexts_path=target.contexts_path,
        context_field_map=dict(target.context_field_map or {}),
        sse_event_filter=target.sse_event_filter,
        timeout_seconds=float(target.timeout_seconds),
        max_retries=int(target.max_retries),
        target_id=str(target.id),
        target_name=target.name,
        preset_type=target.preset_type,
    )
    return HttpGenericRAGAdapter(runtime_cfg, transport=transport)


async def _execute_probe(
    adapter: HttpGenericRAGAdapter,
    *,
    query: str,
    top_k: int,
    fallback_capability: TargetCapability = "unknown",
) -> RagTargetTestResponse:
    started = time.perf_counter()
    try:
        result = await adapter.query(query, config={"top_k": top_k})
        contexts = [
            {
                "document_id": ctx.document_id,
                "chunk_id": ctx.chunk_id,
                "title": ctx.title,
                "content": ctx.content,
                "score": ctx.score,
                "rank": ctx.rank,
            }
            for ctx in result.contexts
        ]
        capability: TargetCapability = "graybox" if contexts else "blackbox"
        return RagTargetTestResponse(
            ok=True,
            detected_capability=capability,
            latency_ms=result.latency_ms,
            http_status=adapter.last_http_status,
            answer=result.answer,
            contexts=contexts,
            context_count=len(contexts),
            raw_preview=result.raw,
            error_message=None,
        )
    except HttpTargetError as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        return RagTargetTestResponse(
            ok=False,
            detected_capability=fallback_capability,
            latency_ms=latency_ms,
            http_status=exc.http_status or adapter.last_http_status,
            answer=None,
            contexts=[],
            context_count=0,
            raw_preview=exc.raw_preview
            if exc.raw_preview is not None
            else adapter.last_raw_preview,
            error_message=str(exc)[:1000],
        )
    finally:
        await adapter.aclose()


async def test_draft(
    payload: RagTargetTestDraftRequest,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> RagTargetTestResponse:
    """保存前试跑：校验 URL 后即时探测黑盒/灰盒能力，不落库。"""
    safe_url = await _validate_endpoint_url(payload.endpoint_url)
    runtime_cfg = HttpTargetRuntimeConfig(
        endpoint_url=safe_url,
        http_method=payload.http_method,
        headers=_clean_headers(payload.headers),
        request_template=dict(payload.request_template),
        response_format=payload.response_format,
        answer_path=payload.answer_path,
        contexts_path=payload.contexts_path,
        context_field_map=dict(payload.context_field_map),
        sse_event_filter=payload.sse_event_filter,
        timeout_seconds=float(payload.timeout_seconds),
        max_retries=0,
    )
    adapter = HttpGenericRAGAdapter(runtime_cfg, transport=transport)
    return await _execute_probe(adapter, query=payload.query, top_k=payload.top_k)


async def test_saved_target(
    session: AsyncSession,
    *,
    user: User,
    target_id: uuid.UUID,
    payload: RagTargetTestRequest,
    transport: httpx.AsyncBaseTransport | None = None,
) -> RagTargetTestResponse:
    """对已保存的 Target 试跑单题，并更新 ``detected_capability`` 与最近探测状态。"""
    target = await get_target(session, user=user, target_id=target_id)
    adapter = build_adapter_for_target(target, transport=transport)
    if target.detected_capability == "graybox":
        fallback_cap: TargetCapability = "graybox"
    elif target.detected_capability == "blackbox":
        fallback_cap = "blackbox"
    else:
        fallback_cap = "unknown"
    res = await _execute_probe(
        adapter,
        query=payload.query,
        top_k=payload.top_k,
        fallback_capability=fallback_cap,
    )
    target.last_tested_at = _now_naive()
    target.last_test_status = "ok" if res.ok else "failed"
    target.last_test_error = res.error_message
    if res.ok:
        target.detected_capability = res.detected_capability
    await session.flush()
    await session.refresh(target)
    return res


__all__ = [
    "build_adapter_for_target",
    "create_target",
    "delete_target",
    "get_target",
    "list_presets",
    "list_targets",
    "test_draft",
    "test_saved_target",
    "update_target",
]
