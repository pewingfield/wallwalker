# MTG Wallpapers

A rotating desktop slideshow of Magic: The Gathering card art, pulled from
Scryfall's bulk data, rendered to full-screen wallpapers with set-symbol and
artist overlays, and served over loopback HTTP to a slideshow page that also
samples each image's dominant colors for ambient RGB lighting.

Two ways to run it now: as a [Wallpaper Engine](https://www.wallpaperengine.io/)
wallpaper (the original, legacy way), or standalone via `host_app.py` (no
Wallpaper Engine needed - the recommended path going forward). A direct
OpenRGB/Razer Chroma RGB sync, replacing WE's LED plugin, is still in
progress (see Status below).

## What's in here

| Path | What it does |
| --- | --- |
| `mtg_wallpapers.py` | Downloads Scryfall's unique-artwork bulk data, renders one wallpaper per card (art + blurred/color/black background fill, set-symbol and mana-cost overlay), writes `manifest.js` |
| `rotation_overrides.py` | Per-card manual rotation fixes for art Scryfall itself stores mis-oriented - see its docstring |
| `index.html` | The slideshow page: cross-fades images, samples dominant colors, and (today) pushes them to Wallpaper Engine's LED plugin for RGB sync. Works under either WE or the standalone host (see below) |
| `serve_wallpapers.py` | Tiny loopback-only HTTP server (port 8765) that serves the rendered wallpaper folder to `index.html` |
| `serve_wallpapers.bat` | Launches `serve_wallpapers.py` headless via `pythonw` - WE path only |
| `update.bat` | Runs `mtg_wallpapers.py`; what the weekly scheduled task runs, either path |
| `register-task.ps1` | Registers the weekly Scheduled Task that runs `update.bat`, either path |
| `register-serve-task.ps1` | Registers the at-logon Scheduled Task that runs `serve_wallpapers.bat` - WE path only |
| `host_app.py` | Standalone host: runs the HTTP server in-process, opens `index.html` in a native webview, pins it behind the desktop icons on Windows - no Wallpaper Engine |
| `host.bat` | Launches `host_app.py` headless via `pythonw` - standalone path only |
| `register-host-task.ps1` | Registers the at-logon Scheduled Task that runs `host.bat` - replaces WE *and* `register-serve-task.ps1`'s task |
| `host_config.example.json` | Copy to `host_config.json` to configure the standalone host (interval, shuffle, RGB settings, etc.) - ignored entirely when running under WE |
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
   you're using the standalone host, not Wallpaper Engine)
2. Run `python mtg_wallpapers.py` once to download Scryfall's bulk data and
   render the wallpaper set. Output goes to `%MTG_WALLPAPER_DIR%\wallpapers`
   (defaults to `C:\MTGWallpapers` on Windows if that env var isn't set).
3. Register `register-task.ps1` (weekly refresh) either way.
4. Pick one:
   - **Standalone (recommended):** copy `host_config.example.json` to
     `host_config.json` and edit it, then register
     `register-host-task.ps1`. One task does everything - no Wallpaper
     Engine install needed.
   - **Wallpaper Engine (legacy):** serve the output folder over loopback
     HTTP (`serve_wallpapers.bat`, registered via
     `register-serve-task.ps1`), then add `index.html` as a WE wallpaper.

Settings live as plain constants in the "Configuration" section near the top
of `mtg_wallpapers.py` (canvas size, fill style, etc.) - edit them directly.

## Status

Rough state - mid-refactor, three phases:

1. ~~GitHub-readiness cleanup~~ - done
2. ~~Standalone host~~ - done (`host_app.py`); WE path kept working
   side by side during the transition
3. RGB sync rework - not started. `index.html` still only talks to WE's
   LED plugin, which is why CPU fan/RAM lighting doesn't update under
   either path yet. Next: a direct OpenRGB (Corsair/Lian Li) + Razer
   Chroma SDK integration, behind one ON/OFF toggle, replacing the WE-only
   LED bridge entirely.

## Credits

Card data and images from [Scryfall](https://scryfall.com). Set symbols
rendered from [Keyrune](https://keyrune.andrewgioia.com/). Magic: The
Gathering is a trademark of Wizards of the Coast; see `LICENSE` for the fan
content notice.
