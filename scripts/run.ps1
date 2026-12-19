# Start the kitchen bot (Windows). Usage: powershell -ExecutionPolicy Bypass -File scripts\run.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Venv = if ($env:VENV) { $env:VENV } else { ".venv" }
$Python = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "No virtual environment at $Venv. Run scripts\setup.ps1 first."
    exit 1
}
New-Item -ItemType Directory -Force -Path "data\logs" | Out-Null
& $Python -m scripts.serve @args
exit $LASTEXITCODE
