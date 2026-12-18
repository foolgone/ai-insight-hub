"""平台可配置交互式 Copilot 路由（Phase 5A）。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Body, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_llm_credential, require_roles
from app.composition import enqueue
from app.core.database import get_db
from app.models import User
from app.schemas.copilot import (
    CopilotActionCardOut,
    CopilotActionConfirmIn,
    CopilotConfigIn,
    CopilotConfigOut,
    CopilotMessageIn,
    CopilotSessionOut,
    ScopeType,
)
from app.services.copilot import copilot_service

router = APIRouter()

READ_ROLES = ("admin", "user", "viewer")
WRITE_ROLES = ("admin", "user")


@router.get(
    "/config",
    response_model=CopilotConfigOut,
    response_model_by_alias=False,
    summary="获取当前用户的 AI 助手配置",
)
async def get_copilot_config(
    user: User = Depends(require_roles(*READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> CopilotConfigOut:
    return await copilot_service.get_config(session, user)


@router.put(
    "/config",
    response_model=CopilotConfigOut,
    response_model_by_alias=False,
    summary="更新当前用户的 AI 助手配置",
)
async def update_copilot_config(
    payload: CopilotConfigIn,
    user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> CopilotConfigOut:
    return await copilot_service.update_config(session, user, payload)


@router.get(
    "/sessions/{scope_type}/{scope_id}",
    response_model=CopilotSessionOut,
    response_model_by_alias=False,
    summary="查询绑定业务对象的独立 Copilot 对话历史与上下文摘要",
)
async def get_copilot_session(
    scope_type: ScopeType,
    scope_id: uuid.UUID,
    compare_run_id: uuid.UUID | None = Query(None, description="可选对比基线 Run ID"),
    user: User = Depends(require_roles(*READ_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> CopilotSessionOut:
    return await copilot_service.get_session_view(
        session,
        user,
        scope_type=scope_type,
        scope_id=scope_id,
        compare_run_id=compare_run_id,
    )


@router.delete(
    "/sessions/{scope_type}/{scope_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="清空指定业务对象的 Copilot 对话历史",
)
async def delete_copilot_session(
    scope_type: ScopeType,
    scope_id: uuid.UUID,
    user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> Response:
    await copilot_service.clear_session(session, user, scope_type=scope_type, scope_id=scope_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/sessions/{scope_type}/{scope_id}/messages",
    summary="向 Copilot 发送消息（SSE 流式推送工具步骤、正文增量与可点击证据）",
)
async def stream_copilot_message(
    scope_type: ScopeType,
    scope_id: uuid.UUID,
    payload: CopilotMessageIn,
    user: User = Depends(require_roles(*WRITE_ROLES)),
    _cred_user: User = Depends(require_llm_credential),
    session: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    event_stream = await copilot_service.prepare_stream(
        session,
        user,
        scope_type=scope_type,
        scope_id=scope_id,
        payload=payload,
    )
    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/actions/{action_id}/confirm",
    response_model=CopilotActionCardOut,
    response_model_by_alias=False,
    summary="确认并执行 HITL 动作卡片（支持提交前微调参数）",
)
async def confirm_copilot_action(
    action_id: str,
    payload: CopilotActionConfirmIn = Body(default_factory=CopilotActionConfirmIn),
    user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> CopilotActionCardOut:
    if await copilot_service.requires_llm_credential_for_action(session, user, action_id):
        await require_llm_credential(user=user, session=session)
    outcome = await copilot_service.confirm_action(
        session, user, action_id=action_id, payload=payload
    )
    if outcome.dispatch_rag_eval is not None:
        run, task = outcome.dispatch_rag_eval
        await enqueue.commit_and_dispatch(
            session,
            task,
            enqueue.enqueue_rag_evaluation,
            dispatch_id=str(run.id),
            extra_targets=(run,),
        )
    else:
        await session.commit()
    return CopilotActionCardOut.model_validate(outcome.card)


@router.post(
    "/actions/{action_id}/cancel",
    response_model=CopilotActionCardOut,
    response_model_by_alias=False,
    summary="取消待确认的 HITL 动作卡片",
)
async def cancel_copilot_action(
    action_id: str,
    user: User = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> CopilotActionCardOut:
    card = await copilot_service.cancel_action(session, user, action_id=action_id)
    await session.commit()
    return CopilotActionCardOut.model_validate(card)


__all__ = ["router"]
