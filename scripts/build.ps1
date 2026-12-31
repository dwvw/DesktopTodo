# 一键打包为单文件 exe（Windows）
# 用法：powershell -ExecutionPolicy Bypass -File scripts\build.ps1
$ErrorActionPreference = "Stop"

$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

Write-Host "==> 安装构建依赖" -ForegroundColor Cyan
python -m pip install -r requirements-dev.txt

Write-Host "==> 使用 PyInstaller 构建" -ForegroundColor Cyan
python -m PyInstaller --noconfirm --clean DesktopTodo.spec

$exe = Join-Path $root "dist\DesktopTodo.exe"
if (Test-Path $exe) {
    $size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Host "==> 构建完成: $exe ($size MB)" -ForegroundColor Green
} else {
    Write-Error "构建失败：未找到 dist\DesktopTodo.exe"
}
