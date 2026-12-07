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
| `tools/audit_art_rotations.py` | Batch-checks art_series cards' orientation against a known-good sibling printing |
| `tools/uncertain_rotations_needing_visual_check.py` | Historical record of the rotation cases the audit tool couldn't call automatically |
| `scripts/register-task.ps1` | Registers the weekly Windows Scheduled Task that refreshes the wallpaper folder |
| `scripts/register-serve-task.ps1` | Registers the at-logon Scheduled Task that starts the loopback HTTP server |

**Not yet in this repo:** `update.bat` and `serve_wallpapers.bat`/`.py` (referenced
by the two `scripts/register-*.ps1` files) - still need to be pulled in from
the machine that runs this.

## Setup

1. `pip install -r requirements.txt`
2. Run `python mtg_wallpapers.py` once to download Scryfall's bulk data and
   render the wallpaper set. Output goes to `%MTG_WALLPAPER_DIR%\wallpapers`
   (defaults to `C:\MTGWallpapers` on Windows if that env var isn't set).
3. Serve the output folder over loopback HTTP on port 8765 (via
   `serve_wallpapers.bat`, once it's added here) and open `index.html` -
   either as a Wallpaper Engine wallpaper, or directly in a browser to
   preview the slideshow.
4. Register the two scheduled tasks in `scripts/` if you want weekly
   refreshes and server auto-start.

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
