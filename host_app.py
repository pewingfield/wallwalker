#!/usr/bin/env python3
"""
Standalone desktop host for the MTG wallpaper slideshow - replaces
Wallpaper Engine (phase 2 of decoupling from it; see the project README).

What this does, in order:
  1. Starts serve_wallpapers.py's HTTP server in a background thread
     (same process, so one scheduled task covers what used to be two -
     the WE wallpaper itself plus the separate "server" task).
  2. Opens index.html in a native webview window (Edge WebView2 on
     Windows via pywebview).
  3. On Windows, reparents that window behind the desktop icons using
     the Progman/WorkerW trick, so it behaves like an actual wallpaper
     instead of a floating window. This is the same approach other
     "animated wallpaper" tools use (e.g. Lively Wallpaper); see
     https://www.codeproject.com/Articles/856020 for the technique.
  4. Watches host_config.json and reloads the page when it changes, so
     settings edits apply without restarting the host.

Non-Windows: runs as an ordinary window (no desktop-reparenting API to
hook into) - fine for development/preview, not a real wallpaper.
"""
import sys
import threading
import time
from pathlib import Path

import webview

import serve_wallpapers

HERE = Path(__file__).resolve().parent
INDEX_HTML = HERE / "index.html"
CONFIG_PATH = HERE / "host_config.json"
WINDOW_TITLE = "MTG Wallpaper Host"


def start_server_thread():
    t = threading.Thread(target=serve_wallpapers.main, daemon=True, name="serve_wallpapers")
    t.start()


def pin_to_desktop(window_title):
    """Windows-only. See module docstring for what this does and why."""
    if sys.platform != "win32":
        print("Not on Windows - skipping desktop pinning; running as a normal window.")
        return

    import ctypes

    user32 = ctypes.windll.user32
    progman = user32.FindWindowW("Progman", None)

    # Ask Progman to spawn a WorkerW behind the desktop icons. The reply
    # itself is unused - this message is just the documented (if
    # undocumented-by-Microsoft) trigger for it to appear.
    user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0x0, 1000, None)

    worker = [None]

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def enum_windows_callback(hwnd, lparam):
        # The WorkerW we want is a sibling of the one holding
        # SHELLDLL_DefView (the desktop icons), not just any WorkerW -
        # there can be more than one.
        p = user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
        if p:
            worker[0] = user32.FindWindowExW(None, hwnd, "WorkerW", None)
        return True

    user32.EnumWindows(enum_windows_callback, 0)

    if not worker[0]:
        print("Could not find a WorkerW window - leaving as a normal window.")
        return

    hwnd = user32.FindWindowW(None, window_title)
    if not hwnd:
        print("Could not find our own window handle - leaving as a normal window.")
        return

    user32.SetParent(hwnd, worker[0])


def watch_config(window, poll_seconds=5):
    """Reload the page whenever host_config.json changes, mirroring the
    old WE workflow where a settings change took effect live."""
    last_mtime = CONFIG_PATH.stat().st_mtime if CONFIG_PATH.exists() else None
    while True:
        time.sleep(poll_seconds)
        if not CONFIG_PATH.exists():
            continue
        mtime = CONFIG_PATH.stat().st_mtime
        if last_mtime is not None and mtime != last_mtime:
            window.evaluate_js("location.reload()")
        last_mtime = mtime


def main():
    if not CONFIG_PATH.exists():
        print(f"No {CONFIG_PATH.name} found - copy host_config.example.json to "
              f"{CONFIG_PATH.name} and edit it, or defaults baked into index.html are used.")

    start_server_thread()

    window = webview.create_window(
        WINDOW_TITLE,
        url=INDEX_HTML.as_uri(),
        width=1920,
        height=1080,
        frameless=True,
        easy_drag=False,
        on_top=False,
    )

    def after_start():
        pin_to_desktop(WINDOW_TITLE)
        threading.Thread(target=watch_config, args=(window,), daemon=True, name="watch_config").start()

    webview.start(after_start, gui="edgechromium" if sys.platform == "win32" else None)


if __name__ == "__main__":
    main()
