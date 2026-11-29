# stop.ps1 — EduAgent 基础设施停止
#
# 用法：
#   scripts\docker\stop.bat              # 停止并删除容器（数据卷保留）
#   scripts\docker\stop.bat -Volumes     # 连同数据卷一起删除（会清空数据库！）

#Requires -Version 5.1
[CmdletBinding()]
param(
    [switch]$Volumes
)

$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Set-Location $root

$envFile = $null
foreach ($f in @('.env', '.env.local')) {
    if (Test-Path (Join-Path $root $f)) { $envFile = $f; break }
}

$composeExe = 'docker'
$composeArgs = @()
docker compose version *> $null
if ($LASTEXITCODE -eq 0) {
    $composeArgs = @('compose')
} else {
    $composeExe = 'docker-compose'
}

$downArgs = @()
if ($envFile) { $downArgs += @('--env-file', $envFile) }
$downArgs += @('down', '--remove-orphans')
if ($Volumes) {
    Write-Host '[警告] 将删除数据卷，PostgreSQL / Milvus 数据会全部丢失。' -ForegroundColor Red
    $downArgs += '--volumes'
}

Write-Host '[信息] 停止容器...' -ForegroundColor Cyan
& $composeExe @composeArgs @downArgs

if ($LASTEXITCODE -eq 0) {
    Write-Host '[完成] 已停止。' -ForegroundColor Green
} else {
    Write-Host '[错误] 停止失败，请检查输出。' -ForegroundColor Red
    exit 1
}
