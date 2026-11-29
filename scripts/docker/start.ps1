# start.ps1 — EduAgent 一键启动基础设施（拉镜像 + 起容器 + 等健康检查）
#
# 用法：
#   scripts\docker\start.bat                 # 全量启动
#   scripts\docker\start.bat -SkipPull       # 跳过镜像拉取
#   scripts\docker\start.bat -Services postgres,redis   # 只起指定服务
#   -NoWait                                   # 不等健康检查（旧版 compose 兜底用）

#Requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$SkipPull,
    [switch]$NoWait,
    [string[]]$Services
)

$ErrorActionPreference = 'Continue'

# ── 定位项目根目录（本脚本位于 scripts/docker/）──
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $root

function Info  { param($m) Write-Host "[信息] $m" -ForegroundColor Cyan }
function Ok    { param($m) Write-Host "[完成] $m" -ForegroundColor Green }
function Warn  { param($m) Write-Host "[警告] $m" -ForegroundColor Yellow }
function Fail  { param($m) Write-Host "[错误] $m" -ForegroundColor Red }

Write-Host '========================================' -ForegroundColor Cyan
Write-Host ' EduAgent 基础设施启动' -ForegroundColor Cyan
Write-Host '========================================' -ForegroundColor Cyan

# ── 1. 检查 Docker ──
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail '未找到 docker 命令，请先安装并启动 Docker Desktop。'
    exit 1
}
docker version --format '{{.Server.Version}}' *> $null
if ($LASTEXITCODE -ne 0) {
    Fail 'Docker 守护进程未运行，请先启动 Docker Desktop 并等待其就绪。'
    exit 1
}

# ── 2. 选择环境变量文件（backend/config.py 读 .env，兼容历史 .env.local）──
$envFile = $null
foreach ($f in @('.env', '.env.local')) {
    if (Test-Path (Join-Path $root $f)) { $envFile = $f; break }
}
if (-not $envFile) {
    if (Test-Path (Join-Path $root '.env.example')) {
        Copy-Item '.env.example' '.env'
        Warn '未找到 .env，已从 .env.example 复制生成。'
        Warn '如要使用自己的数据库账号 / DeepSeek Key，请编辑 .env 后重新运行。'
        $envFile = '.env'
    } else {
        Fail '未找到 .env 或 .env.local，请先创建环境变量文件。'
        exit 1
    }
}
Info "使用环境变量文件：$envFile"

# 必填项校验（缺了容器起不来，提前给出明确提示）
$envText = Get-Content -Path (Join-Path $root $envFile) -Raw
foreach ($key in @('DB_USER', 'DB_PASSWORD')) {
    if ($envText -notmatch "(?m)^\s*$key\s*=\s*\S+") {
        Fail "$envFile 中缺少必填项 $key，请补全后重试。"
        exit 1
    }
}

# ── 3. 探测 compose 命令（优先 v2 插件）──
$composeExe = 'docker'
$composeArgs = @()
docker compose version *> $null
if ($LASTEXITCODE -eq 0) {
    $composeArgs = @('compose')
} else {
    $composeExe = 'docker-compose'
    if (-not (Get-Command docker-compose -ErrorAction SilentlyContinue)) {
        Fail '未找到 docker compose，请升级 Docker Desktop 或安装 docker-compose。'
        exit 1
    }
}

# ── 4. 拉取镜像 ──
if ($SkipPull) {
    Info '已跳过镜像拉取（-SkipPull）'
} else {
    Info '拉取基础镜像（失败会自动切换国内加速源）...'
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'pull_images.ps1')
    if ($LASTEXITCODE -ne 0) {
        Warn '部分镜像拉取失败，启动可能卡住。可先解决镜像问题再重试。'
    }
}

# ── 5. 启动容器 ──
$upArgs = @('--env-file', $envFile, 'up', '-d')
if (-not $NoWait) { $upArgs += @('--wait', '--wait-timeout', '300') }
$upArgs += $Services

Info '启动容器...'
& $composeExe @composeArgs @upArgs

if ($LASTEXITCODE -ne 0 -and -not $NoWait) {
    # 健康检查超时或旧版 compose 不支持 --wait 时的兜底
    Warn '带健康检查启动失败，改为普通启动。'
    & $composeExe @composeArgs --env-file $envFile up -d @Services
}

# ── 6. 输出状态 ──
Write-Host ''
& $composeExe @composeArgs --env-file $envFile ps
Write-Host ''

Write-Host '----------------------------------------' -ForegroundColor Cyan
Write-Host ' 服务地址' -ForegroundColor Cyan
Write-Host '----------------------------------------' -ForegroundColor Cyan
Write-Host ' PostgreSQL    localhost:5433   (库 eduagent)'
Write-Host ' Redis         localhost:6380'
Write-Host ' MinIO API     localhost:9002'
Write-Host ' MinIO 控制台  http://localhost:9003   (minioadmin / minioadmin)'
Write-Host ' Milvus        localhost:19531'
Write-Host ' Attu 控制台   http://localhost:30000'
Write-Host ''
Write-Host '后续（首次运行）：' -ForegroundColor Yellow
Write-Host '   python scripts\_01_init_milvus.py'
Write-Host '   python scripts\_04_seed_data.py'
Write-Host '   python scripts\_05_seed_standard_exam.py'
Write-Host '   uvicorn backend.main:app --host 0.0.0.0 --port 8000'
Write-Host ''
