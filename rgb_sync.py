"""
Direct RGB device sync - OpenRGB (Corsair/Lian Li fans, RAM, case
controllers) + the Razer Chroma SDK (keyboard/mouse/peripherals),
with both behind one ON/OFF toggle.

Why two backends instead of pushing everything through one: OpenRGB's own
Razer device support is partial and fights with Razer Synapse for
ownership of the same hardware if both try to drive it at once. Keeping
Razer on its own SDK path means Synapse stays the sole owner of Razer
hardware whenever this is OFF - which is the normal, default state, since
Razer is meant to stay in charge of day-to-day personal lighting - and
this module only takes over when explicitly toggled on.

Ownership model, the important part: start() actively CLAIMS both
backends (OpenRGB devices switched to "Direct" mode; a Razer Chroma SDK
session opened), push(rgb) sends one update to whichever backends are
currently live, and stop() releases both - OpenRGB devices restored to
whatever mode they were in before start() touched them, and the Razer
session explicitly closed so Synapse resumes immediately rather than
waiting out a heartbeat timeout. stop() is always safe to call, even if
start() only partly succeeded (e.g. OpenRGB running but Synapse isn't) -
never leaves a device half-claimed.
"""
import copy
import json
import logging
import threading
import time
import urllib.request

log = logging.getLogger("rgb_sync")

try:
    from openrgb import OpenRGBClient
    from openrgb.utils import DeviceType, RGBColor
    _HAS_OPENRGB = True
except ImportError:
    _HAS_OPENRGB = False
    DeviceType = None


def is_razer(device):
    vendor = getattr(getattr(device, "metadata", None), "vendor", "") or ""
    return "razer" in vendor.lower() or device.name.lower().startswith("razer")


def size_unconfigured_zones(device, default_size):
    """Gives every resizable (addressable) zone that's still at 0 LEDs a
    size, so it actually receives color. OpenRGB can't detect how many
    LEDs hang off an addressable header (MSI JRAINBOW, ASUS ADD_GEN2...)
    and a zone left at 0 gets no data - which is exactly how fans and an
    AIO on those headers stay dark while the rest of the board works.
    Oversizing is harmless for a single solid color (extra data goes
    nowhere); zones the user already sized are left alone. Returns
    [(zone name, size)] for what it changed."""
    if not default_size:
        return []
    limits = getattr(getattr(device, "data", None), "zones", None) or []
    changed = []
    for zone, zdata in zip(getattr(device, "zones", []), limits):
        lo, hi = getattr(zdata, "leds_min", 0), getattr(zdata, "leds_max", 0)
        if hi > lo and len(zone.leds) == 0:
            size = max(lo, min(int(default_size), hi))
            zone.resize(size)
            changed.append((zone.name, size))
    return changed


def choose_mode(device, overrides=None):
    """Which OpenRGB mode to drive a device in, given we only ever send one
    solid color. Returns a lower-case mode name, or None to skip.

    Direct (per-LED software control) is OpenRGB's mode for this and works
    for most controllers - RAM included. Motherboards prefer Static:
    their addressable headers (MSI JRAINBOW and friends) depend on
    user-entered LED counts and are where Direct mode most often blanks
    LEDs instead of lighting them, while Static just lights every LED one
    color - exactly what's wanted here. overrides ({device name: mode}, from
    host_config.json "openrgb_modes") wins when the named mode exists."""
    names = {m.name.lower() for m in device.modes}
    wanted = (overrides or {}).get(device.name)
    if wanted and wanted.lower() in names:
        return wanted.lower()
    is_board = DeviceType is not None and getattr(device, "type", None) == DeviceType.MOTHERBOARD
    for mode in (("static", "direct") if is_board else ("direct", "static")):
        if mode in names:
            return mode
    return None

RAZER_CHROMA_BASE = "http://localhost:54235"


class OpenRGBBackend:
    """Talks to OpenRGB's SDK server (default port 6742) and controls every
    device OpenRGB detects - in practice the Corsair / Lian Li fan, RAM and
    case controllers.

    launcher: optional callable that tries to start OpenRGB (wallwalker
    passes one that runs the "MTG Wallpapers OpenRGB" scheduled task from
    setup-openrgb.ps1) and returns whether it launched anything. Used
    only when nothing is listening yet.

    status: a short human-readable state for the tray menu."""

    STATUS_NOT_SET_UP = "not set up"

    def __init__(self, host="127.0.0.1", port=6742, launcher=None, launch_timeout=30, detect_timeout=20):
        self.host = host
        self.port = port
        self.launcher = launcher
        self.launch_timeout = launch_timeout
        self.detect_timeout = detect_timeout
        self.client = None
        self._saved_modes = {}
        self.status = "off"
        self.exclude = None        # predicate(device) -> True to leave a device alone (set by RgbSync)
        self.mode_overrides = {}   # {device name: mode}, see choose_mode
        # OpenRGB profile loaded on release, if it exists - see stop().
        self.off_profile = "MTG Wallpapers Off"
        # With no off_profile in the running OpenRGB: "off" turns the claimed
        # lights off; "restore" puts back what OpenRGB read at claim time.
        self.release_without_profile = "off"
        self.default_zone_size = 60  # see size_unconfigured_zones; 0 disables
        self._saved_colors = {}
        self._retry_stop = threading.Event()
        self._retry_thread = None
        self._targets = {}          # device id -> the mode start() set
        self._mode_set_at = 0.0

    def _connect(self):
        return OpenRGBClient(address=self.host, port=self.port, name="Wallwalker")

    def _connect_or_launch(self):
        try:
            return self._connect()
        except Exception as exc:
            first_error = exc
        if not self.launcher or not self.launcher():
            self.status = self.STATUS_NOT_SET_UP
            log.warning("OpenRGB isn't running (%s) and couldn't be started - run setup-openrgb.ps1 "
                        "(tray: Set up OpenRGB...) for fan/RAM/motherboard sync", first_error)
            return None
        deadline = time.monotonic() + self.launch_timeout
        while time.monotonic() < deadline:
            time.sleep(1)
            try:
                return self._connect()
            except Exception:
                continue
        self.status = "not responding"
        log.warning("Started OpenRGB but its SDK server didn't answer within %ds", self.launch_timeout)
        return None

    def _wait_for_devices(self):
        """OpenRGB's SDK server accepts connections before its device scan
        finishes (the first scan after launch can take a while), so a
        fresh connection can see zero or only some devices. Re-read the
        list until it holds steady."""
        deadline = time.monotonic() + self.detect_timeout
        last, steady = -1, 0
        while time.monotonic() < deadline:
            try:
                self.client.update()
            except Exception as exc:
                log.debug("OpenRGB update failed: %s", exc)
                return
            count = len(self.client.devices)
            steady = steady + 1 if (count == last and count > 0) else 0
            if steady >= 2:
                return
            last = count
            time.sleep(1)

    def start(self):
        if not _HAS_OPENRGB:
            self.status = "openrgb-python missing"
            log.warning("openrgb-python not installed - skipping OpenRGB backend "
                        "(pip install -r requirements-host.txt)")
            return False
        if self.client is not None:   # a retry after a start that claimed nothing
            try:
                self.client.disconnect()
            except Exception:
                pass
            self.client = None
        self.client = self._connect_or_launch()
        if self.client is None:
            return False
        self._wait_for_devices()

        claimed = 0
        skipped = []
        for device in self.client.devices:
            if self.exclude and self.exclude(device):
                skipped.append(device.name)
                continue
            try:
                resized = size_unconfigured_zones(device, self.default_zone_size)
                for zone_name, size in resized:
                    log.info("OpenRGB: %s zone %s had 0 LEDs - sized to %d so it gets color",
                             device.name, zone_name, size)
                if resized:
                    # Zone.resize() refreshes only the zone; the device keeps
                    # its old LED list, and set_color() sends one color per
                    # LED in that list - so without this the resized zones
                    # still got nothing (what kept the fans on their last color).
                    device.update()
                    log.info("OpenRGB: %s now has %d LEDs", device.name, len(device.leds))
            except Exception as exc:
                log.warning("OpenRGB: couldn't size zones on %s: %s", device.name, exc)
            target = choose_mode(device, self.mode_overrides)
            if target is None:
                log.warning("OpenRGB: %s has no Direct or Static mode - leaving it alone", device.name)
                continue
            try:
                # The whole mode (with its own colors, for mode-specific
                # modes) plus the per-LED colors - restoring only the mode
                # index brings a Static mode back with default colors.
                self._saved_modes[device.id] = copy.deepcopy(device.modes[device.active_mode])
                self._saved_colors[device.id] = list(device.colors)
                device.set_mode(target)
                self._targets[device.id] = target
                claimed += 1
            except Exception as exc:
                self._saved_modes.pop(device.id, None)
                self._saved_colors.pop(device.id, None)
                log.warning("OpenRGB: could not switch %s to %s mode: %s", device.name, target, exc)
                continue
            log.info("OpenRGB: %s -> %s mode", device.name, target)
            if not self._zones_logged.get(device.name):
                # Once per device and run: which zones/headers it has and how
                # many LEDs each - a header OpenRGB sizes at 0 LEDs (common
                # for ARGB fan/cooler headers) never shows a color.
                self._zones_logged[device.name] = True
                try:
                    zones = ", ".join(f"{z.name} ({len(z.leds)} LED{'s' if len(z.leds) != 1 else ''})"
                                      for z in getattr(device, "zones", []) or [])
                    log.info("OpenRGB: %s zones: %s", device.name, zones or "none listed")
                except Exception:
                    pass
        self._mode_set_at = time.monotonic()
        log.info("OpenRGB: claimed %d of %d device(s)%s", claimed, len(self.client.devices),
                 f"; left to Synapse: {', '.join(skipped)}" if skipped else "")
        self.status = f"{claimed} device{'s' if claimed != 1 else ''}"
        return claimed > 0

    RETRY_DELAYS = (5, 15, 30, 60, 120, 300)   # then every 5 minutes
    # Vendor apps that start after us at logon (MSI Center, iCUE, ...) can
    # switch a device back to their own effect; the colors we push then go
    # nowhere. Re-apply our mode this often while sync is on.
    REASSERT_SECONDS = 60

    def retry_in_background(self):
        """Keep trying start() until OpenRGB answers: it may come up after
        us at logon, or be closed/crash while sync is on. Gives up only if
        OpenRGB isn't set up at all, or stop() is called."""
        if self._retry_thread and self._retry_thread.is_alive():
            return
        self._retry_stop.clear()

        def loop():
            attempt = 0
            while not self._retry_stop.wait(self.RETRY_DELAYS[min(attempt, len(self.RETRY_DELAYS) - 1)]):
                attempt += 1
                try:
                    if self.start():
                        if self._retry_stop.is_set():   # sync was turned off meanwhile
                            self.stop()
                            return
                        log.info("OpenRGB: reconnected")
                        # Put back what the devices were showing: claiming
                        # them again resets their mode, and nothing else
                        # re-sends a color while matching Synapse or
                        # between cards.
                        if self._last_pushed is not None:
                            self._in_retry = True
                            try:
                                self.push(self._last_pushed)
                            finally:
                                self._in_retry = False
                        if self.client is not None:
                            return
                        # That push lost the connection again: this thread
                        # keeps trying (a new one can't start while it runs).
                        attempt = 0
                        continue
                except Exception:
                    log.debug("OpenRGB: reconnect attempt failed", exc_info=True)
                if self.status == self.STATUS_NOT_SET_UP:
                    return

        self._retry_thread = threading.Thread(target=loop, daemon=True, name="openrgb-retry")
        self._retry_thread.start()

    def _lost(self, exc):
        log.warning("OpenRGB: lost the connection (%s) - reconnecting in the background", exc)
        try:
            self.client.disconnect()
        except Exception:
            pass
        self.client = None
        self._saved_modes = {}
        self._saved_colors = {}
        self._targets = {}
        self.status = "reconnecting"
        if not getattr(self, "_in_retry", False):
            self.retry_in_background()

    _last_pushed = None
    _zones_logged = {}

    def push(self, rgb):
        self._last_pushed = tuple(rgb)
        client = self.client
        if not client:
            return
        color = RGBColor(*rgb)
        tried = failed = 0
        last_exc = None
        reassert = time.monotonic() - self._mode_set_at >= self.REASSERT_SECONDS
        if reassert:
            self._mode_set_at = time.monotonic()
        for device in client.devices:
            if device.id not in self._saved_modes:
                continue  # not claimed in start()
            tried += 1
            try:
                if reassert and device.id in self._targets:
                    device.set_mode(self._targets[device.id])
                device.set_color(color)
            except Exception as exc:
                failed += 1
                last_exc = exc
                log.debug("OpenRGB push failed for %s: %s", device.name, exc)
        if tried and failed == tried:
            # Nothing took the color: OpenRGB closed or crashed.
            self._lost(last_exc)

    def _load_off_profile(self):
        """True if an OpenRGB profile named off_profile is listed and loaded.
        This is the reliable way to hand lighting back: OpenRGB can only
        restore what it read from each device at claim time, and many
        controllers don't report the effect their vendor software (MSI
        Center, iCUE, ...) set - restoring that read-back state is what
        turned the case lights off and the RAM white on the first try.

        OpenRGB 1.x started as a headless --server (how the on-demand task
        runs it) can list no profiles at all even though the file is in its
        profiles folder: the OpenRGB that answers may be a different
        instance (e.g. the OpenRGB 1.1 service, which keeps its own
        service_config folder). When the name isn't listed the caller turns
        the claimed lights off instead (see release_without_profile)."""
        if not self.off_profile:
            return False
        try:
            self.client.update_profiles()
            names = [getattr(p, "name", p) for p in (self.client.profiles or [])]
        except Exception as exc:
            log.debug("OpenRGB: couldn't list profiles: %s", exc)
            names = None
        if names is None or self.off_profile not in names:
            log.info("OpenRGB: %r isn't among the running OpenRGB's profiles (%s)",
                     self.off_profile, ", ".join(map(repr, names)) if names else "none listed")
            return False
        try:
            self.client.load_profile(self.off_profile)
            log.info("OpenRGB: loaded the %r profile", self.off_profile)
            return True
        except Exception as exc:
            log.warning("OpenRGB: couldn't load the %r profile: %s", self.off_profile, exc)
            return False

    def _restore_read_back(self):
        """Put each claimed device back in the mode and colors OpenRGB read
        from it at claim time. Unreliable: many controllers don't report the
        effect their vendor software set, so this can come back as a rainbow
        cycle or lights off. Only used with openrgb_release "restore"."""
        for device in self.client.devices:
            mode = self._saved_modes.get(device.id)
            if mode is None:
                continue
            try:
                device.set_mode(mode)
                colors = self._saved_colors.get(device.id)
                if colors and len(colors) == len(device.leds):
                    device.set_colors(colors)
            except Exception as exc:
                log.debug("OpenRGB restore failed for %s: %s", device.name, exc)

    def _lights_off(self):
        """Turn the claimed devices' lights off: a known, predictable result
        when there's no off profile, instead of whatever OpenRGB read back.
        Only the devices Wallwalker claimed are touched (never the ones left
        to Synapse): set to black in the direct/static mode sync used."""
        black = RGBColor(0, 0, 0)
        turned = 0
        for device in self.client.devices:
            if device.id not in self._targets:
                continue
            try:
                # Black in the mode sync was already using, not the device's
                # "Off" mode: switching an MSI board to Off and later back to
                # Static left it on its own spectrum cycle, ignoring colors.
                device.set_mode(self._targets[device.id])
                device.set_color(black)
                turned += 1
            except Exception as exc:
                log.debug("OpenRGB: couldn't turn off %s: %s", device.name, exc)
        log.info("OpenRGB: turned the lights off on %d device(s) (no %r profile in the running OpenRGB; "
                 "save one there to choose what they show instead)", turned, self.off_profile)

    def detach(self):
        """Let go without handing anything back: the devices keep showing
        the last color. For a restart (an update) - the next instance takes
        them over a few seconds later, so the lights don't flash."""
        self._retry_stop.set()
        if self.client:
            try:
                self.client.disconnect()
            except Exception:
                pass
        self.client = None
        self._saved_modes, self._saved_colors, self._targets = {}, {}, {}
        self.status = "off"

    def stop(self):
        self._retry_stop.set()
        if not self.client:
            self.status = "off"
            return
        if not self._load_off_profile():
            if self.release_without_profile == "restore":
                self._restore_read_back()
            else:
                self._lights_off()
        try:
            self.client.disconnect()
        except Exception:
            pass
        self.client = None
        self._saved_modes = {}
        self._saved_colors = {}
        self._targets = {}
        self.status = "off"
        log.info("OpenRGB: released devices")


class RazerChromaBackend:
    """Talks to the local Razer Chroma SDK REST service that Synapse 3's
    Chroma Connect exposes on localhost. Registering a session takes over
    Chroma effects on every Chroma-enabled device until the session is
    closed or its heartbeat lapses (about 1 second), at which point
    Synapse resumes control on its own - so even a hard crash of this
    process hands Razer back within a second or two, no extra
    bookkeeping required."""

    # Device endpoints a CHROMA_STATIC effect goes to. "chromalink" covers
    # third-party gear that joins Razer's ecosystem through Chroma Connect.
    ENDPOINTS = ("keyboard", "mouse", "mousepad", "headset", "keypad", "chromalink")

    APP_INFO = {
        "title": "Wallwalker",
        "description": "Ambient color sync from the MTG wallpaper slideshow",
        "author": {"name": "Phil Wingfield", "contact": "https://github.com/pewingfield/wallwalker"},
        "device_supported": list(ENDPOINTS),
        "category": "application",
    }

    # A freshly registered session ignores effects for a moment while
    # Synapse wires it up; pushes wait out this much time after start().
    SESSION_SETTLE_SECONDS = 1.5
    # ...but how long "a moment" is varies: Synapse has answered result 0 to
    # a push 1.5-2 s after open and still shown its default (or nothing)
    # until the next card a minute later. So the last color is sent again
    # this many seconds after each session opens.
    RESEND_AFTER_OPEN = (3, 6, 10, 20)

    def __init__(self, base_url=RAZER_CHROMA_BASE):
        self.base_url = base_url
        self.session_uri = None
        self._heartbeat_timer = None
        self._heartbeat_stop = threading.Event()
        self._ready_at = 0.0
        self._logged_results = False
        self._reopen_after = None   # set while a lost session waits to be reopened
        self._reconnecting = None   # the background reopen thread, while it runs
        self._last_effect = None    # the last static effect pushed, for resends
        # Where detach() leaves the live session's URI for the restarted
        # app to adopt (set by wallwalker; None disables the handoff).
        self.handoff_path = None
        self._opened_at = None
        self.status = "off"
        # How to hand Razer lighting back to Synapse on release:
        #   "delete"           - close the session (the documented way)
        #   "none_then_delete" - send CHROMA_NONE to every device first, then
        #                        close; for Synapse versions that keep showing
        #                        an app's last frame after it disconnects
        self.release = "delete"

    @staticmethod
    def _request(url, payload, method="POST"):
        data = json.dumps(payload).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(req, timeout=3) as resp:
            return json.loads(resp.read())

    HANDOFF_MAX_AGE = 30   # seconds; Synapse drops a session ~15 s after its last heartbeat anyway

    def _adopt_handoff(self):
        """Take over the session a restarting Wallwalker left behind. Opening
        a new one instead makes Synapse show its default lighting until the
        new session's colors take, which in practice is anywhere from a
        second to a minute; adopting keeps the card color on the whole time."""
        path = self.handoff_path
        if not path:
            return False
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return False
        try:
            path.unlink()
        except Exception:
            pass
        uri = data.get("uri")
        if not uri or time.time() - float(data.get("at", 0)) > self.HANDOFF_MAX_AGE:
            return False
        try:
            resp = self._request(f"{uri}/heartbeat", {}, method="PUT")
        except Exception as exc:
            log.info("Razer Chroma: the previous session is gone (%s) - opening a new one", exc)
            return False
        if not isinstance(resp, dict) or "tick" not in resp:
            log.info("Razer Chroma: the previous session didn't answer (%r) - opening a new one", resp)
            return False
        self.session_uri = uri
        self._opened_at = time.monotonic()
        self._ready_at = 0.0   # already live: no settle wait
        self._logged_results = False
        self._last_effect = data.get("effect") or self._last_effect
        self._start_heartbeat()
        self.status = "connected"
        log.info("Razer Chroma: took over the previous session at %s", uri)
        return True

    def start(self, quiet=False):
        if self._adopt_handoff():
            return True
        try:
            resp = self._request(f"{self.base_url}/razer/chromasdk", self.APP_INFO)
            self.session_uri = resp.get("uri")
        except Exception as exc:
            (log.debug if quiet else log.warning)(
                "Could not reach the Razer Chroma SDK service (%s) - "
                "is Synapse 3 running with Chroma Connect enabled?", exc)
            self.session_uri = None
            self.status = "Synapse not reachable"
            return False
        if self.session_uri:
            self._opened_at = time.monotonic()
            self._ready_at = self._opened_at + self.SESSION_SETTLE_SECONDS
            self._logged_results = False
            self._start_heartbeat()
            self.status = "connected"
            log.info("Razer Chroma: session opened at %s", self.session_uri)
        else:
            # Log exactly what came back - the error code is the only clue
            # to why (Chroma Connect off, the app disabled in Synapse's
            # Chroma Apps list, or a rejected field in APP_INFO).
            self.status = f"Synapse refused the session ({resp})"
            log.warning("Razer Chroma: Synapse refused the session: %r", resp)
        return bool(self.session_uri)

    def _start_heartbeat(self):
        """A dedicated loop with a stop Event. The previous self-rescheduling
        Timer could re-arm itself after stop() cancelled it (if a beat was
        mid-request at the time), keeping a released session alive."""
        self._heartbeat_stop.clear()
        uri = self.session_uri

        opened = self._opened_at or time.monotonic()
        resends = list(self.RESEND_AFTER_OPEN)

        def loop():
            misses = 0
            while not self._heartbeat_stop.wait(1.0):
                if uri != self.session_uri:
                    return   # a newer session has its own heartbeat
                try:
                    self._request(f"{uri}/heartbeat", {}, method="PUT")
                    misses = 0
                except Exception as exc:
                    misses += 1
                    log.debug("Razer heartbeat failed: %s", exc)
                    if misses >= self.HEARTBEAT_MISSES:
                        # Synapse's SDK service went away (it restarts its
                        # Chroma server after some games): reopen now rather
                        # than at the next card, up to a minute later.
                        log.warning("Razer Chroma: session lost (%s) - reopening", exc)
                        self._session_lost()
                        return
                if resends and time.monotonic() - opened >= resends[0]:
                    resends.pop(0)
                    self._resend(uri)

        self._heartbeat_timer = threading.Thread(target=loop, daemon=True, name="razer_heartbeat")
        self._heartbeat_timer.start()

    def _resend(self, uri):
        """Re-apply the last color on a session that just opened (see
        RESEND_AFTER_OPEN). Runs on the heartbeat thread."""
        effect = self._last_effect
        if not effect or uri != self.session_uri:
            return
        for endpoint in self.ENDPOINTS:
            try:
                self._request(f"{uri}/{endpoint}", effect, method="PUT")
            except Exception as exc:
                log.debug("Razer resend to %s failed: %s", endpoint, exc)

    REOPEN_SECONDS = 10
    HEARTBEAT_MISSES = 3        # consecutive failed heartbeats = session gone
    RECONNECT_EVERY = 3         # seconds between background reopen attempts
    RECONNECT_FOR = 300         # ...for this long, then the next push tries again

    def _session_lost(self):
        self._drop_session()
        self._reopen_after = time.monotonic()
        self.status = "reconnecting"
        self._reconnect_in_background()

    def _reconnect_in_background(self):
        """Reopen a lost session every few seconds until Synapse answers.
        The new session's heartbeat resends the last color (RESEND_AFTER_OPEN),
        so the card color comes back without waiting for the next card."""
        if self._reconnecting is not None and self._reconnecting.is_alive():
            return

        def run():
            deadline = time.monotonic() + self.RECONNECT_FOR
            try:
                while time.monotonic() < deadline:
                    time.sleep(self.RECONNECT_EVERY)
                    if self.session_uri or self._reopen_after is None:
                        return   # reopened elsewhere, or stopped/detached
                    if self.start(quiet=True):
                        self._reopen_after = None
                        return
            finally:
                self._reconnecting = None

        self._reconnecting = threading.Thread(target=run, daemon=True, name="razer_reconnect")
        self._reconnecting.start()

    def push(self, rgb):
        if not self.session_uri:
            # A session Synapse dropped (it restarted, or re-registered the
            # app) gets reopened - not left dead until RGB sync is toggled.
            if self._reopen_after is None or time.monotonic() < self._reopen_after:
                return
            if self._reconnecting is not None and self._reconnecting.is_alive():
                return   # the background reopen has it
            self._reopen_after = time.monotonic() + self.REOPEN_SECONDS
            if not self.start():
                return
            self._reopen_after = None
        wait = self._ready_at - time.monotonic()
        if wait > 0:
            time.sleep(wait)  # runs on wallwalker's RGB worker thread, never the UI thread
        r, g, b = rgb
        color = r | (g << 8) | (b << 16)  # Chroma packs color as 0x00BBGGRR
        effect = {"effect": "CHROMA_STATIC", "param": {"color": color}}
        self._last_effect = effect
        # PUT creates AND applies the effect. POST on these endpoints only
        # pre-creates one and returns its id without showing it, which is
        # why the earlier POST version could report success and change nothing.
        results = {}
        for endpoint in self.ENDPOINTS:
            try:
                results[endpoint] = self._request(f"{self.session_uri}/{endpoint}", effect, method="PUT")
            except Exception as exc:
                results[endpoint] = f"error: {exc}"
        if all(isinstance(v, str) and v.startswith("error:") for v in results.values()):
            # Nothing answered: the session is gone. Drop it and reopen on a
            # later push.
            log.warning("Razer Chroma: session lost (%s) - reopening", next(iter(results.values())))
            self._session_lost()
            return
        if not self._logged_results:
            # Once per session: Synapse's per-device answer. {"result": 0} is
            # success; anything else (e.g. device not connected / not
            # supported) is the clue when one class of device ignores sync.
            log.info("Razer Chroma: first push results: %s", results)
            self._logged_results = True

    def _drop_session(self):
        """Forget a dead session without trying to close it."""
        self._heartbeat_stop.set()
        self._heartbeat_timer = None
        self.session_uri = None

    def detach(self):
        """Stop the heartbeat but leave the session (and its colors) in
        place; Synapse drops it once the heartbeat lapses, by which time a
        restarted instance has its own. Avoids the lights going dark across
        a restart.

        The URI goes to handoff_path so the restarted app adopts this same
        session (see _adopt_handoff) instead of opening a new one."""
        if self.session_uri and self.handoff_path:
            try:
                self.handoff_path.write_text(json.dumps(
                    {"uri": self.session_uri, "at": time.time(), "effect": self._last_effect}), encoding="utf-8")
            except Exception as exc:
                log.debug("Razer handoff write failed: %s", exc)
        self._reopen_after = None
        self._heartbeat_stop.set()
        self._heartbeat_timer = None
        self.session_uri = None
        self.status = "off"

    def stop(self):
        self._reopen_after = None
        self._heartbeat_stop.set()
        if self._heartbeat_timer:
            self._heartbeat_timer.join(timeout=4)
            self._heartbeat_timer = None
        if self.session_uri:
            if self.release == "none_then_delete":
                for endpoint in self.ENDPOINTS:
                    try:
                        self._request(f"{self.session_uri}/{endpoint}", {"effect": "CHROMA_NONE"}, method="PUT")
                    except Exception as exc:
                        log.debug("Razer CHROMA_NONE failed for %s: %s", endpoint, exc)
            try:
                req = urllib.request.Request(self.session_uri, method="DELETE")
                with urllib.request.urlopen(req, timeout=3) as resp:
                    body = resp.read().decode(errors="replace")
                log.info("Razer Chroma: session closed (%s, release=%s): %s", resp.status, self.release, body)
            except Exception as exc:
                log.warning("Razer Chroma: closing the session failed (%s) - Synapse will drop it when "
                            "the heartbeat lapses", exc)
        self.session_uri = None
        self.status = "off"


class RgbSync:
    """The single ON/OFF toggle this whole module exists to provide.
    enabled=False (the default) never touches either backend - Synapse,
    iCUE, and L-Connect keep doing whatever they already do. enabled=True
    claims both backends and starts accepting push(rgb) calls; flipping
    back to False releases both cleanly, every time, even if only one
    backend was actually reachable."""

    RAZER_VIA = ("auto", "synapse", "openrgb")

    def __init__(self, openrgb_launcher=None, razer_via="auto"):
        self.openrgb = OpenRGBBackend(launcher=openrgb_launcher)
        self.razer = RazerChromaBackend()
        # Who drives Razer hardware while sync is on:
        #   auto    - Synapse's Chroma SDK if it grants a session, else OpenRGB
        #   synapse - Chroma SDK only; OpenRGB never touches Razer devices
        #   openrgb - OpenRGB only; no Chroma session is opened
        # Never both at once: OpenRGB writing to Razer devices while a
        # Chroma session also does is the fight this split exists to avoid.
        self.razer_via = razer_via
        self.enabled = False
        self.paused = False   # a fullscreen game has focus: OpenRGB devices handed back meanwhile
        self._lock = threading.Lock()
        # Follow Razer: while not syncing card colors (sync off, or a
        # fullscreen game in focus), the OpenRGB devices show the color
        # Synapse is broadcasting. See enable_follow.
        self.broadcast = None
        self.follower = None
        self.following = False
        self.openrgb_leave = []   # device-name fragments OpenRGB must not touch (config openrgb_leave)
        # Match Synapse: when not syncing and there's no live broadcast, show
        # the color your Razer devices are set to in Synapse (read from its
        # saved settings, see synapse_lighting). None disables it.
        self.synapse_reader = None
        # During a fullscreen game the Razer gear shows the game's effect,
        # which Wallwalker can't see: by default the OpenRGB devices go dark
        # then rather than sit on the Synapse color (openrgb_fullscreen).
        self.fullscreen_match = False
        self.follow_source = None   # "broadcast" or "synapse" while following
        self._synapse_rgb = None
        self._synapse_watch = None

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        with self._lock:
            if enabled == self.enabled:
                return self.enabled
            # Each backend call is isolated: one backend failing to
            # start or stop (Synapse not running, OpenRGB closed, a
            # transient socket error) must never stop the other backend
            # from being handled, and must never leave self.enabled out
            # of sync with reality - that's the "always safe to call,
            # never half-claimed" guarantee the class docstring makes.
            if enabled:
                if self.following:
                    # The devices are already claimed (following Razer):
                    # card colors take over from the next push.
                    self.following = False
                    self.openrgb.release_follow_claim = True
                via = self.razer_via if self.razer_via in self.RAZER_VIA else "auto"
                razer_live = False
                if via != "openrgb":
                    try:
                        razer_live = bool(self.razer.start())
                    except Exception:
                        log.exception("Razer Chroma backend failed to start")
                synapse_owns_razer = via == "synapse" or (via == "auto" and razer_live)
                self.openrgb.exclude = self._exclude_for(synapse_owns_razer)
                if via == "auto" and not razer_live:
                    log.info("Synapse didn't grant a Chroma session - Razer devices will be driven through OpenRGB")
                retry = getattr(self.openrgb, "retry_in_background", None)
                try:
                    already = getattr(self.openrgb, "release_follow_claim", False)
                    self.openrgb.release_follow_claim = False
                    if self.paused:
                        pass   # claimed when the pause ends
                    elif already and getattr(self.openrgb, "client", None) is not None:
                        self.openrgb.status = "connected"
                    elif (not self.openrgb.start() and retry
                            and getattr(self.openrgb, "status", "") != OpenRGBBackend.STATUS_NOT_SET_UP):
                        # Not up yet (sync turned on at logon, before OpenRGB
                        # finished starting): keep trying in the background.
                        retry()
                except Exception:
                    log.exception("OpenRGB backend failed to start")
                    if retry:
                        retry()
                if not synapse_owns_razer and via != "synapse":
                    reason = getattr(self.razer, "status", "")
                    self.razer.status = "via OpenRGB" + (f" (Synapse: {reason})" if via == "auto" and reason else "")
            else:
                try:
                    self.razer.stop()
                except Exception:
                    log.exception("Razer Chroma backend failed to stop")
                if self._follow_live() and getattr(self.openrgb, "client", None) is not None:
                    self.following = True   # keep the OpenRGB devices, now showing Synapse's colors
                    self.follow_source = "broadcast"
                    self.openrgb.status = "following Razer"
                    log.info("RGB sync: off - OpenRGB devices now follow your Razer lighting")
                    self.follower.resend()
                elif self._match_synapse("off"):
                    pass
                else:
                    try:
                        self.openrgb.stop()
                    except Exception:
                        log.exception("OpenRGB backend failed to stop")
            self.enabled = enabled
            if not enabled:
                self._update_follow()
            return self.enabled

    def detach(self):
        """For a restart: drop both backends without releasing them (see
        the backends' detach)."""
        with self._lock:
            if self.following:
                self.following = False
                try:
                    self.openrgb.detach()
                except Exception:
                    log.exception("RGB detach failed")
            if self.broadcast:
                self.broadcast.stop()
            if self.follower:
                self.follower.stop()
            if not self.enabled:
                return
            for backend in (self.razer, self.openrgb):
                try:
                    getattr(backend, "detach", backend.stop)()
                except Exception:
                    log.exception("RGB detach failed")
            self.enabled = False
            log.info("RGB sync: handed over to the restarted app (lights left as they are)")

    def set_paused(self, paused):
        """While a fullscreen game has focus, give the OpenRGB devices back
        (your 'off' profile, or what they showed before) so the game's own
        lighting - Razer Chroma games driving MSI/Corsair gear through
        their apps - or your own setup takes over; claim them again
        afterwards. Razer devices are left alone: Synapse already hands
        them to the game in focus."""
        paused = bool(paused)
        with self._lock:
            if paused == self.paused:
                return
            self.paused = paused
            if not self.enabled:
                return
            try:
                if paused and self._follow_live() and getattr(self.openrgb, "client", None) is not None:
                    self.following = True
                    self.follow_source = "broadcast"
                    self.openrgb.status = "following Razer (fullscreen app)"
                    log.info("RGB sync: fullscreen app in focus - OpenRGB devices follow your Razer lighting")
                    self.follower.resend()
                elif paused and self.fullscreen_match and self._match_synapse("fullscreen app in focus"):
                    pass
                elif paused:
                    self.openrgb.stop()
                    self.openrgb.status = "handed back (fullscreen app)"
                    log.info("RGB sync: fullscreen app in focus - OpenRGB devices handed back")
                elif self.following:
                    self.following = False
                    self.openrgb.status = "connected"
                    log.info("RGB sync: fullscreen app gone - back to card colors")
                    if getattr(self, "_last_rgb", None):
                        self.openrgb.push(self._last_rgb)
                else:
                    log.info("RGB sync: fullscreen app gone - taking the OpenRGB devices back")
                    if self.openrgb.start():
                        # Claiming resets the devices' mode; show the current
                        # card now rather than at the next card change.
                        last = getattr(self, "_last_rgb", None)
                        if last:
                            self.openrgb.push(last)
                    elif getattr(self.openrgb, "status", "") != OpenRGBBackend.STATUS_NOT_SET_UP:
                        retry = getattr(self.openrgb, "retry_in_background", None)
                        if retry:
                            retry()
            except Exception:
                log.exception("OpenRGB backend failed to %s", "release" if paused else "start")

    def _exclude_for(self, synapse_owns_razer):
        """Which OpenRGB devices to leave alone: Razer ones when Synapse
        drives them, plus any named in openrgb_leave (e.g. a motherboard
        Synapse already drives through Chroma Connect's MSI Mystic Light)."""
        leave = [n.lower() for n in (self.openrgb_leave or []) if n]
        if not leave:
            return is_razer if synapse_owns_razer else None

        def exclude(device):
            name = (getattr(device, "name", "") or "").lower()
            return (synapse_owns_razer and is_razer(device)) or any(n in name for n in leave)
        return exclude

    # --- Match Synapse's saved lighting ------------------------------------

    SYNAPSE_RECHECK_SECONDS = 30

    def _match_synapse(self, why):
        """Keep the OpenRGB devices and show Synapse's color. Caller holds
        the lock. True if it did."""
        if not self.synapse_reader or getattr(self.openrgb, "client", None) is None:
            return False
        try:
            rgb = self.synapse_reader()
        except Exception:
            log.exception("Reading Synapse's lighting failed")
            rgb = None
        if not rgb:
            log.info("RGB sync: no Synapse color to match (Spectrum Cycling, or settings unreadable)")
            return False
        self.following = True
        self.follow_source = "synapse"
        self._synapse_rgb = tuple(rgb)
        self.openrgb.status = "matching Synapse"
        self.openrgb.push(self._synapse_rgb)
        log.info("RGB sync: %s - OpenRGB devices match Synapse's #%02x%02x%02x", why, *self._synapse_rgb)
        self._start_synapse_watch()
        return True

    def _start_synapse_watch(self):
        """Pick up color changes made in Synapse while matching."""
        if self._synapse_watch and self._synapse_watch.is_alive():
            return

        def loop():
            while True:
                time.sleep(self.SYNAPSE_RECHECK_SECONDS)
                with self._lock:
                    if not (self.following and self.follow_source == "synapse"):
                        return
                try:
                    rgb = self.synapse_reader()
                except Exception:
                    rgb = None
                with self._lock:
                    if not (self.following and self.follow_source == "synapse"):
                        return
                    if rgb and tuple(rgb) != self._synapse_rgb:
                        self._synapse_rgb = tuple(rgb)
                        self.openrgb.push(self._synapse_rgb)
                        log.info("RGB sync: Synapse color changed - OpenRGB devices now #%02x%02x%02x", *rgb)
        self._synapse_watch = threading.Thread(target=loop, daemon=True, name="synapse_match")
        self._synapse_watch.start()

    # --- Follow Razer ---------------------------------------------------

    def enable_follow(self, broadcast_factory=None):
        """Start listening to Synapse's Chroma Broadcast (see
        razer_broadcast). Returns False if it isn't available; the OpenRGB
        devices then go dark when not syncing, as before."""
        from razer_broadcast import ChromaBroadcast, Follower
        self.follower = Follower(self._follow_push)
        self.follower.start()
        factory = broadcast_factory or ChromaBroadcast
        self.broadcast = factory(on_color=self.follower.offer, on_live=self._on_live)
        if not self.broadcast.start():
            self.follower.stop()
            self.broadcast = self.follower = None
            return False
        return True

    def _follow_live(self):
        return bool(self.broadcast and self.follower and self.broadcast.live)

    def _on_live(self, live):
        # Synapse's callback thread: hand off, never block it on OpenRGB.
        threading.Thread(target=self._update_follow_locked, daemon=True, name="razer_follow_live").start()

    def _update_follow_locked(self):
        with self._lock:
            self._update_follow()

    def _update_follow(self):
        """Start or stop following to match the current state. Caller holds
        the lock."""
        want = self._follow_live() and (not self.enabled or self.paused)
        if want and not self.following:
            if getattr(self.openrgb, "client", None) is None:
                self.openrgb.exclude = self._exclude_for(True)   # Synapse owns the Razer devices
                try:
                    if not self.openrgb.start():
                        return
                except Exception:
                    log.exception("OpenRGB backend failed to start for follow mode")
                    return
            self.following = True
            self.follow_source = "broadcast"
            self.openrgb.status = "following Razer"
            log.info("RGB sync: OpenRGB devices follow your Razer lighting")
            self.follower.resend()
        elif not want and self.following and self.follow_source == "broadcast" and not self._follow_live():
            # Broadcast stopped: hand the devices back (profile, or dark).
            self.following = False
            try:
                self.openrgb.stop()
            except Exception:
                log.exception("OpenRGB backend failed to stop")
            log.info("RGB sync: Razer broadcast stopped - OpenRGB devices released")

    def _follow_push(self, rgb):
        with self._lock:
            if not self.following:
                return False
            self.openrgb.push(rgb)
            return True

    def close(self):
        """App exit: stop following and release everything."""
        with self._lock:
            self.following = False
            self.synapse_reader = None   # no re-matching on the way out
        if self.broadcast:
            self.broadcast.stop()
        if self.follower:
            self.follower.stop()
        self.broadcast = self.follower = None
        if self.enabled:
            self.set_enabled(False)
        else:
            try:
                self.openrgb.stop()
            except Exception:
                log.exception("OpenRGB backend failed to stop")

    def push(self, rgb):
        with self._lock:
            if not self.enabled:
                return
            self._last_rgb = rgb
            for backend, name in ((self.openrgb, "OpenRGB"), (self.razer, "Razer Chroma")):
                if backend is self.openrgb and self.following:
                    continue   # showing Synapse's colors during a fullscreen game
                try:
                    backend.push(rgb)
                except Exception:
                    log.exception("%s backend failed to push a color", name)

    def status(self):
        """{"openrgb": str, "razer": str} for the tray menu - safe to call
        from any thread (plain attribute reads)."""
        return {"openrgb": getattr(self.openrgb, "status", "?"), "razer": getattr(self.razer, "status", "?")}
