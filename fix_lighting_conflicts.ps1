# Stops other lighting software that fights OpenRGB, then restarts the
# OpenRGB service so it reopens its devices. Run elevated by Wallwalker's
# tray item "Fix lighting conflicts" (one UAC prompt); see
# lighting_conflicts.py. Razer, OpenRGB and Wallwalker are never touched.
param([string]$LogPath = "$PSScriptRoot\lighting_conflicts.log")

$ErrorActionPreference = 'Continue'
$pattern = '(?i)ledkeeper|mystic.?light|msi\.?central|msi_central|msi\.?centerservice|^icue|corsair.?service|corsair.?cpuid|corsairdevicecontrol|armoury.?crate|^lightingservice|aura.?service|asus.?aura|rgb.?fusion|gigabyte.?rgb|polychrome|^nzxt.?cam|(^|[^a-z])l-?connect|signalrgb|trident.?z.?lighting|gskill'
$never = '(?i)razer|openrgb|wallwalker|synapse|chroma'
$out = New-Object System.Collections.Generic.List[string]

foreach ($svc in Get-Service) {
    if (($svc.Name -match $pattern -or $svc.DisplayName -match $pattern) -and -not ($svc.Name -match $never -or $svc.DisplayName -match $never)) {
        try {
            if ($svc.Status -ne 'Stopped') { Stop-Service -Name $svc.Name -Force -ErrorAction Stop }
            Set-Service -Name $svc.Name -StartupType Disabled -ErrorAction Stop
            $out.Add("Stopped and disabled service: $($svc.DisplayName) ($($svc.Name))")
        } catch {
            $out.Add("Could not stop service $($svc.Name): $($_.Exception.Message)")
        }
    }
}

foreach ($proc in Get-Process) {
    if ($proc.ProcessName -match $pattern -and -not ($proc.ProcessName -match $never)) {
        try {
            Stop-Process -Id $proc.Id -Force -ErrorAction Stop
            $out.Add("Ended process: $($proc.ProcessName) ($($proc.Id))")
        } catch {
            $out.Add("Could not end $($proc.ProcessName): $($_.Exception.Message)")
        }
    }
}

$openrgb = Get-Service | Where-Object { $_.Name -match '(?i)openrgb' -or $_.DisplayName -match '(?i)openrgb' }
foreach ($svc in $openrgb) {
    try {
        Restart-Service -Name $svc.Name -Force -ErrorAction Stop
        $out.Add("Restarted $($svc.DisplayName) so it reopens its devices")
    } catch {
        $out.Add("Could not restart $($svc.Name): $($_.Exception.Message)")
    }
}
if (-not $openrgb) { $out.Add("No OpenRGB service found (OpenRGB runs on demand) - nothing to restart") }
if ($out.Count -eq 0) { $out.Add("Nothing to stop") }

Set-Content -Path $LogPath -Value $out -Encoding UTF8
