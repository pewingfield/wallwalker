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

import gzip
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
USER_AGENT = "mtg-wallpapers/1.0 (+https://github.com/pewingfield/mtg-wallpapers)"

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

# Add card name and artist as a small caption in the lower-right corner.
# Requires Pillow.
ADD_TEXT_OVERLAY = True

# Vertical gap, in px, between the name line's ink-bottom and the artist
# row's ink-top. Measured ink-to-ink (see add_overlay), not box-to-box, so
# this is the actual visible gap regardless of font metrics.
NAME_ARTIST_GAP_PX = 6

# Append the set symbol to the end of the artist line, tinted by rarity
# (silver/gold/orange, like the real card). Drawn from the Keyrune icon
# font (github.com/andrewgioia/keyrune) - one glyph per set code, MIT/CC0
# licensed, no native libraries needed. Keyrune is always preferred; see
# USE_SCRYFALL_SVG_FALLBACK below for what happens when it has nothing.
ADD_SET_ICON = True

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

# Show the card's mana cost as real MTG pips (colored circle + symbol, the
# same as the actual card frame) in the top-right corner. Toggle off to
# disable entirely - existing cached wallpapers won't change until the
# next re-render (bump SCHEMA_VERSION to force one).
ADD_MANA_COST = True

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

# Render each art onto a full-screen canvas at TARGET_RESOLUTION with the
# empty space filled per FILL_STYLE. Removes the need for Windows
# "Stretch" (which distorts) or "Fit" (which letterboxes).
RENDER_TO_CANVAS = True
TARGET_RESOLUTION = (3840, 2160)   # width, height. 4K 16:9.

# Background fill mode:
#   "blur"   - stretched + heavily blurred copy of the art (atmospheric)
#   "color"  - solid average color of the art
#   "black"  - solid black letterbox
FILL_STYLE = "blur"

# Tuning knobs for FILL_STYLE = "blur"
BLUR_RADIUS = 60                   # higher = more blur
BACKGROUND_BRIGHTNESS = 0.55       # 1.0 = no darkening, 0.0 = pure black

# Push the bottom-right overlay this many pixels above the bottom edge so
# it sits above the Windows taskbar. 130 clears a 4K taskbar at 200% display
# scaling. Drop to ~50 if you auto-hide your taskbar or run a side dock.
TASKBAR_CLEARANCE_PX = 130

# Remove any files in IMAGES_DIR that aren't in the current expected set.
# Useful if you change SKIP_LAYOUTS or upgrade the script. Leave False if
# you ever drop manually-curated wallpapers into the folder.
CLEANUP_ORPHANS = False

# Write a manifest.js file in IMAGES_DIR listing all wallpapers. The
# Wallpaper Engine slideshow companion reads this to know what to rotate
# through. Harmless if you don't use the WE wallpaper.
WRITE_MANIFEST_JS = True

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


def _get_font(size):
    if not HAS_PIL:
        return None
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
    either ('simple', code) for a single-glyph pip or ('split', (left,
    right)) for a two-tone hybrid pip. Phyrexian ('W/P') collapses to a
    solid pip of just the color half - Phyrexian mana doesn't have a real
    second color, the /P means "or pay 2 life", so a fake second color
    would be misleading rather than just simplified."""
    token = token.lower()
    parts = token.split("/")
    if len(parts) == 1:
        return "simple", parts[0]
    if parts[-1] == "p":
        return "simple", parts[0]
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
            return
        gbbox = draw.textbbox((0, 0), char, font=glyph_font)
        gw, gh = gbbox[2] - gbbox[0], gbbox[3] - gbbox[1]
        draw.text((cx - gw / 2 - gbbox[0], cy - gh / 2 - gbbox[1]), char, font=glyph_font, fill=(25, 25, 25, 255))

    kind, value = _parse_mana_token(token)
    if kind == "simple":
        color = MANA_COLORS.get(value, DEFAULT_MANA_COLOR)
        draw.ellipse(bbox, fill=color + (255,), outline=(20, 20, 20, 255), width=border)
        draw_glyph(value, render_size / 2, render_size / 2, font)
    else:
        left, right = value
        left_color = MANA_COLORS.get(left, DEFAULT_MANA_COLOR)
        right_color = MANA_COLORS.get(right, DEFAULT_MANA_COLOR)
        draw.pieslice(bbox, 225, 45, fill=left_color + (255,))
        draw.pieslice(bbox, 45, 225, fill=right_color + (255,))
        draw.ellipse(bbox, outline=(20, 20, 20, 255), width=border)
        small_font = _get_mana_font(int(font_size * 0.55))
        draw_glyph(left, render_size * 0.28, render_size * 0.28, small_font)
        draw_glyph(right, render_size * 0.68, render_size * 0.68, small_font)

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

    group_gap = MANA_PIP_GAP_PX * 3
    total_w = sum(sum(p.width for p in grp) + MANA_PIP_GAP_PX * (len(grp) - 1) for grp in group_rows)
    total_w += group_gap * (len(group_rows) - 1)
    row = Image.new("RGBA", (total_w, pip_size), (0, 0, 0, 0))
    x = 0
    for gi, grp in enumerate(group_rows):
        for p in grp:
            row.paste(p, (x, 0), p)
            x += p.width + MANA_PIP_GAP_PX
        if gi < len(group_rows) - 1:
            x += group_gap - MANA_PIP_GAP_PX
    return row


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

    cache_path = KEYRUNE_DIR / "scryfall_set_info.json"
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

    png_dir = KEYRUNE_DIR / "scryfall_svg_icons"
    png_cache = png_dir / f"{code}_{rarity_key}_{size}.png"
    if png_cache.exists():
        try:
            icon = Image.open(png_cache).convert("RGBA")
            _SCRYFALL_ICON_RASTER_CACHE[mem_key] = icon
            return icon
        except Exception:
            pass  # corrupt cache entry, fall through and regenerate

    icon_uri = _load_scryfall_set_info()["icon"].get(code)
    if not icon_uri:
        _SCRYFALL_ICON_RASTER_CACHE[mem_key] = None
        return None

    svg_dir = KEYRUNE_DIR / "scryfall_svgs"
    svg_path = svg_dir / f"{code}.svg"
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

    # Tightly crop to the actual ink so the layout math in add_overlay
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
    if not ADD_SET_ICON or not HAS_PIL or not set_code:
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
    exactly the size the download threads will ask for (see the
    pre-warm step in main() for why that matters)."""
    base = min(width, height)
    name_size = max(14, min(60, base // 40))
    artist_size = max(12, int(name_size * 0.75))
    glyph_size = int(artist_size * SET_ICON_SCALE)
    return name_size, artist_size, glyph_size


def add_overlay(img, name, artist, set_code=None, rarity=None, mana_cost=None):
    """Draw card name (line 1) and artist + set symbol (line 2) in the
    lower-right corner, and (if ADD_MANA_COST) the mana cost as real MTG
    pips in the top-right corner."""
    if not HAS_PIL or not name:
        return img

    # Make sure we can draw RGBA shadows on top of an RGB JPEG.
    if img.mode != "RGB":
        img = img.convert("RGB")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Font sizes scale with the smaller image dimension so they read at any res.
    # Cap is generous so the text stays readable on 4K canvases.
    name_size, artist_size, _ = _overlay_font_sizes(img.width, img.height)

    font_name = _get_font(name_size)
    font_artist = _get_font(artist_size)

    margin_x = max(12, img.width // 70)
    margin_y = max(TASKBAR_CLEARANCE_PX, img.height // 70)

    if ADD_MANA_COST and mana_cost:
        pip_size = max(10, int(name_size * MANA_PIP_SCALE))
        pip_row = render_mana_cost_row(mana_cost, pip_size)
        if pip_row:
            top_margin = max(12, img.height // 70)
            row_x = img.width - pip_row.width - margin_x
            # A subtle shadow copy under the row so it reads against light
            # art too, same spirit as the text shadow elsewhere (just a
            # flat dark silhouette rather than per-pixel offset blur).
            shadow = Image.new("RGBA", pip_row.size, (0, 0, 0, 160))
            shadow.putalpha(pip_row.split()[-1].point(lambda a: min(a, 160)))
            for dx, dy in ((2, 2), (1, 1)):
                overlay.paste(shadow, (row_x + dx, top_margin + dy), shadow)
            overlay.paste(pip_row, (row_x, top_margin), pip_row)

    artist_text = f"- {artist}" if artist else ""

    # Measure full ink bbox (not just width/height) - needed to center the
    # glyph and text properly, since an icon font's glyphs don't sit at the
    # same vertical offset within their line as a text font's do.
    def text_bbox(text, font):
        return draw.textbbox((0, 0), text, font=font)  # (left, top, right, bottom)

    def text_size(text, font):
        l, t, r, b = text_bbox(text, font)
        return r - l, b - t

    name_w, name_h = text_size(name, font_name)
    artist_bbox = text_bbox(artist_text, font_artist) if artist_text else (0, 0, 0, 0)
    artist_w, artist_h = artist_bbox[2] - artist_bbox[0], artist_bbox[3] - artist_bbox[1]

    # Set symbol goes at the very end of the artist line, so it needs to be
    # folded into that line's width before we right-align it. Two possible
    # "kinds" here (see get_set_icon_content): a Keyrune font glyph, drawn
    # as text, or a rasterized Scryfall SVG (fallback for sets Keyrune
    # hasn't added yet), pasted as an image. icon_bbox unifies them for
    # the layout math below - a raster icon is already tightly cropped to
    # its own ink, so its bbox is just (0, 0, w, h).
    icon_content = get_set_icon_content(set_code, rarity, int(artist_size * SET_ICON_SCALE)) if artist_text else None
    if icon_content and icon_content["kind"] == "glyph":
        icon_bbox = text_bbox(icon_content["char"], icon_content["font"])
    elif icon_content and icon_content["kind"] == "raster":
        icon_bbox = (0, 0, icon_content["image"].width, icon_content["image"].height)
    else:
        icon_bbox = (0, 0, 0, 0)
    icon_w, icon_h = icon_bbox[2] - icon_bbox[0], icon_bbox[3] - icon_bbox[1]
    icon_gap = max(SET_ICON_GAP_MIN_PX, artist_size // 3) if icon_content else 0
    artist_line_w = artist_w + icon_gap + icon_w

    # Everything below is placed by its actual ink bounds, not by raw line
    # height - fonts pad differently above/below their visible glyphs, and
    # stacking by height alone (the old approach) let the artist row creep
    # up into the name line whenever a tall glyph (or just a different
    # font) inflated the assumed row height beyond what was accounted for
    # in name_y's naive "artist_y - name_h - gap" math.
    name_x = img.width - name_w - margin_x
    artist_x = img.width - artist_line_w - margin_x

    if artist_text:
        # Anchor the row so its tallest element's ink-bottom sits exactly
        # margin_y above the canvas edge, then center every element's ink
        # on that row's vertical middle.
        row_ink_h = max(artist_h, icon_h)
        row_ink_bottom = img.height - margin_y
        row_ink_top = row_ink_bottom - row_ink_h
        row_center = (row_ink_top + row_ink_bottom) / 2
        text_y = row_center - (artist_bbox[1] + artist_bbox[3]) / 2

        # Name sits NAME_ARTIST_GAP_PX above the row's ink top, using
        # name's own ink bounds - not an assumed box edge - as what that
        # gap is measured from.
        name_bbox = text_bbox(name, font_name)
        name_ink_bottom = row_ink_top - NAME_ARTIST_GAP_PX
        name_y = name_ink_bottom - name_bbox[3]

        _draw_text_with_shadow(draw, (name_x, round(name_y)), name, font_name)
        _draw_text_with_shadow(draw, (artist_x, round(text_y)), artist_text, font_artist)
        if icon_content:
            icon_color = RARITY_COLORS.get((rarity or "common").lower(), DEFAULT_RARITY_COLOR)
            icon_x = img.width - icon_w - margin_x
            icon_y = row_center - (icon_bbox[1] + icon_bbox[3]) / 2 + SET_ICON_Y_NUDGE_PX
            if icon_content["kind"] == "glyph":
                _draw_text_with_shadow(draw, (icon_x, round(icon_y)), icon_content["char"],
                                        icon_content["font"], fill=icon_color)
            else:
                # Raster icon: paste a soft dark shadow copy first (same
                # small-offset style as _draw_text_with_shadow uses for
                # text) so it reads consistently against any art behind it.
                icon_img = icon_content["image"]
                shadow_img = Image.new("RGBA", icon_img.size, (0, 0, 0, 220))
                shadow_img.putalpha(icon_img.split()[-1])
                ix, iy = round(icon_x), round(icon_y)
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (2, 2), (1, 1)):
                    overlay.paste(shadow_img, (ix + dx, iy + dy), shadow_img)
                overlay.paste(icon_img, (ix, iy), icon_img)
    else:
        # No artist line - just anchor the name's own ink-bottom to margin_y.
        name_bbox = text_bbox(name, font_name)
        name_y = (img.height - margin_y) - name_bbox[3]
        _draw_text_with_shadow(draw, (name_x, round(name_y)), name, font_name)

    composited = Image.alpha_composite(img.convert("RGBA"), overlay)
    return composited.convert("RGB")


def render_to_canvas(art, target_size, fill_style):
    """Place art centered on a TARGET_RESOLUTION canvas with a chosen fill."""
    canvas_w, canvas_h = target_size

    # ---- Background layer ----
    if fill_style == "blur":
        # Scale art to canvas size (will distort, but it gets blurred so it
        # doesn't matter), then blur heavily. Darken slightly so the sharp
        # foreground stands out.
        bg = art.resize(target_size, Image.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=BLUR_RADIUS))
        if BACKGROUND_BRIGHTNESS != 1.0:
            bg = ImageEnhance.Brightness(bg).enhance(BACKGROUND_BRIGHTNESS)
    elif fill_style == "color":
        small = art.resize((1, 1), Image.LANCZOS)
        avg = small.getpixel((0, 0))
        if isinstance(avg, int):
            avg = (avg, avg, avg)
        bg = Image.new("RGB", target_size, tuple(avg[:3]))
    else:  # "black"
        bg = Image.new("RGB", target_size, (0, 0, 0))

    if bg.mode != "RGB":
        bg = bg.convert("RGB")

    # ---- Foreground: scale art to fit the canvas, preserving aspect ----
    art_w, art_h = art.size
    scale = min(canvas_w / art_w, canvas_h / art_h)
    new_w = max(1, int(round(art_w * scale)))
    new_h = max(1, int(round(art_h * scale)))
    fg = art.resize((new_w, new_h), Image.LANCZOS)
    if fg.mode != "RGB":
        fg = fg.convert("RGB")

    paste_x = (canvas_w - new_w) // 2
    paste_y = (canvas_h - new_h) // 2
    bg.paste(fg, (paste_x, paste_y))
    return bg


def process_image_bytes(content, *, rotate_if_portrait, name, artist, set_code=None, rarity=None, manual_rotation_degrees=0, mana_cost=None, target_size=None):
    """Apply rotation, canvas render, and overlay; return JPEG bytes.
    target_size overrides TARGET_RESOLUTION (streaming mode renders at the
    monitor's own size rather than a fixed 4K canvas)."""
    if not HAS_PIL:
        return content
    try:
        img = Image.open(io.BytesIO(content))
        if manual_rotation_degrees:
            # A known, verified fix for a specific mis-oriented source
            # image - takes precedence over the aspect-ratio guess below,
            # since we already know the actual answer for this card.
            img = img.rotate(-manual_rotation_degrees, expand=True)
        elif rotate_if_portrait and img.height > img.width:
            img = img.rotate(-90, expand=True)
        if RENDER_TO_CANVAS:
            img = render_to_canvas(img, tuple(target_size or TARGET_RESOLUTION), FILL_STYLE)
        if ADD_TEXT_OVERLAY:
            img = add_overlay(img, name, artist, set_code=set_code, rarity=rarity, mana_cost=mana_cost)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=92)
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
                        print(f"\rBulk data: {pct:3d}% ({downloaded // 1024 // 1024}/{total // 1024 // 1024} MB)", end="", flush=True)
                        last_pct = pct
        tmp.replace(dest)
    print()
    logging.info("Bulk data saved to %s", dest)


# ----------------------------------------------------------------------
# Image download
# ----------------------------------------------------------------------

def download_image(target, session):
    filename = target["filename"]
    dest = IMAGES_DIR / filename
    if dest.exists() and dest.stat().st_size > 1000:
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

        content = process_image_bytes(
            r.content,
            rotate_if_portrait=target["rotate_if_portrait"],
            name=target["name"],
            artist=target["artist"],
            set_code=target.get("set"),
            rarity=target.get("rarity"),
            manual_rotation_degrees=target.get("manual_rotation", 0),
            mana_cost=target.get("mana_cost"),
        )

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


def write_manifest_js():
    """Write IMAGES_DIR/manifest.js listing every .jpg in the folder.

    The Wallpaper Engine companion (mtg_slideshow_we) reads this via a
    <script> tag to know what to rotate through. Plain JSON would be more
    natural but Chromium blocks fetch(file://...), whereas a script tag
    setting a global is allowed.
    """
    manifest_path = IMAGES_DIR / "manifest.js"
    images = sorted(
        p.name for p in IMAGES_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png"}
    )
    body = "window.MTG_WALLPAPER_MANIFEST = " + json.dumps(images) + ";\n"
    manifest_path.write_text(body, encoding="utf-8")
    logging.info("Wrote manifest.js with %d images", len(images))


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    META_DIR.mkdir(parents=True, exist_ok=True)
    setup_logging()

    logging.info("=" * 64)
    logging.info("MTG Wallpaper Downloader starting")
    logging.info("Output: %s", IMAGES_DIR)
    logging.info("Bulk type: %s", BULK_TYPE)
    if RENDER_TO_CANVAS:
        logging.info("Canvas: %dx%d, fill=%s", TARGET_RESOLUTION[0], TARGET_RESOLUTION[1], FILL_STYLE)

    # Pre-warm the set-icon assets here, single-threaded, before the
    # ThreadPoolExecutor below starts hammering them concurrently. Every
    # card renders at the same TARGET_RESOLUTION, so every thread asks
    # _get_keyrune_font() for the exact same point size - without this,
    # the first several concurrent cards would race to download/parse
    # keyrune.ttf/css and build the parent-set map at once, and a losing
    # thread's transient failure used to get cached as a permanent miss
    # for the rest of the run (fixed too, but this avoids relying on that).
    if ADD_SET_ICON and HAS_PIL:
        _, _, glyph_size = _overlay_font_sizes(*TARGET_RESOLUTION)
        _load_keyrune_map()
        _get_keyrune_font(glyph_size)
        _load_scryfall_set_info()

    if ADD_MANA_COST and HAS_PIL:
        name_size, _, _ = _overlay_font_sizes(*TARGET_RESOLUTION)
        pip_size = max(10, int(name_size * MANA_PIP_SCALE))
        render_mana_pip("w", pip_size)    # warms the simple-glyph font size
        render_mana_pip("wu", pip_size)   # warms the smaller split-glyph font size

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

    # Schema version as "MAJOR.MINOR". Bump MAJOR for changes that alter
    # rendered pixels broadly (canvas layout, overlay redesign); bump
    # MINOR for smaller/targeted fixes (a bugfix affecting some cards, a
    # new fallback rule, an alignment tweak). Either component triggers
    # the same wipe-and-redownload below - the major/minor distinction is
    # about signaling how big a change was, not about doing a lighter
    # migration for minor ones, since there's no cheap way to know which
    # specific cached files a given fix actually touched. Feel free to
    # bump this yourself whenever a change affects rendered output - no
    # need to ask first; going from e.g. "5.1" to "5.2" for a small fix or
    # "5.x" to "6.0" for a bigger one are both fine judgment calls.
    SCHEMA_VERSION = "6.1"

    def _parse_schema(v):
        """'MAJOR.MINOR' (or a bare int, for state.json files written
        before this format existed) -> comparable (major, minor) tuple."""
        if isinstance(v, (int, float)):
            return (int(v), 0)
        try:
            parts = str(v).split(".")
            return (int(parts[0]), int(parts[1]) if len(parts) > 1 else 0)
        except (ValueError, IndexError):
            return (0, 0)

    stored_schema = state.get("schema_version", "0.0")
    if _parse_schema(stored_schema) < _parse_schema(SCHEMA_VERSION):
        logging.info("Schema v%s -> v%s migration", stored_schema, SCHEMA_VERSION)

        # Wipe every currently-expected file so it gets re-downloaded and
        # re-rendered with whatever changed in this version.
        expected = set()
        for card in cards:
            for tgt in image_targets(card):
                expected.add(tgt["filename"])
        wiped = 0
        for fp in IMAGES_DIR.glob("*.jpg"):
            if fp.name in expected:
                try:
                    fp.unlink()
                    wiped += 1
                except Exception as exc:
                    logging.warning("Could not remove %s: %s", fp.name, exc)
        if wiped:
            logging.info("Migration: wiped %d managed files for re-render (schema v%s)", wiped, SCHEMA_VERSION)

        state["schema_version"] = SCHEMA_VERSION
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
    if MANUAL_ROTATION_OVERRIDES:
        fixed = 0
        for id_prefix in MANUAL_ROTATION_OVERRIDES:
            for fp in IMAGES_DIR.glob(f"*{id_prefix}.jpg"):
                try:
                    fp.unlink()
                    fixed += 1
                except Exception as exc:
                    logging.warning("Could not remove %s for rotation fix: %s", fp.name, exc)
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
    printed_name_removed = 0
    for card in cards:
        has_printed_name = bool(card.get("printed_name")) or any(
            f.get("printed_name") for f in card.get("card_faces", [])
        )
        if not has_printed_name:
            continue
        for tgt in image_targets(card):
            fp = IMAGES_DIR / tgt["filename"]
            if fp.exists():
                try:
                    fp.unlink()
                    printed_name_removed += 1
                except Exception as exc:
                    logging.warning("Could not remove %s for printed_name fix: %s", fp.name, exc)
    if printed_name_removed:
        logging.info("Removed %d file(s) with a printed_name to pick up the display-name fix", printed_name_removed)

    todo = []
    expected_files = set()
    for card in cards:
        for tgt in image_targets(card):
            expected_files.add(tgt["filename"])
            dest = IMAGES_DIR / tgt["filename"]
            if not dest.exists() or dest.stat().st_size < 1000:
                todo.append(tgt)

    logging.info("Pending downloads: %d", len(todo))
    if not todo:
        logging.info("All caught up. Nothing to do.")
    else:
        session = requests.Session()
        successes = skipped = errors = 0
        started = time.time()
        with ThreadPoolExecutor(max_workers=THREADS) as pool:
            futures = {pool.submit(download_image, tgt, session): tgt["filename"] for tgt in todo}
            total = len(futures)
            for i, future in enumerate(as_completed(futures), 1):
                fn, status, err = future.result()
                if status == "downloaded":
                    successes += 1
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
                    print(f"\r[{pct:3d}%] {i}/{total} - ok:{successes} skip:{skipped} err:{errors} - {rate:.1f}/s, ETA {int(eta // 60)}m{int(eta % 60):02d}s", end="", flush=True)
        print()
        print()
        logging.info("Complete: %d downloaded, %d skipped, %d errors in %.1fs",
                     successes, skipped, errors, time.time() - started)
        state["last_total"] = successes + skipped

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

    state["last_run"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_state(state)

    if WRITE_MANIFEST_JS:
        try:
            write_manifest_js()
        except Exception as exc:
            logging.warning("Could not write manifest.js: %s", exc)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
    except Exception as exc:
        logging.error("Fatal: %s", exc, exc_info=True)
        sys.exit(1)
