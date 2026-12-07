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
| `install.bat` / `install.ps1` | One-shot installer (and `-Uninstall`) - see Setup |
| `host_app.py` | Standalone host: one borderless window per monitor pinned behind the desktop icons, each cross-fading its own card straight off disk; the primary monitor's dominant color goes to `rgb_sync.py`; tray icon with a right-click menu - no browser, no webview, no HTTP server |
| `rgb_sync.py` | OpenRGB (Corsair/Lian Li fans, RAM, case controllers) + Razer Chroma SDK integration, behind one ON/OFF toggle - see its docstring for the ownership model |
| `host.bat` | Launches `host_app.py` headless via `pythonw` |
| `register-host-task.ps1` | Registers the at-logon Scheduled Task that runs `host.bat` - the only task this path needs |
| `host_config.example.json` | Template for `host_config.json` (interval, shuffle, RGB toggle, etc.) - the installer creates the real one |
| **Wallpaper Engine (legacy)** | |
| `index.html` | The slideshow page: cross-fades images in a browser, samples dominant colors, pushes them to Wallpaper Engine's own LED plugin (not OpenRGB/Chroma - that integration is standalone-only so far) |
| `serve_wallpapers.py` | Tiny loopback-only HTTP server (port 8765) that serves the rendered wallpaper folder to `index.html` |
| `serve_wallpapers.bat` | Launches `serve_wallpapers.py` headless via `pythonw` |
| `register-serve-task.ps1` | Registers the at-logon Scheduled Task that runs `serve_wallpapers.bat` |
| **Tools** | |
| `tools/audit_art_rotations.py` | Batch-checks art_series cards' orientation against a known-good sibling printing |
| `tools/uncertain_rotations_needing_visual_check.py` | Historical record of the rotation cases the audit tool couldn't call automatically |
| `tools/rotation_audit_log.csv` | Full per-card score log from the last audit run |

`update.bat`, `serve_wallpapers.bat`/`.py`, `host_app.py`/`.bat`,
`install.ps1`/`.bat`, and all three `register-*.ps1` scripts resolve each other by relative path
(`%~dp0`/`$PSScriptRoot`), so they - and `mtg_wallpapers.py` - need to stay
in the same flat folder; that's why they're at repo root rather than split
into a `scripts/` folder.

## Setup

### Standalone (recommended)

Double-click **`install.bat`**. It finds (or offers to install) Python,
installs the packages, asks where your wallpaper images live and writes
`host_config.json` for you, offers to render the set if that folder is
empty, removes the legacy Wallpaper Engine server task, registers the
weekly refresh + at-logon tasks, adds a Start Menu shortcut, and starts
the host. Safe to re-run. `install.bat -Uninstall` removes the tasks and
shortcut (leaves wallpapers, config and packages alone).

Once running, everything lives in the **tray icon** (gold diamond, may be
in the `^` overflow) - right-click for:

| Menu item | What it does |
| --- | --- |
| RGB sync | Claims OpenRGB + Razer Chroma devices and drives them from the primary monitor's card; untick to hand them back to iCUE/L-Connect/Synapse. Saved to `host_config.json` |
| Pause rotation | Freezes every monitor on its current card (and the LEDs on their current color) |
| Skip to next card | Advances every monitor now |
| Open config file / Open log file | `host_config.json` / `host_app.log` in your default editor |
| Quit | Releases the RGB devices and exits; relaunch from the Start Menu shortcut |

For RGB sync to reach hardware: [OpenRGB](https://openrgb.org/) running
with its SDK server enabled (Settings -> SDK Server) for Corsair/Lian Li
fans, RAM and controllers, and Razer Synapse 3 with Chroma Connect enabled
for Razer devices.

Editing `host_config.json` by hand: it's plain JSON, so a Windows path
needs doubled backslashes (`"C:\\Users\\you\\wallpapers"`) or forward
slashes (`"C:/Users/you/wallpapers"`). An invalid file is logged (with the
offending line) and the host falls back to defaults. Changes are picked up
within ~5 seconds, no restart needed.

### Wallpaper Engine (legacy)

1. `pip install -r requirements.txt`, then `python mtg_wallpapers.py` once
   to render the set into `%MTG_WALLPAPER_DIR%\wallpapers` (default
   `C:\MTGWallpapers`), and register `register-task.ps1` for the weekly
   refresh.
2. Serve the output folder over loopback HTTP (`serve_wallpapers.bat`,
   registered via `register-serve-task.ps1`), then add `index.html` as a
   WE wallpaper.

Renderer settings live as plain constants in the "Configuration" section
near the top of `mtg_wallpapers.py` (canvas size, fill style, etc.) - edit
them directly.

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

Since then: a tray applet and installer (above).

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
