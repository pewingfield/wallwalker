# Registers a Windows Scheduled Task that refreshes the MTG wallpaper folder
# every Sunday at 3am. Run this once, in PowerShell, from the folder where
# you put mtg_wallpapers.py and update.bat.
#
# Usage:
#   1. Right-click PowerShell -> Run as Administrator (only needed if you want
#      the task to run when you're logged out; otherwise a normal shell works).
#   2. cd to the folder containing this script.
#   3. .\register-task.ps1
#
# To remove the task later:
#   Unregister-ScheduledTask -TaskName "MTG Wallpaper Update" -Confirm:$false

$ErrorActionPreference = "Stop"

$taskName   = "MTG Wallpaper Update"
$scriptDir  = $PSScriptRoot
$batchPath  = Join-Path $scriptDir "update.bat"

if (-not (Test-Path $batchPath)) {
    Write-Error "Cannot find update.bat next to this script ($batchPath)."
    exit 1
}

# Run the .bat in its own folder so relative paths in mtg_wallpapers.py resolve.
$action = New-ScheduledTaskAction `
    -Execute "cmd.exe" `
    -Argument "/c `"$batchPath`"" `
    -WorkingDirectory $scriptDir

# Weekly, Sunday 3am. Adjust -DaysOfWeek / -At to taste.
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 3am

$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -DontStopIfGoingOnBatteries `
    -AllowStartIfOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 12)

# If the task already exists, replace it.
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Refreshes Scryfall card art wallpapers weekly."

Write-Host ""
Write-Host "Registered scheduled task: $taskName"
Write-Host "  Runs:    Every Sunday at 3:00 AM"
Write-Host "  Script:  $batchPath"
Write-Host ""
Write-Host "Run it now to test:"
Write-Host "  Start-ScheduledTask -TaskName '$taskName'"
Write-Host ""
Write-Host "Remove it later:"
Write-Host "  Unregister-ScheduledTask -TaskName '$taskName' -Confirm:`$false"
