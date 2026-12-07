# MTG Wallpapers

A rotating desktop slideshow of Magic: The Gathering card art, pulled from
Scryfall's bulk data and rendered to full-screen wallpapers with set-symbol
and artist overlays, that also samples each image's dominant colors for
ambient RGB lighting.

Two ways to run it: as a [Wallpaper Engine](https://www.wallpaperengine.io/)
wallpaper (the original, legacy way - browser-based, loopback HTTP server,
WE's own LED plugin for RGB), or standalone via `host_app.py` (no browser,
no Wallpaper Engine, no HTTP server - plain Tkinter + PIL for the slideshow,
and a direct OpenRGB + Razer Chroma integration for RGB. **This is the
recommended path going forward** and the only one OpenRGB/Chroma currently
works through - see Status below).

## What's in here

| Path | What it does |
| --- | --- |
| `mtg_wallpapers.py` | Downloads Scryfall's unique-artwork bulk data, renders one wallpaper per card (art + blurred/color/black background fill, set-symbol and mana-cost overlay) |
| `rotation_overrides.py` | Per-card manual rotation fixes for art Scryfall itself stores mis-oriented - see its docstring |
| `update.bat` | Runs `mtg_wallpapers.py`; what the weekly scheduled task runs, either path |
| `register-task.ps1` | Registers the weekly Scheduled Task that runs `update.bat`, either path |
| **Standalone host (recommended)** | |
| `host_app.py` | Standalone host: picks images straight off disk, cross-fades them in a plain Tkinter window pinned behind the desktop icons on Windows, samples their dominant colors, and pushes those straight to `rgb_sync.py` - no browser, no webview, no HTTP server |
| `rgb_sync.py` | OpenRGB (Corsair/Lian Li fans, RAM, case controllers) + Razer Chroma SDK integration, behind one ON/OFF toggle - see its docstring for the ownership model |
| `host.bat` | Launches `host_app.py` headless via `pythonw` |
| `register-host-task.ps1` | Registers the at-logon Scheduled Task that runs `host.bat` - the only task this path needs |
| `host_config.example.json` | Copy to `host_config.json` to configure the standalone host (interval, shuffle, RGB toggle, etc.) |
| **Wallpaper Engine (legacy)** | |
| `index.html` | The slideshow page: cross-fades images in a browser, samples dominant colors, pushes them to Wallpaper Engine's own LED plugin (not OpenRGB/Chroma - that integration is standalone-only so far) |
| `serve_wallpapers.py` | Tiny loopback-only HTTP server (port 8765) that serves the rendered wallpaper folder to `index.html` |
| `serve_wallpapers.bat` | Launches `serve_wallpapers.py` headless via `pythonw` |
| `register-serve-task.ps1` | Registers the at-logon Scheduled Task that runs `serve_wallpapers.bat` |
| **Tools** | |
| `tools/audit_art_rotations.py` | Batch-checks art_series cards' orientation against a known-good sibling printing |
| `tools/uncertain_rotations_needing_visual_check.py` | Historical record of the rotation cases the audit tool couldn't call automatically |
| `tools/rotation_audit_log.csv` | Full per-card score log from the last audit run |

`update.bat`, `serve_wallpapers.bat`/`.py`, `host_app.py`/`.bat`, and all
three `register-*.ps1` scripts resolve each other by relative path
(`%~dp0`/`$PSScriptRoot`), so they - and `mtg_wallpapers.py` - need to stay
in the same flat folder; that's why they're at repo root rather than split
into a `scripts/` folder.

## Setup

1. `pip install -r requirements.txt` (plus `-r requirements-host.txt` if
   you're using the standalone host)
2. Run `python mtg_wallpapers.py` once to download Scryfall's bulk data and
   render the wallpaper set. Output goes to `%MTG_WALLPAPER_DIR%\wallpapers`
   (defaults to `C:\MTGWallpapers` on Windows if that env var isn't set).
3. Register `register-task.ps1` (weekly refresh) either way.
4. Pick one:
   - **Standalone (recommended):** copy `host_config.example.json` to
     `host_config.json`, edit it, then register `register-host-task.ps1` -
     one task, nothing else to install. To get the RGB toggle actually
     driving hardware: have [OpenRGB](https://openrgb.org/) running with
     its SDK server enabled (Settings -> SDK Server) for Corsair/Lian Li
     devices, and Razer Synapse 3 running with Chroma Connect enabled for
     Razer devices - then set `"rgb_override_enabled": true` in
     `host_config.json`. A Windows path in `wallpaper_dir` needs its
     backslashes doubled (`"C:\\Users\\you\\wallpapers"`) or swapped for
     forward slashes (`"C:/Users/you/wallpapers"`) since this is a plain
     JSON file - a single-backslash path is invalid JSON and gets logged
     as a parse warning, silently falling back to defaults instead.
     One window opens per monitor, each cycling its own card; only the
     monitor Windows has set as primary drives the RGB sync.
   - **Wallpaper Engine (legacy):** serve the output folder over loopback
     HTTP (`serve_wallpapers.bat`, registered via
     `register-serve-task.ps1`), then add `index.html` as a WE wallpaper.

Settings live as plain constants in the "Configuration" section near the top
of `mtg_wallpapers.py` (canvas size, fill style, etc.) - edit them directly.

## Status

Rough state - mid-refactor, three phases:

1. ~~GitHub-readiness cleanup~~ - done
2. ~~Standalone host~~ - done (`host_app.py`, no browser/webview); WE path
   kept working side by side during the transition
3. ~~RGB sync rework~~ - done for the standalone path (`rgb_sync.py`:
   OpenRGB + Razer Chroma, one ON/OFF toggle). **Not yet tested against
   real hardware** - built and unit-tested (toggle semantics, failure
   isolation between the two backends) in a sandbox with neither OpenRGB
   nor Synapse installed, so the actual device calls are unverified.
   The Wallpaper Engine path is unchanged and still only has WE's own
   (partial) LED plugin - this integration doesn't reach that path.

First real-hardware run (two monitors) surfaced two more bugs, now fixed:
`host_app.py` opens one window per physical monitor (geometry read from
Win32's monitor list, not Tkinter, which only reports the primary
monitor's size on Windows) and only the primary monitor's colors drive
`rgb_sync`; the Progman/WorkerW desktop-pinning retries and sends its
spawn message twice, since the first attempt silently failed on that
machine and left the window on top of everything, including the
taskbar. Also still unverified on real multi-monitor hardware - that
run hadn't been retried with this fix yet.

## Credits

Card data and images from [Scryfall](https://scryfall.com). Set symbols
rendered from [Keyrune](https://keyrune.andrewgioia.com/). Magic: The
Gathering is a trademark of Wizards of the Coast; see `LICENSE` for the fan
content notice.
