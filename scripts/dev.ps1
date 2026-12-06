$ErrorActionPreference = "Stop"
$env:NEXT_TELEMETRY_DISABLED = "1"

$Root = Split-Path -Parent $PSScriptRoot
$ApiDir = Join-Path $Root "services\api"
$WebDir = Join-Path $Root "apps\web"
$PythonExe = Join-Path $ApiDir ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    throw "未找到后端虚拟环境: $PythonExe"
}

Write-Host "==> 构建 Design Tokens..."
node (Join-Path $Root "packages\design-tokens\build-tokens.mjs")

Write-Host "==> 执行 Alembic 数据库迁移..."
Push-Location $ApiDir
try {
    & $PythonExe -m alembic upgrade head
} finally {
    Pop-Location
}

Write-Host "==> 启动后端 FastAPI (http://127.0.0.1:8000)..."
$ApiProc = Start-Process -FilePath $PythonExe `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000", "--reload" `
    -WorkingDirectory $ApiDir `
    -PassThru

Write-Host "==> 启动前端 Next.js (http://127.0.0.1:3000)..."
$WebProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev" `
    -WorkingDirectory $WebDir `
    -PassThru

Write-Host "服务已启动。按 Ctrl+C 停止（或关闭进程 $($ApiProc.Id) / $($WebProc.Id)）。"
try {
    Wait-Process -Id $ApiProc.Id, $WebProc.Id
} finally {
    if (-not $ApiProc.HasExited) { Stop-Process -Id $ApiProc.Id -Force -ErrorAction SilentlyContinue }
    if (-not $WebProc.HasExited) { Stop-Process -Id $WebProc.Id -Force -ErrorAction SilentlyContinue }
}
