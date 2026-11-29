#!/usr/bin/env bash
# pull_images.sh — EduAgent 基础镜像拉取（直连失败时自动切国内加速源）
#
# 用法：
#   bash scripts/docker/pull_images.sh
#   DOCKER_MIRRORS="docker.m.daocloud.io,docker.1ms.run" bash scripts/docker/pull_images.sh
#
# 说明：从加速源拉下来的镜像会被 tag 回原始名字，compose 文件无需改动。

set -uo pipefail

# 项目用到的全部镜像，改这里即可
IMAGES=(
  "postgres:15-alpine"
  "redis:7-alpine"
  "quay.io/coreos/etcd:v3.5.5"
  "minio/minio:latest"
  "milvusdb/milvus:v2.4.4"
  "zilliz/attu:v2.4.12"
)

# 镜像加速前缀，按顺序尝试
if [ -n "${DOCKER_MIRRORS:-}" ]; then
  IFS=',; ' read -r -a MIRRORS <<< "$DOCKER_MIRRORS"
else
  MIRRORS=(
    "docker.m.daocloud.io"
    "docker.1ms.run"
    "dockerpull.org"
    "dockerproxy.net"
  )
fi

echo "========================================"
echo " EduAgent 基础镜像拉取"
echo "========================================"

if ! docker version --format '{{.Server.Version}}' >/dev/null 2>&1; then
  echo "[错误] Docker 未运行或未安装，请先启动 Docker。" >&2
  exit 1
fi

FAILED=()

for img in "${IMAGES[@]}"; do
  # 本地已有就不重复拉
  if docker image inspect "$img" >/dev/null 2>&1; then
    echo "[跳过] $img 已存在"
    continue
  fi

  echo "[拉取] $img"
  if docker pull "$img"; then
    echo "[完成] $img"
    continue
  fi

  # 直连失败 → 依次尝试加速源
  ok=0
  for m in "${MIRRORS[@]}"; do
    src="${m}/${img}"
    echo "[回退] 尝试加速源 ${src}"
    if docker pull "$src"; then
      # 拉回原名，保证 compose 里的 image 字段不用改
      docker tag "$src" "$img"
      echo "[完成] $img（来自 ${m}）"
      ok=1
      break
    fi
  done

  if [ "$ok" -eq 0 ]; then
    echo "[失败] $img 所有镜像源均不可用"
    FAILED+=("$img")
  fi
done

echo
if [ ${#FAILED[@]} -eq 0 ]; then
  echo "全部镜像已就绪。"
  exit 0
fi

echo "以下镜像拉取失败："
for f in "${FAILED[@]}"; do
  echo "  - $f"
done
cat <<'EOF'

可选处理方式：
  1) 给 Docker 配置镜像加速（/etc/docker/daemon.json 的 registry-mirrors 字段）后重试
  2) 指定自定义加速源后重试：
     DOCKER_MIRRORS="你的加速地址" bash scripts/docker/pull_images.sh
EOF
exit 1
