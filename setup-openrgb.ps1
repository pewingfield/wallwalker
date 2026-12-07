# Sets up OpenRGB as the host's RGB backend for Corsair / Lian Li / other
# fans, RAM, motherboard and case lighting. Run by install.ps1 (if you say
# yes) and by the tray's "Set up OpenRGB..." item. Safe to re-run.
#
# What it does:
#   1. Installs OpenRGB with winget if it isn't already installed
#   2. Registers an on-demand Scheduled Task, "MTG Wallpapers OpenRGB",
#      that starts OpenRGB as a background SDK server (no window, no tray
#      icon), elevated. RAM and motherboard lighting sit on the SMBus, which
#      OpenRGB can only reach as administrator; running it through a
#      highest-privilege task means the host can start it with no UAC
#      prompt each time.
#   3. Starts it once so you can check your devices show up.
#
# The task has no trigger: OpenRGB only runs when the host starts it,
# i.e. when RGB sync is turned on. With sync off, OpenRGB never touches
# your hardware, so iCUE / L-Connect / Synapse keep full control.
#
# Needs administrator once (to register an elevated task); it re-launches
# itself elevated and you'll get one UAC prompt.

param(
    [switch]$Elevated,
    [string]$ForUser = $env:USERNAME
)

$ErrorActionPreference = "Stop"
$taskName = "MTG Wallpapers OpenRGB"

function Step($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
    if ($Elevated) { Write-Error "Couldn't get administrator rights - OpenRGB setup needs them once."; exit 1 }
    Write-Host "OpenRGB setup needs administrator rights once - approve the UAC prompt."
    $proc = Start-Process powershell -Verb RunAs -Wait -PassThru -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"", "-Elevated", "-ForUser", $env:USERNAME)
    exit $proc.ExitCode
}

function Find-OpenRGB {
    $candidates = @(
        (Join-Path $env:ProgramFiles "OpenRGB\OpenRGB.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "OpenRGB\OpenRGB.exe"),
        (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\OpenRGB.exe")
    )
    foreach ($c in $candidates) { if ($c -and (Test-Path -LiteralPath $c)) { return $c } }
    # Installer builds register an uninstall entry; portable winget installs land under Packages.
    $keys = "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*",
            "HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*",
            "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*"
    foreach ($entry in Get-ItemProperty $keys -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -like "OpenRGB*" }) {
        if ($entry.InstallLocation) {
            $exe = Join-Path $entry.InstallLocation "OpenRGB.exe"
            if (Test-Path -LiteralPath $exe) { return $exe }
        }
        if ($entry.DisplayIcon) {
            $exe = ($entry.DisplayIcon -split ",")[0].Trim('"')
            if ($exe -like "*OpenRGB.exe" -and (Test-Path -LiteralPath $exe)) { return $exe }
        }
    }
    $pkgRoot = Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages"
    if (Test-Path $pkgRoot) {
        $hit = Get-ChildItem $pkgRoot -Directory -Filter "OpenRGB.OpenRGB*" -ErrorAction SilentlyContinue |
            ForEach-Object { Get-ChildItem $_.FullName -Recurse -Filter "OpenRGB.exe" -ErrorAction SilentlyContinue } |
            Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    return $null
}

# --- 1. Install ---------------------------------------------------------------
Step "Looking for OpenRGB"
$exe = Find-OpenRGB
if (-not $exe) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Error "OpenRGB isn't installed and winget isn't available. Install it from https://openrgb.org/releases.html, then re-run this."
        exit 1
    }
    $ans = Read-Host "  OpenRGB isn't installed. Install it now with winget? [Y/n]"
    if ($ans -ne "" -and $ans -notmatch "^[Yy]") { Write-Host "  Skipped."; exit 0 }
    winget install -e --id OpenRGB.OpenRGB --accept-source-agreements --accept-package-agreements
    $exe = Find-OpenRGB
    if (-not $exe) {
        Write-Error "winget finished but OpenRGB.exe wasn't found. Install it from https://openrgb.org/releases.html and re-run this."
        exit 1
    }
}
Write-Host "  $exe"

# --- 2. Elevated on-demand task ------------------------------------------------
Step "Registering the '$taskName' task"
# Running OpenRGB alongside iCUE / L-Connect / Aura can confuse devices on
# the shared SMBus (OpenRGB's FAQ says only one app should use it at once).
foreach ($name in "iCUE", "LConnect3", "L-Connect 3", "LianLi.LConnect", "LightingService") {
    if (Get-Process -Name $name -ErrorAction SilentlyContinue) {
        Write-Host "  Note: $name is running. While RGB sync is on it may fight OpenRGB for the same devices -" -ForegroundColor Yellow
        Write-Host "  if lights flicker, close it (or turn off its control of those devices)." -ForegroundColor Yellow
    }
}
# --server alone: a headless SDK server, which is all sync needs. (The
# tray-icon variant, --gui --startminimized --server, came up with no
# icon when launched from the elevated task on Windows 11 25H2 - just a
# windowless process - so there's no point asking for a GUI.)
$action = New-ScheduledTaskAction -Execute $exe -Argument "--server" -WorkingDirectory (Split-Path $exe)
$principal = New-ScheduledTaskPrincipal -UserId $ForUser -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
}
Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings `
    -Description "Started on demand by MTG Wallpapers when RGB sync is on: OpenRGB as a background SDK server." | Out-Null
Write-Host "  Registered (no trigger - the wallpaper host starts it when RGB sync is turned on)"

# --- 3. First run --------------------------------------------------------------
Step "Starting OpenRGB"
Start-ScheduledTask -TaskName $taskName
Write-Host "  OpenRGB is starting in the background (no window). The first launch can take a minute while"
Write-Host "  it installs its hardware driver and detects devices. To see which devices it found, or to"
Write-Host "  save your 'sync off' look as the 'MTG Wallpapers Off' profile: end OpenRGB in Task Manager,"
Write-Host "  open it from the Start Menu with 'Run as administrator', do that, then close it."
Write-Host ""
Write-Host "Done. Turn on RGB sync from the MTG Wallpapers tray icon." -ForegroundColor Green
if ($Elevated) { Read-Host "Press Enter to close" | Out-Null }
