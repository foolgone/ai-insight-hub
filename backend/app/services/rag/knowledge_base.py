"""平台内置 pgvector 知识库 RAG 适配器（路线 B-3）。

直接复用平台自建 ``knowledge_base`` 表与 ``pgvector + pg_trgm`` 混合检索，
无需外部 WeKnora 凭据即可对本平台知识库执行真实端到端 RAG 回归评测。
"""
from __future__ import annotations

import time
import uuid
from collections.abc import Mapping
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FrameworkErrorCode
from app.core.exceptions import (
    AIInsightHubException,
    DataSourceNotFoundError,
    LLMCredentialInvalidError,
    LLMCredentialNotConfiguredError,
)
from app.core.llm import LLMClient
from app.core.ownership import assert_owner
from app.models import DataSource, User
from app.ports.rag import RAGResult, RetrievedContext
from app.repositories import datasource as datasource_repo
from app.repositories import knowledge_base as knowledge_repo
from app.services import embedding_service
from app.services.credential_service import credential_service

NO_MATCH_ANSWER = "知识库中暂未检索到与该问题相关的标准答案，建议转人工客服核实。"

PROMPT_TEMPLATES: dict[str, str] = {
    "strict_grounded": (
        "你是严谨的企业知识库问答助手。请严格只依据下方【参考资料】回答用户问题：\n"
        "1. 答案中的每个事实都必须有参考资料支持，禁止任何猜测或补充外部常识；\n"
        f"2. 若参考资料不足以回答该问题，请直接输出：{NO_MATCH_ANSWER}"
    ),
    "concise_cs": (
        "你是专业客服助手。请基于下方【参考资料】用简明、礼貌、可直接发送给客户的口吻回答问题；\n" f"不要超出参考资料范围。若无相关内容，请回复：{NO_MATCH_ANSWER}"
    ),
}


class KnowledgeBaseRAGAdapter:
    """基于本平台 PostgreSQL pgvector + pg_trgm 知识库的 RAG 适配器。"""

    name = "knowledge_base"
    configured = True

    def __init__(
        self,
        *,
        session: AsyncSession | None = None,
        user: User | None = None,
        llm: Any = None,
    ) -> None:
        self._session = session
        self._user = user
        self._llm = llm

    def bind_context(self, *, session: AsyncSession, user: User) -> None:
        """在执行查询前注入数据库会话与用户上下文（不改变 build_adapter 签名）。"""
        self._session = session
        self._user = user

    def _require_context(self) -> tuple[AsyncSession, User]:
        if self._session is None or self._user is None:
            raise AIInsightHubException(
                "平台知识库适配器缺少数据库会话或用户上下文",
                code=FrameworkErrorCode.BAD_REQUEST,
                status_code=400,
                details={"adapter": self.name},
            )
        return self._session, self._user

    async def _resolve_datasource_id(
        self,
        session: AsyncSession,
        user: User,
        config: Mapping[str, Any] | None,
    ) -> uuid.UUID:
        raw_ds = (config or {}).get("datasource_id")
        if raw_ds:
            try:
                ds_id = uuid.UUID(str(raw_ds))
            except ValueError as exc:
                raise AIInsightHubException(
                    "datasource_id 格式不正确",
                    code=FrameworkErrorCode.BAD_REQUEST,
                    status_code=400,
                    details={"datasource_id": str(raw_ds)},
                ) from exc
            datasource = await session.get(DataSource, ds_id)
            if datasource is None or datasource.deleted_at is not None:
                raise DataSourceNotFoundError(details={"datasource_id": str(ds_id)})
            assert_owner(datasource.user_id, user)
            return datasource.id

        # 未显式指定时：优先选当前用户下拥有启用知识的最近数据源
        ds_id_found = await datasource_repo.find_preferred_kb_datasource_id(session, user=user)
        if ds_id_found is not None:
            return ds_id_found

        # 退化：选最近一个未删除数据源
        fallback_id = await datasource_repo.find_latest_active_id(session, user=user)
        if fallback_id is not None:
            return fallback_id

        raise AIInsightHubException(
            "未找到可用的平台知识库数据源，请先创建数据源并提取/录入知识库条目",
            code=FrameworkErrorCode.BAD_REQUEST,
            status_code=400,
            details={"adapter": self.name},
        )

    async def _search(
        self, query: str, config: Mapping[str, Any] | None
    ) -> tuple[uuid.UUID, tuple[RetrievedContext, ...], list[str], bool, int, dict[str, Any]]:
        session, user = self._require_context()
        cfg = config or {}
        datasource_id = await self._resolve_datasource_id(session, user, cfg)
        top_k = max(1, min(50, int(cfg.get("top_k") or 5)))
        raw_threshold = (
            cfg.get("score_threshold")
            if cfg.get("score_threshold") is not None
            else cfg.get("threshold")
        )
        threshold = max(0.0, min(1.0, float(raw_threshold or 0.0)))
        retrieval_mode = str(cfg.get("retrieval_mode") or "hybrid")
        if retrieval_mode not in ("hybrid", "vector", "keyword"):
            retrieval_mode = "hybrid"
        raw_alpha = cfg.get("hybrid_alpha")
        hybrid_alpha = max(0.0, min(1.0, float(0.6 if raw_alpha is None else raw_alpha)))

        query_vector: list[float] | None = None
        if retrieval_mode != "keyword":
            try:
                vectors = await embedding_service.encode_texts([query])
                query_vector = vectors[0] if vectors else None
            except Exception as exc:  # noqa: BLE001 - 向量不可用时降级 pg_trgm
                logger.warning("knowledge_base rag adapter falls back to trigram: {}", exc)

        rows = await knowledge_repo.search(
            session,
            datasource_id,
            query=query,
            query_vector=query_vector,
            limit=top_k,
            retrieval_mode=retrieval_mode,
            hybrid_alpha=hybrid_alpha,
        )

        contexts: list[RetrievedContext] = []
        answers: list[str] = []
        for rank, (faq, similarity) in enumerate(rows, start=1):
            score = round(float(similarity or 0.0), 4)
            if score < threshold:
                continue
            contexts.append(
                RetrievedContext(
                    content=f"问题：{faq.question}\n答案：{faq.answer}",
                    document_id=str(faq.id),
                    chunk_id=str(faq.id),
                    title=faq.question,
                    score=score,
                    rank=rank,
                    metadata={
                        "category": faq.category,
                        "datasource_id": str(datasource_id),
                        "hybrid_vector": query_vector is not None,
                        "retrieval_mode": retrieval_mode,
                    },
                )
            )
            if faq.answer:
                answers.append(faq.answer.strip())

        effective_params = {
            "top_k": top_k,
            "datasource_id": str(datasource_id),
            "hybrid_vector": query_vector is not None,
            "retrieval_mode": retrieval_mode,
            "hybrid_alpha": hybrid_alpha,
            "score_threshold": threshold,
        }
        return (
            datasource_id,
            tuple(contexts),
            answers,
            query_vector is not None,
            top_k,
            effective_params,
        )

    @staticmethod
    def _synthesize_answer(answers: list[str]) -> str:
        if not answers:
            return NO_MATCH_ANSWER
        if len(answers) == 1:
            return answers[0]
        # 仅保留去重后的前 2 条最相关知识答案，确保回答严格忠实于检索片段
        unique: list[str] = []
        for item in answers:
            if item and item not in unique:
                unique.append(item)
            if len(unique) >= 2:
                break
        return "\n".join(unique) if unique else NO_MATCH_ANSWER

    async def _synthesize_with_llm(
        self,
        query: str,
        contexts: tuple[RetrievedContext, ...],
        config: Mapping[str, Any] | None,
    ) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, int] | None]:
        cfg = config or {}
        raw_temp = cfg.get("temperature")
        temperature = max(0.0, min(1.0, float(0.1 if raw_temp is None else raw_temp)))
        prompt_template = str(cfg.get("prompt_template") or "strict_grounded")
        custom_prompt = str(cfg.get("system_prompt") or "").strip()
        system_prompt = (
            custom_prompt
            if prompt_template == "custom" and custom_prompt
            else PROMPT_TEMPLATES.get(prompt_template, PROMPT_TEMPLATES["strict_grounded"])
        )
        prompt_snapshot = {
            "mode": "llm_synthesis",
            "prompt_template": prompt_template,
            "system_prompt": system_prompt,
            "temperature": temperature,
        }
        if not contexts:
            return (
                NO_MATCH_ANSWER,
                {"engine": "llm_synthesis", "skipped_llm": "no_contexts"},
                prompt_snapshot,
                None,
            )

        context_block = "\n\n".join(
            f"[资料 {ctx.rank}] (相似度 {ctx.score:.3f})\n{ctx.content}" for ctx in contexts
        )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"【参考资料】\n{context_block}\n\n【用户问题】\n{query}"},
        ]

        if self._llm is not None:
            response = await self._llm.chat(messages, temperature=temperature)
            answer = (response.content or "").strip() or NO_MATCH_ANSWER
            usage = {
                "input": int(getattr(response.usage, "input_tokens", 0)),
                "output": int(getattr(response.usage, "output_tokens", 0)),
            }
            return (
                answer,
                {
                    "engine": "llm_synthesis",
                    "model": getattr(response, "model", None) or getattr(self._llm, "model", None),
                    "temperature": temperature,
                },
                prompt_snapshot,
                usage,
            )

        session, user = self._require_context()
        cred = await credential_service.resolve_api_key(session, user.id)
        if cred is None:
            raise LLMCredentialNotConfiguredError()
        if cred.status != "active":
            raise LLMCredentialInvalidError()

        async with LLMClient(
            api_key=cred.api_key,
            base_url=getattr(cred, "base_url", None),
            model=getattr(cred, "model", None),
        ) as client:
            response = await client.chat(messages, temperature=temperature)
        answer = (response.content or "").strip() or NO_MATCH_ANSWER
        usage = {
            "input": int(response.usage.input_tokens),
            "output": int(response.usage.output_tokens),
        }
        return (
            answer,
            {"engine": "llm_synthesis", "model": response.model, "temperature": temperature},
            prompt_snapshot,
            usage,
        )

    async def retrieve(self, query: str, *, config: Mapping[str, Any] | None = None) -> RAGResult:
        started = time.perf_counter()
        (
            datasource_id,
            contexts,
            _answers,
            used_vector,
            top_k,
            effective_params,
        ) = await self._search(query, config)
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        return RAGResult(
            query=query,
            mode="retrieve",
            contexts=contexts,
            latency_ms=latency_ms,
            context_source="hybrid_search",
            retrieval_config=effective_params,
            raw={
                "datasource_id": str(datasource_id),
                "hybrid_vector": used_vector,
                "retrieval_mode": effective_params["retrieval_mode"],
                "count": len(contexts),
                "items": [
                    {
                        "id": ctx.document_id,
                        "title": ctx.title,
                        "score": ctx.score,
                        "rank": ctx.rank,
                    }
                    for ctx in contexts
                ],
            },
            missing=("token_usage",),
        )

    async def query(self, query: str, *, config: Mapping[str, Any] | None = None) -> RAGResult:
        started = time.perf_counter()
        (
            datasource_id,
            contexts,
            answers,
            used_vector,
            _top_k,
            effective_params,
        ) = await self._search(query, config)
        synthesis_mode = str((config or {}).get("synthesis_mode") or "extractive")
        if synthesis_mode == "llm":
            answer, model_config, prompt_snapshot, token_usage = await self._synthesize_with_llm(
                query, contexts, config
            )
            missing: tuple[str, ...] = () if token_usage else ("token_usage",)
        else:
            answer = self._synthesize_answer(answers)
            model_config = {"engine": "platform_pgvector_kb", "hybrid_vector": used_vector}
            prompt_snapshot = {"mode": "grounded_kb_synthesis"}
            token_usage = None
            missing = ("token_usage",)
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        return RAGResult(
            query=query,
            mode="query",
            contexts=contexts,
            latency_ms=latency_ms,
            context_source="agent_chat",
            answer=answer,
            model_config=model_config,
            retrieval_config=effective_params,
            prompt_snapshot=prompt_snapshot,
            token_usage=token_usage,
            raw={
                "datasource_id": str(datasource_id),
                "hybrid_vector": used_vector,
                "retrieval_mode": effective_params["retrieval_mode"],
                "synthesis_mode": synthesis_mode,
                "answer": answer,
                "count": len(contexts),
            },
            missing=missing,
        )

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


__all__ = ["KnowledgeBaseRAGAdapter", "NO_MATCH_ANSWER", "PROMPT_TEMPLATES"]
