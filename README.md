# MTG Wallpapers

A rotating desktop slideshow of Magic: The Gathering card art, pulled from
Scryfall's bulk data, rendered to full-screen wallpapers with set-symbol and
artist overlays, and served over loopback HTTP to a slideshow page that also
samples each image's dominant colors for ambient RGB lighting.

Currently built as a [Wallpaper Engine](https://www.wallpaperengine.io/)
wallpaper; a standalone host that drops the Wallpaper Engine dependency,
plus a direct OpenRGB/Razer Chroma RGB sync, is in progress (see Status
below).

## What's in here

| Path | What it does |
| --- | --- |
| `mtg_wallpapers.py` | Downloads Scryfall's unique-artwork bulk data, renders one wallpaper per card (art + blurred/color/black background fill, set-symbol and mana-cost overlay), writes `manifest.js` |
| `rotation_overrides.py` | Per-card manual rotation fixes for art Scryfall itself stores mis-oriented - see its docstring |
| `index.html` | The slideshow page: cross-fades images, samples dominant colors, and (today) pushes them to Wallpaper Engine's LED plugin for RGB sync |
| `serve_wallpapers.py` | Tiny loopback-only HTTP server (port 8765) that serves the rendered wallpaper folder to `index.html` |
| `serve_wallpapers.bat` | Launches `serve_wallpapers.py` headless via `pythonw`; what the at-logon scheduled task runs |
| `update.bat` | Runs `mtg_wallpapers.py`; what the weekly scheduled task runs |
| `register-task.ps1` | Registers the weekly Windows Scheduled Task that runs `update.bat` |
| `register-serve-task.ps1` | Registers the at-logon Scheduled Task that runs `serve_wallpapers.bat` |
| `tools/audit_art_rotations.py` | Batch-checks art_series cards' orientation against a known-good sibling printing |
| `tools/uncertain_rotations_needing_visual_check.py` | Historical record of the rotation cases the audit tool couldn't call automatically |
| `tools/rotation_audit_log.csv` | Full per-card score log from the last audit run |

`update.bat`, `serve_wallpapers.bat`/`.py`, and the two `register-*.ps1`
scripts all resolve each other by relative path (`%~dp0`/`$PSScriptRoot`), so
they - and `mtg_wallpapers.py` - need to stay in the same flat folder; that's
why they're at repo root rather than split into a `scripts/` folder.

## Setup

1. `pip install -r requirements.txt`
2. Run `python mtg_wallpapers.py` once to download Scryfall's bulk data and
   render the wallpaper set. Output goes to `%MTG_WALLPAPER_DIR%\wallpapers`
   (defaults to `C:\MTGWallpapers` on Windows if that env var isn't set).
3. Serve the output folder over loopback HTTP on port 8765
   (`serve_wallpapers.bat`) and open `index.html` - either as a Wallpaper
   Engine wallpaper, or directly in a browser to preview the slideshow.
4. Run `register-task.ps1` and `register-serve-task.ps1` in PowerShell if
   you want weekly refreshes and server auto-start registered as Windows
   Scheduled Tasks.

Settings live as plain constants in the "Configuration" section near the top
of `mtg_wallpapers.py` (canvas size, fill style, etc.) - edit them directly.

## Status

Rough state - mid-refactor. GitHub-readiness cleanup (this commit) is phase
1 of 3: next is dropping the Wallpaper Engine dependency for a standalone
host app, then replacing the RGB sync with a direct OpenRGB + Razer Chroma
integration so CPU fan/RAM lighting actually receives color updates.

## Credits

Card data and images from [Scryfall](https://scryfall.com). Set symbols
rendered from [Keyrune](https://keyrune.andrewgioia.com/). Magic: The
Gathering is a trademark of Wizards of the Coast; see `LICENSE` for the fan
content notice.
