# Registers a Windows Scheduled Task that auto-starts the standalone
# wallpaper host (host_app.py: slideshow on every monitor + tray icon +
# RGB sync) at every login. This replaces BOTH the old Wallpaper Engine
# wallpaper subscription and the separate "MTG Wallpaper Server" task
# registered by register-serve-task.ps1 - host_app.py reads images
# straight off disk, no HTTP server needed.
#
# install.ps1 runs this for you. To run it by hand: once, in PowerShell,
# in the folder that holds host.bat. If
# you're migrating off Wallpaper Engine: unsubscribe/remove the WE
# wallpaper first, and unregister the old server task:
#   Unregister-ScheduledTask -TaskName "MTG Wallpaper Server" -Confirm:$false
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
