"""Pure-logic tests for wallwalker.py - everything that doesn't need a
display, Win32, or real RGB hardware. Run with: python -m pytest"""
import json
import sys
import re
import threading
import time
import types
from pathlib import Path

import pytest
from PIL import Image

import wallwalker


@pytest.fixture
def config_path(tmp_path, monkeypatch):
    path = tmp_path / "host_config.json"
    monkeypatch.setattr(wallwalker, "CONFIG_PATH", path)
    return path


# --- config -------------------------------------------------------------

def test_read_config_defaults_when_missing(config_path):
    assert wallwalker.read_config() == wallwalker.DEFAULTS


def test_read_config_merges_valid_file(config_path):
    config_path.write_text(json.dumps({"interval_seconds": 5, "wallpaper_dir": "C:/x"}))
    cfg = wallwalker.read_config()
    assert cfg["interval_seconds"] == 5 and cfg["wallpaper_dir"] == "C:/x"
    assert cfg["shuffle"] is True  # untouched default


def test_read_config_tolerates_bom(config_path):
    config_path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"interval_seconds": 7}).encode())
    assert wallwalker.read_config()["interval_seconds"] == 7


def test_read_config_invalid_json_falls_back_and_names_line(config_path, caplog):
    # The exact mistake from the first real run: an unquoted Windows path.
    config_path.write_text('{\n  "wallpaper_dir": C:\\Users\\me\\wallpapers,\n}')
    assert wallwalker.read_config() == wallwalker.DEFAULTS
    assert "offending line 2" in caplog.text


def test_save_config_value_preserves_other_keys(config_path):
    config_path.write_text(json.dumps({"interval_seconds": 30}))
    wallwalker.save_config_value("rgb_override_enabled", True, {})
    assert json.loads(config_path.read_text()) == {"interval_seconds": 30, "rgb_override_enabled": True}


def test_save_config_value_backs_up_unparsable_file(config_path):
    broken = '{"wallpaper_dir": C:\\bad}'
    config_path.write_text(broken)
    wallwalker.save_config_value("rgb_override_enabled", True, dict(wallwalker.DEFAULTS))
    assert config_path.with_name("host_config.json.bak").read_text() == broken
    assert json.loads(config_path.read_text())["rgb_override_enabled"] is True


# --- picking images -----------------------------------------------------

def test_pick_next_shuffle_avoids_recent():
    files = [Path(f"{c}.jpg") for c in "abcde"]
    recent = []
    picks = [wallwalker.pick_next(files, recent, True) for _ in range(5)]
    assert sorted(picks) == sorted(files)  # all five shown before any repeat


def test_pick_next_sequential_walks_in_order_and_wraps():
    files = [Path(f"{c}.jpg") for c in "cab"]  # deliberately unsorted
    cursor = [-1]
    picks = [wallwalker.pick_next(files, [], False, cursor).stem for _ in range(4)]
    assert picks == ["a", "b", "c", "a"]


def test_pick_next_empty():
    assert wallwalker.pick_next([], [], True) is None


def test_list_images_filters_extensions(tmp_path):
    for name in ("a.jpg", "b.PNG", "c.jpeg", "notes.txt", "manifest.js"):
        (tmp_path / name).write_bytes(b"")
    assert sorted(p.name for p in wallwalker.list_images(tmp_path)) == ["a.jpg", "b.PNG", "c.jpeg"]
    assert wallwalker.list_images(tmp_path / "missing") == []


# --- image fitting and colors ------------------------------------------

def test_fit_to_screen_same_size_is_untouched():
    img = Image.new("RGB", (1920, 1080), (10, 20, 30))
    assert wallwalker.fit_to_screen(img, (1920, 1080)) is img


def test_fit_to_screen_letterboxes_without_stretching():
    img = Image.new("RGB", (1920, 1080), (200, 0, 0))  # 16:9 onto 16:10
    out = wallwalker.fit_to_screen(img, (1920, 1200))
    assert out.size == (1920, 1200)
    assert out.getpixel((960, 5)) == (0, 0, 0)       # black bar on top
    assert out.getpixel((960, 600))[0] > 190         # image intact in the middle


def test_fit_to_screen_portrait_monitor():
    out = wallwalker.fit_to_screen(Image.new("RGB", (1920, 1080), (0, 200, 0)), (1080, 1920))
    assert out.size == (1080, 1920)
    assert out.getpixel((540, 10)) == (0, 0, 0)


def test_dominant_colors_ranks_by_area():
    img = Image.new("RGB", (100, 100), (0, 0, 200))
    img.paste((0, 200, 0), (0, 0, 100, 40))
    colors = wallwalker.dominant_colors(img)
    assert colors[0] == (0, 0, 200) and colors[1] == (0, 200, 0)


def test_dominant_colors_ignores_near_black():
    assert wallwalker.dominant_colors(Image.new("RGB", (50, 50), (10, 10, 10))) == []


def test_saturate():
    assert wallwalker.saturate((100, 150, 200), 1.0) == (100, 150, 200)
    assert wallwalker.saturate((100, 150, 200), 2.0) == (50, 150, 250)
    assert wallwalker.saturate((0, 120, 240), 3.0) == (0, 120, 255)  # avg 120; 480 clamps to 255


# --- planeswalker icon --------------------------------------------------

def test_planeswalker_glyph_from_comma_joined_rule():
    css = '.ms-p::before {\n  content: "\\e618";\n}\n' \
          '.ms-planeswalker::before, .ms-watermark-planeswalker::before {\n  content: "\\e623";\n}\n'
    assert wallwalker.planeswalker_glyph(css) == "\ue623"


def test_planeswalker_glyph_fallback():
    assert wallwalker.planeswalker_glyph("") == wallwalker.PLANESWALKER_CODEPOINT_FALLBACK


def _cached_mana_font():
    import mtg_wallpapers

    ttf, css = mtg_wallpapers.MANA_DIR / "mana.ttf", mtg_wallpapers.MANA_DIR / "mana.css"
    return (ttf, css) if ttf.exists() and css.exists() else None


@pytest.mark.skipif(_cached_mana_font() is None, reason="Mana font not cached (run mtg_wallpapers.py once)")
def test_planeswalker_icon_renders_from_font():
    files = _cached_mana_font()
    for light, expected in ((False, (255, 255, 255)), (True, (0, 0, 0))):
        img = wallwalker.planeswalker_icon_image(64, light_background=light, font_files=files)
        assert img.size == (64, 64) and img.mode == "RGBA"
        alpha = img.getchannel("A")
        bbox = alpha.getbbox()
        # Fills the icon (scaled to ~94%), and is noticeably taller than
        # the placeholder dot would be.
        assert bbox[3] - bbox[1] >= 56
        assert img.getpixel((32, 40))[:3] == expected


def test_planeswalker_icon_placeholder_when_font_missing(tmp_path, caplog):
    img = wallwalker.planeswalker_icon_image(32, font_files=(tmp_path / "no.ttf", tmp_path / "no.css"))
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
    monkeypatch.setattr(wallwalker, "pystray",
                        types.SimpleNamespace(Menu=_Menu, MenuItem=_MenuItem, Icon=_Icon), raising=False)
    monkeypatch.setattr(wallwalker, "planeswalker_icon_image", lambda *a, **k: Image.new("RGBA", (64, 64)))
    while not wallwalker.UI_ACTIONS.empty():
        wallwalker.UI_ACTIONS.get()


def _drain():
    out = []
    while not wallwalker.UI_ACTIONS.empty():
        out.append(wallwalker.UI_ACTIONS.get())
    return out


def _state(**extra):
    return {"cfg": dict(wallwalker.DEFAULTS), "paused": False, "rgb_status": None, "openrgb_ready": True, **extra}


def _items(icon):
    """Every item, with submenus (Tools) flattened in place."""
    out = []

    def walk(menu):
        for i in menu:
            if i is _Menu.SEPARATOR:
                continue
            if isinstance(i.action, _Menu):
                walk(i.action)
            else:
                out.append(i)
    walk(icon.menu)
    return out


def test_tray_menu_items_and_checked_state(fake_pystray):
    state = _state()
    items = _items(wallwalker.build_tray_icon(state))
    assert [i.label for i in items] == ["RGB sync is off", "RGB sync", "Pause rotation", "Show a card...",
                                        "Appearance...", "Follow Scryfall", "Skip to next card",
                                        *["Open on Scryfall", "Never show this card", "Turn left", "Turn right", "Turn upside down"] * 4,
                                        "Set up OpenRGB (fans, RAM, motherboard)...",
                                        "", "Refresh card library", "Stop library refresh",
                                        "Unblock all cards (0)", "Filter cards...", "Share card turns (0)...", "Fix lighting conflicts...", "Open wallpaper folder",
                                        "Open config file", "Open log file", "Install update", "What's new...",
                                        "Check for updates", "Restart", "Quit",
                                        f"About: v{wallwalker.__version__}"]
    status, rgb, pause = items[0], items[1], items[2]
    assert status.enabled is False
    assert rgb.checked(None) is False and pause.checked(None) is False
    state["cfg"]["rgb_override_enabled"] = True
    state["paused"] = True
    assert rgb.checked(None) is True and pause.checked(None) is True
    state["paused"] = False
    state["held"] = lambda: True     # a manual hold also shows as paused
    assert pause.checked(None) is True


def test_tray_status_line_and_setup_visibility(fake_pystray):
    state = _state(openrgb_ready=False)
    items = _items(wallwalker.build_tray_icon(state))
    status = items[0]
    setup = next(i for i in items if i.label.startswith("Set up OpenRGB"))
    assert setup.visible(None) is True
    state["openrgb_ready"] = True
    assert setup.visible(None) is False
    state["cfg"]["rgb_override_enabled"] = True
    assert status.label == "OpenRGB: ...  |  Razer: ..."
    state["rgb_status"] = {"openrgb": "5 devices", "razer": "connected"}
    assert status.label == "OpenRGB: 5 devices  |  Razer: connected"


def test_tray_clicks_only_enqueue(fake_pystray):
    icon = wallwalker.build_tray_icon(_state())
    for item in _items(icon):
        if item.enabled:
            item(icon)
    assert _drain() == [("toggle_rgb",), ("toggle_pause",), ("picker",), ("appearance",), ("toggle_scryfall",), ("skip",),
                        *[a for i in range(4) for a in (("card_open", i), ("card_block", i), ("card_turn", i, 90),
                                                         ("card_turn", i, 270), ("card_turn", i, 180))],
                        ("setup_openrgb",),
                        ("library_refresh",), ("library_stop",), ("unblock_all",), ("card_filter",), ("share_turns",), ("fix_conflicts",),
                        ("open_wallpapers",),
                        ("open_config",), ("open_log",), ("update_install",), ("update_review",), ("update_check",),
                        ("restart", "tray"), ("quit",)]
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
    worker = wallwalker.RgbWorker(rgb)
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
    worker = wallwalker.RgbWorker(rgb)
    worker.push((1, 2, 3))
    worker.set_enabled(True)
    worker.close()
    assert ("enable", True) in rgb.calls


def test_rgb_worker_reports_status_after_enable():
    class WithStatus(_RecordingRgb):
        def status(self):
            return {"openrgb": "2 devices", "razer": "connected"}

    seen = []
    worker = wallwalker.RgbWorker(WithStatus(), on_status=lambda st, enabled: seen.append((st, enabled)))
    worker.set_enabled(True)
    worker.push((1, 1, 1))
    worker.set_enabled(False)
    worker.close()
    # The enabled flag is what lets the host notify only after turning sync ON.
    assert seen == [({"openrgb": "2 devices", "razer": "connected"}, True),
                    ({"openrgb": "2 devices", "razer": "connected"}, False)]


def test_rgb_worker_never_blocks_the_caller():
    rgb = _RecordingRgb(delay=0.5)
    worker = wallwalker.RgbWorker(rgb)
    start = time.monotonic()
    worker.push((1, 1, 1))
    worker.push((2, 2, 2))
    assert time.monotonic() - start < 0.05
    worker.close()


# --- non-Windows fallbacks ----------------------------------------------

@pytest.mark.skipif(sys.platform == "win32", reason="checks the non-Windows fallbacks")
def test_non_windows_stubs():
    assert wallwalker.list_monitors()[0]["primary"] is True
    assert wallwalker.acquire_single_instance() is True
    assert wallwalker.taskbar_is_light() is False


def test_tray_menu_rebuilds_on_right_click_before_showing(monkeypatch):
    calls = []

    class Base:
        def __init__(self, *args):
            pass

        def _update_menu(self):
            calls.append("rebuild")

        def _on_notify(self, wparam, lparam):
            calls.append(("show", lparam))

    monkeypatch.setattr(wallwalker, "pystray", types.SimpleNamespace(Icon=Base), raising=False)
    monkeypatch.setattr(wallwalker.sys, "platform", "win32")
    icon = wallwalker.tray_icon_class()()
    icon._on_notify(0, 0x0205)  # right-click: rebuild first, then pystray shows it
    icon._on_notify(0, 0x0202)  # left-click: no rebuild
    assert calls == ["rebuild", ("show", 0x0205), ("show", 0x0202)]


def test_tray_icon_class_falls_back_without_pystray_internals(monkeypatch):
    class Base:
        pass

    monkeypatch.setattr(wallwalker, "pystray", types.SimpleNamespace(Icon=Base), raising=False)
    monkeypatch.setattr(wallwalker.sys, "platform", "win32")
    assert wallwalker.tray_icon_class() is Base


# --- rotation and double-faced cards ------------------------------------

class _Sched:
    """Fake after()/after_cancel(): records timers, run() fires the earliest."""
    def __init__(self):
        self.now, self.timers, self._id = 0, {}, 0

    def after(self, ms, fn):
        self._id += 1
        self.timers[self._id] = (self.now + ms, fn)
        return self._id

    def cancel(self, tid):
        self.timers.pop(tid, None)

    def run(self):
        tid = min(self.timers, key=lambda t: self.timers[t][0])
        when, fn = self.timers.pop(tid)
        self.now = when
        fn()
        return when


class _Win:
    def __init__(self, index, left):
        self.index, self.monitor, self.shown = index, {"left": left, "top": 0}, []

    def show(self, path):
        self.shown.append(path.name)


def _library_dir(tmp_path, names):
    for n in names:
        (tmp_path / n).write_bytes(b"")
    return tmp_path


FRONT = "Delver of Secrets [ISD-51] face1 11223344.jpg"
BACK = "Insectile Aberration [ISD-51] face2 11223344.jpg"


def _rotator(tmp_path, names, cfg=None, n=2):
    d = _library_dir(tmp_path, names)
    cfg = {**wallwalker.DEFAULTS, "wallpaper_dir": str(d), **(cfg or {})}
    # Deliberately created primary-first/out of physical order, like list_monitors().
    wins = [_Win(i, left) for i, left in enumerate([0, 1920, -1920][:n])]
    sched = _Sched()
    paused = {"v": False}
    rot = wallwalker.Rotator(wins, get_cfg=lambda: cfg, is_paused=lambda: paused["v"],
                           after=sched.after, cancel=sched.cancel)
    return rot, wins, sched, paused, cfg


def test_face_key_and_library_pairs(tmp_path):
    assert wallwalker.face_key(FRONT) == (("ISD-51", "11223344"), 1)
    assert wallwalker.face_key("Lightning Bolt [M10-146] aabbccdd.jpg") is None
    lib = wallwalker.Library()
    lib.refresh(_library_dir(tmp_path, [FRONT, BACK, "Lightning Bolt [M10-146] aabbccdd.jpg",
                                        "Lone Face [XYZ-1] face1 99999999.jpg"]))
    assert [p.name for p in lib.faces_of(tmp_path / BACK)] == [FRONT, BACK]
    # A face whose sibling is missing counts as a normal single card.
    assert sorted(p.name for p in lib.singles) == ["Lightning Bolt [M10-146] aabbccdd.jpg",
                                                   "Lone Face [XYZ-1] face1 99999999.jpg"]


def test_sync_mode_advances_all_monitors_together(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(10)])
    rot.start()
    assert sched.run() == 0
    assert [len(w.shown) for w in wins] == [1, 1]
    assert sched.run() == 60_000  # one timer drives both
    assert [len(w.shown) for w in wins] == [2, 2]
    assert len(sched.timers) == 1


def test_no_card_on_two_monitors_at_once(tmp_path):
    # Tiny library: everything ends up in the 20-card recent window fast,
    # which is exactly when duplicates used to slip through.
    rot, wins, sched, _, _ = _rotator(tmp_path, [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(3)])
    rot.start()
    for _ in range(200):
        sched.run()
        assert wins[0].shown[-1] != wins[1].shown[-1]


def test_cascade_mode_offsets_monitors_left_to_right(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(10)],
                                      {"rotation_mode": "cascade", "cascade_seconds": 3}, n=3)
    rot.start()
    order = []
    for _ in range(3):
        sched.run()
        order.append((sched.now, [len(w.shown) for w in wins]))
    # Physical order is left -1920 (win 2), 0 (win 0), 1920 (win 1), 3s apart.
    assert order == [(0, [0, 0, 1]), (3000, [1, 0, 1]), (6000, [1, 1, 1])]


def test_dfc_front_left_back_right_in_sync(tmp_path, monkeypatch):
    rot, wins, sched, _, _ = _rotator(tmp_path, [FRONT, BACK] + [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(5)])
    # Force the lead to draw the BACK face: it should still show the front.
    monkeypatch.setattr(wallwalker, "pick_next", lambda pool, recent, shuffle, cursor=None:
                        tmp_path / BACK if any(p.name == BACK for p in pool) else pool[0])
    rot.start()
    sched.run()
    assert wins[0].shown == [FRONT] and wins[1].shown == [BACK]


def test_dfc_back_follows_one_step_later_in_cascade(tmp_path, monkeypatch):
    rot, wins, sched, _, _ = _rotator(tmp_path, [FRONT, BACK, "Bolt [M10-1] 0000000a.jpg"],
                                      {"rotation_mode": "cascade", "cascade_seconds": 3})
    monkeypatch.setattr(wallwalker, "pick_next", lambda pool, recent, shuffle, cursor=None:
                        tmp_path / FRONT if any(p.name == FRONT for p in pool) else pool[0])
    rot.start()
    sched.run()  # lead (left) at t=0
    assert wins[0].shown == [FRONT] and wins[1].shown == []
    sched.run()  # right neighbour at t=3s takes the queued back face
    assert wins[1].shown == [BACK]


def test_non_lead_monitor_never_draws_a_lone_face(tmp_path):
    names = [FRONT, BACK, "Bolt [M10-1] 0000000a.jpg", "Shock [M10-2] 0000000b.jpg"]
    rot, wins, sched, _, _ = _rotator(tmp_path, names)
    rot.start()
    for _ in range(40):
        sched.run()
        right = wins[1].shown[-1]
        if right in (FRONT, BACK):
            assert right == BACK and wins[0].shown[-1] == FRONT  # only ever as the pair's back


def test_dfc_pairs_off_or_single_monitor_shows_faces_individually(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, [FRONT, BACK], n=1)
    rot.start()
    sched.run()
    assert wins[0].shown[0] in (FRONT, BACK) and not rot.queued


def test_pause_holds_and_skip_forces(tmp_path):
    rot, wins, sched, paused, _ = _rotator(tmp_path, [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(5)])
    rot.start()
    sched.run()
    paused["v"] = True
    sched.run()
    sched.run()
    assert [len(w.shown) for w in wins] == [1, 1]  # held while paused
    rot.skip()
    assert [len(w.shown) for w in wins] == [2, 2]  # skip advances even while paused
    assert len(sched.timers) == 1


def test_library_rescans_only_when_folder_changes(tmp_path, monkeypatch):
    _library_dir(tmp_path, ["A [S-1] 00000001.jpg"])
    calls = []
    real = wallwalker.list_images
    monkeypatch.setattr(wallwalker, "list_images", lambda d: calls.append(d) or real(d))
    lib = wallwalker.Library()
    lib.refresh(tmp_path)
    lib.refresh(tmp_path)
    assert len(calls) == 1
    import os
    (tmp_path / "B [S-2] 00000002.jpg").write_bytes(b"")
    os.utime(tmp_path, (time.time() + 5, time.time() + 5))  # guarantee a visible mtime change
    lib.refresh(tmp_path)
    assert len(calls) == 2 and len(lib.files) == 2



# --- self-restart on code updates ---------------------------------------

class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _watcher(validate=lambda: (True, "")):
    mtimes = {"wallwalker.py": 1.0, "rgb_sync.py": 1.0}
    clock = _Clock()
    w = wallwalker.CodeWatcher(lambda: dict(mtimes), validate, clock=clock, settle_seconds=3)
    return w, mtimes, clock


def test_code_watcher_quiet_when_nothing_changes():
    w, _, clock = _watcher()
    for _ in range(5):
        clock.t += 2
        assert w.poll() is None


def test_code_watcher_waits_for_pull_to_settle_then_restarts():
    w, mtimes, clock = _watcher()
    mtimes["wallwalker.py"] = 2.0          # git pull writes the first file
    assert w.poll() is None
    clock.t += 2
    mtimes["rgb_sync.py"] = 2.0          # ...and another, two seconds later
    assert w.poll() is None
    clock.t += 2
    assert w.poll() is None              # only 2s since the last change
    clock.t += 2
    assert w.poll() == ("restart", ["rgb_sync.py", "wallwalker.py"])


def test_code_watcher_reports_broken_once_and_keeps_running():
    calls = []
    w, mtimes, clock = _watcher(validate=lambda: calls.append(1) or (False, "ModuleNotFoundError: No module named 'x'"))
    mtimes["wallwalker.py"] = 2.0
    w.poll()
    clock.t += 4
    assert w.poll() == ("broken", "ModuleNotFoundError: No module named 'x'")
    for _ in range(3):
        clock.t += 4
        assert w.poll() is None          # not re-reported, not re-validated
    assert len(calls) == 1
    # A fix lands (another pull): validated again, and this time restarts.
    w.validate = lambda: (True, "")
    mtimes["wallwalker.py"] = 3.0
    w.poll()
    clock.t += 4
    assert w.poll() == ("restart", ["wallwalker.py"])


def test_validate_code_against_this_repo():
    ok, detail = wallwalker.validate_code()
    assert ok, detail


def test_crossfade_finishes_on_time_on_a_slow_machine(monkeypatch):
    """Simulates a machine where every frame costs 75ms (vs a 33ms budget at
    30 fps): the fade must still end at ~transition_seconds, with fewer
    frames, and blend progress must only move forward."""
    now = {"t": 100.0}
    monkeypatch.setattr(wallwalker.time, "monotonic", lambda: now["t"])
    alphas = []
    monkeypatch.setattr(Image, "blend", lambda a, b, alpha: alphas.append(alpha) or b)

    queue = []
    win = types.SimpleNamespace(after=lambda ms, fn: queue.append((ms, fn)), winfo_exists=lambda: 1)
    mw = object.__new__(wallwalker.MonitorWindow)
    shown = []

    def fake_show(img):
        now["t"] += 0.075            # rendering a frame is slow
        shown.append(img)
        mw.shown_img = img

    mw.win, mw.index, mw._fade_gen = win, 0, 0
    mw.alive = lambda: True       # the real one also checks the native window on Windows
    mw.cfg = {"transition_seconds": 1.5, "transition_fps": 30}
    mw._show = fake_show
    a, b = Image.new("RGB", (4, 4), (0, 0, 0)), Image.new("RGB", (4, 4), (255, 255, 255))
    mw.shown_img, mw.current_img = a, a
    began = now["t"]
    mw._crossfade_to(b)
    while queue:
        ms, fn = queue.pop(0)
        now["t"] += ms / 1000
        fn()
    assert shown[-1] is b
    assert 1.5 <= now["t"] - began <= 1.5 + 0.2          # on schedule, not 45 x 75ms = 3.4s
    assert len(alphas) < 30 and alphas == sorted(alphas)  # fewer frames, monotonic progress


# --- showing specific cards ----------------------------------------------

LIB = [FRONT, BACK,
       "Lightning Bolt [M10-146] aaaa0001.jpg", "Lightning Bolt [2X2-117] aaaa0002.jpg",
       "Lightning Helix [RAV-213] aaaa0003.jpg", "Shock [M19-156] aaaa0004.jpg"]


def _lib(tmp_path):
    lib = wallwalker.Library()
    lib.refresh(_library_dir(tmp_path, LIB))
    return lib


def test_search_ranks_exact_then_prefix_and_lists_dfc_once(tmp_path):
    lib = _lib(tmp_path)
    labels = [e[0] for e in lib.search("lightning")]
    assert labels[:2] == ["Lightning Bolt (2X2-117)", "Lightning Bolt (M10-146)"] or labels[0].startswith("Lightning")
    assert [e[0] for e in lib.search("lightning bolt")][0].startswith("Lightning Bolt")
    dfc = [e[0] for e in lib.entries() if "//" in e[0]]
    assert dfc == ["Delver of Secrets // Insectile Aberration (ISD-51)"]
    assert [e[0] for e in lib.search("insectile")] == dfc  # findable by its back face too


def test_find_card_exact_set_back_face_and_partial(tmp_path):
    lib = _lib(tmp_path)
    assert lib.find_card("Lightning Bolt").name.startswith("Lightning Bolt")
    assert lib.find_card("lightning bolt", set_code="M10").name == "Lightning Bolt [M10-146] aaaa0001.jpg"
    assert lib.find_card("Insectile Aberration").name == BACK            # the face asked for
    assert lib.find_card("Delver of Secrets // Insectile Aberration").name == FRONT
    assert lib.find_card("helix").name.startswith("Lightning Helix")     # partial
    assert lib.find_card("Nonexistent Card") is None


def test_resolve_request_variants_and_errors(tmp_path):
    lib = _lib(tmp_path)
    kind, path, target, when, hold = wallwalker.resolve_request(
        {"card": "Delver of Secrets", "monitor": 2, "when": "next", "hold": True}, lib, 2)
    assert (kind, path.name, target, when, hold) == ("show", FRONT, 1, "next", True)
    assert wallwalker.resolve_request({"card": "Delver of Secrets", "face": 2}, lib, 2)[1].name == BACK
    assert wallwalker.resolve_request({"file": "Shock [M19-156] aaaa0004.jpg"}, lib, 2)[2] == "all"
    assert wallwalker.resolve_request({"action": "resume"}, lib, 2) == ("resume",)
    assert wallwalker.resolve_request({"card": "Nope", "set": "ABC", "monitor": 1}, lib, 2) == \
        ("fetch", {"name": "Nope", "set": "ABC", "face": None}, 0, "now", False)   # not local: fetch it
    for bad, msg in [({"file": "x.jpg"}, "no file named"),
                     ({"card": "Shock", "monitor": 3}, "monitor must be"), ({"card": "Shock", "face": 2}, "has 1 face"),
                     ({"card": "Shock", "when": "later"}, "when must be"), ({}, "needs 'card' or 'file'"),
                     ({"action": "dance"}, "unknown action")]:
        with pytest.raises(ValueError, match=msg):
            wallwalker.resolve_request(bad, lib, 2)


def test_display_all_spreads_dfc_and_copies_single_card(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, LIB)
    rot.library.refresh(tmp_path)
    placed = rot.display(tmp_path / BACK, "all")                 # even asking via the back face
    assert placed == {0: FRONT, 1: BACK}
    assert wins[0].shown[-1] == FRONT and wins[1].shown[-1] == BACK
    rot.display(tmp_path / "Shock [M19-156] aaaa0004.jpg", "all")
    assert wins[0].shown[-1] == wins[1].shown[-1] == "Shock [M19-156] aaaa0004.jpg"


def test_display_one_monitor_now_resets_timer_next_queues(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, LIB)
    rot.start()
    sched.run()                                                   # t=0 first cycle
    sched.now = 30_000
    rot.display(tmp_path / BACK, target=1)                        # monitor 2 gets exactly the back face
    assert wins[1].shown[-1] == BACK
    assert min(t for t, _ in sched.timers.values()) == 90_000     # a full interval from "now"
    rot.display(tmp_path / "Shock [M19-156] aaaa0004.jpg", target=0, when="next")
    shown_before = list(wins[0].shown)
    assert wins[0].shown == shown_before
    sched.run()
    assert wins[0].shown[-1] == "Shock [M19-156] aaaa0004.jpg"    # consumed at the next change


def test_hold_keeps_monitor_still_and_out_of_pairing(tmp_path, monkeypatch):
    rot, wins, sched, _, _ = _rotator(tmp_path, LIB)
    rot.start()
    sched.run()
    rot.display(tmp_path / "Shock [M19-156] aaaa0004.jpg", target=1, hold=True)
    # Lead now always draws the DFC; the held right monitor must not get its back.
    monkeypatch.setattr(wallwalker, "pick_next", lambda pool, recent, shuffle, cursor=None:
                        tmp_path / FRONT if any(p.name == FRONT for p in pool) else pool[0])
    for _ in range(3):
        sched.run()
        assert wins[1].shown[-1] == "Shock [M19-156] aaaa0004.jpg"
    assert not rot.queued
    rot.resume()
    sched.run()
    assert wins[1].shown[-1] != "Shock [M19-156] aaaa0004.jpg"


def test_skip_releases_holds(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, LIB)
    rot.start()
    sched.run()
    rot.display(tmp_path / "Shock [M19-156] aaaa0004.jpg", target=0, hold=True)
    rot.skip()
    assert not rot.held


def test_cli_show_writes_request_host_reads_it(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(wallwalker, "REQUESTS_DIR", tmp_path / "requests")
    assert wallwalker.cli(["show", "Delver of Secrets", "--monitor", "2", "--hold"]) == 0
    assert wallwalker.cli(["resume"]) == 0
    assert list((tmp_path / "requests").glob("*.tmp")) == []      # renamed into place, never half-written
    reqs = wallwalker.take_requests()
    assert reqs == [{"action": "show", "card": "Delver of Secrets", "monitor": "2", "when": "now", "hold": True},
                    {"action": "resume"}]
    assert wallwalker.take_requests() == []                         # consumed


def test_cli_find(tmp_path, monkeypatch, capsys):
    d = _library_dir(tmp_path, LIB)
    monkeypatch.setattr(wallwalker, "read_config", lambda: {**wallwalker.DEFAULTS, "wallpaper_dir": str(d)})
    assert wallwalker.cli(["find", "bolt"]) == 0
    out = capsys.readouterr().out
    assert "Lightning Bolt (M10-146)" in out and "Shock" not in out
    assert wallwalker.cli(["find", "zzzz"]) == 1


def test_take_requests_skips_garbage(tmp_path, monkeypatch):
    monkeypatch.setattr(wallwalker, "REQUESTS_DIR", tmp_path)
    (tmp_path / "1.json").write_text("{not json")
    (tmp_path / "2.json").write_text('{"action": "skip"}')
    assert wallwalker.take_requests() == [{"action": "skip"}]
    assert list(tmp_path.iterdir()) == []



# --- follow Scryfall ------------------------------------------------------

EDGE_TITLE = ("Delver of Secrets // Insectile Aberration \u00b7 Innistrad (ISD) #51 \u00b7 Scryfall Magic The Gathering "
              "Search and 2 more pages - Personal - Microsoft\u200b Edge")


def test_parse_scryfall_title():
    assert wallwalker.parse_scryfall_title(EDGE_TITLE) == {
        "name": "Delver of Secrets // Insectile Aberration", "set": "ISD", "number": "51"}
    assert wallwalker.parse_scryfall_title(
        "Sol Ring \u00b7 Commander 2021 (c21) #263p \u00b7 Scryfall Magic The Gathering Search")["number"] == "263p"
    assert wallwalker.parse_scryfall_title("lightning bolt \u00b7 Scryfall Magic The Gathering Search") is None  # search page
    assert wallwalker.parse_scryfall_title("Inbox - Outlook") is None
    assert wallwalker.parse_scryfall_title("") is None


def test_scryfall_follower_show_dedupe_and_leave():
    f = wallwalker.ScryfallFollower()
    assert f.feed(EDGE_TITLE)[0] == "show"
    assert f.feed(EDGE_TITLE) is None                                   # same card: not re-shown
    assert f.feed("bolt \u00b7 Scryfall Magic The Gathering Search")[0] == "unparsed"  # search page: reported, not "left"
    assert f.feed("bolt \u00b7 Scryfall Magic The Gathering Search") is None
    assert f.feed("Discord") == ("left",)
    assert f.feed("Discord") is None
    assert f.feed(EDGE_TITLE)[0] == "show"                              # coming back shows it again


def test_scryfall_follower_reports_unrecognised_scryfall_titles_once():
    f = wallwalker.ScryfallFollower()
    odd = "Some Card - scryfall.com"
    assert f.feed(odd) == ("unparsed", odd)
    assert f.feed(odd) is None                                          # once per title
    assert f.feed("Notepad") is None                                    # other titles never surface
    for i in range(10):
        f.feed(f"Card {i} | Scryfall")
    assert len(f._unparsed) == f.MAX_UNPARSED_REPORTS                   # capped


def test_find_by_setnum_returns_front_of_dfc(tmp_path):
    lib = _lib(tmp_path)
    assert lib.find_by_setnum("ISD", "51").name == FRONT
    assert lib.find_by_setnum("isd", "51").name == FRONT
    assert lib.find_by_setnum("M10", "146").name == "Lightning Bolt [M10-146] aaaa0001.jpg"
    assert lib.find_by_setnum("XXX", "1") is None


def test_scryfall_action_from_extension_payloads():
    assert wallwalker.scryfall_action({"card": {"set": "30a", "number": "558", "slug": "mox-ruby"}}) == \
        ("scryfall", {"name": "mox ruby", "set": "30A", "number": "558"})
    assert wallwalker.scryfall_action({"left": True}) == ("scryfall_left",)
    for bad in [None, [], {}, {"card": {"set": "ISD"}}, {"card": "ISD/51"}]:
        assert wallwalker.scryfall_action(bad) is None


def test_scryfall_listener_accepts_only_the_extension():
    import urllib.request
    import urllib.error

    got = []
    server = wallwalker.start_scryfall_listener(0, got.append)
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/scryfall"

        def post(body, headers, method="POST", path="/scryfall"):
            req = urllib.request.Request(url.replace("/scryfall", path), data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json", **headers}, method=method)
            try:
                return urllib.request.urlopen(req, timeout=3).status
            except urllib.error.HTTPError as e:
                return e.code

        card = {"card": {"set": "isd", "number": "51", "slug": "delver-of-secrets"}}
        assert post(card, {"X-MTG-Wallpapers": "1"}) == 204
        assert post(card, {}) == 403                                     # a web page can't add the header
        assert post(card, {"X-MTG-Wallpapers": "1"}, method="OPTIONS") == 403  # no CORS preflight, ever
        assert post({"junk": 1}, {"X-MTG-Wallpapers": "1"}) == 400
        assert post(card, {"X-MTG-Wallpapers": "1"}, path="/other") == 403
        assert got == [("scryfall", {"name": "delver of secrets", "set": "ISD", "number": "51"})]
    finally:
        server.shutdown()



def test_scryfall_listener_falls_back_past_blocked_ports_and_answers_ping():
    import socket
    import urllib.request

    blocker = socket.socket()
    blocker.bind(("127.0.0.1", 0))
    blocker.listen()
    taken = blocker.getsockname()[1]
    try:
        server = wallwalker.start_scryfall_listener([taken, 0], lambda a: None)  # first port is busy
        assert server is not None and server.server_address[1] != taken
        req = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/ping",
                                     headers={"X-MTG-Wallpapers": "1"})
        assert urllib.request.urlopen(req, timeout=3).status == 204
        server.shutdown()
        assert wallwalker.start_scryfall_listener([taken], lambda a: None) is None
    finally:
        blocker.close()


def test_extension_and_host_agree_on_ports():
    js = (Path(wallwalker.__file__).parent / "browser-extension" / "background.js").read_text()
    ports = json.loads(re.search(r"const PORTS = (\[[^\]]*\]);", js).group(1))
    assert ports == wallwalker.DEFAULTS["scryfall_ports"]


def test_extension_has_permission_for_every_port():
    manifest = json.loads((Path(wallwalker.__file__).parent / "browser-extension" / "manifest.json").read_text())
    for port in wallwalker.DEFAULTS["scryfall_ports"]:
        assert f"http://127.0.0.1:{port}/*" in manifest["host_permissions"]



# --- streaming mode -------------------------------------------------------

def test_wallpaper_dir_in_stream_mode(tmp_path):
    cfg = {**wallwalker.DEFAULTS, "library_mode": "stream", "stream_cache_dir": str(tmp_path / "cache"),
           "wallpaper_dir": str(tmp_path / "lib")}
    assert wallwalker.wallpaper_dir(cfg) == tmp_path / "cache"
    assert wallwalker.wallpaper_dir({**cfg, "library_mode": "local"}) == tmp_path / "lib"


class _FakeFetcher:
    def __init__(self, cache_dir, max_mb=300, query=""):
        self.cache_dir, self.query = Path(cache_dir), query
        self.n, self.fail, self.evicted_with = 0, False, []

    def count(self):
        return self.n

    def fetch_random(self):
        if self.fail:
            raise OSError("offline")
        self.n += 1
        return [self.cache_dir / f"Card{self.n} [S-{self.n}] {self.n:08x}.jpg"]

    def evict(self, protect=()):
        self.evicted_with.append(list(protect))
        return 0

    def fetch_printing(self, set_code, number):
        return [self.cache_dir / f"X [{set_code}-{number}] face1 00000001.jpg",
                self.cache_dir / f"Y [{set_code}-{number}] face2 00000001.jpg"]

    def fetch_named(self, name, set_code=None):
        if name == "Nope":
            return []
        return [self.cache_dir / f"{name} [ZZZ-1] 00000002.jpg"]


def _worker(tmp_path, cfg_extra=None):
    cfg = {**wallwalker.DEFAULTS, "library_mode": "stream", "stream_cache_dir": str(tmp_path), **(cfg_extra or {})}
    posted = []
    mons = [{"left": 0, "top": 0, "width": 1920, "height": 1080, "primary": True},
            {"left": 1920, "top": 0, "width": 2560, "height": 1440, "primary": False}]
    w = wallwalker.StreamWorker(lambda: cfg, mons, lambda: ["on-screen.jpg"], posted.append,
                              fetcher_factory=_FakeFetcher)
    return w, posted, cfg


def test_stream_worker_builds_cache_fast(tmp_path):
    w, posted, _ = _worker(tmp_path)
    assert w._top_up() == 0.2                     # cache below the minimum: keep going quickly
    assert posted == [("skip",)]                  # first cards in an empty cache fill the screens
    assert w.fetcher().evicted_with == [["on-screen.jpg"]]   # what's on screen is never evicted
    while w._top_up() == 0.2:
        pass
    assert w.fetcher().count() >= 24
    assert w._top_up() == 60.0                    # then one batch per rotation interval


def test_stream_worker_backs_off_when_offline(tmp_path):
    w, posted, _ = _worker(tmp_path)
    w.fetcher().fail = True
    assert w._top_up() == 60.0 and posted == []


def test_stream_worker_on_demand_fetches(tmp_path):
    w, posted, _ = _worker(tmp_path)
    w._on_demand({"kind": "printing", "set": "ISD", "number": "51", "tag": "scryfall"})
    kind, job, paths = posted[-1]
    assert kind == "show_fetched" and len(paths) == 2 and job["tag"] == "scryfall"
    w._on_demand({"kind": "named", "name": "Nope"})
    assert posted[-1][0] == "fetch_failed"


def test_stream_worker_rebuilds_fetcher_when_settings_change(tmp_path):
    w, _, cfg = _worker(tmp_path)
    first = w.fetcher()
    assert w.fetcher() is first
    cfg["stream_query"] = "t:dragon"
    assert w.fetcher() is not first and w.fetcher().query == "t:dragon"



def test_library_mode_auto_uses_library_only_when_it_has_images(tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    cfg = {**wallwalker.DEFAULTS, "wallpaper_dir": str(lib), "stream_cache_dir": str(tmp_path / "cache")}
    assert cfg["library_mode"] == "auto"
    assert wallwalker.library_mode(cfg) == "stream"                    # empty library: stream
    assert wallwalker.wallpaper_dir(cfg) == tmp_path / "cache"
    (lib / "Card [S-1] 00000001.jpg").write_bytes(b"x")
    assert wallwalker.library_mode(cfg) == "local"                     # has images: use them
    assert wallwalker.wallpaper_dir(cfg) == lib
    assert wallwalker.library_mode({**cfg, "library_mode": "stream"}) == "stream"   # explicit wins
    assert wallwalker.library_mode({**cfg, "wallpaper_dir": str(tmp_path / "missing")}) == "stream"



# --- updates: check and prompt, install only when asked --------------------

def test_tray_update_items_appear_only_with_an_update(fake_pystray):
    state = _state()
    items = _items(wallwalker.build_tray_icon(state))
    install = next(i for i in items if callable(i.text) and "Install update" in i.label)
    review = next(i for i in items if i.text == "What's new...")
    assert install.visible(None) is False and review.visible(None) is False
    state["update"] = {"label": "3 new commits", "blocked": None}
    assert install.visible(None) is True and install.label == "Install update (3 new commits)"
    state["update"]["blocked"] = "local changes"
    assert install.visible(None) is False and review.visible(None) is True   # can still review


class _Upd:
    def __init__(self, changed=(), fail=None):
        self.changed, self.fail, self.applied = list(changed), fail, []

    def apply(self, info):
        if self.fail:
            raise self.fail
        self.applied.append(info)
        return self.changed


def _update_worker(upd):
    posted, state = [], {}
    w = wallwalker.UpdateWorker(lambda: dict(wallwalker.DEFAULTS), posted.append, state, updater=upd)
    return w, posted, state


def test_install_installs_packages_first_then_restarts(monkeypatch):
    import updater
    order = []
    monkeypatch.setattr(updater, "install_packages", lambda repo: order.append("pip"))
    monkeypatch.setattr(wallwalker, "validate_code", lambda: (order.append("validate"), (True, ""))[1])
    w, posted, state = _update_worker(_Upd(changed=["wallwalker.py", "requirements-host.txt"]))
    w._install({"label": "v1.1.0"})
    assert order == ["pip", "validate"]                 # packages before the import check
    assert posted[-1] == ("restart", "update v1.1.0 installed")
    assert state["updating"] is True                    # code watcher stays paused until the restart


def test_install_skips_pip_when_requirements_unchanged(monkeypatch):
    import updater
    monkeypatch.setattr(updater, "install_packages", lambda repo: pytest.fail("pip not needed"))
    monkeypatch.setattr(wallwalker, "validate_code", lambda: (True, ""))
    w, posted, _ = _update_worker(_Upd(changed=["wallwalker.py"]))
    w._install({"label": "x"})
    assert posted[-1][0] == "restart"


def test_failed_install_keeps_running_and_says_why(monkeypatch):
    monkeypatch.setattr(wallwalker, "validate_code", lambda: (False, "ModuleNotFoundError: nope"))
    w, posted, state = _update_worker(_Upd(changed=["wallwalker.py"]))
    w._install({"label": "x"})
    assert posted[-1][0] == "notify" and "doesn't load" in posted[-1][1]
    assert state["updating"] is False and not any(p[0] == "restart" for p in posted)


def test_check_posts_result_and_manual_up_to_date_message():
    class Checker:
        def __init__(self, result):
            self.result = result

        def check(self):
            return self.result

    w, posted, _ = _update_worker(Checker(None))
    w._check(manual=True)
    assert ("notify", "You're up to date.") in posted and posted[-1] == ("update_found", None)
    w, posted, _ = _update_worker(Checker({"label": "v2", "detail": "d", "id": "v2"}))
    w._check(manual=False)
    assert posted == [("update_found", {"label": "v2", "detail": "d", "id": "v2"})]


# --- monitors coming and going -------------------------------------------

def _mon(left, width=1920, height=1080, primary=False, top=0):
    return {"left": left, "top": top, "width": width, "height": height, "primary": primary}


def test_match_monitors_by_geometry():
    old = [_mon(0, primary=True), _mon(1920)]
    new = [_mon(1920, primary=True), _mon(-2560, width=2560, height=1440), _mon(0)]
    pairs, removed, added = wallwalker.match_monitors(old, new)
    assert sorted(pairs) == [(0, 2), (1, 0)]  # primary flag isn't part of identity
    assert removed == [] and added == [1]
    # Resolution change: same place, different size = remove + add.
    pairs, removed, added = wallwalker.match_monitors([_mon(0)], [_mon(0, width=2560, height=1440)])
    assert (pairs, removed, added) == ([], [0], [0])


def test_layout_watcher_waits_for_a_stable_layout():
    clock = {"t": 0.0}
    w = wallwalker.LayoutWatcher([_mon(0, primary=True), _mon(1920)], settle_seconds=3, clock=lambda: clock["t"])
    assert w.poll([_mon(0, primary=True), _mon(1920)]) is None   # unchanged
    assert w.poll([]) is None                                    # never act on "no monitors"
    one = [_mon(0, primary=True)]
    assert w.poll(one) is None                                   # change seen, settling
    clock["t"] = 2
    assert w.poll(one) is None
    clock["t"] = 2.5
    flicker = [_mon(0, primary=True), _mon(1920, width=1280, height=720)]
    assert w.poll(flicker) is None                               # changed again: settle restarts
    clock["t"] = 5
    assert w.poll(one) is None
    clock["t"] = 8.1
    assert w.poll(one) == one
    assert w.poll(one) is None                                   # applied once
    # Only the primary moving is a change too.
    clock["t"] = 9
    swapped = [_mon(0)]
    swapped[0]["primary"] = False
    assert w.poll(swapped) is None
    clock["t"] = 13
    assert w.poll(swapped) == swapped


def test_layout_watcher_ignores_a_blip_that_returns():
    clock = {"t": 0.0}
    layout = [_mon(0, primary=True), _mon(1920)]
    w = wallwalker.LayoutWatcher(layout, settle_seconds=3, clock=lambda: clock["t"])
    w.poll([_mon(0, primary=True)])
    clock["t"] = 2
    assert w.poll(layout) is None
    clock["t"] = 10
    assert w.poll(layout) is None


def test_pin_health():
    class W:
        def __init__(self, alive, parent, pinned):
            self._alive, self.pinned_parent, self.pinned = alive, parent, pinned

        def alive(self):
            return self._alive

    ok, dead, loose, never = W(True, 1, True), W(False, 1, True), W(True, 1, False), W(True, None, False)
    asked = []
    result = wallwalker.pin_health([ok, dead, loose, never], lambda w: asked.append(w) or w.pinned)
    assert result == ([dead], [loose])
    assert never not in asked and dead not in asked


def test_rotator_set_windows_drops_gone_and_fills_new(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(10)])
    rot.start()
    sched.run()
    rot.held.add(wins[1])
    rot.queued[wins[1]] = tmp_path / "Card0 [S-0] 00000000.jpg"
    new = _Win(2, 3840)
    added = rot.set_windows([wins[0], new])
    assert added == [new]
    assert wins[1] not in rot.on_screen and wins[1] not in rot.held and wins[1] not in rot.queued
    assert [w.index for w in rot.order] == [0, 2]
    before = list(wins[0].shown)
    rot.fill(added)
    assert len(new.shown) == 1 and new.shown[0] != wins[0].shown[-1]
    assert wins[0].shown == before                       # the unchanged monitor kept its card
    sched.run()
    assert len(new.shown) == 2 and len(wins[0].shown) == len(before) + 1   # in the sync cycle now
    assert len(sched.timers) == 1


def test_rotator_set_windows_cascade_timers(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(10)],
                                      cfg={"rotation_mode": "cascade"})
    rot.start()
    assert len(sched.timers) == 2
    new = _Win(2, 3840)
    rot.set_windows([wins[0], new])
    assert len(sched.timers) == 2                        # gone window's timer cancelled, new one added
    assert new in rot._timers and wins[1] not in rot._timers


def test_rotator_place_restores_a_card(tmp_path):
    rot, wins, sched, _, _ = _rotator(tmp_path, [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(4)])
    card = tmp_path / "Card2 [S-2] 00000002.jpg"
    rot.place(wins[0], card)
    assert wins[0].shown == [card.name] and rot.on_screen[wins[0]] == card
    assert sched.timers == {}


def test_stream_worker_update_monitors():
    w = wallwalker.StreamWorker(lambda: wallwalker.DEFAULTS, [_mon(0, primary=True)], lambda: [], lambda a: None)
    w.update_monitors([_mon(0, primary=True), _mon(1920, width=3840, height=2160)])
    assert w.monitor_count == 2


# --- appearance -------------------------------------------------------------

def test_taskbar_insets_from_work_area():
    mon = {**_mon(1920), "work": {"left": 1920, "top": 0, "right": 3840, "bottom": 1032}}
    assert wallwalker.taskbar_insets(mon, wallwalker.DEFAULTS) == (0, 0, 0, 48)
    left_bar = {**_mon(0), "work": {"left": 60, "top": 0, "right": 1920, "bottom": 1080}}
    assert wallwalker.taskbar_insets(left_bar, wallwalker.DEFAULTS) == (60, 0, 0, 0)
    assert wallwalker.taskbar_insets(mon, {**wallwalker.DEFAULTS, "overlay_avoid_taskbar": False}) == (0, 0, 0, 0)
    assert wallwalker.taskbar_insets(_mon(0), wallwalker.DEFAULTS) == (0, 0, 0, 0)   # no work area known


def test_appearance_style_maps_config_keys():
    style = wallwalker.appearance_style({**wallwalker.DEFAULTS, "overlay_mana_corner": "bottom-left", "overlay_scale": 1.5})
    assert style["mana_corner"] == "bottom-left" and style["scale"] == 1.5 and "avoid_taskbar" not in style
    assert set(style) <= set(__import__("mtg_wallpapers").OVERLAY_DEFAULTS)


def test_render_for_screen_composes_new_files_and_letterboxes_old_ones(tmp_path):
    import mtg_wallpapers

    old = tmp_path / "old.jpg"
    Image.new("RGB", (1920, 1080), (90, 90, 90)).save(old)              # burned-in render, no info
    out = wallwalker.render_for_screen(old, _mon(0, width=1920, height=1080), wallwalker.DEFAULTS)
    assert out.size == (1920, 1080) and out.getpixel((960, 540))[0] in range(85, 96)
    new = tmp_path / "new.jpg"
    Image.new("RGB", (600, 400), (200, 30, 30)).save(new, comment=mtg_wallpapers.encode_card_info(
        {"schema": mtg_wallpapers.RENDER_SCHEMA, "name": ""}))
    out = wallwalker.render_for_screen(new, _mon(0, width=1280, height=720),
                                     {**wallwalker.DEFAULTS, "overlay_background": "black"})
    assert out.size == (1280, 720) and out.getpixel((2, 360)) == (0, 0, 0)


def test_save_config_values_keeps_other_settings(tmp_path, monkeypatch):
    cfg_path = tmp_path / "host_config.json"
    cfg_path.write_text('{"interval_seconds": 30, "overlay_scale": 1.0}', encoding="utf-8")
    monkeypatch.setattr(wallwalker, "CONFIG_PATH", cfg_path)
    wallwalker.save_config_values({"overlay_scale": 1.25, "overlay_name": False}, wallwalker.DEFAULTS)
    assert json.loads(cfg_path.read_text()) == {"interval_seconds": 30, "overlay_scale": 1.25, "overlay_name": False}


def test_requests_in_the_same_clock_tick_are_all_kept_in_order(tmp_path, monkeypatch):
    # Windows' clock can return the same time for back-to-back calls;
    # requests used to be named by time alone, so one replaced the other.
    monkeypatch.setattr(wallwalker, "REQUESTS_DIR", tmp_path / "requests")
    monkeypatch.setattr(wallwalker.time, "time_ns", lambda: 1_700_000_000_000_000_000)
    for i in range(12):
        wallwalker.write_request({"action": "show", "card": f"Card {i}"})
    assert [r["card"] for r in wallwalker.take_requests()] == [f"Card {i}" for i in range(12)]


def test_exit_watchdog_forces_exit_and_logs_stacks(tmp_path, monkeypatch):
    log_file = tmp_path / "wallwalker.log"
    monkeypatch.setattr(wallwalker, "LOG_PATH", log_file)
    exited = threading.Event()
    codes = []
    monkeypatch.setattr(wallwalker, "hard_exit", lambda code: (codes.append(code), exited.set()))
    wallwalker.start_exit_watchdog(timeout=0.05)
    assert exited.wait(5)
    assert codes == [1]
    assert "exit_watchdog" in log_file.read_text() or "Thread" in log_file.read_text()   # stacks were dumped



def test_library_refresh_parses_progress_and_summary(tmp_path):
    script = tmp_path / "fake_downloader.py"
    script.write_text(
        "import sys, time\n"
        "print('2026-12-08 [INFO] Pending downloads: 300 (0 of them re-rendering existing wallpapers)')\n"
        "for i in (50, 100, 300):\n"
        "    print(f'\\r[{i*100//300:3d}%] {i}/300 - ok:{i} skip:0 err:0 - 9.0/s, ETA 0m10s', end='', flush=True)\n"
        "    time.sleep(0.05)\n"
        "print()\n"
        "print('2026-12-08 [INFO] Complete: 300 downloaded, 0 skipped, 0 errors in 3.0s')\n",
        encoding="utf-8")
    done = []
    finished = threading.Event()
    lib = wallwalker.LibraryRefresh(lambda code, summary: (done.append((code, summary)), finished.set()),
                                  command=[sys.executable, "-u", str(script)])
    assert lib.start()
    assert not lib.start()          # one at a time
    assert finished.wait(10)
    assert done == [(0, "300 downloaded, 0 skipped, 0 errors in 3.0s")]
    assert lib.progress == (300, 300) and lib.status_text() == "Library: 100% (300/300)"
    assert not lib.running


def test_library_refresh_stop(tmp_path):
    script = tmp_path / "slow.py"
    script.write_text("import time\nprint('[  1%] 1/100', end='\\r', flush=True)\ntime.sleep(30)\n", encoding="utf-8")
    finished = threading.Event()
    lib = wallwalker.LibraryRefresh(lambda code, summary: finished.set(), command=[sys.executable, "-u", str(script)])
    lib.start()
    time.sleep(0.5)
    assert lib.running
    lib.stop()
    assert finished.wait(10) and lib.stopped and not lib.running


def test_host_settle_needs_the_same_layer_twice():
    settle = wallwalker.HostSettle()
    assert not settle.ready(None)
    assert not settle.ready(0x10)      # first sighting
    assert not settle.ready(0x20)      # Explorer replaced it: start over
    assert settle.ready(0x20)          # same layer twice in a row
    assert not settle.ready(None) and not settle.ready(0x20)   # gone again resets


# --- ultrawide: several cards per screen ------------------------------------

class _WideWin(_Win):
    def __init__(self, index, left, slots):
        super().__init__(index, left)
        self.slots, self.companions = slots, []

    def show(self, path, companions=()):
        self.shown.append(path.name)
        self.companions.append([Path(c).name for c in companions])


def test_cards_for_monitor_shape():
    cfg = wallwalker.DEFAULTS
    assert wallwalker.cards_for(_mon(0, 1920, 1080), cfg) == 1
    assert wallwalker.cards_for(_mon(0, 3440, 1440), cfg) == 2       # 21:9
    assert wallwalker.cards_for(_mon(0, 5120, 1440), cfg) == 3       # 32:9
    assert wallwalker.cards_for(_mon(0, 1080, 1920), cfg) == 1       # portrait
    assert wallwalker.cards_for(_mon(0, 1920, 1080), {**cfg, "overlay_cards": "3"}) == 3
    assert wallwalker.cards_for(_mon(0, 5120, 1440), {**cfg, "overlay_cards": "1"}) == 1


def test_ultrawide_gets_distinct_companions(tmp_path):
    names = [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(12)]
    d = _library_dir(tmp_path, names)
    cfg = {**wallwalker.DEFAULTS, "wallpaper_dir": str(d)}
    wide, normal = _WideWin(0, 0, 3), _Win(1, 5120)
    sched = _Sched()
    rot = wallwalker.Rotator([wide, normal], get_cfg=lambda: cfg, is_paused=lambda: False,
                           after=sched.after, cancel=sched.cancel)
    for _ in range(5):
        rot.skip()
        on_screen = [wide.shown[-1], *wide.companions[-1], normal.shown[-1]]
        assert len(wide.companions[-1]) == 2
        assert len(set(on_screen)) == 4                 # nothing shown twice across all screens


def test_ultrawide_double_faced_card_shows_both_faces_on_one_screen(tmp_path):
    d = _library_dir(tmp_path, [FRONT, BACK])
    cfg = {**wallwalker.DEFAULTS, "wallpaper_dir": str(d), "shuffle": False}
    wide = _WideWin(0, 0, 2)
    sched = _Sched()
    rot = wallwalker.Rotator([wide], get_cfg=lambda: cfg, is_paused=lambda: False,
                           after=sched.after, cancel=sched.cancel)
    for _ in range(3):
        rot.skip()
        assert wide.shown[-1] == FRONT and wide.companions[-1] == [BACK]   # front main, back beside it


def test_redraw_adds_and_drops_companions_keeping_the_main_card(tmp_path):
    names = [f"Card{i} [S-{i}] {i:08x}.jpg" for i in range(8)]
    d = _library_dir(tmp_path, names)
    cfg = {**wallwalker.DEFAULTS, "wallpaper_dir": str(d)}
    wide = _WideWin(0, 0, 2)
    sched = _Sched()
    rot = wallwalker.Rotator([wide], get_cfg=lambda: cfg, is_paused=lambda: False,
                           after=sched.after, cancel=sched.cancel)
    rot.skip()
    main, first = wide.shown[-1], wide.companions[-1]
    wide.slots = 3
    rot.redraw([wide])
    assert wide.shown[-1] == main and wide.companions[-1][0] == first[0] and len(wide.companions[-1]) == 2
    wide.slots = 1
    rot.redraw([wide])
    assert wide.shown[-1] == main and wide.companions[-1] == []


def test_multi_layout_main_in_the_middle():
    import mtg_wallpapers

    boxes = mtg_wallpapers.multi_layout((5120, 1440), [1.37, 1.37, 1.37])
    main, left, right = boxes
    assert left[2] < main[0] and main[2] < right[0]                 # companion, main, companion
    assert main[3] - main[1] > left[3] - left[1]                    # main is bigger
    assert all(0 <= b[0] and b[2] <= 5120 for b in boxes)
    two = mtg_wallpapers.multi_layout((3440, 1440), [1.37, 1.37])
    assert two[0][2] < two[1][0]                                    # main on the left


def test_render_screen_ultrawide(tmp_path):
    import mtg_wallpapers

    paths = []
    for i, color in enumerate([(200, 30, 30), (30, 200, 30), (30, 30, 200)]):
        p = tmp_path / f"c{i}.jpg"
        Image.new("RGB", (626, 457), color).save(p, comment=mtg_wallpapers.encode_card_info(
            {"schema": mtg_wallpapers.RENDER_SCHEMA, "name": ""}))
        paths.append(p)
    mon = _mon(0, 5120, 1440)
    img, box = wallwalker.render_screen(paths[0], mon, {**wallwalker.DEFAULTS, "overlay_background": "black"}, paths[1:])
    assert img.size == (5120, 1440)
    cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    assert img.getpixel((cx, cy))[0] > 150                          # main (red) in the middle
    assert img.getpixel((200, 720))[1] > 150 or img.getpixel((400, 720))[1] > 150   # green companion on the left


def test_library_refresh_due():
    day = 86400
    now = 100 * day
    assert wallwalker.library_refresh_due(now, 7, None, None)                    # never refreshed
    assert not wallwalker.library_refresh_due(now, 7, now - 3 * day, None)       # refreshed 3 days ago
    assert wallwalker.library_refresh_due(now, 7, now - 8 * day, now - 8 * day)  # a week+ ago (PC was off: catches up)
    assert not wallwalker.library_refresh_due(now, 0, None, None)                # turned off
    # Failed an hour ago: wait; failed 7 hours ago: try again.
    assert not wallwalker.library_refresh_due(now, 7, now - 10 * day, now - 3600)
    assert wallwalker.library_refresh_due(now, 7, now - 10 * day, now - 7 * 3600)
    # Running/started a minute ago after a success last week: don't start a second one.
    assert not wallwalker.library_refresh_due(now, 7, now - 8 * day, now - 60)


def test_host_state_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(wallwalker, "STATE_PATH", tmp_path / "host_state.json")
    assert wallwalker.load_host_state() == {}
    wallwalker.save_host_state({"library_refresh_ok": 123.0})
    assert wallwalker.load_host_state() == {"library_refresh_ok": 123.0}
    (tmp_path / "host_state.json").write_text("not json", encoding="utf-8")
    assert wallwalker.load_host_state() == {}



def test_current_cards_labels_and_scryfall_links(tmp_path):
    one = types.SimpleNamespace(current_path=Path("Lightning Bolt [M10-146] aabbccdd.jpg"))
    two = types.SimpleNamespace(current_path=Path("Delver of Secrets [ISD-51] face1 11223344.jpg"))
    assert wallwalker.current_card_label({"windows": [one]}, 0) == "Lightning Bolt"
    assert wallwalker.current_card_label({"windows": [one, two]}, 1) == "Monitor 2: Delver of Secrets"
    assert wallwalker.current_card_label({"windows": [one]}, 2) == ""
    assert wallwalker.scryfall_url(one.current_path) == "https://scryfall.com/card/m10/146"
    assert wallwalker.scryfall_url(Path("Larder Zombie [PAL05-4] a7c0dcac.jpg")) == "https://scryfall.com/card/pal05/4"
    assert wallwalker.card_id(two.current_path) == "11223344"


def test_blocked_cards_leave_the_library(tmp_path):
    d = _library_dir(tmp_path, [FRONT, BACK, "Lightning Bolt [M10-146] aabbccdd.jpg"])
    lib = wallwalker.Library()
    lib.refresh(d)
    assert len(lib.files) == 3
    lib.set_blocked(["11223344"])               # Delver: both faces go
    lib.refresh(d)
    assert [p.name for p in lib.files] == ["Lightning Bolt [M10-146] aabbccdd.jpg"]
    lib.set_blocked([])
    lib.refresh(d)
    assert len(lib.files) == 3



def test_card_filter_limits_the_library(tmp_path):
    d = _library_dir(tmp_path, [FRONT, BACK, "Lightning Bolt [M10-146] aabbccdd.jpg", "Shock [M21-159] 99999999.jpg"])
    lib = wallwalker.Library()
    lib.set_allowed({"aabbccdd", "99999999"})
    lib.set_blocked(["99999999"])                  # blocking still wins
    lib.refresh(d)
    assert [p.name for p in lib.files] == ["Lightning Bolt [M10-146] aabbccdd.jpg"]
    lib.set_allowed(None)
    lib.refresh(d)
    assert len(lib.files) == 3


def test_path_with_appends_once():
    assert wallwalker.path_with(r"C:\Windows;C:\Tools", r"C:\Apps\Wallwalker") == r"C:\Windows;C:\Tools;C:\Apps\Wallwalker"
    assert wallwalker.path_with(r"C:\Windows;c:\apps\wallwalker\\", r"C:\Apps\Wallwalker") is None
    assert wallwalker.path_with("", r"C:\Apps\Wallwalker") == r"C:\Apps\Wallwalker"


def test_compat_launcher_and_command_shim_exist():
    root = Path(wallwalker.__file__).parent
    assert "wallwalker.py" in (root / "host_app.py").read_text()
    shim = (root / "wallwalker.cmd").read_text()
    assert "wallwalker.py" in shim and "%*" in shim


def test_debounce_ignores_a_quick_alt_tab():
    d = wallwalker.Debounce(hold=3.0)
    assert d.feed(True, 0.0) is None
    assert d.feed(False, 1.0) is None          # back on the desktop for a moment
    assert d.feed(True, 2.0) is None
    assert d.feed(True, 5.0) is True           # held 3s: fullscreen
    assert d.feed(True, 6.0) is None
    assert d.feed(False, 7.0) is None
    assert d.feed(False, 10.0) is False


def test_windows_busy_state_alone_must_hold_longer():
    # "Busy" (state 2) flickered on for 4-10 s outside games and for ~40 s
    # while Fortnite closed; it now needs a minute. Strong signs keep 3 s.
    assert wallwalker.fullscreen_hold("notification state 2") == wallwalker.WEAK_FULLSCREEN_HOLD == 60.0
    assert wallwalker.fullscreen_hold("notification state 3") == 3.0
    assert wallwalker.fullscreen_hold("borderless window (UnrealWindow)") == 3.0
    d = wallwalker.Debounce(hold=3.0)
    weak = wallwalker.fullscreen_hold("notification state 2")
    assert d.feed(True, 0.0, weak) is None
    assert d.feed(True, 40.0, weak) is None     # the 40 s blip on quitting: still nothing
    assert d.feed(False, 41.0) is None
    assert d.feed(True, 50.0, weak) is None
    assert d.feed(True, 110.0, weak) is True    # a real minute


def test_covers_a_monitor_borderless_vs_maximized():
    mons = [{"left": 0, "top": 0, "width": 1920, "height": 1080},
            {"left": 1920, "top": 0, "width": 1920, "height": 1080}]
    assert wallwalker.covers_a_monitor((1920, 0, 3840, 1080), mons)       # borderless game, 2nd screen
    assert not wallwalker.covers_a_monitor((-8, -8, 1928, 1040), mons)    # maximized: stops at the taskbar
    assert not wallwalker.covers_a_monitor((100, 100, 900, 700), mons)


def test_turns_report_url_prefills_the_form():
    from urllib.parse import parse_qs, urlparse
    url = wallwalker.turns_report_url([{"id": "761de504", "card": "AHOB-45", "face": 1, "total": 270,
                                        "name": "Plains (Summer)"}])
    q = parse_qs(urlparse(url).query)
    assert q["template"] == ["rotation-report.yml"] and q["labels"] == ["rotation-report"]
    assert q["turns"] == ["761de504 AHOB-45 1 270 Plains (Summer)"]
    assert wallwalker.face_of("Plains (Summer) [AHOB-45] face1 761de504.jpg") == 1


def test_turn_and_tray_requests():
    assert wallwalker.resolve_request({"action": "turn", "direction": "left", "monitor": "2"}, None, 2) == ("turn", [1], 90)
    assert wallwalker.resolve_request({"action": "turn", "direction": "180", "monitor": "all"}, None, 2) == ("turn", [0, 1], 180)
    assert wallwalker.resolve_request({"action": "tray"}, None, 2) == ("tray",)
    import pytest
    with pytest.raises(ValueError):
        wallwalker.resolve_request({"action": "turn", "direction": "sideways"}, None, 2)
