"""Razer Chroma Broadcast: the lighting Synapse is showing right now.

Synapse streams its current lighting as five representative colors to
apps registered for Chroma Broadcast (how the Hue, Nanoleaf and partner
RGB integrations follow Chroma). Wallwalker uses it so the devices it
drives through OpenRGB can follow your Razer gear whenever it isn't
syncing card colors: with sync off they match Synapse's effect, and while
a Chroma game has focus they follow the game.

Broadcast goes through Razer's RzChromaBroadcastAPI64.dll (installed with
Synapse's Chroma Connect module), not the REST API. Windows only; every
failure is logged and leaves follow mode off, so the devices just go dark
as before.
"""

import ctypes
import logging
import os
import sys
import threading
import time

log = logging.getLogger("rgb_sync")

BROADCAST_EFFECT = 1
BROADCAST_STATUS = 2
LIVE = 1
NOT_LIVE = 2

DLL_NAMES = ("RzChromaBroadcastAPI64.dll", "RzChromaBroadcastAPI.dll") if sys.maxsize > 2**32 \
    else ("RzChromaBroadcastAPI.dll",)
DLL_DIRS = (None,  # the normal search path (System32, where Synapse installs it)
            r"C:\Program Files\Razer Chroma SDK\bin",
            r"C:\Program Files (x86)\Razer Chroma SDK\bin")

# Razer's own IDs for developer testing, from the Chroma Broadcast SDK
# headers. Wallwalker has no Razer-issued ID; these are the ones meant for
# apps under development. Tried in order until Synapse accepts one.
APP_IDS = (
    ("8FB61199-44F5-4C53-A706-747373A21796", "Chroma Broadcast Sample Application"),
    ("9DD054C8-2956-4296-B2FF-023DA9E6F0F9", "Chroma Broadcast Test Application 01"),
)


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, text):
        h = text.replace("-", "")
        g = cls(int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16))
        for i in range(8):
            g.Data4[i] = int(h[16 + 2 * i:18 + 2 * i], 16)
        return g


class Effect(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("CL1", ctypes.c_uint32), ("CL2", ctypes.c_uint32), ("CL3", ctypes.c_uint32),
                ("CL4", ctypes.c_uint32), ("CL5", ctypes.c_uint32), ("IsAppSpecific", ctypes.c_int32)]


# RzErrors.h codes seen from Init
RZRESULT_SUCCESS = 0
RZRESULT_ALREADY_INITIALIZED = 1247
RZRESULT_RESOURCE_DISABLED = 4309   # accepted, but switched off in Synapse's Connect list

CALLBACK = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_ubyte, ctypes.c_void_p)


def rzcolor_to_rgb(c):
    """RZCOLOR: 1st byte red, 2nd green, 3rd blue."""
    return (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)


def pick_color(colors):
    """One color for devices that take a single color: the first of the
    five, or the average of the non-black ones when the first is black."""
    rgbs = [rzcolor_to_rgb(c) for c in colors]
    if any(rgbs[0]):
        return rgbs[0]
    lit = [c for c in rgbs if any(c)]
    if not lit:
        return (0, 0, 0)
    return tuple(sum(c[i] for c in lit) // len(lit) for i in range(3))


def effect_colors(data_ptr):
    eff = Effect.from_address(data_ptr)
    return [eff.CL1, eff.CL2, eff.CL3, eff.CL4, eff.CL5]


class ChromaBroadcast:
    """Calls on_color(rgb) when Synapse's lighting changes and
    on_live(bool) when broadcasting starts or stops. Both run on Synapse's
    callback thread: keep them quick."""

    def __init__(self, on_color, on_live):
        self.on_color = on_color
        self.on_live = on_live
        self.dll = None
        self.live = False
        self.status = "off"
        self._callback = CALLBACK(self._handle)   # kept referenced: the DLL holds a raw pointer to it
        self._logged_first = False

    def _load(self):
        if sys.platform != "win32":
            return None
        for folder in DLL_DIRS:
            for name in DLL_NAMES:
                path = name if folder is None else os.path.join(folder, name)
                if folder is not None and not os.path.exists(path):
                    continue
                try:
                    return ctypes.CDLL(path)
                except OSError:
                    continue
        return None

    def start(self):
        dll = self._load()
        if dll is None:
            self.status = "Chroma Broadcast not installed"
            log.info("Razer follow: RzChromaBroadcastAPI isn't installed (it comes with Synapse's Chroma "
                     "Connect module) - OpenRGB devices go dark when sync is off")
            return False
        try:
            dll.Init.argtypes = [GUID]
            dll.Init.restype = ctypes.c_long
            dll.RegisterEventNotification.argtypes = [CALLBACK]
            dll.RegisterEventNotification.restype = ctypes.c_long
        except AttributeError as exc:
            self.status = "Chroma Broadcast API incomplete"
            log.warning("Razer follow: the Chroma Broadcast DLL lacks %s", exc)
            return False
        accepted = None
        disabled = False
        for app_id, label in APP_IDS:
            try:
                result = dll.Init(GUID.parse(app_id))
            except Exception as exc:
                log.warning("Razer follow: Init failed (%s)", exc)
                result = None
            log.info("Razer follow: Chroma Broadcast Init as %s -> %s", label, result)
            if result in (RZRESULT_SUCCESS, RZRESULT_ALREADY_INITIALIZED):
                accepted = label
                break
            if result == RZRESULT_RESOURCE_DISABLED:
                # Seen with these developer IDs on Synapse 4: the app never
                # shows in the Chroma Connect list (so there's no toggle to
                # turn on), and RegisterEventNotification then blocks
                # forever. Broadcast needs an app ID Razer has registered.
                log.info("Razer follow: Synapse has Chroma Broadcast disabled for %s", label)
            try:
                dll.UnInit()   # a failed Init can still leave the DLL initialized
            except Exception:
                pass
            continue
        if accepted is None:
            self.status = "Synapse refused Chroma Broadcast"
            log.warning("Razer follow: Synapse didn't accept Wallwalker for Chroma Broadcast (it needs an app ID "
                        "registered with Razer) - OpenRGB devices go dark when sync is off")
            return False
        result = dll.RegisterEventNotification(self._callback)
        if result != 0:
            self.status = f"Chroma Broadcast registration failed ({result})"
            log.warning("Razer follow: RegisterEventNotification -> %s", result)
            try:
                dll.UnInit()
            except Exception:
                pass
            return False
        self.dll = dll
        if disabled:
            self.status = "switched off in Synapse (Connect)"
            log.warning("Razer follow: listening, but Synapse has Chroma Broadcast switched off for %r - turn it on "
                        "in Synapse > Connect (Chroma Connect apps) to have OpenRGB devices follow Razer", accepted)
        else:
            self.status = "waiting for Synapse"
            log.info("Razer follow: listening to Chroma Broadcast (as %s)", accepted)
        return True

    def _handle(self, kind, data):
        try:
            if kind == BROADCAST_STATUS:
                live = (data or 0) == LIVE
                log.info("Razer follow: Chroma Broadcast %s", "live" if live else "not live")
                self.live = live
                self.status = "live" if live else "not live"
                self.on_live(live)
            elif kind == BROADCAST_EFFECT and data:
                colors = effect_colors(data)
                if not self._logged_first:
                    log.info("Razer follow: first broadcast colors %s", ["%06x" % c for c in colors])
                    self._logged_first = True
                if not self.live:
                    # Some Synapse versions send colors without a LIVE status first.
                    self.live = True
                    self.status = "live"
                    self.on_live(True)
                self.on_color(pick_color(colors))
        except Exception:
            log.exception("Razer follow: broadcast callback failed")
        return 0

    def stop(self):
        dll, self.dll = self.dll, None
        if dll is None:
            return
        for fn in ("UnRegisterEventNotification", "UnInit"):
            try:
                getattr(dll, fn)()
            except Exception:
                pass
        self.live = False
        self.status = "off"


class Follower:
    """Pushes the latest broadcast color to a sink at most `fps` times a
    second, from its own thread (broadcasts can arrive far faster during
    animations, and OpenRGB pushes are network calls)."""

    def __init__(self, sink, fps=20):
        self.sink = sink
        self.interval = 1.0 / fps
        self._latest = None
        self._sent = None
        self._event = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    def offer(self, rgb):
        self._latest = rgb
        self._event.set()

    def resend(self):
        """Push the latest color again (e.g. right after devices are claimed)."""
        self._sent = None
        self._event.set()

    def start(self):
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="razer_follow")
        self._thread.start()

    def _loop(self):
        while not self._stop.is_set():
            self._event.wait(1.0)
            self._event.clear()
            rgb = self._latest
            if rgb is not None and rgb != self._sent:
                try:
                    if self.sink(rgb):
                        self._sent = rgb
                except Exception:
                    log.debug("Razer follow push failed", exc_info=True)
                time.sleep(self.interval)

    def stop(self):
        self._stop.set()
        self._event.set()
        self._thread = None
