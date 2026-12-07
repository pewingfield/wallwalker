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
  - On Windows, pins the window behind the desktop icons via the same
    Progman/WorkerW trick used before, just applied to a Tkinter window.

index.html + serve_wallpapers.py are kept only for the legacy Wallpaper
Engine path (see README) - this script doesn't use either, and OpenRGB/
Chroma RGB sync (rgb_sync.py) currently only runs through this path; the
WE path still only has WE's own (partial) LED plugin.

GUI parts (tkinter/ImageTk) are imported lazily, inside the functions
that need them, specifically so the pure logic below (reading config,
picking the next image, sampling colors, the saturation math) stays
importable and unit-testable on a machine/sandbox with no display.
"""
import json
import logging
import random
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
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text()))
        except Exception as exc:
            log.warning("Could not parse %s: %s", CONFIG_PATH.name, exc)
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


def pin_to_desktop(window_title):
    """Windows-only: the Progman/WorkerW trick, unchanged from the
    pywebview version of this file - see that commit's message for the
    full explanation. Just applied here to a Tkinter window's hwnd."""
    if sys.platform != "win32":
        log.info("Not on Windows - skipping desktop pinning; running as a normal window.")
        return

    import ctypes

    user32 = ctypes.windll.user32
    progman = user32.FindWindowW("Progman", None)
    user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0x0, 1000, None)

    worker = [None]

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum_windows_callback(hwnd, lparam):
        p = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if p:
            worker[0] = user32.FindWindowExW(None, hwnd, "WorkerW", None)
        return True

    user32.EnumWindows(enum_windows_callback, 0)

    if not worker[0]:
        log.warning("Could not find a WorkerW window - leaving as a normal window.")
        return

    hwnd = user32.FindWindowW(None, window_title)
    if not hwnd:
        log.warning("Could not find our own window handle - leaving as a normal window.")
        return

    user32.SetParent(hwnd, worker[0])


class Slideshow:
    """Owns the Tkinter window's single image Label and the crossfade
    animation. GUI-only - the logic it calls out to (list_images,
    pick_next, dominant_colors, saturate) is all plain-Python above and
    testable without a display."""

    def __init__(self, root, cfg, rgb):
        import tkinter as tk

        self.root = root
        self.cfg = cfg
        self.rgb = rgb
        self.recent = []
        self.current_img = None
        self.screen_size = (root.winfo_screenwidth(), root.winfo_screenheight())
        self.label = tk.Label(root, bd=0, highlightthickness=0, bg="black")
        self.label.pack(fill="both", expand=True)
        self.rgb.set_enabled(cfg.get("rgb_override_enabled", False))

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
            self.root.after(delay, step, i + 1)

        step()

    def tick(self):
        files = list_images(wallpaper_dir(self.cfg))
        path = pick_next(files, self.recent, self.cfg.get("shuffle", True))
        if path:
            try:
                img = self._load(path)
                self._crossfade_to(img)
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
        self.root.after(interval_ms, self.tick)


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

    root = tk.Tk()
    root.title(WINDOW_TITLE)
    root.overrideredirect(True)
    root.geometry(f"{root.winfo_screenwidth()}x{root.winfo_screenheight()}+0+0")
    root.configure(bg="black")

    slideshow = Slideshow(root, cfg, rgb)

    def apply_cfg(new_cfg):
        slideshow.cfg = new_cfg
        rgb.set_enabled(new_cfg.get("rgb_override_enabled", False))

    def on_close():
        rgb.set_enabled(False)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.after(200, lambda: pin_to_desktop(WINDOW_TITLE))
    root.after(500, slideshow.tick)
    threading.Thread(target=watch_config, args=(apply_cfg,), daemon=True, name="watch_config").start()

    try:
        root.mainloop()
    finally:
        rgb.set_enabled(False)


if __name__ == "__main__":
    main()
