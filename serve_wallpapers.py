#!/usr/bin/env python3
"""
Tiny localhost HTTP server that serves the MTG wallpaper folder. Used by
the Wallpaper Engine slideshow wallpaper because Wallpaper Engine's CEF
blocks <script src=file://...> on most builds.

Loopback-only, no auth. Bind exits cleanly if another instance is
already running.
"""

import os
import socket
import sys
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------

# Folder to serve. Override with MTG_WALLPAPER_DIR env var.
WALLPAPER_DIR = Path(os.environ.get(
    "MTG_WALLPAPER_DIR", r"C:\MTGWallpapers"
)) / "wallpapers"

# Port the WE wallpaper fetches from. Change here AND in the WE
# wallpaper's "server_url" property if you customize.
PORT = 8765

# Adjacent port used purely as a single-instance mutex.
LOCK_PORT = PORT + 1

# Bind only to loopback so this never accepts connections from the
# network.
BIND_HOST = "127.0.0.1"

# ----------------------------------------------------------------------

_LOCK_SOCKET = None  # keep alive for the process lifetime


def acquire_lock():
    global _LOCK_SOCKET
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((BIND_HOST, LOCK_PORT))
        s.listen(1)
        _LOCK_SOCKET = s
        return True
    except OSError:
        return False


class QuietHandler(SimpleHTTPRequestHandler):
    """SimpleHTTPRequestHandler with the access log silenced and a couple
    of headers set so the WE wallpaper can fetch and cache cleanly."""

    def log_message(self, *args, **kwargs):
        return  # suppress per-request console spam

    def end_headers(self):
        # Permissive CORS - we're loopback-only so this can't leak.
        self.send_header("Access-Control-Allow-Origin", "*")
        # 5 minutes is fine; manifest.js cache-busts itself with ?t=...
        self.send_header("Cache-Control", "public, max-age=300")
        super().end_headers()


def main():
    if not acquire_lock():
        print(f"Another serve_wallpapers.py is already running on port {LOCK_PORT}. Exiting.")
        sys.exit(0)

    if not WALLPAPER_DIR.exists():
        print(f"Wallpaper folder does not exist: {WALLPAPER_DIR}")
        print("Run mtg_wallpapers.py first to populate it.")
        sys.exit(1)

    handler = partial(QuietHandler, directory=str(WALLPAPER_DIR))
    server = HTTPServer((BIND_HOST, PORT), handler)
    print(f"Serving {WALLPAPER_DIR} at http://{BIND_HOST}:{PORT}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Interrupted.")


if __name__ == "__main__":
    main()
