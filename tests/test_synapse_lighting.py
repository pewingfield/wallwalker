import json
import struct
import time
import types

import rgb_sync
import synapse_lighting as sl


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _log_file(path, entries, seq=100):
    """A LevelDB .log with one write batch of puts (single FULL record)."""
    batch = struct.pack("<QI", seq, len(entries))
    for key, value in entries:
        batch += b"\x01" + _varint(len(key)) + key + _varint(len(value)) + value
    path.write_bytes(b"\x00\x00\x00\x00" + struct.pack("<HB", len(batch), 1) + batch)


def _device(active, profiles):
    return {"activeProfile": active, "profiles": profiles}


def test_snappy_literal_and_copy():
    # "abcabcabcX": literal "abc", copy offset 3 len 6, literal "X"
    data = _varint(10) + bytes([2 << 2]) + b"abc" + bytes([((6 - 4) << 2) | 1, 3]) + bytes([0]) + b"X"
    assert sl.snappy_decompress(data) == b"abcabcabcX"


def test_reads_the_active_profiles_color(tmp_path):
    prefix = b"_https://apps.razer.com\x00\x01"
    kb = _device("b", [
        {"guid": "a", "name": "Other", "quickEffects": {"selectedEffectId": 1, "selectedEffectSetting": {"color1": "#ff0000"}}},
        {"guid": "b", "name": "GAMEY-COMPY-Default", "quickEffects": {"selectedEffectId": 1, "selectedEffectSetting": {"color1": "#00ff00"}}},
    ])
    mouse = _device("c", [{"guid": "c", "name": "x", "quickEffects": {"selectedEffectId": 1, "selectedEffectSetting": {"color1": "#00FF00"}}}])
    dock = _device("d", [{"guid": "d", "name": "y", "quickEffects": {"selectedEffectId": 3}}])
    _log_file(tmp_path / "000003.log", [
        (prefix + b"synapse_678", b"\x01" + json.dumps(kb).encode()),
        (prefix + b"synapse_204", b"\x01" + json.dumps(mouse).encode()),
        (prefix + b"synapse_wdl", b"\x01" + json.dumps(dock).encode()),
        (prefix + b"users", b"\x01[]"),
    ])
    effects = {e["device"]: e for e in sl.active_effects(tmp_path)}
    assert effects["synapse_678"]["colors"] == [(0, 255, 0)]
    assert effects["synapse_wdl"]["effect_id"] == 3 and effects["synapse_wdl"]["colors"] == []
    assert sl.synapse_color(tmp_path) == (0, 255, 0)


def test_unreadable_or_missing_is_none(tmp_path):
    assert sl.synapse_color(tmp_path / "nope") is None
    (tmp_path / "000001.log").write_bytes(b"garbage")
    assert sl.synapse_color(tmp_path) is None


# --- RgbSync: match Synapse when not syncing --------------------------------

class _Dev:
    def __init__(self):
        self.pushed = []


class _OpenRGB:
    def __init__(self):
        self.client = object()
        self.pushed = []
        self.stopped = 0
        self.status = "connected"

    def push(self, rgb):
        self.pushed.append(tuple(rgb))
        return True

    def stop(self):
        self.stopped += 1
        self.client = None

    def start(self):
        self.client = object()
        return True


class _Razer:
    def start(self):
        return True

    def stop(self):
        pass

    def push(self, rgb):
        return True


def _sync(reader):
    s = rgb_sync.RgbSync()
    s.openrgb, s.razer = _OpenRGB(), _Razer()
    s.synapse_reader = reader
    s.enabled = True
    return s


def test_sync_off_matches_synapse_color():
    s = _sync(lambda: (0, 255, 0))
    s.set_enabled(False)
    assert s.following and s.follow_source == "synapse"
    assert s.openrgb.pushed[-1] == (0, 255, 0) and s.openrgb.stopped == 0
    s.close()
    assert s.openrgb.stopped == 1          # app exit still releases


def test_sync_off_without_a_color_goes_dark():
    s = _sync(lambda: None)
    s.set_enabled(False)
    assert not s.following and s.openrgb.stopped == 1


def test_fullscreen_goes_dark_by_default():
    s = _sync(lambda: (0, 255, 0))
    s.set_paused(True)
    assert not s.following and s.openrgb.stopped == 1


def test_fullscreen_matches_synapse_and_card_returns_after():
    s = _sync(lambda: (0, 255, 0))
    s.fullscreen_match = True
    s.push((1, 2, 3))
    s.set_paused(True)
    assert s.following and s.openrgb.pushed[-1] == (0, 255, 0)
    s.push((9, 9, 9))                      # card change mid-game is held back
    assert s.openrgb.pushed[-1] == (0, 255, 0)
    s.set_paused(False)
    assert not s.following and s.openrgb.pushed[-1] == (9, 9, 9)
