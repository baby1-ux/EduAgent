#!/usr/bin/env bash
# stop.sh — EduAgent 基础设施停止
#
# 用法：
#   bash scripts/docker/stop.sh             # 停止并删除容器（数据卷保留）
#   bash scripts/docker/stop.sh --volumes   # 连同数据卷一起删除（会清空数据库！）

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

CLEAN_VOLUMES=0
for arg in "$@"; do
  case "$arg" in
    --volumes|-v) CLEAN_VOLUMES=1 ;;
    -h|--help)    sed -n '2,6p' "$0"; exit 0 ;;
  esac
done

ENV_FILE=""
for f in .env .env.local; do
  if [ -f "$f" ]; then ENV_FILE="$f"; break; fi
done

COMPOSE=(docker compose)
if ! docker compose version >/dev/null 2>&1; then
  COMPOSE=(docker-compose)
fi

DOWN_ARGS=()
[ -n "$ENV_FILE" ] && DOWN_ARGS+=(--env-file "$ENV_FILE")
DOWN_ARGS+=(down --remove-orphans)
if [ "$CLEAN_VOLUMES" -eq 1 ]; then
  echo "[警告] 将删除数据卷，PostgreSQL / Milvus 数据会全部丢失。"
  DOWN_ARGS+=(--volumes)
fi

echo "[信息] 停止容器..."
if "${COMPOSE[@]}" "${DOWN_ARGS[@]}"; then
  echo "[完成] 已停止。"
else
  echo "[错误] 停止失败，请检查输出。" >&2
  exit 1
fi
