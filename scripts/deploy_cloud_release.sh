#!/usr/bin/env bash
# 云端 GHCR 不可变镜像声明式发布与一键回滚脚本（Phase 6 Step 1A）
#
# 用法：
#   ./scripts/deploy_cloud_release.sh v1.1.0             # 发布指定版本（api/worker/beat/nginx）
#   ./scripts/deploy_cloud_release.sh v1.1.0 nginx       # 仅发布前端/Nginx 镜像
#   ./scripts/deploy_cloud_release.sh --rollback         # 回滚到上一次记录的版本
#
# 护栏：
# - 绝不覆盖 /opt/ai-insight-hub/docker-compose.prod.yml、backend/.env 与 certs/letsencrypt；
# - api 更新后总是重建/重启 nginx，并执行 nginx -t 与本地健康/响应头核验。
set -euo pipefail

DEPLOY_DIR="${DEPLOY_DIR:-/opt/ai-insight-hub}"
BASE_COMPOSE="${BASE_COMPOSE:-docker-compose.prod.yml}"
OVERRIDE_COMPOSE="${OVERRIDE_COMPOSE:-docker-compose.ghcr.override.yml}"
STATE_FILE="${DEPLOY_DIR}/.last_release_tag"
CURRENT_FILE="${DEPLOY_DIR}/.current_release_tag"
GHCR_REGISTRY="${GHCR_REGISTRY:-ghcr.io}"
GHCR_OWNER="${GHCR_OWNER:-foolgone}"
PUBLIC_URL="${PUBLIC_URL:-https://bjwplus.dpdns.org:8443}"

usage() {
  echo "Usage: $0 <release-tag|--rollback> [services...]" >&2
  echo "  Examples:" >&2
  echo "    $0 v1.1.0" >&2
  echo "    $0 v1.1.0 nginx" >&2
  echo "    $0 --rollback" >&2
  exit 2
}

[ $# -ge 1 ] || usage

TARGET_TAG="$1"
shift

if [ "${TARGET_TAG}" = "--rollback" ]; then
  if [ ! -f "${STATE_FILE}" ]; then
    echo "ERROR: ${STATE_FILE} 不存在，无法自动回滚。" >&2
    exit 1
  fi
  TARGET_TAG="$(tr -d '[:space:]' < "${STATE_FILE}")"
  if [ -z "${TARGET_TAG}" ]; then
    echo "ERROR: ${STATE_FILE} 为空。" >&2
    exit 1
  fi
  echo "==> 回滚目标版本: ${TARGET_TAG}"
fi

SERVICES=("$@")
if [ ${#SERVICES[@]} -eq 0 ]; then
  SERVICES=(api worker beat nginx)
fi

cd "${DEPLOY_DIR}"

if [ ! -f "${BASE_COMPOSE}" ]; then
  echo "ERROR: 未找到 ${DEPLOY_DIR}/${BASE_COMPOSE}" >&2
  exit 1
fi
if [ ! -f "${OVERRIDE_COMPOSE}" ]; then
  echo "ERROR: 未找到 ${DEPLOY_DIR}/${OVERRIDE_COMPOSE}" >&2
  exit 1
fi

export RELEASE_TAG="${TARGET_TAG}"
export GHCR_REGISTRY="${GHCR_REGISTRY}"
export GHCR_OWNER="${GHCR_OWNER}"

COMPOSE=(docker compose -f "${BASE_COMPOSE}" -f "${OVERRIDE_COMPOSE}")

echo "==> 1/5 校验 Compose 配置（REGISTRY=${GHCR_REGISTRY}, RELEASE_TAG=${RELEASE_TAG}, services=${SERVICES[*]}）"
"${COMPOSE[@]}" config --quiet

echo "==> 2/5 拉取 GHCR 镜像"
"${COMPOSE[@]}" pull "${SERVICES[@]}"

# 记录上一次版本以便回滚（仅当目标与当前不同时轮换）
if [ -f "${CURRENT_FILE}" ]; then
  PREV_TAG="$(tr -d '[:space:]' < "${CURRENT_FILE}")"
  if [ -n "${PREV_TAG}" ] && [ "${PREV_TAG}" != "${RELEASE_TAG}" ]; then
    echo "${PREV_TAG}" > "${STATE_FILE}"
  fi
fi

has_service() {
  local needle="$1"
  for s in "${SERVICES[@]}"; do
    if [ "${s}" = "${needle}" ]; then
      return 0
    fi
  done
  return 1
}

echo "==> 3/5 按顺序更新服务"
if has_service api; then
  "${COMPOSE[@]}" up -d --no-build --no-deps --force-recreate api
  echo "    等待 api healthy..."
  for i in $(seq 1 30); do
    status="$(docker inspect -f '{{.State.Health.Status}}' aiinsight-prod-api-1 2>/dev/null || echo starting)"
    if [ "${status}" = "healthy" ]; then
      echo "    api healthy (${i}x2s)"
      break
    fi
    if [ "${i}" -eq 30 ]; then
      echo "ERROR: api 在 60s 内未进入 healthy（当前: ${status}）" >&2
      docker logs --tail 40 aiinsight-prod-api-1 >&2 || true
      exit 1
    fi
    sleep 2
  done
fi

BACKEND_WORKERS=()
has_service worker && BACKEND_WORKERS+=(worker)
has_service beat && BACKEND_WORKERS+=(beat)
if [ ${#BACKEND_WORKERS[@]} -gt 0 ]; then
  "${COMPOSE[@]}" up -d --no-build --no-deps --force-recreate "${BACKEND_WORKERS[@]}"
fi

if has_service nginx; then
  "${COMPOSE[@]}" up -d --no-build --no-deps --force-recreate nginx
elif has_service api; then
  # 安全守则：api 重建后必须重启 nginx，防止上游连接/解析残留
  "${COMPOSE[@]}" restart nginx
fi

echo "==> 4/5 容器内校验 Nginx 与健康检查"
sleep 2
docker exec aiinsight-prod-nginx-1 nginx -t
curl -fsS http://127.0.0.1/health | grep -q '"healthy"'
curl -fsS http://127.0.0.1/api/v1/health | grep -q '"healthy"'
curl -fsSI http://127.0.0.1/ | grep -qi 'Cache-Control:.*no-cache'

echo "${RELEASE_TAG}" > "${CURRENT_FILE}"

echo "==> 5/5 发布完成（RELEASE_TAG=${RELEASE_TAG}）"
"${COMPOSE[@]}" ps api worker beat nginx
echo "提示：请继续从外部网络执行冒烟核验（${PUBLIC_URL} 与 uptime-monitor.yml）。"
if [ -f "${STATE_FILE}" ]; then
  echo "如需回滚到上一版本（$(cat "${STATE_FILE}")），运行：$0 --rollback"
fi
