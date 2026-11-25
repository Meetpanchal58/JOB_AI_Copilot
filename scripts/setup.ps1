# One-time setup on Windows (PowerShell). Run from the repository root:
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

function Invoke-Checked([scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "Setup command failed with exit code ${LASTEXITCODE}: $Command" }
}

$py = if ($env:PYTHON) { $env:PYTHON } else { "py" }
Invoke-Checked { & $py -c "import sys; assert sys.version_info >= (3, 11), 'Python 3.11 or newer is required'" }
if (-not (Test-Path ".venv\Scripts\python.exe")) { Invoke-Checked { & $py -m venv .venv } }
$venvPython = ".\.venv\Scripts\python.exe"
Invoke-Checked { & $venvPython -m pip install --upgrade pip }
Invoke-Checked { & $venvPython -m pip install -r requirements.txt }
Invoke-Checked { & $venvPython -m playwright install chromium }
if (-not (Test-Path ".env")) { Copy-Item .env.example .env }
Invoke-Checked { & $venvPython scripts\init_private.py }
Invoke-Checked { & $venvPython -m alembic upgrade head }
Write-Host ""
Write-Host "Done. Start the app with:"
Write-Host "  .\.venv\Scripts\Activate.ps1; uvicorn backend.main:app --host 127.0.0.1 --port 8000"
Write-Host "then open http://localhost:8000"
