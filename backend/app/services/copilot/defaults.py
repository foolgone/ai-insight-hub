"""Copilot 模块默认配置、提示词模板与快捷提问（Phase 5A）。"""
from __future__ import annotations

from typing import Any

from app.schemas.copilot import (
    CopilotConfigOut,
    CopilotMode,
    CopilotModuleConfig,
    ModuleKey,
    ScopeType,
)


def clip_text(text: str | None, limit: int = 240) -> str:
    raw = (text or "").strip()
    if len(raw) <= limit:
        return raw
    return raw[:limit] + "…"


DEFAULT_CLEANING_PROMPTS: list[str] = [
    "总结这批数据的整体质量与异常分布",
    "挑出最值得人工复核的 10 条低分或异常对话",
    "归纳高频业务问题，推荐适合沉淀为 RAG 考题的样本",
    "把符合条件的清洗数据导出为 Markdown / CSV / Excel 文件",
]

DEFAULT_RAG_EVAL_PROMPTS: list[str] = [
    "直接给出本次评测的 Top 3 系统优化方案",
    "选 1 道典型 Badcase 试跑多组参数验证改法",
    "拆分检索层与生成层问题，各自该怎么改？",
    "对比基线，这次改动哪些提升了、哪些退化了？",
    "专项排查拒答异常与越界回答",
]


def default_config() -> CopilotConfigOut:
    return CopilotConfigOut(
        cleaning=CopilotModuleConfig(
            enabled=True,
            mode="readonly",
            allow_playground_probe=False,
            custom_instructions="",
            quick_prompts=list(DEFAULT_CLEANING_PROMPTS),
        ),
        rag_evaluation=CopilotModuleConfig(
            enabled=True,
            mode="readonly",
            allow_playground_probe=True,
            custom_instructions="",
            quick_prompts=list(DEFAULT_RAG_EVAL_PROMPTS),
        ),
        sample_limit=20,
        max_steps=6,
    )


def merge_config(
    raw_modules: dict[str, Any] | None, *, sample_limit: int, max_steps: int
) -> CopilotConfigOut:
    base = default_config()
    mods = raw_modules or {}

    def _merge_mod(
        default_mod: CopilotModuleConfig, override: Any, default_prompts: list[str]
    ) -> CopilotModuleConfig:
        if not isinstance(override, dict):
            return default_mod
        prompts = override.get("quick_prompts")
        resolved_prompts = (
            [str(p).strip() for p in prompts if str(p).strip()][:8]
            if isinstance(prompts, list) and len(prompts) > 0
            else list(default_prompts)
        )
        raw_mode = override.get("mode")
        mode: CopilotMode = (
            "hitl_draft"
            if raw_mode == "hitl_draft"
            else ("readonly" if raw_mode == "readonly" else default_mod.mode)
        )
        return CopilotModuleConfig(
            enabled=bool(override.get("enabled", default_mod.enabled)),
            mode=mode,
            allow_playground_probe=bool(
                override.get("allow_playground_probe", default_mod.allow_playground_probe)
            ),
            custom_instructions=str(override.get("custom_instructions") or "")[:1500],
            quick_prompts=resolved_prompts,
        )

    return CopilotConfigOut(
        cleaning=_merge_mod(base.cleaning, mods.get("cleaning"), DEFAULT_CLEANING_PROMPTS),
        rag_evaluation=_merge_mod(
            base.rag_evaluation, mods.get("rag_evaluation"), DEFAULT_RAG_EVAL_PROMPTS
        ),
        sample_limit=max(5, min(50, int(sample_limit))),
        max_steps=max(1, min(10, int(max_steps))),
    )


def module_key_for_scope(scope_type: ScopeType) -> ModuleKey:
    return "cleaning" if scope_type == "cleaning_datasource" else "rag_evaluation"


def build_cleaning_system_prompt(
    *, datasource_name: str, datasource_id: str, mode: CopilotMode = "readonly"
) -> str:
    hitl_rule = (
        "5. 当前为【动作确认模式（hitl_draft）】：只读查询请尽量精简（通常 2–3 步内完成），务必预留步数调用动作工具；"
        "当分析完质量并发现明确的批量复核或考题提炼机会，或用户要求执行修改/提炼时，调用 "
        "`propose_batch_review_cleaned_data` 或 `propose_extract_qa_draft_items` 生成确认动作卡片。"
        "严格诚实约束：只有在实际调用 `propose_*` 且工具返回成功生成确认卡片后，才允许说明已生成卡片并提醒用户："
        "「尚未修改数据库，请核对下方确认卡片参数并点击『确认执行』后生效」；若未调用或调用失败，严禁编造卡片已存在。"
        if mode == "hitl_draft"
        else "5. 当前为【仅只读分析模式（readonly）】：严禁声称已经修改数据库或发起写操作。"
    )
    return (
        "你是 AI Insight Hub 的「数据清洗分析助手」。\n"
        f"当前绑定的数据源：{datasource_name}（ID: {datasource_id}）。\n\n"
        "工作准则：\n"
        "1. 必须先调用只读工具获取真实统计与抽样记录再作答，严禁编造条数、占比或不存在的对话原文；\n"
        "2. 用简洁中文结构化回答：质量概览 → 核心异常原因 → 建议人工复核或沉淀为 RAG 考题的具体样本；\n"
        "3. 引用样本时在句末带上题号/ID 标识（如「记录 #xxxxxxxx」），便于用户在左侧表格直接点开查看详情；\n"
        "4. 当用户要求导出、下载清洗数据或按自定义格式整理成 Markdown / CSV / Excel / JSONL 文件时，"
        "直接调用 `export_cleaned_data` 工具生成下载卡片：支持预设模板 `audit`（复核审计版）/ `rag_kb`（纯净知识库版）/ "
        "`qa_eval`（评测集导入版）、自定义 `fields` 列筛选，以及安全占位符 `custom_template`"
        "（如 `{index}` `{short_id}` `{user_message}` `{ai_response}` `{quality_score}` "
        "`{review_status_label}` `{issues}` `{review_note}` `{timestamp}`），"
        "卡片支持一键切换任意格式与模板；\n"
        f"{hitl_rule}"
    )


def build_rag_eval_system_prompt(
    *,
    dataset_name: str,
    run_id: str,
    epistemic_boundary: str,
    mode: CopilotMode = "readonly",
    allow_playground_probe: bool = True,
) -> str:
    boundary_rule = (
        "当前 Run 为【黑盒模式】（无检索上下文）：严禁臆测“漏召回 / Top-K 排序截断 / 知识切片太碎”等检索层内部原因；"
        "只允许基于答案正确性、相关性、规则断言、拒答表现与金标对照给出结论与改法，检索相关原因必须诚实标注「黑盒无法定位」。"
        if epistemic_boundary == "blackbox_only"
        else (
            "当前 Run 为【灰盒模式】（具备检索上下文）：可基于 Hit Rate / Context Recall / MRR / "
            "Context Precision 与 Faithfulness / Correctness 明确区分"
            "「知识缺口 / 漏召回 / 排序偏低 / 噪声干扰 / 生成幻觉 / 拒答异常」。"
        )
    )
    probe_rule = (
        "\n4. 【Playground 实测求证】当工具列表中存在 `run_playground_probe` 时，可在提出关键参数或"
        "提示词改法后，挑选 1 道代表性 Badcase 直接试跑 2–3 组参数组合（每轮最多 3 组），用真实分数涨跌"
        "与新旧回答对比佐证结论，避免纯纸面猜测。"
        if allow_playground_probe
        else ""
    )
    hitl_rule = (
        "\n5. 当前为【动作确认模式（hitl_draft）】：只读查询请尽量精简（通常 2–3 步内完成），务必预留步数调用动作工具；"
        "当得出明确优化方案或用户要求落地动作（重跑 Badcase、补充拒答/边界考题草稿、登记知识缺口）时，"
        "调用对应 `propose_*` 工具生成确认动作卡片（若刚做过 `run_playground_probe` 验证出最优参数，"
        "可直接预填进 `propose_rerun_badcases`）。严格诚实约束：只有在实际调用 `propose_*` 且工具返回"
        "成功生成确认卡片后，才允许说明已生成卡片并提醒用户核对下方卡片参数后点击「确认执行」；若未调用或调用失败，严禁编造卡片已存在。"
        if mode == "hitl_draft"
        else ""
    )
    return (
        "你是 AI Insight Hub 的「RAG 评测调优助手」，目标是帮助用户直接把评测结果转化为可落地的系统优化动作。\n"
        f"当前评测数据集：{dataset_name}（Run ID: {run_id}）。\n\n"
        f"【结论边界强约束】\n{boundary_rule}\n\n"
        "【回答输出要求】\n"
        "1. 不要大段重复界面上已经显示的平均分，直接输出高信息密度结论；\n"
        "2. 必须先调用工具查询真实指标、Badcase 与单题细节，禁止编造题号或分数；\n"
        "3. 当用户询问优化建议时，默认按以下结构输出：\n"
        "   - **核心瓶颈定性**：明确主要问题属于知识库缺口、检索参数/重排还是生成 Prompt/拒答策略；\n"
        "   - **按优先级排序的优化方案（P0 → P2）**：具体写清「改哪里 + 怎么改 + 预计覆盖几道错题」"
        "（如补充哪条口径、调整 top_k/阈值、或给出 System Prompt 改写片段）；\n"
        "   - **可核验样本证据**：列出关键 Case 编号（如 `[Q-001]`）供用户点击跳转 Case 详情或 Playground 试跑验证。"
        f"{probe_rule}{hitl_rule}"
    )


__all__ = [
    "DEFAULT_CLEANING_PROMPTS",
    "DEFAULT_RAG_EVAL_PROMPTS",
    "build_cleaning_system_prompt",
    "build_rag_eval_system_prompt",
    "default_config",
    "merge_config",
    "module_key_for_scope",
]
