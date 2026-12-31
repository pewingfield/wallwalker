# Wallwalker

Planeswalkers walk between planes; Wallwalker walks Magic: The Gathering
card art across your desktops. Every Windows monitor gets a
different card, cross-fading on a timer - with your RGB
lighting (Razer, Corsair, Lian Li, RAM, motherboard...) following the
colors of the card on screen.

![Sheoldred, the Apocalypse as a desktop wallpaper, with the art's blurred colors filling the sides](docs/screenshots/blur.jpg)

- **Ultrawide-aware**: 21:9 and 32:9 monitors show two or three cards side
  by side, the main one in the middle (and driving the RGB).
- **Every card art Scryfall has**, full-screen with the card name, artist,
  set symbol and mana cost - either streamed on demand (~300 MB) or as a
  full local library. What's shown, where, how big, and the background
  around the art are all adjustable live from the tray (*Appearance...*),
  and the text stays clear of your taskbar on every monitor.
- **One card per monitor**, behind your desktop icons. Monitors change
  together or in a cascade; **double-faced cards** show their front on one
  monitor and their back on the next. Plugging in, unplugging or
  rearranging monitors is picked up on the fly (a few seconds after the
  layout settles), and it recovers by itself if Explorer restarts.
- **RGB sync**: the primary monitor's dominant color drives Razer devices
  (through Synapse) and everything OpenRGB supports. Off by default, and
  when you turn it off your normal lighting comes back.
- **Show any card** on demand - from the tray, the command line, or
  automatically while you browse [Scryfall](https://scryfall.com).
- A tray icon for everything, a one-step installer, and update notices you
  review before anything is installed.

Windows 10 and 11 only. What changed in each version:
[CHANGELOG.md](CHANGELOG.md).

## Looks

The space beside the art can be the art itself, blurred (above), a solid
color, black, or a card frame. Frames come in the eras Magic has printed -
or pick *Card's own era* and every card gets the frame it was printed in,
in its colors:

| | |
|:-:|:-:|
| ![Modern frame on Ragavan, Nimble Pilferer](docs/screenshots/frame-modern.jpg) | ![Future Sight frame on Tarmogoyf, its mana cost around the porthole](docs/screenshots/frame-future.jpg) |
| Modern (2015 on) | Future Sight - mana cost on the frame, as printed |
| ![2003 frame on Lightning Bolt](docs/screenshots/frame-2003.jpg) | ![Retro frame on Counterspell](docs/screenshots/frame-retro.jpg) |
| 2003 | Retro (1997) |
| ![Classic frame on Brainstorm](docs/screenshots/frame-classic.jpg) | ![Land frame on Hallowed Fountain](docs/screenshots/frame-land.jpg) |
| Classic (1993) | Lands: rock, trimmed in the colors they make |

Hybrid and gold cards get split frames, colored artifacts the grey
artifact frame with their color around the art, and Nyx, snow, devoid,
vehicle, colorshifted and miracle cards their own treatments. Borderless
and full-art printings stay frameless.

On an ultrawide, two or three cards share the screen, the main one in the
middle:

![Three cards side by side on a 32:9 monitor](docs/screenshots/ultrawide.jpg)

## Install

1. Download the latest `wallwalker-vX.Y.Z.zip` from
   [Releases](https://github.com/pewingfield/wallwalker/releases) and
   extract it somewhere permanent (e.g. `Documents\wallwalker`).
   (Or `git clone` the repository - updates then come through git.)
2. Double-click **`install.bat`**.

The installer installs Python 3 with winget if you don't have it (3.9 or
newer), installs the packages it needs, sets the app to start when you log
in, adds a Start Menu shortcut, offers to set up OpenRGB for RGB sync, and
starts it. Within a minute or so you should see card art on your desktop
and a **planeswalker icon** in the system tray (it may be under the `^`
overflow). Re-running the installer is safe.

By default it **streams** cards from Scryfall into a small cache - nothing
to download up front. If you'd rather have every card art rendered locally
(about 7 GB for all ~55,000 card arts - small enough for almost any drive - a few hours the first time, refreshed weekly), run `install.bat -Full`. See
[Streaming or full library](#streaming-or-full-library).

To uninstall: `install.bat -Uninstall` (it asks before deleting anything you
might want to keep), then delete the folder.

## Using it

Everything is in the tray icon's right-click menu:

| Menu item | What it does |
| --- | --- |
| *(status line)* | What RGB sync is doing, e.g. `OpenRGB: 3 devices  \|  Razer: connected` |
| RGB sync | Turns lighting sync on/off. Off hands your lights back to Synapse / iCUE / L-Connect |
| Pause rotation | Freezes every monitor on its current card (ticked also while a card is held) |
| Show a card... | Search for any card and show it on all monitors or one |
| Current cards | Each monitor's card: *Open on Scryfall*, or *Never show this card* (undo from Tools) |
| Appearance... | Card name, artist, set symbol, mana cost: on/off, which corner, size, distance from the edge; a card-style frame (Modern, 2003, Retro, Classic, Future Sight, or each card's own era) filling the bars beside the art or as a card layout; and the background (blurred art, solid color or black) - with a live preview |
| Tools | Refresh card library (downloads new cards and re-renders old ones in the background, with progress and a Stop item - no need to run anything by hand), open the wallpaper folder, config file or log |
| Follow Scryfall | Shows the card you're viewing on scryfall.com - see below |
| Skip to next card | Advances every monitor now |
| Set up OpenRGB... | Shown until OpenRGB is set up |
| Install update / What's new... | Shown when an update is available - see [Updates](#updates) |
| Check for updates / Restart / Quit | |

**Show a card:** type part of a name, pick a printing (there's a preview),
and choose *All monitors* or one monitor (numbered left to right), *Now* or
*Up next*, and optionally *Hold until resumed*. On all monitors a
double-faced card spreads front-to-back across them; a single card goes on
every monitor. Cards you don't have locally are fetched from Scryfall.

**Follow Scryfall:** while you're looking at a card on scryfall.com, that
exact printing goes on your primary monitor (or all of them, with
`"scryfall_target": "all"`) and your lights follow it; rotation resumes
when you leave. It needs the small browser extension in this folder:
open `edge://extensions` (or `chrome://extensions`), turn on *Developer
mode*, click *Load unpacked* and choose the `browser-extension` folder.
The extension can only see scryfall.com addresses, and sends just the set
code and collector number of the card in your active tab to this app on
your own computer. (Without the extension, the app falls back to reading
the active window's title, which works in browsers that put the page title
there - not with Edge workspaces.)

## RGB sync

RGB sync is off until you turn it on in the tray. When it's on, the color
of the card on your primary monitor goes to:

- **Razer devices** - through Razer Synapse's Chroma SDK. Needs Synapse
  running with *Chroma Connect* enabled. Nothing else to install.
- **Everything else** (Corsair and Lian Li fans and controllers, RGB RAM,
  motherboard lighting, ...) - through [OpenRGB](https://openrgb.org/).
  *Set up OpenRGB...* in the tray (also offered by the installer) installs
  it if needed and registers it to run with administrator rights, which RAM
  and motherboard lighting require, without a UAC prompt each time. The app
  starts OpenRGB only while sync is on. A device has to appear in OpenRGB's
  own device list to be synced.

Each Razer device is driven by exactly one of the two: Synapse when it's
available, otherwise OpenRGB.

**Your lighting when sync is off.** Turning sync off hands Razer back to
Synapse. The OpenRGB devices it synced switch to the color your Razer gear
is set to in Synapse (your active profile's quick effect, such as Static
green), so the whole PC matches again. If the Razer gear is on a multicolor
effect like Spectrum Cycling, they go dark instead. A device Synapse can drive itself through Chroma Connect (such as
an MSI board with Mystic Light) can be left to Synapse entirely with
`openrgb_leave`; it then matches your Razer gear all the time. To get a look of your own instead, save it as an OpenRGB profile
named **`MTG Wallpapers Off`** in the OpenRGB that's running: the app loads
it every time sync turns off. If you run the OpenRGB 1.1 service, it keeps
its own profiles in `C:\Program Files\OpenRGB\service_config\profiles`,
separate from the OpenRGB window's; the log line "isn't among the running
OpenRGB's profiles" lists the ones it can see.

**Tips**

- Other RGB apps (iCUE, L-Connect, MSI Center, Aura) can fight OpenRGB for
  the same device while sync is on - if lights flicker, close them or turn
  off their control of that device.
- Addressable headers (e.g. MSI JRAINBOW) can't report how many LEDs are
  attached; the app gives unconfigured ones 60, which is plenty for one
  solid color. Set the real size in OpenRGB (*Edit Device*) before saving
  your off profile.
- If a device stays dark, try forcing its mode:
  `"openrgb_modes": {"<device name as shown in OpenRGB>": "static"}`.

## Streaming or full library

| | Streaming (default) | Full library |
| --- | --- | --- |
| Disk | ~300 MB cache (configurable) | About 7 GB (~55,000 card arts) |
| Setup | Nothing to download | A few hours to download |
| Offline | Cycles what's cached | Everything available |
| Updates | Always current - fetched from Scryfall | Automatically every week (`library_refresh_days`), or anytime from tray -> Tools -> Refresh card library |

Both store just each card's art (plus its name, artist, set and so on);
the app composes the background and text for each monitor as it shows a
card, so streaming looks exactly like the full library. `"card_filter"` (tray -> Tools -> Filter cards...) limits it to any Scryfall
search, e.g. `"set:dsk"` or `"t:dragon"`. Switch with `install.bat -Full` or
`install.bat -Lightweight`.

## Updates

The app checks GitHub every hour. What happens next depends on whether
the release is **signed**:

- **Signed** releases install on their own, a few minutes after a
  notification (`auto_update_delay_minutes`, and never while a fullscreen
  game has focus). Each release tag is signed with an SSH key that lives
  only on the publisher's computer; the app checks the signature against the
  key(s) in `release_signing_keys`, then downloads that exact signed commit
  by its hash. GitHub's own "Verified" badge isn't used, so someone who
  took over the GitHub account still couldn't push code to you: without the
  key, all they can publish is an unsigned release.
- **Unsigned** releases (and git installs) wait for you: *What's new...*
  opens exactly what changed, and *Install update* applies it.

Either way the update installs any new packages, checks the new version
starts, and restarts; your settings, logs and caches are left alone. Turn
off automatic installs with `"auto_update": false`, or checking altogether
with `"update_checks": false`.

**Sideways cards.** Art Series cards are turned the right way up
automatically where Wallwalker can compare them with the normal printing.
For the rest, Tray > Current cards > the card > *Turn left / Turn right /
Turn upside down* fixes your copy, and *Tools > Share card turns* sends
your fixes to this repo as a prefilled issue. The maintainer's reports are
applied directly; other people's become a pull request once three people
agree. They reach everyone in the next signed release.

**Publishing a signed release** (maintainers): create a key once with
`ssh-keygen -t ed25519 -f ~/.ssh/wallwalker_release -C "Wallwalker releases"`
(use a passphrase), put the `.pub` line in `release_signing_keys`, then tag
with `git -c gpg.format=ssh -c user.signingkey=~/.ssh/wallwalker_release.pub tag -s vX.Y.Z -m "Wallwalker X.Y.Z"`
and push the tag. A release signed by a key that isn't in an install's
`release_signing_keys` is treated as unsigned there.

## Settings

Settings live in `host_config.json` next to the app (tray -> *Open config
file*). Changes apply within a few seconds (only `scryfall_ports` needs tray -> *Restart*). It's plain
JSON, so Windows paths need doubled backslashes (`"C:\\Users\\you\\Pictures"`)
or forward slashes (`"C:/Users/you/Pictures"`); if the file has a mistake,
the log says which line and the defaults are used.

| Setting | Default | |
| --- | --- | --- |
| `library_mode` | `"auto"` | `"stream"`, `"local"` (full library), or `"auto"`: the library if it has images, else streaming |
| `wallpaper_dir` | `null` | Full library folder (default `%MTG_WALLPAPER_DIR%\wallpapers`, else `C:\MTGWallpapers\wallpapers`) |
| `stream_cache_dir` | `null` | Streaming cache folder (default `%MTG_WALLPAPER_DIR%\stream-cache`) |
| `stream_cache_mb` | `300` | Streaming cache size limit; oldest cards are removed first |
| `stream_query` | `""` | Older name for `card_filter` (streaming only) |
| `interval_seconds` | `60` | Time each card stays on screen |
| `transition_seconds` | `1.5` | Cross-fade length |
| `transition_fps` | `30` | Cross-fade frame rate (slower PCs show fewer frames, never a longer fade) |
| `shuffle` | `true` | Random order (no repeats among the last 20); `false` steps through by name |
| `rotation_mode` | `"sync"` | `"sync"`: all monitors change together; `"cascade"`: one after another, left to right |
| `cascade_seconds` | `3` | Delay between monitors in cascade mode |
| `dfc_pairs` | `true` | Double-faced cards: front on one monitor, back on the next |
| `rgb_override_enabled` | `false` | RGB sync on/off (the tray toggle) |
| `rgb_pause_fullscreen` | `true` | While a fullscreen game or app has focus, hand the OpenRGB devices back (to your *MTG Wallpapers Off* profile, or dark without one) so the game's lighting or your own setup takes over; they're claimed again a few seconds after it closes. Razer devices already follow the app in focus through Synapse |
| `led_saturationboost` | `1.4` | Makes LED colors more vivid than the art's average |
| `razer_via` | `"auto"` | `"synapse"` or `"openrgb"` to force which one drives Razer devices |
| `razer_release` | `"delete"` | `"none_then_delete"` if Synapse keeps showing the last color after sync turns off |
| `openrgb_off_profile` | `"MTG Wallpapers Off"` | OpenRGB profile loaded when sync turns off (or a fullscreen game takes over). It must be saved in the OpenRGB that's running: the OpenRGB 1.1 service keeps its own profiles in `C:\Program Files\OpenRGB\service_config\profiles` |
| `openrgb_match_synapse` | `true` | While sync is off, OpenRGB devices show the color your Razer devices are set to in Synapse (read from Synapse 4's saved settings). Multicolor effects such as Spectrum Cycling fall back to `openrgb_off_profile` / `openrgb_release` |
| `rgb_conflict_check` | `true` | While RGB sync is on, warn (once per program) when other lighting software that overrides OpenRGB is running: MSI Center, iCUE, Armoury Crate and similar. *Tools > Fix lighting conflicts* stops them (one administrator prompt) and restarts the OpenRGB service |
| `openrgb_fullscreen` | `"off"` | While a fullscreen app has focus: `"off"` hands the OpenRGB devices back (dark, or your off profile), `"match"` shows Synapse's color |
| `openrgb_leave` | `[]` | OpenRGB devices to never touch, by part of their name. E.g. `["MSI"]` when Synapse drives an MSI board through Chroma Connect (Mystic Light): it then follows Synapse, card colors included |
| `rgb_follow_razer` | `false` | Experimental: while not syncing, OpenRGB devices show Synapse's lighting via Chroma Broadcast. Current Synapse versions refuse it without a Razer-registered app ID |
| `openrgb_release` | `"off"` | With no such profile: `"off"` turns the synced lights off, `"restore"` puts back what OpenRGB read from each device (often not your real effect) |
| `openrgb_modes` | `{}` | Per-device OpenRGB mode overrides, `{"Device name": "static"}` |
| `openrgb_default_zone_size` | `60` | LEDs given to addressable zones left at 0 (`0` leaves them alone) |
| `scryfall_follow` | `false` | Follow Scryfall on/off (the tray toggle) |
| `scryfall_target` | `"primary"` | `"all"` to show followed cards on every monitor |
| `scryfall_ports` | `[8766, 18766, 28766, 38766]` | Local ports tried for the browser extension (must match `browser-extension/background.js`) |
| `update_checks` | `true` | Look for updates every hour |
| `auto_update` | `true` | Install releases signed with a trusted key (see [Updates](#updates)) on their own |
| `auto_update_delay_minutes` | `5` | Warning before a signed update installs |
| `overlay_name` / `overlay_artist` / `overlay_type_line` / `overlay_set_symbol` / `overlay_mana_cost` | `true` | What's drawn over each card (tray -> *Appearance...* sets all the `overlay_` settings) |
| `overlay_set_style` | `"symbol"` | How the set is shown: `symbol`, `code` ("FRA") or `both`. The symbol follows the printing: none on Alpha through Fifth Edition, plain black until Exodus |
| `overlay_collector` | `"auto"` | The "R • M19" line (rarity letter and set code): `auto` only on cards printed with one (Magic 2015 on), `always`, or `off` |
| `overlay_parent_set` | `false` | Show the parent set's code for promos, Art Series and other sub-sets (ORI rather than PORI) |
| `overlay_year` | `true` | Card layout: the printing's year (e.g. 1993) on the bottom line |
| `overlay_stats` | `"auto"` | Power/toughness (and loyalty, defense): `auto` follows how the card was printed (sword and shield on the Portal sets, plain text on other 1993/1997 frames, a box on 2003 and later), or always `box`, `icons` (sword and shield), `plain`, `off` |
| `overlay_caption_corner` | `"bottom-right"` | Where the name and artist go: `"bottom-right"`, `"bottom-left"`, `"top-right"`, `"top-left"` |
| `overlay_mana_corner` | `"top-right"` | Where the mana cost goes (same choices; in the same corner it sits next to the name) |
| `overlay_scale` | `1.0` | Size of the text and symbols |
| `overlay_margin` | `1.0` | Distance from the screen edge |
| `overlay_frame` | `"none"` | Card-style frame: `"card"` (each card's own era), `"modern"`, `"m2003"`, `"retro"`, `"classic"`, `"future"` (Future Sight). Hybrid cards get a split frame and colored artifacts the artifact frame with a colored trim, as printed. Frames follow the printing: Nyx, snow, devoid, vehicle, colorshifted and miracle frames, and white, silver or gold borders. Under `"card"`, borderless, extended-art and full-art printings get no frame |
| `card_filter` | `""` | Only show cards matching a Scryfall search, e.g. `t:dragon`, `c:g`, `-is:funny`, `year>=2020` (tray -> Tools -> Filter cards...). In full-library mode nothing is deleted - clearing it brings everything back |
| `library_refresh_days` | `7` | Full library: how often the app downloads new cards from Scryfall by itself (0 = only when you choose Tools -> Refresh card library) |
| `overlay_cards` | `"auto"` | Cards per screen: `"auto"` shows 2 on 21:9 ultrawides and 3 on 32:9 (main card in the middle, a double-faced card's back beside its front), or force `"1"`, `"2"`, `"3"` |
| `overlay_split_colors` | `false` | Side borders: a two-color card gets one color per side (in pair order, e.g. red left, green right) instead of gold |
| `overlay_frame_layout` | `"sides"` | `"sides"`: the frame fills the bars beside the art; `"card"`: the art inside the top half of a card |
| `overlay_background` | `"blur"` | Around the art: `"blur"`, `"color"` (its average color) or `"black"` |
| `overlay_avoid_taskbar` | `true` | Keep the text clear of the taskbar |
| `pin_strategy` | `"auto"` | Troubleshooting only - how windows are placed behind the desktop icons |

## Command line and automation

Anything that can run a command - Stream Deck, Home Assistant, Task
Scheduler, a script - can drive the running app. The `wallwalker` command
works in any terminal (the app puts its folder on your user PATH):

```
wallwalker find delver
wallwalker show "Delver of Secrets"                  # all monitors, now
wallwalker show "Lightning Bolt" --set M10 --monitor 2 --hold
wallwalker show "Insectile Aberration" --monitor 1   # a back face, by name
wallwalker show "Shock" --next                       # queue for the next change
wallwalker resume                                    # release holds / unpause
wallwalker skip
wallwalker turn left --monitor 2                   # turn the card on monitor 2 (left, right or 180)
wallwalker tray                                    # bring back a tray icon Windows has dropped
wallwalker                                           # start it, if it isn't running
```

(`python wallwalker.py ...` in the app folder does the same.)

Each command drops a small JSON file into the `requests` folder, which the
app picks up within a second - so anything that can write a file works
too, e.g. `{"card": "Delver of Secrets", "monitor": 2, "hold": true}`
(keys: `action` = show/resume/skip, `card`, `set`, `file`, `face`, `monitor`
= `"all"` or 1..N, `when` = now/next, `hold`).

## Privacy

- **Scryfall**: card data and images are fetched from Scryfall's API and
  image servers (identifying this app in the User-Agent, as Scryfall asks).
- **GitHub**: update checks read this repository's latest release or
  commits. Turn off with `"update_checks": false`.
- **Nothing else leaves your computer.** No telemetry, no accounts.
- The browser-extension listener only accepts connections from your own
  computer, and only from the extension.
- With Follow Scryfall on, the app reads the active window's title once a
  second; titles that aren't Scryfall card pages are ignored and never
  logged or stored.

## Troubleshooting

Start with the log: tray -> *Tools* -> *Open log file* (`wallwalker.log` in the app
folder). It records which monitors were found, how the windows were placed,
what each RGB backend did, and any errors.

- **Wallpaper covers the desktop icons, or icons aren't visible**: the log's
  "Pinning" lines show what happened. If placing the windows behind the
  icons fails on your Windows build, the app keeps them behind every other
  window instead - please open an issue with those log lines.
- **No cards appear in streaming mode**: Scryfall must be reachable; the
  log says if it isn't. The cache keeps working offline once it has cards.
- **Follow Scryfall does nothing**: check the extension is loaded, and look
  for a "listening for the browser extension" line in the log.
- **Plugged in or removed a monitor**: tray -> *Restart*.

## For developers

```
pip install -r requirements.txt -r requirements-host.txt pytest
python -m pytest
```

CI runs the tests on Windows (Python 3.9 and 3.13) and Linux. To release:
bump `VERSION`, commit, and push a matching tag (`git tag v1.0.0 && git push
origin v1.0.0`); the Release workflow tests it and publishes the zip.

| File | |
| --- | --- |
| `wallwalker.py` | The app: per-monitor windows, desktop pinning, rotation, tray, requests, Follow Scryfall, updates |
| `rgb_sync.py` | OpenRGB + Razer Chroma backends behind one on/off switch |
| `stream.py` | Streaming mode: fetch and render cards from Scryfall into a rolling cache |
| `updater.py` | Update checks and installs for git and release-zip installs (check-and-prompt only) |
| `mtg_wallpapers.py` | Renderer: Scryfall bulk data -> one wallpaper per card art; used by streaming too |
| `rotation_overrides.py` | Manual rotation fixes for art Scryfall stores sideways |
| `install.bat` / `install.ps1` | Installer and `-Uninstall` |
| `setup-openrgb.ps1` | OpenRGB install + elevated on-demand task |
| `wallwalker.cmd` | The `wallwalker` command |
| `host.bat`, `register-host-task.ps1`, `update.bat` | Launcher, at-logon task, and a manual library refresh |
| `host_app.py` | Hands over to `wallwalker.py` for installs from before the rename |
| `browser-extension/` | Follow Scryfall extension (Edge/Chrome) |
| `tools/` | Art-rotation audit tooling |
| `tests/` | pytest suite |

The scripts find each other by relative path, so they stay together in one
flat folder.

## Credits

Card data and images from [Scryfall](https://scryfall.com). Set symbols
from [Keyrune](https://keyrune.andrewgioia.com/); mana symbols and the
tray's planeswalker symbol from [Mana](https://mana.andrewgioia.com/), both
by Andrew Gioia.

Wallwalker is unofficial Fan Content permitted under the Fan Content
Policy. Not approved/endorsed by Wizards. Portions of the materials used
are property of Wizards of the Coast. ©Wizards of the Coast LLC. See
`LICENSE`.
