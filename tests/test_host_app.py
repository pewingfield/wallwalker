"""Pure-logic tests for host_app.py - everything that doesn't need a
display, Win32, or real RGB hardware. Run with: python -m pytest"""
import json
import threading
import time
import types
from pathlib import Path

import pytest
from PIL import Image

import host_app


@pytest.fixture
def config_path(tmp_path, monkeypatch):
    path = tmp_path / "host_config.json"
    monkeypatch.setattr(host_app, "CONFIG_PATH", path)
    return path


# --- config -------------------------------------------------------------

def test_read_config_defaults_when_missing(config_path):
    assert host_app.read_config() == host_app.DEFAULTS


def test_read_config_merges_valid_file(config_path):
    config_path.write_text(json.dumps({"interval_seconds": 5, "wallpaper_dir": "C:/x"}))
    cfg = host_app.read_config()
    assert cfg["interval_seconds"] == 5 and cfg["wallpaper_dir"] == "C:/x"
    assert cfg["shuffle"] is True  # untouched default


def test_read_config_tolerates_bom(config_path):
    config_path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"interval_seconds": 7}).encode())
    assert host_app.read_config()["interval_seconds"] == 7


def test_read_config_invalid_json_falls_back_and_names_line(config_path, caplog):
    # The exact mistake from the first real run: an unquoted Windows path.
    config_path.write_text('{\n  "wallpaper_dir": C:\\Users\\me\\wallpapers,\n}')
    assert host_app.read_config() == host_app.DEFAULTS
    assert "offending line 2" in caplog.text


def test_save_config_value_preserves_other_keys(config_path):
    config_path.write_text(json.dumps({"interval_seconds": 30}))
    host_app.save_config_value("rgb_override_enabled", True, {})
    assert json.loads(config_path.read_text()) == {"interval_seconds": 30, "rgb_override_enabled": True}


def test_save_config_value_backs_up_unparsable_file(config_path):
    broken = '{"wallpaper_dir": C:\\bad}'
    config_path.write_text(broken)
    host_app.save_config_value("rgb_override_enabled", True, dict(host_app.DEFAULTS))
    assert config_path.with_name("host_config.json.bak").read_text() == broken
    assert json.loads(config_path.read_text())["rgb_override_enabled"] is True


# --- picking images -----------------------------------------------------

def test_pick_next_shuffle_avoids_recent():
    files = [Path(f"{c}.jpg") for c in "abcde"]
    recent = []
    picks = [host_app.pick_next(files, recent, True) for _ in range(5)]
    assert sorted(picks) == sorted(files)  # all five shown before any repeat


def test_pick_next_sequential_walks_in_order_and_wraps():
    files = [Path(f"{c}.jpg") for c in "cab"]  # deliberately unsorted
    cursor = [-1]
    picks = [host_app.pick_next(files, [], False, cursor).stem for _ in range(4)]
    assert picks == ["a", "b", "c", "a"]


def test_pick_next_empty():
    assert host_app.pick_next([], [], True) is None


def test_list_images_filters_extensions(tmp_path):
    for name in ("a.jpg", "b.PNG", "c.jpeg", "notes.txt", "manifest.js"):
        (tmp_path / name).write_bytes(b"")
    assert sorted(p.name for p in host_app.list_images(tmp_path)) == ["a.jpg", "b.PNG", "c.jpeg"]
    assert host_app.list_images(tmp_path / "missing") == []


# --- image fitting and colors ------------------------------------------

def test_fit_to_screen_same_size_is_untouched():
    img = Image.new("RGB", (1920, 1080), (10, 20, 30))
    assert host_app.fit_to_screen(img, (1920, 1080)) is img


def test_fit_to_screen_letterboxes_without_stretching():
    img = Image.new("RGB", (1920, 1080), (200, 0, 0))  # 16:9 onto 16:10
    out = host_app.fit_to_screen(img, (1920, 1200))
    assert out.size == (1920, 1200)
    assert out.getpixel((960, 5)) == (0, 0, 0)       # black bar on top
    assert out.getpixel((960, 600))[0] > 190         # image intact in the middle


def test_fit_to_screen_portrait_monitor():
    out = host_app.fit_to_screen(Image.new("RGB", (1920, 1080), (0, 200, 0)), (1080, 1920))
    assert out.size == (1080, 1920)
    assert out.getpixel((540, 10)) == (0, 0, 0)


def test_dominant_colors_ranks_by_area():
    img = Image.new("RGB", (100, 100), (0, 0, 200))
    img.paste((0, 200, 0), (0, 0, 100, 40))
    colors = host_app.dominant_colors(img)
    assert colors[0] == (0, 0, 200) and colors[1] == (0, 200, 0)


def test_dominant_colors_ignores_near_black():
    assert host_app.dominant_colors(Image.new("RGB", (50, 50), (10, 10, 10))) == []


def test_saturate():
    assert host_app.saturate((100, 150, 200), 1.0) == (100, 150, 200)
    assert host_app.saturate((100, 150, 200), 2.0) == (50, 150, 250)
    assert host_app.saturate((0, 120, 240), 3.0) == (0, 120, 255)  # avg 120; 480 clamps to 255


# --- planeswalker icon --------------------------------------------------

def test_planeswalker_glyph_from_comma_joined_rule():
    css = '.ms-p::before {\n  content: "\\e618";\n}\n' \
          '.ms-planeswalker::before, .ms-watermark-planeswalker::before {\n  content: "\\e623";\n}\n'
    assert host_app.planeswalker_glyph(css) == "\ue623"


def test_planeswalker_glyph_fallback():
    assert host_app.planeswalker_glyph("") == host_app.PLANESWALKER_CODEPOINT_FALLBACK


def _cached_mana_font():
    import mtg_wallpapers

    ttf, css = mtg_wallpapers.MANA_DIR / "mana.ttf", mtg_wallpapers.MANA_DIR / "mana.css"
    return (ttf, css) if ttf.exists() and css.exists() else None


@pytest.mark.skipif(_cached_mana_font() is None, reason="Mana font not cached (run mtg_wallpapers.py once)")
def test_planeswalker_icon_renders_from_font():
    files = _cached_mana_font()
    for light, expected in ((False, (255, 255, 255)), (True, (0, 0, 0))):
        img = host_app.planeswalker_icon_image(64, light_background=light, font_files=files)
        assert img.size == (64, 64) and img.mode == "RGBA"
        alpha = img.getchannel("A")
        bbox = alpha.getbbox()
        # Fills the icon (scaled to ~94%), and is noticeably taller than
        # the placeholder dot would be.
        assert bbox[3] - bbox[1] >= 56
        assert img.getpixel((32, 40))[:3] == expected


def test_planeswalker_icon_placeholder_when_font_missing(tmp_path, caplog):
    img = host_app.planeswalker_icon_image(32, font_files=(tmp_path / "no.ttf", tmp_path / "no.css"))
    assert img.size == (32, 32)
    assert "placeholder" in caplog.text


# --- tray menu wiring ---------------------------------------------------

class _MenuItem:
    def __init__(self, text, action, checked=None, enabled=True, visible=True):
        self.text, self.action, self.checked = text, action, checked or (lambda item: None)
        self.enabled, self.visible = enabled, visible

    @property
    def label(self):
        return self.text(self) if callable(self.text) else self.text

    def __call__(self, icon):
        self.action(icon, self)


class _Menu(list):
    SEPARATOR = object()

    def __init__(self, *items):
        super().__init__(items)


class _Icon:
    def __init__(self, name, image, title, menu):
        self.icon, self.title, self.menu, self.stopped = image, title, menu, False

    def stop(self):
        self.stopped = True


@pytest.fixture
def fake_pystray(monkeypatch, tmp_path):
    # The real pystray needs a display (X11 here, Win32 on Windows).
    monkeypatch.setattr(host_app, "pystray",
                        types.SimpleNamespace(Menu=_Menu, MenuItem=_MenuItem, Icon=_Icon), raising=False)
    monkeypatch.setattr(host_app, "planeswalker_icon_image", lambda *a, **k: Image.new("RGBA", (64, 64)))
    while not host_app.UI_ACTIONS.empty():
        host_app.UI_ACTIONS.get()


def _drain():
    out = []
    while not host_app.UI_ACTIONS.empty():
        out.append(host_app.UI_ACTIONS.get())
    return out


def _state(**extra):
    return {"cfg": dict(host_app.DEFAULTS), "paused": False, "rgb_status": None, "openrgb_ready": True, **extra}


def _items(icon):
    return [i for i in icon.menu if i is not _Menu.SEPARATOR]


def test_tray_menu_items_and_checked_state(fake_pystray):
    state = _state()
    items = _items(host_app.build_tray_icon(state))
    assert [i.label for i in items] == ["RGB sync is off", "RGB sync", "Pause rotation", "Skip to next card",
                                        "Set up OpenRGB (fans, RAM, motherboard)...",
                                        "Open config file", "Open log file", "Quit"]
    status, rgb, pause = items[0], items[1], items[2]
    assert status.enabled is False
    assert rgb.checked(None) is False and pause.checked(None) is False
    state["cfg"]["rgb_override_enabled"] = True
    state["paused"] = True
    assert rgb.checked(None) is True and pause.checked(None) is True


def test_tray_status_line_and_setup_visibility(fake_pystray):
    state = _state(openrgb_ready=False)
    items = _items(host_app.build_tray_icon(state))
    status, setup = items[0], items[4]
    assert setup.visible(None) is True
    state["openrgb_ready"] = True
    assert setup.visible(None) is False
    state["cfg"]["rgb_override_enabled"] = True
    assert status.label == "OpenRGB: ...  |  Razer: ..."
    state["rgb_status"] = {"openrgb": "5 devices", "razer": "connected"}
    assert status.label == "OpenRGB: 5 devices  |  Razer: connected"


def test_tray_clicks_only_enqueue(fake_pystray):
    icon = host_app.build_tray_icon(_state())
    for item in _items(icon):
        if item.enabled:
            item(icon)
    assert _drain() == [("toggle_rgb",), ("toggle_pause",), ("skip",), ("setup_openrgb",),
                        ("open_config",), ("open_log",), ("quit",)]
    assert icon.stopped  # Quit also ends the tray's own loop


# --- RGB worker ---------------------------------------------------------

class _RecordingRgb:
    def __init__(self, delay=0.0):
        self.calls, self.delay = [], delay
        self.gate = threading.Event()
        self.gate.set()

    def set_enabled(self, value):
        self.gate.wait()
        self.calls.append(("enable", value))

    def push(self, color):
        self.gate.wait()
        time.sleep(self.delay)
        self.calls.append(("push", color))


def test_rgb_worker_coalesces_pushes_without_reordering():
    rgb = _RecordingRgb()
    rgb.gate.clear()  # hold the worker so everything below queues up
    worker = host_app.RgbWorker(rgb)
    worker.set_enabled(True)
    for c in [(1, 0, 0), (2, 0, 0), (3, 0, 0)]:
        worker.push(c)
    worker.set_enabled(False)
    worker.push((4, 0, 0))
    rgb.gate.set()
    worker.close()
    # pushes 1-2 collapse into 3; the disable stays between 3 and 4;
    # close() ends with its own synchronous disable.
    assert rgb.calls == [("enable", True), ("push", (3, 0, 0)), ("enable", False),
                         ("push", (4, 0, 0)), ("enable", False)]


def test_rgb_worker_survives_backend_exception():
    class Boom(_RecordingRgb):
        def push(self, color):
            raise RuntimeError("synapse went away")

    rgb = Boom()
    worker = host_app.RgbWorker(rgb)
    worker.push((1, 2, 3))
    worker.set_enabled(True)
    worker.close()
    assert ("enable", True) in rgb.calls


def test_rgb_worker_reports_status_after_enable():
    class WithStatus(_RecordingRgb):
        def status(self):
            return {"openrgb": "2 devices", "razer": "connected"}

    seen = []
    worker = host_app.RgbWorker(WithStatus(), on_status=lambda st, enabled: seen.append((st, enabled)))
    worker.set_enabled(True)
    worker.push((1, 1, 1))
    worker.set_enabled(False)
    worker.close()
    # The enabled flag is what lets the host notify only after turning sync ON.
    assert seen == [({"openrgb": "2 devices", "razer": "connected"}, True),
                    ({"openrgb": "2 devices", "razer": "connected"}, False)]


def test_rgb_worker_never_blocks_the_caller():
    rgb = _RecordingRgb(delay=0.5)
    worker = host_app.RgbWorker(rgb)
    start = time.monotonic()
    worker.push((1, 1, 1))
    worker.push((2, 2, 2))
    assert time.monotonic() - start < 0.05
    worker.close()


# --- non-Windows fallbacks ----------------------------------------------

def test_non_windows_stubs():
    assert host_app.list_monitors()[0]["primary"] is True
    assert host_app.acquire_single_instance() is True
    assert host_app.taskbar_is_light() is False


def test_tray_menu_rebuilds_on_right_click_before_showing(monkeypatch):
    calls = []

    class Base:
        def __init__(self, *args):
            pass

        def _update_menu(self):
            calls.append("rebuild")

        def _on_notify(self, wparam, lparam):
            calls.append(("show", lparam))

    monkeypatch.setattr(host_app, "pystray", types.SimpleNamespace(Icon=Base), raising=False)
    monkeypatch.setattr(host_app.sys, "platform", "win32")
    icon = host_app.tray_icon_class()()
    icon._on_notify(0, 0x0205)  # right-click: rebuild first, then pystray shows it
    icon._on_notify(0, 0x0202)  # left-click: no rebuild
    assert calls == ["rebuild", ("show", 0x0205), ("show", 0x0202)]


def test_tray_icon_class_falls_back_without_pystray_internals(monkeypatch):
    class Base:
        pass

    monkeypatch.setattr(host_app, "pystray", types.SimpleNamespace(Icon=Base), raising=False)
    monkeypatch.setattr(host_app.sys, "platform", "win32")
    assert host_app.tray_icon_class() is Base
