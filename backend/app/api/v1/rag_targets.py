"""第三方 RAG 被测目标 API（Phase 4 1A）。

- ``GET /rag/targets/presets``：预设协议模板列表；
- ``GET/POST /rag/targets``：列表与新建（Header Fernet 加密，返回脱敏预览）；
- ``GET/PUT/DELETE /rag/targets/{target_id}``：详情、更新、删除；
- ``POST /rag/targets/test-draft``：保存前试跑定性（黑盒/灰盒）；
- ``POST /rag/targets/{target_id}/test``：已保存目标试跑单题并刷新探测状态。
"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import pagination_params, require_roles, require_scopes
from app.core.database import get_db
from app.core.pagination import PaginationParams
from app.models import RagTarget, User
from app.schemas.base import Page
from app.schemas.rag_target import (
    HeaderPreviewItem,
    RagTargetCreate,
    RagTargetListItem,
    RagTargetPreset,
    RagTargetRead,
    RagTargetTestDraftRequest,
    RagTargetTestRequest,
    RagTargetTestResponse,
    RagTargetUpdate,
)
from app.services import rag_target_service as service

router = APIRouter()

READ_ROLES = ("admin", "user", "viewer")
WRITE_ROLES = ("admin", "user")


def _to_read(target: RagTarget) -> RagTargetRead:
    previews = [
        HeaderPreviewItem(key=str(item.get("key") or ""), masked=str(item.get("masked") or "****"))
        for item in (target.header_keys_preview or [])
        if isinstance(item, dict)
    ]
    return RagTargetRead(
        id=target.id,
        name=target.name,
        description=target.description,
        env_tag=target.env_tag,  # type: ignore[arg-type]
        preset_type=target.preset_type,  # type: ignore[arg-type]
        endpoint_url=target.endpoint_url,
        http_method=target.http_method,  # type: ignore[arg-type]
        header_keys_preview=previews,
        request_template=dict(target.request_template or {}),
        response_format=target.response_format,  # type: ignore[arg-type]
        answer_path=target.answer_path,
        contexts_path=target.contexts_path,
        context_field_map=dict(target.context_field_map or {}),
        sse_event_filter=target.sse_event_filter,
        timeout_seconds=float(target.timeout_seconds),
        max_retries=int(target.max_retries),
        detected_capability=target.detected_capability,  # type: ignore[arg-type]
        last_tested_at=target.last_tested_at,
        last_test_status=target.last_test_status,
        last_test_error=target.last_test_error,
        created_at=target.created_at,
        updated_at=target.updated_at,
    )


def _to_list_item(target: RagTarget) -> RagTargetListItem:
    return RagTargetListItem(
        id=target.id,
        name=target.name,
        description=target.description,
        env_tag=target.env_tag,  # type: ignore[arg-type]
        preset_type=target.preset_type,  # type: ignore[arg-type]
        endpoint_url=target.endpoint_url,
        response_format=target.response_format,  # type: ignore[arg-type]
        detected_capability=target.detected_capability,  # type: ignore[arg-type]
        last_tested_at=target.last_tested_at,
        last_test_status=target.last_test_status,
        created_at=target.created_at,
    )


@router.get(
    "/presets",
    response_model=list[RagTargetPreset],
    response_model_by_alias=False,
    summary="获取预设接入模板列表",
)
async def get_target_presets(
    _user: User = Depends(require_roles(*READ_ROLES)),
) -> list[RagTargetPreset]:
    return service.list_presets()


@router.post(
    "/test-draft",
    response_model=RagTargetTestResponse,
    response_model_by_alias=False,
    summary="保存前试跑探测（黑盒/灰盒定性）",
)
async def test_target_draft(
    payload: RagTargetTestDraftRequest,
    _user: User = Depends(require_roles(*WRITE_ROLES)),
) -> RagTargetTestResponse:
    return await service.test_draft(payload)


@router.get(
    "",
    response_model=Page[RagTargetListItem],
    response_model_by_alias=False,
    summary="查询被测目标列表",
)
async def list_rag_targets(
    env_tag: str | None = Query(default=None),
    params: PaginationParams = Depends(pagination_params),
    current_user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Page[RagTargetListItem]:
    items, pagination = await service.list_targets(
        session,
        user=current_user,
        env_tag=env_tag,
        params=params,
    )
    return Page(items=[_to_list_item(item) for item in items], pagination=pagination)


@router.post(
    "",
    response_model=RagTargetRead,
    response_model_by_alias=False,
    status_code=status.HTTP_201_CREATED,
    summary="创建第三方 RAG 被测目标",
)
async def create_rag_target(
    payload: RagTargetCreate,
    current_user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagTargetRead:
    target = await service.create_target(session, user=current_user, payload=payload)
    await session.commit()
    return _to_read(target)


@router.get(
    "/{target_id}",
    response_model=RagTargetRead,
    response_model_by_alias=False,
    summary="获取被测目标详情",
)
async def get_rag_target(
    target_id: uuid.UUID,
    current_user: User = Depends(require_scopes("rag:read", roles=READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagTargetRead:
    target = await service.get_target(session, user=current_user, target_id=target_id)
    return _to_read(target)


@router.put(
    "/{target_id}",
    response_model=RagTargetRead,
    response_model_by_alias=False,
    summary="更新被测目标配置",
)
async def update_rag_target(
    target_id: uuid.UUID,
    payload: RagTargetUpdate,
    current_user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagTargetRead:
    target = await service.update_target(
        session, user=current_user, target_id=target_id, payload=payload
    )
    await session.commit()
    return _to_read(target)


@router.delete(
    "/{target_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除被测目标",
)
async def delete_rag_target(
    target_id: uuid.UUID,
    current_user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Response:
    await service.delete_target(session, user=current_user, target_id=target_id)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/{target_id}/test",
    response_model=RagTargetTestResponse,
    response_model_by_alias=False,
    summary="试跑已保存目标并刷新黑盒/灰盒探测状态",
)
async def test_rag_target(
    target_id: uuid.UUID,
    payload: RagTargetTestRequest,
    current_user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> RagTargetTestResponse:
    res = await service.test_saved_target(
        session, user=current_user, target_id=target_id, payload=payload
    )
    await session.commit()
    return res
