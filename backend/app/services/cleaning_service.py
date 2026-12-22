"""清洗编排与清洗结果服务（B-305 / B-314）。

职责：
- 重复任务护栏、创建 ``tasks`` 记录、入队 Celery、回写 ``celery_task_id``；
- ``run_clean_task``：真正执行清洗（DataCleaningAgent）→ 写 ``cleaned_data`` →
  推进 ``raw_data`` / ``datasource`` / ``task`` 状态；
- ``list_cleaned_data`` / ``get_cleaned_data``：清洗结果查询（API §6.3 / §6.4）。
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession


if TYPE_CHECKING:
    from app.agents.base import AgentResult
    from app.agents.cleaning_agent import DataCleaningAgent

from app.core.config import settings
from app.core.errors import FrameworkErrorCode
from app.core.ownership import assert_owner
from app.core.pagination import PaginationParams
from app.core.exceptions import (
    AIInsightHubException,
    CleanedDataNotFoundError,
    DataSourceNotFoundError,
    TaskAlreadyRunningError,
)
from app.application import cleaning_rules, media_pipeline, structure_service, task_control
from app.repositories import cleaned_data as cleaned_repo
from app.repositories import raw_data as raw_data_repo
from app.repositories import task as task_repo
from app.models import CleanedData, DataSource, RawData, Task, User
from app.schemas.agents.cleaning import CleaningConfig, CleaningInput, CleaningState
from app.schemas.base import Pagination
from app.schemas.cleaned_data import (
    CleanedDataBatchReviewByFilterRequest,
    CleanedDataBatchReviewRequest,
    CleanedDataReviewUpdate,
    ExportFormat,
    ExportTemplate,
)
from app.services import (
    asr_service,
    cleaned_data_export,
    media_service,
    parsers,
    storage_service,
)
from app.services.credential_service import credential_service

ACTIVE_STATUSES = ("pending", "running")
CLEAN_TASK_TYPE = "clean"
DIALOGUE_NAMESPACE = uuid.UUID("6f1a6d1e-2b7f-4c5e-9a10-3c2b1d4e5f60")
# 近似重复检测是 O(n²) 文本比较，超过该条数跳过（避免大文件把任务拖死）
NEAR_DUP_MAX_ITEMS = 2000

# 清洗状态机：6 态 + 失败，逐条记录循环（VALIDATING 后可回到下一条的 NORMALIZING）
_ALLOWED_TRANSITIONS: dict[CleaningState, set[CleaningState]] = {
    CleaningState.PENDING: {CleaningState.PARSING, CleaningState.FAILED},
    CleaningState.PARSING: {CleaningState.NORMALIZING, CleaningState.FAILED},
    CleaningState.NORMALIZING: {
        CleaningState.DEDUPLICATING,
        CleaningState.VALIDATING,  # 抽取失败时跳过去重，直接进入校验
        CleaningState.FAILED,
    },
    CleaningState.DEDUPLICATING: {CleaningState.VALIDATING, CleaningState.FAILED},
    CleaningState.VALIDATING: {
        CleaningState.NORMALIZING,
        CleaningState.COMPLETED,
        CleaningState.FAILED,
    },
    CleaningState.COMPLETED: set(),
    CleaningState.FAILED: set(),
}


def _now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# --------------------------------------------------------------------------- 任务编排


async def count_pending_records(session: AsyncSession, datasource_id: uuid.UUID) -> int:
    """待清洗记录数：包含上次清洗失败的（失败文件不重新上传也应能再洗一次）。"""
    return await raw_data_repo.count_pending_or_failed(session, datasource_id)


async def ensure_no_running_task(
    session: AsyncSession,
    *,
    datasource_id: uuid.UUID,
    task_type: str = CLEAN_TASK_TYPE,
) -> None:
    """同数据源同类任务在跑 → 409 TASK_ALREADY_RUNNING。"""
    running = await task_repo.count_active_by_type(
        session,
        datasource_id=datasource_id,
        task_type=task_type,
        active_statuses=ACTIVE_STATUSES,
    )
    if running:
        raise TaskAlreadyRunningError(
            details={"datasource_id": str(datasource_id), "task_type": task_type}
        )


async def create_clean_task(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    task_name: str,
    params: dict[str, Any],
) -> Task:
    task = Task(
        task_type=CLEAN_TASK_TYPE,
        task_name=task_name,
        datasource_id=datasource_id,
        user_id=user.id,
        params=params,
        status="pending",
        progress=0,
    )
    session.add(task)
    await session.flush()
    await session.refresh(task)
    return task


def _build_agent() -> DataCleaningAgent:  # 允许测试 monkeypatch 返回替身
    from app.agents.cleaning_agent import DataCleaningAgent

    return DataCleaningAgent(credentials=credential_service)


async def _load_raw_items(session: AsyncSession, task: Task) -> list[RawData]:
    params = task.params or {}
    raw_data_id = params.get("raw_data_id")
    if raw_data_id:
        item = await session.get(RawData, uuid.UUID(str(raw_data_id)))
        return [item] if item is not None else []

    data_ids = params.get("data_ids") or []
    if data_ids:
        return await raw_data_repo.list_by_ids(session, [uuid.UUID(str(item)) for item in data_ids])

    return await raw_data_repo.list_pending_or_failed(session, task.datasource_id)


def _config_from_params(params: dict[str, Any]) -> CleaningConfig:
    raw = params.get("config") or {}
    allowed = set(CleaningConfig.model_fields)
    return CleaningConfig(**{k: v for k, v in raw.items() if k in allowed})


def _raw_text(raw: RawData) -> str:
    """取交给清洗 Agent 的文本：原文优先，其次逐行记录，最后退化为元数据 JSON。"""
    content = raw.raw_content or {}
    text = content.get("text")
    if text:
        return str(text)
    records = content.get("records")
    if records:
        return json.dumps(records, ensure_ascii=False, default=str)
    return json.dumps(content, ensure_ascii=False, default=str)


def _read_full_upload(raw: RawData) -> str | None:
    """入库文本被截断时，按 file_info.object_name 从对象存储读原文重新解析（P1-1）。"""
    file_info = raw.file_info or {}
    object_name = file_info.get("object_name")
    if not object_name:
        return None
    try:
        content = storage_service.read_upload(object_name, backend=file_info.get("storage_backend"))
        parsed = parsers.parse_upload(content, file_info.get("filename") or "upload.bin")
        return parsed.raw_text
    except Exception as exc:  # noqa: BLE001 - 存储不可用/文件缺失时回退入库文本
        logger.warning("read full upload failed raw={} error={}", raw.id, exc)
        return None


def _load_raw_text(raw: RawData) -> str:
    """优先返回完整文本：入库文本被截断时从对象存储读取（P1-1）。"""
    content = raw.raw_content or {}
    if content.get("truncated"):
        full_text = _read_full_upload(raw)
        if full_text:
            return full_text
    return _raw_text(raw)


def dialogue_uuid(raw_id: uuid.UUID, dialogue_id: str) -> uuid.UUID:
    return uuid.uuid5(DIALOGUE_NAMESPACE, f"{raw_id}:{dialogue_id}")


def _slice_text_sample(text: str, sample_limit: int) -> str:
    """抽样试跑时截断待清洗文本：JSON 数组取前 N 项，CSV 保留表头 + 前 N 行，纯文本取前 N 非空行。"""
    stripped = text.strip()
    if not stripped or sample_limit <= 0:
        return text
    if stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, list):
                return json.dumps(parsed[:sample_limit], ensure_ascii=False, default=str)
        except json.JSONDecodeError:
            pass
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return text
    has_csv_header = "," in lines[0] and len(lines) > 1
    if has_csv_header:
        return "\n".join([lines[0], *lines[1 : sample_limit + 1]])
    return "\n".join(lines[:sample_limit])


def _split_text_batches(text: str, *, max_chars: int | None = None) -> list[str]:
    """按行把原始文本切成若干批，避免单次 LLM 输出被 max_tokens 截断。

    - 未超限：原样返回单批（行为与改造前一致）；
    - 超限：按行切分，每批重复 CSV 表头（首行含逗号时视为表头），
      单行本身超过 ``max_chars`` 时硬切，宁可切碎也不丢内容。
    """
    limit = max_chars or settings.CLEAN_CHUNK_CHARS
    if limit <= 0 or len(text) <= limit:
        return [text]

    lines = text.splitlines()
    header = lines[0] if lines and "," in lines[0] else None
    body = lines[1:] if header else lines

    batches: list[str] = []
    current: list[str] = []
    size = 0

    def flush() -> None:
        nonlocal current, size
        if not current:
            return
        payload = "\n".join(current)
        batches.append(f"{header}\n{payload}" if header else payload)
        current, size = [], 0

    for line in body:
        if len(line) > limit:
            # 超长单行：先收掉已累积内容，再硬切
            flush()
            for start in range(0, len(line), limit):
                batch = line[start : start + limit]
                batches.append(f"{header}\n{batch}" if header else batch)
            continue
        if size + len(line) + 1 > limit and current:
            flush()
        current.append(line)
        size += len(line) + 1
    flush()
    return batches or [text]


# --------------------------------------------------------------------------- 状态机


def _current_state(task: Task) -> CleaningState | None:
    """从 ``current_step`` 前缀解析当前状态（兼容历史值如 ``loading_raw_data``）。"""
    prefix = (task.current_step or "").split(" ", 1)[0]
    try:
        return CleaningState(prefix)
    except ValueError:
        return None


def _advance_state(task: Task, state: CleaningState, *, detail: str | None = None) -> None:
    """推进清洗状态机；非法跳转直接抛错（防止状态回退/越级）。"""
    current = _current_state(task)
    if current is not None and state not in _ALLOWED_TRANSITIONS[current]:
        raise ValueError(f"illegal cleaning state transition: {current.value} -> {state.value}")
    task.current_step = f"{state.value} {detail}" if detail else state.value


# --------------------------------------------------------------------------- 去重


def _mark_near_duplicates(dialogues: list[dict[str, Any]], *, threshold: float) -> int:
    """标记近似重复对话（相似度 ≥ threshold），返回新增标记条数。

    策略：**保留记录、只打 ``duplicate`` 标签**——清洗阶段不删数据（宁低分不丢弃），
    下游知识提取还有一层精确去重（``knowledge_dedup.dedupe_dialogues``）。
    """
    if len(dialogues) < 2:
        return 0
    if len(dialogues) > NEAR_DUP_MAX_ITEMS:
        logger.warning(
            "skip near-duplicate detection: too many dialogues={} limit={}",
            len(dialogues),
            NEAR_DUP_MAX_ITEMS,
        )
        return 0

    from app.agents.tools import cleaning_tools

    pairs = cleaning_tools.detect_duplicates(dialogues, threshold=threshold)
    marked = 0
    for _first, duplicate in pairs:
        item = dialogues[duplicate]
        issues = item.setdefault("issues", [])
        if "duplicate" not in issues:
            issues.append("duplicate")
            marked += 1
    return marked


def _parse_timestamp(value: Any) -> datetime | None:
    """解析对话时间戳；缺失/非法返回 None（不伪造当前时间，P1-6）。"""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


async def persist_dialogues(
    session: AsyncSession,
    *,
    raw: RawData,
    result_data: dict[str, Any],
    agent_version: str,
    duration: float,
    token_usage: dict[str, int],
) -> tuple[int, float, int, int]:
    """写入 cleaned_data（幂等），返回 (新增条数, 质量分合计, 候选条数, 有分数条数)。

    ``(raw_data_id, dialogue_id)`` 唯一索引 + ``ON CONFLICT DO NOTHING``：
    同一 raw_data 重跑不会重复插入，也不会因唯一约束报错（P1-5）。
    """
    dialogues = result_data.get("dialogues") or []
    rows: list[dict[str, Any]] = []
    for index, item in enumerate(dialogues, start=1):
        dialogue_id = str(item.get("dialogue_id") or index)
        raw_order = item.get("source_order")
        source_order = (
            int(raw_order)
            if isinstance(raw_order, int) and not isinstance(raw_order, bool) and raw_order > 0
            else index
        )
        parsed_ts = _parse_timestamp(item.get("timestamp"))
        raw_score = item.get("quality_score")
        score = None if raw_score is None else min(100.0, max(0.0, float(raw_score)))
        issues = list(item.get("issues") or [])
        if parsed_ts is None and "missing_timestamp" not in issues:
            issues.append("missing_timestamp")
        rows.append(
            {
                "datasource_id": raw.datasource_id,
                "raw_data_id": raw.id,
                "dialogue_id": dialogue_uuid(raw.id, dialogue_id),
                "source_order": source_order,
                "timestamp": parsed_ts,
                "user_message": str(item.get("user_message") or ""),
                "ai_response": str(item.get("ai_response") or ""),
                "original_user_message": item.get("original_user_message"),
                "original_ai_response": item.get("original_ai_response"),
                "metadata": {
                    "agent": item.get("source") or "cleaning_agent",
                    "source": item.get("source"),
                    "source_dialogue_id": dialogue_id,
                    "source_order": source_order,
                    "speaker_pair": item.get("speaker_pair"),
                },
                "quality_score": score,
                "issues": issues,
                "agent_version": agent_version,
                "processing_duration": duration,
                "token_usage": token_usage,
            }
        )
    if not rows:
        return 0, 0.0, 0, 0

    inserted = await cleaned_repo.insert_ignore_conflicts(session, rows)
    scored = [float(score) for _, score in inserted if score is not None]
    return len(inserted), sum(scored), len(rows), len(scored)


def _mark_structure_unparsed(records: list[dict[str, Any]]) -> None:
    """结构化失败时给每条记录打标记，避免「一整段」看起来像正常结果。"""
    for record in records:
        issues = list(record.get("issues") or [])
        if "structure_unparsed" not in issues:
            issues.append("structure_unparsed")
        record["issues"] = issues


async def _execute_clean(
    task_id: uuid.UUID, session: AsyncSession, *, commit: bool
) -> dict[str, Any]:
    task = await session.get(Task, task_id)
    if task is None:
        return {"status": "missing", "task_id": str(task_id)}
    if task.status == "cancelled":
        return {"status": "cancelled", "task_id": str(task_id)}
    if task.status == "completed":
        # acks_late 重投递：任务已完成（可能在 ack 前崩溃），直接返回避免重复处理
        return {
            **(task.result or {}),
            "status": "completed",
            "task_id": str(task_id),
            "redelivered": True,
        }

    task.status = "running"
    task.started_at = _now_naive()
    task.progress = 5
    # 重跑（历史任务已是终态）时把状态机复位，避免终态 -> PARSING 的非法跳转
    if _current_state(task) in (CleaningState.COMPLETED, CleaningState.FAILED):
        task.current_step = CleaningState.PENDING.value
    _advance_state(task, CleaningState.PARSING, detail="loading raw data")
    await session.flush()

    cleaned_total = 0
    quality_total = 0.0
    candidate_total = 0
    scored_total = 0
    asr_summary: dict[str, Any] | None = None
    # 转写完成后自动串接的切分任务（由 Celery 适配层入队）
    structure_task_ids: list[str] = []
    raw_records = 0
    failed_raw = 0
    near_duplicates = 0
    datasource: DataSource | None = None

    try:
        raw_items = await _load_raw_items(session, task)
        if not raw_items:
            raise ValueError("no raw data to clean")
        config = _config_from_params(task.params or {})
        if config.sample_limit is not None:
            raw_items = raw_items[: config.sample_limit]
        raw_records = len(raw_items)

        for index, raw in enumerate(raw_items, start=1):
            # 取消生效：每处理完一个条目检查一次数据库状态（轻量 SELECT）
            if await task_control.is_cancelled(session, task.id):
                await session.refresh(task)
                break

            content = raw.raw_content or {}
            is_media = content.get("format") == "media"
            skip_persist = False
            data: dict[str, Any] = {"dialogues": []}
            agent_version = "v1.0.0"
            duration = 0.0
            token_usage: dict[str, int] = {"input": 0, "output": 0}

            if is_media:
                asr = content.get("asr") or {}
                if asr.get("status") != "completed":
                    task.current_step = f"parsing asr {index}/{raw_records}"
                    task.progress = max(task.progress or 5, 10)
                    await session.flush()

                async def _report(step: str) -> None:
                    task.current_step = step
                    task.progress = min(40, (task.progress or 10) + 3)
                    await session.flush()

                async def _should_cancel() -> bool:
                    return await task_control.is_cancelled(session, task.id)

                try:
                    records, asr_result = await media_pipeline.prepare_media_records(
                        raw,
                        session=session,
                        user_id=task.user_id,
                        transcriber=media_service,
                        resolve_asr=asr_service.resolve_for_user,
                        on_progress=_report,
                        should_cancel=_should_cancel,
                    )
                except media_service.MediaCancelledError:
                    await session.refresh(task)
                    break
                if asr_result:
                    asr_summary = asr_result

                # 转写与切分已拆开：单声道整段只做转写，切分交给独立的 structure 任务
                if structure_service.is_single_mono(records):
                    from app.services import structure_task_service

                    structure_task = await structure_task_service.create_structure_task(
                        session, user_id=task.user_id, raw=raw
                    )
                    structure_task_ids.append(str(structure_task.id))
                    skip_persist = True

                _advance_state(task, CleaningState.NORMALIZING, detail=f"{index}/{raw_records}")
                data = {"dialogues": records}
                if not data["dialogues"]:
                    raise ValueError("media transcript has no records")
                agent_version = "asr-1.0"
                duration = 0.0
                token_usage = {"input": 0, "output": 0}
            else:
                # 状态机：NORMALIZING（规则优先解析 / 非结构化回退 LLM 抽取）→ DEDUPLICATING → VALIDATING
                _advance_state(task, CleaningState.NORMALIZING, detail=f"{index}/{raw_records}")
                raw_text = _load_raw_text(raw)
                data_format = str(content.get("format") or "txt")

                rule_dialogues: list[dict[str, Any]] | None = None
                use_rules = config.parse_mode in ("auto", "rule") or bool(config.field_mapping)
                if use_rules:
                    rule_dialogues = cleaning_rules.extract_dialogues_by_rules(
                        raw_text,
                        data_format,
                        field_mapping=config.field_mapping,
                        normalize_text=config.normalize_text,
                        sample_limit=config.sample_limit,
                    )

                if rule_dialogues is not None:
                    merged = rule_dialogues
                    agent_version = "rule-1.0"
                    duration = 0.0
                    token_usage = {"input": 0, "output": 0}
                elif config.parse_mode == "rule":
                    failed_raw += 1
                    raw.status = "failed"
                    raw.error_message = "无法按规则解析字段，请检查表头或改用自动/AI 抽取模式"
                    _advance_state(task, CleaningState.VALIDATING, detail=f"{index}/{raw_records}")
                    await session.flush()
                    continue
                else:
                    if config.sample_limit is not None:
                        raw_text = _slice_text_sample(raw_text, config.sample_limit)
                    batches = _split_text_batches(raw_text)
                    merged = []
                    agent_version = "v1.0.0"
                    duration = 0.0
                    token_usage = {"input": 0, "output": 0}
                    failure: AgentResult | None = None

                    for batch_index, batch_text in enumerate(batches, start=1):
                        agent = _build_agent()
                        batch_result = await agent.clean(
                            CleaningInput(
                                datasource_id=raw.datasource_id,
                                raw_data=batch_text,
                                data_type=content.get("format") or "txt",
                                config=config,
                            ).model_dump(mode="json"),
                            session=session,
                            task_id=task.id,
                            # 多批时幂等键必须区分，否则 llm_calls 里各批互相覆盖
                            scope=(
                                f"clean:{raw.id}"
                                if len(batches) == 1
                                else f"clean:{raw.id}:{batch_index}"
                            ),
                            user_id=task.user_id,
                            datasource_id=raw.datasource_id,
                        )
                        if not batch_result.success:
                            failure = batch_result
                            break

                        part = batch_result.data or {}
                        merged.extend(part.get("dialogues") or [])
                        agent_version = str(batch_result.metadata.get("version", agent_version))
                        duration += batch_result.duration
                        token_usage = {
                            "input": token_usage["input"]
                            + int(batch_result.token_usage.get("input", 0)),
                            "output": token_usage["output"]
                            + int(batch_result.token_usage.get("output", 0)),
                        }
                        if len(batches) > 1:
                            task.current_step = (
                                f"cleaned batch {batch_index}/{len(batches)} {index}/{raw_records}"
                            )
                            await session.flush()
                            if commit:
                                # 长文本分批要几分钟，进度必须提交后才对前端可见
                                await session.commit()

                    if failure is not None:
                        failed_raw += 1
                        raw.status = "failed"
                        raw.error_message = "; ".join(failure.errors)[:1000] or "cleaning failed"
                        # 失败记录同样走完校验阶段，保证下一条能从 VALIDATING 回到 NORMALIZING
                        _advance_state(
                            task, CleaningState.VALIDATING, detail=f"{index}/{raw_records}"
                        )
                        await session.flush()
                        continue

                    if config.sample_limit is not None:
                        merged = merged[: config.sample_limit]

                # 分批后各批的 dialogue_id 会重复，统一重编号，避免唯一索引冲突丢数据
                for seq, dialogue in enumerate(merged, start=1):
                    dialogue["dialogue_id"] = str(seq)
                    dialogue.setdefault("source_order", seq)
                data = {"dialogues": merged, "cleaned_records": len(merged)}

            # 正则 PII 脱敏（保留 original_* 原文供清洗前后对比）
            pii_rules = config.pii_redaction.model_dump()
            if any(pii_rules.values()):
                cleaning_rules.apply_pii_redaction(data.get("dialogues") or [], rules=pii_rules)

            _advance_state(task, CleaningState.DEDUPLICATING, detail=f"{index}/{raw_records}")
            if config.remove_duplicates:
                deduped, dup_hits = cleaning_rules.deduplicate_dialogues(
                    data.get("dialogues") or [],
                    mode=config.dedup_mode,
                    threshold=config.dedup_threshold,
                    max_items=NEAR_DUP_MAX_ITEMS,
                )
                data["dialogues"] = deduped
                near_duplicates += dup_hits

            _advance_state(task, CleaningState.VALIDATING, detail=f"{index}/{raw_records}")
            if skip_persist:
                # 单声道媒体：对话行由 structure 任务落库（整体替换），这里不写
                raw.status = "completed"
                raw.processed_at = _now_naive()
                task.progress = min(90, 5 + int(index / raw_records * 85))
                task.current_step = f"transcribed {index}/{raw_records}, structure queued"
                await session.flush()
                continue

            created, raw_quality, candidates, scored = await persist_dialogues(
                session,
                raw=raw,
                result_data=data,
                agent_version=agent_version,
                duration=duration,
                token_usage=token_usage,
            )
            cleaned_total += created
            quality_total += raw_quality
            candidate_total += candidates
            scored_total += scored
            raw.status = "completed"
            raw.processed_at = _now_naive()
            task.progress = min(90, 5 + int(index / raw_records * 85))
            await session.flush()
            if commit:
                # 与评估一致：进度要能立即可见（大文件清洗可能几分钟）
                await session.commit()

        datasource = await session.get(DataSource, task.datasource_id)
        if datasource is not None and cleaned_total:
            statistics = dict(datasource.statistics or {})
            statistics.update(
                {
                    "total_records": int(statistics.get("total_records", 0)) + raw_records,
                    "cleaned_records": int(statistics.get("cleaned_records", 0)) + cleaned_total,
                    "quality_score_avg": (
                        round(quality_total / scored_total, 2) if scored_total else 0.0
                    ),
                    "last_processed_at": _now_naive().isoformat(),
                }
            )
            datasource.statistics = statistics
            datasource.workflow_status = "data_cleaned"

        # 最后一条处理期间可能被取消：收尾前复查数据库状态（避免覆盖 cancelled）
        if task.status != "cancelled" and await task_control.is_cancelled(session, task.id):
            await session.refresh(task)

        task.result = {
            "raw_records": raw_records,
            "failed_raw_records": failed_raw,
            "cleaned_records": cleaned_total,
            "skipped_existing_records": max(0, candidate_total - cleaned_total),
            "near_duplicate_records": near_duplicates,
        }
        if asr_summary:
            task.result["asr"] = asr_summary
        if structure_task_ids:
            task.result["structure_queued"] = len(structure_task_ids)
            # 落进 result：acks_late 重投递时也能补入队
            task.result["structure_task_ids"] = list(structure_task_ids)

        # 用户取消：保留已清洗结果，状态保持 cancelled，不覆盖为 completed/failed
        if task.status == "cancelled":
            await session.flush()
            if commit:
                await session.commit()
            logger.info("clean task cancelled task={} cleaned={}", task.id, cleaned_total)
            return {
                "status": "cancelled",
                "task_id": str(task.id),
                "cleaned_records": cleaned_total,
                "structure_task_ids": structure_task_ids,
            }

        # 有候选记录即视为完成：重跑时全部命中唯一索引（0 条新增）也应成功返回；
        # 单声道媒体这条路径不写对话（交给 structure 任务），只看是否有待切分任务
        has_records = bool(cleaned_total or candidate_total or structure_task_ids)
        task.status = "completed" if has_records else "failed"
        task.progress = 100
        _advance_state(
            task,
            CleaningState.COMPLETED if has_records else CleaningState.FAILED,
            detail=None if has_records else "no_records_cleaned",
        )
        task.completed_at = _now_naive()
        if task.started_at is not None:
            task.duration = round((task.completed_at - task.started_at).total_seconds(), 3)
        if not has_records:
            task.error_message = "no dialogues were cleaned"
        await session.flush()
        if commit:
            await session.commit()

        logger.info(
            "clean task done task={} datasource={} cleaned={}",
            task.id,
            task.datasource_id,
            cleaned_total,
        )
        return {
            "status": task.status,
            "task_id": str(task.id),
            "cleaned_records": cleaned_total,
            "structure_task_ids": structure_task_ids,
        }

    except Exception as exc:  # noqa: BLE001 - 任务失败需落库
        logger.opt(exception=exc).error("clean task failed task={}", task_id)
        failed_task: Task = task
        if commit:
            # P1-4：SQLAlchemy 异常后 session 已失效，先 rollback 再重载 task 写失败状态
            await session.rollback()
            reloaded = await session.get(Task, task_id)
            if reloaded is not None:
                failed_task = reloaded
        failed_task.status = "failed"
        failed_task.error_message = str(exc)[:1000]
        try:
            _advance_state(failed_task, CleaningState.FAILED)
        except ValueError:  # 已处于终态（如 completed）时直接兜底写入
            failed_task.current_step = CleaningState.FAILED.value
        failed_task.completed_at = _now_naive()
        await session.flush()
        if commit:
            await session.commit()
        return {"status": "failed", "task_id": str(failed_task.id), "error": str(exc)}


async def run_clean_task(task_id: str, *, session: AsyncSession | None = None) -> dict[str, Any]:
    """清洗执行入口：传入 ``session`` 时复用（测试），否则自建并提交。"""
    if session is not None:
        return await _execute_clean(uuid.UUID(task_id), session, commit=False)

    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        result = await _execute_clean(uuid.UUID(task_id), db, commit=True)
    from app.core.database import dispose_engine

    await dispose_engine()
    return result


# --------------------------------------------------------------------------- 结果查询


async def list_cleaned_data(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    params: PaginationParams,
    quality_score_min: float | None = None,
    quality_score_max: float | None = None,
    has_issues: bool | None = None,
    issue: str | None = None,
    search: str | None = None,
    triage_zone: str | None = None,
    review_status: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> tuple[list[CleanedData], Pagination]:
    datasource = await session.get(DataSource, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise DataSourceNotFoundError(details={"datasource_id": str(datasource_id)})
    assert_owner(datasource.user_id, user)

    return await cleaned_repo.list_for_datasource(
        session,
        datasource_id,
        params=params,
        quality_score_min=quality_score_min,
        quality_score_max=quality_score_max,
        has_issues=has_issues,
        issue=issue,
        search=search,
        triage_zone=triage_zone,
        review_status=review_status,
        date_from=date_from,
        date_to=date_to,
    )


async def get_cleaned_data_review_summary(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
) -> dict[str, Any]:
    """查询数据源的清洗人工复核进度与三区分流统计。"""
    datasource = await session.get(DataSource, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise DataSourceNotFoundError(details={"datasource_id": str(datasource_id)})
    assert_owner(datasource.user_id, user)

    return await cleaned_repo.review_summary_for_datasource(session, datasource.id)


async def export_cleaned_data(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    export_format: ExportFormat = "md",
    template: ExportTemplate = "audit",
    fields: Sequence[str] | None = None,
    custom_template: str | None = None,
    quality_score_min: float | None = None,
    quality_score_max: float | None = None,
    has_issues: bool | None = None,
    issue: str | None = None,
    search: str | None = None,
    triage_zone: str | None = None,
    review_status: str | None = None,
    include_original: bool = False,
    limit: int = cleaned_data_export.DEFAULT_EXPORT_LIMIT,
) -> tuple[bytes, str, str, str, int, int]:
    """按筛选条件导出清洗结果（支持预设模板、字段白名单与安全占位符自定义模板）。"""
    datasource = await session.get(DataSource, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise DataSourceNotFoundError(details={"datasource_id": str(datasource_id)})
    assert_owner(datasource.user_id, user)

    clamped_limit = max(1, min(cleaned_data_export.MAX_EXPORT_LIMIT, int(limit)))
    rows, total_matched = await cleaned_repo.list_for_export(
        session,
        datasource.id,
        quality_score_min=quality_score_min,
        quality_score_max=quality_score_max,
        has_issues=has_issues,
        issue=issue,
        search=search,
        triage_zone=triage_zone,
        review_status=review_status,
        limit=clamped_limit,
    )
    filters = {
        "quality_score_min": quality_score_min,
        "quality_score_max": quality_score_max,
        "has_issues": has_issues,
        "issue": issue,
        "search": search,
        "triage_zone": triage_zone,
        "review_status": review_status,
    }
    try:
        content, media_type, ascii_name, utf8_name = cleaned_data_export.render_cleaned_export(
            rows,
            export_format=export_format,
            datasource_name=datasource.name,
            total_matched=total_matched,
            filters=filters,
            include_original=include_original,
            template=template,
            fields=fields,
            custom_template=custom_template,
        )
    except ValueError as exc:
        raise AIInsightHubException(
            str(exc), code=FrameworkErrorCode.BAD_REQUEST, status_code=422
        ) from exc
    return content, media_type, ascii_name, utf8_name, len(rows), total_matched


async def get_cleaned_data(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    data_id: uuid.UUID,
) -> CleanedData:
    datasource = await session.get(DataSource, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise DataSourceNotFoundError(details={"datasource_id": str(datasource_id)})
    assert_owner(datasource.user_id, user)

    item = await cleaned_repo.get(session, data_id)
    if item is None or item.datasource_id != datasource_id:
        raise CleanedDataNotFoundError(details={"data_id": str(data_id)})
    return item


async def inspect_datasource_columns(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
) -> dict[str, Any]:
    """探测数据源最新上传的结构化文件表头、推荐列映射与前 5 行样本。"""
    datasource = await session.get(DataSource, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise DataSourceNotFoundError(details={"datasource_id": str(datasource_id)})
    assert_owner(datasource.user_id, user)

    rows = await raw_data_repo.list_for_datasource(session, datasource.id)
    for raw in reversed(rows):
        content = raw.raw_content or {}
        if content.get("kind") == "media":
            continue
        fmt = str(content.get("format") or "txt")
        file_info = raw.file_info or {}
        try:
            raw_text = _load_raw_text(raw)
        except Exception:  # noqa: BLE001
            continue
        info = cleaning_rules.inspect_columns(raw_text, fmt, sample_size=5)
        return {
            "filename": file_info.get("filename"),
            "format": fmt,
            **info,
        }
    return {
        "filename": None,
        "format": None,
        "columns": [],
        "suggested_mapping": {},
        "sample_rows": [],
        "total_rows": 0,
        "structured": False,
    }


async def review_cleaned_data(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    data_id: uuid.UUID,
    payload: CleanedDataReviewUpdate,
) -> CleanedData:
    """人工工作台单条改写、覆写质量分与审核状态。"""
    item = await get_cleaned_data(session, user=user, datasource_id=datasource_id, data_id=data_id)
    if payload.user_message is not None and payload.user_message != item.user_message:
        if item.original_user_message is None:
            item.original_user_message = item.user_message
        item.user_message = payload.user_message
    if payload.ai_response is not None and payload.ai_response != item.ai_response:
        if item.original_ai_response is None:
            item.original_ai_response = item.ai_response
        item.ai_response = payload.ai_response
    if payload.quality_score is not None:
        item.quality_score = payload.quality_score
    if payload.issues is not None:
        item.issues = payload.issues
    if payload.review_status is not None:
        item.review_status = payload.review_status
    if payload.review_note is not None:
        item.review_note = payload.review_note
    item.reviewed_by = user.id
    item.reviewed_at = _now_naive()
    await session.flush()
    await session.refresh(item)
    return item


async def batch_review_cleaned_data(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    payload: CleanedDataBatchReviewRequest,
) -> int:
    """人工工作台批量通过 / 丢弃清洗记录。"""
    datasource = await session.get(DataSource, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise DataSourceNotFoundError(details={"datasource_id": str(datasource_id)})
    assert_owner(datasource.user_id, user)

    updated = await cleaned_repo.batch_update_review(
        session,
        datasource_id=datasource.id,
        ids=payload.ids,
        review_status=payload.review_status,
        reviewed_by=user.id,
        reviewed_at=_now_naive(),
        review_note=payload.review_note,
    )
    await session.flush()
    return updated


async def batch_review_cleaned_data_by_filter(
    session: AsyncSession,
    *,
    user: User,
    datasource_id: uuid.UUID,
    payload: CleanedDataBatchReviewByFilterRequest,
) -> int:
    """按当前筛选条件一键批量通过 / 丢弃清洗记录。"""
    datasource = await session.get(DataSource, datasource_id)
    if datasource is None or datasource.deleted_at is not None:
        raise DataSourceNotFoundError(details={"datasource_id": str(datasource_id)})
    assert_owner(datasource.user_id, user)

    updated = await cleaned_repo.batch_update_review_by_filter(
        session,
        datasource_id=datasource.id,
        review_status=payload.review_status,
        reviewed_by=user.id,
        reviewed_at=_now_naive(),
        review_note=payload.review_note,
        quality_score_min=payload.quality_score_min,
        quality_score_max=payload.quality_score_max,
        has_issues=payload.has_issues,
        issue=payload.issue,
        search=payload.search,
        triage_zone=payload.triage_zone,
        current_review_status=payload.current_review_status,
        date_from=payload.date_from,
        date_to=payload.date_to,
    )
    await session.flush()
    return updated


__all__ = [
    "ACTIVE_STATUSES",
    "CLEAN_TASK_TYPE",
    "batch_review_cleaned_data",
    "batch_review_cleaned_data_by_filter",
    "count_pending_records",
    "create_clean_task",
    "ensure_no_running_task",
    "get_cleaned_data",
    "get_cleaned_data_review_summary",
    "inspect_datasource_columns",
    "list_cleaned_data",
    "review_cleaned_data",
    "run_clean_task",
]
