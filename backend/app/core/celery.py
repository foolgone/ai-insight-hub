"""Celery 应用（B-303）。

- broker / backend 复用 Redis（db 1 / db 2，见 ``settings.CELERY_*``）；
- 测试与本地联调可用 ``CELERY_TASK_ALWAYS_EAGER=true`` 同步执行，无需启动 worker；
- 任务模块统一放 ``app/tasks``（通过 ``include`` 自动发现）。
"""
from __future__ import annotations

from celery import Celery
from celery.signals import worker_process_init
from celery.schedules import crontab

from loguru import logger

from app.core import metrics  # noqa: F401  注册 Worker 侧 Prometheus 指标
from app.core.config import settings

TASK_MODULES = ["app.tasks"]


@worker_process_init.connect
def _init_worker_process(**_kwargs: object) -> None:
    """Prefork 子进程初始化（P1-3）：释放父进程继承的连接池并按需启动指标端口。"""
    try:
        from app.core.database import engine

        engine.sync_engine.dispose()
    except Exception as exc:  # noqa: BLE001
        logger.warning("worker db pool dispose failed: {}", exc)

    if not settings.WORKER_METRICS_ENABLED:
        return
    try:
        from prometheus_client import start_http_server

        start_http_server(settings.WORKER_METRICS_PORT)
        logger.info("worker metrics server started port={}", settings.WORKER_METRICS_PORT)
    except OSError as exc:
        # 多进程 prefork 下仅首个子进程绑定成功，其余进程忽略地址占用
        logger.debug("worker metrics port already bound: {}", exc)
    except Exception as exc:  # noqa: BLE001 - 可观测失败不影响任务
        logger.warning("worker metrics server failed: {}", exc)


celery_app = Celery(
    "aiinsight",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=TASK_MODULES,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_track_started=True,
    task_time_limit=1800,
    task_soft_time_limit=1700,
    broker_connection_retry_on_startup=True,
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_eager_propagates=True,
    # ---- 可用性：崩溃重投递与队列隔离 ----
    # 默认 at-most-once（评估/提取/洞察/报告重跑会产生重复结果，不开启 acks_late）；
    # 幂等的清洗任务在任务装饰器上单独开启 acks_late=True。
    task_acks_late=False,
    # worker 进程被杀时把任务退回队列（只对 acks_late=True 的任务生效）
    task_reject_on_worker_lost=True,
    # 长任务场景下不要预取：避免一个 worker 囤积任务、其他 worker 空闲
    worker_prefetch_multiplier=1,
    # 可见性超时必须大于 task_time_limit(1800s)，否则任务会被重复投递
    broker_transport_options={"visibility_timeout": 3600},
    # 清洗（含音视频转写）走独立队列，避免长时间任务阻塞评估/报告
    task_default_queue="default",
    task_routes={"tasks.clean_datasource": {"queue": "clean"}},
    # B-608：每日成本对账/告警（成本只认 llm_calls 聚合）
    beat_schedule={
        "daily-cost-monitor": {
            "task": "tasks.monitor_cost",
            "schedule": crontab(hour=0, minute=5),
        },
        # 周报（#5）：每周一 09:00；WEEKLY_DIGEST_ENABLED=false 时任务内直接跳过
        "weekly-digest": {
            "task": "tasks.weekly_digest",
            "schedule": crontab(hour=9, minute=0, day_of_week=1),
        },
        # RAG 批量评测：心跳超时的 Run 标记 failed(stale_worker)，供用户重试
        "recover-stale-rag-runs": {
            "task": "tasks.recover_stale_rag_runs",
            "schedule": crontab(minute="*/10"),
        },
        # M4-A PR-4b：审计 outbox 每 5 秒批量幂等投递至 audit_logs
        "dispatch-audit-outbox": {
            "task": "tasks.dispatch_audit_outbox",
            "schedule": 5.0,
        },
        # M4-A PR-4b：每日 03:30 清理 30 天前已投递的 outbox 记录（绝不删 pending）
        "purge-audit-outbox": {
            "task": "tasks.purge_audit_outbox",
            "schedule": crontab(hour=3, minute=30),
        },
        # Phase 3A：每日 03:15 按 PG 子查询分批清理过期 agent_spans
        "cleanup-agent-spans": {
            "task": "tasks.cleanup_agent_spans",
            "schedule": crontab(hour=3, minute=15),
        },
    },
)


__all__ = ["TASK_MODULES", "celery_app"]
