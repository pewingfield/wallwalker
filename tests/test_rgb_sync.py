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


def _openrgb_with(monkeypatch, devices):
    client = types.SimpleNamespace(devices=devices, disconnect=lambda: None)
    monkeypatch.setattr(rgb_sync, "_HAS_OPENRGB", True)
    monkeypatch.setattr(rgb_sync, "OpenRGBClient", lambda **kw: client, raising=False)
    monkeypatch.setattr(rgb_sync, "RGBColor", lambda r, g, b: (r, g, b), raising=False)
    return rgb_sync.OpenRGBBackend()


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
