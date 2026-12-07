# Registers a Windows Scheduled Task that auto-starts the standalone
# wallpaper host (host_app.py: slideshow on every monitor + tray icon +
# RGB sync) at every login. (Earlier versions ran under Wallpaper Engine
# with a separate "MTG Wallpaper Server" task; install.ps1 removes that.)
#
# install.ps1 runs this for you. To run it by hand: once, in PowerShell,
# in the folder that holds host.bat.
#
# To remove this task later:
#   Unregister-ScheduledTask -TaskName "MTG Wallpaper Host" -Confirm:$false

$ErrorActionPreference = "Stop"

$taskName  = "MTG Wallpaper Host"
$scriptDir = $PSScriptRoot
$batchPath = Join-Path $scriptDir "host.bat"

if (-not (Test-Path $batchPath)) {
    Write-Error "Cannot find host.bat next to this script ($batchPath)."
    exit 1
}

$action = New-ScheduledTaskAction `
    -Execute "cmd.exe" `
    -Argument "/c `"$batchPath`"" `
    -WorkingDirectory $scriptDir

$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME

$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopIfGoingOnBatteries `
    -AllowStartIfOnBatteries `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Days 365) `
    -MultipleInstances IgnoreNew

$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Principal $principal `
    -Description "Runs the standalone MTG wallpaper host (per-monitor slideshow, tray icon, RGB sync), no Wallpaper Engine required."

Write-Host ""
Write-Host "Registered scheduled task: $taskName"
Write-Host "  Triggers:  At logon for user $env:USERNAME"
Write-Host "  Script:    $batchPath"
Write-Host ""
Write-Host "Start it now (no need to log out):"
Write-Host "  Start-ScheduledTask -TaskName '$taskName'"
Write-Host ""
Write-Host "If you had the old Wallpaper Engine server task registered, it's no longer needed:"
Write-Host "  Unregister-ScheduledTask -TaskName 'MTG Wallpaper Server' -Confirm:`$false"
