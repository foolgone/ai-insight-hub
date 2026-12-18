"""平台可配置交互式 Copilot 服务层（Phase 5A）。"""
from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.copilot_agent import CopilotAgent
from app.core.database import SessionLocal
from app.core.errors import FrameworkErrorCode
from app.core.exceptions import (
    AIInsightHubException,
    DataSourceNotFoundError,
    PermissionDeniedError,
    RagEvaluationNotFoundError,
)
from app.models import DataSource, RagEvaluationRun, User
from app.ports.copilot import CopilotToolPort
from app.repositories import copilot as copilot_repo
from app.repositories import datasource as ds_repo
from app.repositories import rag_evaluation as eval_repo
from app.schemas.copilot import (
    CopilotActionConfirmIn,
    CopilotConfigIn,
    CopilotConfigOut,
    CopilotMessageIn,
    CopilotMessageOut,
    CopilotMode,
    CopilotSessionOut,
    ScopeType,
)
from app.services.copilot.action_executor import ActionExecutionOutcome, execute_action_card
from app.services.copilot.cleaning_tools import CleaningToolAdapter
from app.services.copilot.defaults import (
    build_cleaning_system_prompt,
    build_rag_eval_system_prompt,
    default_config,
    merge_config,
    module_key_for_scope,
)
from app.services.copilot.rag_eval_tools import RagEvalToolAdapter, _detect_epistemic_boundary
from app.services.credential_service import credential_service


def _sse_frame(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


class CopilotService:
    """管理 Copilot 模块配置、对象作用域会话与流式推理编排。"""

    async def get_config(self, session: AsyncSession, user: User) -> CopilotConfigOut:
        row = await copilot_repo.get_config(session, user.id)
        if row is None:
            return default_config()
        return merge_config(row.modules, sample_limit=row.sample_limit, max_steps=row.max_steps)

    async def update_config(
        self, session: AsyncSession, user: User, payload: CopilotConfigIn
    ) -> CopilotConfigOut:
        current = await self.get_config(session, user)
        cleaning = payload.cleaning or current.cleaning
        rag_eval = payload.rag_evaluation or current.rag_evaluation
        sample_limit = (
            payload.sample_limit if payload.sample_limit is not None else current.sample_limit
        )
        max_steps = payload.max_steps if payload.max_steps is not None else current.max_steps
        modules_dict = {
            "cleaning": cleaning.model_dump(),
            "rag_evaluation": rag_eval.model_dump(),
        }
        row = await copilot_repo.upsert_config(
            session,
            user_id=user.id,
            modules=modules_dict,
            sample_limit=sample_limit,
            max_steps=max_steps,
        )
        return merge_config(row.modules, sample_limit=row.sample_limit, max_steps=row.max_steps)

    async def _require_datasource(
        self, session: AsyncSession, user: User, datasource_id: uuid.UUID
    ) -> DataSource:
        ds = await ds_repo.get_by_id(session, datasource_id)
        if ds is None:
            raise DataSourceNotFoundError()
        if user.role != "admin" and ds.user_id != user.id:
            raise PermissionDeniedError("无权访问该数据源")
        return ds

    async def _require_run(
        self, session: AsyncSession, user: User, run_id: uuid.UUID
    ) -> RagEvaluationRun:
        run = await eval_repo.get_run(session, run_id)
        if run is None:
            raise RagEvaluationNotFoundError()
        if user.role != "admin" and run.user_id != user.id:
            raise RagEvaluationNotFoundError()
        return run

    async def _resolve_scope(
        self,
        session: AsyncSession,
        user: User,
        *,
        scope_type: ScopeType,
        scope_id: uuid.UUID,
        compare_run_id: uuid.UUID | None = None,
        mode: CopilotMode = "readonly",
        allow_playground_probe: bool = True,
    ) -> tuple[dict[str, Any], str, str]:
        """校验归属并返回 (context_summary, system_prompt, session_title)。"""
        if scope_type == "cleaning_datasource":
            ds = await self._require_datasource(session, user, scope_id)
            ctx: dict[str, Any] = {
                "scope_type": scope_type,
                "datasource_id": str(ds.id),
                "datasource_name": ds.name,
            }
            prompt = build_cleaning_system_prompt(
                datasource_name=ds.name, datasource_id=str(ds.id), mode=mode
            )
            return ctx, prompt, f"数据清洗 · {ds.name}"

        run = await self._require_run(session, user, scope_id)
        results = await eval_repo.results_for_run(session, run.id)
        boundary, _ = _detect_epistemic_boundary(run, results)
        compare_label = None
        if compare_run_id:
            comp = await eval_repo.get_run(session, compare_run_id)
            if comp and (user.role == "admin" or comp.user_id == user.id):
                compare_label = str(comp.id)[:8]
        ctx = {
            "scope_type": scope_type,
            "run_id": str(run.id),
            "dataset_name": run.dataset_name,
            "execution_mode": run.execution_mode,
            "epistemic_boundary": boundary,
            "compare_run_id": str(compare_run_id) if compare_label else None,
        }
        prompt = build_rag_eval_system_prompt(
            dataset_name=run.dataset_name,
            run_id=str(run.id),
            epistemic_boundary=boundary,
            mode=mode,
            allow_playground_probe=allow_playground_probe,
        )
        return ctx, prompt, f"RAG 评测 · {run.dataset_name}"

    async def get_session_view(
        self,
        session: AsyncSession,
        user: User,
        *,
        scope_type: ScopeType,
        scope_id: uuid.UUID,
        compare_run_id: uuid.UUID | None = None,
    ) -> CopilotSessionOut:
        cfg = await self.get_config(session, user)
        mod_key = module_key_for_scope(scope_type)
        mod_cfg = cfg.cleaning if mod_key == "cleaning" else cfg.rag_evaluation

        ctx_summary, _prompt, _title = await self._resolve_scope(
            session, user, scope_type=scope_type, scope_id=scope_id, compare_run_id=compare_run_id
        )
        sess_row = await copilot_repo.get_session_by_scope(
            session, user_id=user.id, scope_type=scope_type, scope_id=scope_id
        )
        msgs: list[CopilotMessageOut] = []
        if sess_row is not None:
            raw_msgs = await copilot_repo.list_messages(session, session_id=sess_row.id)
            msgs = [CopilotMessageOut.model_validate(m) for m in raw_msgs]

        return CopilotSessionOut(
            session_id=sess_row.id if sess_row else None,
            scope_type=scope_type,
            scope_id=scope_id,
            module_key=mod_key,
            enabled=mod_cfg.enabled,
            mode=mod_cfg.mode,
            allow_playground_probe=mod_cfg.allow_playground_probe,
            sample_limit=cfg.sample_limit,
            max_steps=cfg.max_steps,
            context_summary=ctx_summary,
            quick_prompts=list(mod_cfg.quick_prompts),
            messages=msgs,
        )

    async def clear_session(
        self,
        session: AsyncSession,
        user: User,
        *,
        scope_type: ScopeType,
        scope_id: uuid.UUID,
    ) -> bool:
        await self._resolve_scope(session, user, scope_type=scope_type, scope_id=scope_id)
        return await copilot_repo.delete_session_by_scope(
            session, user_id=user.id, scope_type=scope_type, scope_id=scope_id
        )

    async def prepare_stream(
        self,
        session: AsyncSession,
        user: User,
        *,
        scope_type: ScopeType,
        scope_id: uuid.UUID,
        payload: CopilotMessageIn,
    ) -> AsyncIterator[str]:
        """校验上下文、落库用户消息后返回 SSE 流式生成器。"""
        cfg = await self.get_config(session, user)
        mod_key = module_key_for_scope(scope_type)
        mod_cfg = cfg.cleaning if mod_key == "cleaning" else cfg.rag_evaluation
        if not mod_cfg.enabled:
            raise PermissionDeniedError("当前模块的 AI 助手已关闭，可在设置页重新开启")

        sample_limit = payload.sample_limit or cfg.sample_limit
        max_steps = payload.max_steps or cfg.max_steps
        effective_mode: CopilotMode = payload.mode or mod_cfg.mode
        enable_hitl_actions = effective_mode == "hitl_draft"
        effective_allow_probe = (
            payload.allow_playground_probe
            if payload.allow_playground_probe is not None
            else mod_cfg.allow_playground_probe
        )

        ctx_summary, system_prompt, title = await self._resolve_scope(
            session,
            user,
            scope_type=scope_type,
            scope_id=scope_id,
            compare_run_id=payload.compare_run_id,
            mode=effective_mode,
            allow_playground_probe=effective_allow_probe,
        )
        sess_row = await copilot_repo.get_or_create_session(
            session,
            user_id=user.id,
            scope_type=scope_type,
            scope_id=scope_id,
            title=title,
            metadata=ctx_summary,
        )
        prior = await copilot_repo.list_messages(session, session_id=sess_row.id, limit=20)
        history = [{"role": m.role, "content": m.content} for m in prior]

        user_msg = await copilot_repo.add_message(
            session, session_id=sess_row.id, role="user", content=payload.content.strip()
        )
        await session.commit()

        session_id = sess_row.id
        user_id = user.id
        user_msg_id = str(user_msg.id)
        custom_instructions = mod_cfg.custom_instructions
        compare_run_id = payload.compare_run_id

        async def _event_stream() -> AsyncIterator[str]:
            yield _sse_frame(
                "session",
                {"session_id": str(session_id), "user_message_id": user_msg_id},
            )
            async with SessionLocal() as stream_db:
                if scope_type == "cleaning_datasource":
                    ds = await ds_repo.get_by_id(stream_db, scope_id)
                    if ds is None:
                        yield _sse_frame(
                            "error", {"code": "DATASOURCE_NOT_FOUND", "message": "数据源不存在"}
                        )
                        return
                    tool_port: CopilotToolPort = CleaningToolAdapter(
                        session=stream_db,
                        datasource_id=ds.id,
                        datasource_name=ds.name,
                        sample_limit=sample_limit,
                        enable_hitl_actions=enable_hitl_actions,
                        user_id=user_id,
                    )
                else:
                    run = await eval_repo.get_run(stream_db, scope_id)
                    if run is None:
                        yield _sse_frame(
                            "error", {"code": "RAG_EVALUATION_NOT_FOUND", "message": "评测任务不存在"}
                        )
                        return
                    compare_run = (
                        await eval_repo.get_run(stream_db, compare_run_id)
                        if compare_run_id
                        else None
                    )
                    stream_user = await stream_db.get(User, user_id)
                    tool_port = RagEvalToolAdapter(
                        session=stream_db,
                        run=run,
                        compare_run=compare_run,
                        sample_limit=sample_limit,
                        enable_hitl_actions=enable_hitl_actions,
                        user=stream_user,
                        allow_playground_probe=effective_allow_probe,
                    )

                agent = CopilotAgent(tool_port=tool_port, credentials=credential_service)
                async for ev in agent.stream_turn(
                    session=stream_db,
                    user_id=user_id,
                    module_key=mod_key,
                    system_prompt=system_prompt,
                    history=history,
                    user_message=payload.content.strip(),
                    custom_instructions=custom_instructions,
                    max_steps=max_steps,
                ):
                    event_name = ev["event"]
                    data = dict(ev["data"])
                    if event_name == "done":
                        assistant_msg = await copilot_repo.add_message(
                            stream_db,
                            session_id=session_id,
                            role="assistant",
                            content=data.get("content") or "",
                            tool_calls=data.get("tool_calls") or [],
                            citations=data.get("citations") or [],
                            action_cards=data.get("action_cards") or [],
                            token_usage=data.get("token_usage") or {},
                            model=data.get("model"),
                        )
                        await stream_db.commit()
                        data["message_id"] = str(assistant_msg.id)
                    yield _sse_frame(event_name, data)

        return _event_stream()

    async def requires_llm_credential_for_action(
        self, session: AsyncSession, user: User, action_id: str
    ) -> bool:
        """仅当确认的是 query 模式评测的 rerun_badcases 时，才校验 BYOK LLM 凭据。"""
        found = await copilot_repo.find_message_by_action_id(
            session, user_id=user.id, action_id=action_id, for_update=False
        )
        if found is None:
            return False
        sess, msg, idx = found
        card = (msg.action_cards or [])[idx]
        if card.get("action_type") != "rerun_badcases":
            return False
        if sess.scope_type != "rag_run":
            return False
        run = await eval_repo.get_run(session, sess.scope_id)
        return bool(run is not None and run.execution_mode == "query")

    async def confirm_action(
        self,
        session: AsyncSession,
        user: User,
        *,
        action_id: str,
        payload: CopilotActionConfirmIn,
    ) -> ActionExecutionOutcome:
        """锁定卡片并执行唯一一次已获人工确认的动作。"""
        found = await copilot_repo.find_message_by_action_id(
            session, user_id=user.id, action_id=action_id, for_update=True
        )
        if found is None:
            raise AIInsightHubException(
                "动作卡片不存在或无权访问",
                code=FrameworkErrorCode.HTTP_ERROR,
                status_code=404,
            )
        sess, msg, idx = found
        cfg = await self.get_config(session, user)
        mod_key = module_key_for_scope(sess.scope_type)  # type: ignore[arg-type]
        mod_cfg = cfg.cleaning if mod_key == "cleaning" else cfg.rag_evaluation
        if not mod_cfg.enabled:
            raise PermissionDeniedError("当前模块的 AI 助手已关闭，无法执行动作")

        await self._resolve_scope(
            session,
            user,
            scope_type=sess.scope_type,  # type: ignore[arg-type]
            scope_id=sess.scope_id,
        )

        cards = list(msg.action_cards or [])
        card = dict(cards[idx])
        if card.get("status") != "pending":
            raise AIInsightHubException(
                "该动作卡片已处理，不可重复执行",
                code=FrameworkErrorCode.BAD_REQUEST,
                status_code=409,
            )

        outcome = await execute_action_card(
            session,
            user=user,
            scope_session=sess,
            card=card,
            payload_override=payload.payload_override,
        )
        cards[idx] = outcome.card
        await copilot_repo.update_message_action_cards(session, msg, cards)
        return outcome

    async def cancel_action(
        self,
        session: AsyncSession,
        user: User,
        *,
        action_id: str,
    ) -> dict[str, Any]:
        """取消待确认动作卡片（标记 cancelled，不产生写操作）。"""
        found = await copilot_repo.find_message_by_action_id(
            session, user_id=user.id, action_id=action_id, for_update=True
        )
        if found is None:
            raise AIInsightHubException(
                "动作卡片不存在或无权访问",
                code=FrameworkErrorCode.HTTP_ERROR,
                status_code=404,
            )
        sess, msg, idx = found
        await self._resolve_scope(
            session,
            user,
            scope_type=sess.scope_type,  # type: ignore[arg-type]
            scope_id=sess.scope_id,
        )
        cards = list(msg.action_cards or [])
        card = dict(cards[idx])
        if card.get("status") != "pending":
            raise AIInsightHubException(
                "该动作卡片已处理，不可取消",
                code=FrameworkErrorCode.BAD_REQUEST,
                status_code=409,
            )
        card["status"] = "cancelled"
        cards[idx] = card
        await copilot_repo.update_message_action_cards(session, msg, cards)
        return card


copilot_service = CopilotService()

__all__ = ["CopilotService", "copilot_service"]
