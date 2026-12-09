# Wallwalker - one-shot installer. Safe to re-run: every step checks
# before it acts.
#
# Easiest: double-click install.bat (it runs this with -ExecutionPolicy
# Bypass so Windows' default script policy doesn't block it). Or, from
# PowerShell in this folder:
#   powershell -ExecutionPolicy Bypass -File .\install.ps1
#
# What it does:
#   1. Finds Python 3 (offers to install it with winget if missing)
#   2. pip installs requirements.txt + requirements-host.txt
#   3. Creates/repairs host_config.json, pointed at your wallpaper folder -
#      or sets up lightweight streaming (no library: a small cache of cards
#      fetched from Scryfall as needed - good for laptops / small drives)
#   4. Full library only: optionally renders it if the folder is empty
#   5. Removes the old Wallpaper Engine-era server task, if registered (earlier versions)
#   6. Registers the at-logon host task (the app refreshes the library itself,
#      weekly - the old separate refresh task is removed if present)
#   7. Adds a Start Menu shortcut (to relaunch after quitting from the tray)
#      and the `wallwalker` command (this folder on your user PATH)
#   8. Offers to set up OpenRGB (fans/RAM/motherboard RGB) - setup-openrgb.ps1
#   9. Starts the host
#
# Options:
#   -WallpaperDir <path>   Full library in this folder (skips the folder prompt)
#   -Lightweight           Streaming mode: no pre-rendered library (see above)
#   -Full                  Full library mode (switches back from streaming)
#   -SkipRender            Never offer to run mtg_wallpapers.py
#   -NoStart               Don't launch the host at the end
#   -SkipOpenRGB           Don't offer the OpenRGB setup
#   -Uninstall             Stop the host, remove its task, the shortcut and the PATH entry
#                          (leaves your wallpapers, config and Python packages)

param(
    [string]$WallpaperDir,
    [switch]$Lightweight,
    [switch]$Full,
    [switch]$SkipRender,
    [switch]$NoStart,
    [switch]$SkipOpenRGB,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$hostTask = "Wallwalker"
# Names from before the rename to Wallwalker, removed when found.
$oldHostTask = "MTG Wallpaper Host"
$oldShortcutPath = Join-Path ([Environment]::GetFolderPath("Programs")) "MTG Wallpapers.lnk"
$updateTask = "MTG Wallpaper Update"
$legacyTask = "MTG Wallpaper Server"
$shortcutPath = Join-Path ([Environment]::GetFolderPath("Programs")) "Wallwalker.lnk"
$configPath = Join-Path $here "host_config.json"
$examplePath = Join-Path $here "host_config.example.json"
$quitRequest = Join-Path $here "host_app.quit"
$utf8NoBom = New-Object System.Text.UTF8Encoding $false

function Step($msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }

function Stop-RunningHost {
    # Graceful first: the host watches for host_app.quit and shuts down
    # properly, handing the RGB devices back. A hard kill would leave
    # OpenRGB devices stuck on the last color, so it's only the fallback.
    $procs = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" |
        Where-Object { $_.CommandLine -like "*wallwalker.py*" -or $_.CommandLine -like "*host_app.py*" })
    if ($procs.Count -eq 0) { return }
    Write-Host "  Asking the running host to quit..."
    New-Item -ItemType File -Path $quitRequest -Force | Out-Null
    $deadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $deadline) {
        $alive = @($procs | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })
        if ($alive.Count -eq 0) { break }
        Start-Sleep -Milliseconds 500
    }
    foreach ($p in $procs) {
        if (Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue) {
            Write-Host "  It didn't exit in time - stopping PID $($p.ProcessId)" -ForegroundColor Yellow
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        }
    }
    Remove-Item $quitRequest -ErrorAction SilentlyContinue
}

function Remove-TaskIfPresent($name) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-Host "  Removed scheduled task: $name"
    }
}

if ($Uninstall) {
    Step "Uninstalling"
    Stop-RunningHost
    Remove-TaskIfPresent $hostTask
    Remove-TaskIfPresent $oldHostTask
    Remove-TaskIfPresent $updateTask
    # Registered elevated by setup-openrgb.ps1, so removing it may need admin.
    try { Remove-TaskIfPresent "MTG Wallpapers OpenRGB" }
    catch { Write-Host "  Couldn't remove the 'MTG Wallpapers OpenRGB' task without admin - remove it in Task Scheduler (OpenRGB itself is left installed)." -ForegroundColor Yellow }
    foreach ($lnkPath in @($shortcutPath, $oldShortcutPath)) {
        if (Test-Path $lnkPath) { Remove-Item $lnkPath; Write-Host "  Removed Start Menu shortcut" }
    }
    $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($userPath) {
        $kept = @($userPath -split ";" | Where-Object { $_ -and ($_.TrimEnd("\") -ne $here.TrimEnd("\")) })
        if ($kept.Count -ne @($userPath -split ";" | Where-Object { $_ }).Count) {
            [Environment]::SetEnvironmentVariable("Path", ($kept -join ";"), "User")
            Write-Host "  Removed this folder from your PATH (the wallwalker command)"
        }
    }

    # What this project downloaded or generated on this machine. The full
    # library (if any) is asked about separately - it can take hours to rebuild.
    $root = if ($env:MTG_WALLPAPER_DIR) { $env:MTG_WALLPAPER_DIR } else { "C:\MTGWallpapers" }
    $cfgNow = $null
    if (Test-Path $configPath) { try { $cfgNow = Get-Content $configPath -Raw | ConvertFrom-Json } catch { } }
    $cache = if ($cfgNow -and $cfgNow.stream_cache_dir) { $cfgNow.stream_cache_dir } else { Join-Path $root "stream-cache" }
    $generated = @($cache, (Join-Path $root ".meta")) | Where-Object { Test-Path -LiteralPath $_ }
    if ($generated) {
        Write-Host "  Downloaded/generated data (streaming cache, fonts, Scryfall metadata):"
        $generated | ForEach-Object { Write-Host "    $_" }
        $ans = Read-Host "  Delete it? [Y/n]"
        if ($ans -eq "" -or $ans -match "^[Yy]") {
            $generated | ForEach-Object { Remove-Item -LiteralPath $_ -Recurse -Force -ErrorAction SilentlyContinue }
            Write-Host "  Deleted."
        }
    }
    $library = Join-Path $root "wallpapers"
    if (Test-Path -LiteralPath $library) {
        $ans = Read-Host "  Also delete the rendered wallpaper library at $library? (rebuilding takes hours) [y/N]"
        if ($ans -match "^[Yy]") { Remove-Item -LiteralPath $library -Recurse -Force -ErrorAction SilentlyContinue; Write-Host "  Deleted." }
    }
    # Remove the install root itself only if that left it empty.
    if ((Test-Path -LiteralPath $root) -and -not (Get-ChildItem -LiteralPath $root -Force -ErrorAction SilentlyContinue)) {
        Remove-Item -LiteralPath $root -Force
    }
    if ([Environment]::GetEnvironmentVariable("MTG_WALLPAPER_DIR", "User")) {
        [Environment]::SetEnvironmentVariable("MTG_WALLPAPER_DIR", $null, "User")
        Write-Host "  Removed the MTG_WALLPAPER_DIR user environment variable"
    }
    Write-Host ""
    Write-Host "Done. This folder (with host_config.json), OpenRGB and the installed Python packages were left in place;"
    Write-Host "delete this folder yourself to finish removing it."
    exit 0
}

# --- 1. Python --------------------------------------------------------------
Step "Finding Python 3"

function Find-Python {
    foreach ($exe in @("py", "python")) {
        if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
        # 'py' is the Windows launcher and needs -3; plain 'python' may be the
        # Microsoft Store stub, which the version check below filters out.
        $extra = @()
        if ($exe -eq "py") { $extra = @("-3") }
        try {
            $out = & $exe @extra -c "import sys; print(sys.executable); print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $out.Count -ge 2) {
                $ver = [version]$out[1]
                if ($ver -ge [version]"3.9") { return $out[0].Trim() }
            }
        } catch { }
    }
    return $null
}

$python = Find-Python
if (-not $python) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        $ans = Read-Host "  Python 3.9+ not found. Install Python 3.12 with winget now? [Y/n]"
        if ($ans -eq "" -or $ans -match "^[Yy]") {
            winget install --id Python.Python.3.12 -e --accept-source-agreements --accept-package-agreements
            $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
            $python = Find-Python
        }
    }
    if (-not $python) {
        Write-Error "Python 3.9+ is required. Install it from https://www.python.org/downloads/ (tick 'Add to PATH'), then re-run this installer."
        exit 1
    }
}
$pythonw = Join-Path (Split-Path $python) "pythonw.exe"
if (-not (Test-Path $pythonw)) { $pythonw = $python }
Write-Host "  Using $python"

# --- 2. Dependencies --------------------------------------------------------
Step "Installing Python packages"
& $python -m pip install --disable-pip-version-check --upgrade -r (Join-Path $here "requirements.txt") -r (Join-Path $here "requirements-host.txt")
if ($LASTEXITCODE -ne 0) { Write-Error "pip install failed - see the output above."; exit 1 }

# --- 3. Config + wallpaper folder ------------------------------------------
Step "Configuring host_config.json"

$freshInstall = -not (Test-Path $configPath)
$cfg = $null
if (Test-Path $configPath) {
    try {
        $cfg = Get-Content $configPath -Raw | ConvertFrom-Json
    } catch {
        $backup = "$configPath.bak"
        Copy-Item $configPath $backup -Force
        Write-Host "  Existing host_config.json isn't valid JSON - backed it up to host_config.json.bak and starting fresh." -ForegroundColor Yellow
    }
}
if (-not $cfg) { $cfg = Get-Content $examplePath -Raw | ConvertFrom-Json }

function Save-Config {
    # ConvertTo-Json escapes backslashes properly - the exact thing a
    # hand-edited Windows path gets wrong. Written without a BOM.
    [IO.File]::WriteAllText($configPath, ($cfg | ConvertTo-Json -Depth 5), $utf8NoBom)
}
function Set-Cfg($name, $value) { $cfg | Add-Member -NotePropertyName $name -NotePropertyValue $value -Force }

function Use-Streaming {
    # Keep everything (cache + the fonts the renderer downloads) under the
    # user's local app data unless MTG_WALLPAPER_DIR already says otherwise.
    if (-not $env:MTG_WALLPAPER_DIR) {
        $root = Join-Path $env:LOCALAPPDATA "MTGWallpapers"
        [Environment]::SetEnvironmentVariable("MTG_WALLPAPER_DIR", $root, "User")
        $env:MTG_WALLPAPER_DIR = $root
    }
    Set-Cfg "library_mode" "stream"
    if (-not $cfg.stream_cache_dir) { Set-Cfg "stream_cache_dir" (Join-Path $env:MTG_WALLPAPER_DIR "stream-cache") }
    Save-Config
    Write-Host "  Lightweight streaming: cards are fetched from Scryfall as needed into"
    Write-Host "  $($cfg.stream_cache_dir) (capped at $(if ($cfg.stream_cache_mb) { $cfg.stream_cache_mb } else { 300 }) MB). No weekly render."
    $script:streaming = $true
}

function Test-HasImages($dir) {
    if (-not $dir -or -not (Test-Path -LiteralPath $dir)) { return $false }
    return [bool](Get-ChildItem -LiteralPath $dir -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Extension -match '^\.(jpe?g|png)$' } | Select-Object -First 1)
}
$defaultLibrary = Join-Path $(if ($env:MTG_WALLPAPER_DIR) { $env:MTG_WALLPAPER_DIR } else { "C:\MTGWallpapers" }) "wallpapers"
# A brand-new install with no existing library goes straight to lightweight
# streaming - working in a minute, nothing to render. -Full opts out.
$quickStart = $freshInstall -and -not $Full -and -not $WallpaperDir -and -not (Test-HasImages $defaultLibrary)

$streaming = $false
# Naming a library folder (-WallpaperDir) means a full library, as -Full does.
if ($Lightweight -or $quickStart -or ($cfg.library_mode -eq "stream" -and -not $Full -and -not $WallpaperDir)) {
    Use-Streaming
    if ($quickStart) {
        Write-Host "  (Want every card rendered locally instead? Re-run with: install.bat -Full,"
        Write-Host "   or install.bat -WallpaperDir <folder> to use a library you already have)"
    }
} else {
    Set-Cfg "library_mode" "local"

    # Default: whatever's already configured, else the renderer's own default.
    $defaultRoot = if ($env:MTG_WALLPAPER_DIR) { $env:MTG_WALLPAPER_DIR } else { "C:\MTGWallpapers" }
    $defaultDir = if ($cfg.wallpaper_dir) { $cfg.wallpaper_dir } else { Join-Path $defaultRoot "wallpapers" }

    if (-not $WallpaperDir) {
        $ans = Read-Host "  Wallpaper image folder [$defaultDir]"
        $WallpaperDir = if ($ans) { $ans.Trim('"') } else { $defaultDir }
    }
    # Resolve against PowerShell's current folder ([IO.Path]::GetFullPath would
    # use .NET's working directory, which PowerShell doesn't keep in sync).
    $WallpaperDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($WallpaperDir)

    # Pointing at the output root (C:\MTGWallpapers) instead of its
    # wallpapers\ subfolder is an easy slip - the host doesn't search
    # subfolders, so it would find nothing.
    $sub = Join-Path $WallpaperDir "wallpapers"
    if ((Split-Path $WallpaperDir -Leaf) -ne "wallpapers" -and (Test-Path -LiteralPath $sub)) {
        Write-Host "  That folder has a 'wallpapers' subfolder - using $sub"
        $WallpaperDir = $sub
    }

    $imageCount = 0
    if (Test-Path $WallpaperDir) {
        $imageCount = @(Get-ChildItem -LiteralPath $WallpaperDir -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -match '^\.(jpe?g|png)$' }).Count
    }
    Write-Host "  Found $imageCount image(s) in $WallpaperDir"

    $choice = "F"
    if ($imageCount -eq 0 -and -not $Full) {
        Write-Host ""
        Write-Host "  That folder is empty. Two ways to go:"
        Write-Host "    [L] Lightweight - stream cards from Scryfall as needed (~300 MB cache, nothing to render)"
        Write-Host "    [F] Full library - download every card art up front (about 7 GB, a few hours the first time, weekly refresh)"
        $ans = Read-Host "  Choose [L/f]"
        $choice = if ($ans -match "^[Ff]") { "F" } else { "L" }
    }

    if ($choice -eq "L") {
        Use-Streaming
    } else {
        # The renderer (mtg_wallpapers.py) writes to %MTG_WALLPAPER_DIR%\wallpapers,
        # so keep it pointed at the same place the host reads from, or the weekly
        # refresh would fill a folder nobody's looking at.
        if ((Split-Path $WallpaperDir -Leaf) -eq "wallpapers") {
            $root = Split-Path $WallpaperDir -Parent
            if ($root -ne "C:\MTGWallpapers" -or $env:MTG_WALLPAPER_DIR) {
                [Environment]::SetEnvironmentVariable("MTG_WALLPAPER_DIR", $root, "User")
                $env:MTG_WALLPAPER_DIR = $root
                Write-Host "  Set MTG_WALLPAPER_DIR=$root (so the weekly refresh renders into the same folder)"
            }
        } else {
            Write-Host "  Note: that folder isn't named 'wallpapers', so the weekly refresh (which renders into" -ForegroundColor Yellow
            Write-Host "  %MTG_WALLPAPER_DIR%\wallpapers) won't update it. Fine if you manage this folder yourself." -ForegroundColor Yellow
        }
        Set-Cfg "wallpaper_dir" $WallpaperDir
        # Switching from streaming: its cache (and the fonts kept beside it,
        # under %LOCALAPPDATA%\MTGWallpapers) is only a cache - remove it
        # rather than leave it orphaned, where -Uninstall wouldn't find it.
        $streamRoot = Join-Path $env:LOCALAPPDATA "MTGWallpapers"
        $oldCache = $cfg.stream_cache_dir
        if ($oldCache) { $cfg.PSObject.Properties.Remove("stream_cache_dir") }
        Save-Config
        Write-Host "  wallpaper_dir = $WallpaperDir"
        foreach ($gone in @($oldCache, $(if ($env:MTG_WALLPAPER_DIR -ne $streamRoot) { $streamRoot }))) {
            if ($gone -and (Test-Path -LiteralPath $gone)) {
                Stop-RunningHost   # it may have cache files open
                Remove-Item -LiteralPath $gone -Recurse -Force -ErrorAction SilentlyContinue
                Write-Host "  Removed the streaming cache at $gone"
            }
        }

        # --- 4. Render if empty ---
        if ($imageCount -eq 0 -and -not $SkipRender) {
            $ans = Read-Host "  Render the full library now? Downloads Scryfall's bulk data; can take hours [y/N]"
            if ($ans -match "^[Yy]") {
                Push-Location $here
                try { & $python (Join-Path $here "mtg_wallpapers.py") } finally { Pop-Location }
            } else {
                Write-Host "  Skipped - Wallwalker starts downloading it a few minutes after it starts (progress: tray > Tools)."
            }
        }
    }
}

# --- 5. Legacy Wallpaper Engine task ----------------------------------------
Step "Cleaning up the legacy Wallpaper Engine setup"
Remove-TaskIfPresent $legacyTask
Write-Host "  (If Wallpaper Engine itself is still installed, unsubscribe the MTG wallpaper or quit WE so it doesn't fight this for the desktop.)"

# --- 6. Scheduled tasks -----------------------------------------------------
Step "Registering the at-logon task"
Stop-RunningHost
# 6>$null: those scripts' own Write-Host hints (stream 6 in PS 5+) would
# just repeat what this installer already handles.
# The app refreshes the full library itself now (weekly, from the tray app),
# so the separate refresh task from older versions would only run it twice.
Remove-TaskIfPresent $updateTask
Remove-TaskIfPresent $oldHostTask
& (Join-Path $here "register-host-task.ps1") 6>$null | Out-Null
Write-Host "  $hostTask - starts the slideshow + tray icon at logon"

# --- 7. Start Menu shortcut -------------------------------------------------
Step "Adding Start Menu shortcut"
$iconPath = Join-Path $here "mtg_wallpapers.ico"
Push-Location $here
try {
    # The planeswalker symbol from the Mana font (cached by the renderer,
    # downloaded if not), black or white to match the Windows theme.
    & $python -c "import wallwalker as h; h.planeswalker_icon_image(256, light_background=h.taskbar_is_light()).save(r'$iconPath', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
} finally { Pop-Location }
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut($shortcutPath)
$lnk.TargetPath = $pythonw
$lnk.Arguments = "`"$(Join-Path $here 'wallwalker.py')`""
$lnk.WorkingDirectory = $here
$lnk.Description = "Wallwalker - Magic card art on every desktop, plus RGB sync"
if (Test-Path $iconPath) { $lnk.IconLocation = $iconPath }
$lnk.Save()
Write-Host "  $shortcutPath"
if (Test-Path $oldShortcutPath) { Remove-Item $oldShortcutPath }
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (@($userPath -split ";") | Where-Object { $_ -and ($_.TrimEnd("\") -eq $here.TrimEnd("\")) })) {
    [Environment]::SetEnvironmentVariable("Path", ((@($userPath -split ";") + $here | Where-Object { $_ }) -join ";"), "User")
}
Write-Host "  The wallwalker command (e.g. 'wallwalker skip') works in new terminals"

# --- 8. OpenRGB -------------------------------------------------------------
if (-not $SkipOpenRGB -and -not (Get-ScheduledTask -TaskName "MTG Wallpapers OpenRGB" -ErrorAction SilentlyContinue)) {
    Step "OpenRGB (fans, RAM, motherboard lighting)"
    Write-Host "  RGB sync drives Razer gear through Synapse directly; everything else (Corsair, Lian Li,"
    Write-Host "  RAM, motherboard) goes through OpenRGB. It only runs while RGB sync is on."
    $ans = Read-Host "  Set up OpenRGB now? Installs it if needed; one UAC prompt [Y/n]"
    if ($ans -eq "" -or $ans -match "^[Yy]") {
        & (Join-Path $here "setup-openrgb.ps1")
    } else {
        Write-Host "  Skipped - the tray menu has 'Set up OpenRGB...' whenever you want it."
    }
}

# --- 9. Start ---------------------------------------------------------------
if (-not $NoStart) {
    Step "Starting the host"
    Start-ScheduledTask -TaskName $hostTask
    Write-Host "  Look for the planeswalker icon in the system tray (it may be in the ^ overflow area)."
}

Write-Host ""
Write-Host "Done." -ForegroundColor Green
Write-Host "  Right-click the tray icon for RGB sync, pause, skip, config, logs and Quit."
Write-Host "  From a terminal: wallwalker skip | resume | find <name> | show <name>"
Write-Host "  RGB sync needs OpenRGB running with its SDK server on (Settings -> SDK Server) for"
Write-Host "  Corsair/Lian Li, and Synapse 3 with Chroma Connect on for Razer."
Write-Host "  To uninstall: powershell -ExecutionPolicy Bypass -File .\install.ps1 -Uninstall"
