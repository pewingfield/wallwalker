"""rgb_sync.py tests against fake backends/devices - no OpenRGB, Synapse
or hardware needed."""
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
    def __init__(self, id_, name, modes, active=0):
        self.id, self.name, self.active_mode = id_, name, active
        self.modes = [types.SimpleNamespace(name=m) for m in modes]
        self.mode_calls, self.colors = [], []

    def set_mode(self, mode):
        self.mode_calls.append(mode)

    def set_color(self, color):
        self.colors.append(color)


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
    assert ram.colors == [(10, 20, 30)] and fans.colors == [(10, 20, 30)] and odd.colors == []

    backend.stop()
    assert ram.mode_calls[-1] == 2 and fans.mode_calls[-1] == 1  # original modes restored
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
