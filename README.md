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
| `stream.py` | Lightweight mode: fetches and renders cards from Scryfall into a rolling cache |
| `browser-extension/` | Edge/Chrome extension for Follow Scryfall - see below |
| `setup-openrgb.ps1` | Installs OpenRGB if needed and registers the elevated on-demand task the host starts it with |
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
| `tests/` | pytest suite for the host and RGB logic - see Tests |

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
weekly refresh + at-logon tasks, adds a Start Menu shortcut, offers to set
up OpenRGB, and starts the host. Safe to re-run. `install.bat -Uninstall` removes the tasks and
shortcut (leaves wallpapers, config and packages alone).

**Full library or lightweight?** If your wallpaper folder is empty, the
installer asks:

- **Lightweight (streaming)** - nothing to render. The host fetches cards
  from Scryfall as it goes, renders them at your monitor's size with the
  same look as the full library, and keeps a rolling cache (default 300 MB,
  `stream_cache_mb`; oldest evicted) under `%LOCALAPPDATA%\MTGWallpapers`.
  Offline, it keeps cycling what's cached. `"stream_query"` limits it to any
  Scryfall search, e.g. `"set:dsk"` or `"t:dragon"`. Good for laptops and
  small drives. Force it with `install.bat -Lightweight`.
- **Full library** - renders every unique card art up front with
  `mtg_wallpapers.py` (tens of GB, several hours) and refreshes weekly.
  `install.bat -Full` switches back.

Either way, a card you ask for that isn't on disk yet (Show a card, the
command line, or Follow Scryfall on a printing you don't have) is fetched
from Scryfall on the spot.

Once running, everything lives in the **tray icon** (the planeswalker
symbol, black or white to match your taskbar; may be in the `^` overflow) -
right-click for:

| Menu item | What it does |
| --- | --- |
| *(status line)* | What each RGB backend is doing, e.g. `OpenRGB: 6 devices  \|  Razer: connected` |
| RGB sync | Claims OpenRGB + Razer Chroma devices and drives them from the primary monitor's card; untick to hand them back to iCUE/L-Connect/Synapse. Saved to `host_config.json` |
| Pause rotation | Freezes every monitor on its current card (and the LEDs on their current color); also shows ticked while a card is held - untick to release |
| Show a card... | Search for a card and put it on all monitors or one - see below |
| Skip to next card | Advances every monitor now, even while paused (and releases holds) |
| Set up OpenRGB... | Shown until OpenRGB is set up - runs `setup-openrgb.ps1` |
| Open config file / Open log file | `host_config.json` / `host_app.log` in your default editor |
| Restart | Restarts the host in place |
| Quit | Releases the RGB devices and exits; relaunch from the Start Menu shortcut |

**Showing a specific card:** tray -> *Show a card...* opens a search window:
type part of a name, pick a printing (there's a preview), then choose
*All monitors* or *Monitor 1/2/...* (numbered left to right), *Now* or *Up
next*, and optionally *Hold until resumed*. On all monitors a double-faced
card puts its front on monitor 1 and back on monitor 2; a single card goes
on every monitor. *Now* gives it a full interval before rotation carries
on; *Hold* keeps it until you untick Pause or Skip. The lights follow
whatever's on the primary monitor, as always.

**Follow Scryfall** (tray toggle, off by default): while you're looking at
a card on [Scryfall](https://scryfall.com), that exact printing shows on
your primary monitor (`"scryfall_target": "all"` for every monitor) and the
lights follow it. It holds while you stay on Scryfall and hands back to the
rotation when you leave. Printings that aren't in your wallpaper folder
fall back to another printing of the same card.

It needs to know which Scryfall card you're on, two ways:

- **The browser extension (recommended, Edge or Chrome):** open
  `edge://extensions` (or `chrome://extensions`), turn on *Developer mode*,
  click *Load unpacked* and pick this project's `browser-extension` folder.
  It reports only your active tab's Scryfall card (set + number) to the host
  on `127.0.0.1` (first free port of 8766/18766/28766/38766), and can't see
  any other site's URLs. Works with Edge
  workspaces and whichever window has focus.
- **Window titles (fallback, no install):** the host reads the active
  window's title once a second; Scryfall card titles include the set code
  and number. Doesn't work where the browser doesn't put the page title in
  the window title - Edge workspaces, for one. Titles that aren't Scryfall
  card pages are ignored and never logged.

The same from the command line (or anything that can run a command or
write a file - Stream Deck, Home Assistant, n8n, Task Scheduler):

```
python host_app.py find delver
python host_app.py show "Delver of Secrets"                 # all monitors, now
python host_app.py show "Lightning Bolt" --set M10 --monitor 2 --hold
python host_app.py show "Insectile Aberration" --monitor 1  # a back face, by name
python host_app.py show "Shock" --next                      # queue for the next change
python host_app.py resume                                   # release holds / unpause
python host_app.py skip
```

These drop a small JSON request into `requests\` that the running host
picks up within a second, e.g. `{"card": "Delver of Secrets", "monitor": 2,
"hold": true}` (keys: `action` show/resume/skip, `card`, `set`, `file`,
`face`, `monitor` all or 1..N, `when` now/next, `hold`).

**Updating:** `git pull` in the project folder - that's it. The host
notices its own code changed, waits for the pull to finish, test-loads the
new version in a separate process and, if that works, restarts itself into
it. If the new version won't load (say it needs a package you haven't
installed - re-run `install.bat`), it keeps running the old one and a tray
notification says why.

RGB sync is off until you turn it on. It uses two backends:

- **Razer** - through Synapse directly. Needs Synapse 3 running with
  Chroma Connect enabled; nothing to install.
- **Everything else** (Corsair, Lian Li, RAM, motherboard, case) - through
  [OpenRGB](https://openrgb.org/). `setup-openrgb.ps1` (offered by the
  installer, or *Set up OpenRGB...* in the tray) installs it with winget
  if needed and registers an elevated, on-demand task for it - RAM and
  motherboard lighting need administrator access, and the task means no
  UAC prompt each time. The host starts OpenRGB only when RGB sync turns
  on; with sync off it never runs, so iCUE / L-Connect keep full control.
  It runs as a background server with no window or tray icon, and stays
  running until you end it (Task Manager). Anything that doesn't show up
  in OpenRGB's own device list can't be synced.

Razer gear is driven by exactly one of the two at a time: Synapse if it
grants a Chroma session, otherwise OpenRGB. Force either with
`"razer_via": "synapse"` or `"openrgb"` in `host_config.json`. OpenRGB drives
motherboards in Static mode and everything else in Direct mode; if a
device stays dark, `"openrgb_modes": {"<name as shown in OpenRGB>": "static"}`
(or `"direct"`) overrides it.

**What your lights do when sync turns off:** OpenRGB can only restore what
it read from each device when sync took over, and many controllers don't
report what their vendor software (MSI Center, iCUE, ...) had set, so the
restore can come back wrong (off, or plain white). For a dependable resting
look, save it once as an OpenRGB profile named **MTG Wallpapers Off** (or
change `openrgb_off_profile`); the host loads it every time sync turns off.
Since the background server has no window: end OpenRGB in Task Manager,
open it from the Start Menu with *Run as administrator*, set each device's
mode, *Profiles -> Save Profile*, then close it. Razer goes back to Synapse when
the Chroma session closes; if your Synapse version leaves the last color
showing, try `"razer_release": "none_then_delete"`.

Addressable headers (MSI JRAINBOW and the like) have no way to report how
many LEDs are attached, and a header OpenRGB has at 0 LEDs gets no color at
all - fans and coolers on it stay dark. Sync gives any such zone 60 LEDs
(`openrgb_default_zone_size`; extra is harmless for one solid color). Size
them in OpenRGB (*Edit Device*) before saving your off profile too, or that
profile will leave them dark.

If a backend isn't reachable when you turn sync on, a tray notification
says which and why. iCUE or L-Connect running alongside OpenRGB can fight
it for the same hardware while sync is on; if lights flicker, close them.

**Multiple monitors:** each monitor shows its own card. With
`"rotation_mode": "sync"` (the default) they all change together; `"cascade"`
changes them one after another, left to right, `cascade_seconds` apart.
With `"dfc_pairs": true` (default), when a double-faced card comes up its
front shows on the leftmost monitor and its back on the one to its right -
flipping together in sync mode, or the back following a beat later in
cascade mode.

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

Working toward a first public release. Done: GitHub-readiness cleanup,
the standalone host (no browser/webview), the OpenRGB + Razer Chroma RGB
rework, per-monitor windows, Windows 11 24H2-aware desktop pinning, the
tray applet and the installer.

Tested in CI-style conditions only (no display, no RGB hardware): see
`tests/`. Still to be confirmed on real hardware - desktop pinning across
Windows builds, mixed-DPI multi-monitor layouts, and actual device control
through OpenRGB and Synapse. If pinning fails, the host logs it and keeps
the slideshow behind all other windows rather than on top of them. Known
limitation: plugging/unplugging a monitor needs a restart (tray -> Quit,
then the Start Menu shortcut).

The Wallpaper Engine path is unchanged and only has WE's own (partial) LED
plugin; OpenRGB/Chroma sync is standalone-only.

## Tests

```
pip install pytest
python -m pytest
```

Covers config parsing, image picking/fitting, color sampling, the tray
menu wiring, the RGB worker's ordering, and the RGB backends against fake
devices. The icon test needs the Mana font cached (run `mtg_wallpapers.py`
once) and is skipped otherwise.

## Credits

Card data and images from [Scryfall](https://scryfall.com). Set symbols
rendered from [Keyrune](https://keyrune.andrewgioia.com/); mana symbols and
the tray's planeswalker symbol from [Mana](https://mana.andrewgioia.com/),
both by Andrew Gioia. Magic: The
Gathering is a trademark of Wizards of the Coast; see `LICENSE` for the fan
content notice.
