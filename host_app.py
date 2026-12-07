#!/usr/bin/env python3
"""
Standalone desktop host for the MTG wallpaper slideshow - replaces
Wallpaper Engine entirely for this path (phases 2+3 of decoupling from
it; see the project README). No browser or webview involved:

  - Picks wallpaper files directly off disk (reuses mtg_wallpapers.py's
    own IMAGES_DIR - no HTTP server, no manifest.js, no loopback port
    needed for this path at all).
  - Cross-fades between images by alpha-blending PIL frames and pushing
    each one into a plain Tkinter window - smooth transitions without a
    Chromium/WebView2 dependency (an earlier version of this file used
    pywebview + index.html for this; dropped in favor of this lighter
    approach once OpenRGB/Chroma meant the color pipeline didn't need a
    browser's canvas either).
  - Samples each image's dominant colors directly in Python (the same
    center-crop-and-bucket approach index.html's JS used, ported over)
    and feeds them straight to rgb_sync.RgbSync() as a plain function
    call - no JS bridge needed since there's no JS anymore.
  - On Windows, opens one borderless window PER PHYSICAL MONITOR (each
    cycling its own card independently, like Wallpaper Engine did) and
    pins every one of them behind the desktop icons via the Progman/
    WorkerW trick. Only the primary monitor's colors feed rgb_sync -
    that's the "one card per screen, one screen drives the LEDs" split
    Phil asked for.

index.html + serve_wallpapers.py are kept only for the legacy Wallpaper
Engine path (see README) - this script doesn't use either, and OpenRGB/
Chroma RGB sync (rgb_sync.py) currently only runs through this path; the
WE path still only has WE's own (partial) LED plugin.

GUI parts (tkinter/ImageTk) are imported lazily, inside the functions
that need them, specifically so the pure logic below (reading config,
picking the next image, sampling colors, the saturation math) stays
importable and unit-testable on a machine/sandbox with no display.

Multi-monitor note: the first real-hardware test of this file (on a
two-monitor Windows box) found that Tkinter's winfo_screenwidth/height
only report the PRIMARY monitor's resolution on Windows, not the full
virtual desktop - so the old single-window version was sized to cover
only the primary screen, and when the Progman/WorkerW pin failed (also
seen on that first run - some Windows builds don't spawn WorkerW on the
first spawn message), that single window sat as a plain, always-on-top,
undecorated window directly on top of everything on that monitor,
including the taskbar. Both are fixed below: monitor geometry now comes
straight from Win32's EnumDisplayMonitors (not Tkinter), and the WorkerW
finder retries several times and sends the spawn message twice.
"""
import atexit
import ctypes
import json
import logging
import random
import signal
import sys
import threading
import time
from pathlib import Path

import rgb_sync

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("host_app")

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "host_config.json"
WINDOW_TITLE = "MTG Wallpaper Host"
IMAGE_EXTS = (".jpg", ".jpeg", ".png")

DEFAULTS = {
    "wallpaper_dir": None,  # falls back to mtg_wallpapers.IMAGES_DIR if unset
    "interval_seconds": 60,
    "transition_seconds": 1.5,
    "transition_fps": 30,
    "shuffle": True,
    "rgb_override_enabled": False,
    "led_saturationboost": 1.4,
}


def read_config():
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        text = CONFIG_PATH.read_text()
        try:
            cfg.update(json.loads(text))
        except json.JSONDecodeError as exc:
            lines = text.splitlines()
            bad_line = lines[exc.lineno - 1] if 0 < exc.lineno <= len(lines) else ""
            log.warning("Could not parse %s: %s | offending line %d: %r "
                        "(common cause: a Windows path with single backslashes - "
                        'use "C:\\\\Users\\\\..." or "C:/Users/..." instead) - '
                        "using defaults/last-good settings instead",
                        CONFIG_PATH.name, exc, exc.lineno, bad_line)
    return cfg


def wallpaper_dir(cfg):
    if cfg.get("wallpaper_dir"):
        return Path(cfg["wallpaper_dir"])
    import mtg_wallpapers  # reuse its MTG_WALLPAPER_DIR/IMAGES_DIR convention
    return mtg_wallpapers.IMAGES_DIR


def list_images(directory):
    if not directory.exists():
        return []
    return [p for p in directory.iterdir() if p.suffix.lower() in IMAGE_EXTS]


def pick_next(files, recent, shuffle):
    """recent is mutated in place (a list used as a small ring buffer),
    mirroring index.html's pickNextNotRecent - don't repeat the last 20
    shown if shuffling, unless everything's been shown recently."""
    if not files:
        return None
    if not shuffle:
        return random.choice(files)
    pool = [f for f in files if f not in recent] or files
    choice = random.choice(pool)
    recent.append(choice)
    while len(recent) > 20:
        recent.pop(0)
    return choice


def dominant_colors(img, max_colors=6):
    """Same bucketing approach as index.html's sampleDominantColors: a
    center 70% crop, downsample to 200x200, bucket by coarse RGB
    (5 bits/channel), rank by pixel count, skip near-black pixels."""
    small = img.convert("RGB").resize((200, 200))
    w, h = small.size
    cropped = small.crop((int(w * 0.15), int(h * 0.15), int(w * 0.85), int(h * 0.85)))
    buckets = {}
    for r, g, b in cropped.getdata():
        if r + g + b < 90:
            continue
        key = ((r >> 5) << 6) | ((g >> 5) << 3) | (b >> 5)
        count, rs, gs, bs = buckets.get(key, (0, 0, 0, 0))
        buckets[key] = (count + 1, rs + r, gs + g, bs + b)
    ranked = sorted(buckets.values(), key=lambda v: v[0], reverse=True)[:max_colors]
    return [(rs // c, gs // c, bs // c) for c, rs, gs, bs in ranked]


def saturate(rgb, boost):
    """Pull each channel away from the average (the desaturation point) -
    same formula as index.html's saturate(), ported directly."""
    if boost == 1.0:
        return rgb
    avg = sum(rgb) / 3
    return tuple(max(0, min(255, round(avg + (v - avg) * boost))) for v in rgb)


# ---------------------------------------------------------------------------
# Win32 monitor enumeration + desktop pinning
# ---------------------------------------------------------------------------

def list_monitors():
    """Every physical monitor's position/size in virtual-screen pixel
    coordinates, straight from Win32 (EnumDisplayMonitors) rather than
    Tkinter - winfo_screenwidth/height only reports the primary monitor
    on Windows, which is what sized the old single-window version wrong.
    Returns a list of dicts: {left, top, width, height, primary}."""
    if sys.platform != "win32":
        return [{"left": 0, "top": 0, "width": 1920, "height": 1080, "primary": True}]

    import ctypes.wintypes as wintypes

    user32 = ctypes.windll.user32
    MONITORINFOF_PRIMARY = 0x1

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", ctypes.c_ulong),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", ctypes.c_ulong),
        ]

    monitors = []

    MonitorEnumProc = ctypes.WINFUNCTYPE(
        ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    def callback(hmonitor, hdc, rect, data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            r = info.rcMonitor
            monitors.append({
                "left": r.left,
                "top": r.top,
                "width": r.right - r.left,
                "height": r.bottom - r.top,
                "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY),
            })
        return 1

    user32.EnumDisplayMonitors(0, 0, MonitorEnumProc(callback), 0)

    if not monitors:
        # Fallback: at least cover the primary monitor rather than crash.
        monitors = [{
            "left": 0, "top": 0,
            "width": user32.GetSystemMetrics(0), "height": user32.GetSystemMetrics(1),
            "primary": True,
        }]
    if not any(m["primary"] for m in monitors):
        monitors[0]["primary"] = True  # belt-and-suspenders: always exactly one primary
    return monitors


def find_shared_workerw(attempts=8, delay_seconds=0.25):
    """The one WorkerW window that spans the whole virtual desktop and
    sits directly behind the desktop icons - every monitor's wallpaper
    window gets reparented into this SAME window, just positioned over
    its own monitor's slice of it. Some Windows builds don't spawn a
    WorkerW on the first 0x052C message (this is what failed on the
    first real-hardware test of this script), so this sends it twice
    and retries the enumeration a few times before giving up."""
    if sys.platform != "win32":
        return None

    user32 = ctypes.windll.user32
    progman = user32.FindWindowW("Progman", None)
    for _ in range(2):
        user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0x0, 1000, None)

    worker = [None]

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum_windows_callback(hwnd, lparam):
        p = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if p:
            worker[0] = user32.FindWindowExW(None, hwnd, "WorkerW", None)
        return True

    for attempt in range(attempts):
        worker[0] = None
        user32.EnumWindows(enum_windows_callback, 0)
        if worker[0]:
            return worker[0]
        time.sleep(delay_seconds)
    return None


def pin_window_to_worker(window_title, worker_hwnd, monitor):
    """Reparents the window named window_title into worker_hwnd and
    repositions it over its own monitor. Positions have to be converted
    from virtual-screen coordinates to worker_hwnd's own coordinate
    space (its origin is the virtual desktop's top-left corner, which
    is negative when a monitor sits left of or above the primary)."""
    user32 = ctypes.windll.user32
    hwnd = user32.FindWindowW(None, window_title)
    if not hwnd:
        log.warning("Could not find window handle for %r - leaving as a normal window.", window_title)
        return False

    user32.SetParent(hwnd, worker_hwnd)
    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
    vx = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    vy = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    user32.MoveWindow(hwnd, monitor["left"] - vx, monitor["top"] - vy, monitor["width"], monitor["height"], True)
    return True


def pin_all_to_desktop(window_titles_and_monitors):
    """window_titles_and_monitors: list of (title, monitor_dict) pairs,
    one per MonitorWindow. Finds the shared WorkerW once, then pins
    every window into it."""
    if sys.platform != "win32":
        log.info("Not on Windows - skipping desktop pinning; windows stay as normal windows.")
        return

    worker = find_shared_workerw()
    if not worker:
        log.warning("Could not find a WorkerW window after several attempts - leaving all windows as "
                    "normal (topmost, undecorated) windows. This is the state that covered the taskbar "
                    "last time; if you see that again, try closing and relaunching once Explorer has "
                    "fully finished starting, or reboot - WorkerW is created by explorer.exe at logon "
                    "and can occasionally be slow to show up.")
        return

    for title, monitor in window_titles_and_monitors:
        pin_window_to_worker(title, worker, monitor)


class MonitorWindow:
    """One per physical monitor: its own borderless Tkinter window, its
    own image rotation/crossfade and its own 'recent' history, so each
    screen shows a different card - this is the behavior Wallpaper
    Engine had for free (one browser instance per monitor) that the
    single-window first draft of this file didn't reproduce. Only the
    monitor flagged primary (see list_monitors) feeds rgb_sync."""

    def __init__(self, tk_root, index, monitor, cfg, rgb):
        import tkinter as tk

        self.index = index
        self.monitor = monitor
        self.cfg = cfg
        self.rgb = rgb
        self.is_primary = monitor["primary"]
        self.screen_size = (monitor["width"], monitor["height"])
        self.recent = []
        self.current_img = None
        self.title = f"{WINDOW_TITLE} {index}"

        self.win = tk.Toplevel(tk_root)
        self.win.title(self.title)
        self.win.overrideredirect(True)
        self.win.geometry(f"{monitor['width']}x{monitor['height']}+{monitor['left']}+{monitor['top']}")
        self.win.configure(bg="black")
        self.label = tk.Label(self.win, bd=0, highlightthickness=0, bg="black")
        self.label.pack(fill="both", expand=True)

    def _load(self, path):
        from PIL import Image

        img = Image.open(path).convert("RGB")
        return img.resize(self.screen_size)

    def _show(self, img):
        from PIL import ImageTk

        photo = ImageTk.PhotoImage(img)
        self.label.configure(image=photo)
        self.label.image = photo  # keep a reference - Tkinter drops it otherwise

    def _crossfade_to(self, next_img):
        from PIL import Image

        if self.current_img is None:
            self.current_img = next_img
            self._show(next_img)
            return
        steps = max(1, int(self.cfg.get("transition_fps", 30)))
        duration_ms = self.cfg.get("transition_seconds", 1.5) * 1000
        delay = max(1, int(duration_ms / steps))

        def step(i=0):
            if i > steps:
                self.current_img = next_img
                return
            frame = Image.blend(self.current_img, next_img, i / steps)
            self._show(frame)
            self.win.after(delay, step, i + 1)

        step()

    def tick(self):
        files = list_images(wallpaper_dir(self.cfg))
        path = pick_next(files, self.recent, self.cfg.get("shuffle", True))
        if path:
            try:
                img = self._load(path)
                self._crossfade_to(img)
                if self.is_primary:
                    colors = dominant_colors(img)
                    if colors:
                        boosted = saturate(colors[0], self.cfg.get("led_saturationboost", 1.4))
                        self.rgb.push(boosted)
            except Exception:
                log.exception("Could not load/show %s", path)
        else:
            log.warning("No wallpaper images found in %s - has mtg_wallpapers.py been run yet?",
                        wallpaper_dir(self.cfg))
        interval_ms = max(1, int(self.cfg.get("interval_seconds", 60))) * 1000
        self.win.after(interval_ms, self.tick)


def watch_config(apply_cfg, poll_seconds=5):
    last_mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.exists() else None
    while True:
        time.sleep(poll_seconds)
        if not CONFIG_PATH.exists():
            continue
        mtime = CONFIG_PATH.stat().st_mtime
        if last_mtime is not None and mtime != last_mtime:
            log.info("%s changed - reapplying settings", CONFIG_PATH.name)
            apply_cfg(read_config())
        last_mtime = mtime


def main():
    import tkinter as tk

    if not CONFIG_PATH.exists():
        log.info("No %s found - copy host_config.example.json to %s and edit it, "
                  "or the built-in defaults are used.", CONFIG_PATH.name, CONFIG_PATH.name)

    cfg = read_config()
    rgb = rgb_sync.RgbSync()
    monitors = list_monitors()
    log.info("Detected %d monitor(s): %s", len(monitors), monitors)

    # The real Tk root never shows anything itself - it just owns the
    # event loop that every MonitorWindow (a Toplevel) schedules its
    # after() callbacks through.
    root = tk.Tk()
    root.withdraw()

    windows = [MonitorWindow(root, i, m, cfg, rgb) for i, m in enumerate(monitors)]

    def shutdown():
        rgb.set_enabled(False)
        for w in windows:
            try:
                w.win.destroy()
            except Exception:
                pass
        try:
            root.quit()
        except Exception:
            pass

    # Always release the RGB devices on the way out, however the process
    # ends - belt-and-suspenders alongside the signal handler below.
    atexit.register(lambda: rgb.set_enabled(False))

    def handle_signal(signum, frame):
        log.info("Received signal %s - shutting down", signum)
        shutdown()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    # Tkinter's mainloop() blocks in a C call and only lets Python's
    # signal handler run when some Python bytecode actually executes -
    # with a 60s interval between ticks, Ctrl-C could sit ignored for
    # up to a minute and need several presses. This cheap, frequent
    # no-op callback is what lets a single Ctrl-C take effect promptly.
    def heartbeat():
        root.after(150, heartbeat)

    heartbeat()

    def apply_cfg(new_cfg):
        for w in windows:
            w.cfg = new_cfg
        rgb.set_enabled(new_cfg.get("rgb_override_enabled", False))

    rgb.set_enabled(cfg.get("rgb_override_enabled", False))

    titles_and_monitors = [(w.title, w.monitor) for w in windows]
    root.after(300, lambda: pin_all_to_desktop(titles_and_monitors))
    for w in windows:
        w.win.after(500, w.tick)

    threading.Thread(target=watch_config, args=(apply_cfg,), daemon=True, name="watch_config").start()

    try:
        root.mainloop()
    finally:
        rgb.set_enabled(False)


if __name__ == "__main__":
    main()
