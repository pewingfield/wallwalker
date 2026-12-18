"""
Reads the lighting your Razer devices are set to in Synapse 4.

Synapse doesn't share what it's showing (its Chroma Broadcast feed only
works for apps Razer has approved), but Synapse 4's UI keeps each device's
settings in its Chromium Local Storage, a LevelDB database under
%LOCALAPPDATA%\\Razer\\RazerAppEngine\\User Data\\Default\\Local Storage.
Each device profile there has a "quickEffects" entry: the effect you
picked (static, spectrum cycling, ...) and its colors.

Wallwalker uses that when RGB sync is off, so the devices it drives
through OpenRGB can show what your Razer gear shows. It's read-only: the
database files are opened for reading and never locked or written, so
Synapse is unaffected. LevelDB and Snappy are decoded here in plain
Python (no extra packages).

This depends on an undocumented Synapse format, so every failure just
returns None and Wallwalker falls back to the usual "sync off" behavior.
"""
import json
import logging
import os
import re
import struct
from pathlib import Path

log = logging.getLogger("rgb_sync")

DEFAULT_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Razer" / "RazerAppEngine" / "User Data" / "Default" / "Local Storage" / "leveldb"


# --- Snappy (raw block format) ------------------------------------------------

def _varint(buf, pos):
    result = shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7


def snappy_decompress(buf):
    length, pos = _varint(buf, 0)
    out = bytearray()
    n = len(buf)
    while pos < n:
        tag = buf[pos]
        pos += 1
        kind = tag & 3
        if kind == 0:   # literal
            size = tag >> 2
            if size >= 60:
                extra = size - 59
                size = int.from_bytes(buf[pos:pos + extra], "little")
                pos += extra
            size += 1
            out += buf[pos:pos + size]
            pos += size
            continue
        if kind == 1:
            size = ((tag >> 2) & 7) + 4
            offset = ((tag >> 5) << 8) | buf[pos]
            pos += 1
        elif kind == 2:
            size = (tag >> 2) + 1
            offset = int.from_bytes(buf[pos:pos + 2], "little")
            pos += 2
        else:
            size = (tag >> 2) + 1
            offset = int.from_bytes(buf[pos:pos + 4], "little")
            pos += 4
        if offset <= 0 or offset > len(out):
            raise ValueError("bad snappy offset")
        start = len(out) - offset
        for i in range(size):   # may overlap itself
            out.append(out[start + i])
    if len(out) != length:
        raise ValueError("snappy length mismatch")
    return bytes(out)


# --- LevelDB ---------------------------------------------------------------------

def _read_block(data, offset, size):
    raw = data[offset:offset + size]
    kind = data[offset + size]
    if kind == 1:
        raw = snappy_decompress(raw)
    elif kind != 0:
        raise ValueError(f"unknown block compression {kind}")
    return raw


def _block_entries(block):
    (restarts,) = struct.unpack("<I", block[-4:])
    end = len(block) - 4 - 4 * restarts
    pos, key = 0, b""
    while pos < end:
        shared, pos = _varint(block, pos)
        unshared, pos = _varint(block, pos)
        vlen, pos = _varint(block, pos)
        key = key[:shared] + block[pos:pos + unshared]
        pos += unshared
        yield key, block[pos:pos + vlen]
        pos += vlen


def read_table(path):
    """(user_key, sequence, is_put, value) for every entry in an .ldb file."""
    data = Path(path).read_bytes()
    footer = data[-48:]
    _, p = _varint(footer, 0)
    _, p = _varint(footer, p)
    index_off, p = _varint(footer, p)
    index_size, p = _varint(footer, p)
    for _, handle in _block_entries(_read_block(data, index_off, index_size)):
        off, q = _varint(handle, 0)
        size, _ = _varint(handle, q)
        for ikey, value in _block_entries(_read_block(data, off, size)):
            (tag,) = struct.unpack("<Q", ikey[-8:])
            yield ikey[:-8], tag >> 8, (tag & 0xFF) == 1, value


def read_log(path):
    """(user_key, sequence, is_put, value) for every write in a .log file."""
    data = Path(path).read_bytes()
    pos, record = 0, b""
    while pos + 7 <= len(data):
        block_left = 32768 - pos % 32768
        if block_left < 7:
            pos += block_left
            continue
        length, kind = struct.unpack("<HB", data[pos + 4:pos + 7])
        chunk = data[pos + 7:pos + 7 + length]
        pos += 7 + length
        if kind == 0 and length == 0:
            pos += 32768 - pos % 32768 if pos % 32768 else 0
            continue
        if kind in (1, 2):   # full, first
            record = chunk
        else:                # middle, last
            record += chunk
        if kind not in (1, 4):
            continue
        if len(record) < 12:
            continue
        seq, count = struct.unpack("<QI", record[:12])
        p = 12
        try:
            for i in range(count):
                tag = record[p]
                p += 1
                klen, p = _varint(record, p)
                key = record[p:p + klen]
                p += klen
                if tag == 1:
                    vlen, p = _varint(record, p)
                    yield key, seq + i, True, record[p:p + vlen]
                    p += vlen
                else:
                    yield key, seq + i, False, b""
        except IndexError:
            continue


def read_db(folder):
    """{user_key: value} for the live entries of a LevelDB folder."""
    latest = {}
    folder = Path(folder)
    sources = [(read_table, f) for f in folder.glob("*.ldb")] + [(read_log, f) for f in folder.glob("*.log")]
    for reader, f in sources:
        try:
            for key, seq, is_put, value in reader(f):
                if key not in latest or seq > latest[key][0]:
                    latest[key] = (seq, is_put, value)
        except Exception as exc:
            log.debug("Synapse lighting: skipped %s (%s)", f.name, exc)
    return {k: v for k, (s, put, v) in latest.items() if put}


def _decode_value(value):
    """Chromium Local Storage values: 0x01 + Latin-1, or 0x00 + UTF-16-LE."""
    if value[:1] == b"\x01":
        return value[1:].decode("latin-1")
    if value[:1] == b"\x00":
        return value[1:].decode("utf-16-le", "replace")
    return value.decode("utf-8", "replace")


# --- Synapse device profiles -------------------------------------------------------

def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)


def _hex(color):
    m = re.fullmatch(r"#?([0-9a-fA-F]{6})", str(color or ""))
    if not m:
        return None
    h = m.group(1)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def active_effects(folder=DEFAULT_DIR):
    """The quick effect of each Razer device's active Synapse profile:
    [{"device": key, "profile": name, "effect_id": n, "colors": [(r, g, b)]}].
    Synapse 4 stores one Local Storage entry per device ("synapse_<product
    id>"), holding its profiles and the guid of the active one; a profile's
    "quickEffects" has the effect's id and its settings (color1, color2...).
    Effect id 1 is Static; 3 (Spectrum Cycling) has no colors."""
    found = []
    for key, value in read_db(folder).items():
        text = _decode_value(value)
        if "quickEffects" not in text or '"profiles"' not in text:
            continue
        try:
            data = json.loads(text)
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        active = data.get("activeProfile")
        for profile in data.get("profiles") or []:
            if not isinstance(profile, dict) or profile.get("guid") != active:
                continue
            qe = profile.get("quickEffects") or {}
            setting = qe.get("selectedEffectSetting") or {}
            colors = [c for c in (_hex(v) for k, v in sorted(setting.items()) if str(k).startswith("color")) if c]
            found.append({"device": key.decode("latin-1", "replace").rsplit("\x01", 1)[-1],
                          "profile": profile.get("name"), "effect_id": qe.get("selectedEffectId"),
                          "colors": colors})
    return found


def synapse_color(folder=DEFAULT_DIR):
    """The color most of your Razer devices are set to in Synapse (their
    active profile's quick effect), or None if none has a color (e.g. all on
    Spectrum Cycling) or Synapse's data can't be read."""
    try:
        effects = active_effects(folder)
    except Exception as exc:
        log.debug("Synapse lighting: couldn't read (%s)", exc)
        return None
    counts = {}
    for e in effects:
        if e["colors"]:
            counts[e["colors"][0]] = counts.get(e["colors"][0], 0) + 1
    if not counts:
        return None
    return max(counts, key=counts.get)


if __name__ == "__main__":
    import sys
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DIR
    for e in active_effects(folder):
        print(e["device"], "|", e["profile"], "|", e["effect_id"], "|", e["colors"])
    print("synapse_color:", synapse_color(folder))
