"""rgb_sync.py tests against fake backends/devices - no OpenRGB, Synapse
or hardware needed."""
import time
import types

import pytest

import rgb_sync


class _Backend:
    def __init__(self, fail_on=()):
        self.calls, self.fail_on = [], set(fail_on)

    def _do(self, name, *args):
        self.calls.append((name,) + args)
        if name in self.fail_on:
            raise RuntimeError(f"{name} failed")

    def start(self):
        self._do("start")

    def stop(self):
        self._do("stop")

    def push(self, rgb):
        self._do("push", rgb)


@pytest.fixture
def sync():
    s = rgb_sync.RgbSync()
    s.openrgb, s.razer = _Backend(), _Backend()
    return s


def test_push_is_noop_while_disabled(sync):
    sync.push((1, 2, 3))
    assert sync.openrgb.calls == [] and sync.razer.calls == []


def test_enable_push_disable(sync):
    sync.set_enabled(True)
    sync.set_enabled(True)  # idempotent
    sync.push((1, 2, 3))
    sync.set_enabled(False)
    for backend in (sync.openrgb, sync.razer):
        assert backend.calls == [("start",), ("push", (1, 2, 3)), ("stop",)]


def test_one_backend_failing_never_blocks_the_other(sync):
    sync.razer.fail_on = {"start", "push", "stop"}
    sync.set_enabled(True)
    sync.push((9, 9, 9))
    sync.set_enabled(False)
    assert sync.openrgb.calls == [("start",), ("push", (9, 9, 9)), ("stop",)]
    assert sync.enabled is False
    sync.push((1, 1, 1))
    assert ("push", (1, 1, 1)) not in sync.openrgb.calls


# --- OpenRGB mode selection ---------------------------------------------

class _Device:
    def __init__(self, id_, name, modes, active=0, type_=None, vendor=""):
        self.id, self.name, self.active_mode = id_, name, active
        self.type = type_
        self.metadata = types.SimpleNamespace(vendor=vendor)
        self.leds = [object(), object()]
        self.colors = [(9, 9, 9), (8, 8, 8)]  # what OpenRGB read back at claim time
        self.restored_colors = None
        self.modes = [types.SimpleNamespace(name=m) for m in modes]
        self.mode_calls, self.pushed = [], []

    def set_mode(self, mode):
        self.mode_calls.append(mode)

    def set_color(self, color):
        self.pushed.append(color)

    def set_colors(self, colors):
        self.restored_colors = colors


def _openrgb_with(monkeypatch, devices, **kwargs):
    client = types.SimpleNamespace(devices=devices, disconnect=lambda: None, update=lambda: None)
    monkeypatch.setattr(rgb_sync, "_HAS_OPENRGB", True)
    monkeypatch.setattr(rgb_sync, "OpenRGBClient", lambda **kw: client, raising=False)
    monkeypatch.setattr(rgb_sync, "RGBColor", lambda r, g, b: (r, g, b), raising=False)
    monkeypatch.setattr(rgb_sync.time, "sleep", lambda s: None)  # skip the device-scan settle waits
    return rgb_sync.OpenRGBBackend(**kwargs)


def test_openrgb_prefers_direct_falls_back_to_static_skips_neither(monkeypatch):
    ram = _Device(0, "RAM", ["Direct", "Static", "Rainbow"], active=2)
    fans = _Device(1, "Fan controller", ["Static", "Breathing"], active=1)
    odd = _Device(2, "Odd device", ["Rainbow"])
    backend = _openrgb_with(monkeypatch, [ram, fans, odd])

    assert backend.start() is True
    assert ram.mode_calls == ["direct"] and fans.mode_calls == ["static"] and odd.mode_calls == []

    backend.push((10, 20, 30))
    assert ram.pushed == [(10, 20, 30)] and fans.pushed == [(10, 20, 30)] and odd.pushed == []

    backend.stop()
    # No off profile: synced lights go off (black in the sync mode).
    assert ram.mode_calls[-1] == "direct" and fans.mode_calls[-1] == "static"
    assert ram.pushed[-1] == (0, 0, 0) and fans.pushed[-1] == (0, 0, 0)
    assert odd.mode_calls == []


# --- Razer Chroma -------------------------------------------------------

def test_razer_push_uses_put_on_every_endpoint(monkeypatch):
    requests = []

    def fake_request(url, payload, method="POST"):
        requests.append((method, url, payload))
        return {"uri": "http://localhost:55555/chromasdk"} if url.endswith("/razer/chromasdk") else {}

    backend = rgb_sync.RazerChromaBackend()
    monkeypatch.setattr(backend, "_request", fake_request)
    monkeypatch.setattr(backend, "_start_heartbeat", lambda: None)
    monkeypatch.setattr(backend, "SESSION_SETTLE_SECONDS", 0)
    assert backend.start() is True

    backend.push((255, 128, 0))
    effects = [(m, u) for m, u, p in requests if p.get("effect") == "CHROMA_STATIC"]
    assert all(m == "PUT" for m, _ in effects)
    assert {u.rsplit("/", 1)[1] for _, u in effects} == set(rgb_sync.RazerChromaBackend.ENDPOINTS)
    assert "chromalink" in rgb_sync.RazerChromaBackend.ENDPOINTS
    # 0x00BBGGRR packing
    assert requests[-1][2]["param"]["color"] == 255 | (128 << 8) | (0 << 16)


def test_razer_reopens_a_lost_session(monkeypatch):
    sessions = []
    alive = {"uri": None}

    def fake_request(url, payload, method="POST"):
        if url.endswith("/razer/chromasdk"):
            alive["uri"] = f"http://localhost:{55555 + len(sessions)}/chromasdk"
            sessions.append(alive["uri"])
            return {"uri": alive["uri"]}
        if not url.startswith(alive["uri"]):
            raise OSError("[WinError 10061] No connection could be made")
        return {"result": 0}

    clock = [100.0]
    monkeypatch.setattr(rgb_sync.time, "monotonic", lambda: clock[0])
    backend = rgb_sync.RazerChromaBackend()
    monkeypatch.setattr(backend, "_request", fake_request)
    monkeypatch.setattr(backend, "_start_heartbeat", lambda: None)
    monkeypatch.setattr(backend, "SESSION_SETTLE_SECONDS", 0)
    monkeypatch.setattr(backend, "_reconnect_in_background", lambda: None)
    assert backend.start()
    alive["uri"] = "gone"                 # Synapse dropped the session
    backend.push((1, 2, 3))
    assert backend.session_uri is None and backend.status == "reconnecting"
    backend.push((1, 2, 3))               # reopens straight away
    assert len(sessions) == 2 and backend.session_uri == sessions[1] and backend.status == "connected"


def test_razer_reconnects_in_the_background_without_waiting_for_a_card(monkeypatch):
    # Synapse's SDK service refused connections for ~40 s after a game; the
    # session used to come back only at the next card change.
    up = {"ok": False}
    opened = []

    def fake_request(url, payload, method="POST"):
        if not up["ok"]:
            raise OSError("[WinError 10061] No connection could be made")
        if url.endswith("/razer/chromasdk"):
            opened.append(url)
            return {"uri": "http://localhost:55600/chromasdk"}
        return {"result": 0}

    backend = rgb_sync.RazerChromaBackend()
    monkeypatch.setattr(backend, "_request", fake_request)
    monkeypatch.setattr(backend, "_start_heartbeat", lambda: None)
    monkeypatch.setattr(backend, "RECONNECT_EVERY", 0.01)
    backend.session_uri = "http://localhost:55555/chromasdk"
    backend.push((1, 2, 3))               # everything refused: session lost
    assert backend.session_uri is None and backend.status == "reconnecting"
    time.sleep(0.05)
    assert backend.session_uri is None    # still down, still trying
    up["ok"] = True
    for _ in range(100):
        if backend.session_uri:
            break
        time.sleep(0.01)
    assert backend.session_uri == "http://localhost:55600/chromasdk" and backend.status == "connected"
    assert len(opened) == 1
    backend.stop()


def test_razer_start_without_synapse_is_harmless(monkeypatch):
    backend = rgb_sync.RazerChromaBackend(base_url="http://127.0.0.1:9")  # nothing listens on port 9
    assert backend.start() is False
    backend.push((1, 2, 3))  # no session: no-op
    backend.stop()


def test_openrgb_status_reflects_claimed_devices(monkeypatch):
    backend = _openrgb_with(monkeypatch, [_Device(0, "RAM", ["Direct"]), _Device(1, "Fans", ["Static"])])
    backend.start()
    assert backend.status == "2 devices"
    backend.stop()
    assert backend.status == "off"


def test_openrgb_not_running_and_no_launcher(monkeypatch):
    def refuse(**kw):
        raise ConnectionRefusedError("nothing on 6742")

    monkeypatch.setattr(rgb_sync, "_HAS_OPENRGB", True)
    monkeypatch.setattr(rgb_sync, "OpenRGBClient", refuse, raising=False)
    backend = rgb_sync.OpenRGBBackend(launcher=lambda: False)
    assert backend.start() is False
    assert backend.status == rgb_sync.OpenRGBBackend.STATUS_NOT_SET_UP


def test_openrgb_launches_then_waits_for_server_and_device_scan(monkeypatch):
    devices = []
    attempts = {"n": 0}
    client = types.SimpleNamespace(devices=devices, disconnect=lambda: None)
    scans = iter([[], [_Device(0, "RAM", ["Direct"])], [_Device(0, "RAM", ["Direct"]), _Device(1, "Fans", ["Direct"])]])

    def update():
        try:
            devices[:] = next(scans)
        except StopIteration:
            pass  # scan finished; list stays as-is

    client.update = update

    def connect(**kw):
        attempts["n"] += 1
        if attempts["n"] < 3:  # server not up yet for the first two tries
            raise ConnectionRefusedError()
        return client

    launched = []
    monkeypatch.setattr(rgb_sync, "_HAS_OPENRGB", True)
    monkeypatch.setattr(rgb_sync, "OpenRGBClient", connect, raising=False)
    monkeypatch.setattr(rgb_sync, "RGBColor", lambda r, g, b: (r, g, b), raising=False)
    monkeypatch.setattr(rgb_sync.time, "sleep", lambda s: None)
    backend = rgb_sync.OpenRGBBackend(launcher=lambda: launched.append(1) or True)
    assert backend.start() is True
    assert launched == [1]
    assert backend.status == "2 devices"  # waited for the scan to finish, didn't grab the partial list


def test_rgbsync_status():
    s = rgb_sync.RgbSync()
    assert s.status() == {"openrgb": "off", "razer": "off"}


# --- mode choice and Razer ownership -----------------------------------

MOTHERBOARD = object()


@pytest.fixture
def device_types(monkeypatch):
    monkeypatch.setattr(rgb_sync, "DeviceType", types.SimpleNamespace(MOTHERBOARD=MOTHERBOARD))


def test_choose_mode_motherboard_prefers_static_others_direct(device_types):
    board = _Device(0, "MSI MAG X670E TOMAHAWK WIFI (MS-7E12)", ["Direct", "Static", "Rainbow"], type_=MOTHERBOARD)
    ram = _Device(1, "Corsair Vengeance RGB DDR5", ["Direct", "Static"])
    assert rgb_sync.choose_mode(board) == "static"
    assert rgb_sync.choose_mode(ram) == "direct"
    assert rgb_sync.choose_mode(_Device(2, "x", ["Rainbow"])) is None


def test_choose_mode_override_wins_when_mode_exists(device_types):
    board = _Device(0, "Board", ["Direct", "Static"], type_=MOTHERBOARD)
    assert rgb_sync.choose_mode(board, {"Board": "Direct"}) == "direct"
    assert rgb_sync.choose_mode(board, {"Board": "Nonexistent"}) == "static"


def test_is_razer():
    assert rgb_sync.is_razer(_Device(0, "Razer Firefly", []))
    assert rgb_sync.is_razer(_Device(0, "Some Dock", [], vendor="Razer"))
    assert not rgb_sync.is_razer(_Device(0, "Corsair Vengeance RGB DDR5", [], vendor="Corsair"))


class _Razer(_Backend):
    def __init__(self, grants):
        super().__init__()
        self.grants, self.status = grants, "off"

    def start(self):
        self._do("start")
        self.status = "connected" if self.grants else "Synapse refused the session ({'result': 87})"
        return self.grants


def _sync_with(razer_grants, via):
    s = rgb_sync.RgbSync(razer_via=via)
    s.openrgb, s.razer = _Backend(), _Razer(razer_grants)
    s.openrgb.exclude = "unset"
    return s


def test_auto_synapse_grants_so_openrgb_skips_razer():
    s = _sync_with(True, "auto")
    s.set_enabled(True)
    assert s.openrgb.exclude is rgb_sync.is_razer
    assert s.razer.status == "connected"


def test_auto_synapse_refuses_so_openrgb_drives_razer():
    s = _sync_with(False, "auto")
    s.set_enabled(True)
    assert s.openrgb.exclude is None
    assert s.razer.status.startswith("via OpenRGB (Synapse: Synapse refused")


def test_synapse_only_never_hands_razer_to_openrgb():
    s = _sync_with(False, "synapse")
    s.set_enabled(True)
    assert s.openrgb.exclude is rgb_sync.is_razer
    assert s.razer.status.startswith("Synapse refused")


def test_openrgb_only_never_opens_a_chroma_session():
    s = _sync_with(True, "openrgb")
    s.set_enabled(True)
    assert ("start",) not in s.razer.calls
    assert s.openrgb.exclude is None and s.razer.status == "via OpenRGB"


def test_openrgb_excluded_devices_are_never_touched(monkeypatch):
    razer = _Device(0, "Razer Huntsman V3 Pro", ["Direct"], vendor="Razer")
    ram = _Device(1, "Corsair Vengeance RGB DDR5", ["Direct"])
    backend = _openrgb_with(monkeypatch, [razer, ram])
    backend.exclude = rgb_sync.is_razer
    backend.start()
    backend.push((5, 5, 5))
    backend.stop()
    assert razer.mode_calls == [] and razer.pushed == []
    assert ram.pushed == [(5, 5, 5), (0, 0, 0)]  # then off on release



def test_openrgb_release_prefers_off_profile(monkeypatch):
    ram = _Device(0, "Corsair Vengeance RGB DDR5", ["Direct", "Rainbow"], active=1)
    backend = _openrgb_with(monkeypatch, [ram])
    loaded = []
    backend.start()
    client = backend.client
    client.profiles = [types.SimpleNamespace(name="Gaming"), types.SimpleNamespace(name="MTG Wallpapers Off")]
    client.update_profiles = lambda: None
    client.load_profile = loaded.append
    backend.stop()
    assert loaded == ["MTG Wallpapers Off"]
    assert ram.mode_calls == ["direct"]  # no per-device restore when the profile handled it


def test_openrgb_release_turns_lights_off_when_profile_missing(monkeypatch):
    ram = _Device(0, "Corsair Vengeance RGB DDR5", ["Direct", "Rainbow"], active=1)
    board = _Device(1, "MSI board", ["Off", "Static", "Rainbow"], active=2)
    backend = _openrgb_with(monkeypatch, [ram, board])
    backend.start()
    backend.client.profiles = [types.SimpleNamespace(name="Main")]
    backend.client.update_profiles = lambda: None
    backend.client.load_profile = lambda name: pytest.fail("should not load a missing profile")
    backend.stop()
    assert ram.mode_calls[-1] == "direct" and ram.pushed[-1] == (0, 0, 0)
    assert board.mode_calls[-1] == "static" and board.pushed[-1] == (0, 0, 0)   # black, not the "Off" mode


def test_openrgb_release_restore_option(monkeypatch):
    ram = _Device(0, "Corsair Vengeance RGB DDR5", ["Direct", "Rainbow"], active=1)
    backend = _openrgb_with(monkeypatch, [ram])
    backend.release_without_profile = "restore"
    backend.start()
    backend.client.profiles = []
    backend.client.update_profiles = lambda: None
    backend.stop()
    assert ram.mode_calls[-1].name == "Rainbow"
    assert ram.restored_colors == [(9, 9, 9), (8, 8, 8)]  # whole mode plus the read-back colors


@pytest.mark.parametrize("release, expect_none", [("delete", False), ("none_then_delete", True)])
def test_razer_release_modes(monkeypatch, release, expect_none):
    sent = []
    backend = rgb_sync.RazerChromaBackend()
    backend.session_uri = "http://localhost:55555/chromasdk"
    backend.release = release
    monkeypatch.setattr(backend, "_request", lambda url, payload, method="POST": sent.append((method, payload)) or {})

    class Resp:
        status = 200
        def read(self):
            return b'{"result":0}'
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    deletes = []
    monkeypatch.setattr(rgb_sync.urllib.request, "urlopen", lambda req, timeout=0: deletes.append(req.get_method()) or Resp())
    backend.stop()
    nones = [p for m, p in sent if p.get("effect") == "CHROMA_NONE"]
    assert bool(nones) is expect_none
    assert deletes == ["DELETE"] and backend.session_uri is None


def test_razer_heartbeat_stops_for_good(monkeypatch):
    beats = []
    backend = rgb_sync.RazerChromaBackend()
    backend.session_uri = "http://localhost:1/chromasdk"
    monkeypatch.setattr(backend, "_request", lambda url, payload, method="POST": beats.append(url) or {})
    monkeypatch.setattr(rgb_sync.urllib.request, "urlopen", lambda req, timeout=0: (_ for _ in ()).throw(OSError("closed")))
    backend._heartbeat_stop.wait = lambda timeout: backend._heartbeat_stop.is_set() or (time.sleep(0.01) or False)
    backend._start_heartbeat()
    time.sleep(0.05)
    backend.stop()
    count = len(beats)
    time.sleep(0.05)
    assert count > 0 and len(beats) == count  # no beats after stop()



def test_unconfigured_addressable_zones_get_sized():
    resized = []

    class Zone:
        def __init__(self, name, leds):
            self.name, self.leds = name, [None] * leds

        def resize(self, size):
            resized.append((self.name, size))

    device = types.SimpleNamespace(
        zones=[Zone("JRGB1", 1), Zone("JRAINBOW1", 0), Zone("JRAINBOW2", 0), Zone("Sized", 12), Zone("Tiny", 0)],
        data=types.SimpleNamespace(zones=[
            types.SimpleNamespace(leds_min=1, leds_max=1),     # fixed single LED: never touched
            types.SimpleNamespace(leds_min=0, leds_max=200),
            types.SimpleNamespace(leds_min=0, leds_max=240),
            types.SimpleNamespace(leds_min=0, leds_max=240),   # already sized by the user: left alone
            types.SimpleNamespace(leds_min=0, leds_max=20),    # capped at the zone's max
        ]))
    assert rgb_sync.size_unconfigured_zones(device, 60) == [("JRAINBOW1", 60), ("JRAINBOW2", 60), ("Tiny", 20)]
    assert resized == [("JRAINBOW1", 60), ("JRAINBOW2", 60), ("Tiny", 20)]
    assert rgb_sync.size_unconfigured_zones(device, 0) == []



def test_device_refreshed_after_zone_resize_so_pushes_cover_new_leds(monkeypatch):
    class Zone:
        def __init__(self, name, leds):
            self.name, self.leds = name, [None] * leds

        def resize(self, size):
            self.leds = [None] * size

    board = _Device(0, "MSI board", ["Direct", "Static"])
    board.zones = [Zone("JRGB1", 1), Zone("JRAINBOW1", 0)]
    board.data = types.SimpleNamespace(zones=[types.SimpleNamespace(leds_min=1, leds_max=1),
                                              types.SimpleNamespace(leds_min=0, leds_max=200)])
    board.leds = [None]                     # stale: only JRGB1
    updates = []
    board.update = lambda: (updates.append(1), setattr(board, "leds", [None] * (1 + 60)))
    backend = _openrgb_with(monkeypatch, [board])
    backend.start()
    assert updates and len(board.leds) == 61  # device re-read after the resize


def test_openrgb_reconnects_after_it_closes(monkeypatch):
    devices = [_Device(0, "RAM", ["Direct"])]
    backend = _openrgb_with(monkeypatch, devices)
    monkeypatch.setattr(backend, "RETRY_DELAYS", (0.01,))
    assert backend.start()

    def gone(color):
        raise ConnectionResetError("OpenRGB closed")

    devices[0].set_color = gone
    backend.push((1, 2, 3))                       # nothing took it: connection lost
    assert backend.client is None
    del devices[0].set_color                      # OpenRGB is back
    backend._retry_thread.join(2)
    assert backend.client is not None and backend.status == "1 device"
    assert devices[0].pushed[-1] == (1, 2, 3)     # the lost color is put back on reconnect
    backend.push((4, 5, 6))
    assert devices[0].pushed[-1] == (4, 5, 6)
    backend.stop()


def test_openrgb_not_up_at_logon_keeps_trying(monkeypatch):
    up = {"yes": False}
    client = types.SimpleNamespace(devices=[_Device(0, "RAM", ["Direct"])], disconnect=lambda: None,
                                   update=lambda: None)

    def connect(**kw):
        if not up["yes"]:
            raise ConnectionRefusedError("not yet")
        return client

    monkeypatch.setattr(rgb_sync, "_HAS_OPENRGB", True)
    monkeypatch.setattr(rgb_sync, "OpenRGBClient", connect, raising=False)
    monkeypatch.setattr(rgb_sync, "RGBColor", lambda r, g, b: (r, g, b), raising=False)
    sync = rgb_sync.RgbSync(openrgb_launcher=lambda: True, razer_via="openrgb")
    monkeypatch.setattr(sync.openrgb, "RETRY_DELAYS", (0.05,))
    monkeypatch.setattr(sync.openrgb, "launch_timeout", 0)
    real_sleep = rgb_sync.time.sleep
    monkeypatch.setattr(rgb_sync.time, "sleep", lambda s: real_sleep(min(s, 0.01)))
    sync.set_enabled(True)
    assert sync.openrgb.client is None
    up["yes"] = True
    sync.openrgb._retry_thread.join(3)
    assert sync.openrgb.client is client
    sync.set_enabled(False)


def test_openrgb_reasserts_its_mode_against_vendor_apps(monkeypatch):
    clock = [1000.0]
    devices = [_Device(0, "Motherboard", ["Rainbow", "Static"])]
    backend = _openrgb_with(monkeypatch, devices)
    monkeypatch.setattr(rgb_sync.time, "monotonic", lambda: clock[0])
    backend.start()
    assert len(devices[0].mode_calls) == 1
    backend.push((1, 2, 3))                     # right after claiming: no re-set
    assert len(devices[0].mode_calls) == 1
    clock[0] += backend.REASSERT_SECONDS        # MSI Center may have taken it back by now
    backend.push((4, 5, 6))
    assert len(devices[0].mode_calls) == 2 and devices[0].mode_calls[-1] == devices[0].mode_calls[0]
    assert devices[0].pushed[-1] == (4, 5, 6)


def test_pause_hands_openrgb_back_and_reclaims(sync):
    sync.set_enabled(True)
    sync.set_paused(True)
    sync.push((1, 2, 3))
    sync.set_paused(False)
    assert sync.openrgb.calls == [("start",), ("stop",), ("push", (1, 2, 3)), ("start",)]
    assert ("stop",) not in sync.razer.calls      # Synapse handles Razer itself
    sync.set_enabled(False)


def test_enabling_while_paused_waits_for_the_pause_to_end(sync):
    sync.set_paused(True)
    sync.set_enabled(True)
    assert ("start",) not in sync.openrgb.calls and ("start",) in sync.razer.calls
    sync.set_paused(False)
    assert sync.openrgb.calls[-1] == ("start",)


def test_detach_leaves_the_lights_for_a_restart(sync):
    sync.set_enabled(True)
    sync.razer.detach = lambda: sync.razer.calls.append(("detach",))
    sync.openrgb.detach = lambda: sync.openrgb.calls.append(("detach",))
    sync.detach()
    assert ("stop",) not in sync.razer.calls and ("stop",) not in sync.openrgb.calls
    assert sync.razer.calls[-1] == ("detach",) and sync.openrgb.calls[-1] == ("detach",)
    assert not sync.enabled


def test_razer_resends_last_color_after_session_opens(monkeypatch):
    calls = []
    backend = rgb_sync.RazerChromaBackend()
    monkeypatch.setattr(backend, "RESEND_AFTER_OPEN", (0,))
    monkeypatch.setattr(backend, "SESSION_SETTLE_SECONDS", 0)

    def fake_request(url, payload, method="POST"):
        if url.endswith("/razer/chromasdk"):
            return {"uri": "http://localhost:1/chromasdk"}
        calls.append((url.rsplit("/", 1)[-1], payload.get("param", {}).get("color")))
        return {"result": 0}

    monkeypatch.setattr(backend, "_request", fake_request)
    backend.start()
    backend.push((1, 2, 3))
    color = 1 | (2 << 8) | (3 << 16)
    deadline = time.time() + 3
    while time.time() < deadline and len([c for c in calls if c == ("keyboard", color)]) < 2:
        time.sleep(0.05)
    backend.stop()
    assert len([c for c in calls if c == ("keyboard", color)]) >= 2  # the push, then the resend


def _razer_with(monkeypatch, tmp_path, heartbeat):
    calls = []
    backend = rgb_sync.RazerChromaBackend()
    backend.handoff_path = tmp_path / "razer_session.json"
    monkeypatch.setattr(backend, "SESSION_SETTLE_SECONDS", 0)
    monkeypatch.setattr(backend, "RESEND_AFTER_OPEN", ())

    def fake_request(url, payload, method="POST"):
        calls.append(url)
        if url.endswith("/razer/chromasdk"):
            return {"uri": "http://localhost:2/new"}
        if url.endswith("/heartbeat"):
            return heartbeat(url)
        return {"result": 0}

    monkeypatch.setattr(backend, "_request", fake_request)
    return backend, calls


def test_razer_restart_adopts_the_previous_session(monkeypatch, tmp_path):
    old, _ = _razer_with(monkeypatch, tmp_path, lambda url: {"tick": 1})
    old.start()
    old.push((1, 2, 3))
    old.detach()
    assert old.handoff_path.exists()

    new, calls = _razer_with(monkeypatch, tmp_path, lambda url: {"tick": 2})
    assert new.start()
    assert new.session_uri == "http://localhost:2/new"  # the old one, kept
    assert not any(c.endswith("/razer/chromasdk") for c in calls)  # no new session opened
    assert not new.handoff_path.exists()
    assert new._last_effect["param"]["color"] == 1 | (2 << 8) | (3 << 16)
    new.stop()


def test_razer_ignores_a_dead_or_stale_handoff(monkeypatch, tmp_path):
    import json as _json
    path = tmp_path / "razer_session.json"
    path.write_text(_json.dumps({"uri": "http://localhost:3/old", "at": time.time()}))

    def dead(url):
        raise OSError("gone")
    new, calls = _razer_with(monkeypatch, tmp_path, dead)
    assert new.start()
    assert new.session_uri == "http://localhost:2/new"

    path.write_text(_json.dumps({"uri": "http://localhost:3/old", "at": time.time() - 600}))
    new2, calls2 = _razer_with(monkeypatch, tmp_path, lambda url: {"tick": 1})
    new2.start()
    assert new2.session_uri == "http://localhost:2/new"
    assert not any("localhost:3" in c for c in calls2)
    new.stop(); new2.stop()


# --- Follow Razer (Chroma Broadcast) ---------------------------------------

class _FakeBroadcast:
    def __init__(self, on_color, on_live):
        self.on_color, self.on_live, self.live = on_color, on_live, False

    def start(self):
        return True

    def stop(self):
        self.live = False

    def go_live(self, live=True):
        self.live = live
        self.on_live(live)


def _follow_sync(monkeypatch):
    ram = _Device(0, "Corsair Vengeance RGB DDR5", ["Direct", "Rainbow"], active=1)
    backend = _openrgb_with(monkeypatch, [ram])
    sync = rgb_sync.RgbSync()
    sync.openrgb = backend
    sync.razer = _Backend()
    monkeypatch.setattr(sync, "_on_live", lambda live: sync._update_follow_locked())
    assert sync.enable_follow(broadcast_factory=_FakeBroadcast)
    return sync, ram


def _settle(cond):
    deadline = time.time() + 2
    while time.time() < deadline and not cond():
        time.sleep(0.02)
    return cond()


def test_follow_sync_off_keeps_devices_and_shows_razer_color(monkeypatch):
    sync, ram = _follow_sync(monkeypatch)
    sync.set_enabled(True)
    sync.push((10, 20, 30))
    sync.broadcast.go_live()
    assert not sync.following            # syncing: card colors win
    sync.set_enabled(False)
    assert sync.following and sync.openrgb.client is not None
    sync.broadcast.on_color((0, 255, 0))
    assert _settle(lambda: ram.pushed and ram.pushed[-1] == (0, 255, 0))
    # Sync back on: card colors take over without re-claiming
    sync.set_enabled(True)
    assert not sync.following
    sync.push((1, 2, 3))
    assert ram.pushed[-1] == (1, 2, 3)
    sync.close()


def test_follow_during_fullscreen_ignores_card_pushes(monkeypatch):
    sync, ram = _follow_sync(monkeypatch)
    sync.set_enabled(True)
    sync.broadcast.go_live()
    sync.push((10, 20, 30))
    sync.set_paused(True)
    assert sync.following
    sync.broadcast.on_color((255, 0, 0))
    assert _settle(lambda: ram.pushed[-1] == (255, 0, 0))
    sync.push((9, 9, 9))                  # a card change mid-game
    assert ram.pushed[-1] == (255, 0, 0)
    sync.set_paused(False)
    assert not sync.following and ram.pushed[-1] == (9, 9, 9)
    sync.close()


def test_follow_starts_when_broadcast_goes_live_with_sync_off(monkeypatch):
    sync, ram = _follow_sync(monkeypatch)
    assert sync.openrgb.client is None
    sync.broadcast.go_live()
    assert sync.following and sync.openrgb.client is not None
    sync.broadcast.go_live(False)          # broadcast stops: devices released (dark)
    assert not sync.following and sync.openrgb.client is None
    assert ram.pushed[-1] == (0, 0, 0)
    sync.close()


def test_without_broadcast_sync_off_goes_dark(monkeypatch):
    sync, ram = _follow_sync(monkeypatch)
    sync.set_enabled(True)
    sync.push((10, 20, 30))
    sync.set_enabled(False)              # broadcast never went live
    assert not sync.following and sync.openrgb.client is None
    assert ram.pushed[-1] == (0, 0, 0)
    sync.close()


def test_broadcast_color_helpers():
    import razer_broadcast as rb
    assert rb.rzcolor_to_rgb(0x00FF8040) == (0x40, 0x80, 0xFF)
    assert rb.pick_color([0x0000FF00, 0, 0, 0, 0]) == (0, 255, 0)
    assert rb.pick_color([0, 0x000000FF, 0x00FF0000, 0, 0]) == (127, 0, 127)
    assert rb.pick_color([0] * 5) == (0, 0, 0)
    g = rb.GUID.parse("8FB61199-44F5-4C53-A706-747373A21796")
    assert g.Data1 == 0x8FB61199 and list(g.Data4) == [0xA7, 0x06, 0x74, 0x73, 0x73, 0xA2, 0x17, 0x96]


def test_openrgb_leave_skips_named_devices():
    sync = rgb_sync.RgbSync()
    sync.openrgb_leave = ["MSI"]
    ex = sync._exclude_for(True)
    dev = lambda name: types.SimpleNamespace(name=name)
    assert ex(dev("MSI MAG X670E TOMAHAWK WIFI (MS-7E12)"))
    assert not ex(dev("Corsair Vengeance RGB DDR5"))
    sync.openrgb_leave = []
    assert sync._exclude_for(False) is None


def test_openrgb_keeps_retrying_if_the_reconnect_push_fails(monkeypatch):
    devices = [_Device(0, "RAM", ["Direct"])]
    backend = _openrgb_with(monkeypatch, devices)
    monkeypatch.setattr(backend, "RETRY_DELAYS", (0.01,))
    assert backend.start()
    fails = {"n": 2}

    def flaky(color):
        if fails["n"] > 0:
            fails["n"] -= 1
            raise ConnectionResetError("dropped")
        devices[0].pushed.append(color)

    devices[0].set_color = flaky
    backend.push((1, 2, 3))            # lost; the first reconnect's re-push is lost too
    import time as _t
    deadline = _t.time() + 3
    while _t.time() < deadline and not (backend.client is not None and devices[0].pushed and devices[0].pushed[-1] == (1, 2, 3)):
        _t.sleep(0.02)
    assert backend.client is not None and devices[0].pushed[-1] == (1, 2, 3)
    backend.stop()
