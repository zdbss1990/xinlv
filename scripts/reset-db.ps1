$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$ResetScript = Join-Path $PSScriptRoot "reset_db.py"

if (-not (Test-Path $Python)) {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($PythonCommand) {
        $Python = $PythonCommand.Source
    } else {
        Write-Error "找不到 Python。请先按 README 创建 .venv 并安装后端依赖。"
        exit 1
    }
}

Write-Host ""
Write-Host "行履本地数据库安全清理" -ForegroundColor Cyan
Write-Host "注意：请先在运行 npm run dev 的终端按 Ctrl+C 停止前后端。"
Write-Host "本操作会备份 SQLite 数据库，然后清空当前数据库。"
Write-Host "备份中包含上传的 PDF 原件、简历记录和历史版本。"
Write-Host "清理后应用内的旧记录不会自动显示；备份不会被删除。"
Write-Host ""

& $Python $ResetScript
if ($LASTEXITCODE -ne 0) {
    Write-Error "数据库清理未完成，请检查上方错误信息。"
    exit $LASTEXITCODE
}
