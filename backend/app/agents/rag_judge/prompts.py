"""RAG Judge Prompt 资产加载、版本解析与常量（拆分自 rag_judge_agent，P2-6）。"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.schemas.agents.rag_judge import METRIC_OUTPUT_SCHEMAS

PROMPT_DIR = Path(__file__).resolve().parents[2] / "prompts" / "rag_judge"
PROMPT_VERSION_PATTERN = re.compile(r"^v\d+\.\d+\.\d+$")
CONTRACT_REPAIR_VERSION = "v1.2.3"
PATCH_REPAIR_VERSION = "v1.2.4"
CLAIM_DECOMPOSITION_VERSION = "v1.2.5"
PATCH_EXAMPLE_CONTEXT = "延保卡需在购买后 30 天内激活。"
PATCH_SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "schemas" / "agents" / "rag_judge_patch.py"
)
PATCH_SCHEMA_V125_PATH = (
    Path(__file__).resolve().parents[2] / "schemas" / "agents" / "rag_judge_patch_v125.py"
)
PATCH_SCHEMA_PATHS = {
    PATCH_REPAIR_VERSION: PATCH_SCHEMA_PATH,
    CLAIM_DECOMPOSITION_VERSION: PATCH_SCHEMA_V125_PATH,
}
PATCH_REPAIR_VERSIONS = (PATCH_REPAIR_VERSION, CLAIM_DECOMPOSITION_VERSION)


class ContradictionContractError(ValueError):
    """v1.2.5 contradiction_with reference contract violation."""


class RagJudgePromptError(RuntimeError):
    """Judge Prompt 制品缺失/损坏；不静默回退。"""


def resolve_prompt_version(explicit: str | None = None) -> str:
    """解析 Judge Prompt 版本；默认 v1.2.5，未传或为空时回退 v1.2.5。"""
    value = (explicit or settings.RAG_JUDGE_PROMPT_VERSION or "v1.2.5").strip()
    return value or "v1.2.5"


def load_prompt_manifest(version: str, *, prompt_dir: Path = PROMPT_DIR) -> dict[str, Any]:
    """读取并校验 ``rag_judge/<version>/MANIFEST.json``。"""
    if not PROMPT_VERSION_PATTERN.match(version):
        raise RagJudgePromptError(f"invalid rag judge prompt version: {version!r}")
    manifest_path = prompt_dir / version / "MANIFEST.json"
    if not manifest_path.is_file():
        raise RagJudgePromptError(f"rag judge manifest missing: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RagJudgePromptError(f"rag judge manifest unreadable: {manifest_path}") from exc
    if not isinstance(manifest, dict):
        raise RagJudgePromptError(f"rag judge manifest must be an object: {manifest_path}")
    if manifest.get("version") != version:
        raise RagJudgePromptError(
            f"rag judge manifest version mismatch: {manifest.get('version')!r} != {version!r}"
        )
    prompts = manifest.get("prompts")
    if not isinstance(prompts, dict) or not prompts:
        raise RagJudgePromptError(f"rag judge manifest has no prompts: {manifest_path}")
    return manifest


def load_judge_prompt(version: str, metric: str, *, prompt_dir: Path = PROMPT_DIR) -> str:
    """显式加载 ``<version>/<metric>.txt``，并按 MANIFEST 校验 SHA256。"""
    if metric not in METRIC_OUTPUT_SCHEMAS:
        raise RagJudgePromptError(f"unsupported rag judge metric: {metric!r}")
    facade = sys.modules.get("app.agents.rag_judge_agent")
    loader = (
        getattr(facade, "load_prompt_manifest", load_prompt_manifest)
        if facade
        else load_prompt_manifest
    )
    manifest = loader(version, prompt_dir=prompt_dir)
    filename = f"{metric}.txt"
    expected_sha = manifest["prompts"].get(filename)
    if not expected_sha:
        raise RagJudgePromptError(f"rag judge prompt not registered: {version}/{filename}")
    prompt_path = prompt_dir / version / filename
    if not prompt_path.is_file():
        raise RagJudgePromptError(f"rag judge prompt missing: {prompt_path}")
    try:
        text = prompt_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RagJudgePromptError(f"rag judge prompt unreadable: {prompt_path}") from exc
    actual_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if actual_sha != expected_sha:
        raise RagJudgePromptError(f"rag judge prompt sha256 mismatch: {version}/{filename}")
    return text


__all__ = [
    "CLAIM_DECOMPOSITION_VERSION",
    "CONTRACT_REPAIR_VERSION",
    "ContradictionContractError",
    "PATCH_EXAMPLE_CONTEXT",
    "PATCH_REPAIR_VERSION",
    "PATCH_REPAIR_VERSIONS",
    "PATCH_SCHEMA_PATH",
    "PATCH_SCHEMA_PATHS",
    "PATCH_SCHEMA_V125_PATH",
    "PROMPT_DIR",
    "PROMPT_VERSION_PATTERN",
    "RagJudgePromptError",
    "load_judge_prompt",
    "load_prompt_manifest",
    "resolve_prompt_version",
]
