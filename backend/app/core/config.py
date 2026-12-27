"""
应用配置

- 唯一入口：本文件是后端配置项的事实源，必须与 `backend/.env.example` 保持一一对应。
- LLM：DeepSeek V4.1 Flash（OpenAI 兼容协议，由自研 `app/core/llm.py::LLMClient` 直连；
  不使用 LangChain/LangGraph，见 docs/04-development/13-ADR-001），模型 id 不写死在代码里，
  统一从 `DEFAULT_LLM_MODEL` 读取，便于后续切换模型而不改业务代码。
- 可观测：Loguru 结构化日志 + 数据库调用记录 + Prometheus 指标（不使用 LangSmith SaaS）。
"""
from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET_KEY = "your-jwt-secret-key-change-this"
DEFAULT_MINIO_CREDENTIAL = "minioadmin"
MIN_PRODUCTION_JWT_SECRET_LENGTH = 32


class Settings(BaseSettings):
    """应用配置"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # ---------------- 应用 ----------------
    APP_NAME: str = "AI Insight Hub"
    APP_VERSION: str = "1.2.0"
    DEBUG: bool = True
    ENVIRONMENT: str = "development"

    # ---------------- API ----------------
    API_V1_PREFIX: str = "/api/v1"
    BACKEND_CORS_ORIGINS: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    # ---------------- 数据库 ----------------
    DATABASE_URL: str = "postgresql://aiinsight:dev_password@localhost:5432/aiinsight"
    DATABASE_POOL_SIZE: int = 20
    DATABASE_MAX_OVERFLOW: int = 40
    DATABASE_POOL_TIMEOUT: int = 30
    DATABASE_POOL_RECYCLE: int = 3600

    # ---------------- Redis ----------------
    REDIS_URL: str = "redis://localhost:6379/0"
    REDIS_MAX_CONNECTIONS: int = 50

    # ---------------- LLM（DeepSeek） ----------------
    DEEPSEEK_API_KEY: str = ""
    DEEPSEEK_BASE_URL: str = "https://api.deepseek.com/v1"
    # 默认模型 id 由配置决定，业务代码不写死；已实测可用：deepseek-flash（2026-10-24，
    # 高阶备选 deepseek-v4-pro 本 MVP 不用）
    DEFAULT_LLM_MODEL: str = "deepseek-flash"
    # 结构化输出（清洗/提取/评估）默认温度为 0；洞察/报告类 Agent 可单独覆盖为 0.3
    DEFAULT_TEMPERATURE: float = 0.0
    DEFAULT_MAX_TOKENS: int = 4096
    DEFAULT_TIMEOUT: int = 60
    # ---------------- 清洗：单次调用容量（2026-11-13 线上事故后引入） ----------------
    # deepseek-flash 是推理模型，输出里夹着 reasoning_token：50 行 CSV 一次调用
    # 就吃掉 7.3k 推理 + 4k 正文，4096 上限直接截断成非法 JSON → 「no dialogues」。
    # 因此清洗既提高单次上限，也按 CLEAN_CHUNK_CHARS 分批，两者共同保证不截断。
    CLEAN_MAX_TOKENS: int = 16384
    # 每批喂给模型的字符数（约 20~30 行 CSV）；批内仍保留表头
    CLEAN_CHUNK_CHARS: int = 4000

    # ---------------- 可观测：Celery worker 指标（Prometheus） ----------------
    # LLM/Agent 指标产生在 worker 进程；开启后 worker 在独立端口暴露 /metrics
    WORKER_METRICS_ENABLED: bool = False
    WORKER_METRICS_PORT: int = 9109
    # ---------------- 嵌入（sentence-transformers，本地离线缓存） ----------------
    # 默认多语言 MiniLM（384 维，与 embedding 表结构一致）；离线部署时把
    # EMBEDDING_CACHE_DIR 指向本地模型目录，避免联网下载。
    EMBEDDING_MODEL: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    EMBEDDING_DIM: int = 384
    EMBEDDING_BATCH_SIZE: int = 32
    EMBEDDING_DEVICE: str = "cpu"
    EMBEDDING_CACHE_DIR: str = ""

    # ---------------- 知识提取成本优化（T9 Phase 1） ----------------
    # 规则去重：只合并「问题 + 答案归一化后完全相同」的对话（零语义风险）
    EXTRACTION_RULE_DEDUP_ENABLED: bool = True
    # 既有问题语义 top-k；0 表示关闭，回退旧行为（全部问题 → Agent 截前 30 条）
    EXTRACTION_QUESTION_TOPK: int = 8
    # 语义选优查询文本的截断长度（字符）
    EXTRACTION_QUESTION_QUERY_CHARS: int = 800

    # 成本核算单价（USD / 百万 token）
    # ⚠️ 代码不写死单价：默认 0.0 表示「未配置」，成本计算时须检测并告警；实际值填在 .env
    LLM_PRICE_INPUT_PER_MTOK: float = 0.0
    LLM_PRICE_OUTPUT_PER_MTOK: float = 0.0
    LLM_PRICING_VERSION: str = "2026-11-default"
    # 成本超限时的降级模型（空字符串表示未启用降级）
    DEGRADED_LLM_MODEL: str = ""

    # ---------------- 可观测（自建，替代 LangSmith） ----------------
    LOG_LEVEL: str = "INFO"
    LOG_FILE: str = "logs/app.log"
    LLM_CALL_LOG_ENABLED: bool = True  # 是否把每次 LLM 调用写入数据库
    PROMETHEUS_ENABLED: bool = True  # 是否暴露 /metrics
    METRICS_PATH: str = "/metrics"
    # Sentry 错误追踪（T7）：DSN 为空时完全 no-op，不影响启动
    SENTRY_DSN: str = ""
    SENTRY_ENVIRONMENT: str = "development"
    SENTRY_TRACES_SAMPLE_RATE: float = 0.0
    SENTRY_SEND_DEFAULT_PII: bool = False

    # ---------------- 文件存储（MinIO/S3） ----------------
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET_UPLOADS: str = "aiinsight-uploads"
    MINIO_BUCKET_REPORTS: str = "aiinsight-reports"
    MINIO_USE_SSL: bool = False
    # 存储后端：auto（MinIO 不可用时回退本地）| minio | local
    STORAGE_BACKEND: str = "auto"
    # 本地回退目录（相对 backend 工作目录）
    STORAGE_LOCAL_DIR: str = ".storage/uploads"

    # ---------------- 认证（JWT） ----------------
    JWT_SECRET_KEY: str = "your-jwt-secret-key-change-this"
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # ---------------- 认证 Cookie（T4：refresh token 只放 HttpOnly Cookie） ----------------
    AUTH_COOKIE_NAME: str = "aiih_refresh"
    AUTH_COOKIE_PATH: str = "/api/v1/auth"
    # 生产（HTTPS）必须为 true；SameSite=None 时同样要求 Secure
    AUTH_COOKIE_SECURE: bool = False
    AUTH_COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    AUTH_COOKIE_DOMAIN: str | None = None

    # ---------------- 成本控制 ----------------
    DAILY_COST_LIMIT: float = 100.0
    MONTHLY_COST_LIMIT: float = 3000.0
    COST_ALERT_THRESHOLD: float = 0.8

    # ---------------- Celery ----------------
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"
    # 测试/本地联调：True 时任务同步执行（不依赖 worker，便于集成测试）
    CELERY_TASK_ALWAYS_EAGER: bool = False

    # ---------------- 邮件告警（可选） ----------------
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "noreply@aiinsight.com"
    SMTP_TIMEOUT: int = 20
    # 端口 465 自动走隐式 SSL；其他端口可通过 SMTP_USE_SSL 显式开启
    SMTP_USE_SSL: bool = False
    # 邮箱验证码注册开关（生产建议开启；本地/CI 默认关闭以保持免 SMTP 可测试）
    EMAIL_VERIFICATION_REQUIRED: bool = False
    EMAIL_CODE_TTL_SECONDS: int = 600
    EMAIL_CODE_COOLDOWN_SECONDS: int = 60
    EMAIL_CODE_MAX_ATTEMPTS: int = 5
    EMAIL_CODE_HOURLY_EMAIL_LIMIT: int = 5
    EMAIL_CODE_HOURLY_IP_LIMIT: int = 20

    # ---------------- 第三方 OAuth2 登录 ----------------
    FRONTEND_BASE_URL: str = "http://localhost:5173"
    OAUTH_STATE_TTL_SECONDS: int = 300
    OAUTH_EXCHANGE_CODE_TTL_SECONDS: int = 60
    GITHUB_CLIENT_ID: str = ""
    GITHUB_CLIENT_SECRET: str = ""
    GITHUB_REDIRECT_URI: str = ""
    # 周报开关与收件人（空 = 发给 SMTP_USER）
    WEEKLY_DIGEST_ENABLED: bool = False
    WEEKLY_DIGEST_TO: str = ""

    # ---------------- 速率限制 ----------------
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_PER_HOUR: int = 1000

    # ---------------- 文件上传 ----------------
    MAX_UPLOAD_SIZE_MB: int = 100
    ALLOWED_UPLOAD_EXTENSIONS: str = "csv,json,xlsx,txt"
    # 音视频上传（ASR 转写后复用清洗链路；见 docs/04-development/19-音视频ASR转写MVP设计.md）
    MEDIA_UPLOAD_EXTENSIONS: str = "mp3,wav,m4a,mp4,mov"

    # ---------------- ASR（云转写，OpenAI 兼容接口） ----------------
    # 功能总开关（ops 级）：false 时音视频上传 415、ASR 配置端点 404。
    # base_url / api_key / model / language 由用户在「语音转写设置」里配置，
    # 加密存 user_llm_credentials（provider='asr'），**不落 .env**。
    ASR_ENABLED: bool = True
    # 单次 HTTP 超时（秒）、单文件切片时长（秒）、失败重试次数
    ASR_TIMEOUT: int = 300
    ASR_CHUNK_SECONDS: int = 600
    # 千问 Qwen3-ASR 单次上限 5 分钟：chat 协议单独用更短的切片（<=240s）
    ASR_CHAT_CHUNK_SECONDS: int = 240
    # 左右声道差分 RMS 低于该值（dB）视为「双声道同源」，按单声道处理
    ASR_DUAL_MONO_DB: float = -45.0

    # ---------------- 转写内容结构化（内容路由） ----------------
    # 单声道整段转写后，用 LLM 判断内容类型并切成 QA / 知识点 / 摘要
    MEDIA_STRUCTURE_ENABLED: bool = True
    # 文本短于该长度不做结构化（收益低、浪费调用）
    MEDIA_STRUCTURE_MIN_CHARS: int = 200
    ASR_MAX_RETRIES: int = 2
    # 成本估算单价（仅用于任务结果展示，不参与计费）
    ASR_PRICE_PER_MINUTE: float = 0.006
    # SSRF 防护：默认只允许 https 且禁止内网地址；自建内网 ASR 用白名单放开
    ASR_ALLOW_HTTP: bool = False
    ASR_ALLOWED_HOSTS: str = ""

    # ---------------- BYOK：用户自带 LLM API Key ----------------
    # 总开关；false 时忽略用户凭据、隐藏前端入口（回退现状：服务端 Key）
    BYOK_ENABLED: bool = True
    # 32 字节 base64 Fernet 密钥；缺失/非法时拒绝保存与解密（fail closed，不退化为明文）
    # 生成：python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    CREDENTIAL_ENCRYPTION_KEY: str = ""
    # 仅开发/CI/E2E：无用户 Key 时回退服务端 DEEPSEEK_API_KEY；生产必须 false
    # 设为 true 即为 BYOK 的整体回滚开关（行为回到"全部用服务端 Key"）
    ALLOW_SERVER_KEY_FALLBACK: bool = False
    # verify 端点限流（次/分钟/用户）
    LLM_CREDENTIAL_VERIFY_PER_MINUTE: int = 5
    # demo 账号种子密码（迁移 011 使用；生产用 Secrets 覆盖）
    SEED_DEMO_PASSWORD: str = "demo123"
    # demo 账号邮箱：禁止改密/删除，避免演示环境被破坏（P1-4）
    DEMO_ACCOUNT_EMAIL: str = "demo@example.com"

    # ---------------- RAG 评测：外部 RAG 接入（Phase 2） ----------------
    # mock=本地确定性适配器（测试/演示）；weknora=外部 WeKnora 服务
    RAG_ADAPTER: str = "mock"
    RAG_TIMEOUT_SECONDS: float = 60.0
    RAG_MAX_RETRIES: int = 3
    # Judge 输出含 claim 级细节，推理模型还会消耗 reasoning token；4096 容易截断
    RAG_JUDGE_MAX_TOKENS: int = 8192
    # Judge Prompt 版本：经 Phase 4 阶段 0 自检定标，默认切换为 v1.2.5（Schema v3）
    RAG_JUDGE_PROMPT_VERSION: str = "v1.2.5"
    # Phase 6 Step 1B：RAG Judge 请求级确定性缓存（默认开启，TTL 7 天，仅缓存 evaluated）
    RAG_JUDGE_CACHE_ENABLED: bool = True
    RAG_JUDGE_CACHE_TTL_SECONDS: int = 604800
    # 批量评测：单 Run 条目上限 / 时间预算（秒） / stale 判定（秒）
    RAG_EVAL_MAX_ITEMS: int = 200
    RAG_EVAL_SOFT_BUDGET_SECONDS: int = 1500
    RAG_EVAL_STALE_SECONDS: int = 900
    # WeKnora 连接信息：只从环境变量注入，**禁止**写入代码或提交仓库
    WEKNORA_BASE_URL: str = ""
    WEKNORA_API_KEY: str = ""
    WEKNORA_AGENT_ID: str = ""
    WEKNORA_KB_ID: str = ""
    WEKNORA_TENANT_ID: str = ""
    # 通用外部 HTTP Target 安全放行（Phase 4 1A）
    RAG_TARGET_ALLOW_HTTP: bool = False
    RAG_TARGET_ALLOWED_HOSTS: str = ""

    # ---------------- Agent 可观测与链路追踪（Phase 3A） ----------------
    OBSERVABILITY_ENABLED: bool = True
    OBSERVABILITY_RETENTION_DAYS: int = 30
    OBSERVABILITY_SLOW_SPAN_MS: int = 8000
    OBSERVABILITY_BATCH_PAYLOAD_SAMPLE_RATE: float = 0.1
    OBSERVABILITY_MAX_PAYLOAD_BYTES: int = 16384
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""
    OTEL_EXPORTER_OTLP_HEADERS: str = ""
    OTEL_SERVICE_NAME: str = "ai-insight-hub"

    @model_validator(mode="after")
    def _validate_production_security(self) -> "Settings":
        """生产 / 预发环境启动期 Fail-Fast 校验（P0-3）：拒绝弱默认密钥与不安全开关。"""
        if self.ENVIRONMENT.strip().lower() not in ("production", "staging"):
            return self
        problems: list[str] = []
        if (
            self.JWT_SECRET_KEY == DEFAULT_JWT_SECRET_KEY
            or len(self.JWT_SECRET_KEY.strip()) < MIN_PRODUCTION_JWT_SECRET_LENGTH
        ):
            problems.append("JWT_SECRET_KEY 必须为非默认值且长度 >= 32")
        if self.DEBUG:
            problems.append("DEBUG 必须为 false")
        if not self.AUTH_COOKIE_SECURE:
            problems.append("AUTH_COOKIE_SECURE 必须为 true")
        if self.STORAGE_BACKEND != "local" and (
            self.MINIO_ACCESS_KEY == DEFAULT_MINIO_CREDENTIAL
            or self.MINIO_SECRET_KEY == DEFAULT_MINIO_CREDENTIAL
        ):
            problems.append("MINIO_ACCESS_KEY / MINIO_SECRET_KEY 不可使用默认 minioadmin")
        if problems:
            raise ValueError(
                f"生产/预发环境配置安全校验失败（ENVIRONMENT={self.ENVIRONMENT}）：" + "；".join(problems)
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """带缓存的配置读取（测试中可用 get_settings.cache_clear() 重置）"""
    return Settings()


settings = get_settings()
