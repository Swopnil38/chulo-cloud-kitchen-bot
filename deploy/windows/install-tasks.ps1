# Register the kitchen bot (and the Cloudflare tunnel) as Scheduled Tasks that start at logon.
#
#   powershell -ExecutionPolicy Bypass -File deploy\windows\install-tasks.ps1
#   powershell -ExecutionPolicy Bypass -File deploy\windows\install-tasks.ps1 -NoTunnel
#   powershell -ExecutionPolicy Bypass -File deploy\windows\install-tasks.ps1 -Uninstall
#
# Run it from a normal PowerShell window as the user who is logged in on the kitchen PC.
# See docs/DEPLOYMENT.md (Windows section).
param(
    [switch]$Uninstall,
    [switch]$NoTunnel,
    [string]$TunnelConfig = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$AppTask = "KitchenBot App"
$TunnelTask = "KitchenBot Tunnel"

if ($Uninstall) {
    foreach ($t in @($AppTask, $TunnelTask)) {
        if (Get-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue) {
            Stop-ScheduledTask -TaskName $t -ErrorAction SilentlyContinue
            Unregister-ScheduledTask -TaskName $t -Confirm:$false
            Write-Host "Removed task '$t'"
        }
    }
    exit 0
}

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "No virtual environment found. Run scripts\setup.ps1 first."
    exit 1
}
$Keeper = Join-Path $Root "deploy\windows\keep-running.ps1"
$User = "$env:USERDOMAIN\$env:USERNAME"

function Register-KeepRunning([string]$TaskName, [string]$Name, [string]$Exe, [string[]]$ArgList) {
    $joined = ($ArgList | ForEach-Object { "'" + ($_ -replace "'", "''") + "'" }) -join ","
    $command = "& '$Keeper' -Name '$Name' -Exe '$Exe' -ArgList @($joined)"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command `"$command`"" `
        -WorkingDirectory $Root
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $User
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
    $principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
        -Settings $settings -Principal $principal -Force | Out-Null
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Registered and started task '$TaskName'"
}

Register-KeepRunning $AppTask "windows-app" $Python @("-m", "scripts.serve")

if (-not $NoTunnel) {
    if (-not $TunnelConfig) { $TunnelConfig = Join-Path $Root "deploy\cloudflared\config.yml" }
    $Cloudflared = (Get-Command cloudflared -ErrorAction SilentlyContinue).Source
    if (-not $Cloudflared) {
        Write-Warning "cloudflared not found (winget install --id Cloudflare.cloudflared). Tunnel task skipped."
    } elseif (-not (Test-Path $TunnelConfig)) {
        Write-Warning "$TunnelConfig not found (copy deploy\cloudflared\config.example.yml). Tunnel task skipped."
    } else {
        Register-KeepRunning $TunnelTask "windows-tunnel" $Cloudflared `
            @("tunnel", "--no-autoupdate", "--config", $TunnelConfig, "run")
    }
}
Write-Host "Done. Check with: Get-ScheduledTask -TaskName 'KitchenBot*'"
Write-Host "Ollama for Windows starts by itself at logon (tray icon)."
