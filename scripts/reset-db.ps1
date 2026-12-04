$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$ResetScript = Join-Path $PSScriptRoot "reset_db.py"

if (-not (Test-Path $Python)) {
    $PythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if ($PythonCommand) {
        $Python = $PythonCommand.Source
    } else {
        Write-Error "Python was not found. Create .venv and install backend requirements first."
        exit 1
    }
}

Write-Host ""
Write-Host "Xinglv local database reset" -ForegroundColor Cyan
Write-Host "Stop the services started by npm run dev (press Ctrl+C) before continuing."
Write-Host "The current SQLite database will be backed up and then removed."
Write-Host "The backup includes uploaded PDF files, resume records, and version history."
Write-Host "The backup will be kept under the repository backups folder."
Write-Host ""

& $Python $ResetScript
if ($LASTEXITCODE -ne 0) {
    Write-Error "Database reset failed. Review the error messages above."
    exit $LASTEXITCODE
}
