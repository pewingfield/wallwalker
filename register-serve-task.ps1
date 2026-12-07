# Registers a Windows Scheduled Task that auto-starts the wallpaper HTTP
# server at every login. Run this once in PowerShell, in the folder that
# holds serve_wallpapers.bat.
#
# To remove later:
#   Unregister-ScheduledTask -TaskName "MTG Wallpaper Server" -Confirm:$false

$ErrorActionPreference = "Stop"

$taskName  = "MTG Wallpaper Server"
$scriptDir = $PSScriptRoot
$batchPath = Join-Path $scriptDir "serve_wallpapers.bat"

if (-not (Test-Path $batchPath)) {
    Write-Error "Cannot find serve_wallpapers.bat next to this script ($batchPath)."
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
    -Description "Serves the MTG wallpaper folder over loopback HTTP for the WE slideshow."

Write-Host ""
Write-Host "Registered scheduled task: $taskName"
Write-Host "  Triggers:  At logon for user $env:USERNAME"
Write-Host "  Script:    $batchPath"
Write-Host ""
Write-Host "Start it now (no need to log out):"
Write-Host "  Start-ScheduledTask -TaskName '$taskName'"
