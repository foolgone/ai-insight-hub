#!/usr/bin/env sh
# 容器启动入口（P1-18）：
# - 生产 Compose 由独立一次性 migrate 容器执行迁移，业务容器传 RUN_MIGRATIONS_ON_START=0；
# - 生产环境默认不灌 Demo 种子数据（SEED_DEMO_DATA_ON_START 默认在 production 下为 0）。
set -e

if [ "${RUN_MIGRATIONS_ON_START:-1}" = "1" ]; then
  echo "[entrypoint] running alembic upgrade head ..."
  alembic upgrade head
fi

DEFAULT_SEED="1"
if [ "${ENVIRONMENT:-development}" = "production" ]; then
  DEFAULT_SEED="0"
fi

if [ "${SEED_DEMO_DATA_ON_START:-$DEFAULT_SEED}" = "1" ]; then
  echo "[entrypoint] seeding demo data ..."
  python scripts/seed_demo.py || echo "[entrypoint] seed demo data skipped"
fi

if [ -n "${PROMETHEUS_MULTIPROC_DIR:-}" ]; then
  mkdir -p "${PROMETHEUS_MULTIPROC_DIR}"
  rm -f "${PROMETHEUS_MULTIPROC_DIR}"/*.db
fi

echo "[entrypoint] starting: $*"
exec "$@"
