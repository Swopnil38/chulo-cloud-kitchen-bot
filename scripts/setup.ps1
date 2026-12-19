# One-command setup for Windows 10/11 (PowerShell).
#
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -NoSeed -Prod
#
# Steps: find Python 3.11+, create .venv, install packages, create .env (random secrets),
# load demo data into a NEW database, validate the menu, run the doctor.
# Safe to run again: it never overwrites .env values or an existing database.
param(
    [switch]$NoSeed,
    [switch]$Prod
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$Venv = if ($env:VENV) { $env:VENV } else { ".venv" }

function Step([string]$Text) { Write-Host ""; Write-Host "==> $Text" -ForegroundColor Cyan }
function Invoke-Checked([string]$Exe, [string[]]$ArgList) {
    & $Exe @ArgList
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $Exe $($ArgList -join ' ')" }
}

Step "Finding Python 3.11 or newer"
$Py = $null
$PyArgs = @()
$candidates = @(@("py", "-3.13"), @("py", "-3.12"), @("py", "-3.11"), @("python"), @("python3"))
foreach ($c in $candidates) {
    $exe = $c[0]
    $extra = @($c | Select-Object -Skip 1)
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    & $exe @extra -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>$null
    if ($LASTEXITCODE -eq 0) { $Py = $exe; $PyArgs = $extra; break }
}
if (-not $Py) {
    Write-Error "Python 3.11+ not found. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH') or: winget install Python.Python.3.13"
    exit 1
}
& $Py @PyArgs --version

Step "Creating virtual environment in $Venv"
$VPy = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $VPy)) { Invoke-Checked $Py ($PyArgs + @("-m", "venv", $Venv)) }
else { Write-Host "$Venv already exists" }

Step "Installing packages"
$Extras = if ($Prod) { "." } else { ".[dev]" }
Invoke-Checked $VPy @("-m", "pip", "install", "--disable-pip-version-check", "-q", "-U", "pip")
Invoke-Checked $VPy @("-m", "pip", "install", "--disable-pip-version-check", "-q", "-e", $Extras)

Step "Preparing .env"
Invoke-Checked $VPy @("-m", "scripts.setup_env")

Step "Checking the menu"
Invoke-Checked $VPy @("-m", "scripts.seed", "--check-menu") | Out-Null
Write-Host "data\menu.yaml is valid"

Step "Database"
$DbFile = & $VPy -c "from app.config import get_settings; from scripts.backup import sqlite_path; p = sqlite_path(get_settings().database_url); print(p or '')"
if ($DbFile -and (Test-Path $DbFile)) {
    Write-Host "$DbFile already exists: left unchanged"
} elseif (-not $NoSeed) {
    Invoke-Checked $VPy @("-m", "scripts.seed", "--orders", "12")
    Write-Host "Demo orders loaded. Before going live run: .venv\Scripts\python -m scripts.reset_db"
} else {
    Invoke-Checked $VPy @("-c", "from app.config import get_settings; from app.db.base import init_db, make_engine; e = make_engine(get_settings().database_url); init_db(e); e.dispose()")
    Write-Host "Empty database created"
}

Step "Doctor"
& $VPy -m scripts.doctor
if ($LASTEXITCODE -ne 0) { Write-Host "(fix the FAIL lines above, then run: .venv\Scripts\python -m scripts.doctor)" }

Write-Host ""
Write-Host "Setup finished. Next:"
Write-Host "  .venv\Scripts\python -m scripts.chat_cli --no-llm   # chat with the bot here"
Write-Host "  scripts\run.ps1                                     # start the web app"
Write-Host "Going live: docs\OWNER_CHECKLIST.md"
