#!/usr/bin/env python3
"""
MTG Wallpaper Downloader

Pulls every unique MTG card artwork from Scryfall (~35,000 images) at the
highest resolution Scryfall serves for the art region, suitable for use
as desktop wallpapers. Idempotent: re-running only fetches new cards
released since the last run.

Configuration is at the top of this file. Default install location is
C:\\MTGWallpapers\\wallpapers (override with the MTG_WALLPAPER_DIR env var).
"""

import functools
import gzip
import hashlib
import io
import json
import logging
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

# Pillow is used to (a) rotate art series cards painted in landscape and
# (b) draw the card-name + artist overlay. If unavailable we fall back to
# saving images as-is and warn once.
try:
    from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------

# Where to save everything. Override with the MTG_WALLPAPER_DIR env var.
OUTPUT_DIR = Path(os.environ.get("MTG_WALLPAPER_DIR", r"C:\MTGWallpapers"))

# Wallpapers go here, metadata/state in a sibling folder.
IMAGES_DIR = OUTPUT_DIR / "wallpapers"
META_DIR = OUTPUT_DIR / ".meta"
KEYRUNE_DIR = META_DIR / "keyrune"
MANA_DIR = META_DIR / "mana"

# Scryfall bulk-data type.
#   unique_artwork  ~35K   one image per unique illustration  (recommended)
#   default_cards   ~50K   all printings, English only
#   all_cards       ~90K   every printing including foreign
BULK_TYPE = "unique_artwork"

# Number of concurrent download threads. Scryfall allows ~10 req/sec.
THREADS = 8

# Delay between individual image fetches in milliseconds (Scryfall asks
# for 50-100ms). With 8 threads at 60ms each the effective rate is well
# under the 10/sec limit.
REQUEST_DELAY_MS = 60

# Scryfall asks for a descriptive User-Agent.
USER_AGENT = "wallwalker/1.0 (+https://github.com/pewingfield/wallwalker)"

HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "application/json;q=0.9,*/*;q=0.8",
}

# Timeouts in seconds.
TIMEOUT_API = 30
TIMEOUT_BULK = 600
TIMEOUT_IMAGE = 60

# Image layouts that we explicitly skip - tokens have no real art, emblems
# are pure text, etc. art_series IS included (standalone art prints).
SKIP_LAYOUTS = {
    "token",          # comment out if you want token art too
    "double_faced_token",
    "emblem",
    "vanguard",
    "scheme",
}

# Skip cards whose type_line contains any of these words. "Dungeon" catches
# Dungeon of the Mad Mage, Tomb of Horrors, Undercity, etc.
SKIP_TYPE_KEYWORDS = {
    "Dungeon",
}

# Skip cards whose name contains any of these substrings (case-insensitive).
# Catches Wizards-issued non-art cards like substitute/checklist cards.
SKIP_NAME_KEYWORDS = {
    "Substitute Card",
    "Checklist Card",
    "Checklist",
}

# Bump when a change affects how wallpapers are rendered: main() then
# re-renders existing files in place (each file records the schema it was
# rendered with). Overlay changes don't need this - the host draws
# overlays live (draw_overlay); this is for the canvas/art itself.
RENDER_SCHEMA = "7.0"
# The card info stored in each file (CARD_INFO_KEYS) has its own, minor
# version: adding a field patches existing files' JPEG comment in place
# (patch_card_info) - lossless, no re-download. Keep its major equal to
# RENDER_SCHEMA's.
INFO_SCHEMA = "7.4"

# Vertical gap, in px, between the name line's ink-bottom and the artist
# row's ink-top. Measured ink-to-ink (see draw_overlay), not box-to-box, so
# this is the actual visible gap regardless of font metrics.
NAME_ARTIST_GAP_PX = 6

# Append the set symbol to the end of the artist line, tinted by rarity
# (silver/gold/orange, like the real card). Drawn from the Keyrune icon
# font (github.com/andrewgioia/keyrune) - one glyph per set code, MIT/CC0
# licensed, no native libraries needed. Keyrune is always preferred; see
# USE_SCRYFALL_SVG_FALLBACK below for what happens when it has nothing.
# (Whether it's shown at all is an Appearance setting in the host.)

KEYRUNE_TTF_URL = "https://raw.githubusercontent.com/andrewgioia/keyrune/master/fonts/keyrune.ttf"
KEYRUNE_CSS_URL = "https://raw.githubusercontent.com/andrewgioia/keyrune/master/css/keyrune.css"

# Keyrune (and Scryfall's set list, used for the art-series fallback and
# the SVG fallback below) get re-fetched after this many days rather than
# cached forever. Keyrune can lag real MTG releases by weeks/months, so a
# one-time fetch would mean a set missing its symbol today stays missing
# forever, even after Keyrune's maintainers add it - this makes newly
# supported sets show up automatically on some future run instead.
KEYRUNE_REFRESH_DAYS = 21

# When Keyrune has no symbol at all for a set or its parent (typically a
# set too new for Keyrune to have added yet), fall back to rasterizing
# Scryfall's own SVG set icon instead of leaving the card with no symbol.
# Keyrune is still checked first every time, so once it adds support the
# refresh above picks that up automatically and this fallback just stops
# being used for that set - no action needed either way.
#
# Requires: pip install svg.path
# That's it - it's a small pure-Python package (one universal wheel, no
# compiled extension, works on any Python version). Two other approaches
# were tried and abandoned first: reportlab 4.x needs pycairo (a system
# Cairo install), and reportlab 3.6.x (which doesn't) has no prebuilt
# wheel for newer Pythons and fails to build from source (an old resource
# URL in its setup.py 404s now). If svg.path isn't installed, this whole
# fallback is skipped silently (cards just render with no symbol, same as
# before this existed).
USE_SCRYFALL_SVG_FALLBACK = True

# Glyph size as a multiple of the artist-line font size. Keyrune glyphs
# read a little small at 1:1, so this is bumped up slightly.
SET_ICON_SCALE = 1.15

# Gap between the artist text and the icon, in px, floor'd at this value.
SET_ICON_GAP_MIN_PX = 6

# Fine-tune knob: shifts the glyph down (+) or up (-) in px after the
# ink-centered alignment above. The centering math accounts for the two
# fonts' differing metrics, but if it still looks a hair off to your eye,
# nudge this rather than the math.
SET_ICON_Y_NUDGE_PX = 0

# Tint the (single-color) glyph to match real card rarity colors. Common
# is left light so it still reads against dark art.
RARITY_COLORS = {
    "common": (214, 214, 214, 235),
    "uncommon": (172, 182, 191, 235),
    "rare": (198, 156, 65, 235),
    "mythic": (216, 91, 40, 235),
    "special": (176, 122, 214, 235),
    "bonus": (176, 122, 214, 235),
    "timeshifted": (176, 122, 214, 235),
}
DEFAULT_RARITY_COLOR = RARITY_COLORS["common"]

# How set symbols are printed: (light, dark) of the fill's diagonal
# gradient, and the outline color. Common is black with a white edge.
RARITY_GRADIENTS = {
    "common": ((54, 54, 54), (8, 8, 8), (236, 236, 236)),
    "uncommon": ((238, 242, 246), (104, 116, 128), (10, 10, 10)),
    "rare": ((250, 226, 146), (146, 104, 30), (10, 10, 10)),
    "mythic": ((254, 176, 72), (186, 44, 18), (10, 10, 10)),
    "special": ((218, 176, 244), (104, 54, 146), (10, 10, 10)),
}
RARITY_GRADIENTS["bonus"] = RARITY_GRADIENTS["timeshifted"] = RARITY_GRADIENTS["special"]
_SET_SYMBOL_CACHE = {}

# The card's mana cost is drawn as real MTG pips (colored circle + symbol,
# the same as the actual card frame); shown or not, and where, is an
# Appearance setting in the host.

MANA_TTF_URL = "https://raw.githubusercontent.com/andrewgioia/mana/master/fonts/mana.ttf"
MANA_CSS_URL = "https://raw.githubusercontent.com/andrewgioia/mana/master/css/mana.css"

# Pip diameter as a multiple of the card-NAME font size (matched to the
# artist line at first, but that read too small in practice - the name
# line is the better reference size).
MANA_PIP_SCALE = 1.0

# Gap between adjacent pips, in px.
MANA_PIP_GAP_PX = 6

# Standard MTG pip colors (lifted from Mana's own --ms-mana-* CSS
# variables, which match the community-standard pastel palette used on
# the real cards). "c" doubles as the background for generic-number and
# X/Y/Z pips, same as a real card's colorless-style numeral circles.
MANA_COLORS = {
    "w": (253, 251, 206),
    "u": (188, 218, 247),
    "b": (167, 153, 158),
    "r": (241, 155, 121),
    "g": (159, 203, 166),
    "c": (208, 198, 187),
}
DEFAULT_MANA_COLOR = MANA_COLORS["c"]

# Rotate art series cards if their art_crop is portrait-shaped. Most are
# painted in landscape but Scryfall stores them rotated; some are genuinely
# portrait. Aspect-ratio detection picks the right ones.
ROTATE_PORTRAIT_ART_SERIES = True
from rotation_overrides import MANUAL_ROTATION_OVERRIDES  # noqa: F401 - see that file's docstring

# Cards where Scryfall is currently serving the WRONG art entirely (not
# just mis-oriented - see MANUAL_ROTATION_OVERRIDES for that), verified by
# checking what the served image actually shows against the card's real
# name/artist. There's no "correct" URL to substitute since Scryfall's
# own data is the mismatch, so these are just excluded until Scryfall
# fixes it upstream (worth reporting to them too - this kind of thing
# usually gets corrected within days to weeks). Same 8-char id-prefix key
# as the rotation overrides above; card_should_skip() checks this, so the
# existing skip-rule cleanup in main() removes any already-cached file
# for these automatically on the next schema bump.
MANUAL_SKIP_IDS = {
    "1f0b6b31",  # Spider-Man Noir (OM1) - Scryfall serves Kroble, Envoy of the Bog's art instead
}

# Tuning for the "blur" background (the host composes backgrounds live -
# see render_to_canvas; which background is an Appearance setting).
BLUR_RADIUS = 60                   # higher = more blur
BACKGROUND_BRIGHTNESS = 0.55       # 1.0 = no darkening, 0.0 = pure black

# Remove any files in IMAGES_DIR that aren't in the current expected set.
# Useful if you change SKIP_LAYOUTS or upgrade the script. Leave False if
# you ever drop manually-curated wallpapers into the folder.
CLEANUP_ORPHANS = False


# ----------------------------------------------------------------------
# Setup
# ----------------------------------------------------------------------

def setup_logging():
    META_DIR.mkdir(parents=True, exist_ok=True)
    log_file = META_DIR / "downloader.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )

# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

def safe_filename(text, max_len=80):
    """Strip out characters that aren't filesystem-safe."""
    out = []
    for ch in text:
        if ch.isalnum() or ch in " -_,.()'":
            out.append(ch)
        else:
            out.append("_")
    cleaned = "".join(out).strip(". ")
    return cleaned[:max_len] if cleaned else "card"


def card_filename(card, face_idx=None):
    """Produce a stable, descriptive filename for a card or card face."""
    name = card.get("name", "Unknown")
    if face_idx is not None and "card_faces" in card:
        face_name = card["card_faces"][face_idx].get("name", name)
        name = face_name

    set_code = card.get("set", "xxx").upper()
    cn = card.get("collector_number", "0")
    card_id = card.get("id", "")[:8]

    suffix = f" face{face_idx + 1}" if face_idx is not None else ""
    return f"{safe_filename(name)} [{set_code}-{cn}]{suffix} {card_id}.jpg"


def card_should_skip(card):
    """Filter out cards that aren't useful as wallpapers (Dungeons,
    substitute cards, checklist cards, etc.), plus specific card IDs
    known to have bad source data on Scryfall's end (see MANUAL_SKIP_IDS)."""
    if (card.get("id") or "")[:8] in MANUAL_SKIP_IDS:
        return True

    type_line = card.get("type_line", "") or ""
    name = card.get("name", "") or ""

    # Alchemy digital rebalances - Wizards' own naming convention prefixes
    # these with "A-" to distinguish them from the paper original (e.g.
    # "A-Celebrity Fencer" vs "Celebrity Fencer", same art, different
    # rules text). Checking the "digital" field would also catch these,
    # but it's too broad - it flags plenty of legitimate Arena-only
    # designs that aren't rebalances of anything (no "A-" prefix, nothing
    # duplicated) and shouldn't be excluded. The name prefix is exact.
    if name.startswith("A-"):
        return True

    for kw in SKIP_TYPE_KEYWORDS:
        if kw in type_line:
            return True

    name_lower = name.lower()
    for kw in SKIP_NAME_KEYWORDS:
        if kw.lower() in name_lower:
            return True

    return False


def _frame_info(card, face=None):
    """What a drawn card frame needs (colors, type, frame era, border) -
    stored with each wallpaper so frames can be added without re-rendering."""
    face = face or {}
    colors = face.get("colors")
    if colors is None:
        colors = card.get("colors")
    if colors is None:  # e.g. some art series - fall back to identity
        colors = card.get("color_identity") or []
    return {
        "colors": list(colors),
        "type_line": face.get("type_line") or card.get("type_line") or "",
        "frame": card.get("frame") or "",
        "frame_effects": list(card.get("frame_effects") or []),
        "border_color": card.get("border_color") or "",
        "full_art": bool(card.get("full_art")),
        "layout": card.get("layout") or "",
        "produced_mana": [c for c in (card.get("produced_mana") or []) if c in "WUBRGC"],
        # Printed stats: creatures' power/toughness, planeswalkers' loyalty,
        # battles' defense (strings: "*", "1+*" and "X" exist).
        "power": _stat(face, card, "power"),
        "toughness": _stat(face, card, "toughness"),
        "loyalty": _stat(face, card, "loyalty"),
        "defense": _stat(face, card, "defense"),
        "released": card.get("released_at") or "",   # the printing's date: what era details it had
    }


def _stat(face, card, key):
    value = face[key] if face and key in face else card.get(key)
    return "" if value is None else str(value)


# Fields from an image target that are stored inside the wallpaper file.
CARD_INFO_KEYS = ("name", "artist", "set", "rarity", "mana_cost",
                  "colors", "type_line", "frame", "frame_effects", "border_color",
                  "full_art", "layout", "produced_mana", "power", "toughness", "loyalty", "defense",
                  "released")
_INFO_EMPTY = {"colors": [], "frame_effects": [], "full_art": False, "produced_mana": []}


def image_targets(card):
    """Return list of dicts describing each art image to download.

    Each dict has: filename, url, rotate_if_portrait, manual_rotation,
    name, artist, set, rarity, mana_cost.
    """
    if card.get("layout") in SKIP_LAYOUTS:
        return []
    if card_should_skip(card):
        return []

    is_art_series = card.get("layout") == "art_series"
    targets = []

    # Same override for every face/target of this card - keyed by the
    # 8-char id prefix that also ends up in the filename.
    manual_rotation = MANUAL_ROTATION_OVERRIDES.get((card.get("id") or "")[:8], 0)

    # printed_name is only usable for display when it's actually in a
    # script our overlay font can render. The font (see _get_font) is a
    # standard Latin-script system font with no CJK/etc. glyphs, so a
    # Japanese/Korean/etc. printed_name renders as tofu boxes instead of
    # text - worse than just showing the (always-English) oracle name.
    # Restricting to lang == "en" keeps the Omenpaths-style fix (English
    # printed_name differing from the English oracle name) while
    # skipping it for foreign-language prints entirely.
    use_printed_name = card.get("lang") == "en"

    if "image_uris" in card:
        url = card["image_uris"].get("art_crop")
        if url:
            targets.append({
                "filename": card_filename(card),
                "url": url,
                "art_series": is_art_series,
                "illustration_id": card.get("illustration_id") or "",
                "rotate_if_portrait": is_art_series and ROTATE_PORTRAIT_ART_SERIES,
                "manual_rotation": manual_rotation,
                # printed_name (when set) is what's actually printed on the
                # card and takes precedence over name for display - name
                # is the functional/oracle name, which for a handful of
                # sets (Through the Omenpaths reskinning Marvel's
                # Spider-Man) differs from what the card actually shows.
                # card_filename() below deliberately keeps using the
                # oracle name regardless, so existing filenames you've
                # been referencing don't shift.
                "name": (use_printed_name and card.get("printed_name")) or card.get("name", "") or "",
                "artist": card.get("artist", "") or "",
                "set": card.get("set", "") or "",
                "rarity": card.get("rarity", "") or "",
                "mana_cost": card.get("mana_cost", "") or "",
                **_frame_info(card),
            })
    elif "card_faces" in card:
        # Double-faced, split, transform, modal-DFC, meld, etc.
        for i, face in enumerate(card["card_faces"]):
            # Art series cards: face 0 is the artwork, face 1 is the
            # artist credit / set logo back. Only keep face 0.
            if is_art_series and i > 0:
                continue
            face_uris = face.get("image_uris", {})
            url = face_uris.get("art_crop")
            if url:
                targets.append({
                    "filename": card_filename(card, face_idx=i),
                    "url": url,
                    "art_series": is_art_series,
                    "illustration_id": face.get("illustration_id") or card.get("illustration_id") or "",
                    "rotate_if_portrait": is_art_series and ROTATE_PORTRAIT_ART_SERIES,
                    "manual_rotation": manual_rotation,
                    # See the single-face branch above for why
                    # printed_name takes precedence for display only,
                    # and why it's gated to English-language cards.
                    "name": ((use_printed_name and (face.get("printed_name") or card.get("printed_name")))
                             or face.get("name", "") or card.get("name", "") or ""),
                    "artist": face.get("artist", "") or card.get("artist", "") or "",
                    # Set/rarity live on the card, not the face.
                    "set": card.get("set", "") or "",
                    "rarity": card.get("rarity", "") or "",
                    "mana_cost": face.get("mana_cost", "") or card.get("mana_cost", "") or "",
                    **_frame_info(card, face),
                })
    return targets


# ----------------------------------------------------------------------
# Image processing (rotation + overlay)
# ----------------------------------------------------------------------

# Cache the resolved font objects per size so we don't keep re-loading.
_FONT_CACHE = {}

# Common font search paths across OSes.
_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\Arial.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]


# Segoe UI / Arial have no Chinese, Japanese or Korean glyphs, so a credit
# like "李铁" (Portal's Chinese printings) drew as empty boxes. Text with
# those scripts uses a Windows CJK font instead, picked per script so
# Japanese and Korean get their own shapes.
_CJK_FONTS = {
    "ko": [r"C:\Windows\Fonts\malgun.ttf"],
    "ja": [r"C:\Windows\Fonts\YuGothM.ttc", r"C:\Windows\Fonts\meiryo.ttc", r"C:\Windows\Fonts\msgothic.ttc"],
    "zh": [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simsun.ttc"],
}
_CJK_FALLBACK = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\YuGothM.ttc", r"C:\Windows\Fonts\malgun.ttf",
                 "/System/Library/Fonts/PingFang.ttc",
                 "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]


def _cjk_script(text):
    """'ko', 'ja' or 'zh' if text has Hangul, kana or Han characters, else None."""
    script = None
    for ch in text or "":
        o = ord(ch)
        if 0xAC00 <= o <= 0xD7AF or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
            return "ko"
        if 0x3040 <= o <= 0x30FF:
            return "ja"
        if 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF:
            script = script or "zh"
    return script


def _get_font(size, text=""):
    if not HAS_PIL:
        return None
    script = _cjk_script(text)
    if script:
        key = (size, script)
        if key not in _FONT_CACHE:
            _FONT_CACHE[key] = None
            for path in _CJK_FONTS[script] + _CJK_FALLBACK:
                if os.path.exists(path):
                    try:
                        _FONT_CACHE[key] = ImageFont.truetype(path, size)
                        break
                    except (OSError, IOError):
                        continue
        if _FONT_CACHE[key] is not None:
            return _FONT_CACHE[key]
    if size in _FONT_CACHE:
        return _FONT_CACHE[size]
    for path in _FONT_CANDIDATES:
        if os.path.exists(path):
            try:
                font = ImageFont.truetype(path, size)
                _FONT_CACHE[size] = font
                return font
            except (OSError, IOError):
                continue
    # PIL bitmap fallback (small but always works)
    font = ImageFont.load_default()
    _FONT_CACHE[size] = font
    return font


def _draw_text_with_shadow(draw, xy, text, font, fill=(255, 255, 255, 235),
                            shadow=(0, 0, 0, 220)):
    x, y = xy
    # Shadow / outline at 1-2 px offsets in 4 directions for legibility on
    # any background.
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (2, 2), (1, 1)):
        draw.text((x + dx, y + dy), text, font=font, fill=shadow)
    draw.text((x, y), text, font=font, fill=fill)


_KEYRUNE_MAP = None          # set_code (lowercase) -> glyph char, lazy-loaded
_KEYRUNE_FONT_CACHE = {}     # size -> ImageFont (only successful loads are cached)
_SCRYFALL_SET_INFO = None  # {"parent": {code: parent_code}, "icon": {code: icon_svg_uri}}, lazy-loaded

# Guards every download+write below. main() pre-warms these single-
# threaded before the download pool starts, which is enough in the
# common case - but if that one pre-warm call hits a transient network
# error, every worker thread's first call would otherwise race to
# download/parse at once. The pre-warm step reduces how often this lock
# sees any contention; it doesn't make the lock unnecessary.
_ICON_ASSET_LOCK = threading.Lock()


def _is_stale(path, max_age_days):
    if not path.exists():
        return True
    age_days = (time.time() - path.stat().st_mtime) / 86400
    return age_days > max_age_days


def _ensure_keyrune_assets():
    """Download keyrune.ttf + keyrune.css into KEYRUNE_DIR if missing or
    older than KEYRUNE_REFRESH_DAYS.

    Writes via a temp file + atomic rename (same pattern as the bulk-data
    download) so a reader never sees a partially-written file, and the
    whole download+write is behind _ICON_ASSET_LOCK so two threads can't
    both write the same tmp file at once - the atomic rename alone only
    protects readers, not concurrent writers sharing that filename."""
    KEYRUNE_DIR.mkdir(parents=True, exist_ok=True)
    ttf_path = KEYRUNE_DIR / "keyrune.ttf"
    css_path = KEYRUNE_DIR / "keyrune.css"

    if not _is_stale(ttf_path, KEYRUNE_REFRESH_DAYS) and not _is_stale(css_path, KEYRUNE_REFRESH_DAYS):
        return ttf_path, css_path  # fast path - no lock needed once fresh

    with _ICON_ASSET_LOCK:
        # Re-check inside the lock: another thread may have just
        # refreshed these while we were waiting for it.
        if _is_stale(ttf_path, KEYRUNE_REFRESH_DAYS):
            r = requests.get(KEYRUNE_TTF_URL, headers=HEADERS, timeout=TIMEOUT_API)
            r.raise_for_status()
            tmp = ttf_path.with_suffix(ttf_path.suffix + ".tmp")
            tmp.write_bytes(r.content)
            tmp.replace(ttf_path)
        if _is_stale(css_path, KEYRUNE_REFRESH_DAYS):
            r = requests.get(KEYRUNE_CSS_URL, headers=HEADERS, timeout=TIMEOUT_API)
            r.raise_for_status()
            tmp = css_path.with_suffix(css_path.suffix + ".tmp")
            tmp.write_text(r.text, encoding="utf-8")
            tmp.replace(css_path)

    return ttf_path, css_path


def _load_keyrune_map(force=False):
    """Parse keyrune.css's `.ss-<code>:before { content: "\\eNNN"; }` rules
    into a {set_code: glyph_char} dict. Modifier classes (.ss-2x, .ss-duo,
    .ss-common, etc.) don't set `content` on their own selector so they're
    naturally excluded.

    On failure, returns {} for THIS call but does not cache it - a bad
    network blip on one attempt shouldn't permanently disable set icons
    for the rest of a multi-thousand-card run."""
    global _KEYRUNE_MAP
    if _KEYRUNE_MAP is not None and not force:
        return _KEYRUNE_MAP

    try:
        _, css_path = _ensure_keyrune_assets()
        text = css_path.read_text(encoding="utf-8")
        # Keyrune's codepoints are in the E6xx/E9xx Private Use Area, e.g.
        # `content: "\e600"` is U+E600 in full - the 'e' is the first hex
        # digit, not a fixed prefix to strip.
        pattern = re.compile(r'\.ss-([a-z0-9]+):before\s*\{\s*content:\s*"\\([0-9a-fA-F]+)"')
        parsed = {m.group(1): chr(int(m.group(2), 16)) for m in pattern.finditer(text)}
        logging.info("Loaded %d set-symbol glyphs from Keyrune", len(parsed))
        _KEYRUNE_MAP = parsed
    except Exception as exc:
        logging.warning("Could not load Keyrune set-symbol font: %s", exc)
        return {}

    return _KEYRUNE_MAP


def _get_keyrune_font(size):
    if size in _KEYRUNE_FONT_CACHE:
        return _KEYRUNE_FONT_CACHE[size]
    try:
        ttf_path, _ = _ensure_keyrune_assets()
        font = ImageFont.truetype(str(ttf_path), size)
    except Exception as exc:
        logging.warning("Could not load Keyrune font: %s", exc)
        return None  # don't cache the failure - let the next card retry
    _KEYRUNE_FONT_CACHE[size] = font
    return font


_MANA_MAP = None          # symbol code (e.g. "w", "3", "x") -> glyph char, lazy-loaded
_MANA_FONT_CACHE = {}     # size -> ImageFont (only successful loads are cached)


def _ensure_mana_assets():
    """Same pattern as _ensure_keyrune_assets (atomic writes, locked,
    staleness-refreshed) but for the Mana font - andrewgioia/mana, same
    author/style as Keyrune, one glyph per mana symbol."""
    MANA_DIR.mkdir(parents=True, exist_ok=True)
    ttf_path = MANA_DIR / "mana.ttf"
    css_path = MANA_DIR / "mana.css"

    if not _is_stale(ttf_path, KEYRUNE_REFRESH_DAYS) and not _is_stale(css_path, KEYRUNE_REFRESH_DAYS):
        return ttf_path, css_path

    with _ICON_ASSET_LOCK:
        if _is_stale(ttf_path, KEYRUNE_REFRESH_DAYS):
            r = requests.get(MANA_TTF_URL, headers=HEADERS, timeout=TIMEOUT_API)
            r.raise_for_status()
            tmp = ttf_path.with_suffix(ttf_path.suffix + ".tmp")
            tmp.write_bytes(r.content)
            tmp.replace(ttf_path)
        if _is_stale(css_path, KEYRUNE_REFRESH_DAYS):
            r = requests.get(MANA_CSS_URL, headers=HEADERS, timeout=TIMEOUT_API)
            r.raise_for_status()
            tmp = css_path.with_suffix(css_path.suffix + ".tmp")
            tmp.write_text(r.text, encoding="utf-8")
            tmp.replace(css_path)

    return ttf_path, css_path


def _load_mana_map(force=False):
    """Parse mana.css's simple `.ms-<code>::before { content: "\\eNNN"; }`
    rules (one glyph, one class, no comma-joined selector list) into a
    {code: glyph_char} dict. This deliberately EXCLUDES the hybrid/
    Phyrexian composite rules, which share codepoints across a whole
    comma-separated selector list (e.g. `.ms-wu::before, .ms-wb::before,
    ... { content: ... }`) rather than one glyph per class - those are
    handled by drawing our own split-color circle in render_mana_pip
    instead of trying to reproduce Mana's multi-layer CSS composite for
    them (gradient background + two positioned mini-glyphs) in Pillow.
    The `^` anchor (MULTILINE) is what excludes them: every simple rule
    in this file sits alone on its own line, comma-lists don't."""
    global _MANA_MAP
    if _MANA_MAP is not None and not force:
        return _MANA_MAP

    try:
        _, css_path = _ensure_mana_assets()
        text = css_path.read_text(encoding="utf-8")
        pattern = re.compile(r'^\.ms-([a-z0-9]+)::before\s*\{\s*content:\s*"\\([0-9a-fA-F]+)"', re.MULTILINE)
        parsed = {m.group(1): chr(int(m.group(2), 16)) for m in pattern.finditer(text)}
        logging.info("Loaded %d mana-symbol glyphs from Mana", len(parsed))
        _MANA_MAP = parsed
    except Exception as exc:
        logging.warning("Could not load Mana symbol font: %s", exc)
        return {}

    return _MANA_MAP


def _get_mana_font(size):
    if size in _MANA_FONT_CACHE:
        return _MANA_FONT_CACHE[size]
    try:
        ttf_path, _ = _ensure_mana_assets()
        font = ImageFont.truetype(str(ttf_path), size)
    except Exception as exc:
        logging.warning("Could not load Mana font: %s", exc)
        return None
    _MANA_FONT_CACHE[size] = font
    return font


_MANA_PIP_CACHE = {}  # (token, size) -> PIL.Image, this run only


def _parse_mana_token(token):
    """Normalize one {..} mana-cost token (already stripped of braces) to
    ('simple', code), ('split', (left, right)) for a two-tone hybrid pip,
    ('phyrexian', color) for {W/P} - the color's pip with the Phyrexian
    mark, as printed - or ('split_phyrexian', (left, right)) for hybrid
    Phyrexian {G/U/P}."""
    token = token.lower()
    parts = token.split("/")
    if len(parts) == 1:
        return "simple", parts[0]
    if parts[-1] == "p":
        return ("phyrexian", parts[0]) if len(parts) == 2 else ("split_phyrexian", (parts[0], parts[1]))
    return "split", (parts[0], parts[1])


def render_mana_pip(token, size, supersample=4):
    """Render one mana symbol as a small RGBA image: a filled circle in
    the symbol's real MTG color with the Mana glyph on top, matching how
    the actual card frame looks (not just a bare icon). Supersampled for
    clean edges the same way the Scryfall-SVG-fallback rasterizer is.
    Cached per (token, size) since the same symbols repeat across
    thousands of cards' costs."""
    cache_key = (token, size)
    if cache_key in _MANA_PIP_CACHE:
        return _MANA_PIP_CACHE[cache_key]

    mana_map = _load_mana_map()
    font_size = int(size * supersample * 0.6)
    font = _get_mana_font(font_size)
    render_size = size * supersample
    border = max(2, render_size // 20)
    bbox = [border, border, render_size - border, render_size - border]

    img = Image.new("RGBA", (render_size, render_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def draw_glyph(code, cx, cy, glyph_font):
        char = mana_map.get(code)
        if not char or not glyph_font:
            # Not in the font (e.g. energy, half mana): its text rather than
            # a blank pip.
            label = code.upper()[:2]
            text_font = _get_font(max(8, int(render_size * (0.55 if len(label) == 1 else 0.4))))
            tb = draw.textbbox((0, 0), label, font=text_font)
            draw.text((cx - (tb[2] - tb[0]) / 2 - tb[0], cy - (tb[3] - tb[1]) / 2 - tb[1]), label,
                      font=text_font, fill=(25, 25, 25, 255))
            return
        gbbox = draw.textbbox((0, 0), char, font=glyph_font)
        gw, gh = gbbox[2] - gbbox[0], gbbox[3] - gbbox[1]
        draw.text((cx - gw / 2 - gbbox[0], cy - gh / 2 - gbbox[1]), char, font=glyph_font, fill=(25, 25, 25, 255))

    kind, value = _parse_mana_token(token)
    if kind in ("simple", "phyrexian"):
        color = MANA_COLORS.get(value, DEFAULT_MANA_COLOR)
        draw.ellipse(bbox, fill=color + (255,), outline=(20, 20, 20, 255), width=border)
        draw_glyph("p" if kind == "phyrexian" else value, render_size / 2, render_size / 2, font)
    elif kind == "split_phyrexian":
        left, right = value
        draw.pieslice(bbox, 135, 315, fill=MANA_COLORS.get(left, DEFAULT_MANA_COLOR) + (255,))
        draw.pieslice(bbox, 315, 135, fill=MANA_COLORS.get(right, DEFAULT_MANA_COLOR) + (255,))
        draw.ellipse(bbox, outline=(20, 20, 20, 255), width=border)
        draw_glyph("p", render_size / 2, render_size / 2, font)
    else:
        left, right = value
        left_color = MANA_COLORS.get(left, DEFAULT_MANA_COLOR)
        right_color = MANA_COLORS.get(right, DEFAULT_MANA_COLOR)
        # As printed: first color top-left, second bottom-right, split along
        # the bottom-left-to-top-right diagonal. (Pillow's angles run
        # clockwise from 3 o'clock, so 135..315 is the top-left half.)
        draw.pieslice(bbox, 135, 315, fill=left_color + (255,))
        draw.pieslice(bbox, 315, 135, fill=right_color + (255,))
        draw.ellipse(bbox, outline=(20, 20, 20, 255), width=border)
        small_font = _get_mana_font(int(font_size * 0.55))
        draw_glyph(left, render_size * 0.33, render_size * 0.33, small_font)
        draw_glyph(right, render_size * 0.67, render_size * 0.67, small_font)

    result = img.resize((size, size), Image.LANCZOS)
    _MANA_PIP_CACHE[cache_key] = result
    return result


def render_mana_cost_row(mana_cost, pip_size):
    """Parse a Scryfall `mana_cost` string into a single horizontal RGBA
    strip of rendered pips, left to right in the order Scryfall gives
    them (matches how the cost reads on the real card). Returns None if
    there's nothing to render (no mana cost - lands, tokens, etc.).

    Split cards (layout 'split', e.g. "Fire // Ice") report ONE combined
    string for the whole physical card - "{1}{R} // {1}{U}" - since
    that's the layout with a single shared image_uris/mana_cost at the
    top level our pipeline already uses for them (see image_targets).
    Split on " // " and render each half as its own group with a wider
    gap between groups, so it doesn't read as one garbled cost.
    """
    if not mana_cost:
        return None

    groups = [g for g in mana_cost.split(" // ") if g]
    if not groups:
        return None

    group_rows = []
    for g in groups:
        tokens = re.findall(r"\{([^}]+)\}", g)
        if tokens:
            group_rows.append([render_mana_pip(t, pip_size) for t in tokens])
    if not group_rows:
        return None

    # Between the halves, the same "//" the name uses ("Fire // Ice").
    sep = _mana_separator(pip_size) if len(group_rows) > 1 else None
    pad = max(MANA_PIP_GAP_PX * 2, pip_size // 5)
    group_gap = (sep.width + 2 * pad) if sep else MANA_PIP_GAP_PX * 3
    total_w = sum(sum(p.width for p in grp) + MANA_PIP_GAP_PX * (len(grp) - 1) for grp in group_rows)
    total_w += group_gap * (len(group_rows) - 1)
    row = Image.new("RGBA", (total_w, pip_size), (0, 0, 0, 0))
    x = 0
    for gi, grp in enumerate(group_rows):
        for p in grp:
            row.paste(p, (x, 0), p)
            x += p.width + MANA_PIP_GAP_PX
        if gi < len(group_rows) - 1:
            x -= MANA_PIP_GAP_PX
            if sep:
                row.alpha_composite(sep, (x + pad, (pip_size - sep.height) // 2))
            x += group_gap
    return row


def _mana_separator(pip_size):
    """"//" sized to sit between two rows of pips, white with a dark edge so
    it reads on any background."""
    font = _bold_font(max(8, round(pip_size * 0.8)))
    l, t, r, b = font.getbbox("//")
    edge = max(1, pip_size // 14)
    w, h = r - l + 2 * edge, b - t + 2 * edge
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((edge - l, edge - t), "//", font=font, fill=(255, 255, 255, 240),
                            stroke_width=edge, stroke_fill=(0, 0, 0, 200))
    return im


def _load_scryfall_set_info():
    """Fetch Scryfall's /sets list once (re-fetching after
    KEYRUNE_REFRESH_DAYS) and cache {"parent": {code: parent_code},
    "icon": {code: icon_svg_uri}} for every set. Both come off the same
    paginated fetch, so this replaced the old parent-only version rather
    than adding a second /sets crawl alongside it.

    "parent" backs the art-series/spinoff fallback (a set with no Keyrune
    icon of its own falls back to its parent product's symbol - real Art
    Series cards print the parent's symbol, confirmed via this same
    icon_svg_uri field). "icon" backs the Scryfall-SVG-render fallback
    for sets Keyrune hasn't added support for at all yet (new/upcoming
    sets) - see get_scryfall_raster_icon()."""
    global _SCRYFALL_SET_INFO
    if _SCRYFALL_SET_INFO is not None:
        return _SCRYFALL_SET_INFO

    # _v2: forces one refetch for installs whose cache predates the icon
    # files being versioned by URL (see get_scryfall_raster_icon).
    cache_path = KEYRUNE_DIR / "scryfall_set_info_v2.json"
    if not _is_stale(cache_path, KEYRUNE_REFRESH_DAYS):
        try:
            _SCRYFALL_SET_INFO = json.loads(cache_path.read_text(encoding="utf-8"))
            return _SCRYFALL_SET_INFO
        except Exception:
            pass  # corrupt cache, fall through and refetch

    with _ICON_ASSET_LOCK:
        # Re-check inside the lock in case another thread just refreshed it.
        if not _is_stale(cache_path, KEYRUNE_REFRESH_DAYS):
            try:
                _SCRYFALL_SET_INFO = json.loads(cache_path.read_text(encoding="utf-8"))
                return _SCRYFALL_SET_INFO
            except Exception:
                pass

        info = {"parent": {}, "icon": {}}
        try:
            url = "https://api.scryfall.com/sets"
            while url:
                r = requests.get(url, headers=HEADERS, timeout=TIMEOUT_API)
                r.raise_for_status()
                payload = r.json()
                for s in payload.get("data", []):
                    code = s["code"]
                    parent = s.get("parent_set_code")
                    if parent:
                        info["parent"][code] = parent
                    icon = s.get("icon_svg_uri")
                    if icon:
                        info["icon"][code] = icon
                url = payload.get("next_page") if payload.get("has_more") else None
            logging.info("Loaded Scryfall set info: %d parent relationships, %d icon URIs",
                         len(info["parent"]), len(info["icon"]))
            KEYRUNE_DIR.mkdir(parents=True, exist_ok=True)
            tmp = cache_path.with_suffix(cache_path.suffix + ".tmp")
            tmp.write_text(json.dumps(info), encoding="utf-8")
            tmp.replace(cache_path)
        except Exception as exc:
            # Don't cache a failed (or partial, mid-pagination) fetch as
            # the permanent answer - that would silently disable both
            # fallbacks for every remaining card in the run over one
            # transient 503/timeout. Return the partial result for THIS
            # call only; the next card retries fresh.
            logging.warning("Could not load Scryfall set info: %s", exc)
            return info

        _SCRYFALL_SET_INFO = info

    return _SCRYFALL_SET_INFO


_SCRYFALL_ICON_RASTER_CACHE = {}  # (set_code, rarity, size) -> PIL.Image or None, this run only


def _rasterize_scryfall_svg(svg_text, target_size, samples_per_curve=16, supersample=4):
    """Rasterize a Scryfall set-icon SVG to a single-channel alpha mask.

    Every Scryfall set icon is exactly one <path> element (verified across
    a range of sets, old and new, simple and hole-containing) with no
    groups or transforms, so this only needs to handle that one shape -
    not general SVG. Parses the path with svg.path (pure Python, one
    universal wheel for every Python version - no compiled extension,
    unlike svglib+reportlab, which is what motivated writing this at all:
    reportlab 3.6.x's bundled renderer has no wheel for newer Pythons and
    fails to build from source, and 4.x needs a system Cairo install).

    Handles holes (a ring, a letter with a counter, etc.) by treating each
    M-separated subpath as a separate polygon and XORing them together,
    which is the even-odd fill rule - not exactly SVG's default
    "nonzero", but visually identical for the simple icon shapes here,
    and confirmed correct against real Scryfall icons that mix outer
    shapes with enclosed holes.

    Anti-aliasing comes from supersampling: render at `supersample`x the
    target size as a hard-edged bitmap, then downscale with LANCZOS.
    """
    vb_match = re.search(r'viewBox="([\d.\-\s]+)"', svg_text)
    vb_x, vb_y, vb_w, vb_h = [float(x) for x in vb_match.group(1).split()]
    d_match = re.search(r'<path[^>]*\sd="([^"]+)"', svg_text)

    from svg.path import parse_path as parse_svg_path
    from svg.path.path import Close as SvgPathClose
    from svg.path.path import Move as SvgPathMove

    path = parse_svg_path(d_match.group(1))

    subpaths = []
    current = []
    for seg in path:
        if isinstance(seg, SvgPathMove):
            if current:
                subpaths.append(current)
            current = []
            continue
        if isinstance(seg, SvgPathClose):
            continue
        n = 2 if type(seg).__name__ == "Line" else samples_per_curve
        for t in [i / n for i in range(n + 1)]:
            pt = seg.point(t)
            current.append((pt.real, pt.imag))
    if current:
        subpaths.append(current)

    render_size = target_size * supersample
    scale = render_size / max(vb_w, vb_h)

    def to_px(pt):
        return ((pt[0] - vb_x) * scale, (pt[1] - vb_y) * scale)

    mask = Image.new("1", (render_size, render_size), 0)
    for sp in subpaths:
        if len(sp) < 3:
            continue
        sub_mask = Image.new("1", (render_size, render_size), 0)
        ImageDraw.Draw(sub_mask).polygon([to_px(p) for p in sp], fill=1)
        mask = ImageChops.logical_xor(mask, sub_mask)

    return mask.convert("L").resize((target_size, target_size), Image.LANCZOS)


def get_scryfall_raster_icon(set_code, rarity, size):
    """Last-resort fallback for sets Keyrune hasn't added support for at
    all yet (brand new/upcoming sets) - rasterizes Scryfall's own SVG set
    icon instead, tinted by rarity and cached to disk per (set, rarity,
    size). Keyrune is still checked first everywhere this is called from,
    and stays preferred once it catches up (the KEYRUNE_REFRESH_DAYS
    refresh means that happens automatically on some future run, no
    action needed) - this is purely a gap-filler.

    Requires the svg.path package (pure Python, no native/compiled
    dependency - see _rasterize_scryfall_svg for why that matters here).
    Optional: if not installed, this just returns None and the card
    renders with no icon, same as if Keyrune had nothing either."""
    if not USE_SCRYFALL_SVG_FALLBACK or not HAS_PIL or not set_code:
        return None

    code = set_code.lower()
    rarity_key = (rarity or "common").lower()
    mem_key = (code, rarity_key, size)
    if mem_key in _SCRYFALL_ICON_RASTER_CACHE:
        return _SCRYFALL_ICON_RASTER_CACHE[mem_key]

    icon_uri = _load_scryfall_set_info()["icon"].get(code)
    if not icon_uri:
        _SCRYFALL_ICON_RASTER_CACHE[mem_key] = None
        return None
    # Scryfall versions its icon URLs (".../slz.svg?1796619600") and
    # replaces placeholder icons after a set is revealed, so the files are
    # cached per URL - a new icon gets fetched instead of the old one being
    # kept forever (which is how The Zeta Set kept a placeholder symbol).
    version = hashlib.sha1(icon_uri.encode("utf-8")).hexdigest()[:8]

    png_dir = KEYRUNE_DIR / "scryfall_svg_icons"
    png_cache = png_dir / f"{code}_{version}_{rarity_key}_{size}.png"
    if png_cache.exists():
        try:
            icon = Image.open(png_cache).convert("RGBA")
            _SCRYFALL_ICON_RASTER_CACHE[mem_key] = icon
            return icon
        except Exception:
            pass  # corrupt cache entry, fall through and regenerate

    svg_dir = KEYRUNE_DIR / "scryfall_svgs"
    svg_path = svg_dir / f"{code}_{version}.svg"
    if not svg_path.exists():
        try:
            svg_dir.mkdir(parents=True, exist_ok=True)
            r = requests.get(icon_uri, headers=HEADERS, timeout=TIMEOUT_API)
            r.raise_for_status()
            tmp = svg_path.with_suffix(svg_path.suffix + ".tmp")
            tmp.write_bytes(r.content)
            tmp.replace(svg_path)
        except Exception as exc:
            logging.warning("Could not fetch Scryfall set icon SVG for '%s': %s", code, exc)
            return None  # don't cache the failure

    try:
        svg_text = svg_path.read_text(encoding="utf-8")
        alpha = _rasterize_scryfall_svg(svg_text, size)
    except ImportError:
        logging.warning(
            "svg.path not installed - Scryfall SVG icon fallback disabled. "
            "Run: pip install svg.path"
        )
        _SCRYFALL_ICON_RASTER_CACHE[mem_key] = None
        return None
    except Exception as exc:
        logging.warning("Could not rasterize Scryfall set icon SVG for '%s': %s", code, exc)
        _SCRYFALL_ICON_RASTER_CACHE[mem_key] = None
        return None

    color = RARITY_COLORS.get(rarity_key, DEFAULT_RARITY_COLOR)
    solid = Image.new("RGBA", alpha.size, color[:3] + (255,))
    solid.putalpha(alpha)

    # Tightly crop to the actual ink so the layout math in draw_overlay
    # (which treats a raster icon's bbox as (0, 0, w, h)) is accurate.
    bbox = alpha.getbbox()
    if bbox:
        solid = solid.crop(bbox)

    try:
        png_dir.mkdir(parents=True, exist_ok=True)
        solid.save(png_cache)
    except Exception as exc:
        logging.warning("Could not cache rasterized set icon '%s': %s", code, exc)

    _SCRYFALL_ICON_RASTER_CACHE[mem_key] = solid
    return solid


def set_symbol_image(set_code, rarity, size):
    """The set symbol as printed: filled with its rarity's diagonal
    gradient (silver, gold, mythic orange...) inside an outline. RGBA,
    about size tall, or None when there's no symbol for the set."""
    rarity = (rarity or "common").lower()
    key = (set_code, rarity, size)
    if key in _SET_SYMBOL_CACHE:
        return _SET_SYMBOL_CACHE[key]
    icon = get_set_icon_content(set_code, rarity, size)
    result = None
    if icon:
        pad = max(2, size // 10)
        if icon["kind"] == "glyph":
            l, t, r, b = icon["font"].getbbox(icon["char"])
            mask = Image.new("L", (r - l + pad * 2, b - t + pad * 2), 0)
            ImageDraw.Draw(mask).text((pad - l, pad - t), icon["char"], font=icon["font"], fill=255)
        else:
            alpha = icon["image"].getchannel("A")
            mask = Image.new("L", (alpha.width + pad * 2, alpha.height + pad * 2), 0)
            mask.paste(alpha, (pad, pad))
        light, dark, edge = RARITY_GRADIENTS.get(rarity, RARITY_GRADIENTS["common"])
        stroke = max(1, size // 24)
        outline = mask.filter(ImageFilter.MaxFilter(stroke * 2 + 1))
        ramp = Image.linear_gradient("L").rotate(-45, resample=Image.BILINEAR, expand=True)
        ramp = ramp.crop((ramp.width // 4, ramp.height // 4, ramp.width * 3 // 4, ramp.height * 3 // 4))
        ramp = ramp.resize(mask.size)                       # light at the top-left, dark at the bottom-right
        fill = Image.composite(Image.new("RGB", mask.size, dark), Image.new("RGB", mask.size, light), ramp)
        result = Image.new("RGBA", mask.size, edge + (0,))
        result.putalpha(outline)
        result.paste(fill, (0, 0), mask)
        result = result.crop(result.getbbox() or (0, 0, 1, 1))
    _SET_SYMBOL_CACHE[key] = result
    return result


def get_set_icon_content(set_code, rarity, size):
    """Resolve what to draw for a card's set symbol, trying (in order):
    1. Keyrune's own symbol for this exact set code (preferred - vector
       font glyph, matches the other set symbols pixel-for-pixel style).
    2. Keyrune's symbol for the set's parent product, for spinoff sets
       (art series, etc.) that don't get a distinct symbol in reality.
    3. Scryfall's own SVG icon for this set, rasterized - only reached
       when Keyrune has no entry for the set OR its parent at all, which
       in practice means a set too new for Keyrune to have added yet.

    Returns a dict describing the result:
      {"kind": "glyph", "char": ..., "font": ...}  - draw as text
      {"kind": "raster", "image": PIL.Image}        - paste as image
      None                                          - nothing available
    """
    if not HAS_PIL or not set_code:
        return None

    keyrune_map = _load_keyrune_map()
    code = set_code.lower()
    glyph = keyrune_map.get(code)

    if not glyph:
        parent = _load_scryfall_set_info()["parent"].get(code)
        if parent:
            glyph = keyrune_map.get(parent.lower())

    if glyph:
        font = _get_keyrune_font(size)
        if font:
            return {"kind": "glyph", "char": glyph, "font": font}

    raster = get_scryfall_raster_icon(set_code, rarity, size)
    if raster:
        return {"kind": "raster", "image": raster}

    return None


def _overlay_font_sizes(width, height):
    """Name/artist/glyph point sizes for a canvas of the given dimensions.
    Factored out so main() can pre-warm the Keyrune font cache for
    exactly the size the download threads will ask for."""
    base = min(width, height)
    name_size = max(14, min(60, base // 40))
    artist_size = max(12, int(name_size * 0.75))
    glyph_size = int(artist_size * SET_ICON_SCALE)
    return name_size, artist_size, glyph_size


# --- Card info stored inside each wallpaper ---------------------------------
#
# Wallpapers are saved clean (no text), with the card's details in the
# JPEG's comment segment; the host draws the overlay live (draw_overlay)
# at each monitor's own resolution and with the user's Appearance
# settings. Files without this comment are older renders with the overlay
# burned in - shown as they are, and re-rendered in place by main().

CARD_INFO_PREFIX = b"MTGW "


def encode_card_info(info):
    return CARD_INFO_PREFIX + json.dumps(info, ensure_ascii=True, separators=(",", ":")).encode("ascii")


def card_info_from_image(img):
    """The card info dict stored in an opened image, or None."""
    comment = img.info.get("comment")
    if isinstance(comment, str):
        comment = comment.encode("latin-1", "ignore")
    if not isinstance(comment, bytes) or not comment.startswith(CARD_INFO_PREFIX):
        return None
    try:
        info = json.loads(comment[len(CARD_INFO_PREFIX):].decode("ascii"))
    except (ValueError, UnicodeDecodeError):
        return None
    return info if isinstance(info, dict) else None


def read_card_info(path):
    """Card info from a wallpaper file (reads only the header), or None."""
    try:
        with Image.open(path) as img:
            return card_info_from_image(img)
    except Exception:
        return None


def parse_schema(v):
    """'MAJOR.MINOR' (or a bare int, for state.json files written before
    this format existed) -> comparable (major, minor) tuple."""
    if isinstance(v, (int, float)):
        return (int(v), 0)
    try:
        parts = str(v).split(".")
        return (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
    except (ValueError, IndexError, AttributeError):
        return (0, 0)


def card_info_fields(target):
    """The CARD_INFO_KEYS fields of an image target, with empty defaults."""
    return {k: target.get(k) or (_INFO_EMPTY[k] if k in _INFO_EMPTY else "") for k in CARD_INFO_KEYS}


def patch_card_info(path, info):
    """Replace the card info in a wallpaper's JPEG comment without
    re-encoding the image (the pixels are copied byte for byte). Written
    to a temp file and swapped in, so a reader never sees half a file.
    Returns True on success."""
    path = Path(path)
    try:
        data = path.read_bytes()
        if data[:2] != b"\xff\xd8":
            return False
        out, i = [data[:2]], 2
        while i + 4 <= len(data) and data[i] == 0xFF:
            marker = data[i + 1]
            if marker == 0xDA:  # start of scan: the rest is image data
                break
            length = int.from_bytes(data[i + 2:i + 4], "big")
            seg = data[i:i + 2 + length]
            if not (marker == 0xFE and seg[4:].startswith(CARD_INFO_PREFIX)):
                out.append(seg)
            i += 2 + length
        else:
            return False
        payload = encode_card_info(info)
        if len(payload) + 2 > 0xFFFF:
            return False
        com = b"\xff\xfe" + (len(payload) + 2).to_bytes(2, "big") + payload
        # After SOI and any APPn segments, where Pillow writes it too.
        at = 1
        while at < len(out) and 0xE0 <= out[at][1] <= 0xEF:
            at += 1
        out.insert(at, com)
        out.append(data[i:])
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(b"".join(out))
        os.replace(tmp, path)
        return True
    except Exception as exc:
        logging.debug("Could not patch card info in %s: %s", path.name, exc)
        try:
            path.with_suffix(".tmp").unlink()
        except Exception:
            pass
        return False


# --- Art Series orientation --------------------------------------------
#
# Scryfall serves some Art Series art_crops sideways or upside down, in
# landscape shape too (so ROTATE_PORTRAIT_ART_SERIES can't see it). Each
# Art Series card reprints the art of a normal printing, which is always
# the right way up - so compare the two (the same check as
# tools/audit_art_rotations.py, run on the files already in the library)
# and turn the Art Series file when another rotation clearly matches
# better. New sets get checked on the refresh after they arrive; cards in
# MANUAL_ROTATION_OVERRIDES are left to that list.

ORIENT_SAMPLE = (24, 18)       # small on purpose: matches shape and light, not detail
# Tuned on 60 cards with known answers (30 from MANUAL_ROTATION_OVERRIDES,
# 30 checked as right): 28 of the 30 bad ones fixed, none of the good
# ones touched.
ORIENT_MIN_MARGIN = 0.15        # best rotation vs. as-is
# Sideways Art Series art_crops are nearly always turned the same way
# (368 of the 375 sideways overrides needed 90 degrees counter-clockwise),
# and telling 90 from 270 is the weakest call - so 90 unless 270 is far
# better.
ORIENT_270_MARGIN = 0.3
# The Art Series painting is often wider than the normal card's crop of
# it, so each rotation is also tried as crops of a few sizes and places.
ORIENT_SCALES = (1.0, 0.85, 0.7)
ORIENT_SPOTS = (0.0, 0.5, 1.0)


def _sample(img):
    small = img.resize(ORIENT_SAMPLE, Image.BILINEAR)
    return list(small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata())


def _ncc(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    num = da = db = 0.0
    for x, y in zip(a, b):
        x -= ma
        y -= mb
        num += x * y
        da += x * x
        db += y * y
    return num / ((da * db) ** 0.5) if da and db else 0.0


def _best_crop_score(candidate, ref_sample, aspect):
    w, h = candidate.size
    best = -1.0
    for scale in ORIENT_SCALES:
        cw = min(w, h * aspect) * scale
        ch = cw / aspect
        for fx in ORIENT_SPOTS:
            for fy in ORIENT_SPOTS:
                x, y = (w - cw) * fx, (h - ch) * fy
                if scale == 1.0 and (fx, fy) != (0.5, 0.5) and (w - cw < 2 and h - ch < 2):
                    continue
                crop = candidate.crop((round(x), round(y), round(x + cw), round(y + ch)))
                best = max(best, _ncc(_sample(crop), ref_sample))
    return best


def best_orientation(art, reference):
    """(angle, scores): the counter-clockwise rotation (0/90/180/270, as
    Image.rotate takes it) that makes `art` match `reference` best - 0
    unless another is clearly better."""
    ref = reference.convert("L")
    ref.thumbnail((256, 256))
    art = art.convert("L")
    art.thumbnail((256, 256))
    ref_sample, aspect = _sample(ref), ref.width / ref.height
    scores = {angle: _best_crop_score(art.rotate(angle, expand=True) if angle else art, ref_sample, aspect)
              for angle in (0, 90, 180, 270)}
    best = max(scores, key=scores.get)
    if best == 0 or scores[best] - scores[0] < ORIENT_MIN_MARGIN:
        return 0, scores
    if best == 270 and scores[270] - scores[90] < ORIENT_270_MARGIN:
        best = 90
    return best, scores


def rotate_wallpaper(path, angle):
    """Turn a saved wallpaper in place, keeping its card info."""
    with Image.open(path) as img:
        img.load()
        comment = img.info.get("comment")
        turned = img.convert("RGB").rotate(angle, expand=True)
    tmp = path.with_suffix(".tmp")
    turned.save(tmp, "JPEG", quality=94, **({"comment": comment} if comment else {}))
    os.replace(tmp, path)


def _lead_artist(artist):
    """The first credited artist. Scryfall splits a shared credit across an
    Art Series card's faces ("Leinil Francis Yu" on the front, "Sunny Gho"
    on the back) while the normal printing keeps "Leinil Francis Yu & Sunny
    Gho", so matching on the full credit missed it."""
    return (artist or "").split(" & ")[0].strip().lower()


USER_ROTATIONS_FILE = "user_rotations.json"


def _base_name(name):
    """"Plains (Summer)" -> "plains": Art Series cards sometimes add a
    variant to the name that the normal printing doesn't have."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", name or "").strip().lower()


def user_rotations_path(images_dir):
    return Path(images_dir).parent / ".meta" / USER_ROTATIONS_FILE


def load_user_rotations(images_dir):
    """{filename: degrees} for wallpapers turned by hand from the tray. The
    automatic check leaves them alone."""
    try:
        return json.loads(user_rotations_path(images_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def record_user_rotation(images_dir, filename, angle):
    """Note a hand turn (counter-clockwise degrees, as Image.rotate takes
    it). Stored as the total turn from the downloaded image - including any
    turn the automatic check had made - so a re-download can redo it."""
    path = user_rotations_path(images_dir)
    data = load_user_rotations(images_dir)
    if filename not in data:
        try:
            lib_state = json.loads((path.parent / "state.json").read_text(encoding="utf-8"))
            base = int((lib_state.get("orientation_checked") or {}).get(filename) or 0)
        except (OSError, ValueError, TypeError):
            base = 0
    else:
        base = data[filename]
    data[filename] = (base + angle) % 360
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)
    return data[filename]


def drop_user_rotations(images_dir, id_prefixes):
    """Forget hand turns for these card ids (an override replaced them)."""
    data = load_user_rotations(images_dir)
    ids = tuple(i.lower() for i in id_prefixes)
    keep = {k: v for k, v in data.items() if not k.lower()[:-4].endswith(ids)}
    if keep != data:
        path = user_rotations_path(images_dir)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(keep, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)


def fix_art_series_orientation(cards, state, images_dir):
    """Check each Art Series wallpaper (once) against its normal
    printing's art and turn it if it's sideways or upside down."""
    checked = state.setdefault("orientation_checked", {})
    user_turned = load_user_rotations(images_dir)
    siblings_by_illustration, siblings_by_name = {}, {}
    art_series = []
    for card in cards:
        for tgt in image_targets(card):
            if tgt.get("art_series"):
                art_series.append(tgt)
            else:
                if tgt.get("illustration_id"):
                    siblings_by_illustration.setdefault(tgt["illustration_id"], tgt["filename"])
                artist = _lead_artist(tgt["artist"])
                siblings_by_name.setdefault((_base_name(tgt["name"]), artist), []).append(tgt["filename"])
    turned = 0
    unmatched = 0
    for tgt in art_series:
        name = tgt["filename"]
        if name in checked or tgt.get("manual_rotation") or name in user_turned:
            continue
        path = images_dir / name
        artist = _lead_artist(tgt["artist"])
        # The same illustration first; then every printing with the same
        # name (minus a "(Summer)"-style variant suffix the Art Series card
        # adds) and artist - an artist can paint a card more than once, the
        # best-matching one is the same art.
        candidates = [siblings_by_illustration.get(tgt.get("illustration_id"))] + \
            siblings_by_name.get((_base_name(tgt["name"]), artist), [])
        candidates = [c for c in dict.fromkeys(candidates) if c and (images_dir / c).exists()][:6]
        if not path.exists() or not candidates:
            unmatched += path.exists()
            continue   # checked once both are downloaded
        try:
            best = None
            with Image.open(path) as art:
                art.load()
                for sibling in candidates:
                    with Image.open(images_dir / sibling) as ref:
                        angle, scores = best_orientation(art, ref)
                    if best is None or max(scores.values()) > max(best[1].values()):
                        best = (angle, scores, sibling)
            angle, scores, sibling = best
            if angle:
                rotate_wallpaper(path, angle)
                turned += 1
                logging.info("Turned %s by %d degrees to match %s (scores %s)", name, angle, sibling,
                             {a: round(v, 2) for a, v in scores.items()})
            checked[name] = angle
        except Exception as exc:
            logging.debug("Orientation check failed for %s: %s", name, exc)
    if turned:
        logging.info("Turned %d Art Series wallpaper(s) the right way up", turned)
    if unmatched:
        logging.info("%d Art Series wallpaper(s) have no normal printing to compare with - if one is "
                     "sideways, turn it from the tray (Current cards > the card > Turn ...)", unmatched)
    return turned


def is_current_render(path):
    info = read_card_info(path)
    return info is not None and parse_schema(info.get("schema")) >= parse_schema(RENDER_SCHEMA)


# --- Drawing the overlay -----------------------------------------------------
#
# Each element is rendered as a small RGBA "tile" (shadow included) along
# with its ink box inside the tile, and laid out by ink - fonts pad their
# glyphs differently above and below, so boxes alone don't line up.

OVERLAY_DEFAULTS = {
    "name": True,                    # card name
    "artist": True,                  # "- Artist"
    "set_symbol": True,              # set symbol, tinted by rarity
    "mana_cost": True,               # mana cost as pips
    "caption_corner": "bottom-right",  # name + artist/set block
    "mana_corner": "top-right",
    "scale": 1.0,                    # text/symbol size multiplier
    "margin": 1.0,                   # distance-from-edge multiplier
    "background": "blur",            # around the art: "blur", "color" or "black"
    "frame": "none",                 # card-style frame: see frames.FRAME_STYLES
    "frame_layout": "sides",         # "sides": frame fills the bars beside the art; "card": a card's top half
    "split_colors": False,           # sides layout: two-color cards get one color per bar instead of gold
    "set_style": "symbol",           # set: "symbol" (Keyrune glyph), "code" ("FRA") or "both"
    "collector": "auto",             # "R • M19" line: "auto" (cards printed with it, 2014 on), "always", "off"
    "year": True,                    # card layout: the printing's year ("1993") on the bottom line
    "parent_set": False,             # set code of the parent set (ORI) instead of a promo/Art Series one (PORI)
    "type_line": True,               # "Legendary Creature — Elf Druid" under the name
    "stats": "auto",                 # power/toughness (loyalty, defense): see STATS_STYLES
}
# How power/toughness is drawn. "auto" goes by how the card was printed:
# the Portal starter sets (Portal, Portal Second Age, Portal Three
# Kingdoms) put a sword and shield beside the numbers, other 1993/1997
# frames printed plain text in the corner, 2003 and later frames a box.
PORTAL_SETS = ("por", "p02", "ptk")
STATS_STYLES = ("auto", "box", "icons", "plain", "off")
OVERLAY_CORNERS = ("bottom-right", "bottom-left", "top-right", "top-left")


def _text_tile(text, font, fill=(255, 255, 255, 235), pad=3):
    l, t, r, b = font.getbbox(text)
    tile = Image.new("RGBA", (r - l + 2 * pad, b - t + 2 * pad), (0, 0, 0, 0))
    _draw_text_with_shadow(ImageDraw.Draw(tile), (pad - l, pad - t), text, font, fill=fill)
    return tile, (pad, pad, pad + r - l, pad + b - t)


def _image_tile(image, pad=3, shadow_alpha=200, offsets=((-1, 0), (1, 0), (0, -1), (0, 1), (2, 2), (1, 1))):
    tile = Image.new("RGBA", (image.width + 2 * pad, image.height + 2 * pad), (0, 0, 0, 0))
    shadow = Image.new("RGBA", image.size, (0, 0, 0, shadow_alpha))
    shadow.putalpha(image.getchannel("A").point(lambda a: min(a, shadow_alpha)))
    for dx, dy in offsets:
        tile.alpha_composite(shadow, (pad + dx, pad + dy))
    tile.alpha_composite(image, (pad, pad))
    return tile, (pad, pad, pad + image.width, pad + image.height)


def _flatten(placements):
    """placements: [(tile, ink, ink_x, ink_y)] - where each tile's ink box
    should land. Returns one (tile, ink) covering them all."""
    origins = [(round(ix - ink[0]), round(iy - ink[1])) for tile, ink, ix, iy in placements]
    min_x = min(ox for ox, _ in origins)
    min_y = min(oy for _, oy in origins)
    max_x = max(ox + p[0].width for (ox, _), p in zip(origins, placements))
    max_y = max(oy + p[0].height for (_, oy), p in zip(origins, placements))
    out = Image.new("RGBA", (max_x - min_x, max_y - min_y), (0, 0, 0, 0))
    for (ox, oy), (tile, _, _, _) in zip(origins, placements):
        out.alpha_composite(tile, (ox - min_x, oy - min_y))
    inks = [(ox + ink[0] - min_x, oy + ink[1] - min_y, ox + ink[2] - min_x, oy + ink[3] - min_y)
            for (ox, oy), (_, ink, _, _) in zip(origins, placements)]
    return out, (min(i[0] for i in inks), min(i[1] for i in inks), max(i[2] for i in inks), max(i[3] for i in inks))


def _row(items, gap, nudges=None):
    """Left to right, each element's ink centered on one line."""
    placements, x = [], 0
    for i, (tile, ink) in enumerate(items):
        w, h = ink[2] - ink[0], ink[3] - ink[1]
        placements.append((tile, ink, x, -h / 2 + (nudges or {}).get(i, 0)))
        x += w + gap
    return _flatten(placements)


def _column(items, gap, align_right):
    """Top to bottom, ink-to-ink gap, aligned on the left or right edge."""
    width = max(ink[2] - ink[0] for _, ink in items)
    placements, y = [], 0
    for tile, ink in items:
        w, h = ink[2] - ink[0], ink[3] - ink[1]
        placements.append((tile, ink, width - w if align_right else 0, y))
        y += h + gap
    return _flatten(placements)


def overlay_style(style):
    """Fills in defaults and sanitizes a style dict (it comes from a
    hand-editable config file)."""
    s = {**OVERLAY_DEFAULTS, **(style or {})}
    if s["background"] not in BACKGROUNDS:
        s["background"] = OVERLAY_DEFAULTS["background"]
    if s["frame"] not in ("none", "card", "modern", "m2003", "retro", "classic", "future"):
        s["frame"] = "none"
    if s["frame_layout"] not in ("sides", "card"):
        s["frame_layout"] = "sides"
    s["split_colors"] = bool(s["split_colors"])
    s["type_line"] = bool(s["type_line"])
    if "rarity_text" in (style or {}) and "collector" not in (style or {}):
        s["collector"] = "always" if style["rarity_text"] else "off"   # 1.0.23-1.0.25 setting
    if s["collector"] not in ("auto", "always", "off"):
        s["collector"] = OVERLAY_DEFAULTS["collector"]
    s["year"] = bool(s["year"])
    s["parent_set"] = bool(s["parent_set"])
    if s["set_style"] not in ("symbol", "code", "both"):
        s["set_style"] = OVERLAY_DEFAULTS["set_style"]
    if s["stats"] not in STATS_STYLES:
        s["stats"] = OVERLAY_DEFAULTS["stats"]
    for corner in ("caption_corner", "mana_corner"):
        if s[corner] not in OVERLAY_CORNERS:
            s[corner] = OVERLAY_DEFAULTS[corner]
    for key, lo, hi in (("scale", 0.25, 4.0), ("margin", 0.0, 10.0)):
        try:
            s[key] = min(hi, max(lo, float(s[key])))
        except (TypeError, ValueError):
            s[key] = OVERLAY_DEFAULTS[key]
    return s


def draw_overlay(img, info, style=None, insets=(0, 0, 0, 0)):
    """Draws a card's name, artist + set symbol, and mana cost onto img
    (returns a new RGB image). info: the dict stored in the wallpaper
    (card_info_from_image). style: OVERLAY_DEFAULTS keys. insets: extra
    space to keep clear on (left, top, right, bottom) - the taskbar."""
    img = img.convert("RGB") if img.mode != "RGB" else img.copy()
    if not HAS_PIL or not info:
        return img
    s = overlay_style(style)
    w, h = img.size
    base_name, base_artist, _ = _overlay_font_sizes(w, h)
    name_size = max(8, round(base_name * s["scale"]))
    artist_size = max(7, round(base_artist * s["scale"]))
    mx, my = round(max(12, w // 70) * s["margin"]), round(max(12, h // 70) * s["margin"])
    left, top = insets[0] + mx, insets[1] + my
    right, bottom = w - insets[2] - mx, h - insets[3] - my

    blocks = {}  # corner -> [(tile, ink)], from the edge inward

    rows = []
    name = info.get("name") or ""
    if s["name"] and name:
        rows.append(_text_tile(name, _get_font(name_size, name)))
    type_parts = []
    type_line = info.get("type_line") or ""
    if s["type_line"] and type_line:
        type_parts.append(_text_tile(type_line, _get_font(artist_size, type_line), fill=(225, 225, 225, 225)))
    stats = stats_tile(info, s["stats"], artist_size)
    if stats:
        type_parts.append(stats)
    if type_parts:
        rows.append(_row(type_parts, max(6, artist_size // 2)))
    collector = collector_text(info, s["collector"], s["parent_set"])
    parts, nudges = [], {}
    artist = info.get("artist") or ""
    if s["artist"] and artist:
        parts.append(_text_tile(f"- {artist}", _get_font(artist_size, artist)))
    set_code = display_set_code(info, s["parent_set"])
    if s["set_symbol"] and set_code and s["set_style"] in ("symbol", "both") and printed_symbol(info):
        symbol = set_symbol_image(info["set"], symbol_rarity(info), int(artist_size * SET_ICON_SCALE))
        if symbol:
            parts.append(_image_tile(symbol, shadow_alpha=120, offsets=((1, 1), (2, 2))))
            nudges[len(parts) - 1] = SET_ICON_Y_NUDGE_PX
        elif s["set_style"] == "symbol":
            parts.append(_text_tile(set_code, _get_font(artist_size)))   # no glyph for this set: its code
    # Set code and rarity on the artist's line, after the symbol: the
    # collector text ("U • M19") already carries the code, so it's shown once.
    if collector:
        parts.append(_text_tile(collector, _get_font(artist_size)))
    elif s["set_symbol"] and set_code and s["set_style"] in ("code", "both"):
        parts.append(_text_tile(set_code, _get_font(artist_size)))
    if parts:
        rows.append(_row(parts, max(SET_ICON_GAP_MIN_PX, artist_size // 3), nudges))
    if rows:
        caption = _column(rows, max(2, round(NAME_ARTIST_GAP_PX * s["scale"])),
                          align_right=s["caption_corner"].endswith("right"))
        blocks.setdefault(s["caption_corner"], []).append(caption)

    if s["mana_cost"] and info.get("mana_cost"):
        pips = render_mana_cost_row(info["mana_cost"], max(10, int(name_size * MANA_PIP_SCALE)))
        if pips:
            mana = _image_tile(pips, shadow_alpha=160, offsets=((2, 2), (1, 1)))
            if s["mana_corner"].startswith("top"):
                blocks.setdefault(s["mana_corner"], []).insert(0, mana)  # top: mana at the edge
            else:
                blocks.setdefault(s["mana_corner"], []).append(mana)     # bottom: above the caption

    gap = max(4, name_size // 2)
    for corner, items in blocks.items():
        cursor = bottom if corner.startswith("bottom") else top
        for tile, ink in items:
            iw, ih = ink[2] - ink[0], ink[3] - ink[1]
            x = right - iw if corner.endswith("right") else left
            if corner.startswith("bottom"):
                y = cursor - ih
                cursor = y - gap
            else:
                y = cursor
                cursor = y + ih + gap
            ox, oy = round(x - ink[0]), round(y - ink[1])
            halo, pad = _halo(tile, max(4, name_size // 3))
            img.paste((0, 0, 0), (ox - pad, oy - pad), halo)
            img.paste(tile, (ox, oy), tile)
    return img


RARITY_LETTERS = {"common": "C", "uncommon": "U", "rare": "R", "mythic": "M", "special": "S",
                  "bonus": "B", "timeshifted": "T"}


def rarity_letter(info):
    """The letter printed in a card's collector line: C, U, R, M (S, B, T
    for special rarities), and L for basic lands."""
    if (info.get("type_line") or "").lower().startswith("basic"):
        return "L"
    return RARITY_LETTERS.get((info.get("rarity") or "").lower(), "")


def _plain_tile(text, font, fill, pad=2):
    l, t, r, b = font.getbbox(text)
    tile = Image.new("RGBA", (r - l + 2 * pad, b - t + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((pad - l, pad - t), text, font=font, fill=fill)
    return tile, (pad, pad, pad + r - l, pad + b - t)


# What a printing actually showed, by era (released date, falling back to
# the frame when a file predates storing the date):
# - Alpha through Fifth Edition (and the other early core printings) had no
#   expansion symbol; Chronicles reused its cards' original sets' symbols.
# - Symbols were plain black until Exodus (June 1998) colored them by rarity.
# - The collector line with rarity letter and set code ("R • M15 • EN")
#   started with Magic 2015 (July 2014).
NO_SYMBOL_SETS = {"lea", "leb", "2ed", "3ed", "4ed", "5ed", "sum", "ced", "cei", "fbb", "4bb", "chr"}
PRE_EXODUS_1997_SETS = {"mir", "vis", "wth", "tmp", "sth", "por", "5ed"}
EXODUS = "1998-06-15"
MAGIC_2015 = "2014-07-18"


def _released(info):
    return str(info.get("released") or "")


def printed_symbol(info):
    """False for printings that had no expansion symbol."""
    return (info.get("set") or "").lower() not in NO_SYMBOL_SETS


def symbol_rarity(info):
    """The rarity whose colors the printed symbol had: the card's, or
    "common" (plain black) before Exodus."""
    released = _released(info)
    if released:
        colored = released >= EXODUS
    else:
        colored = str(info.get("frame") or "") != "1993" and (info.get("set") or "").lower() not in PRE_EXODUS_1997_SETS
    return (info.get("rarity") or "common") if colored else "common"


def printed_collector(info):
    """True for printings with the Magic 2015 collector line."""
    released = _released(info)
    return released >= MAGIC_2015 if released else str(info.get("frame") or "") == "2015"


def display_set_code(info, parent_only=False):
    """The set code to show: the printing's own (PORI, AHOB), or with
    parent_only its parent set's (ORI, HOB) for promos, Art Series and
    other sub-sets, from Scryfall's set list."""
    code = (info.get("set") or "").lower()
    if parent_only and code:
        try:
            parent = (_load_scryfall_set_info().get("parent") or {}).get(code)
        except Exception:
            parent = None
        code = parent or code
    return code.upper()


def collector_text(info, mode, parent_only=False):
    """"R • M19" (rarity letter, set code) per mode: "auto" only for cards
    printed with it, "always", or "off"."""
    if mode == "off" or not info or (mode == "auto" and not printed_collector(info)):
        return ""
    parts = [p for p in (rarity_letter(info), display_set_code(info, parent_only)) if p]
    return " \u2022 ".join(parts)


def print_year(info):
    """The printing's year ("1993"), or "" without a date."""
    year = _released(info)[:4]
    return year if year.isdigit() else ""


def _stats_text(info):
    """("pt", "2/3"), ("loyalty", "4"), ("defense", "5") or None."""
    p, t = info.get("power") or "", info.get("toughness") or ""
    if p != "" and t != "":
        return "pt", f"{p}/{t}"
    if info.get("loyalty"):
        return "loyalty", str(info["loyalty"])
    if info.get("defense"):
        return "defense", str(info["defense"])
    return None


def _bold_font(size):
    for path in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return _get_font(size)


def _sword_icon(size, fill=(235, 235, 235, 255)):
    """A small upright sword, drawn 4x and scaled down for smooth edges."""
    k = 4
    w = h = size * k
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = w / 2
    blade_w = w * 0.20
    d.polygon([(cx, h * 0.02), (cx + blade_w / 2, h * 0.14), (cx + blade_w / 2, h * 0.66),
               (cx - blade_w / 2, h * 0.66), (cx - blade_w / 2, h * 0.14)], fill=fill)
    d.rounded_rectangle([cx - w * 0.30, h * 0.66, cx + w * 0.30, h * 0.74], radius=w * 0.03, fill=fill)
    d.rectangle([cx - w * 0.05, h * 0.74, cx + w * 0.05, h * 0.92], fill=fill)
    d.ellipse([cx - w * 0.09, h * 0.88, cx + w * 0.09, h * 1.0 - 1], fill=fill)
    im = im.rotate(-35, resample=Image.BICUBIC, center=(w / 2, h / 2))
    return im.resize((size, size), Image.LANCZOS)


def _shield_icon(size, fill=(235, 235, 235, 255)):
    k = 4
    w = h = size * k
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    pts = [(w * 0.12, h * 0.10), (w * 0.50, h * 0.02), (w * 0.88, h * 0.10), (w * 0.86, h * 0.50)]
    # Curved lower half: sample a quadratic toward the point at the bottom.
    for i in range(1, 9):
        u = i / 8
        pts.append((w * (0.86 - 0.36 * u), h * (0.50 + 0.46 * u - 0.10 * u * (1 - u))))
    for i in range(1, 8):
        u = i / 8
        pts.append((w * (0.50 - 0.36 * u), h * (0.96 - 0.46 * u - 0.10 * u * (1 - u))))
    pts.append((w * 0.14, h * 0.50))
    d.polygon(pts, fill=fill)
    return im.resize((size, size), Image.LANCZOS)


def _badge_tile(text, font, size, kind):
    """Loyalty in the planeswalker crest (flat top, straight sides, pointed
    bottom), defense in the battle's notched shield, number inside. Drawn
    4x and scaled down for smooth edges."""
    l, t, r, b = font.getbbox(text)
    tw, th = r - l, b - t
    bw = max(round(size * 1.6), tw + size)
    bh = round(max(size * 1.9, th * 2.0))
    k = 4
    W, H = bw * k, bh * k
    im = Image.new("RGBA", (W + 4 * k, H + 4 * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    o = 2 * k
    if kind == "loyalty":
        pts = [(o, o + H * 0.10), (o + W * 0.5, o), (o + W, o + H * 0.10), (o + W, o + H * 0.62),
               (o + W * 0.5, o + H), (o, o + H * 0.62)]
    else:   # defense: shield with a notch in the top edge
        pts = [(o, o), (o + W * 0.35, o), (o + W * 0.5, o + H * 0.10), (o + W * 0.65, o), (o + W, o),
               (o + W, o + H * 0.55), (o + W * 0.5, o + H), (o, o + H * 0.55)]
    d.polygon(pts, fill=(20, 20, 20, 210))
    d.line(pts + [pts[0]], fill=(230, 230, 230, 230), width=max(k, size * k // 9), joint="curve")
    im = im.resize((bw + 4, bh + 4), Image.LANCZOS)
    dd = ImageDraw.Draw(im)
    cx, cy = 2 + bw / 2, 2 + bh * (0.42 if kind == "loyalty" else 0.44)
    dd.text((cx - tw / 2 - l, cy - th / 2 - t), text, font=font, fill=(255, 255, 255, 245))
    return im, (2, 2, 2 + bw, 2 + bh)


def stats_tile(info, mode, size, ink=None):
    """Power/toughness (or loyalty/defense) as an overlay tile, or None.
    mode: one of STATS_STYLES; "auto" picks plain text for the 1993/1997
    frames and a box for 2003 and later."""
    if mode == "off" or not info:
        return None
    found = _stats_text(info)
    if not found:
        return None
    kind, text = found
    if mode == "auto":
        if kind == "pt" and str(info.get("set") or "").lower() in PORTAL_SETS:
            mode = "icons"
        elif kind == "pt" and str(info.get("frame") or "") in ("1993", "1997"):
            mode = "plain"
        else:
            mode = "box"
    if mode == "icons" and kind != "pt":
        mode = "box"
    font = _bold_font(max(8, round(size * 1.05)))
    # ink: text/icon color for plain and icons (default white with a shadow;
    # the card layout passes dark ink on a white border, no shadow).
    fill = ink or (255, 255, 255, 235)
    if ink:
        text_tile = lambda t: _plain_tile(t, font, fill)
        icon_tile = lambda im: (im, (0, 0, im.width, im.height))
    else:
        text_tile = lambda t: _text_tile(t, font, fill=fill)
        icon_tile = lambda im: _image_tile(im, shadow_alpha=160, offsets=((1, 1), (2, 2)))
    if mode == "plain":
        return text_tile(text)
    if mode == "icons":
        p, t = text.split("/", 1)
        icon = max(8, round(size * 1.15))
        tight = max(2, size // 6)
        sword = _row([icon_tile(_sword_icon(icon, fill)), text_tile(p)], tight)
        shield = _row([icon_tile(_shield_icon(icon, fill)), text_tile(t)], tight)
        return _row([sword, shield], max(5, size // 2))
    if kind in ("loyalty", "defense") and mode != "plain":
        return _badge_tile(text, font, size, kind)
    # box: the number in a framed plate, like the modern P/T box.
    l, t_, r, b = font.getbbox(text)
    tw, th = r - l, b - t_
    padx, pady = max(4, size // 2), max(3, size // 4)
    bw, bh = tw + 2 * padx, th + 2 * pady
    border = max(1, size // 10)
    tile = Image.new("RGBA", (bw + 6, bh + 6), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    d.rounded_rectangle([3, 3, 3 + bw, 3 + bh], radius=max(2, bh // 4), fill=(20, 20, 20, 200),
                        outline=(225, 225, 225, 220), width=border)
    d.text((3 + padx - l, 3 + pady - t_), text, font=font, fill=(255, 255, 255, 240))
    return tile, (3, 3, 3 + bw, 3 + bh)


def _halo(tile, radius, strength=0.85):
    """A soft dark glow following the text's shape (an L mask, padded by
    radius on each side), so captions stay readable over pale frames and
    bright art."""
    pad = radius * 2
    mask = Image.new("L", (tile.width + 2 * pad, tile.height + 2 * pad), 0)
    mask.paste(tile.getchannel("A"), (pad, pad))
    mask = mask.filter(ImageFilter.MaxFilter(2 * (radius // 2) + 1)).filter(ImageFilter.GaussianBlur(radius))
    peak = max(1, mask.getextrema()[1])
    return mask.point(lambda v: min(255, int(v * 255 / peak * strength))), pad


BACKGROUNDS = ("blur", "color", "black")


@functools.lru_cache(maxsize=4)
def _dither_noise(size):
    """Faint grain (around 128) to dither smooth gradients: one 256px
    tile, repeated."""
    tile = Image.effect_noise((256, 256), 2.0).convert("RGB")
    out = Image.new("RGB", size)
    for y in range(0, size[1], 256):
        for x in range(0, size[0], 256):
            out.paste(tile, (x, y))
    return out


def render_to_canvas(art, target_size, fill_style, with_art=True):
    """Art centered on a target_size canvas, the space around it filled:
    "blur" (a stretched, heavily blurred, darkened copy of the art),
    "color" (the art's average color) or "black". The blur runs at 1/8
    scale and is scaled back up - indistinguishable at this blur radius,
    and fast enough to do every time a card is shown."""
    canvas_w, canvas_h = target_size
    art = art.convert("RGB") if art.mode != "RGB" else art

    if fill_style == "blur":
        small = art.resize((max(1, canvas_w // 8), max(1, canvas_h // 8)), Image.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(radius=BLUR_RADIUS / 8))
        if BACKGROUND_BRIGHTNESS != 1.0:
            small = ImageEnhance.Brightness(small).enhance(BACKGROUND_BRIGHTNESS)
        # Scaled straight back up, the 1/8-scale pixels show as a faint
        # grid of lines and the 8-bit steps as bands. Smooth at half scale
        # first, then add a little noise (dither) to break up the banding.
        half = small.resize((max(1, canvas_w // 2), max(1, canvas_h // 2)), Image.BICUBIC)
        half = half.filter(ImageFilter.GaussianBlur(3))
        bg = half.resize(target_size, Image.BILINEAR)
        bg = ImageChops.add(bg, _dither_noise(target_size), 1.0, -128)
    elif fill_style == "color":
        avg = art.resize((1, 1), Image.BOX).getpixel((0, 0))
        bg = Image.new("RGB", target_size, tuple(avg[:3]))
    else:
        bg = Image.new("RGB", target_size, (0, 0, 0))

    if not with_art:
        return bg
    scale = min(canvas_w / art.width, canvas_h / art.height)
    new_w, new_h = max(1, round(art.width * scale)), max(1, round(art.height * scale))
    fg = art.resize((new_w, new_h), Image.LANCZOS)
    bg.paste(fg, ((canvas_w - new_w) // 2, (canvas_h - new_h) // 2))
    return bg


def compose_wallpaper(art, size, info, style=None, insets=(0, 0, 0, 0)):
    """The full wallpaper for one monitor: art, the space around it
    (background, or a card-style frame run out to the screen edges), and
    the overlay text - or, with frame_layout "card", the art inside the
    top half of a card (frames.py)."""
    s = overlay_style(style)
    size = tuple(size)
    if s["frame"] != "none":
        import frames

        if frames.resolve_style(s["frame"], info) and s["frame_layout"] == "sides":
            # Future Sight puts the mana cost down its own lane on the left.
            # Future Sight shows the mana cost down its own lane, never in a corner.
            future = frames.resolve_style(s["frame"], info) == "future"
            img = frames.draw_side_borders(art, info, s["frame"], size, s["split_colors"], s["mana_cost"])
            return draw_overlay(img, info, {**s, "mana_cost": False} if future else s, insets)
        if frames.resolve_style(s["frame"], info):
            canvas = render_to_canvas(art, size, s["background"], with_art=False)
            mx, my = round(max(12, size[0] // 60) * s["margin"]), round(max(12, size[1] // 40) * s["margin"])
            area = (insets[0] + mx, insets[1] + my, size[0] - insets[2] - mx, size[1] - insets[3] - my)
            show = {k: s[k] for k in ("name", "artist", "set_symbol", "mana_cost", "type_line", "set_style",
                                      "collector", "year", "stats", "parent_set")}
            return frames.draw_framed(canvas, art, info, s["frame"], show, area, s["split_colors"])
    return draw_overlay(render_to_canvas(art, size, s["background"]), info, s, insets)


COMPANION_SCALE = 0.84   # companions' height relative to the main card's


def multi_layout(size, aspects, gutter_frac=0.018):
    """Boxes (x0, y0, x1, y1) for several card arts side by side on one
    wide screen. aspects: width/height of each art, main card first.
    The main card goes in the middle (three cards) or on the left (two),
    full height; companions are COMPANION_SCALE of its height, centered
    vertically. Everything shrinks evenly if it wouldn't fit across.
    Returns boxes in the same order as aspects."""
    W, H = size
    n = len(aspects)
    heights = [H] + [H * COMPANION_SCALE] * (n - 1)
    widths = [a * h for a, h in zip(aspects, heights)]
    gutter = W * gutter_frac
    available = W - gutter * (n + 1)
    shrink = min(1.0, available / sum(widths))
    widths = [w * shrink for w in widths]
    heights = [h * shrink for h in heights]
    # Screen order: [companion, main, companion] or [main, companion].
    order = [1, 0, 2] if n == 3 else list(range(n))
    total = sum(widths) + gutter * (n - 1)
    x = (W - total) / 2
    boxes = [None] * n
    for i in order:
        y = (H - heights[i]) / 2
        boxes[i] = (round(x), round(y), round(x + widths[i]), round(y + heights[i]))
        x += widths[i] + gutter
    return boxes


def compose_multi(cards, size, style=None, insets=(0, 0, 0, 0)):
    """Several cards on one wide screen (an ultrawide monitor). cards:
    [(art, info), ...], main card first. Returns (image, main_box) - the
    main card's box, which is what drives the RGB colors."""
    s = overlay_style(style)
    size = tuple(size)
    main_art, main_info = cards[0]
    boxes = multi_layout(size, [a.width / a.height for a, _ in cards])
    framed = False
    if s["frame"] != "none" and main_info:
        import frames

        frame_style = frames.resolve_style(s["frame"], main_info)
        if frame_style:
            canvas, rim = frames.background_for(main_info, s["frame"], size, s["split_colors"])
            framed = True
    if framed:
        frames.screen_border(canvas, main_info)
    else:
        canvas = render_to_canvas(main_art, size, s["background"], with_art=False)
    future_main = False
    for i, ((art, info), box) in enumerate(zip(cards, boxes)):
        panel = art.convert("RGB").resize((box[2] - box[0], box[3] - box[1]), Image.LANCZOS)
        if framed:
            card_style = (frames.resolve_style(s["frame"], info) if info else None) or frame_style
            if s["frame"] == "card" and frames.frameless(info):
                canvas.paste(panel, box[:2])  # borderless / full art: no frame, as printed
                continue
            canvas = frames.art_window(canvas, panel, box, card_style, rim)
            if i == 0 and card_style == "future":
                # Future Sight shows the mana cost down its lane, not in a corner.
                kind = frames.frame_kinds(info, "future", s["split_colors"])[0]
                canvas = frames.future_arc_pips(canvas, box, info, frames.PALETTES["future"][kind][0],
                                                s["mana_cost"])
                future_main = True
        else:
            canvas.paste(panel, box[:2])
    # Text: the main card as configured; companions smaller, without mana cost.
    for i, ((art, info), box) in enumerate(zip(cards, boxes)):
        if not info:
            continue
        panel_style = ({**s, "mana_cost": False} if future_main else s) if i == 0 else \
            {**s, "mana_cost": False, "scale": s["scale"] * 0.8}
        bottom_inset = max(0, insets[3] - (size[1] - box[3]))
        region = canvas.crop(box)
        region = draw_overlay(region, info, panel_style, (0, 0, 0, bottom_inset))
        canvas.paste(region, box[:2])
    return canvas, boxes[0]


def process_image_bytes(content, target):
    """Rotation fixes only; returns JPEG bytes of the card's art with its
    details stored in the file (card_info_from_image). No canvas, no text:
    the host composes the background and overlay live (compose_wallpaper),
    so appearance changes never need a re-render. target: an image_targets
    entry."""
    if not HAS_PIL:
        return content
    try:
        img = Image.open(io.BytesIO(content))
        if target.get("manual_rotation"):
            # A known, verified fix for a specific mis-oriented source
            # image - takes precedence over the aspect-ratio guess below,
            # since we already know the actual answer for this card.
            img = img.rotate(-target["manual_rotation"], expand=True)
        elif target.get("rotate_if_portrait") and img.height > img.width:
            img = img.rotate(-90, expand=True)
        info = {"schema": INFO_SCHEMA, **card_info_fields(target)}
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=94, comment=encode_card_info(info))
        return buf.getvalue()
    except Exception as exc:
        # Raise rather than save the raw bytes: if Pillow can't read it, it
        # isn't a usable wallpaper, and saving it would make every later run
        # skip it. download_image records the error and retries next run.
        raise ValueError(f"image processing failed: {exc}") from exc


# ----------------------------------------------------------------------
# Scryfall API
# ----------------------------------------------------------------------

def fetch_bulk_manifest():
    r = requests.get("https://api.scryfall.com/bulk-data", headers=HEADERS, timeout=TIMEOUT_API)
    r.raise_for_status()
    for entry in r.json().get("data", []):
        if entry.get("type") == BULK_TYPE:
            return entry
    raise RuntimeError(f"Bulk data type '{BULK_TYPE}' not found")


def progress(text="", end="\n"):
    """Console progress. Never fatal: run without a console (the app's
    background refresh), or after the app reading our output has exited
    (an update restarts it), stdout can be gone - writing then raises
    OSError, which must not kill the download."""
    try:
        print(text, end=end, flush=True)
    except (OSError, ValueError):
        pass


def download_bulk_json(bulk_info, dest):
    # Scryfall retired the plain-JSON download_uri; bulk data is now
    # gzip-compressed JSONL only, via jsonl_download_uri. We just stream
    # the raw .gz bytes to disk here - decompression happens at parse time.
    url = bulk_info["jsonl_download_uri"]
    logging.info("Downloading bulk data: %s", url)
    with requests.get(url, headers=HEADERS, stream=True, timeout=TIMEOUT_BULK) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        downloaded = 0
        last_pct = -1
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                f.write(chunk)
                downloaded += len(chunk)
                if total:
                    pct = downloaded * 100 // total
                    if pct != last_pct and pct % 5 == 0:
                        progress(f"\rBulk data: {pct:3d}% ({downloaded // 1024 // 1024}/{total // 1024 // 1024} MB)", end="")
                        last_pct = pct
        tmp.replace(dest)
    progress()
    logging.info("Bulk data saved to %s", dest)


# ----------------------------------------------------------------------
# Image download
# ----------------------------------------------------------------------

def download_image(target, session):
    filename = target["filename"]
    dest = IMAGES_DIR / filename
    # "replace": an older render being re-rendered in place (see main()).
    if not target.get("replace") and dest.exists() and dest.stat().st_size > 1000:
        return filename, "skipped", None

    try:
        r = session.get(target["url"], headers=HEADERS, timeout=TIMEOUT_IMAGE)
        r.raise_for_status()
        if len(r.content) < 1000:
            return filename, "error", "response too small"
        # A CDN block or challenge page can come back as 200 text/html;
        # saved as a .jpg it would be a broken wallpaper that every later
        # run skips (size > 1000), so it would never be retried.
        content_type = r.headers.get("Content-Type", "")
        if content_type and not content_type.lower().startswith("image/"):
            return filename, "error", f"not an image ({content_type.split(';')[0]})"

        content = process_image_bytes(r.content, target)

        tmp = dest.with_suffix(dest.suffix + ".tmp")
        with open(tmp, "wb") as f:
            f.write(content)
        tmp.replace(dest)
        time.sleep(REQUEST_DELAY_MS / 1000.0)
        return filename, "downloaded", None
    except Exception as exc:
        return filename, "error", str(exc)


# ----------------------------------------------------------------------
# State
# ----------------------------------------------------------------------

def load_state():
    state_file = META_DIR / "state.json"
    if state_file.exists():
        try:
            return json.loads(state_file.read_text(encoding="utf-8"))
        except Exception:
            logging.warning("state.json was unreadable, starting fresh")
    return {}


def save_state(state):
    state_file = META_DIR / "state.json"
    state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    META_DIR.mkdir(parents=True, exist_ok=True)
    setup_logging()

    logging.info("=" * 64)
    logging.info("MTG Wallpaper Downloader starting")
    logging.info("Output: %s", IMAGES_DIR)
    logging.info("Bulk type: %s", BULK_TYPE)
    logging.info("Saving art only - the host draws backgrounds and overlays live")

    state = load_state()

    bulk_info = fetch_bulk_manifest()
    logging.info("Scryfall bulk: %s (updated %s, %.1f MB compressed)",
                 bulk_info.get("name"), bulk_info.get("updated_at"), bulk_info.get("compressed_size", 0) / 1e6)

    # Scryfall retired the uncompressed bulk.json format in favor of
    # gzip-compressed JSONL (one card object per line). Clean up any old
    # cached bulk.json left over from before that change - it's dead
    # weight now (nothing reads it).
    legacy_bulk_json = META_DIR / "bulk.json"
    if legacy_bulk_json.exists():
        try:
            legacy_bulk_json.unlink()
            logging.info("Removed legacy bulk.json (superseded by bulk.jsonl.gz)")
        except Exception as exc:
            logging.warning("Could not remove legacy bulk.json: %s", exc)

    bulk_jsonl_path = META_DIR / "bulk.jsonl.gz"
    needs_redownload = (not bulk_jsonl_path.exists() or state.get("last_bulk_updated") != bulk_info["updated_at"])
    if needs_redownload:
        download_bulk_json(bulk_info, bulk_jsonl_path)
        state["last_bulk_updated"] = bulk_info["updated_at"]
    else:
        logging.info("Bulk data is current; reusing cached copy")

    logging.info("Parsing bulk data...")
    cards = []
    with gzip.open(bulk_jsonl_path, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                cards.append(json.loads(line))
    logging.info("Loaded %d card records", len(cards))

    if not HAS_PIL:
        logging.warning("Pillow not installed - canvas/rotation/overlay disabled. Run: pip install Pillow")

    # A render-schema change (RENDER_SCHEMA) re-renders existing files in
    # place rather than deleting them first, so the slideshow never runs
    # dry mid-migration: each file records the schema it was rendered with,
    # and while a migration is pending, files from an older schema (or
    # with no record - the old burned-in-overlay renders) are queued for
    # replacement after the brand-new cards.
    stored_schema = state.get("schema_version", "0.0")
    if parse_schema(stored_schema) < parse_schema(RENDER_SCHEMA):
        logging.info("Render schema v%s -> v%s: existing wallpapers will be re-rendered in place",
                     stored_schema, RENDER_SCHEMA)
        state["schema_version"] = RENDER_SCHEMA
        state["rerender_pending"] = True
        save_state(state)
    if parse_schema(state.get("info_schema", "0.0")) < parse_schema(INFO_SCHEMA):
        state["info_schema"] = INFO_SCHEMA
        state["info_patch_pending"] = True
        save_state(state)

    # Remove any cached files for cards the current skip rules now exclude
    # (checklist/substitute cards, Alchemy rebalances, MANUAL_SKIP_IDS,
    # etc.) - runs every time, independent of schema version, same as the
    # two override loops below. A skip-rule change is exclusion-only (it
    # never touches how a KEPT card's pixels are rendered), so it doesn't
    # need the full schema-version wipe - just remove what's newly
    # unwanted and let the download loop simply not re-fetch it.
    skip_removed = 0
    for card in cards:
        if not card_should_skip(card):
            continue
        if "card_faces" in card:
            fns = [card_filename(card, face_idx=i) for i in range(len(card["card_faces"]))]
        else:
            fns = [card_filename(card)]
        for fn in fns:
            fp = IMAGES_DIR / fn
            if fp.exists():
                try:
                    fp.unlink()
                    skip_removed += 1
                except Exception:
                    pass
    if skip_removed:
        logging.info("Removed %d file(s) matching current skip rules", skip_removed)

    # Manual rotation overrides apply regardless of schema version - if a
    # cached file matches one of the id prefixes above, wipe it so the
    # normal download loop below regenerates it with the fix applied.
    # Cheap even with an empty override dict, so this always runs.
    # Only overrides that are new or changed since the last run (recorded
    # in state); before that was recorded, every override in place had
    # been applied already.
    applied = state.get("rotation_overrides_applied")
    if applied is None:
        applied = dict(MANUAL_ROTATION_OVERRIDES)
    fixed = 0
    changed_ids = []
    for id_prefix, rotation in MANUAL_ROTATION_OVERRIDES.items():
        if applied.get(id_prefix) == rotation:
            continue
        changed_ids.append(id_prefix)
        for fp in IMAGES_DIR.glob(f"*{id_prefix}.jpg"):
            try:
                fp.unlink()
                fixed += 1
            except Exception as exc:
                logging.warning("Could not remove %s for rotation fix: %s", fp.name, exc)
    if changed_ids:
        # The override now carries the turn: a hand turn of the same card
        # would be applied on top of it.
        drop_user_rotations(IMAGES_DIR, changed_ids)
    state["rotation_overrides_applied"] = dict(MANUAL_ROTATION_OVERRIDES)
    save_state(state)
    if fixed:
        logging.info("Removed %d file(s) matching manual rotation overrides for re-render", fixed)

    # Same idea for MANUAL_SKIP_IDS: remove any already-cached file for a
    # newly-excluded card immediately, without waiting for (or forcing) a
    # full schema-version wipe of everything else.
    if MANUAL_SKIP_IDS:
        removed = 0
        for id_prefix in MANUAL_SKIP_IDS:
            for fp in IMAGES_DIR.glob(f"*{id_prefix}.jpg"):
                try:
                    fp.unlink()
                    removed += 1
                except Exception as exc:
                    logging.warning("Could not remove %s for manual skip: %s", fp.name, exc)
        if removed:
            logging.info("Removed %d file(s) matching MANUAL_SKIP_IDS", removed)

    # Cards with a printed_name (the name actually shown on the card,
    # which for a handful of sets - Through the Omenpaths reskinning
    # Marvel's Spider-Man, some foreign/promo variants - differs from the
    # functional/oracle `name`) now display that instead. Older cached
    # files rendered before this fix have the wrong name baked in, so
    # wipe any of those so they regenerate - this is a display-only
    # change for an identifiable subset of cards, not a pixel-format
    # change for everything, so it doesn't need a full schema wipe.
    # The name is stored in the file's card info, so a fix is a lossless
    # info patch, not a re-download - and only where the name differs.
    renamed = 0
    for card in cards:
        has_printed_name = bool(card.get("printed_name")) or any(
            f.get("printed_name") for f in card.get("card_faces", [])
        )
        if not has_printed_name:
            continue
        for tgt in image_targets(card):
            fp = IMAGES_DIR / tgt["filename"]
            if not fp.exists():
                continue
            info = read_card_info(fp)
            if info is not None and info.get("name") != tgt["name"]:
                if patch_card_info(fp, {**info, **card_info_fields(tgt)}):
                    renamed += 1
    if renamed:
        logging.info("Updated the displayed name in %d wallpaper(s)", renamed)

    todo, rerenders = [], []
    info_patch_pending = state.get("info_patch_pending", False)
    patched = patch_failed = 0
    expected_files = set()
    for card in cards:
        for tgt in image_targets(card):
            expected_files.add(tgt["filename"])
            dest = IMAGES_DIR / tgt["filename"]
            if not dest.exists() or dest.stat().st_size < 1000:
                todo.append(tgt)
                continue
            # Every run, not only while a migration is flagged: an old file
            # with its overlay burned in (no card info) that slipped through
            # a migration would otherwise stay forever - drawn as it is,
            # ignoring the Appearance settings. Reading the header of each
            # file takes a couple of seconds for the whole library.
            info = read_card_info(dest)
            schema = parse_schema((info or {}).get("schema"))
            if schema < parse_schema(RENDER_SCHEMA):
                rerenders.append({**tgt, "replace": True})
            elif info_patch_pending and schema < parse_schema(INFO_SCHEMA):
                if patch_card_info(dest, {**info, **card_info_fields(tgt), "schema": INFO_SCHEMA}):
                    patched += 1
                else:
                    patch_failed += 1
    todo += rerenders  # new cards first
    if rerenders:
        logging.info("%d wallpaper(s) are from an older version (overlay burned in) - downloading them again", len(rerenders))
    if info_patch_pending:
        logging.info("Updated the card info in %d wallpaper(s) (%d failed, retried next run)", patched, patch_failed)
        if not patch_failed:
            state.pop("info_patch_pending", None)
            save_state(state)

    logging.info("Pending downloads: %d (%d of them re-rendering existing wallpapers)", len(todo), len(rerenders))
    if not todo:
        logging.info("All caught up. Nothing to do.")
        state.pop("rerender_pending", None)
    else:
        session = requests.Session()
        user_turned = load_user_rotations(IMAGES_DIR)
        successes = skipped = errors = 0
        started = time.time()
        with ThreadPoolExecutor(max_workers=THREADS) as pool:
            futures = {pool.submit(download_image, tgt, session): tgt["filename"] for tgt in todo}
            total = len(futures)
            for i, future in enumerate(as_completed(futures), 1):
                fn, status, err = future.result()
                if status == "downloaded":
                    successes += 1
                    # A fresh download is the raw, possibly sideways image
                    # again: its earlier orientation check no longer applies
                    # (stale entries here are how re-rendered Art Series
                    # cards stayed sideways), and a hand turn is redone.
                    state.setdefault("orientation_checked", {}).pop(fn, None)
                    turn = user_turned.get(fn)
                    if turn:
                        try:
                            rotate_wallpaper(IMAGES_DIR / fn, turn)
                        except Exception as exc:
                            logging.warning("Couldn't redo the hand turn of %s: %s", fn, exc)
                elif status == "skipped":
                    skipped += 1
                else:
                    errors += 1
                    logging.warning("Failed: %s - %s", fn, err)
                if i % 50 == 0 or i == total:
                    elapsed = time.time() - started
                    rate = i / elapsed if elapsed > 0 else 0
                    eta = (total - i) / rate if rate > 0 else 0
                    pct = i * 100 // total
                    progress(f"\r[{pct:3d}%] {i}/{total} - ok:{successes} skip:{skipped} err:{errors} - {rate:.1f}/s, ETA {int(eta // 60)}m{int(eta % 60):02d}s", end="")
        progress()
        progress()
        logging.info("Complete: %d downloaded, %d skipped, %d errors in %.1fs",
                     successes, skipped, errors, time.time() - started)
        state["last_total"] = successes + skipped
        if errors == 0:
            state.pop("rerender_pending", None)  # otherwise the next run picks up the rest

    if CLEANUP_ORPHANS:
        actual = {p.name for p in IMAGES_DIR.iterdir() if p.is_file() and p.suffix.lower() == ".jpg"}
        orphans = actual - expected_files
        if orphans:
            logging.info("Removing %d orphan files...", len(orphans))
            for fn in orphans:
                try:
                    (IMAGES_DIR / fn).unlink()
                except Exception as exc:
                    logging.warning("Could not remove %s: %s", fn, exc)
        else:
            logging.info("No orphan files to clean up.")

    try:
        fix_art_series_orientation(cards, state, IMAGES_DIR)
    except Exception:
        logging.exception("Art Series orientation check failed")

    state["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_state(state)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
    except Exception as exc:
        logging.error("Fatal: %s", exc, exc_info=True)
        sys.exit(1)
