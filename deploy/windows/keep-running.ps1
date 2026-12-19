# Runs a command forever, restarting it 5 seconds after it stops.
# Used by the scheduled tasks from install-tasks.ps1. Output goes to data\logs\<Name>.log.
param(
    [Parameter(Mandatory = $true)][string]$Name,
    [Parameter(Mandatory = $true)][string]$Exe,
    [string[]]$ArgList = @()
)
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Root
$LogDir = Join-Path $Root "data\logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$Log = Join-Path $LogDir "$Name.log"
while ($true) {
    Add-Content -Path $Log -Value "$(Get-Date -Format s) starting: $Exe $($ArgList -join ' ')"
    & $Exe @ArgList *>> $Log
    Add-Content -Path $Log -Value "$(Get-Date -Format s) stopped (exit $LASTEXITCODE); restarting in 5 s"
    Start-Sleep -Seconds 5
}
