$ErrorActionPreference = "Stop"
$env:NEXT_TELEMETRY_DISABLED = "1"

$Root = Split-Path -Parent $PSScriptRoot
$ApiDir = Join-Path $Root "services\api"
$WebDir = Join-Path $Root "apps\web"
$PythonExe = Join-Path $ApiDir ".venv\Scripts\python.exe"
$LintImportsExe = Join-Path $ApiDir ".venv\Scripts\lint-imports.exe"
$DbPath = Join-Path $Root "data\app.db"

Write-Host "=== [1/6] 构建 Design Tokens ==="
node (Join-Path $Root "packages\design-tokens\build-tokens.mjs")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "`n=== [2/6] Alembic 空库 upgrade -> downgrade -> upgrade ==="
Remove-Item -Path "$DbPath*" -Force -ErrorAction SilentlyContinue
Push-Location $ApiDir
try {
    & $PythonExe -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $PythonExe -m alembic downgrade base
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $PythonExe -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "`n=== [3/6] 校验 SQLite WAL 模式 ==="
    $wal = & $PythonExe -c "import sqlite3; c=sqlite3.connect(r'$DbPath'); print(c.execute('PRAGMA journal_mode').fetchone()[0])"
    if ($wal.Trim() -ne "wal") {
        throw "PRAGMA journal_mode 期望为 wal，实际为: $wal"
    }
    Write-Host "PRAGMA journal_mode = $wal"

    Write-Host "`n=== [4/6] Ruff + Import-Linter ==="
    & $PythonExe -m ruff check app tests
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $LintImportsExe
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

    Write-Host "`n=== [5/6] Pytest 单元测试 ==="
    & $PythonExe -m pytest tests -v
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

Write-Host "`n=== [6/6] 前端 Typecheck 与 Build ==="
Push-Location $WebDir
try {
    Remove-Item -Path ".next\types" -Recurse -Force -ErrorAction SilentlyContinue
    npx.cmd next typegen
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    npm.cmd run typecheck
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    npm.cmd run build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    Pop-Location
}

Write-Host "`n全部本地验收检查通过！"
