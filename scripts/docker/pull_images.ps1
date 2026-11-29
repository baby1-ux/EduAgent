# pull_images.ps1 — EduAgent 基础镜像拉取（Docker Hub 直连失败时自动切国内加速源）
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\docker\pull_images.ps1
#   自定义加速源：$env:DOCKER_MIRRORS="docker.m.daocloud.io,docker.1ms.run"; .\pull_images.ps1
#
# 说明：加速源拉下来的镜像会被 docker tag 回原始名字，compose 文件无需改动。

#Requires -Version 5.1

$ErrorActionPreference = 'Continue'

# 项目用到的全部镜像，改这里即可
$images = @(
    'postgres:15-alpine',
    'redis:7-alpine',
    'quay.io/coreos/etcd:v3.5.5',
    'minio/minio:latest',
    'milvusdb/milvus:v2.4.4',
    'zilliz/attu:v2.4.12'
)

# 镜像加速前缀，按顺序尝试
if ($env:DOCKER_MIRRORS) {
    $mirrors = $env:DOCKER_MIRRORS -split '[,;\s]+' | Where-Object { $_ }
} else {
    $mirrors = @(
        'docker.m.daocloud.io',
        'docker.1ms.run',
        'dockerpull.org',
        'dockerproxy.net'
    )
}

Write-Host '========================================' -ForegroundColor Cyan
Write-Host ' EduAgent 基础镜像拉取' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan

# 先确认 Docker 可用，避免每个镜像都刷一遍同样的错误
docker version --format '{{.Server.Version}}' *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host '[错误] Docker 未运行或未安装，请先启动 Docker Desktop。' -ForegroundColor Red
    exit 1
}

$failed = @()

foreach ($img in $images) {
    # 本地已有就不重复拉
    docker image inspect $img *> $null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[跳过] $img 已存在" -ForegroundColor DarkGray
        continue
    }

    Write-Host "[拉取] $img" -ForegroundColor Yellow
    docker pull $img
    if ($LASTEXITCODE -eq 0) {
        Write-Host "[完成] $img" -ForegroundColor Green
        continue
    }

    # 直连失败 → 依次尝试加速源
    $ok = $false
    foreach ($m in $mirrors) {
        $src = "$m/$img"
        Write-Host "[回退] 尝试加速源 $src" -ForegroundColor Yellow
        docker pull $src
        if ($LASTEXITCODE -eq 0) {
            # 拉回原名，保证 compose 里的 image 字段不用改
            docker tag $src $img
            Write-Host "[完成] $img（来自 $m）" -ForegroundColor Green
            $ok = $true
            break
        }
    }

    if (-not $ok) {
        Write-Host "[失败] $img 所有镜像源均不可用" -ForegroundColor Red
        $failed += $img
    }
}

Write-Host ''
if ($failed.Count -eq 0) {
    Write-Host '全部镜像已就绪。' -ForegroundColor Green
    exit 0
}

Write-Host '以下镜像拉取失败：' -ForegroundColor Red
$failed | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
Write-Host ''
Write-Host '可选处理方式：' -ForegroundColor Yellow
Write-Host '  1) 给 Docker Desktop 配置镜像加速（Settings → Docker Engine 的 registry-mirrors 字段）后重试'
Write-Host '  2) 指定自定义加速源后重试：'
Write-Host '     $env:DOCKER_MIRRORS="你的加速地址"; .\pull_images.ps1'
exit 1
