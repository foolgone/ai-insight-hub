"""ORM 模型包（25 张表，数据库设计 §3）。

Alembic ``autogenerate`` 依赖本包导入全部模型；**新增模型后必须在此登记**，
否则 ``migrations/env.py`` 的 ``Base.metadata`` 不包含该表。

分组：
- 业务：users / data_sources / datasource_types / raw_data / cleaned_data /
  analysis_results / knowledge_base / reports / tasks / api_keys / audit_logs /
  webhooks（12 张）
- RAG 评测：qa_datasets / qa_dataset_versions / qa_dataset_items（3 张，Phase 1）
  + rag_traces（1 张，Phase 2）`n  + rag_evaluation_runs / rag_evaluation_results（2 张，Phase 3C）
- Prompt：prompt_versions / prompt_usage_logs / version_rollback_logs（3 张）
- 可观测：llm_calls（1 张）
- 凭据：user_llm_credentials（1 张，BYOK）
"""
from app.models.agent_span import AgentSpan
from app.models.analysis import AnalysisResult, KnowledgeBase, KnowledgeGap
from app.models.base import Base
from app.models.copilot import CopilotConfig, CopilotMessage, CopilotSession
from app.models.datasource import CleanedData, DataSource, RawData
from app.models.datasource_type import DataSourceType
from app.models.llm_call import LlmCall
from app.models.llm_credential import UserLLMCredential
from app.models.prompt import PromptUsageLog, PromptVersion, VersionRollbackLog
from app.models.qa_dataset import QaDataset, QaDatasetItem, QaDatasetVersion
from app.models.rag import RagTrace
from app.models.rag_evaluation import RagCaseReview, RagEvaluationResult, RagEvaluationRun
from app.models.rag_target import RagTarget
from app.models.report import Report
from app.models.security import ApiKey, AuditLog, AuditOutbox, Webhook
from app.models.task import Task
from app.models.user import User
from app.models.user_identity import UserIdentity

__all__ = [
    "AgentSpan",
    "AnalysisResult",
    "ApiKey",
    "AuditLog",
    "AuditOutbox",
    "Base",
    "CleanedData",
    "CopilotConfig",
    "CopilotMessage",
    "CopilotSession",
    "DataSource",
    "DataSourceType",
    "KnowledgeBase",
    "KnowledgeGap",
    "LlmCall",
    "PromptUsageLog",
    "PromptVersion",
    "QaDataset",
    "QaDatasetItem",
    "QaDatasetVersion",
    "RagCaseReview",
    "RagEvaluationResult",
    "RagEvaluationRun",
    "RagTarget",
    "RagTrace",
    "RawData",
    "Report",
    "Task",
    "User",
    "UserIdentity",
    "UserLLMCredential",
    "VersionRollbackLog",
    "Webhook",
]
