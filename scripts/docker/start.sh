#!/usr/bin/env bash
# start.sh — EduAgent 一键启动基础设施（拉镜像 + 起容器 + 等健康检查）
#
# 用法：
#   bash scripts/docker/start.sh                        # 全量启动
#   bash scripts/docker/start.sh --skip-pull            # 跳过镜像拉取
#   bash scripts/docker/start.sh --no-wait              # 不等健康检查
#   bash scripts/docker/start.sh postgres redis         # 只起指定服务

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT" || exit 1

SKIP_PULL=0
NO_WAIT=0
SERVICES=()

for arg in "$@"; do
  case "$arg" in
    --skip-pull) SKIP_PULL=1 ;;
    --no-wait)   NO_WAIT=1 ;;
    -h|--help)   sed -n '2,9p' "$0"; exit 0 ;;
    *)           SERVICES+=("$arg") ;;
  esac
done

info() { printf '\033[36m[信息]\033[0m %s\n' "$1"; }
ok()   { printf '\033[32m[完成]\033[0m %s\n' "$1"; }
warn() { printf '\033[33m[警告]\033[0m %s\n' "$1"; }
err()  { printf '\033[31m[错误]\033[0m %s\n' "$1" >&2; }

echo "========================================"
echo " EduAgent 基础设施启动"
echo "========================================"

# ── 1. 检查 Docker ──
if ! command -v docker >/dev/null 2>&1; then
  err "未找到 docker 命令，请先安装 Docker。"
  exit 1
fi
if ! docker version --format '{{.Server.Version}}' >/dev/null 2>&1; then
  err "Docker 守护进程未运行，请先启动 Docker。"
  exit 1
fi

# ── 2. 选择环境变量文件（backend/config.py 读 .env，兼容历史 .env.local）──
ENV_FILE=""
for f in .env .env.local; do
  if [ -f "$f" ]; then ENV_FILE="$f"; break; fi
done
if [ -z "$ENV_FILE" ]; then
  if [ -f .env.example ]; then
    cp .env.example .env
    warn "未找到 .env，已从 .env.example 复制生成。"
    warn "如需自定义数据库账号 / DeepSeek Key，请编辑 .env 后重新运行。"
    ENV_FILE=".env"
  else
    err "未找到 .env 或 .env.local，请先创建环境变量文件。"
    exit 1
  fi
fi
info "使用环境变量文件：$ENV_FILE"

# 必填项校验
for key in DB_USER DB_PASSWORD; do
  if ! grep -Eq "^[[:space:]]*${key}[[:space:]]*=[[:space:]]*[^[:space:]]+" "$ENV_FILE"; then
    err "$ENV_FILE 中缺少必填项 $key，请补全后重试。"
    exit 1
  fi
done

# ── 3. 探测 compose 命令 ──
COMPOSE=(docker compose)
if ! docker compose version >/dev/null 2>&1; then
  if command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
  else
    err "未找到 docker compose，请升级 Docker 或安装 docker-compose。"
    exit 1
  fi
fi

# ── 4. 拉取镜像 ──
if [ "$SKIP_PULL" -eq 1 ]; then
  info "已跳过镜像拉取（--skip-pull）"
else
  info "拉取基础镜像（失败会自动切换国内加速源）..."
  bash "$(dirname "${BASH_SOURCE[0]}")/pull_images.sh"
  [ $? -ne 0 ] && warn "部分镜像拉取失败，启动可能卡住。"
fi

# ── 5. 启动容器 ──
UP_ARGS=(--env-file "$ENV_FILE" up -d)
if [ "$NO_WAIT" -eq 0 ]; then
  UP_ARGS+=(--wait --wait-timeout 300)
fi
if [ ${#SERVICES[@]} -gt 0 ]; then
  UP_ARGS+=("${SERVICES[@]}")
fi

info "启动容器..."
"${COMPOSE[@]}" "${UP_ARGS[@]}"
if [ $? -ne 0 ] && [ "$NO_WAIT" -eq 0 ]; then
  warn "带健康检查启动失败，改为普通启动。"
  "${COMPOSE[@]}" --env-file "$ENV_FILE" up -d "${SERVICES[@]:-}"
fi

# ── 6. 输出状态 ──
echo
"${COMPOSE[@]}" --env-file "$ENV_FILE" ps
echo
echo "----------------------------------------"
echo " 服务地址"
echo "----------------------------------------"
echo " PostgreSQL    localhost:5433   (库 eduagent)"
echo " Redis         localhost:6380"
echo " MinIO API     localhost:9002"
echo " MinIO 控制台  http://localhost:9003   (minioadmin / minioadmin)"
echo " Milvus        localhost:19531"
echo " Attu 控制台   http://localhost:30000"
echo
warn "首次运行还需初始化数据："
echo "   python scripts/_01_init_milvus.py"
echo "   python scripts/_04_seed_data.py"
echo "   python scripts/_05_seed_standard_exam.py"
echo "   uvicorn backend.main:app --host 0.0.0.0 --port 8000"
echo
