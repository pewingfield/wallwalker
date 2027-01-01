#!/usr/bin/env python3
"""
Wallwalker: Magic: The Gathering card art on every desktop - no Wallpaper
Engine, no browser, no HTTP server.

  - One borderless window per physical monitor, each cross-fading its own
    card straight off disk (PIL frames blended into a Tkinter Label).
  - Every window is pinned behind the desktop icons via the Progman /
    WorkerW trick, with handling for both the classic layout and the one
    Windows 11 24H2 introduced (WorkerW moved under Progman).
  - The primary monitor's dominant color goes to rgb_sync (OpenRGB +
    Razer Chroma) on a background worker, so a slow or hung RGB backend
    can never stall the slideshow.
  - A system tray icon (the planeswalker symbol, rendered from the Mana
    font the renderer already uses for mana pips) with a right-click
    menu: RGB sync toggle, pause, skip, open config/log, quit.

Threading model: Tkinter owns the main thread. Anything arriving from
another thread (tray clicks, config-file reloads) is put on UI_ACTIONS
and executed by heartbeat() on the Tkinter thread. RGB calls go the other
way, onto RgbWorker's thread.

GUI imports (tkinter, ImageTk) and Win32 calls are deferred into the
functions that need them so the pure logic stays importable and testable
on a machine with no display - see tests/.
"""
import atexit
import ctypes
import json
import logging
import os
import queue
import random
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import lighting_conflicts
import rgb_sync

try:
    import pystray
    _HAS_PYSTRAY = True
except Exception:
    # Not just ImportError: pystray's Linux backend opens an X display at
    # import time and raises on a headless machine (CI, the test suite).
    _HAS_PYSTRAY = False

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("wallwalker")

HERE = Path(__file__).resolve().parent
UPDATE_CHECK_HOURS = 1
try:
    __version__ = (HERE / "VERSION").read_text(encoding="utf-8").strip()
except OSError:
    __version__ = "0.0.0"
CONFIG_PATH = HERE / "host_config.json"
LOG_PATH = HERE / "wallwalker.log"
STATE_PATH = HERE / "host_state.json"   # the host's own bookkeeping, not settings
# install.ps1 creates this to ask a running host to shut down cleanly
# (releasing RGB devices) instead of killing it outright.
QUIT_REQUEST_PATH = HERE / "host_app.quit"
# "Show this card" requests - JSON files dropped here (by the CLI, or any
# script) are picked up by the running host within about a second.
REQUESTS_DIR = HERE / "requests"
WINDOW_TITLE = "Wallwalker"
IMAGE_EXTS = (".jpg", ".jpeg", ".png")
OPENRGB_TASK = "MTG Wallpapers OpenRGB"  # registered by setup-openrgb.ps1

DEFAULTS = {
    # "local": rotate a pre-rendered library (wallpaper_dir). "stream": keep a
    # small rolling cache fetched from Scryfall instead - see stream.py.
    # "auto": local if the library folder has any images, otherwise stream -
    # so a fresh install works straight away without rendering anything.
    "library_mode": "auto",
    "wallpaper_dir": None,  # falls back to mtg_wallpapers.IMAGES_DIR if unset
    "stream_cache_dir": None,  # falls back to <MTG_WALLPAPER_DIR>\stream-cache
    "stream_cache_mb": 300,
    "stream_query": "",        # (older name for card_filter, streaming only)
    "card_filter": "",         # only show cards matching this Scryfall search, e.g. "t:dragon" or "-is:funny"
    "interval_seconds": 60,
    "transition_seconds": 1.5,
    "transition_fps": 30,
    "shuffle": True,
    "rotation_mode": "sync",   # sync: every monitor changes together | cascade: one after another
    "cascade_seconds": 3,      # cascade mode: delay between neighbouring monitors
    "dfc_pairs": True,         # double-faced cards: front on one monitor, back on the next
    "rgb_override_enabled": False,
    "rgb_pause_fullscreen": True,   # hand OpenRGB devices back while a fullscreen game/app has focus
    "led_saturationboost": 1.4,
    "pin_strategy": "auto",  # see pin_all(); only worth changing when troubleshooting
    "update_checks": True,       # look for updates on GitHub every hour and say so
    "auto_update": True,         # install releases signed with a trusted key (release_signing_keys) on their own
    "auto_update_delay_minutes": 5,  # warning before a signed update installs (put off while a fullscreen app has focus)
    "scryfall_follow": False,    # show the card you're viewing on Scryfall (tray: Follow Scryfall)
    "scryfall_target": "primary",  # primary | all
    # Loopback ports tried in order for the Follow Scryfall extension's
    # listener (browser-extension/background.js tries the same list).
    # Several, because Windows reserves port ranges for Hyper-V/WSL/Docker
    # that differ per machine (8766 alone failed with WinError 10013).
    "scryfall_ports": [8766, 18766, 28766, 38766],
    "razer_via": "auto",     # auto | synapse | openrgb - see rgb_sync.RgbSync
    "openrgb_modes": {},     # {"OpenRGB device name": "static" or "direct"} - see rgb_sync.choose_mode
    "openrgb_off_profile": "MTG Wallpapers Off",  # OpenRGB profile loaded when sync turns off
    "openrgb_match_synapse": True,  # not syncing: OpenRGB devices show the color your Razer gear is set to in Synapse
    "rgb_conflict_check": True,  # warn when MSI Center, iCUE, Armoury Crate etc. are running and can override OpenRGB
    "openrgb_fullscreen": "off",  # fullscreen app in focus: "off" (dark) or "match" (Synapse's color)
    "openrgb_leave": [],  # OpenRGB device-name fragments to leave alone, e.g. ["MSI"] when Synapse drives the board
    "rgb_follow_razer": False,  # experimental: not syncing: OpenRGB devices show Synapse's lighting (Chroma Broadcast)
    "openrgb_release": "off",  # no such profile: "off" (lights off) or "restore" (OpenRGB's read-back state)
    "openrgb_default_zone_size": 60,  # LEDs given to addressable zones left at 0 (0 = don't touch)
    "razer_release": "delete",  # delete | none_then_delete - see rgb_sync.RazerChromaBackend
    # Appearance (tray > Appearance...): drawn live over each card.
    "overlay_name": True,
    "overlay_artist": True,
    "overlay_set_symbol": True,
    "overlay_mana_cost": True,
    "overlay_type_line": True,   # type line under the name
    "overlay_set_style": "symbol",  # set: symbol | code ("FRA") | both
    "overlay_collector": "auto",    # "R • M19" collector line: auto (cards printed with one, 2014 on) | always | off
    "overlay_year": True,           # card layout: the printing's year on the bottom line
    "overlay_parent_set": False,    # set code of the parent set (ORI) instead of a promo/Art Series one (PORI)
    "overlay_stats": "auto",     # power/toughness: auto (by frame era) | box | icons (sword/shield) | plain | off
    "overlay_caption_corner": "bottom-right",  # bottom-right | bottom-left | top-right | top-left
    "overlay_mana_corner": "top-right",
    "overlay_scale": 1.0,        # size of text and symbols
    "overlay_margin": 1.0,       # distance from the screen edge
    "overlay_background": "blur",  # around the art: blur | color | black
    "overlay_frame": "none",     # none | card (its own era) | modern | m2003 | retro | classic
    "overlay_frame_layout": "sides",  # sides: frame fills the bars beside the art | card: a card's top half
    "overlay_split_colors": False,  # sides layout: two-color cards get one color per bar instead of gold
    "overlay_cards": "auto",     # cards per screen: auto (2 on 21:9, 3 on 32:9) | 1 | 2 | 3
    "library_refresh_days": 7,   # full-library mode: download new cards this often (0 = never automatically)
    "overlay_avoid_taskbar": True,
}

APPEARANCE_KEYS = tuple(k for k in DEFAULTS if k.startswith("overlay_"))


def appearance_style(cfg):
    """host_config.json's overlay_* settings as a mtg_wallpapers style dict."""
    return {k[len("overlay_"):]: cfg.get(k, DEFAULTS[k]) for k in APPEARANCE_KEYS
            if k not in ("overlay_avoid_taskbar", "overlay_cards")}


def cards_for(monitor, cfg):
    """How many cards a monitor shows: 1 on ordinary screens, 2 on 21:9
    ultrawides, 3 on 32:9 super-ultrawides (overlay_cards overrides)."""
    setting = str(cfg.get("overlay_cards", "auto"))
    if setting in ("1", "2", "3"):
        return int(setting)
    aspect = monitor["width"] / max(1, monitor["height"])
    return 3 if aspect >= 3.0 else 2 if aspect >= 2.2 else 1


def taskbar_insets(monitor, cfg):
    """(left, top, right, bottom) pixels the taskbar takes on this monitor:
    the gap between the monitor and its work area, from list_monitors."""
    work = monitor.get("work")
    if not cfg.get("overlay_avoid_taskbar", True) or not work:
        return (0, 0, 0, 0)
    right, bottom = monitor["left"] + monitor["width"], monitor["top"] + monitor["height"]
    return (max(0, work["left"] - monitor["left"]), max(0, work["top"] - monitor["top"]),
            max(0, right - work["right"]), max(0, bottom - work["bottom"]))


def render_screen(path, monitor, cfg, companions=()):
    """(image, color_box): what a monitor shows - one card, or on an
    ultrawide the main card plus companions - and the part of it that
    drives the RGB colors (None: all of it)."""
    if not companions:
        return render_for_screen(path, monitor, cfg), None
    from PIL import Image
    import mtg_wallpapers

    cards = []
    for p in [path, *companions]:
        with Image.open(p) as img:
            cards.append((img.convert("RGB"), mtg_wallpapers.card_info_from_image(img)))
    return mtg_wallpapers.compose_multi(cards, (monitor["width"], monitor["height"]), appearance_style(cfg),
                                        taskbar_insets(monitor, cfg))


def render_for_screen(path, monitor, cfg):
    """The image for one monitor: the card's art composed with the current
    Appearance settings, or - for an older file with its overlay burned
    in (no card info inside) - that image letterboxed as it is."""
    from PIL import Image
    import mtg_wallpapers

    size = (monitor["width"], monitor["height"])
    with Image.open(path) as img:
        info = mtg_wallpapers.card_info_from_image(img)
        img = img.convert("RGB")
    if info is None:
        return fit_to_screen(img, size)
    return mtg_wallpapers.compose_wallpaper(img, size, info, appearance_style(cfg), taskbar_insets(monitor, cfg))


def configure_rgb(rgb, cfg):
    """Copies the RGB-related settings onto the backends. Plain attribute
    writes, safe from any thread; they take effect the next time sync is
    claimed or released."""
    rgb.razer_via = cfg.get("razer_via", "auto")
    rgb.openrgb.mode_overrides = cfg.get("openrgb_modes") or {}
    rgb.openrgb.off_profile = cfg.get("openrgb_off_profile", "MTG Wallpapers Off")
    rgb.openrgb.release_without_profile = cfg.get("openrgb_release", "off")
    rgb.openrgb.default_zone_size = cfg.get("openrgb_default_zone_size", 60)
    rgb.razer.release = cfg.get("razer_release", "delete")
    rgb.razer.handoff_path = HERE / "razer_session.json"
    rgb.openrgb_leave = list(cfg.get("openrgb_leave") or [])
    rgb.fullscreen_match = cfg.get("openrgb_fullscreen", "off") == "match"
    if cfg.get("openrgb_match_synapse", True) and sys.platform == "win32":
        import synapse_lighting
        rgb.synapse_reader = synapse_lighting.synapse_color
    else:
        rgb.synapse_reader = None

# Cross-thread requests for the Tkinter thread - see the module docstring.
UI_ACTIONS = queue.Queue()


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def read_config():
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        # utf-8-sig: tolerates the BOM that Notepad and PowerShell 5.1's
        # Set-Content -Encoding UTF8 add, which plain json.loads rejects.
        text = CONFIG_PATH.read_text(encoding="utf-8-sig")
        try:
            cfg.update(json.loads(text))
        except json.JSONDecodeError as exc:
            lines = text.splitlines()
            bad_line = lines[exc.lineno - 1] if 0 < exc.lineno <= len(lines) else ""
            log.warning("Could not parse %s: %s | offending line %d: %r "
                        "(common cause: a Windows path with single backslashes - "
                        'use "C:\\\\Users\\\\..." or "C:/Users/..." instead) - using defaults',
                        CONFIG_PATH.name, exc, exc.lineno, bad_line)
    return cfg


def save_config_value(key, value, current_cfg):
    save_config_values({key: value}, current_cfg)


def save_config_values(values, current_cfg):
    """Persists settings changed from the tray to host_config.json, keeping
    everything else in the file as it is. An unparsable file is backed up
    to host_config.json.bak first rather than silently overwritten;
    current_cfg is written in its place."""
    data = None
    if CONFIG_PATH.exists():
        text = CONFIG_PATH.read_text(encoding="utf-8-sig")
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            backup = CONFIG_PATH.with_name(CONFIG_PATH.name + ".bak")
            backup.write_text(text, encoding="utf-8")
            log.warning("%s didn't parse - backed it up to %s before saving", CONFIG_PATH.name, backup.name)
    if data is None:
        data = dict(current_cfg)
    data.update(values)
    CONFIG_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def watch_config(on_change, poll_seconds=5):
    """Runs on its own thread; on_change must be thread-safe (main()
    passes one that just enqueues onto UI_ACTIONS)."""
    last_mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.exists() else None
    while True:
        time.sleep(poll_seconds)
        if not CONFIG_PATH.exists():
            continue
        mtime = CONFIG_PATH.stat().st_mtime
        if mtime != last_mtime:
            log.info("%s changed - reapplying settings", CONFIG_PATH.name)
            on_change(read_config())
        last_mtime = mtime


# Files whose change means the running host is out of date (wallwalker
# imports mtg_wallpapers, which imports rotation_overrides).
CODE_FILES = ("wallwalker.py", "host_app.py", "rgb_sync.py", "mtg_wallpapers.py", "rotation_overrides.py", "frames.py",
              "stream.py", "updater.py", "signing.py", "razer_broadcast.py", "synapse_lighting.py", "lighting_conflicts.py")


class CodeWatcher:
    """Notices the host's own code changing (a git pull) and decides when
    it's safe to restart into it. Pure logic - mtimes, the clock and the
    validation step are injected, so it's testable without real files.

    poll() returns:
      None                - nothing to do
      ("restart", names)  - code changed, settled, and imports cleanly
      ("broken", detail)  - code changed but the new version fails to import
                            (reported once per change; the old version keeps
                            running until the files change again)
    "Settled" means unchanged for settle_seconds, so a pull that rewrites
    files one after another is restarted into once, after it finishes."""

    def __init__(self, get_mtimes, validate, clock=time.monotonic, settle_seconds=3):
        self.get_mtimes = get_mtimes
        self.validate = validate
        self.clock = clock
        self.settle = settle_seconds
        self.baseline = get_mtimes()
        self._pending = None       # mtimes seen at the last change
        self._changed_at = None
        self._reported_broken = None

    def poll(self):
        now_mtimes = self.get_mtimes()
        if now_mtimes == self.baseline and self._pending is None:
            return None
        if now_mtimes != self._pending:
            self._pending, self._changed_at = now_mtimes, self.clock()
            return None
        if self.clock() - self._changed_at < self.settle:
            return None
        changed = sorted(k for k in set(now_mtimes) | set(self.baseline)
                         if now_mtimes.get(k) != self.baseline.get(k))
        if now_mtimes == self._reported_broken:
            return None
        ok, detail = self.validate()
        if ok:
            return ("restart", changed)
        self._reported_broken = now_mtimes
        return ("broken", detail)


def code_mtimes():
    out = {}
    for name in CODE_FILES:
        try:
            out[name] = (HERE / name).stat().st_mtime
        except OSError:
            out[name] = None
    return out


def validate_code():
    """Imports the code as it now is on disk, in a separate interpreter, so
    a syntax error or a newly required package that isn't installed yet
    is caught before restarting into it."""
    try:
        result = _run_hidden([sys.executable, "-c", "import wallwalker, rgb_sync, mtg_wallpapers, frames, stream, updater, signing, razer_broadcast, synapse_lighting, lighting_conflicts"], cwd=HERE,
                             timeout=120)
    except Exception as exc:
        return False, f"couldn't run the check: {exc}"
    if result.returncode == 0:
        return True, ""
    lines = [l for l in (result.stderr or result.stdout).strip().splitlines() if l.strip()]
    return False, lines[-1] if lines else f"exit code {result.returncode}"


def relaunch():
    """Starts a fresh copy of the host (same interpreter, so pythonw stays
    pythonw) that waits for this one to exit before taking over."""
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    subprocess.Popen([sys.executable, str(HERE / "wallwalker.py"), "--after-restart"], cwd=HERE,
                     creationflags=flags, close_fds=True)


# ---------------------------------------------------------------------------
# Images and colors (pure logic)
# ---------------------------------------------------------------------------

def stream_cache_dir(cfg):
    if cfg.get("stream_cache_dir"):
        return Path(cfg["stream_cache_dir"])
    import mtg_wallpapers
    return mtg_wallpapers.OUTPUT_DIR / "stream-cache"


def library_dir(cfg):
    """The pre-rendered library's folder (whether or not it's in use)."""
    if cfg.get("wallpaper_dir"):
        return Path(cfg["wallpaper_dir"])
    import mtg_wallpapers  # reuse its MTG_WALLPAPER_DIR/IMAGES_DIR convention
    return mtg_wallpapers.IMAGES_DIR


def library_mode(cfg):
    """"local" or "stream" - resolving "auto" by whether the library
    folder has any images (stops at the first one, so it's cheap)."""
    mode = cfg.get("library_mode", "auto")
    if mode in ("local", "stream"):
        return mode
    try:
        has_images = any(p.suffix.lower() in IMAGE_EXTS for p in library_dir(cfg).iterdir())
    except OSError:
        has_images = False
    return "local" if has_images else "stream"


def wallpaper_dir(cfg):
    """Where the rotator draws from: the stream cache in streaming mode,
    otherwise the pre-rendered library."""
    return stream_cache_dir(cfg) if library_mode(cfg) == "stream" else library_dir(cfg)


def list_images(directory):
    if not directory.exists():
        return []
    return [p for p in directory.iterdir() if p.suffix.lower() in IMAGE_EXTS]


def pick_next(files, recent, shuffle, cursor=None):
    """Shuffle on: random, and recent (mutated in place as a ring buffer)
    keeps the last 20 shown from repeating unless everything has been
    shown. Shuffle off: steps through the cards in filename order, like
    cursor is a one-item list holding the position."""
    if not files:
        return None
    if not shuffle:
        ordered = sorted(files)
        cursor = cursor if cursor is not None else [-1]
        cursor[0] = (cursor[0] + 1) % len(ordered)
        return ordered[cursor[0]]
    pool = [f for f in files if f not in recent] or files
    choice = random.choice(pool)
    recent.append(choice)
    while len(recent) > 20:
        recent.pop(0)
    return choice


def fit_to_screen(img, size):
    """Scale to fit inside size without distortion, centered on black.
    Letterboxing rather than cover-cropping, because the rendered
    wallpapers carry overlays (name, artist, mana cost) near the edges
    that a crop would cut off on a monitor with a different aspect."""
    from PIL import Image, ImageOps

    if img.size == tuple(size):
        return img
    fitted = ImageOps.contain(img, size, Image.LANCZOS)
    if fitted.size == tuple(size):
        return fitted
    canvas = Image.new("RGB", size, (0, 0, 0))
    canvas.paste(fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2))
    return canvas


# The renderer names each face of a multi-image card
# "<face name> [SET-NUM] face<N> <8-hex id>.jpg" (mtg_wallpapers.card_filename),
# so faces of one card share the bracket and the id.
_FACE_RE = re.compile(r"\[(?P<setnum>[^\]]+)\] face(?P<face>\d+) (?P<id>[0-9a-fA-F]{8})\.[A-Za-z]+$")


def face_key(path):
    """(card key, face number) for a face file of a multi-image card, else None."""
    m = _FACE_RE.search(Path(path).name)
    return ((m.group("setnum"), m.group("id").lower()), int(m.group("face"))) if m else None


_NAME_RE = re.compile(r"^(?P<name>.*?) \[(?P<setnum>[^\]]+)\]")


def card_name(path):
    m = _NAME_RE.match(Path(path).stem)
    return m.group("name") if m else Path(path).stem


def card_setnum(path):
    m = _NAME_RE.match(Path(path).stem)
    return m.group("setnum") if m else ""


_ID_RE = re.compile(r" (?P<id>[0-9a-fA-F]{8})\.[A-Za-z]+$")


def card_id(path):
    """The 8-hex Scryfall id prefix every wallpaper's filename ends with
    (shared by all faces of a card), or None."""
    m = _ID_RE.search(Path(path).name)
    return m.group("id").lower() if m else None


TURNS_PER_REPORT = 60


def face_of(path):
    m = re.search(r" face(\d+) [0-9a-fA-F]{8}\.", Path(path).name)
    return int(m.group(1)) if m else 0


def turns_report_url(entries):
    """A prefilled GitHub issue (the rotation-report form) listing hand
    turns, one per line: <id8> <SET-NUM> <face> <total ccw degrees> <name>.
    The rotation-reports workflow reads it; nothing is sent until the user
    submits it on GitHub."""
    from urllib.parse import urlencode

    import updater

    lines = [f"{e['id']} {e['card']} {e.get('face', 0)} {int(e['total']) % 360} {e.get('name', '')}"
             for e in entries if e.get("id") and e.get("card")]
    query = urlencode({"template": "rotation-report.yml", "labels": "rotation-report",
                       "title": f"Card turns ({len(lines)})", "turns": "\n".join(lines)})
    return f"https://github.com/{updater.REPO}/issues/new?{query}"


def scryfall_url(path):
    """The card's page on Scryfall, from the [SET-NUM] in its filename."""
    setnum = card_setnum(path)
    if "-" not in setnum:
        return None
    code, number = setnum.split("-", 1)
    from urllib.parse import quote

    return f"https://scryfall.com/card/{quote(code.lower())}/{quote(number)}"


class Library:
    """The wallpaper folder's image list plus a double-faced-card index,
    re-read only when the folder's modification time changes (with ~55k
    files, listing and parsing every tick per monitor was real work)."""

    def __init__(self):
        self._dir = None
        self._mtime = None
        self.files = []
        self.singles = []     # files that aren't a face of a multi-image card
        self._faces = {}      # card key -> face paths, front first
        self.blocked = set()  # card ids the user chose never to see again
        self.allowed = None   # card ids matching the card filter (None: no filter)

    def set_blocked(self, ids):
        self.blocked = {i.lower() for i in ids}
        self._mtime = None    # re-filter on the next refresh

    def set_allowed(self, ids):
        self.allowed = None if ids is None else {i.lower() for i in ids}
        self._mtime = None

    def refresh(self, directory):
        directory = Path(directory)
        try:
            mtime = directory.stat().st_mtime
        except OSError:
            mtime = None
        if directory == self._dir and mtime == self._mtime and mtime is not None:
            return
        self._dir, self._mtime = directory, mtime
        self.files = list_images(directory)
        if self.blocked or self.allowed is not None:
            self.files = [p for p in self.files if card_id(p) not in self.blocked
                          and (self.allowed is None or card_id(p) in self.allowed)]
        groups = {}
        for path in self.files:
            key = face_key(path)
            if key:
                groups.setdefault(key[0], []).append((key[1], path))
        self._faces = {k: [p for _, p in sorted(v)] for k, v in groups.items() if len(v) >= 2}
        in_pairs = {p for faces in self._faces.values() for p in faces}
        # A lone face (its sibling failed to download) behaves like a single card.
        self.singles = [p for p in self.files if p not in in_pairs]

    def faces_of(self, path):
        """All faces (front first) if path belongs to a multi-image card, else None."""
        key = face_key(path)
        return self._faces.get(key[0]) if key else None

    def entries(self):
        """One (label, search text, path) per card for search/pickers - a
        double-faced card once, by its front, labelled "Front // Back (SET-NUM)"."""
        if getattr(self, "_entries_for", None) is not self.files:
            out = []
            for path in self.files:
                faces = self.faces_of(path)
                if faces and path != faces[0]:
                    continue
                names = [card_name(f) for f in (faces or [path])]
                label = f"{' // '.join(names)} ({card_setnum(path)})"
                out.append((label, label.lower(), path))
            out.sort(key=lambda e: e[1])
            self._entries, self._entries_for = out, self.files
        return self._entries

    def search(self, query, limit=200):
        """Entries whose label contains every word of query, best first:
        exact name, then name starting with the query, then the rest."""
        words = query.lower().split()
        if not words:
            return self.entries()[:limit]
        q = " ".join(words)
        hits = [e for e in self.entries() if all(w in e[1] for w in words)]

        def rank(e):
            name = e[1].rsplit(" (", 1)[0]
            front = name.split(" // ")[0]
            return (0 if q in (name, front) else 1 if name.startswith(q) else 2, e[1])

        hits.sort(key=rank)
        return hits[:limit]

    def find_by_setnum(self, set_code, number):
        """The file for one exact printing ("ISD", "51"), front face for a
        double-faced card; None if that printing isn't in the library."""
        want = f"{set_code}-{number}".upper()
        hits = [p for p in self.files if card_setnum(p).upper() == want]
        if not hits:
            return None
        faces = self.faces_of(hits[0])
        return faces[0] if faces else hits[0]

    def find_card(self, name, set_code=None):
        """Path for a card by name, optionally narrowed by set ("ISD" or
        "ISD-51"). An exact face name returns that face's own file (so the
        back of a DFC can be asked for directly); "Front // Back" returns
        the front. Several printings of an exact name: one at random.
        Otherwise the best partial match, or None."""
        q = " ".join(name.lower().split())

        def set_ok(path):
            if not set_code:
                return True
            sn, sc = card_setnum(path).upper(), set_code.strip().upper()
            return sn == sc or sn.startswith(sc + "-")

        exact = [p for p in self.files if set_ok(p) and card_name(p).lower() == q]
        exact += [e[2] for e in self.entries() if set_ok(e[2]) and e[1].rsplit(" (", 1)[0] == q and e[2] not in exact]
        if exact:
            return random.choice(exact)
        hits = [e for e in self.search(q, limit=100000) if set_ok(e[2])]
        return hits[0][2] if hits else None


class Rotator:
    """Decides what every monitor shows next and when. Pure logic - the
    windows only need .show(path) and .monitor, and scheduling goes
    through after(ms, fn) -> id / cancel(id), so it's testable without Tk.

    Windows are handled in physical left-to-right order. The leftmost one
    is the "lead": when it draws a double-faced card (and dfc_pairs is on),
    the card's other faces are queued for the monitors to its right, so the
    front shows on the left and the back beside it. Non-lead monitors pick
    only single-image cards, so a DFC never shows up as a stray lone face.
    In sync mode all monitors advance together (faces flip at once); in
    cascade mode each follows its left neighbour by cascade_seconds."""

    def __init__(self, windows, get_cfg, is_paused, after, cancel, library=None):
        self.order = sorted(windows, key=lambda w: (w.monitor["left"], w.monitor["top"]))
        self.get_cfg = get_cfg
        self.is_paused = is_paused
        self.after = after
        self.cancel = cancel
        self.library = library or Library()
        self.recent = []                 # shared, so two monitors never show the same card
        self.cursor = [-1]               # sequential (shuffle off) position, shared
        self.queued = {}                 # window -> path assigned by a DFC pairing
        self.on_screen = {}              # window -> path it's showing (or about to)
        self.held = set()                # windows a manual "hold" is keeping still
        self.extra = {}                  # window -> companion cards beside its main one (ultrawides)
        self._timers = {}                # key -> timer id
        self.warned_empty = False

    # --- scheduling -------------------------------------------------------

    def _mode(self):
        return "cascade" if self.get_cfg().get("rotation_mode") == "cascade" else "sync"

    def _interval_ms(self):
        return max(1, int(self.get_cfg().get("interval_seconds", 60))) * 1000

    def _stagger_ms(self):
        return max(0, int(float(self.get_cfg().get("cascade_seconds", 3)) * 1000))

    def _set_timer(self, key, ms, fn):
        old = self._timers.pop(key, None)
        if old is not None:
            self.cancel(old)
        self._timers[key] = self.after(ms, fn)

    def stop(self):
        for timer in self._timers.values():
            self.cancel(timer)
        self._timers.clear()

    def start(self, first_delay_ms=0):
        """(Re)starts from scratch - also used when rotation settings change."""
        self.stop()
        if self._mode() == "sync":
            self._set_timer("sync", first_delay_ms, self._sync_cycle)
        else:
            for i, w in enumerate(self.order):
                self._set_timer(w, first_delay_ms + i * self._stagger_ms(), lambda w=w: self._cascade_tick(w))

    def _reschedule_full_interval(self):
        """Everyone's next change a full interval from now (after a skip or
        a manually shown card, so it gets its full time on screen)."""
        self.stop()
        if self._mode() == "sync":
            self._set_timer("sync", self._interval_ms(), self._sync_cycle)
        else:
            for i, w in enumerate(self.order):
                self._set_timer(w, self._interval_ms() + i * self._stagger_ms(), lambda w=w: self._cascade_tick(w))

    def skip(self):
        """Advance every monitor now (even while paused or held), then carry on."""
        self.held.clear()
        self._advance(self.order, force=True)
        self._reschedule_full_interval()

    def resume(self):
        self.held.clear()

    def display(self, path, target="all", when="now", hold=False, faces=None):
        """Show a specific card. target: "all" or a 0-based position in
        left-to-right order. On "all", a double-faced card spreads its faces
        left to right (front first) and a single card goes on every monitor;
        on one monitor, exactly the file given (so a back face can be asked
        for directly). when: "now", or "next" to queue it for each target's
        next change. hold: keep those monitors on it until resumed/skipped.
        Returns {position: filename} for logging/feedback."""
        path = Path(path)
        if target == "all":
            # faces: given explicitly for cards fetched on demand, which
            # aren't in the library's face index.
            faces = faces or self.library.faces_of(path)
            if faces and len(self.order) > 1 and self._slots(self.order[0]) == 1:
                assignment = dict(zip(self.order, faces))
            else:
                assignment = {w: (faces[0] if faces else path) for w in self.order}
        else:
            assignment = {self.order[int(target)]: path}
        if when == "next":
            for w, f in assignment.items():
                self.queued[w] = f
        else:
            for w, f in assignment.items():
                self.queued.pop(w, None)
                self.on_screen[w] = f
                self._put(w, f, faces=faces if target == "all" else None)
            self._reschedule_full_interval()
        if hold:
            self.held.update(assignment)
        return {self.order.index(w): f.name for w, f in assignment.items()}

    def set_windows(self, windows):
        """Monitors came or went. Forgets everything about windows that are
        gone (queued faces, holds, timers), keeps the rest exactly as they
        are, and in cascade mode gives new windows their own timer. Returns
        the windows that are new - the caller fills them (fill/place)."""
        new_order = sorted(windows, key=lambda w: (w.monitor["left"], w.monitor["top"]))
        gone = [w for w in self.order if w not in new_order]
        added = [w for w in new_order if w not in self.order]
        for w in gone:
            self.queued.pop(w, None)
            self.on_screen.pop(w, None)
            self.extra.pop(w, None)
            self.held.discard(w)
            timer = self._timers.pop(w, None)
            if timer is not None:
                self.cancel(timer)
        self.order = new_order
        if self._mode() == "cascade":
            for w in added:
                self._set_timer(w, self._interval_ms(), lambda w=w: self._cascade_tick(w))
        return added

    def fill(self, windows):
        """A card on each of these now, even while paused (a new monitor
        shouldn't sit black until rotation resumes)."""
        self._advance([w for w in self.order if w in windows], force=True)

    def place(self, window, path):
        """Puts a specific card back on a window (one rebuilt after Explorer
        restarted), without touching any timers."""
        self.on_screen[window] = Path(path)
        self._put(window, Path(path))

    def redraw(self, windows):
        """Show the same cards again (Appearance changed), adding or dropping
        companions if the number of cards per screen changed."""
        for w in self.order:
            if w in windows and w in self.on_screen:
                self._put(w, self.on_screen[w], reuse=True)

    # --- ultrawide companions -------------------------------------------

    @staticmethod
    def _slots(window):
        return max(1, int(getattr(window, "slots", 1) or 1))

    def _companions(self, window, path, faces=None, keep=()):
        """Cards to show beside path on a window with room for more than one:
        keep (companions it already has) first, then a double-faced card's
        other faces, then other cards that aren't on any screen."""
        n = self._slots(window) - 1
        if n <= 0:
            return []
        chosen = [k for k in keep if k != path][:n]
        for f in (faces or self.library.faces_of(path) or []):
            if f != path and f not in chosen and len(chosen) < n:
                chosen.append(f)
        taken = {path, *chosen, *self.on_screen.values()}
        for w, extra in self.extra.items():
            if w is not window:
                taken.update(extra)
        pool = [p for p in (self.library.singles or self.library.files) if p not in taken]
        cfg = self.get_cfg()
        while len(chosen) < n and pool:
            pick = pick_next(pool, self.recent, cfg.get("shuffle", True), self.cursor)
            if pick is None:
                break
            chosen.append(pick)
            pool.remove(pick)
        return chosen

    def _put(self, window, path, reuse=False, faces=None):
        keep = [c for c in self.extra.get(window, []) if Path(c).exists()] if reuse else []
        companions = self._companions(window, path, faces, keep)
        self.extra[window] = companions
        if companions:
            window.show(path, companions)
        else:
            window.show(path)

    def _sync_cycle(self):
        if not self.is_paused():
            self._advance([w for w in self.order if w not in self.held])
        self._set_timer("sync", 1000 if self.is_paused() else self._interval_ms(), self._sync_cycle)

    def _cascade_tick(self, window):
        if not self.is_paused() and window not in self.held:
            self._advance([window])
        self._set_timer(window, 1000 if self.is_paused() else self._interval_ms(),
                        lambda: self._cascade_tick(window))

    # --- choosing -------------------------------------------------------

    def _advance(self, windows, force=False):
        cfg = self.get_cfg()
        self.library.refresh(wallpaper_dir(cfg))
        if not self.library.files:
            if not self.warned_empty:
                log.warning("No wallpaper images in %s - has mtg_wallpapers.py been run yet?", wallpaper_dir(cfg))
                self.warned_empty = True
            return
        self.warned_empty = False
        for w in windows:
            path = self.choose(w)
            if path:
                self.on_screen[w] = path
                self._put(w, path)

    def choose(self, window):
        if window in self.queued:
            return self.queued.pop(window)
        cfg = self.get_cfg()
        pairing = cfg.get("dfc_pairs", True) and len(self.order) > 1
        is_lead = window is self.order[0]
        pool = self.library.files if (is_lead or not pairing) else (self.library.singles or self.library.files)
        # Never what another monitor is showing - the shared recent-history
        # alone can't guarantee that once the whole library is "recent".
        others = {p for w, p in self.on_screen.items() if w is not window}
        others.update(p for w, extra in self.extra.items() if w is not window for p in extra)
        if others:
            pool = [p for p in pool if p not in others] or pool
        path = pick_next(pool, self.recent, cfg.get("shuffle", True), self.cursor)
        ultrawide = self._slots(window) > 1 and cfg.get("dfc_pairs", True)
        if path is None or not ((pairing and is_lead) or ultrawide):
            return path
        faces = self.library.faces_of(path)
        if not faces:
            return path
        # Lead shows the front whichever face was drawn; the rest go right
        # (but never onto a monitor a manual hold is keeping still) - or,
        # if the lead is an ultrawide, beside the front on the same screen.
        if self._slots(window) > 1:
            return faces[0]
        neighbours = [w for w in self.order[1:] if w not in self.held]
        for w, face in zip(neighbours, faces[1:]):
            self.queued[w] = face
        log.info("Double-faced card: %s", " | ".join(f.name for f in faces[:len(self.order)]))
        return faces[0]


# ---------------------------------------------------------------------------
# Monitors coming and going (pure logic; the Win32/Tk side is in main)
# ---------------------------------------------------------------------------

def monitor_key(m):
    """What identifies "the same monitor" across layout changes: where it is
    and how big. A resolution change therefore counts as remove + add."""
    return (m["left"], m["top"], m["width"], m["height"])


def layout_signature(monitors):
    return tuple(sorted(monitor_key(m) + (bool(m.get("primary")),) for m in monitors))


def match_monitors(old, new):
    """Pairs up two monitor lists by geometry. Returns (pairs, removed,
    added): pairs is [(old_index, new_index)], removed old indices with no
    match, added new indices with no match."""
    unmatched = {}
    for i, m in enumerate(old):
        unmatched.setdefault(monitor_key(m), []).append(i)
    pairs, added = [], []
    for j, m in enumerate(new):
        bucket = unmatched.get(monitor_key(m))
        if bucket:
            pairs.append((bucket.pop(0), j))
        else:
            added.append(j)
    removed = sorted(i for bucket in unmatched.values() for i in bucket)
    return pairs, removed, added


class LayoutWatcher:
    """Fed the monitor list every couple of seconds; returns a new layout
    only once it has differed from the current one and stayed the same for
    settle_seconds. Plugging, docking, sleep/wake and resolution changes all
    pass through several in-between layouts, and rebuilding windows for
    each would flash. An empty list (every display momentarily gone) is
    never acted on."""

    def __init__(self, monitors, settle_seconds=3.0, clock=time.monotonic):
        self.current = layout_signature(monitors)
        self.settle_seconds = settle_seconds
        self.clock = clock
        self._pending, self._since = None, None

    def poll(self, monitors):
        if not monitors:
            self._pending = None
            return None
        sig = layout_signature(monitors)
        if sig == self.current:
            self._pending = None
            return None
        if sig != self._pending:
            self._pending, self._since = sig, self.clock()
            return None
        if self.clock() - self._since < self.settle_seconds:
            return None
        self.current, self._pending = sig, None
        return monitors


def pin_health(windows, is_pinned):
    """(dead, unpinned): windows whose Tk window no longer exists (its
    parent - Explorer's desktop window - was destroyed, which takes child
    windows with it), and live windows that were pinned but aren't any more.
    is_pinned(window) -> bool is only asked about pinned, live windows."""
    dead = [w for w in windows if not w.alive()]
    unpinned = [w for w in windows if w not in dead and w.pinned_parent and not is_pinned(w)]
    return dead, unpinned


def dominant_colors(img, max_colors=6):
    """Center 70% crop, downsample to 200x200, bucket by coarse RGB
    (3 bits/channel), rank by pixel count, skip near-black - the same
    approach the original browser version used."""
    small = img.convert("RGB").resize((200, 200))
    w, h = small.size
    cropped = small.crop((int(w * 0.15), int(h * 0.15), int(w * 0.85), int(h * 0.85)))
    buckets = {}
    raw = cropped.tobytes()  # not getdata(): deprecated, removed in Pillow 14
    for i in range(0, len(raw), 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        if r + g + b < 90:
            continue
        key = ((r >> 5) << 6) | ((g >> 5) << 3) | (b >> 5)
        count, rs, gs, bs = buckets.get(key, (0, 0, 0, 0))
        buckets[key] = (count + 1, rs + r, gs + g, bs + b)
    ranked = sorted(buckets.values(), key=lambda v: v[0], reverse=True)[:max_colors]
    return [(rs // c, gs // c, bs // c) for c, rs, gs, bs in ranked]


def saturate(rgb, boost):
    """Pull each channel away from the channel average - same formula as
    original browser version."""
    if boost == 1.0:
        return rgb
    avg = sum(rgb) / 3
    return tuple(max(0, min(255, round(avg + (v - avg) * boost))) for v in rgb)


# ---------------------------------------------------------------------------
# "Show this card" requests (tray picker, CLI, or any script)
# ---------------------------------------------------------------------------

def resolve_request(req, library, monitor_count):
    """Turns a request dict into what Rotator.display() needs.
    Request keys: action ("show" default, "resume", "skip"); card (name),
    set (e.g. "ISD"), file (exact filename in the wallpaper folder),
    face (1 = front, 2 = back...), monitor ("all" or 1..N, left to right),
    when ("now" or "next"), hold (bool).
    Returns ("resume",) / ("skip",) / ("show", path, target, when, hold), or
    ("fetch", {"name", "set", "face"}, target, when, hold) when the card isn't
    in the library and should be fetched from Scryfall.
    Raises ValueError with a readable message for anything unusable."""
    action = req.get("action", "show")
    if action in ("resume", "skip", "tray"):
        return (action,)
    if action == "turn":
        angle = {"left": 90, "right": 270, "180": 180, "upside-down": 180}.get(str(req.get("direction")).lower())
        if angle is None:
            raise ValueError("turn needs left, right or 180")
        target, _, _ = _request_placement(req, monitor_count)
        return ("turn", list(range(monitor_count)) if target == "all" else [target], angle)
    if action != "show":
        raise ValueError(f"unknown action {action!r}")
    if req.get("file"):
        path = next((f for f in library.files if f.name == req["file"]), None)
        if path is None:
            raise ValueError(f"no file named {req['file']!r} in the wallpaper folder")
    elif req.get("card"):
        path = library.find_card(req["card"], req.get("set"))
    else:
        raise ValueError("a show request needs 'card' or 'file'")
    target, when, hold = _request_placement(req, monitor_count)
    if path is None:
        return ("fetch", {"name": req["card"], "set": req.get("set"), "face": req.get("face")}, target, when, hold)
    if req.get("face"):
        faces = library.faces_of(path) or [path]
        index = int(req["face"]) - 1
        if not 0 <= index < len(faces):
            raise ValueError(f"{card_name(path)} has {len(faces)} face(s), not {req['face']}")
        path = faces[index]
    return ("show", path, target, when, hold)


def _request_placement(req, monitor_count):
    monitor = req.get("monitor", "all")
    if str(monitor).lower() == "all":
        target = "all"
    else:
        try:
            target = int(monitor) - 1
        except (TypeError, ValueError):
            raise ValueError(f"monitor must be 'all' or 1-{monitor_count}, not {monitor!r}") from None
        if not 0 <= target < monitor_count:
            raise ValueError(f"monitor must be 'all' or 1-{monitor_count}, not {monitor!r}")
    when = req.get("when", "now")
    if when not in ("now", "next"):
        raise ValueError(f"when must be 'now' or 'next', not {when!r}")
    return target, when, bool(req.get("hold", False))


# "Delver of Secrets // Insectile Aberration · Innistrad (ISD) #51 · Scryfall
# Magic The Gathering Search" - plus whatever the browser appends (" and 3
# more pages - Personal - Microsoft Edge").
_SCRYFALL_TITLE_RE = re.compile(
    r"^(?P<name>.+?) \u00b7 (?P<setname>.+?) \((?P<set>[A-Za-z0-9]+)\) #(?P<num>[^\s\u00b7]+) \u00b7 Scryfall")


def parse_scryfall_title(title):
    """{"name", "set", "number"} for a Scryfall card page's window title,
    else None."""
    m = _SCRYFALL_TITLE_RE.match(title or "")
    if not m:
        return None
    return {"name": m.group("name").strip(), "set": m.group("set").upper(), "number": m.group("num")}


class ScryfallFollower:
    """Turns a stream of foreground-window titles into actions. Pure logic.
    feed(title) returns ("show", card) when a new Scryfall card page comes
    to the front, ("left",) when you move off Scryfall card pages after
    one was shown, else None. A title that mentions Scryfall but doesn't
    parse is returned as ("unparsed", title) once, so a format change can
    be diagnosed from the log; nothing is ever returned for other titles."""

    MAX_UNPARSED_REPORTS = 5

    def __init__(self):
        self.current = None      # (set, number) of the card last shown
        self._unparsed = set()

    def feed(self, title):
        card = parse_scryfall_title(title)
        if card:
            key = (card["set"], card["number"])
            if key == self.current:
                return None
            self.current = key
            return ("show", card)
        on_scryfall = bool(title) and "scryfall" in title.lower()
        if on_scryfall and title not in self._unparsed and len(self._unparsed) < self.MAX_UNPARSED_REPORTS:
            self._unparsed.add(title)
            return ("unparsed", title)
        if self.current is not None and not on_scryfall:
            self.current = None
            return ("left",)
        return None


def scryfall_action(payload):
    """Maps a browser-extension report to a UI action, or None if malformed.
    {"card": {"set", "number", "slug"}} -> ("scryfall", card dict);
    {"left": true} -> ("scryfall_left",)."""
    if not isinstance(payload, dict):
        return None
    if payload.get("left"):
        return ("scryfall_left",)
    card = payload.get("card")
    if not isinstance(card, dict) or not card.get("set") or not card.get("number"):
        return None
    name = str(card.get("slug") or "").replace("-", " ").strip()
    return ("scryfall", {"name": name, "set": str(card["set"]).upper()[:12], "number": str(card["number"])[:12]})


def start_scryfall_listener(ports, on_action):
    """Loopback-only HTTP endpoint for the Follow Scryfall browser extension
    (browser-extension/). Only POST /scryfall with the X-MTG-Wallpapers
    header is accepted: a web page can't send a custom header cross-origin
    without a CORS preflight, and preflights are refused, so only the
    extension (which has host permission for this address) can drive it.
    ports: one port or a list, tried in order (see DEFAULTS["scryfall_ports"]).
    Returns the server, or None if none could be bound."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code):
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_OPTIONS(self):
            self._reply(403)

        def do_GET(self):
            # The extension's "is the host on this port?" probe.
            ok = self.path == "/ping" and self.headers.get("X-MTG-Wallpapers") == "1"
            self._reply(204 if ok else 404)

        def do_POST(self):
            if self.path != "/scryfall" or self.headers.get("X-MTG-Wallpapers") != "1":
                return self._reply(403)
            try:
                length = min(int(self.headers.get("Content-Length") or 0), 4096)
                action = scryfall_action(json.loads(self.rfile.read(length) or b"{}"))
            except Exception:
                action = None
            if action is None:
                return self._reply(400)
            on_action(action)
            self._reply(204)

        def log_message(self, *args):
            pass  # keep the browser's polling out of wallwalker.log

    server, errors = None, []
    for port in ([ports] if isinstance(ports, int) else list(ports)):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", int(port)), Handler)
            break
        except OSError as exc:
            errors.append(f"{port}: {exc}")
    if server is None:
        log.warning("Follow Scryfall: couldn't listen on any of %s for the browser extension (%s)",
                    ports, "; ".join(errors))
        return None
    if errors:
        log.info("Follow Scryfall: skipped unavailable port(s): %s", "; ".join(errors))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True, name="scryfall_listener").start()
    log.info("Follow Scryfall: listening for the browser extension on 127.0.0.1:%d", server.server_address[1])
    return server


# SHQueryUserNotificationState: what Windows itself uses to hold
# notifications back during games and presentations.
QUNS_FULLSCREEN = {2, 3, 4}   # busy (fullscreen app), D3D exclusive fullscreen, presentation mode


# The desktop, taskbar and shell overlays are never "a game".
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow", "TkTopLevel", "Tk"}


def covers_a_monitor(rect, monitors):
    """True if a window rect (left, top, right, bottom) covers a whole
    monitor, taskbar included - borderless-fullscreen games do; maximized
    windows stop at the taskbar."""
    left, top, right, bottom = rect
    return any(left <= m["left"] and top <= m["top"] and right >= m["left"] + m["width"]
               and bottom >= m["top"] + m["height"] for m in monitors)


# Windows' "busy" state on its own is weak evidence: it also flickers on
# for a few seconds outside games (and stayed on ~40 s while Fortnite was
# closing), so it has to hold this long before the lights hand over.
# Exclusive fullscreen, presentations and a window covering a whole
# monitor count after the normal few seconds.
QUNS_BUSY = 2
WEAK_FULLSCREEN_HOLD = 60.0
FULLSCREEN_HOLD = 3.0


def fullscreen_hold(why):
    return WEAK_FULLSCREEN_HOLD if why == f"notification state {QUNS_BUSY}" else FULLSCREEN_HOLD


def foreground_window_info():
    """(class name, (left, top, right, bottom)) of the foreground window,
    or None."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    user32 = _user32()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return buf.value, None
    return buf.value, (r.left, r.top, r.right, r.bottom)


def fullscreen_app_active(monitors, foreground=None):
    """(active, why). Strong signs first - exclusive fullscreen or a
    presentation (Windows' own notification check), or the foreground
    window covering a whole monitor (borderless games, which Windows
    doesn't always flag) - then Windows' weaker "busy" state."""
    if sys.platform != "win32":
        return False, ""
    state = ctypes.c_int(0)
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        state.value = 0
    if state.value in QUNS_FULLSCREEN and state.value != QUNS_BUSY:
        return True, f"notification state {state.value}"
    fg = foreground if foreground is not None else foreground_window_info()
    if fg and fg[0] not in SHELL_CLASSES and fg[1] and covers_a_monitor(fg[1], monitors):
        return True, f"borderless window ({fg[0]})"
    if state.value == QUNS_BUSY:
        return True, f"notification state {QUNS_BUSY}"
    return False, ""


class Debounce:
    """A bool that only flips after the raw value has held for `hold`
    seconds - alt-tabbing out of a game for a moment changes nothing."""

    def __init__(self, hold=3.0, value=False):
        self.hold, self.value = hold, value
        self._since = None

    def feed(self, raw, now, hold=None):
        if raw == self.value:
            self._since = None
            return None
        if self._since is None:
            self._since = now
        if now - self._since >= (self.hold if hold is None else hold):
            self.value, self._since = raw, None
            return raw
        return None


def foreground_window_title():
    if sys.platform != "win32":
        return ""
    user32 = _user32()
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def write_request(req):
    """Drops a request for the running host. Written to a temp name and
    renamed, so the host never reads a half-written file."""
    REQUESTS_DIR.mkdir(exist_ok=True)
    # Sortable by time, and unique even within one clock tick: Windows'
    # clock is coarse enough that two quick requests got the same name and
    # the second silently replaced the first. The counter keeps order
    # within this process; the random part keeps processes apart.
    write_request.seq = getattr(write_request, "seq", 0) + 1
    final = REQUESTS_DIR / f"{time.time_ns():020d}-{write_request.seq:06d}-{os.urandom(4).hex()}.json"
    tmp = final.with_suffix(".tmp")
    tmp.write_text(json.dumps(req), encoding="utf-8")
    tmp.replace(final)
    return final


def take_requests():
    """Pending request files, oldest first, each removed as it's read.
    Unparsable files are logged and removed rather than retried forever."""
    if not REQUESTS_DIR.is_dir():
        return []
    out = []
    for f in sorted(REQUESTS_DIR.glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8-sig")))
        except Exception as exc:
            log.warning("Ignoring unreadable request %s: %s", f.name, exc)
        f.unlink(missing_ok=True)
    return out


def cli(argv):
    """wallwalker show|find|resume|skip ... - talks to the running
    host through request files; find just searches the library."""
    import argparse

    ap = argparse.ArgumentParser(prog="wallwalker", description="Control the running Wallwalker.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    show = sub.add_parser("show", help="show a specific card")
    show.add_argument("card", nargs="?", help='card name, e.g. "Delver of Secrets" (partial names work)')
    show.add_argument("--set", help='set code, e.g. ISD (or ISD-51 for one printing)')
    show.add_argument("--file", help="exact filename in the wallpaper folder instead of a name")
    show.add_argument("--face", type=int, help="1 = front, 2 = back of a double-faced card")
    show.add_argument("--monitor", default="all", help="all (default) or 1..N, numbered left to right")
    show.add_argument("--next", action="store_true", help="queue it for the next change instead of now")
    show.add_argument("--hold", action="store_true", help="keep it there until resumed/skipped")
    find = sub.add_parser("find", help="search the wallpaper library")
    find.add_argument("query", nargs="+")
    find.add_argument("--limit", type=int, default=25)
    sub.add_parser("resume", help="release held monitors and unpause")
    sub.add_parser("skip", help="advance every monitor now")
    turn = sub.add_parser("turn", help="turn the card on a monitor (like Tray > Current cards > Turn ...)")
    turn.add_argument("direction", choices=["left", "right", "180"])
    turn.add_argument("--monitor", default="1", help="1..N, numbered left to right (default 1), or all")
    sub.add_parser("tray", help="show the tray icon again if it has gone missing")
    args = ap.parse_args(argv)

    if args.cmd == "find":
        library = Library()
        library.refresh(wallpaper_dir(read_config()))
        hits = library.search(" ".join(args.query), limit=args.limit)
        for label, _, path in hits:
            print(f"{label}    [{path.name}]")
        if not hits:
            print("No matches.")
        return 0 if hits else 1
    if args.cmd == "show":
        if not (args.card or args.file):
            ap.error("show needs a card name or --file")
        req = {"action": "show", "card": args.card, "set": args.set, "file": args.file, "face": args.face,
               "monitor": args.monitor, "when": "next" if args.next else "now", "hold": args.hold}
        req = {k: v for k, v in req.items() if v not in (None, False)}
    elif args.cmd == "turn":
        req = {"action": "turn", "direction": args.direction, "monitor": args.monitor}
    else:
        req = {"action": args.cmd}
    path = write_request(req)
    print(f"Request sent ({path.name}). If nothing happens, check that the host is running and see wallwalker.log.")
    return 0


# ---------------------------------------------------------------------------
# Tray icon: the planeswalker symbol from the Mana font
# ---------------------------------------------------------------------------

# U+E623 is .ms-planeswalker in andrewgioia/mana's mana.css. Used only if
# the CSS can't be read; the CSS lookup is authoritative.
PLANESWALKER_CODEPOINT_FALLBACK = "\ue623"
_PLANESWALKER_RE = re.compile(r'\.ms-planeswalker::before[^{]*\{\s*content:\s*"\\([0-9a-fA-F]+)"')


def planeswalker_glyph(css_text):
    """The rule is a comma-joined selector list (.ms-planeswalker::before,
    .ms-watermark-planeswalker::before { ... }), which is exactly the kind
    mtg_wallpapers._load_mana_map deliberately skips - hence its own regex."""
    m = _PLANESWALKER_RE.search(css_text)
    return chr(int(m.group(1), 16)) if m else PLANESWALKER_CODEPOINT_FALLBACK


def mana_font_files():
    """The renderer's cached Mana font + CSS (MTG_WALLPAPER_DIR\\.meta\\mana),
    downloaded only if not cached yet. The host never forces a refresh -
    the weekly render does that."""
    import mtg_wallpapers

    ttf, css = mtg_wallpapers.MANA_DIR / "mana.ttf", mtg_wallpapers.MANA_DIR / "mana.css"
    if ttf.exists() and css.exists():
        return ttf, css
    return mtg_wallpapers._ensure_mana_assets()


def taskbar_is_light():
    """Windows' taskbar/tray theme (not the app theme): a white glyph
    vanishes on a light taskbar and a black one on a dark taskbar."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "SystemUsesLightTheme")[0] == 1
    except OSError:
        return False  # pre-1903 Windows, or the value isn't set: dark is the default


def planeswalker_icon_image(size=64, light_background=False, font_files=None, supersample=4):
    """The planeswalker glyph, scaled to fill the icon, black for a light
    taskbar and white for a dark one. Falls back to a plain dot (and logs
    why) only if the Mana font can't be found or downloaded."""
    from PIL import Image, ImageDraw, ImageFont

    color = (0, 0, 0, 255) if light_background else (255, 255, 255, 255)
    render = size * supersample
    img = Image.new("RGBA", (render, render), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    try:
        ttf, css = font_files or mana_font_files()
        glyph = planeswalker_glyph(Path(css).read_text(encoding="utf-8"))
        probe = ImageFont.truetype(str(ttf), render)
        x0, y0, x1, y1 = draw.textbbox((0, 0), glyph, font=probe)
        if x1 <= x0 or y1 <= y0:
            raise ValueError("planeswalker glyph rendered empty")
        font = ImageFont.truetype(str(ttf), max(1, int(render * render * 0.94 / max(x1 - x0, y1 - y0))))
        x0, y0, x1, y1 = draw.textbbox((0, 0), glyph, font=font)
        draw.text(((render - (x1 - x0)) / 2 - x0, (render - (y1 - y0)) / 2 - y0), glyph, font=font, fill=color)
    except Exception as exc:
        log.warning("Could not render the planeswalker icon from the Mana font (%s) - "
                    "using a plain placeholder until the font is cached", exc)
        pad = render * 0.2
        draw.ellipse([pad, pad, render - pad, render - pad], fill=color)
    return img.resize((size, size), Image.LANCZOS)


def rgb_status_text(state):
    """A callable for the tray's (disabled) status line - pystray re-reads
    it each time the menu opens."""
    def text(item):
        if not state["cfg"].get("rgb_override_enabled", False):
            return "RGB sync is off"
        st = state.get("rgb_status") or {}
        short = lambda v: v if len(v) <= 40 else v[:39] + "\u2026"  # full text is in the log
        return f"OpenRGB: {short(st.get('openrgb', '...'))}  |  Razer: {short(st.get('razer', '...'))}"
    return text


def _run_hidden(args, **kwargs):
    return subprocess.run(args, capture_output=True, text=True,
                          creationflags=0x08000000 if sys.platform == "win32" else 0, **kwargs)  # CREATE_NO_WINDOW


def openrgb_task_exists():
    if sys.platform != "win32":
        return False
    try:
        return _run_hidden(["schtasks", "/query", "/tn", OPENRGB_TASK]).returncode == 0
    except OSError:
        return False


def launch_openrgb():
    """OpenRGBBackend's launcher: runs the elevated on-demand task from
    setup-openrgb.ps1 (no UAC prompt - the task already holds the rights).
    Returns False if it isn't set up."""
    if not openrgb_task_exists():
        return False
    result = _run_hidden(["schtasks", "/run", "/tn", OPENRGB_TASK])
    if result.returncode != 0:
        log.warning("Couldn't start the %s task: %s", OPENRGB_TASK, (result.stderr or result.stdout).strip())
        return False
    log.info("Started OpenRGB via the %s task", OPENRGB_TASK)
    return True


def run_openrgb_setup(on_done):
    """Opens setup-openrgb.ps1 in its own console (it prompts and asks for
    UAC) and calls on_done from a watcher thread once it exits."""
    script = HERE / "setup-openrgb.ps1"
    proc = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                            creationflags=0x00000010 if sys.platform == "win32" else 0)  # CREATE_NEW_CONSOLE
    threading.Thread(target=lambda: (proc.wait(), on_done()), daemon=True, name="openrgb_setup").start()


def tray_icon_class():
    """pystray's Windows backend builds the native menu once and caches it,
    rebuilding only after a click - and a click here only queues the
    change for the Tkinter thread, so that rebuild would capture the old
    state (checkmarks one click behind, a status line that never updates).
    Rebuilding on right-click, on the tray's own thread, right before the
    menu is shown keeps it current without touching menus cross-thread.
    Relies on pystray 0.19's private _on_notify/_update_menu (version
    pinned in requirements-host.txt); falls back to stock otherwise."""
    base = pystray.Icon
    if sys.platform != "win32" or not (hasattr(base, "_on_notify") and hasattr(base, "_update_menu")):
        return base

    class FreshMenuIcon(base):
        def _on_notify(self, wparam, lparam):
            if lparam == 0x0205:  # WM_RBUTTONUP
                try:
                    self._update_menu()
                except Exception:
                    log.debug("Menu refresh failed", exc_info=True)
            return super()._on_notify(wparam, lparam)

    return FreshMenuIcon


def load_host_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_host_state(data):
    tmp = STATE_PATH.with_suffix(".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, STATE_PATH)
    except OSError:
        log.warning("Could not save %s", STATE_PATH.name, exc_info=True)


RETRY_FAILED_REFRESH_HOURS = 6


def library_refresh_due(now, days, last_ok, last_attempt):
    """Whether the automatic library refresh should run now. days <= 0:
    never. A refresh that failed is retried after a few hours rather than
    a week. Times are epoch seconds (None: never)."""
    if not days or days <= 0:
        return False
    if last_attempt and now - last_attempt < RETRY_FAILED_REFRESH_HOURS * 3600 and \
            (not last_ok or last_attempt > last_ok):
        return False
    return last_ok is None or now - last_ok >= days * 86400


LEGACY_REFRESH_TASK = "MTG Wallpaper Update"


def remove_legacy_refresh_task():
    """Older installs refreshed the library from a Windows scheduled task;
    the app does it itself now, so the task would only run it twice."""
    if sys.platform != "win32":
        return
    try:
        flags = 0x08000000  # CREATE_NO_WINDOW
        found = subprocess.run(["schtasks", "/Query", "/TN", LEGACY_REFRESH_TASK], capture_output=True,
                               creationflags=flags, timeout=20)
        if found.returncode == 0:
            gone = subprocess.run(["schtasks", "/Delete", "/TN", LEGACY_REFRESH_TASK, "/F"], capture_output=True,
                                  creationflags=flags, timeout=20)
            log.info("Removed the old '%s' scheduled task (the app refreshes the library itself now): %s",
                     LEGACY_REFRESH_TASK, "ok" if gone.returncode == 0 else gone.stderr.decode(errors="replace"))
    except Exception:
        log.warning("Couldn't check for the old '%s' scheduled task", LEGACY_REFRESH_TASK, exc_info=True)


def path_with(path_value, folder):
    """The user PATH value with folder appended, or None if it's there
    already (compared case-insensitively, ignoring a trailing slash)."""
    want = str(folder).rstrip("\\/").lower()
    parts = [p for p in (path_value or "").split(";") if p]
    if any(os.path.expandvars(p).rstrip("\\/").lower() == want for p in parts):
        return None
    return ";".join(parts + [str(folder)])


def ensure_command_on_path():
    """Put the app folder on the user's PATH so `wallwalker resume` (the
    wallwalker.cmd beside this file) works from any terminal. User-level
    (HKCU), no admin; terminals opened afterwards pick it up."""
    if sys.platform != "win32":
        return
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                            winreg.KEY_READ | winreg.KEY_WRITE) as key:
            try:
                current, kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                current, kind = "", winreg.REG_EXPAND_SZ
            new = path_with(current, HERE)
            if new is None:
                return
            winreg.SetValueEx(key, "Path", 0, kind if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ)
                              else winreg.REG_EXPAND_SZ, new)
        # Tell Explorer the environment changed, so new terminals see it.
        result = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 3000,
                                                 ctypes.byref(result))
        log.info("Added %s to your PATH: `wallwalker` works in new terminals", HERE)
    except Exception:
        log.warning("Couldn't add the app folder to PATH", exc_info=True)


LIBRARY_PROGRESS = re.compile(r"\[\s*(\d+)%\]\s+(\d+)/(\d+)")


class LibraryRefresh:
    """Runs the library downloader (mtg_wallpapers.py) in the background
    from the tray: no console window, progress parsed from its output,
    stoppable. on_done(returncode, summary) is called from the reader
    thread when it exits."""

    def __init__(self, on_done, command=None, env=None):
        self.on_done = on_done
        self.command = command or [sys.executable, "-u", str(HERE / "mtg_wallpapers.py")]
        self.env = env
        self.proc = None
        self.progress = None    # (done, total)
        self.summary = ""
        self.stopped = False
        self.automatic = False   # started by the weekly schedule, not from the menu

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def status_text(self):
        if self.progress:
            done, total = self.progress
            return f"Library: {done * 100 // max(1, total)}% ({done:,}/{total:,})"
        return "Library: starting..."

    def start(self):
        if self.running:
            return False
        self.progress, self.summary, self.stopped = None, "", False
        self.proc = subprocess.Popen(
            self.command, cwd=HERE, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            creationflags=0x08000000 if sys.platform == "win32" else 0)  # CREATE_NO_WINDOW
        threading.Thread(target=self._read, daemon=True, name="library_refresh").start()
        log.info("Library refresh started")
        return True

    def stop(self):
        if self.running:
            self.stopped = True
            self.proc.terminate()

    def _read(self):
        buf = ""
        while True:
            chunk = self.proc.stdout.read1(4096) if hasattr(self.proc.stdout, "read1") else self.proc.stdout.read(4096)
            if not chunk:
                break
            buf += chunk.decode("utf-8", "replace")
            # Progress lines end in \r (redrawn in place), log lines in \n.
            *lines, buf = re.split(r"[\r\n]", buf)
            for line in lines:
                self._line(line)
        if buf:
            self._line(buf)
        code = self.proc.wait()
        log.info("Library refresh ended (exit %s): %s", code, self.summary or "no summary")
        self.on_done(code, self.summary)

    def _line(self, line):
        m = LIBRARY_PROGRESS.search(line)
        if m:
            self.progress = (int(m.group(2)), int(m.group(3)))
        elif "Complete:" in line:
            self.summary = line.split("Complete:", 1)[1].strip()
        elif "All caught up" in line:
            self.summary = "already up to date"
        elif "[ERROR]" in line:
            self.summary = line.split("[ERROR]", 1)[1].strip()


def current_card_label(state, index):
    """Tray label for monitor index's card ("" hides the entry)."""
    windows = state.get("windows") or []
    if index >= len(windows) or not getattr(windows[index], "current_path", None):
        return ""
    name = card_name(windows[index].current_path)
    return name if len(windows) == 1 else f"Monitor {index + 1}: {name}"


def _current_card_item(state, index):
    return pystray.MenuItem(
        lambda item: current_card_label(state, index),
        pystray.Menu(
            pystray.MenuItem("Open on Scryfall", lambda icon, item: UI_ACTIONS.put(("card_open", index))),
            pystray.MenuItem("Never show this card", lambda icon, item: UI_ACTIONS.put(("card_block", index))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Turn left", lambda icon, item: UI_ACTIONS.put(("card_turn", index, 90))),
            pystray.MenuItem("Turn right", lambda icon, item: UI_ACTIONS.put(("card_turn", index, 270))),
            pystray.MenuItem("Turn upside down", lambda icon, item: UI_ACTIONS.put(("card_turn", index, 180))),
        ),
        visible=lambda item: current_card_label(state, index) != "")


def open_release_page(version=None):
    """Open this version's release notes on GitHub (the About item)."""
    import webbrowser
    from updater import REPO
    webbrowser.open(f"https://github.com/{REPO}/releases/tag/v{version or __version__}")


def build_tray_icon(state):
    """state is main()'s shared dict. The checked= callables read it fresh
    every time the menu opens; clicks only enqueue onto UI_ACTIONS."""
    menu = pystray.Menu(
        pystray.MenuItem(rgb_status_text(state), lambda icon, item: None, enabled=False),
        pystray.MenuItem(
            "RGB sync",
            lambda icon, item: UI_ACTIONS.put(("toggle_rgb",)),
            checked=lambda item: bool(state["cfg"].get("rgb_override_enabled", False)),
        ),
        pystray.MenuItem(
            "Pause rotation",
            lambda icon, item: UI_ACTIONS.put(("toggle_pause",)),
            checked=lambda item: state["paused"] or state.get("held", lambda: False)(),
        ),
        pystray.MenuItem("Show a card...", lambda icon, item: UI_ACTIONS.put(("picker",))),
        pystray.MenuItem("Appearance...", lambda icon, item: UI_ACTIONS.put(("appearance",))),
        pystray.MenuItem(
            "Follow Scryfall",
            lambda icon, item: UI_ACTIONS.put(("toggle_scryfall",)),
            checked=lambda item: bool(state["cfg"].get("scryfall_follow", False)),
        ),
        pystray.MenuItem("Skip to next card", lambda icon, item: UI_ACTIONS.put(("skip",))),
        pystray.MenuItem("Current cards", pystray.Menu(*[_current_card_item(state, i) for i in range(4)])),
        pystray.MenuItem(
            "Set up OpenRGB (fans, RAM, motherboard)...",
            lambda icon, item: UI_ACTIONS.put(("setup_openrgb",)),
            visible=lambda item: not state.get("openrgb_ready", True),
        ),
        pystray.MenuItem("Tools", pystray.Menu(
            pystray.MenuItem(lambda item: state["library"].status_text() if state.get("library") else "",
                             lambda icon, item: None, enabled=False,
                             visible=lambda item: bool(state.get("library") and state["library"].running)),
            pystray.MenuItem("Refresh card library", lambda icon, item: UI_ACTIONS.put(("library_refresh",)),
                             visible=lambda item: not (state.get("library") and state["library"].running)),
            pystray.MenuItem("Stop library refresh", lambda icon, item: UI_ACTIONS.put(("library_stop",)),
                             visible=lambda item: bool(state.get("library") and state["library"].running)),
            pystray.MenuItem(lambda item: f"Unblock all cards ({len(state.get('blocked') or [])})",
                             lambda icon, item: UI_ACTIONS.put(("unblock_all",)),
                             visible=lambda item: bool(state.get("blocked"))),
            pystray.MenuItem(lambda item: f"Filter cards ({state['cfg'].get('card_filter')})..."
                             if state["cfg"].get("card_filter") else "Filter cards...",
                             lambda icon, item: UI_ACTIONS.put(("card_filter",))),
            pystray.MenuItem(lambda item: f"Share card turns ({state.get('pending_turns', 0)})...",
                             lambda icon, item: UI_ACTIONS.put(("share_turns",)),
                             visible=lambda item: bool(state.get("pending_turns"))),
            pystray.MenuItem("Fix lighting conflicts...", lambda icon, item: UI_ACTIONS.put(("fix_conflicts",))),
            pystray.MenuItem("Open wallpaper folder", lambda icon, item: UI_ACTIONS.put(("open_wallpapers",))),
            pystray.MenuItem("Open config file", lambda icon, item: UI_ACTIONS.put(("open_config",))),
            pystray.MenuItem("Open log file", lambda icon, item: UI_ACTIONS.put(("open_log",))),
        )),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(
            lambda item: f"Install update ({state['update']['label']})" if state.get("update") else "Install update",
            lambda icon, item: UI_ACTIONS.put(("update_install",)),
            visible=lambda item: bool(state.get("update")) and not state["update"].get("blocked"),
        ),
        pystray.MenuItem("What's new...", lambda icon, item: UI_ACTIONS.put(("update_review",)),
                         visible=lambda item: bool(state.get("update"))),
        pystray.MenuItem("Check for updates", lambda icon, item: UI_ACTIONS.put(("update_check",))),
        pystray.MenuItem("Restart", lambda icon, item: UI_ACTIONS.put(("restart", "tray"))),
        pystray.MenuItem("Quit", lambda icon, item: (UI_ACTIONS.put(("quit",)), icon.stop())),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem(f"About: v{__version__}", lambda icon, item: open_release_page()),
    )
    image = planeswalker_icon_image(64, light_background=taskbar_is_light())
    return tray_icon_class()("mtg_wallpapers", image, f"{WINDOW_TITLE} v{__version__}", menu)


def open_file(path):
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 - the user's own file, in their default app
    else:
        log.info("File is at %s", path)


def open_config_file():
    if not CONFIG_PATH.exists():
        example = HERE / "host_config.example.json"
        if example.exists():
            CONFIG_PATH.write_text(example.read_text(encoding="utf-8-sig"), encoding="utf-8")
    open_file(CONFIG_PATH)


# ---------------------------------------------------------------------------
# RGB on its own thread
# ---------------------------------------------------------------------------

class RgbWorker:
    """Runs every RgbSync call on one background thread, in order. Claiming
    devices means network round-trips (OpenRGB's SDK server, Synapse's REST
    service, each with multi-second timeouts); doing that on the Tkinter
    thread would freeze the slideshow whenever a backend is slow or hung.
    Queued pushes are coalesced - only the newest color matters."""

    def __init__(self, rgb, on_status=None):
        self.rgb = rgb
        self.on_status = on_status  # on_status(status, enabled), on this worker thread, after every enable/disable
        self._queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True, name="rgb_worker")
        self._thread.start()

    def set_enabled(self, enabled):
        self._queue.put(("enable", bool(enabled)))

    def push(self, color):
        self._queue.put(("push", color))

    def set_paused(self, paused):
        self._queue.put(("pause", bool(paused)))


    _STOP = object()

    def _run(self):
        pending = None
        while True:
            item, pending = (pending if pending is not None else self._queue.get()), None
            if item is self._STOP:
                return
            kind, value = item
            if kind == "push":
                # Coalesce consecutive pushes down to the newest one. The
                # first non-push item is held in `pending` and handled
                # next, so nothing is ever reordered past an enable/disable.
                while True:
                    try:
                        nxt = self._queue.get_nowait()
                    except queue.Empty:
                        break
                    if nxt is not self._STOP and nxt[0] == "push":
                        value = nxt[1]
                    else:
                        pending = nxt
                        break
            try:
                if kind == "enable":
                    self.rgb.set_enabled(value)
                    if self.on_status:
                        self.on_status(self.rgb.status(), value)
                elif kind == "pause":
                    self.rgb.set_paused(value)
                    if self.on_status:
                        self.on_status(self.rgb.status(), self.rgb.enabled)
                else:
                    self.rgb.push(value)
            except Exception:
                log.exception("RGB %s failed", kind)

    def close(self, timeout=8, keep_lights=False):
        """Finish whatever's queued, then release the devices synchronously
        - or, for a restart, leave them showing the current card for the
        next instance to take over."""
        self._queue.put(self._STOP)
        self._thread.join(timeout)
        if keep_lights:
            self.rgb.detach()
        else:
            getattr(self.rgb, "close", lambda: self.rgb.set_enabled(False))()


# ---------------------------------------------------------------------------
# Scryfall fetching (streaming mode + on-demand cards)
# ---------------------------------------------------------------------------

class StreamWorker:
    """One background thread for everything that talks to Scryfall's API:
    in streaming mode it keeps the cache topped up (a few new cards per
    rotation, oldest evicted past stream_cache_mb), and in either mode it
    fetches specific cards on demand - a Scryfall printing or a name that
    isn't in the library. Results go back to the Tkinter thread through
    `post` (UI_ACTIONS.put in the host)."""

    def __init__(self, get_cfg, monitors, on_screen, post, fetcher_factory=None):
        self.get_cfg = get_cfg
        self.update_monitors(monitors)
        self.on_screen = on_screen          # callable -> paths currently shown (never evicted)
        self.post = post
        self.jobs = queue.Queue()
        self._factory = fetcher_factory
        self._fetcher, self._fetcher_key = None, None
        self._failing_since = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="stream_worker")

    def update_monitors(self, monitors):
        """Called again when monitors come or go. Plain attribute swaps, so
        the worker thread sees either the old values or the new ones."""
        self.monitor_count = len(monitors)  # cards fetched per batch

    def start(self):
        self._thread.start()

    def stop(self):
        self.jobs.put(("stop", {}))

    def fetch(self, **job):
        """job: kind="printing" (set, number) or "named" (name, set), plus
        target, when, hold, face, and tag (e.g. "scryfall")."""
        self.jobs.put(("fetch", job))

    def fetcher(self):
        cfg = self.get_cfg()
        query = cfg.get("card_filter") or cfg.get("stream_query", "")
        key = (str(stream_cache_dir(cfg)), cfg.get("stream_cache_mb", 300), query)
        if key != self._fetcher_key:
            import stream

            make = self._factory or stream.StreamFetcher
            self._fetcher = make(stream_cache_dir(cfg),
                                 max_mb=cfg.get("stream_cache_mb", 300), query=query)
            self._fetcher_key = key
        return self._fetcher

    def _streaming(self):
        return library_mode(self.get_cfg()) == "stream"

    def _run(self):
        next_top_up = 0.0
        while True:
            wait = max(0.2, next_top_up - time.monotonic()) if self._streaming() else 5.0
            try:
                kind, job = self.jobs.get(timeout=wait)
            except queue.Empty:
                kind, job = None, None
            if kind == "stop":
                return
            if kind == "fetch":
                self._on_demand(job)
            if self._streaming() and time.monotonic() >= next_top_up:
                next_top_up = time.monotonic() + self._top_up()

    def _top_up(self):
        """Fetches one batch; returns seconds until the next one."""
        cfg = self.get_cfg()
        f = self.fetcher()
        minimum = max(24, self.monitor_count * 12)
        was_empty = f.count() < self.monitor_count
        try:
            for _ in range(self.monitor_count):
                f.fetch_random()
            removed = f.evict(protect=self.on_screen())
        except Exception as exc:
            if self._failing_since is None:
                log.warning("Streaming: couldn't fetch from Scryfall (%s) - cycling the %d cached cards, "
                            "retrying every minute", exc, f.count())
                self._failing_since = time.monotonic()
            return 60.0
        if self._failing_since is not None:
            log.info("Streaming: Scryfall reachable again")
            self._failing_since = None
        if removed:
            log.debug("Streaming: evicted %d old card(s)", removed)
        if was_empty and f.count() >= self.monitor_count:
            self.post(("skip",))  # first cards of an empty cache: fill the screens now
        if f.count() < minimum:
            return 0.2  # still building the initial cache
        return max(10.0, float(cfg.get("interval_seconds", 60)))

    def _on_demand(self, job):
        f = self.fetcher()
        try:
            if job["kind"] == "printing":
                paths = f.fetch_printing(job["set"], job["number"])
            else:
                paths = f.fetch_named(job["name"], job.get("set"))
        except Exception as exc:
            log.warning("Couldn't fetch %s from Scryfall: %s", job.get("name") or job.get("set"), exc)
            self.post(("fetch_failed", job, str(exc)))
            return
        if not paths:
            self.post(("fetch_failed", job, "Scryfall has no matching card"))
            return
        self.post(("show_fetched", job, paths))


# ---------------------------------------------------------------------------
# Updates: signed releases install on their own, the rest wait to be asked
# ---------------------------------------------------------------------------

class UpdateWorker:
    """Checks GitHub every UPDATE_CHECK_HOURS (if update_checks is on) and
    posts ("update_found", info|None). install() applies an update the user
    chose to install: it pauses the code watcher, applies (git pull or the
    release zip), installs new packages if the requirements changed, checks
    the new code imports, and only then asks for a restart - so a new
    dependency can never break the restart. Any failure is reported and the
    running version keeps going."""

    def __init__(self, get_cfg, post, state, updater=None):
        self.get_cfg = get_cfg
        self.post = post
        self.state = state
        self._updater = updater
        self.jobs = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True, name="updates")

    def updater(self):
        if self._updater is None:
            import updater

            self._updater = updater.updater_for(HERE)
        return self._updater

    def start(self):
        self._thread.start()

    def stop(self):
        self.jobs.put(("stop", None))

    def check(self, manual=False):
        self.jobs.put(("check", manual))

    def install(self, info):
        self.jobs.put(("install", info))

    def _run(self):
        next_check = time.monotonic() + 120  # not during startup
        while True:
            timeout = max(1.0, next_check - time.monotonic())
            try:
                kind, arg = self.jobs.get(timeout=timeout)
            except queue.Empty:
                kind, arg = "check", False
            if kind == "stop":
                return
            if kind == "check":
                if arg or self.get_cfg().get("update_checks", True):
                    self._check(manual=arg)
                next_check = time.monotonic() + UPDATE_CHECK_HOURS * 3600
            elif kind == "install":
                self._install(arg)

    def _check(self, manual):
        try:
            info = self.updater().check()
        except Exception as exc:
            log.info("Update check failed: %s", exc)
            if manual:
                self.post(("notify", f"Couldn't check for updates: {exc}"))
            return
        if info:
            log.info("Update available: %s (%s)", info["label"], info["detail"])
            if info.get("signed"):
                log.info("Update %s is signed by a trusted key", info["label"])
            elif info.get("kind") == "release":
                log.info("Update %s isn't signed (%s) - it waits for Install update", info["label"],
                         info.get("unsigned_reason") or "no signature")
        elif manual:
            self.post(("notify", "You're up to date."))
        self.post(("update_found", info))

    def _install(self, info):
        import updater

        self.state["updating"] = True
        try:
            changed = self.updater().apply(info)
            log.info("Update applied: %d file(s) changed", len(changed))
            if updater.needs_packages(changed):
                log.info("Requirements changed - installing packages")
                updater.install_packages(HERE)
            ok, detail = validate_code()
            if not ok:
                raise RuntimeError(f"the new version doesn't load: {detail}")
        except Exception as exc:
            log.exception("Update failed")
            self.post(("notify", f"Update failed: {exc}. Still running the previous version."))
            self.state["updating"] = False
            return
        self.post(("update_found", None))
        self.post(("restart", f"update {info['label']} installed"))


# ---------------------------------------------------------------------------
# Win32: DPI, monitors, desktop pinning
# ---------------------------------------------------------------------------

def enable_dpi_awareness():
    """Must run before any window or monitor query. Without it, on a
    scaled display (125%/150%) Windows hands back scaled-down monitor
    coordinates and bitmap-stretches our windows, so wallpapers render
    blurry and mixed-DPI multi-monitor setups get windows in the wrong
    place. Per-monitor (v1) is what tkinter apps conventionally use."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()  # pre-8.1 fallback: system-DPI aware
    except Exception:
        pass


_USER32 = None


def _user32():
    """user32 with argtypes/restype declared. ctypes' defaults pass and
    return plain C ints, which truncates or overflows window handles on
    64-bit Python."""
    global _USER32
    if _USER32 is not None:
        return _USER32
    from ctypes import wintypes as w

    u = ctypes.WinDLL("user32", use_last_error=True)
    u.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
    u.FindWindowW.restype = w.HWND
    u.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
    u.FindWindowExW.restype = w.HWND
    u.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT,
                                      ctypes.POINTER(ctypes.c_size_t)]
    u.SendMessageTimeoutW.restype = w.LPARAM
    u.WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    u.EnumWindows.argtypes = [u.WNDENUMPROC, w.LPARAM]
    u.EnumWindows.restype = w.BOOL
    u.SetParent.argtypes = [w.HWND, w.HWND]
    u.SetParent.restype = w.HWND
    u.GetParent.argtypes = [w.HWND]
    u.GetParent.restype = w.HWND
    u.GetAncestor.argtypes = [w.HWND, w.UINT]
    u.GetAncestor.restype = w.HWND
    u.GetWindow.argtypes = [w.HWND, w.UINT]
    u.GetWindow.restype = w.HWND
    u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    u.GetClassNameW.restype = ctypes.c_int
    u.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
    u.GetWindowRect.restype = w.BOOL
    u.GetForegroundWindow.argtypes = []
    u.GetForegroundWindow.restype = w.HWND
    u.GetWindowTextLengthW.argtypes = [w.HWND]
    u.GetWindowTextLengthW.restype = ctypes.c_int
    u.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    u.GetWindowTextW.restype = ctypes.c_int
    u.IsWindowVisible.argtypes = [w.HWND]
    u.IsWindowVisible.restype = w.BOOL
    u.IsWindow.argtypes = [w.HWND]
    u.IsWindow.restype = w.BOOL
    # 64-bit Python needs the *Ptr variants; 32-bit user32 only exports the plain ones.
    u.GetLong = getattr(u, "GetWindowLongPtrW", None) or u.GetWindowLongW
    u.SetLong = getattr(u, "SetWindowLongPtrW", None) or u.SetWindowLongW
    u.GetLong.argtypes = [w.HWND, ctypes.c_int]
    u.GetLong.restype = ctypes.c_ssize_t
    u.SetLong.argtypes = [w.HWND, ctypes.c_int, ctypes.c_ssize_t]
    u.SetLong.restype = ctypes.c_ssize_t
    u.SetLayeredWindowAttributes.argtypes = [w.HWND, w.COLORREF, w.BYTE, w.DWORD]
    u.SetLayeredWindowAttributes.restype = w.BOOL
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.UINT]
    u.SetWindowPos.restype = w.BOOL
    u.ScreenToClient.argtypes = [w.HWND, ctypes.POINTER(w.POINT)]
    u.ScreenToClient.restype = w.BOOL
    u.GetSystemMetrics.argtypes = [ctypes.c_int]
    u.GetSystemMetrics.restype = ctypes.c_int
    u.MONITORENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, ctypes.POINTER(w.RECT), w.LPARAM)
    u.EnumDisplayMonitors.argtypes = [w.HDC, ctypes.POINTER(w.RECT), u.MONITORENUMPROC, w.LPARAM]
    u.EnumDisplayMonitors.restype = w.BOOL
    u.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.c_void_p]
    u.GetMonitorInfoW.restype = w.BOOL
    _USER32 = u
    return u


def list_monitors(fallback=True):
    """Every monitor's rectangle in virtual-screen pixels, from Win32 - not
    Tkinter, whose winfo_screenwidth/height only describe the primary
    monitor on Windows. Returns [{left, top, width, height, primary}].
    fallback=False returns [] when Windows reports no monitors (mid-way
    through a display change) instead of guessing one."""
    if sys.platform != "win32":
        return [{"left": 0, "top": 0, "width": 1920, "height": 1080, "primary": True}]

    from ctypes import wintypes as w

    user32 = _user32()

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]

    monitors = []

    def callback(hmonitor, hdc, rect, data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            r, wa = info.rcMonitor, info.rcWork
            monitors.append({"left": r.left, "top": r.top, "width": r.right - r.left,
                             "height": r.bottom - r.top, "primary": bool(info.dwFlags & 1),
                             "work": {"left": wa.left, "top": wa.top, "right": wa.right, "bottom": wa.bottom}})
        return True

    user32.EnumDisplayMonitors(None, None, user32.MONITORENUMPROC(callback), 0)
    if not monitors and not fallback:
        return []
    if not monitors:
        monitors = [{"left": 0, "top": 0, "width": user32.GetSystemMetrics(0),
                     "height": user32.GetSystemMetrics(1), "primary": True}]
    if not any(m["primary"] for m in monitors):
        monitors[0]["primary"] = True
    # Primary first, then left-to-right, so window 0 is always the one
    # driving RGB and the log reads in physical order.
    monitors.sort(key=lambda m: (not m["primary"], m["left"], m["top"]))
    return monitors


def find_desktop_host(attempts=10, delay_seconds=0.3):
    """The window to parent wallpaper windows into: a WorkerW that sits
    behind the desktop icons. Returns (hwnd, layout) or (None, None).

    0x052C asks Progman to split the desktop into an icon layer and a
    wallpaper layer (WorkerW). Where that WorkerW ends up depends on the
    Windows build:
      - classic (Windows 10, Windows 11 before 24H2): a top-level WorkerW
        directly behind the top-level window that holds SHELLDLL_DefView
        (the icons);
      - Windows 11 24H2+: a CHILD of Progman, alongside SHELLDLL_DefView.
        Searching top-level windows only - what this used to do - can
        never find it on these builds.
    Both are tried on every attempt; explorer can be slow to create it
    right after logon, hence the retries."""
    user32 = _user32()
    progman = user32.FindWindowW("Progman", None)
    if not progman:
        return None, None
    result = ctypes.c_size_t()
    # Both parameter forms are in the wild; different builds respond to
    # one or the other, and the extra message is harmless.
    user32.SendMessageTimeoutW(progman, 0x052C, 0xD, 0x1, 0, 1000, ctypes.byref(result))
    user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0, 1000, ctypes.byref(result))

    for _ in range(attempts):
        found = []

        def callback(hwnd, lparam):
            if user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None):
                worker = user32.FindWindowExW(None, hwnd, "WorkerW", None)
                if worker:
                    found.append(worker)
                    return False
            return True

        user32.EnumWindows(user32.WNDENUMPROC(callback), 0)
        if found:
            return found[0], "classic"

        # While Explorer rebuilds its desktop there can be more than one;
        # the visible one is the one it shows.
        workers, w = [], user32.FindWindowExW(progman, None, "WorkerW", None)
        while w and len(workers) < 8:
            workers.append(w)
            w = user32.FindWindowExW(progman, w, "WorkerW", None)
        if workers:
            visible = [w for w in workers if user32.IsWindowVisible(w)]
            return (visible or workers)[0], "24h2"
        time.sleep(delay_seconds)
    return None, None


GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_POPUP, WS_EX_LAYERED = 0x40000000, 0x80000000, 0x00080000
HWND_TOP, HWND_BOTTOM = 0, 1
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW, SWP_FRAMECHANGED = 0x1, 0x2, 0x10, 0x40, 0x20
GA_PARENT = 1
PIN_STRATEGIES = ("auto", "workerw", "progman", "none")


def _class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    _user32().GetClassNameW(hwnd, buf, 256)
    return buf.value


def describe_desktop():
    """One log line per child of Progman, top of the z-order first, with
    each one's own children - the facts needed to tell why pinning did or
    didn't work on a given Windows build, without a debugger."""
    from ctypes import wintypes as w

    user32 = _user32()
    progman = user32.FindWindowW("Progman", None)
    if not progman:
        return ["no Progman window"]

    def info(hwnd):
        r = w.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        return (f"{_class_name(hwnd)} hwnd={hwnd:#x} visible={bool(user32.IsWindowVisible(hwnd))} "
                f"rect=({r.left},{r.top},{r.right},{r.bottom}) style={user32.GetLong(hwnd, GWL_STYLE) & 0xFFFFFFFF:#010x} "
                f"exstyle={user32.GetLong(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF:#010x}")

    GW_HWNDNEXT, GW_CHILD = 2, 5
    lines = ["Progman " + info(progman)]
    child = user32.GetWindow(progman, GW_CHILD)
    while child:
        lines.append("  child: " + info(child))
        grandchild = user32.GetWindow(child, GW_CHILD)
        while grandchild:
            lines.append("    child: " + info(grandchild))
            grandchild = user32.GetWindow(grandchild, GW_HWNDNEXT)
        child = user32.GetWindow(child, GW_HWNDNEXT)
    return lines


def pin_window(hwnd, parent, monitor, insert_after=HWND_TOP, layered=False):
    """Makes hwnd a real child of parent (WS_CHILD instead of Tk's WS_POPUP -
    SetParent's documented requirement, and what makes the parent check
    below meaningful), positions it over its monitor in parent-client
    coordinates, and optionally makes it layered. Layered matters on
    Windows 11 24H2+: Progman there composites its children without a
    redirection bitmap, and the confirmed-working 24H2 recipes all make
    the wallpaper window layered. Returns whether the parent took."""
    from ctypes import wintypes as w

    user32 = _user32()
    style = user32.GetLong(hwnd, GWL_STYLE)
    user32.SetLong(hwnd, GWL_STYLE, (style & ~WS_POPUP) | WS_CHILD)
    user32.SetParent(hwnd, parent)
    if layered:
        user32.SetLong(hwnd, GWL_EXSTYLE, user32.GetLong(hwnd, GWL_EXSTYLE) | WS_EX_LAYERED)
        user32.SetLayeredWindowAttributes(hwnd, 0, 255, 0x2)  # LWA_ALPHA, fully opaque
    pt = w.POINT(monitor["left"], monitor["top"])
    user32.ScreenToClient(parent, ctypes.byref(pt))
    user32.SetWindowPos(hwnd, w.HWND(insert_after), pt.x, pt.y, monitor["width"], monitor["height"],
                        SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_FRAMECHANGED)
    # GetAncestor(GA_PARENT), not GetParent: for a popup-style window
    # GetParent returns the *owner*, which made the previous check report
    # failure even when the reparent had worked.
    return user32.GetAncestor(hwnd, GA_PARENT) == parent


def send_to_bottom(hwnd, monitor):
    """Last resort: a plain top-level window behind every other window.
    Covers the desktop icons, but never the taskbar or apps."""
    from ctypes import wintypes as w

    user32 = _user32()
    style = user32.GetLong(hwnd, GWL_STYLE)
    user32.SetLong(hwnd, GWL_STYLE, (style & ~WS_CHILD) | WS_POPUP)
    user32.SetParent(hwnd, None)
    user32.SetWindowPos(hwnd, w.HWND(HWND_BOTTOM), monitor["left"], monitor["top"], monitor["width"],
                        monitor["height"], SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_FRAMECHANGED)


def is_pinned(win):
    """Still a child of the desktop window it was pinned into, and that
    window still exists (Explorer restarting replaces it)."""
    user32 = _user32()
    parent = win.pinned_parent
    return bool(user32.IsWindow(parent)) and user32.GetAncestor(win.hwnd(), GA_PARENT) == parent


def desktop_host_available():
    """Quick check, no waiting: Explorer's wallpaper layer, or None."""
    return find_desktop_host(attempts=1, delay_seconds=0)[0]


class HostSettle:
    """Explorer creates its wallpaper layer before it has finished setting
    it up; windows pinned into it then were drawn over (blank monitors
    after restarting Explorer). Ready only once the same layer is seen on
    `needed` checks in a row."""

    def __init__(self, needed=2):
        self.needed, self.last, self.count = needed, None, 0

    def ready(self, host):
        if not host:
            self.last, self.count = None, 0
            return False
        self.count = self.count + 1 if host == self.last else 1
        self.last = host
        return self.count >= self.needed


def pin_all(windows, strategy="auto", attempts=10):
    """strategy (host_config.json "pin_strategy"):
      auto    - workerw on the classic layout and on 24H2+
      workerw - child of the WorkerW wallpaper layer
      progman - 24H2+ only: child of Progman itself, z-ordered directly
                beneath the icon layer (SHELLDLL_DefView)
      none    - don't pin; plain windows behind everything else
    Re-runs live when the setting changes, so alternatives can be tried
    without restarting, and again whenever monitors change or Explorer
    restarts. Sets each window's pinned_parent (None when it fell back).
    Returns False when no desktop host was found (Explorer not up yet) -
    worth retrying later - and True otherwise."""
    for win in windows:
        win.pinned_parent = None
    if sys.platform != "win32":
        log.info("Not on Windows - skipping desktop pinning.")
        return True
    if strategy not in PIN_STRATEGIES:
        log.warning("Unknown pin_strategy %r - using auto", strategy)
        strategy = "auto"
    user32 = _user32()
    build = sys.getwindowsversion().build
    host, layout = (None, None) if strategy == "none" else find_desktop_host(attempts=attempts)
    log.info("Pinning: strategy=%s, layout=%s, Windows build %d", strategy, layout, build)
    for line in describe_desktop():
        log.info("  desktop: %s", line)

    parent, insert_after, layered = None, HWND_TOP, False
    if host:
        layered = layout == "24h2"
        if strategy == "progman" and layout == "24h2":
            parent = user32.FindWindowW("Progman", None)
            defview = user32.FindWindowExW(parent, None, "SHELLDLL_DefView", None)
            insert_after = defview or HWND_BOTTOM
        else:
            parent = host
            if layout == "24h2":
                # Keep the wallpaper layer beneath the icons among Progman's children.
                user32.SetWindowPos(host, ctypes.c_void_p(HWND_BOTTOM), 0, 0, 0, 0,
                                    SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)

    for win in windows:
        hwnd = win.hwnd()
        win.reveal()
        if parent and pin_window(hwnd, parent, win.monitor, insert_after, layered):
            win.pinned_parent = parent
            log.info("Window %d pinned into %s (layered=%s)", win.index, _class_name(parent), layered)
        else:
            if parent:
                log.warning("Window %d: reparent into %s didn't take - falling back to behind-everything",
                            win.index, _class_name(parent))
            send_to_bottom(hwnd, win.monitor)
    for line in describe_desktop():
        log.info("  desktop after: %s", line)
    return bool(host) or strategy == "none"


def acquire_single_instance(wait_seconds=0):
    """Named mutex: a second launch exits instead of opening a second set
    of windows and fighting the first for the RGB devices. The handle is
    kept for the life of the process. wait_seconds > 0 is for a self-
    restart: the new copy waits for the old one to finish shutting down."""
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    deadline = time.monotonic() + wait_seconds
    while True:
        handle = kernel32.CreateMutexW(None, False, "Local\\MTGWallpaperHost")
        if ctypes.get_last_error() != 183:  # not ERROR_ALREADY_EXISTS: it's ours
            acquire_single_instance.handle = handle
            return True
        kernel32.CloseHandle(handle)  # that handle was to the other instance's mutex
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def setup_file_logging():
    """pythonw (what the logon task and shortcut use) has no console, so
    without this every log line would vanish."""
    from logging.handlers import RotatingFileHandler

    try:
        handler = RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    except OSError as exc:
        log.warning("Could not open %s for logging: %s", LOG_PATH, exc)
        return
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)


# ---------------------------------------------------------------------------
# One window per monitor
# ---------------------------------------------------------------------------

class MonitorWindow:
    """A borderless window covering one monitor. Display only - what to
    show and when is Rotator's job. Only the primary monitor feeds RGB."""

    def __init__(self, tk_root, index, monitor, cfg, rgb_worker, hidden=False):
        """hidden: start fully transparent until pin_all reveals it - for
        windows created while the desktop is in use (a monitor plugged
        in), which would otherwise flash on top of everything until pinned."""
        import tkinter as tk

        self.index = index
        self.monitor = monitor
        self.cfg = cfg
        self.rgb = rgb_worker
        self.is_primary = monitor["primary"]
        self.screen_size = (monitor["width"], monitor["height"])
        self.current_img = None   # the image the current/last fade is heading to
        self.shown_img = None     # whatever frame is actually on screen right now
        self.photo = None
        self.current_path = None
        self.current_companions = []
        self.color_box = None
        self._fade_gen = 0
        self.pinned_parent = None  # desktop window it's a child of, set by pin_all

        self.win = tk.Toplevel(tk_root)
        self.win.title(f"{WINDOW_TITLE} {index}")
        self.win.overrideredirect(True)
        self.win.geometry(f"{monitor['width']}x{monitor['height']}+{monitor['left']}+{monitor['top']}")
        self.win.configure(bg="black")
        self.label = tk.Label(self.win, bd=0, highlightthickness=0, bg="black")
        self.label.pack(fill="both", expand=True)
        self._hidden = hidden
        if hidden:
            self.win.attributes("-alpha", 0.0)

    def reveal(self):
        """Undo hidden=True. Called by pin_all right before pinning, in the
        same callback, so nothing gets painted in between - and before
        pin_window, because Tk resetting alpha clears the layered style
        that pin_window may add back."""
        if self._hidden:
            self._hidden = False
            self.win.attributes("-alpha", 1.0)

    def alive(self):
        try:
            if not self.win.winfo_exists():
                return False
            # Windows can destroy the native window under Tk (its parent,
            # Explorer's desktop window, went away) before Tk catches up.
            return sys.platform != "win32" or bool(_user32().IsWindow(int(self.win.wm_frame(), 16)))
        except Exception:  # TclError: the Tk window is gone
            return False

    def retarget(self, index, monitor):
        """Same screen, new position in the list (and maybe it just became,
        or stopped being, the primary)."""
        self.index = index
        self.monitor = monitor
        self.is_primary = monitor["primary"]

    def destroy(self):
        self._fade_gen += 1  # stops any fade in progress
        try:
            self.win.destroy()
        except Exception:
            pass

    def hwnd(self):
        """The outer (wrapper) window handle - the one to reparent. More
        exact than a FindWindow title search."""
        self.win.update_idletasks()
        return int(self.win.wm_frame(), 16)

    @property
    def slots(self):
        """Cards this monitor shows at once (more than one on ultrawides)."""
        return cards_for(self.monitor, self.cfg)

    def _show(self, img):
        """Pastes into one reused PhotoImage rather than allocating a new
        full-screen Tk image every frame - the expensive part of a fade,
        and it matters more now that synced monitors fade simultaneously."""
        from PIL import ImageTk

        if self.photo is not None and (self.photo.width(), self.photo.height()) == img.size:
            self.photo.paste(img)
        else:
            self.photo = ImageTk.PhotoImage(img)
            self.label.configure(image=self.photo)
        self.shown_img = img

    def _crossfade_to(self, next_img):
        """Time-based fade: each frame works out how far along it should be
        from the clock, so the fade always takes transition_seconds - a
        machine that can't keep up with transition_fps shows fewer, larger
        steps instead of stretching the fade out (two monitors fading at
        once ran at ~20 fps on the first test machine, which turned a 1.5s
        fade into 2.2s when every frame was rendered).

        Each fade gets a generation number; starting a new one (a skip
        mid-fade) retires the old chain and blends from whatever frame is
        currently on screen, so two fades never fight over the label."""
        from PIL import Image

        self._fade_gen += 1
        gen = self._fade_gen
        start = self.shown_img
        self.current_img = next_img
        duration = float(self.cfg.get("transition_seconds", 1.5))
        if start is None or duration <= 0:
            self._show(next_img)
            return
        frame_ms = 1000.0 / max(1, int(self.cfg.get("transition_fps", 30)))
        began = time.monotonic()
        frames = [0]

        def step():
            if gen != self._fade_gen or not self.alive():
                return
            frame_start = time.monotonic()
            progress = (frame_start - began) / duration
            if progress >= 1:
                self._show(next_img)
                took = time.monotonic() - began
                log.info("Monitor %d fade: %d frames in %.2fs (%.0f fps)", self.index, frames[0] + 1, took,
                         (frames[0] + 1) / took if took else 0)
                return
            self._show(Image.blend(start, next_img, progress))
            frames[0] += 1
            spent_ms = (time.monotonic() - frame_start) * 1000
            self.win.after(max(1, int(frame_ms - spent_ms)), step)

        step()

    def show(self, path, companions=()):
        """Shows a card - plus companion cards beside it on an ultrawide."""
        try:
            img, self.color_box = render_screen(path, self.monitor, self.cfg, companions)
        except Exception:
            log.exception("Could not load %s", path)
            return
        self.current_path = path
        self.current_companions = list(companions)
        self._crossfade_to(img)
        log.info("Monitor %d: %s%s", self.index, path.name,
                 "".join(f" + {Path(c).name}" for c in companions))
        self.push_current_color()

    def refresh(self):
        """Redraw the current cards (the taskbar moved). Appearance changes
        go through Rotator.redraw, since they can change the card count."""
        if self.current_path is not None and Path(self.current_path).exists():
            companions = [c for c in self.current_companions if Path(c).exists()]
            self.show(Path(self.current_path), companions[:max(0, self.slots - 1)])

    def push_current_color(self):
        if self.is_primary and self.current_img is not None:
            source = self.current_img.crop(self.color_box) if self.color_box else self.current_img
            colors = dominant_colors(source)
            if colors:
                self.rgb.push(saturate(colors[0], self.cfg.get("led_saturationboost", 1.4)))


class CardPicker:
    """Tray > "Show a card...": type to search, pick a printing (with a
    preview), choose the monitor(s), now or next, and whether to hold."""

    def __init__(self, root, library, monitor_count, on_submit, on_fetch=None):
        import tkinter as tk
        from tkinter import ttk

        self.library = library
        self.on_submit = on_submit
        self.on_fetch = on_fetch
        self.results = []
        self._pending = None
        self._preview = None

        top = self.top = tk.Toplevel(root)
        top.title("Show a card - Wallwalker")
        top.attributes("-topmost", True)
        top.columnconfigure(0, weight=1)
        top.rowconfigure(1, weight=1)

        self.query = tk.StringVar()
        entry = ttk.Entry(top, textvariable=self.query, width=48)
        entry.grid(row=0, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 4))
        self.query.trace_add("write", lambda *a: self._debounce())

        frame = ttk.Frame(top)
        frame.grid(row=1, column=0, sticky="nsew", padx=(8, 4))
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.listbox = tk.Listbox(frame, height=16, activestyle="dotbox", exportselection=False)
        self.listbox.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(frame, orient="vertical", command=self.listbox.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=bar.set)
        self.listbox.bind("<<ListboxSelect>>", lambda e: self._show_preview())
        self.listbox.bind("<Double-Button-1>", lambda e: self._submit())

        side = ttk.Frame(top)
        side.grid(row=1, column=1, sticky="n", padx=(4, 8))
        self.preview = ttk.Label(side, text="(select a card)", anchor="center", width=40)
        self.preview.grid(row=0, column=0, columnspan=2, pady=(0, 8))
        ttk.Label(side, text="Show on").grid(row=1, column=0, sticky="w")
        self.target = ttk.Combobox(side, state="readonly", width=16,
                                   values=["All monitors"] + [f"Monitor {i + 1}" for i in range(monitor_count)])
        self.target.current(0)
        self.target.grid(row=1, column=1, sticky="w")
        self.when = tk.StringVar(value="now")
        ttk.Radiobutton(side, text="Now", variable=self.when, value="now").grid(row=2, column=0, sticky="w")
        ttk.Radiobutton(side, text="Up next", variable=self.when, value="next").grid(row=2, column=1, sticky="w")
        self.hold = tk.BooleanVar(value=False)
        ttk.Checkbutton(side, text="Hold until resumed", variable=self.hold).grid(row=3, column=0, columnspan=2,
                                                                                  sticky="w", pady=(4, 0))
        buttons = ttk.Frame(side)
        buttons.grid(row=4, column=0, columnspan=2, pady=(10, 0))
        ttk.Button(buttons, text="Show", command=self._submit).grid(row=0, column=0, padx=4)
        ttk.Button(buttons, text="Close", command=top.destroy).grid(row=0, column=1, padx=4)
        self.status = ttk.Label(top, text="", foreground="gray")
        self.status.grid(row=2, column=0, columnspan=2, sticky="w", padx=8, pady=(4, 8))

        top.bind("<Return>", lambda e: self._submit())
        top.bind("<Escape>", lambda e: top.destroy())
        self._refresh()
        top.after(50, lambda: (top.lift(), top.focus_force(), entry.focus_set()))

    def alive(self):
        try:
            return bool(self.top.winfo_exists())
        except Exception:
            return False

    def raise_(self):
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()

    def _debounce(self):
        if self._pending:
            self.top.after_cancel(self._pending)
        self._pending = self.top.after(150, self._refresh)

    def _refresh(self):
        self._pending = None
        self.results = self.library.search(self.query.get(), limit=300)
        self.listbox.delete(0, "end")
        for label, _, _ in self.results:
            self.listbox.insert("end", label)
        if not self.results and self.query.get().strip() and self.on_fetch:
            self.status.configure(text="Not in your library - press Show to fetch it from Scryfall")
        else:
            self.status.configure(text=f"{len(self.results)} shown" + (" (refine to see more)" if len(self.results) == 300 else ""))
        if self.results:
            self.listbox.selection_set(0)
            self._show_preview()

    def _selected(self):
        sel = self.listbox.curselection()
        return self.results[sel[0]][2] if sel else None

    def _show_preview(self):
        from PIL import Image, ImageTk

        path = self._selected()
        if path is None:
            return
        try:
            with Image.open(path) as img:
                img = img.convert("RGB")
                img.thumbnail((360, 203))
            self._preview = ImageTk.PhotoImage(img)
            self.preview.configure(image=self._preview, text="")
        except Exception as exc:
            self.preview.configure(image="", text=f"(no preview: {exc})")

    def _submit(self):
        path = self._selected()
        idx = self.target.current()
        target = "all" if idx <= 0 else idx - 1
        if path is None:
            query = self.query.get().strip()
            if query and self.on_fetch:
                self.status.configure(text=self.on_fetch(query, target, self.when.get(), self.hold.get()))
            return
        result = self.on_submit(path, target, self.when.get(), self.hold.get())
        self.status.configure(text=result or "")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

CORNER_LABELS = {"bottom-right": "Bottom right", "bottom-left": "Bottom left",
                 "top-right": "Top right", "top-left": "Top left"}
BACKGROUND_LABELS = {"blur": "Blurred art", "color": "Solid color", "black": "Black"}
FRAME_LAYOUT_LABELS = {"sides": "Borders beside the art", "card": "Card layout"}
FRAME_LABELS = {"none": "None", "card": "Card's own era", "modern": "Modern (2015)",
                "m2003": "2003", "retro": "Retro (1997)", "classic": "Classic (1993)", "future": "Future Sight"}
COLLECTOR_LABELS = {"auto": "As printed (2014 on)", "always": "Always", "off": "Hidden"}
SET_STYLE_LABELS = {"symbol": "Symbol", "code": "Code (FRA)", "both": "Symbol and code"}
STATS_LABELS = {"auto": "As printed", "box": "Box", "icons": "Sword and shield",
                "plain": "Plain text", "off": "Hidden"}
CARDS_LABELS = {"auto": "Auto (more on ultrawides)", "1": "1", "2": "2", "3": "3"}


class AppearanceWindow:
    """Tray > "Appearance...": what's drawn over each card and where, with
    a live preview of the primary monitor's current card. Apply saves to
    host_config.json and redraws every monitor."""

    PREVIEW_WIDTH = 560

    def __init__(self, root, get_cfg, on_apply, preview):
        import tkinter as tk
        from tkinter import ttk

        self.get_cfg = get_cfg
        self.on_apply = on_apply
        self.preview_source = preview  # () -> (path, monitor) of the primary's current card
        self._pending = None
        self._photo = None

        top = self.top = tk.Toplevel(root)
        top.title("Appearance - Wallwalker")
        top.attributes("-topmost", True)
        top.resizable(False, False)

        self.vars = {}
        controls = ttk.Frame(top)
        controls.grid(row=0, column=0, sticky="n", padx=8, pady=8)
        row = 0
        ttk.Label(controls, text="Show").grid(row=row, column=0, sticky="w")
        for key, label in (("overlay_name", "Card name"), ("overlay_artist", "Artist"),
                           ("overlay_type_line", "Type line"),
                           ("overlay_set_symbol", "Set"), ("overlay_parent_set", "Parent set code (ORI, not PORI)"),
                           ("overlay_year", "Year (card layout)"),
                           ("overlay_mana_cost", "Mana cost")):
            self.vars[key] = tk.BooleanVar()
            ttk.Checkbutton(controls, text=label, variable=self.vars[key],
                            command=self._changed).grid(row=row, column=1, sticky="w")
            row += 1

        def combo(key, label, choices):
            nonlocal row
            ttk.Label(controls, text=label).grid(row=row, column=0, sticky="w", pady=(6, 0))
            box = ttk.Combobox(controls, state="readonly", width=24, values=list(choices.values()))
            box.grid(row=row, column=1, sticky="w", pady=(6, 0))
            box.bind("<<ComboboxSelected>>", lambda e: self._changed())
            self.vars[key] = (box, choices)
            row += 1

        combo("overlay_caption_corner", "Name and artist", CORNER_LABELS)
        combo("overlay_mana_corner", "Mana cost", CORNER_LABELS)
        combo("overlay_set_style", "Set shown as", SET_STYLE_LABELS)
        combo("overlay_collector", "Rarity and set code", COLLECTOR_LABELS)
        combo("overlay_stats", "Power/toughness", STATS_LABELS)
        combo("overlay_frame", "Card frame", FRAME_LABELS)
        combo("overlay_frame_layout", "Frame layout", FRAME_LAYOUT_LABELS)
        combo("overlay_background", "Background", BACKGROUND_LABELS)
        combo("overlay_cards", "Cards per screen", CARDS_LABELS)

        def slider(key, label, lo, hi):
            nonlocal row
            ttk.Label(controls, text=label).grid(row=row, column=0, sticky="w", pady=(6, 0))
            var = tk.IntVar()
            frame = ttk.Frame(controls)
            frame.grid(row=row, column=1, sticky="w", pady=(6, 0))
            ttk.Scale(frame, from_=lo, to=hi, variable=var, length=140,
                      command=lambda v: (var.set(round(float(v) / 5) * 5), self._changed())).grid(row=0, column=0)
            ttk.Label(frame, textvariable=var, width=4, anchor="e").grid(row=0, column=1)
            ttk.Label(frame, text="%").grid(row=0, column=2)
            self.vars[key] = var
            row += 1

        slider("overlay_scale", "Size", 50, 200)
        slider("overlay_margin", "Distance from edge", 0, 300)
        self.vars["overlay_split_colors"] = tk.BooleanVar()
        ttk.Checkbutton(controls, text="Two-color cards: one color per side", variable=self.vars["overlay_split_colors"],
                        command=self._changed).grid(row=row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        row += 1
        self.vars["overlay_avoid_taskbar"] = tk.BooleanVar()
        ttk.Checkbutton(controls, text="Keep clear of the taskbar", variable=self.vars["overlay_avoid_taskbar"],
                        command=self._changed).grid(row=row, column=0, columnspan=2, sticky="w", pady=(6, 0))
        row += 1

        buttons = ttk.Frame(controls)
        buttons.grid(row=row, column=0, columnspan=2, pady=(14, 0))
        ttk.Button(buttons, text="Defaults", command=self._defaults).grid(row=0, column=0, padx=3)
        ttk.Button(buttons, text="Apply", command=self._apply).grid(row=0, column=1, padx=3)
        ttk.Button(buttons, text="Close", command=top.destroy).grid(row=0, column=2, padx=3)

        self.preview = ttk.Label(top, text="(no card on screen yet)", anchor="center", width=60)
        self.preview.grid(row=0, column=1, padx=(0, 8), pady=8)
        self.status = ttk.Label(top, text="Changes show in the preview; Apply puts them on your desktop.",
                                foreground="gray")
        self.status.grid(row=1, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 8))

        self._load(get_cfg())
        top.bind("<Escape>", lambda e: top.destroy())
        top.bind("<Return>", lambda e: self._apply())
        top.after(50, lambda: (top.lift(), top.focus_force()))

    def alive(self):
        try:
            return bool(self.top.winfo_exists())
        except Exception:
            return False

    def raise_(self):
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()

    def _load(self, cfg):
        for key, var in self.vars.items():
            value = cfg.get(key, DEFAULTS[key])
            if isinstance(var, tuple):
                box, choices = var
                box.set(choices.get(value, choices[DEFAULTS[key]]))
            elif key in ("overlay_scale", "overlay_margin"):
                try:
                    var.set(round(float(value) * 100))
                except (TypeError, ValueError):
                    var.set(round(DEFAULTS[key] * 100))
            else:
                var.set(bool(value))
        self._changed()

    def values(self):
        out = {}
        for key, var in self.vars.items():
            if isinstance(var, tuple):
                box, choices = var
                out[key] = next((k for k, label in choices.items() if label == box.get()), DEFAULTS[key])
            elif key in ("overlay_scale", "overlay_margin"):
                out[key] = round(var.get() / 100, 2)
            else:
                out[key] = bool(var.get())
        return out

    def _defaults(self):
        self._load(DEFAULTS)

    def _apply(self):
        self.on_apply(self.values())
        self.status.configure(text="Applied.")

    def _changed(self):
        if self._pending:
            self.top.after_cancel(self._pending)
        self._pending = self.top.after(250, self._render_preview)

    def _render_preview(self):
        from PIL import ImageTk

        self._pending = None
        path, monitor, companions = self.preview_source()
        if path is None or not Path(path).exists():
            return
        try:
            cfg = {**self.get_cfg(), **self.values()}
            companions = [c for c in companions if Path(c).exists()][:max(0, cards_for(monitor, cfg) - 1)]
            img, _ = render_screen(path, monitor, cfg, companions)
        except Exception:
            log.exception("Appearance preview failed")
            return
        img.thumbnail((self.PREVIEW_WIDTH, self.PREVIEW_WIDTH))
        self._photo = ImageTk.PhotoImage(img)
        self.preview.configure(image=self._photo, text="")


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("show", "find", "resume", "skip", "turn", "tray"):
        return cli(sys.argv[1:])
    import tkinter as tk

    setup_file_logging()
    enable_dpi_awareness()

    log.info("Wallwalker v%s (Python %s)", __version__, sys.version.split()[0])
    restarted = "--after-restart" in sys.argv
    if not acquire_single_instance(wait_seconds=60 if restarted else 0):
        if restarted:
            log.error("Restart: the previous copy still hasn't exited after 60s - giving up. End pythonw.exe in "
                      "Task Manager and start Wallwalker again.")
        else:
            log.info("Another Wallwalker is already running - exiting.")
        return
    if restarted:
        log.info("Restarted")
    QUIT_REQUEST_PATH.unlink(missing_ok=True)  # stale request from a previous run

    if not CONFIG_PATH.exists():
        log.info("No %s - using built-in defaults (install.ps1 creates one).", CONFIG_PATH.name)

    cfg = read_config()
    rgb = rgb_sync.RgbSync(openrgb_launcher=launch_openrgb)
    configure_rgb(rgb, cfg)
    rgb_worker = RgbWorker(rgb, on_status=lambda st, enabled: UI_ACTIONS.put(("rgb_status", st, enabled)))
    atexit.register(rgb.set_enabled, False)  # last resort; set_enabled is idempotent
    if cfg.get("rgb_follow_razer", False) and sys.platform == "win32":
        # Off the UI thread: the Broadcast DLL's Init can take a moment.
        threading.Thread(target=rgb.enable_follow, daemon=True, name="razer_follow_init").start()

    monitors = list_monitors()
    log.info("Monitors: %s", monitors)

    state = {"cfg": cfg, "paused": False, "rgb_status": None, "openrgb_ready": openrgb_task_exists()}
    root = tk.Tk()
    root.withdraw()  # owns the event loop; never shown itself
    windows = [MonitorWindow(root, i, m, cfg, rgb_worker) for i, m in enumerate(monitors)]
    rotator = Rotator(windows, get_cfg=lambda: state["cfg"], is_paused=lambda: state["paused"],
                      after=root.after, cancel=root.after_cancel)
    state["held"] = lambda: bool(rotator.held)
    state["windows"] = windows          # the tray's "Current cards" reads it (same list, kept in place)
    state["blocked"] = load_host_state().get("blocked_cards") or {}
    state["pending_turns"] = len(load_host_state().get("pending_turns") or {})
    rotator.library.set_blocked(state["blocked"])
    picker = {"window": None}
    appearance = {"window": None}
    scryfall_held = set()

    def release_scryfall_hold():
        """Lets rotation take back the monitors Scryfall-follow was holding;
        the card on screen still gets a full interval."""
        if scryfall_held:
            rotator.held.difference_update(scryfall_held)
            scryfall_held.clear()
            rotator._reschedule_full_interval()

    def show_card(path, target, when, hold, faces=None):
        """Shared by the tray picker, request files and on-demand fetches.
        Returns a status line."""
        rotator.library.refresh(wallpaper_dir(state["cfg"]))
        placed = rotator.display(path, target, when, hold, faces=faces)
        where = ", ".join(f"monitor {pos + 1}: {name}" for pos, name in sorted(placed.items()))
        log.info("Showing (%s%s): %s", when, ", held" if hold else "", where)
        return ("Queued" if when == "next" else "Showing") + (" and holding" if hold else "") + f" - {where}"

    def scryfall_target():
        if state["cfg"].get("scryfall_target", "primary") == "all":
            return "all"
        return next(i for i, w in enumerate(rotator.order) if w.is_primary)

    def show_scryfall(path, faces=None):
        release_scryfall_hold()
        placed = rotator.display(path, scryfall_target(), "now", hold=True, faces=faces)
        scryfall_held.update(w for w in rotator.order if rotator.order.index(w) in placed)
        log.info("Scryfall: showing %s", ", ".join(f"monitor {i + 1}: {n}" for i, n in sorted(placed.items())))

    stream_worker = StreamWorker(lambda: state["cfg"], monitors, lambda: list(rotator.on_screen.values()),
                                 UI_ACTIONS.put)
    stream_worker.start()
    update_worker = UpdateWorker(lambda: state["cfg"], UI_ACTIONS.put, state)
    update_worker.start()
    if library_mode(cfg) == "stream":
        log.info("Streaming mode: cache at %s (up to %s MB)", stream_cache_dir(cfg), cfg.get("stream_cache_mb", 300))
    else:
        log.info("Library mode: %s", library_dir(cfg))

    tray = {"icon": None, "light": taskbar_is_light()}
    stopping = {"done": False}

    def run_tray():
        # Built here, not on the Tkinter thread: the first run may have to
        # download the Mana font, and startup shouldn't wait on that. If the
        # icon's message loop ever ends while Wallwalker keeps running (the
        # icon silently vanished once), it's logged and the icon rebuilt.
        delay = 5
        while not stopping["done"]:
            try:
                icon = build_tray_icon(state)
                tray["icon"] = icon
                icon.run()
            except Exception:
                log.exception("Tray icon failed")
            if stopping["done"]:
                return
            log.warning("The tray icon stopped - recreating it in %ds", delay)
            time.sleep(delay)
            delay = min(delay * 2, 300)

    if _HAS_PYSTRAY:
        threading.Thread(target=run_tray, daemon=True, name="tray").start()
    else:
        log.warning("pystray not installed - no tray icon (pip install -r requirements-host.txt)")

    locals_holder = {}

    def shutdown(restarting=False):
        if stopping["done"]:
            return
        stopping["done"] = True
        log.info("Shutting down")
        start_exit_watchdog()
        stream_worker.stop()
        update_worker.stop()
        server = locals_holder.get("scryfall_server")
        if server is not None:
            threading.Thread(target=server.shutdown, daemon=True).start()
        rgb_worker.close(keep_lights=restarting)
        if tray["icon"] is not None:
            try:
                tray["icon"].stop()
            except Exception:
                pass
        root.quit()

    signal.signal(signal.SIGINT, lambda signum, frame: shutdown())
    signal.signal(signal.SIGTERM, lambda signum, frame: shutdown())

    def apply_cfg(new_cfg):
        old = state["cfg"]
        if new_cfg.get("pin_strategy", "auto") != old.get("pin_strategy", "auto"):
            pin_state["host"] = pin_all(windows, new_cfg.get("pin_strategy", "auto"))
        state["cfg"] = new_cfg
        rotation_keys = ("rotation_mode", "cascade_seconds", "interval_seconds")
        if any(new_cfg.get(k) != old.get(k) for k in rotation_keys):
            log.info("Rotation settings changed - restarting rotation (%s)", new_cfg.get("rotation_mode"))
            rotator.start(first_delay_ms=rotator._interval_ms())
        for w in windows:
            w.cfg = new_cfg
        if new_cfg.get("card_filter", "") != old.get("card_filter", ""):
            root.after(0, update_card_filter)
        if any(new_cfg.get(k) != old.get(k) for k in APPEARANCE_KEYS):
            log.info("Appearance changed - redrawing")
            rotator.redraw(windows)
        configure_rgb(rgb, new_cfg)
        enabled = new_cfg.get("rgb_override_enabled", False)
        rgb_worker.set_enabled(enabled)
        if enabled:
            # Color the lights from the card already on screen now, rather
            # than at the next rotation (up to interval_seconds away).
            for w in windows:
                w.push_current_color()

    def handle(action):
        name = action[0]
        if name == "reload":
            apply_cfg(action[1])
        elif name == "toggle_rgb":
            enabled = not state["cfg"].get("rgb_override_enabled", False)
            apply_cfg({**state["cfg"], "rgb_override_enabled": enabled})
            log.info("RGB sync %s (tray)", "ON" if enabled else "OFF")
            try:
                save_config_value("rgb_override_enabled", enabled, state["cfg"])
            except OSError:
                log.exception("Could not save the RGB toggle to %s", CONFIG_PATH.name)
        elif name == "fix_conflicts":
            if state.get("fixing_conflicts"):
                notify("Already fixing lighting conflicts...")
            else:
                state["fixing_conflicts"] = True
                notify("Fixing lighting conflicts - approve the administrator prompt.")

                def run_fix():
                    try:
                        report = lighting_conflicts.fix()
                    except Exception as exc:
                        UI_ACTIONS.put(("conflicts_fixed", None, str(exc)))
                    else:
                        UI_ACTIONS.put(("conflicts_fixed", report, None))
                threading.Thread(target=run_fix, daemon=True, name="fix_conflicts").start()
        elif name == "conflicts_fixed":
            state["fixing_conflicts"] = False
            report, error = action[1], action[2]
            if error:
                log.warning("Fix lighting conflicts: %s", error)
                notify(f"Couldn't fix lighting conflicts: {error}")
            else:
                for line in report.splitlines():
                    if line.strip():
                        log.info("Fix lighting conflicts: %s", line.strip())
                state["conflicts_notified"] = set()
                lines = [l for l in report.splitlines() if l.strip()]
                notify("Lighting conflicts: " + "; ".join(lines)[:220])
                if state["cfg"].get("rgb_override_enabled", False):
                    # Reconnect so the restarted OpenRGB gets the current color.
                    rgb_worker.set_enabled(False)
                    rgb_worker.set_enabled(True)
        elif name == "conflicts_found":
            found = action[1]
            new = [label for label in found if label not in state.setdefault("conflicts_notified", set())]
            if new:
                state["conflicts_notified"].update(new)
                names = "; ".join(f"{label} ({', '.join(found[label])})" for label in new)
                log.warning("Lighting conflict: %s running - it can override what OpenRGB shows", names)
                notify(f"{', '.join(new)} is running and can override your lighting. "
                       "Tray > Tools > Fix lighting conflicts stops it.")
        elif name == "toggle_pause":
            if state["paused"] or rotator.held:
                state["paused"] = False
                rotator.resume()
                log.info("Rotation resumed")
            else:
                state["paused"] = True
                log.info("Rotation paused")
        elif name == "toggle_scryfall":
            on = not state["cfg"].get("scryfall_follow", False)
            state["cfg"] = {**state["cfg"], "scryfall_follow": on}
            log.info("Follow Scryfall %s", "ON" if on else "OFF")
            try:
                save_config_value("scryfall_follow", on, state["cfg"])
            except OSError:
                log.exception("Could not save scryfall_follow")
            if not on:
                state["scryfall_current"] = None
                release_scryfall_hold()
        elif name == "scryfall":
            card = action[1]
            if not state["cfg"].get("scryfall_follow", False):
                return
            key = (card["set"], card["number"])
            if key == state.get("scryfall_current"):
                return  # both the extension and the title watcher can report the same page
            state["scryfall_current"] = key
            rotator.library.refresh(wallpaper_dir(state["cfg"]))
            path = rotator.library.find_by_setnum(card["set"], card["number"])
            if path is not None:
                show_scryfall(path)
            else:
                # Not in the library (or not cached yet): fetch that exact
                # printing; fetch_failed falls back to the library by name.
                stream_worker.fetch(kind="printing", set=card["set"], number=card["number"], name=card["name"],
                                    tag="scryfall", key=key)
        elif name == "show_fetched":
            job, paths = action[1], action[2]
            if job.get("tag") == "scryfall":
                if job.get("key") == state.get("scryfall_current") and state["cfg"].get("scryfall_follow"):
                    show_scryfall(paths[0], faces=paths)
                return  # you've moved on since it was requested: don't show a stale card
            face = int(job.get("face") or 0)
            path = paths[face - 1] if 0 < face <= len(paths) else paths[0]
            msg = show_card(path, job.get("target", "all"), job.get("when", "now"), job.get("hold", False),
                            faces=None if face else paths)
            if picker["window"] is not None and picker["window"].alive():
                picker["window"].status.configure(text=msg)
        elif name == "fetch_failed":
            job, why = action[1], action[2]
            if job.get("tag") == "scryfall":
                fallback = rotator.library.find_card(job["name"].split(" // ")[0])
                if fallback is not None and job.get("key") == state.get("scryfall_current"):
                    log.info("Scryfall: couldn't fetch %s %s (%s) - showing another printing", job["set"], job["number"], why)
                    show_scryfall(fallback)
                return
            notify(f"Couldn't get {job.get('name')!r} from Scryfall: {why}")
        elif name == "scryfall_left":
            state["scryfall_current"] = None
            release_scryfall_hold()
        elif name == "picker":
            if picker["window"] is not None and picker["window"].alive():
                picker["window"].raise_()
            else:
                rotator.library.refresh(wallpaper_dir(state["cfg"]))
                picker["window"] = CardPicker(
                    root, rotator.library, len(windows), show_card,
                    on_fetch=lambda query, target, when, hold: (
                        stream_worker.fetch(kind="named", name=query, target=target, when=when, hold=hold),
                        f"Not in the library - fetching {query!r} from Scryfall...")[1])
        elif name == "appearance":
            if appearance["window"] is not None and appearance["window"].alive():
                appearance["window"].raise_()
            else:
                primary = next((w for w in windows if w.is_primary), windows[0])
                appearance["window"] = AppearanceWindow(
                    root, lambda: state["cfg"], apply_appearance,
                    preview=lambda: ((primary.current_path, primary.monitor, primary.current_companions)
                                     if primary.alive() else (None, None, [])))
        elif name == "skip":
            rotator.skip()
        elif name == "open_config":
            open_config_file()
        elif name == "open_log":
            open_file(LOG_PATH)
        elif name in ("card_open", "card_block"):
            index = action[1]
            w = windows[index] if index < len(windows) else None
            path = getattr(w, "current_path", None)
            if path is None:
                return
            if name == "card_open":
                url = scryfall_url(path)
                if url:
                    import webbrowser

                    webbrowser.open(url)
            else:
                cid = card_id(path)
                if cid:
                    host_state = load_host_state()
                    blocked = host_state.setdefault("blocked_cards", {})
                    blocked[cid] = card_name(path)
                    save_host_state(host_state)
                    state["blocked"] = blocked
                    rotator.library.set_blocked(blocked)
                    rotator.library.refresh(wallpaper_dir(state["cfg"]))
                    log.info("Blocked %s (%s)", card_name(path), cid)
                    notify(f"You won't see {card_name(path)} again (undo: Tools > Unblock all cards).")
                    rotator.fill([w])
        elif name == "card_turn":
            index, angle = action[1], action[2]
            w = windows[index] if index < len(windows) else None
            path = getattr(w, "current_path", None)
            if path is None:
                return
            path = Path(path)
            try:
                import mtg_wallpapers

                mtg_wallpapers.rotate_wallpaper(path, angle)
                total = mtg_wallpapers.record_user_rotation(path.parent, path.name, angle)
            except Exception:
                log.exception("Could not turn %s", path.name)
                notify(f"Couldn't turn {card_name(path)}.")
                return
            # The id and total turn are what a permanent fix in
            # rotation_overrides.py needs (degrees clockwise there).
            log.info("Turned by hand: %s by %d (total %d counter-clockwise from the download) id %s",
                     path.name, angle, total, card_id(path))
            host_state = load_host_state()
            pending = host_state.setdefault("pending_turns", {})
            pending[path.name] = {"id": card_id(path), "card": card_setnum(path), "face": face_of(path),
                                  "total": total, "name": card_name(path)}
            save_host_state(host_state)
            state["pending_turns"] = len(pending)
            w.show(path, getattr(w, "current_companions", ()))
            if len(pending) == 1:
                notify("Turned. Tray > Tools > Share card turns sends your fixes to Wallwalker's "
                       "GitHub so everyone gets them.")
        elif name == "share_turns":
            host_state = load_host_state()
            pending = host_state.get("pending_turns") or {}
            if not pending:
                notify("No card turns to share.")
                return
            items = list(pending.items())
            batch, rest = items[:TURNS_PER_REPORT], items[TURNS_PER_REPORT:]
            import webbrowser

            webbrowser.open(turns_report_url([entry for _, entry in batch]))
            host_state["pending_turns"] = dict(rest)
            save_host_state(host_state)
            state["pending_turns"] = len(rest)
            log.info("Opened a report for %d card turn(s) (%d left to share)", len(batch), len(rest))
            notify(f"Review and submit the report in your browser ({len(batch)} card turn(s))."
                   + (f" {len(rest)} more: share again after." if rest else ""))
        elif name == "card_filter":
            from tkinter import simpledialog

            current = state["cfg"].get("card_filter", "")
            answer = simpledialog.askstring(
                "Filter cards",
                "Only show cards matching this Scryfall search - e.g. t:dragon, c:g, -is:funny, "
                "set:dsk or year>=2020. Leave empty to show everything.",
                initialvalue=current, parent=root)
            if answer is not None and answer.strip() != current:
                try:
                    save_config_values({"card_filter": answer.strip()}, state["cfg"])
                except OSError:
                    log.exception("Could not save the card filter")
                apply_cfg({**state["cfg"], "card_filter": answer.strip()})
        elif name == "filter_ready":
            _, query, ids, error = action
            if query != state["cfg"].get("card_filter", ""):
                return                     # changed again meanwhile
            if error:
                log.warning("Card filter %r: lookup failed (%s) - showing everything for now", query, error)
                notify(f"Couldn't look up the card filter ({error}) - showing every card for now.")
                return
            if not ids:
                notify(f"No cards match the filter \"{query}\" - showing every card instead.")
                rotator.library.set_allowed(None)
                return
            host_state = load_host_state()
            host_state["card_filter"] = {"query": query, "ids": sorted(ids), "fetched": time.time()}
            save_host_state(host_state)
            apply_card_filter(ids)
        elif name == "unblock_all":
            host_state = load_host_state()
            host_state["blocked_cards"] = {}
            save_host_state(host_state)
            state["blocked"] = {}
            rotator.library.set_blocked([])
            notify("All blocked cards can come up again.")
        elif name == "open_wallpapers":
            folder = wallpaper_dir(state["cfg"])
            folder.mkdir(parents=True, exist_ok=True)
            open_file(folder)
        elif name == "library_refresh":
            start_library_refresh()
        elif name == "library_stop":
            state["library"].stop()
            notify("Stopping the card library refresh - what's downloaded so far is kept.")
        elif name == "library_done":
            _, code, summary = action
            if code == 0 and not state["library"].stopped:
                host_state = load_host_state()
                host_state["library_refresh_ok"] = time.time()
                save_host_state(host_state)
            if state["library"].stopped:
                pass
            elif code == 0 and getattr(state["library"], "automatic", False):
                # Weekly run: only worth a notification if it brought new cards.
                new = re.match(r"(\d+) downloaded", summary or "")
                if new and int(new.group(1)) > 0:
                    notify(f"{int(new.group(1)):,} new card(s) added to your library.")
            elif code == 0:
                notify(f"Card library refresh finished: {summary or 'done'}.")
            else:
                notify(f"Card library refresh failed: {summary or f'exit code {code}'}. See Tools > Open log file "
                       "(downloader.log in the .meta folder).")
        elif name == "notify":
            notify(action[1])
        elif name == "update_check":
            update_worker.check(manual=True)
        elif name == "update_found":
            info = action[1]
            state["update"] = info
            auto = bool(info and info.get("signed") and not info.get("blocked")
                        and state["cfg"].get("auto_update", True) and not state.get("updating"))
            if auto and state.get("auto_update_for") != info["id"]:
                state["auto_update_for"] = info["id"]
                delay = max(0, float(state["cfg"].get("auto_update_delay_minutes", 5)))
                notify(f"Wallwalker {info['label']} (signed) installs in {delay:g} minute{'s' if delay != 1 else ''}: "
                       f"{info['detail'][:100]}")
                root.after(int(delay * 60000), lambda i=info: UI_ACTIONS.put(("update_auto", i)))
            elif info and info["id"] != state.get("update_notified") and not auto:
                state["update_notified"] = info["id"]
                if info.get("blocked"):
                    notify(f"Update available ({info['label']}), but {info['blocked']}.")
                else:
                    notify(f"Update available: {info['label']} - {info['detail'][:120]}. Right-click the icon to "
                           "review (What's new...) or install it.")
        elif name == "update_auto":
            info = action[1]
            if state.get("update") is None or state["update"].get("id") != info["id"] or state.get("updating"):
                pass   # already installed, or superseded by a newer check
            elif state.get("fullscreen"):
                log.info("Signed update %s waits: a fullscreen app has focus", info["label"])
                root.after(10 * 60000, lambda i=info: UI_ACTIONS.put(("update_auto", i)))
            else:
                log.info("Installing update %s (signed, automatic)", info["label"])
                notify(f"Installing update {info['label']}...")
                update_worker.install(info)
        elif name == "update_review":
            if state.get("update"):
                import webbrowser
                webbrowser.open(state["update"]["review_url"])
        elif name == "update_install":
            if state.get("update") and not state["update"].get("blocked"):
                log.info("Installing update %s (user request)", state["update"]["label"])
                notify(f"Installing update {state['update']['label']}...")
                update_worker.install(state["update"])
        elif name == "rgb_status":
            status, enabled = action[1], action[2]
            state["rgb_status"] = status
            # Only after turning sync ON - the off half of an internal
            # off/on re-claim used to fire a bogus "not set up" here.
            if enabled:
                problems = []
                if status["openrgb"] == rgb_sync.OpenRGBBackend.STATUS_NOT_SET_UP:
                    problems.append("OpenRGB isn't set up, so fans/RAM/motherboard won't sync - "
                                    "right-click this icon > Set up OpenRGB.")
                elif not status["openrgb"][:1].isdigit():
                    problems.append(f"OpenRGB: {status['openrgb']}.")
                if status["razer"] != "connected" and not status["razer"].startswith("via OpenRGB"):
                    problems.append(f"Razer: {status['razer']} (needs Synapse with Chroma Connect).")
                if problems:
                    notify(" ".join(problems))
        elif name == "setup_openrgb":
            run_openrgb_setup(lambda: UI_ACTIONS.put(("openrgb_setup_done",)))
        elif name == "openrgb_setup_done":
            state["openrgb_ready"] = openrgb_task_exists()
            log.info("OpenRGB setup finished (task present: %s)", state["openrgb_ready"])
            if state["openrgb_ready"] and state["cfg"].get("rgb_override_enabled", False):
                rgb_worker.set_enabled(False)  # re-claim, now with OpenRGB available
                rgb_worker.set_enabled(True)
        elif name == "restart":
            log.info("Restarting (%s)", action[1])
            relaunch()
            shutdown(restarting=True)
        elif name == "quit":
            shutdown()

    pin_state = {"host": True}
    host_settle = HostSettle(needed=3)

    def repin_followups(reason):
        # Explorer keeps rearranging its desktop for a while after it
        # starts; pin again a little later (harmless if nothing changed,
        # and the log shows what the desktop looked like each time).
        for delay in (10, 30):
            root.after(delay * 1000, lambda d=delay: (not stopping["done"]) and (
                log.info("Re-pinning %ss after %s", d, reason), repin()))
    layout_watcher = LayoutWatcher(monitors)

    def repin(attempts=3):
        pin_state["host"] = pin_all(windows, state["cfg"].get("pin_strategy", "auto"), attempts=attempts)

    def rebuild_windows(new_monitors, reason):
        """Brings the windows in line with new_monitors: windows on screens
        that are unchanged (and still alive) keep their card, gone screens'
        windows close, new screens get a window - created invisible, pinned,
        then given a card. A window that died with Explorer comes back
        showing the card it had."""
        log.info("Monitors changed (%s): %s", reason, new_monitors)
        live = [w for w in windows if w.alive()]
        pairs, _, added = match_monitors([w.monitor for w in live], new_monitors)
        kept = {j: live[i] for i, j in pairs}
        lost_cards = {monitor_key(w.monitor): rotator.on_screen.get(w)
                      for w in windows if w not in kept.values()}
        for w in windows:
            if w not in kept.values():
                w.destroy()
        new_windows = []
        for j, m in enumerate(new_monitors):
            if j in kept:
                kept[j].retarget(j, m)
                new_windows.append(kept[j])
            else:
                new_windows.append(MonitorWindow(root, j, m, state["cfg"], rgb_worker))
        windows[:] = new_windows
        fresh = rotator.set_windows(windows)
        scryfall_held.intersection_update(windows)
        stream_worker.update_monitors(new_monitors)

        def pin_and_fill():
            if stopping["done"]:
                return
            repin()
            empty = []
            for w in fresh:
                card = lost_cards.get(monitor_key(w.monitor))
                if card is not None and Path(card).exists():
                    rotator.place(w, card)
                else:
                    empty.append(w)
            if empty:
                rotator.fill(empty)
            for w in windows:
                w.push_current_color()  # the primary may have moved

        # Give Tk a moment to map the new windows before reparenting them
        # (same as at startup); they're transparent until then.
        root.after(300, pin_and_fill)

    def check_display():
        """Every ~2s: monitor layout, and whether our windows are still
        pinned (Explorer restarting destroys or orphans them)."""
        current = list_monitors(fallback=False)
        layout = layout_watcher.poll(current)
        if layout:
            rebuild_windows(layout, "layout")
            return
        # The taskbar moving or resizing changes a monitor's work area
        # without changing the layout: move the overlay out of its way.
        work = {monitor_key(m): m.get("work") for m in current}
        for w in windows:
            new_work = work.get(monitor_key(w.monitor))
            if new_work and new_work != w.monitor.get("work"):
                w.monitor = {**w.monitor, "work": new_work}
                if state["cfg"].get("overlay_avoid_taskbar", True):
                    w.refresh()
        if pin_state.get("explorer_restarted"):
            # Waiting for Explorer's desktop to settle before restarting.
            if host_settle.ready(desktop_host_available()):
                log.info("Explorer's desktop is back - restarting to re-attach the wallpapers")
                UI_ACTIONS.put(("restart", "Explorer restarted"))
            return
        dead, unpinned = pin_health(windows, is_pinned)
        if dead:
            # Recreating the windows in this process and pinning them into
            # the new desktop put them in the right place but left the
            # monitors blank (twice, on Windows 11 24H2), while a fresh
            # start always works - so restart once Explorer has settled.
            log.warning("%d wallpaper window(s) were destroyed (Explorer restarted?) - will restart once its "
                        "desktop is back", len(dead))
            pin_state["explorer_restarted"] = True
            host_settle.ready(None)
        elif unpinned:
            log.warning("%d wallpaper window(s) came loose from the desktop (Explorer restarted?) - re-pinning",
                        len(unpinned))
            repin()
            repin_followups("re-pinning")
        elif not pin_state["host"] and host_settle.ready(desktop_host_available()):
            log.info("Desktop wallpaper layer is available now - pinning")
            repin()
            repin_followups("the desktop came back")

    def start_library_refresh(automatic=False):
        from tkinter import messagebox

        cfg_now = state["cfg"]
        if state.get("library") and state["library"].running:
            return
        if automatic and library_mode(cfg_now) == "stream":
            return      # never download the full library unasked
        if not automatic and library_mode(cfg_now) == "stream" and not messagebox.askyesno(
                "Download the full card library?",
                "You're streaming cards right now. Refreshing downloads the full card library instead: every "
                "card art Scryfall has, about 7 GB, which takes a few hours the first time.\n\n"
                "Wallwalker switches to it once it's there. Go ahead?", parent=root):
            return
        env = dict(os.environ)
        custom = cfg_now.get("wallpaper_dir")
        if custom:
            # The downloader writes to <MTG_WALLPAPER_DIR>/wallpapers.
            if Path(custom).name.lower() == "wallpapers":
                env["MTG_WALLPAPER_DIR"] = str(Path(custom).parent)
            else:
                log.warning("wallpaper_dir %s isn't a folder named 'wallpapers' - the downloader will use its "
                            "default location", custom)
        state["library"] = LibraryRefresh(lambda code, summary: UI_ACTIONS.put(("library_done", code, summary)),
                                          env=env)
        state["library"].automatic = automatic
        host_state = load_host_state()
        host_state["library_refresh_attempt"] = time.time()
        save_host_state(host_state)
        if state["library"].start() and not automatic:
            notify("Refreshing the card library in the background - progress is under Tools in this menu.")

    def apply_card_filter(ids):
        rotator.library.set_allowed(ids)
        rotator.library.refresh(wallpaper_dir(state["cfg"]))
        log.info("Card filter: %d matching printings, %d in the library", len(ids) if ids else 0,
                 len(rotator.library.files))
        if ids is not None and rotator.library.files:
            rotator.fill([w for w in windows if card_id(getattr(w, "current_path", None) or "") not in ids])

    def update_card_filter(force=False):
        """Brings the library's filter in line with card_filter: cached ids
        if they're for this query and under a week old, else a lookup on a
        background thread (posts filter_ready)."""
        query = (state["cfg"].get("card_filter") or "").strip()
        if not query or library_mode(state["cfg"]) == "stream":
            if rotator.library.allowed is not None:
                apply_card_filter(None)
            return
        cached = load_host_state().get("card_filter") or {}
        if not force and cached.get("query") == query and time.time() - cached.get("fetched", 0) < 7 * 86400:
            if rotator.library.allowed is None:
                apply_card_filter(set(cached.get("ids") or []))
            return

        def lookup():
            try:
                import stream

                ids, error = stream.matching_ids(query), None
            except Exception as exc:
                ids, error = None, str(exc)[:120]
            UI_ACTIONS.put(("filter_ready", query, ids, error))

        log.info("Card filter %r: looking up matching cards on Scryfall", query)
        threading.Thread(target=lookup, daemon=True, name="card_filter").start()

    def check_library_refresh():
        """Hourly: start the automatic refresh when it's due."""
        cfg_now = state["cfg"]
        if library_mode(cfg_now) == "stream":
            return
        host_state = load_host_state()
        if "library_refresh_ok" not in host_state:
            # First run of a version that does this itself: an existing
            # library counts as fresh (no multi-hour download straight after
            # updating); an empty one is due now.
            host_state["library_refresh_ok"] = time.time() if rotator.library.files else None
            save_host_state(host_state)
        try:
            days = float(cfg_now.get("library_refresh_days", 7))
        except (TypeError, ValueError):
            days = 7
        if library_refresh_due(time.time(), days, host_state.get("library_refresh_ok"),
                               host_state.get("library_refresh_attempt")):
            log.info("Library refresh is due (every %s days) - starting it", days)
            start_library_refresh(automatic=True)

    def apply_appearance(values):
        try:
            save_config_values(values, state["cfg"])
        except OSError:
            log.exception("Could not save appearance settings to %s", CONFIG_PATH.name)
        apply_cfg({**state["cfg"], **values})

    def notify(message):
        log.info("Notify: %s", message)
        if tray["icon"] is not None:
            try:
                tray["icon"].notify(message, WINDOW_TITLE)
            except Exception:
                log.debug("Tray notification failed", exc_info=True)

    beats = {"n": 0}

    def heartbeat():
        # Also what lets Ctrl-C land promptly: Tk's mainloop only yields to
        # Python's signal handling when a Python callback runs.
        while True:
            try:
                action = UI_ACTIONS.get_nowait()
            except queue.Empty:
                break
            try:
                handle(action)
            except Exception:
                log.exception("Action %s failed", action[0])
        if stopping["done"]:
            return
        beats["n"] += 1
        if beats["n"] % 7 == 0:  # ~1s: requests dropped by the CLI or other scripts
            for req in take_requests():
                try:
                    rotator.library.refresh(wallpaper_dir(state["cfg"]))
                    resolved = resolve_request(req, rotator.library, len(windows))
                    if resolved[0] == "resume":
                        state["paused"] = False
                        rotator.resume()
                        log.info("Rotation resumed (request)")
                    elif resolved[0] == "skip":
                        rotator.skip()
                    elif resolved[0] == "turn":
                        for index in resolved[1]:
                            UI_ACTIONS.put(("card_turn", index, resolved[2]))
                    elif resolved[0] == "tray":
                        icon = tray.get("icon")
                        if icon is not None:
                            # Re-adding it fixes an icon Windows dropped from
                            # the notification area.
                            icon.visible = False
                            icon.visible = True
                            log.info("Tray icon shown again (request)")
                    elif resolved[0] == "fetch":
                        info, target, when, hold = resolved[1:]
                        log.info("%r isn't in the library - fetching it from Scryfall", info["name"])
                        stream_worker.fetch(kind="named", name=info["name"], set=info.get("set"), face=info.get("face"),
                                            target=target, when=when, hold=hold)
                    else:
                        show_card(*resolved[1:])
                except ValueError as exc:
                    log.warning("Request %s: %s", req, exc)
                    notify(f"Couldn't show that: {exc}")
                except Exception:
                    log.exception("Request %s failed", req)
        if beats["n"] % 7 == 0 and QUIT_REQUEST_PATH.exists():  # ~1s
            QUIT_REQUEST_PATH.unlink(missing_ok=True)
            log.info("Quit requested by %s", QUIT_REQUEST_PATH.name)
            shutdown()
            return
        if beats["n"] % 13 == 0 and sys.platform == "win32":  # ~2s
            try:
                check_display()
            except Exception:
                log.exception("Display check failed")
        if beats["n"] % 33 == 0 and tray["icon"] is not None:  # ~5s: follow taskbar theme changes
            light = taskbar_is_light()
            if light != tray["light"]:
                tray["light"] = light
                tray["icon"].icon = planeswalker_icon_image(64, light_background=light)
        root.after(150, heartbeat)

    def prewarm_overlay_assets():
        # The set-symbol and mana fonts (and Scryfall's set list) may need
        # downloading; do it here rather than on the Tk thread the first
        # time a card is drawn.
        try:
            import mtg_wallpapers

            mtg_wallpapers._load_keyrune_map()
            mtg_wallpapers._load_mana_map()
            mtg_wallpapers._load_scryfall_set_info()
        except Exception:
            log.warning("Couldn't load set-symbol/mana fonts yet - cards will show without them until they load",
                        exc_info=True)

    threading.Thread(target=prewarm_overlay_assets, daemon=True, name="prewarm").start()
    threading.Thread(target=remove_legacy_refresh_task, daemon=True, name="legacy_task").start()
    threading.Thread(target=ensure_command_on_path, daemon=True, name="path").start()

    def library_refresh_tick():
        if stopping["done"]:
            return
        try:
            check_library_refresh()
            update_card_filter()
        except Exception:
            log.exception("Library refresh check failed")
        root.after(3600 * 1000, library_refresh_tick)

    root.after(5 * 60 * 1000, library_refresh_tick)   # first check 5 minutes after start, then hourly
    root.after(2000, update_card_filter)
    heartbeat()
    rgb_worker.set_enabled(cfg.get("rgb_override_enabled", False))  # first push comes with the first card
    root.after(300, lambda: pin_state.update(host=pin_all(windows, cfg.get("pin_strategy", "auto"))))
    rotator.start(first_delay_ms=500)
    threading.Thread(target=watch_config, args=(lambda c: UI_ACTIONS.put(("reload", c)),),
                     daemon=True, name="watch_config").start()

    def watch_code():
        watcher = CodeWatcher(code_mtimes, validate_code)
        while not stopping["done"]:
            time.sleep(2)
            if state.get("updating"):
                # The update installer restarts explicitly once packages are
                # in; afterwards (e.g. a failed update) start from a fresh baseline.
                watcher = None
                continue
            if watcher is None:
                watcher = CodeWatcher(code_mtimes, validate_code)
                continue
            result = watcher.poll()
            if result and result[0] == "restart":
                UI_ACTIONS.put(("restart", "code updated: " + ", ".join(result[1])))
                return
            if result and result[0] == "broken":
                log.warning("Code changed but the new version doesn't load (%s) - staying on the running "
                            "version", result[1])
                UI_ACTIONS.put(("notify", "Update downloaded but it won't start: " + result[1] +
                                ". Still running the previous version - re-run install.bat if it needs "
                                "new packages."))

    threading.Thread(target=watch_code, daemon=True, name="watch_code").start()

    def watch_fullscreen():
        # Games (and anything else fullscreen) get the OpenRGB devices while
        # they have focus - see RgbSync.set_paused.
        gate = Debounce(hold=FULLSCREEN_HOLD)
        warned = False
        why = ""
        seen_class = None
        while not stopping["done"]:
            time.sleep(1)
            raw = False
            detail = ""
            if state["cfg"].get("rgb_pause_fullscreen", True):
                try:
                    monitors = [win.monitor for win in state["windows"]]
                    fg = foreground_window_info()
                    raw, detail = fullscreen_app_active(monitors, fg)
                    why = detail or why
                    if fg and fg[0] != seen_class:
                        # Once per newly focused app: a big window that
                        # didn't count as fullscreen, with the numbers that
                        # show why (e.g. a game a few pixels short of the
                        # monitor edges).
                        seen_class = fg[0]
                        if not detail.startswith("borderless") and fg[1] and fg[0] not in SHELL_CLASSES \
                                and any((fg[1][2] - fg[1][0]) >= 0.9 * m["width"] and
                                        (fg[1][3] - fg[1][1]) >= 0.9 * m["height"] for m in monitors):
                            log.info("Foreground %s at %s isn't counted as fullscreen (monitors: %s)", fg[0],
                                     fg[1], [(m["left"], m["top"], m["width"], m["height"]) for m in monitors])
                except Exception:
                    if not warned:
                        log.warning("Fullscreen check failed", exc_info=True)
                        warned = True
            flipped = gate.feed(raw, time.monotonic(), fullscreen_hold(detail) if raw else None)
            if flipped is not None:
                log.info("Fullscreen app %s%s", "detected" if flipped else "gone",
                         f" ({why})" if flipped and why else "")
                state["fullscreen"] = flipped
                rgb_worker.set_paused(flipped)

    threading.Thread(target=watch_fullscreen, daemon=True, name="watch_fullscreen").start()

    def watch_conflicts():
        # Other vendors' lighting software overwrites what OpenRGB shows (or
        # leaves OpenRGB writing to a dead device handle): say so once per
        # program per run. Only while RGB sync is on.
        time.sleep(20)
        while not stopping["done"]:
            if state["cfg"].get("rgb_override_enabled", False) and state["cfg"].get("rgb_conflict_check", True):
                found = lighting_conflicts.detect()
                if found:
                    UI_ACTIONS.put(("conflicts_found", found))
            for _ in range(300):
                if stopping["done"]:
                    return
                time.sleep(1)

    threading.Thread(target=watch_conflicts, daemon=True, name="watch_conflicts").start()

    def watch_scryfall():
        # Reads only the foreground window's title, once a second, and only
        # while Follow Scryfall is on. Titles that aren't Scryfall card
        # pages are never logged or kept.
        follower = ScryfallFollower()
        watch_scryfall.warned = False
        while not stopping["done"]:
            time.sleep(1)
            if not state["cfg"].get("scryfall_follow", False):
                follower.current = None
                continue
            try:
                result = follower.feed(foreground_window_title())
            except Exception:
                if not watch_scryfall.warned:
                    log.warning("Follow Scryfall: reading the active window's title failed", exc_info=True)
                    watch_scryfall.warned = True
                continue
            if not result:
                continue
            if result[0] == "show":
                UI_ACTIONS.put(("scryfall", result[1]))
            elif result[0] == "left":
                UI_ACTIONS.put(("scryfall_left",))
            else:
                log.info("Follow Scryfall: a Scryfall window title didn't match the card-page format: %r", result[1])

    threading.Thread(target=watch_scryfall, daemon=True, name="watch_scryfall").start()
    locals_holder["scryfall_server"] = start_scryfall_listener(
        cfg.get("scryfall_ports") or DEFAULTS["scryfall_ports"], UI_ACTIONS.put)

    try:
        root.mainloop()
    finally:
        shutdown()
        try:
            root.destroy()
        except Exception:
            pass
    log.info("Stopped")
    hard_exit(0)


SHUTDOWN_TIMEOUT_SECONDS = 10


def hard_exit(code):
    """Ends the process now, skipping Python's own exit cleanup. Everything
    that matters (lights released, windows closed) is done by shutdown();
    the cleanup that follows has hung once on Windows after an update,
    leaving the old copy holding the single-instance lock so the new one
    gave up and nothing was running."""
    logging.shutdown()
    os._exit(code)


def start_exit_watchdog(timeout=SHUTDOWN_TIMEOUT_SECONDS):
    """If shutting down takes longer than timeout, log where every thread
    is stuck and force the exit - a restart or update must never leave a
    stuck copy behind."""
    def watchdog():
        time.sleep(timeout)
        log.warning("Shutdown didn't finish within %ss - thread stacks follow, then exiting anyway", timeout)
        try:
            import faulthandler

            with open(LOG_PATH, "a", encoding="utf-8") as f:
                faulthandler.dump_traceback(file=f, all_threads=True)
        except Exception:
            pass
        hard_exit(1)

    threading.Thread(target=watchdog, daemon=True, name="exit_watchdog").start()


if __name__ == "__main__":
    sys.exit(main() or 0)
