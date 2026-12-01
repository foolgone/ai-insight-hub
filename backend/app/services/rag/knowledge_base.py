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
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FrameworkErrorCode
from app.core.exceptions import AIInsightHubException, DataSourceNotFoundError
from app.core.ownership import assert_owner
from app.core.tenancy import require_tenant, tenant_scope
from app.models import DataSource, KnowledgeBase, User
from app.ports.rag import RAGResult, RetrievedContext
from app.repositories import knowledge_base as knowledge_repo
from app.services import embedding_service

NO_MATCH_ANSWER = "知识库中暂未检索到与该问题相关的标准答案，建议转人工客服核实。"


class KnowledgeBaseRAGAdapter:
    """基于本平台 PostgreSQL pgvector + pg_trgm 知识库的 RAG 适配器。"""

    name = "knowledge_base"
    configured = True

    def __init__(
        self,
        *,
        session: AsyncSession | None = None,
        user: User | None = None,
    ) -> None:
        self._session = session
        self._user = user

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
            require_tenant(datasource, user, DataSourceNotFoundError)
            assert_owner(datasource.user_id, user)
            return datasource.id

        # 未显式指定时：优先选当前租户/用户下拥有启用知识的最近数据源
        scoped_tenant = tenant_scope(user)
        kb_stmt = (
            select(DataSource.id)
            .join(KnowledgeBase, KnowledgeBase.datasource_id == DataSource.id)
            .where(
                DataSource.deleted_at.is_(None),
                KnowledgeBase.status == "active",
            )
            .group_by(DataSource.id, DataSource.created_at)
            .order_by(func.count(KnowledgeBase.id).desc(), DataSource.created_at.desc())
            .limit(1)
        )
        if scoped_tenant is not None:
            kb_stmt = kb_stmt.where(DataSource.tenant_id == scoped_tenant)
        if user.role != "platform_admin":
            kb_stmt = kb_stmt.where(DataSource.user_id == user.id)
        ds_id_found = await session.scalar(kb_stmt)
        if ds_id_found is not None:
            return ds_id_found

        # 退化：选最近一个未删除数据源
        fallback_stmt = (
            select(DataSource.id)
            .where(DataSource.deleted_at.is_(None))
            .order_by(DataSource.created_at.desc())
            .limit(1)
        )
        if scoped_tenant is not None:
            fallback_stmt = fallback_stmt.where(DataSource.tenant_id == scoped_tenant)
        if user.role != "platform_admin":
            fallback_stmt = fallback_stmt.where(DataSource.user_id == user.id)
        fallback_id = await session.scalar(fallback_stmt)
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
    ) -> tuple[uuid.UUID, tuple[RetrievedContext, ...], list[str], bool, int]:
        session, user = self._require_context()
        datasource_id = await self._resolve_datasource_id(session, user, config)
        top_k = max(1, min(50, int((config or {}).get("top_k") or 5)))
        threshold = float((config or {}).get("threshold") or 0.0)

        query_vector: list[float] | None = None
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
                    },
                )
            )
            if faq.answer:
                answers.append(faq.answer.strip())

        return datasource_id, tuple(contexts), answers, query_vector is not None, top_k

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

    async def retrieve(self, query: str, *, config: Mapping[str, Any] | None = None) -> RAGResult:
        started = time.perf_counter()
        datasource_id, contexts, _answers, used_vector, top_k = await self._search(query, config)
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        return RAGResult(
            query=query,
            mode="retrieve",
            contexts=contexts,
            latency_ms=latency_ms,
            context_source="hybrid_search",
            retrieval_config={
                "top_k": top_k,
                "datasource_id": str(datasource_id),
                "hybrid_vector": used_vector,
            },
            raw={
                "datasource_id": str(datasource_id),
                "hybrid_vector": used_vector,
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
        datasource_id, contexts, answers, used_vector, top_k = await self._search(query, config)
        answer = self._synthesize_answer(answers)
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        return RAGResult(
            query=query,
            mode="query",
            contexts=contexts,
            latency_ms=latency_ms,
            context_source="agent_chat",
            answer=answer,
            model_config={
                "engine": "platform_pgvector_kb",
                "hybrid_vector": used_vector,
            },
            retrieval_config={
                "top_k": top_k,
                "datasource_id": str(datasource_id),
                "hybrid_vector": used_vector,
            },
            prompt_snapshot={"mode": "grounded_kb_synthesis"},
            raw={
                "datasource_id": str(datasource_id),
                "hybrid_vector": used_vector,
                "answer": answer,
                "count": len(contexts),
            },
            missing=("token_usage",),
        )

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        return None


__all__ = ["KnowledgeBaseRAGAdapter", "NO_MATCH_ANSWER"]
