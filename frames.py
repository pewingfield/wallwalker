"""Card-style frames drawn around a card's art for the wallpaper.

What's adapted is the top half of a Magic card: the colored frame around
the art, the title bar (name + mana cost) above it, the type bar (type
line + set symbol) below, and the artist credit on the black border. All
of it is drawn procedurally in the style of each frame era - no
Wizards of the Coast frame artwork is used or shipped.

Styles:
  modern   - 2015 frame: light, rounded text bars
  m2003    - 2003 frame ("modern" until 2014): light, squarer text bars
  retro    - 1997 frame: mottled frame, text set directly on it
  classic  - 1993 frame: marbled frame, beveled art window
  card     - each card's own era (Scryfall's "frame" field)

Pure Pillow, no network beyond what mtg_wallpapers already fetches (mana
and set-symbol fonts).
"""
import functools
import math
import os
import random
import re

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

import mtg_wallpapers as mw

FRAME_STYLES = ("none", "card", "modern", "m2003", "retro", "classic", "future")

# Scryfall's card "frame" values -> our style for "card" (each card's own era).
ERA_STYLE = {"1993": "classic", "1997": "retro", "2003": "m2003", "2015": "modern", "future": "future"}

# Frame palettes from sampled cards, with gold (both eras) and most 2003
# colors calibrated against the average frame color of real Scryfall scans
# (the rendered texture's mean matched to it): (frame color, text-bar color) per
# frame kind. Retro/classic have no bars; their second color is the
# highlight used for the mottling.
PALETTES = {
    "modern": {
        "W": ((226, 222, 205), (244, 241, 230)), "U": ((22, 103, 178), (205, 222, 238)),
        "B": ((38, 36, 34), (205, 200, 196)), "R": ((205, 64, 38), (242, 216, 200)),
        "G": ((14, 110, 62), (204, 222, 206)), "gold": ((198, 168, 91), (243, 228, 180)),
        "artifact": ((168, 176, 184), (226, 231, 236)), "land": ((104, 80, 58), (232, 216, 194)),
        "vehicle": ((150, 92, 56), (232, 210, 188)),
    },
    "m2003": {
        "W": ((213, 205, 189), (245, 243, 236)), "U": ((64, 124, 184), (214, 226, 240)),
        "B": ((44, 42, 40), (212, 208, 204)), "R": ((203, 93, 73), (240, 222, 210)),
        "G": ((67, 116, 72), (212, 226, 212)), "gold": ((165, 142, 80), (246, 232, 190)),
        "artifact": ((134, 144, 149), (230, 233, 236)), "land": ((147, 122, 101), (236, 222, 200)),
        "vehicle": ((140, 92, 60), (234, 214, 194)),
    },
    "retro": {
        "W": ((190, 184, 160), (242, 238, 222)), "U": ((30, 128, 196), (90, 180, 230)),
        "B": ((40, 38, 36), (80, 78, 74)), "R": ((196, 58, 46), (236, 120, 90)),
        "G": ((30, 96, 58), (70, 140, 90)), "gold": ((176, 150, 60), (226, 204, 120)),
        "artifact": ((124, 128, 132), (170, 174, 178)), "land": ((122, 92, 62), (168, 134, 98)),
        "vehicle": ((128, 84, 54), (176, 126, 90)),
    },
    "classic": {
        "W": ((222, 218, 214), (246, 244, 240)), "U": ((36, 132, 196), (120, 190, 230)),
        "B": ((52, 52, 52), (98, 98, 98)), "R": ((186, 52, 74), (226, 120, 136)),
        "G": ((38, 98, 54), (84, 144, 92)), "gold": ((186, 166, 60), (234, 214, 120)),
        "artifact": ((130, 132, 136), (182, 184, 188)), "land": ((118, 88, 60), (166, 130, 94)),
        "vehicle": ((124, 82, 52), (172, 124, 88)),
    },
}

# Future Sight (2007): glossy, smoothly shaded frames with etched arcs.
PALETTES["future"] = {
    "W": ((214, 208, 186), (240, 236, 222)), "U": ((34, 112, 176), (190, 214, 236)),
    "B": ((46, 42, 46), (196, 190, 192)), "R": ((182, 62, 42), (238, 208, 194)),
    "G": ((36, 104, 58), (196, 218, 198)), "gold": ((176, 148, 74), (236, 222, 180)),
    "artifact": ((140, 150, 160), (222, 228, 234)), "land": ((132, 102, 72), (228, 212, 190)),
    "vehicle": ((146, 92, 58), (230, 208, 188)),
}

BORDER_COLORS = {"black": (12, 12, 12), "white": (238, 238, 234), "silver": (170, 172, 176),
                 "gold": (190, 160, 80), "borderless": None}

_SERIF_CANDIDATES = {
    "bold": [r"C:\Windows\Fonts\palab.ttf", r"C:\Windows\Fonts\georgiab.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"],
    "regular": [r"C:\Windows\Fonts\pala.ttf", r"C:\Windows\Fonts\BKANT.TTF", r"C:\Windows\Fonts\georgia.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"],
    "italic": [r"C:\Windows\Fonts\palai.ttf", r"C:\Windows\Fonts\georgiai.ttf",
               "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"],
}
_FONTS = {}


def serif(weight, size):
    key = (weight, size)
    if key not in _FONTS:
        font = None
        for path in _SERIF_CANDIDATES[weight]:
            if os.path.exists(path):
                try:
                    font = ImageFont.truetype(path, size)
                    break
                except OSError:
                    continue
        _FONTS[key] = font or mw._get_font(size)
    return _FONTS[key]


def frame_kind(info):
    """Which palette entry a card's frame uses."""
    type_line = info.get("type_line") or ""
    colors = [c for c in (info.get("colors") or []) if c in "WUBRG"]
    if not colors and "devoid" in (info.get("frame_effects") or []):
        # Devoid cards are colorless, but their faded frame shows the
        # colors of their mana cost.
        colors = sorted(set(re.findall(r"[WUBRG]", info.get("mana_cost") or "")), key="WUBRG".index)
    front_type = type_line.split("//")[0]
    if "Land" in front_type and not colors:
        return "land"
    if len(colors) == 1:
        return colors[0]
    if len(colors) > 1:
        return "gold"
    if "Vehicle" in front_type:
        return "vehicle"   # Kaladesh on: colorless vehicles have a copper-brown frame
    return "artifact"


# Frame treatments on top of the color, from Scryfall's frame_effects
# (first match wins): Nyx starfield, snow frost, devoid's faded frame,
# Planar Chaos' colorshifted frame, the miracle frame's glow.
VARIANT_EFFECTS = (("nyxtouched", "nyx"), ("enchantment", "nyx"), ("snow", "snow"), ("devoid", "devoid"),
                   ("colorshifted", "colorshifted"), ("miracle", "miracle"))


def frame_variant(info):
    effects = (info or {}).get("frame_effects") or []
    for effect, variant in VARIANT_EFFECTS:
        if effect in effects:
            return variant
    return ""


def is_legendary(info):
    """Cards printed with the legendary crown (2015 frame on)."""
    return "legendary" in ((info or {}).get("frame_effects") or [])


HYBRID = re.compile(r"\{[WUBRG]/[WUBRG]\}")


def frame_kinds(info, style, split_colors=False):
    """(left, right, accent) for the side borders / frame:
    - hybrid two-color cards: split, one color per side (as printed);
    - two-color cards with split_colors on: the same;
    - colored artifacts in the 2015 and Future Sight styles: the artifact
      frame with the card's color as the trim around the art (accent);
    - otherwise one kind on both sides, no accent."""
    kind = frame_kind(info)
    pair = split_kinds(info)
    if pair and (split_colors or HYBRID.search(info.get("mana_cost") or "")):
        return pair[0], pair[1], None
    type_line = (info.get("type_line") or "").split("//")[0]
    colors = [c for c in (info.get("colors") or []) if c in "WUBRG"]
    if style in ("modern", "future") and "Artifact" in type_line and colors:
        return "artifact", "artifact", kind
    if style in ("modern", "future") and kind == "land":
        return "land", "land", land_accent(info)
    return kind, kind, None


BASIC_TYPES = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G"}


def land_accent(info):
    """A land's colored trim (2015 frame on): the colors of mana it makes -
    one color, a pair (left, right) for two, gold for three or more, none
    for colorless lands. From produced_mana, or the basic land types in
    its type line for files saved before that was recorded."""
    produced = [c for c in (info.get("produced_mana") or []) if c in "WUBRG"]
    if not produced:
        subtypes = (info.get("type_line") or "").split("//")[0].split("—")[-1].split()
        produced = [BASIC_TYPES[t] for t in subtypes if t in BASIC_TYPES]
    colors = sorted(set(produced), key="WUBRG".index)
    if len(colors) == 1:
        return colors[0]
    if len(colors) == 2:
        pair = next(p for p in PAIR_ORDER if set(p) == set(colors))
        return (pair[0], pair[1])
    return "gold" if colors else None


def accent_sides(accent):
    """(left, right) accent kinds; a pair for two-color lands."""
    if not accent:
        return None, None
    return (accent[0], accent[1]) if isinstance(accent, tuple) else (accent, accent)


def frameless(info):
    """Printings without a frame around the art: borderless, extended-art
    and full-art cards. Under "card" (each card's own look) these get no
    drawn frame - the regular background instead, as printed."""
    info = info or {}
    return (info.get("border_color") == "borderless" or bool(info.get("full_art"))
            or "extendedart" in (info.get("frame_effects") or []))


def resolve_style(style, info):
    if style == "card":
        if frameless(info):
            return None
        return ERA_STYLE.get(info.get("frame") or "", "modern")
    return style if style in PALETTES else None


# --- textures -------------------------------------------------------------

def _noise(size, cells, seed):
    """Smooth value noise in [0, 255]: a few random cells scaled up."""
    rnd = random.Random(seed)
    w, h = max(2, size[0] * cells // max(size)), max(2, size[1] * cells // max(size))
    small = Image.new("L", (w, h))
    small.putdata([rnd.randrange(256) for _ in range(w * h)])
    # Bicubic alone leaves visible cell edges; a blur of about a third of
    # a cell makes it read as a soft mottle.
    return small.resize(size, Image.BICUBIC).filter(ImageFilter.GaussianBlur(max(size) / cells / 3))


@functools.lru_cache(maxsize=24)
def frame_texture(size, kind, style, seed=0, variant=""):
    """The frame's surface: mottled (retro), marbled (classic) or a soft
    sheen (modern eras), with a frame_variant treatment on top."""
    tex = _base_texture(size, kind, style, seed)
    return _apply_variant(tex, variant, PALETTES[style][kind][0], seed) if variant else tex


def _base_texture(size, kind, style, seed):
    base, light = PALETTES[style][kind]
    if style in ("modern", "m2003"):
        # Layered mottle (three scales) plus a fine paper grain: flat color
        # reads as a plain bar, especially for white frames.
        mask = ImageChops.blend(ImageChops.blend(_noise(size, 7, seed), _noise(size, 22, seed + 1), 0.45),
                                _noise(size, 80, seed + 2), 0.25)
        lo_v, hi_v = mask.getextrema()
        mask = mask.point(lambda v: (v - lo_v) * 255 // max(1, hi_v - lo_v))
        lo = tuple(max(0, int(c * 0.80)) for c in base)
        hi = tuple(min(255, int(c * 1.06 + 10)) for c in base)
        surface = Image.composite(Image.new("RGB", size, hi), Image.new("RGB", size, lo), mask)
        surface = _apply_motif(surface, kind, base, seed)
        grain = Image.effect_noise(size, 40).convert("RGB")
        return ImageChops.blend(surface, ImageChops.multiply(surface, grain.point(lambda v: 200 + v // 5)), 0.5)
    if style == "future":
        return _apply_motif(_future_texture(size, base, light, seed), kind, base, seed)
    coarse = _noise(size, 14, seed)
    fine = _noise(size, 60, seed + 1)
    if style == "classic":
        # Marble: bands warped by noise.
        w, h = size
        band = Image.new("L", size)
        warp = coarse.load()
        px = band.load()
        for y in range(0, h, 2):
            for x in range(0, w, 2):
                v = int(127 + 127 * math.sin((x * 0.6 + y) / max(8, max(w, h) / 40) + warp[x, y] / 18))
                px[x, y] = v
                if x + 1 < w:
                    px[x + 1, y] = v
            if y + 1 < h:
                band.paste(band.crop((0, y, w, y + 1)), (0, y + 1))
        mask = ImageChops.blend(band, fine, 0.35).filter(ImageFilter.GaussianBlur(1.2))
    else:
        mask = ImageChops.blend(coarse, fine, 0.4)
    lo, hi = int(mask.getextrema()[0]), int(mask.getextrema()[1])
    span = max(1, hi - lo)
    mask = mask.point(lambda v: max(0, min(255, (v - lo) * 255 // span)))
    return Image.composite(Image.new("RGB", size, light), Image.new("RGB", size, base), mask)


def _future_texture(size, base, light, seed):
    """Future Sight: a smooth top-to-bottom shade, a glossy diagonal sheen
    and fine etched arcs, instead of a printed-paper texture."""
    w, h = size
    shade = Image.linear_gradient("L").resize(size)            # 0 at the top, 255 at the bottom
    # Vivid and glossy: lighter toward the top, deep toward the bottom.
    hi = tuple(min(255, int(c * 0.5 + l * 0.5)) for c, l in zip(base, light))
    lo = tuple(int(c * 0.6) for c in base)
    img = Image.composite(Image.new("RGB", size, lo), Image.new("RGB", size, hi), shade)
    # Sheen: a soft diagonal band of light.
    band = Image.new("L", (w * 2 + h, 8))
    ImageDraw.Draw(band).rectangle((w, 0, w + max(8, w // 3), 8), fill=90)
    band = band.resize((w * 2 + h, h * 2)).rotate(35, expand=False).filter(ImageFilter.GaussianBlur(max(4, w // 20)))
    band = band.crop((band.width // 2 - w // 2, band.height // 2 - h // 2,
                      band.width // 2 - w // 2 + w, band.height // 2 - h // 2 + h))
    img = Image.composite(Image.new("RGB", size, (255, 255, 255)), img, band)
    # Etched arcs: thin concentric rings around a point off to one side.
    rnd = random.Random(seed)
    etch = Image.new("L", size, 0)
    d = ImageDraw.Draw(etch)
    cx, cy = -w * 0.6, h * rnd.uniform(0.3, 0.7)
    step = max(10, min(w, h) // 7)
    r = step
    while r < (w + h) * 2:
        # Uneven spacing and strength, so it reads as etching, not a record.
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=rnd.randint(18, 40), width=max(1, step // 40))
        r += step * rnd.uniform(0.6, 1.5)
    img = Image.composite(Image.new("RGB", size, tuple(int(c * 0.5) for c in base)), img, etch)
    grain = Image.effect_noise(size, 30).convert("RGB")
    return ImageChops.blend(img, ImageChops.multiply(img, grain.point(lambda v: 215 + v // 7)), 0.4)


# Fine detail per frame color, layered over the mottle for the modern eras
# (the real frames' surfaces: red crackle, blue ripples, green grain, ...).

def _ridges(n, sharpness=6):
    """Thin lines where noise crosses its midpoint - veins, cracks, crests."""
    return n.point(lambda v: max(0, 255 - abs(v - 128) * sharpness))


def _rough(size, cells, seed):
    """Noise with a finer octave mixed in, so ridges come out jagged
    (cracks, veins) instead of smooth noodles."""
    return ImageChops.blend(_noise(size, cells, seed), _noise(size, cells * 4, seed + 50), 0.3)


def _streaks(size, horizontal=True, sigma=60):
    w, h = size
    small = Image.effect_noise((max(2, w // 48), h) if horizontal else (w, max(2, h // 48)), sigma)
    return small.resize(size, Image.BICUBIC)


def _speckle(size, density=0.985):
    cut = int(255 * density)
    return Image.effect_noise(size, 64).point(lambda v: 255 if v > cut else 0).filter(ImageFilter.GaussianBlur(0.6))


def _shade(img, mask, color, strength):
    """Blend color into img where mask is bright."""
    m = mask.point(lambda v: int(v * strength))
    return Image.composite(Image.new("RGB", img.size, color), img, m)


def _apply_motif(img, kind, base, seed):
    size = img.size
    dark = tuple(int(c * 0.45) for c in base)
    light = tuple(min(255, int(c * 1.25 + 30)) for c in base)
    if kind == "R":   # cracked, lava-like
        cracks = ImageChops.lighter(_ridges(_rough(size, 14, seed + 3), 14), _ridges(_rough(size, 36, seed + 4), 16))
        img = _shade(img, cracks.filter(ImageFilter.GaussianBlur(3)), dark, 0.25)   # glow around the cracks
        img = _shade(img, cracks, dark, 0.6)
        img = _shade(img, _speckle(size), light, 0.5)
    elif kind == "U":  # water ripples
        crests = _ridges(_noise((size[0], max(2, size[1] // 3)), 10, seed + 3).resize(size, Image.BICUBIC), 5)
        img = _shade(img, crests.filter(ImageFilter.GaussianBlur(1.2)), light, 0.35)
        img = _shade(img, _ridges(_rough(size, 30, seed + 4), 12), dark, 0.2)
    elif kind == "G":  # woody grain
        img = _shade(img, _ridges(_streaks(size, horizontal=False, sigma=70), 4), dark, 0.35)
        img = _shade(img, _ridges(_rough(size, 24, seed + 3), 12), light, 0.2)
    elif kind == "B":  # smoke and faint cracks
        img = _shade(img, _noise(size, 10, seed + 3).point(lambda v: max(0, v - 120) * 2), (0, 0, 0), 0.45)
        img = _shade(img, _ridges(_rough(size, 28, seed + 4), 14), (120, 116, 112), 0.35)
    elif kind == "W":  # parchment fibers
        img = _shade(img, _ridges(_streaks(size, sigma=50), 5), dark, 0.18)
        img = _shade(img, _speckle(size, 0.99), dark, 0.3)
    elif kind == "gold":  # metallic sparkle
        img = _shade(img, _ridges(_rough(size, 20, seed + 3), 10), light, 0.4)
        img = _shade(img, _speckle(size, 0.975), (255, 248, 214), 0.7)
    elif kind in ("artifact", "vehicle"):  # brushed metal
        img = _shade(img, _streaks(size, sigma=80).point(lambda v: max(0, v - 128) * 2), light, 0.35)
        img = _shade(img, _streaks(size, sigma=80).point(lambda v: max(0, 128 - v) * 2), dark, 0.25)
    elif kind == "land":  # earth and stone: dark rock flecked with pale veins
        img = _shade(img, _noise(size, 12, seed + 6).point(lambda v: max(0, v - 120) * 2), dark, 0.45)
        veins = _ridges(_rough(size, 40, seed + 8), 16)
        img = _shade(img, veins, (200, 180, 150), 0.3)
        img = _shade(img, _speckle(size, 0.985), (220, 204, 176), 0.45)
        img = _shade(img, _ridges(_rough(size, 30, seed + 3), 14), dark, 0.3)
        img = _shade(img, _speckle(size, 0.96), dark, 0.45)
        img = _shade(img, _speckle(size, 0.98), light, 0.3)
    return img


def _vertical_fade(size, top, bottom):
    """An L mask going from top (0-255) at the top edge to bottom at the
    bottom edge."""
    ramp = Image.linear_gradient("L").resize((1, 256)).point(lambda v: int(top + (bottom - top) * v / 255))
    return ramp.resize(size, Image.BILINEAR)


def _apply_variant(img, variant, base, seed):
    size = img.size
    if variant == "nyx":
        # Theros' Nyx: a night sky of stars and nebula over the frame,
        # strongest at the top and fading toward the bottom.
        sky = Image.new("RGB", size, (14, 16, 44))
        nebula = _noise(size, 9, seed + 20)
        sky = _shade(sky, nebula.point(lambda v: max(0, v - 110) * 2), (96, 58, 130), 0.55)
        sky = _shade(sky, _noise(size, 16, seed + 21).point(lambda v: max(0, v - 140) * 3), (60, 120, 170), 0.4)
        sky = _shade(sky, _speckle(size, 0.992), (255, 255, 240), 1.0)
        sky = _shade(sky, _speckle(size, 0.9985).filter(ImageFilter.GaussianBlur(1.4)), (255, 255, 255), 1.0)
        fade = ImageChops.multiply(_vertical_fade(size, 235, 70), nebula.point(lambda v: 150 + v * 105 // 255))
        return Image.composite(sky, img, fade)
    if variant == "snow":
        # Kaldheim's snow frames: frosted, icy white over the color.
        frost = _noise(size, 18, seed + 22)
        img = _shade(img, frost.point(lambda v: 90 + v // 2), (226, 238, 248), 0.7)
        img = _shade(img, _ridges(_rough(size, 26, seed + 23), 10), (255, 255, 255), 0.6)
        img = _shade(img, _ridges(_rough(size, 60, seed + 24), 14), (180, 206, 228), 0.4)
        return _shade(img, _speckle(size, 0.985), (255, 255, 255), 0.8)
    if variant == "devoid":
        # Battle for Zendikar's devoid: the frame washed out to colorless,
        # the card's color only a tint fading in from the top.
        pale = ImageChops.blend(img.convert("L").convert("RGB"), Image.new("RGB", size, (214, 214, 210)), 0.7)
        pale = _shade(pale, _ridges(_rough(size, 20, seed + 25), 9), (160, 160, 156), 0.35)
        return Image.composite(img, pale, _vertical_fade(size, 170, 20))
    if variant == "colorshifted":
        # Planar Chaos: smooth, airbrushed color with flowing swirls.
        img = img.filter(ImageFilter.GaussianBlur(max(2, min(size) // 60)))
        light = tuple(min(255, int(c * 1.3 + 40)) for c in base)
        img = _shade(img, _ridges(_noise(size, 6, seed + 26), 3).filter(ImageFilter.GaussianBlur(2)), light, 0.45)
        return _shade(img, _ridges(_noise(size, 11, seed + 27), 4), tuple(int(c * 0.6) for c in base), 0.25)
    if variant == "miracle":
        # The miracle frame: a pale glow bursting from the top.
        glow = _vertical_fade(size, 200, 0)
        rays = _streaks(size, horizontal=False, sigma=90).point(lambda v: max(0, v - 120) * 2)
        img = _shade(img, glow, (250, 246, 232), 0.75)
        return _shade(img, ImageChops.multiply(rays, glow), (255, 255, 255), 0.6)
    return img


def draw_crown(canvas, box, base, light):
    """The legendary crown: an ornate band capping a bar (box: x0, y0, x1,
    y1, the band's area). Drawn in a pale tint of the frame color with a
    dark outline and a metallic edge, its lower edge an arch with a point
    in the middle, like the crown over a legendary card's title."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    if w < 8 or h < 8:
        return canvas
    fill = tuple((a + b) // 2 for a, b in zip(base, light))
    edge = tuple(int(c * 0.35) for c in base)
    metal = (236, 222, 170)
    # Lower outline: from each edge, a scalloped curve down to the point.
    n = 24
    half = []
    for i in range(n + 1):
        t = i / n
        half.append((t, 0.62 + 0.38 * t * t - 0.12 * math.sin(math.pi * t)))
    right = [(x1 - t * w / 2, y0 + h * v) for t, v in half]
    left = [(x0 + t * w / 2, y0 + h * v) for t, v in reversed(half)]
    pts = [(x0, y0), (x1, y0)] + right + left[1:]
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    shadow = [(x, y + max(2, h // 18)) for x, y in pts]
    d.polygon(shadow, fill=(0, 0, 0, 110))
    layer = layer.filter(ImageFilter.GaussianBlur(max(1, h // 24)))
    d = ImageDraw.Draw(layer)
    d.polygon(pts, fill=fill + (255,))
    lw = max(2, w // 40)
    d.line(pts[2:], fill=metal + (255,), width=lw + 2)
    d.line(pts[2:], fill=edge + (255,), width=max(1, lw // 2))
    # Filigree: a jewel at the point and two curling strokes.
    cx, cy, r = x0 + w / 2, y0 + h * 0.5, max(3, min(w, h) // 9)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=metal + (255,), outline=edge + (255,), width=max(1, lw // 2))
    for sgn in (-1, 1):
        arc = (cx + sgn * w * 0.08 - w * 0.17, y0 + h * 0.2, cx + sgn * w * 0.08 + w * 0.17, y0 + h * 0.72)
        d.arc(arc, 200 if sgn < 0 else -20, 340 if sgn < 0 else 160, fill=edge + (200,), width=max(1, lw // 2))
    out = canvas.convert("RGBA")
    out.alpha_composite(layer)
    return out.convert("RGB")


def card_layout_kind(info):
    """Card types with a frame of their own: planeswalker, saga, class,
    adventure (or "")."""
    info = info or {}
    type_line = info.get("type_line") or ""
    front = type_line.split("//")[0]
    if info.get("layout") == "adventure" or "Adventure" in type_line:
        return "adventure"
    if "Planeswalker" in front:
        return "planeswalker"
    if "Saga" in front:
        return "saga"
    if re.search(r"\bClass\b", front.split("—")[-1]):
        return "class"
    return ""


def _badge(d, center, r, fill, edge, sides=6):
    cx, cy = center
    pts = [(cx + r * math.cos(math.pi / 2 + i * 2 * math.pi / sides), cy + r * math.sin(math.pi / 2 + i * 2 * math.pi / sides))
           for i in range(sides)]
    d.polygon(pts, fill=fill, outline=edge, width=max(1, r // 7))


def draw_layout_marks(canvas, info, style, left_kind, right_kind, ax, border_w):
    """What sets a planeswalker, saga, class or adventure frame apart,
    carried onto the side bars (landscape screens, ax = bar width):
    - planeswalker: a dark metal rail down the outer edge of each bar,
      with a loyalty shield at the foot of the right one;
    - saga: chapter badges (I, II, III) down the left bar, as printed
      down the left of the card;
    - class: level banners across the right bar;
    - adventure: the storybook page in the lower left bar."""
    kind = card_layout_kind(info)
    if not kind or ax < 24:
        return canvas
    W, H = canvas.size
    o = border_w
    lbase, llight = PALETTES[style][left_kind]
    rbase, rlight = PALETTES[style][right_kind]
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    ink = (24, 22, 20, 255)
    if kind == "planeswalker":
        rail = max(8, ax // 5)
        for x0 in (o, W - o - rail):
            grad = Image.linear_gradient("L").rotate(90).resize((rail, H)).point(lambda v: 200 - abs(v - 128))
            metal = Image.merge("RGB", (grad, grad, grad.point(lambda v: v + 8)))
            canvas.paste(metal, (x0, 0))
            d.line((x0 + rail, 0, x0 + rail, H), fill=(170, 172, 176, 255) if x0 == o else (10, 10, 10, 255),
                   width=max(1, rail // 6))
            d.line((x0, 0, x0, H), fill=(10, 10, 10, 255) if x0 == o else (170, 172, 176, 255),
                   width=max(1, rail // 6))
        # Loyalty shield, low on the right bar.
        cx, sw = W - ax / 2, min(ax * 0.5, H / 10)
        top = H - sw * 1.6 - o
        shield = [(cx - sw / 2, top), (cx + sw / 2, top), (cx + sw / 2, top + sw * 0.7), (cx, top + sw * 1.05),
                  (cx - sw / 2, top + sw * 0.7)]
        d.polygon([(x + 3, y + 4) for x, y in shield], fill=(0, 0, 0, 120))
        d.polygon(shield, fill=(36, 36, 38, 255), outline=(196, 198, 202, 255), width=max(2, int(sw) // 16))
    elif kind == "saga":
        n = 3
        r = int(min(ax * 0.22, H / (n * 4)))
        cx = ax / 2
        for i, label in enumerate(("I", "II", "III")[:n]):
            cy = H * (0.28 + i * 0.22)
            # A ribbon behind each badge, across the bar.
            d.rectangle((o, cy - r * 0.45, ax, cy + r * 0.45), fill=llight + (230,), outline=ink, width=max(1, r // 10))
            _badge(d, (cx + 3, cy + 4), r, (0, 0, 0, 110), None)
            _badge(d, (cx, cy), r, (236, 230, 214, 255), ink)
            font = serif("bold", max(8, int(r * 0.9)))
            d.text((cx, cy), label, font=font, fill=ink, anchor="mm")
    elif kind == "class":
        bh = max(10, int(min(ax * 0.28, H / 12)))
        x0, x1 = W - ax + max(4, ax // 10), W - o - max(4, ax // 10)
        for i, label in enumerate(("Level 2", "Level 3")):
            y = H * (0.36 + i * 0.28)
            d.rectangle((x0 + 3, y + 4, x1 + 3, y + bh + 4), fill=(0, 0, 0, 110))
            d.rectangle((x0, y, x1, y + bh), fill=rlight + (255,), outline=ink, width=max(1, bh // 12))
            # The banner's notch on its lower edge, as on the card.
            mid = (x0 + x1) / 2
            d.polygon([(mid - bh * 0.6, y + bh), (mid + bh * 0.6, y + bh), (mid, y + bh * 1.5)],
                      fill=rlight + (255,), outline=ink)
            font = _fit_font("bold", int(bh * 0.62), label, (x1 - x0) * 0.8)
            d.text((mid, y + bh / 2), label, font=font, fill=ink, anchor="mm")
    elif kind == "adventure":
        pad = max(4, ax // 9)
        box = (o + pad, H * 0.55, ax - pad, H - o - pad)
        d.rectangle((box[0] + 3, box[1] + 4, box[2] + 3, box[3] + 4), fill=(0, 0, 0, 110))
        d.rectangle(box, fill=llight + (245,), outline=tuple(int(c * 0.5) for c in lbase) + (255,),
                    width=max(2, pad // 3))
        # Title strip in the frame color at the top of the page.
        strip = (box[0], box[1], box[2], box[1] + max(8, (box[3] - box[1]) // 9))
        d.rectangle(strip, fill=lbase + (255,), outline=ink, width=max(1, pad // 4))
        # Ruled lines like a page of text.
        step = int(max(6, (box[3] - strip[3]) // 9))
        for y in range(int(strip[3] + step), int(box[3] - step // 2), step):
            d.line((box[0] + pad, y, box[2] - pad, y), fill=tuple(int(c * 0.75) for c in llight) + (200,),
                   width=1)
    out = canvas.convert("RGBA")
    out.alpha_composite(layer)
    return out.convert("RGB")


# --- drawing helpers ----------------------------------------------------

def _rounded_mask(size, radius):
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    return mask


def _bevel(img, box, width, light=(255, 255, 255, 120), dark=(0, 0, 0, 140)):
    """Raised edge: light top/left, dark bottom/right."""
    d = ImageDraw.Draw(img, "RGBA")
    x0, y0, x1, y1 = box
    for i in range(width):
        d.line((x0 + i, y1 - i, x0 + i, y0 + i, x1 - i, y0 + i), fill=light)
        d.line((x0 + i, y1 - i, x1 - i, y1 - i, x1 - i, y0 + i), fill=dark)


def _text(img, xy, text, font, fill, shadow=None, anchor="lm"):
    """Text; with shadow, an outline plus a drop shadow (the retro frames
    put white text straight onto textured, sometimes light, frames)."""
    d = ImageDraw.Draw(img, "RGBA")
    if shadow:
        stroke = max(1, font.size // 14)
        off = max(1, font.size // 12)
        d.text((xy[0] + off, xy[1] + off), text, font=font, fill=shadow, anchor=anchor,
               stroke_width=stroke, stroke_fill=shadow)
        d.text(xy, text, font=font, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=(0, 0, 0, 230))
        return
    d.text(xy, text, font=font, fill=fill, anchor=anchor)


def _fit_font(weight, size, text, max_width):
    while size > 8:
        font = serif(weight, size)
        if font.getlength(text) <= max_width:
            return font
        size -= 1
    return serif(weight, size)


def _set_symbol(info, height):
    """RGBA image of the set symbol as printed (rarity gradient, outline)."""
    return mw.set_symbol_image(info.get("set"), info.get("rarity") or "common", height)


# --- the frame ------------------------------------------------------------

def frame_geometry(art_size, area_size):
    """Sizes for a framed art block fitting area_size. Everything scales
    with A, the art window's width."""
    aw, ah = art_size
    aspect = ah / aw
    # Proportions taken from the sampled cards, relative to art width.
    k = {"border": 0.034, "side": 0.040, "top": 0.030, "bar": 0.082, "gap": 0.014,
         "bottom": 0.040, "credit": 0.050}
    width_units = 1 + 2 * (k["border"] + k["side"])
    height_units = (2 * k["border"] + k["top"] + 2 * k["bar"] + 2 * k["gap"] + aspect + k["bottom"]
                    + k["credit"])
    a = min(area_size[0] / width_units, area_size[1] / height_units)
    g = {name: round(v * a) for name, v in k.items()}
    g["art"] = (round(a), round(a * aspect))
    g["size"] = (round(a * width_units), round(a * height_units))
    return g


def draw_frame(art, info, style, show, area_size, border_color="black", split_colors=False):
    """The framed card-top as an RGBA image no larger than area_size.
    show: which elements to draw ({"name", "artist", "set_symbol",
    "mana_cost"} -> bool)."""
    art = art.convert("RGB")
    g = frame_geometry(art.size, area_size)
    W, H = g["size"]
    first, second, accent = frame_kinds(info, style, split_colors)
    kind = accent_sides(accent)[0] or first
    seed = 7  # one texture per (size, color, style), cached - classic's marble is slow to compute
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))

    border = BORDER_COLORS.get(border_color or "black", BORDER_COLORS["black"]) or BORDER_COLORS["black"]
    radius = round(g["border"] * 1.6)
    out.paste(Image.new("RGBA", (W, H), border + (255,)), (0, 0), _rounded_mask((W, H), radius))

    b = g["border"]
    inner = (b, b, W - b, H - b - g["credit"])
    tex_size = (inner[2] - inner[0], inner[3] - inner[1])
    variant = frame_variant(info)
    tex = frame_texture(tex_size, first, style, seed, variant).copy()
    if second != first:   # split/hybrid: left color fading into the right one across the middle
        ramp = Image.linear_gradient("L").rotate(90).resize(tex_size)
        ramp = ramp.point(lambda v: 0 if v < 100 else 255 if v > 155 else (v - 100) * 255 // 55)
        tex = Image.composite(frame_texture(tex_size, second, style, seed, variant), tex, ramp)
    frame_radius = round(b * (0.9 if style in ("modern", "m2003", "future") else 0.5))
    out.paste(tex, inner[:2], _rounded_mask(tex.size, frame_radius))
    accent_color = _accent(style, accent) if accent else None
    if accent_color:   # colored artifact: a band of the card's color around the frame's edge
        ImageDraw.Draw(out).rounded_rectangle(inner, frame_radius, outline=accent_color + (255,),
                                              width=max(3, b // 3))
    if style == "classic":
        _bevel(out, (inner[0], inner[1], inner[2] - 1, inner[3] - 1), max(1, b // 6))

    side, top, bar, gap = g["side"], g["top"], g["bar"], g["gap"]
    aw, ah = g["art"]
    ax = b + side
    title_y = b + top
    art_y = title_y + bar + gap
    type_y = art_y + ah + gap
    bar_x0, bar_x1 = ax - round(side * 0.45), ax + aw + round(side * 0.45)

    # Art window (Future Sight: the porthole, its rails and the mana lane).
    window = art.resize((aw, ah), Image.LANCZOS)
    art_radius = 0
    if style == "future":
        pad = max(8, ah // 8)     # room for the pip sockets curving out past the art's edge
        crop = (max(0, ax - pad), max(0, art_y - pad), min(W, ax + aw + pad), min(H, art_y + ah + pad))
        region = out.crop(crop)
        alpha = region.getchannel("A")
        base = PALETTES[style][first][0]
        box = (ax - crop[0], art_y - crop[1], ax - crop[0] + aw, art_y - crop[1] + ah)
        rgb = future_window(region.convert("RGB"), window, box, base)
        rgb = future_arc_pips(rgb, box, info, base, show.get("mana_cost", True), edge=max(2, ah // 260))
        rgb.putalpha(alpha)
        out.paste(rgb, crop[:2])
    else:
        out.paste(window, (ax, art_y))
    d = ImageDraw.Draw(out, "RGBA")
    if style == "classic":
        _bevel(out, (ax - 4, art_y - 4, ax + aw + 3, art_y + ah + 3), 4, light=(255, 255, 255, 110),
               dark=(0, 0, 0, 150))
    elif style == "retro":
        d.rectangle((ax - 2, art_y - 2, ax + aw + 1, art_y + ah + 1), outline=(20, 18, 16, 230), width=2)
        _bevel(out, (ax - 5, art_y - 5, ax + aw + 4, art_y + ah + 4), 3, light=(0, 0, 0, 90),
               dark=(255, 255, 255, 70))
    elif style != "future":
        if accent_color:   # colored artifact: the card's color around the art
            band = max(4, b // 4)
            d.rectangle((ax - band - 1, art_y - band - 1, ax + aw + band, art_y + ah + band),
                        outline=accent_color + (255,), width=band)
        d.rounded_rectangle((ax - 2, art_y - 2, ax + aw + 1, art_y + ah + 1), art_radius, outline=(18, 18, 18, 255),
                            width=2)

    # Text bars (modern eras) or text straight on the frame (retro eras).
    barred = style in ("modern", "m2003", "future")
    if barred:
        bar_color = PALETTES[style][kind][1]
        r = bar // 2 if style in ("modern", "future") else max(3, bar // 6)
        for y in (title_y, type_y):
            box = (bar_x0, y, bar_x1, y + bar)
            shade = tuple(max(0, c - 40) for c in bar_color)
            d.rounded_rectangle((box[0] + 2, box[1] + 3, box[2] + 2, box[3] + 3), r, fill=(0, 0, 0, 90))
            d.rounded_rectangle(box, r, fill=bar_color + (255,), outline=(accent_color or shade) + (255,),
                                width=max(2, bar // (8 if accent_color else 14)))
            # Soft sheen: lighter toward the top of the bar.
            sheen = Image.linear_gradient("L").resize((box[2] - box[0], bar)).point(lambda v: (255 - v) // 5)
            light = Image.new("RGBA", sheen.size, (255, 255, 255, 0))
            light.putalpha(ImageChops.multiply(sheen, _rounded_mask(sheen.size, r)))
            out.alpha_composite(light, (box[0], y))
        ink, shadow = (16, 14, 12, 255), None
    else:
        ink, shadow = (255, 255, 255, 255), (0, 0, 0, 200)

    pad = round(bar * (0.42 if barred else 0.12))
    text_x0, text_x1 = bar_x0 + pad, bar_x1 - pad

    # Title: name left, mana cost right.
    cost_w = 0
    if show.get("mana_cost") and info.get("mana_cost") and style != "future":   # Future Sight: in its lane
        pips = mw.render_mana_cost_row(info["mana_cost"], round(bar * 0.62))
        if pips:
            cost_w = pips.width
            out.alpha_composite(pips, (text_x1 - pips.width, title_y + (bar - pips.height) // 2))
    if show.get("name") and info.get("name"):
        font = _fit_font("bold", round(bar * 0.54), info["name"], text_x1 - text_x0 - cost_w - pad)
        _text(out, (text_x0, title_y + bar / 2), info["name"], font, ink, shadow)

    # Type line left, set symbol right.
    sym_w = 0
    if show.get("set_symbol"):
        sym = _set_symbol(info, round(bar * 0.80))
        if sym:
            sym_w = sym.width
            out.alpha_composite(sym, (text_x1 - sym.width, type_y + (bar - sym.height) // 2))
    if info.get("type_line"):
        type_line = info["type_line"].replace(" // ", " / ")
        font = _fit_font("bold" if barred else "regular", round(bar * 0.46), type_line,
                         text_x1 - text_x0 - sym_w - pad)
        _text(out, (text_x0, type_y + bar / 2), type_line, font, ink, shadow)

    # Artist credit on the border, like the real card's bottom line.
    if show.get("artist") and info.get("artist"):
        credit = ("Illus. " if style in ("retro", "classic") else "") + info["artist"]
        fill = (20, 20, 20, 255) if sum(border) > 450 else (236, 236, 236, 255)
        font = serif("regular", max(9, round(g["credit"] * 0.58)))
        _text(out, (ax, H - b // 2 - g["credit"] / 2), credit, font, fill)
    return out


def draw_framed(canvas, art, info, style, show, area, split_colors=False):
    """Pastes the framed card-top, centered in area = (x0, y0, x1, y1),
    onto canvas (RGB), in place. Returns canvas."""
    style = resolve_style(style, info)
    if style is None:
        return canvas
    framed = draw_frame(art, info, style, show, (area[2] - area[0], area[3] - area[1]),
                        info.get("border_color") or "black", split_colors)
    x = area[0] + (area[2] - area[0] - framed.width) // 2
    y = area[1] + (area[3] - area[1] - framed.height) // 2
    shadow = Image.new("RGBA", (framed.width + 60, framed.height + 60), (0, 0, 0, 0))
    shadow.paste((0, 0, 0, 150), (30, 30, framed.width + 30, framed.height + 30), framed.getchannel("A"))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    canvas.paste(shadow, (x - 30 + 6, y - 30 + 10), shadow)
    canvas.paste(framed, (x, y), framed)
    return canvas


# How two-color pairs are conventionally written (RG, not GR): the first
# color goes on the left (or top) bar, the second on the right (or bottom).
PAIR_ORDER = ["WU", "UB", "BR", "RG", "GW", "WB", "UR", "BG", "RW", "GU"]


def split_kinds(info):
    """(first, second) colors for a two-color card, else None."""
    colors = sorted({c for c in (info.get("colors") or []) if c in "WUBRG"})
    if len(colors) != 2:
        return None
    pair = next(p for p in PAIR_ORDER if set(p) == set(colors))
    return pair[0], pair[1]


def _accent(style, kind):
    """A colored artifact's (or land's) color bands: the frame color, a
    little brighter. A pair of kinds: their mix."""
    if isinstance(kind, tuple):
        a, b = (_accent(style, k) for k in kind)
        return tuple((x + y) // 2 for x, y in zip(a, b))
    return tuple(min(255, int(c * 1.12 + 6)) for c in PALETTES[style][kind][0])


def art_window(canvas, art, box, style, rim_base, accent=None):
    """Pastes art (already sized to box) into canvas at box = (x0, y0, x1,
    y1) and draws the edge where the art meets the frame, as each era drew
    it. rim_base: the frame color the trim around the art is darkened
    from. accent: a colored artifact's color - drawn as a solid band around
    the art, as printed, instead of the darkened trim. Returns the new
    canvas."""
    if style == "future":
        return future_window(canvas, art, box, rim_base)
    W, H = canvas.size
    ax, ay, ax1, ay1 = box
    edge = max(2, min(W, H) // 360)
    radius = 0
    outer = (ax - 1, ay - 1, ax1, ay1)
    if style == "classic":
        _bevel(canvas, (outer[0] - edge * 3, outer[1] - edge * 3, outer[2] + edge * 3, outer[3] + edge * 3),
               edge * 3, light=(255, 255, 255, 110), dark=(0, 0, 0, 150))
    elif style == "retro":
        _bevel(canvas, (outer[0] - edge * 3, outer[1] - edge * 3, outer[2] + edge * 3, outer[3] + edge * 3),
               edge * 2, light=(0, 0, 0, 100), dark=(255, 255, 255, 70))
    elif style in ("modern", "m2003", "future"):
        # The darker rim those frames have around the art window - or, on a
        # colored artifact, a solid band of the card's color.
        rim = edge * 7
        trim = (accent + (255,)) if accent else tuple(int(c * 0.62) for c in rim_base) + (150,)
        d = ImageDraw.Draw(canvas, "RGBA")
        r_box = (outer[0] - rim, outer[1] - rim, outer[2] + rim, outer[3] + rim)
        d.rectangle(r_box, outline=trim, width=rim - edge)
        if accent:
            d.rectangle(r_box, outline=tuple(int(c * 0.45) for c in accent) + (255,), width=max(1, edge // 2))
        else:
            d.rectangle(r_box, outline=(255, 255, 255, 70), width=max(1, edge // 2))
    # A soft shadow cast by the frame onto its own surface.
    shade = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(shade).rounded_rectangle(
        (outer[0] - edge * 2, outer[1] - edge * 2, outer[2] + edge * 2, outer[3] + edge * 2), radius, fill=110)
    shade = shade.filter(ImageFilter.GaussianBlur(edge * 4))
    framed = Image.composite(Image.new("RGB", canvas.size, (0, 0, 0)), canvas, shade)
    mask = _rounded_mask(art.size, radius) if radius else None
    framed.paste(art, (ax, ay), mask)
    line = (18, 18, 18, 255) if style in ("modern", "m2003", "future") else (24, 20, 18, 235)
    ImageDraw.Draw(framed, "RGBA").rounded_rectangle(outer, radius, outline=line, width=edge)
    return framed


# --- Future Sight ---------------------------------------------------------
#
# The futureshifted frame: the art in a "porthole" whose left side is a big
# circular arc, everything outlined in bright metallic rails, and the mana
# cost running down its own lane on the left with a round badge on top.

def _porthole(size, box, grow=0):
    """Mask of the art window - box with its left side cut by a large arc -
    grown outward by grow pixels."""
    x0, y0, x1, y1 = box
    h = y1 - y0
    radius = h * 0.62
    cx, cy = x0 + radius, (y0 + y1) / 2
    shape = Image.new("L", size, 0)
    d = ImageDraw.Draw(shape)
    d.ellipse((cx - radius - grow, cy - radius - grow, cx + radius + grow, cy + radius + grow), fill=255)
    d.rectangle((cx, y0 - grow, x1 + grow, y1 + grow), fill=255)
    clip = Image.new("L", size, 0)
    ImageDraw.Draw(clip).rectangle((x0 - grow, y0 - grow, x1 + grow, y1 + grow), fill=255)
    return ImageChops.multiply(shape, clip)


def _metal(base):
    """The rails' bright metallic color: the frame color pushed toward silver."""
    return tuple(min(255, int(c * 0.35 + 205)) for c in base)


def _rails(canvas, mask_at, edge, base):
    """Metallic rails around a shape: mask_at(grow) -> L mask of the shape
    grown outward. Dark line, bright beveled band, dark line, fine light line."""
    dark = tuple(int(c * 0.3) for c in base)
    metal = _metal(base)
    masks = {g: mask_at(g) for g in range(0, edge * 6, edge)}   # each grown shape built once
    bands = [(0, dark, 230), (1, (255, 255, 255), 235), (2, metal, 255), (3, dark, 220), (4, metal, 150)]
    for step, color, alpha in bands:
        ring = ImageChops.subtract(masks[(step + 1) * edge], masks[step * edge])
        if alpha < 255:
            ring = ring.point(lambda v: v * alpha // 255)
        canvas.paste(color, (0, 0), ring)
    return canvas


def future_window(canvas, art, box, base):
    """The art in Future Sight's porthole window, with its rails."""
    W, H = canvas.size
    edge = max(2, min(W, H) // 300)
    size = canvas.size
    shade = _porthole(size, box, edge * 6).filter(ImageFilter.GaussianBlur(edge * 5))
    canvas = canvas.copy()
    canvas.paste((0, 0, 0), (0, 0), shade.point(lambda v: v * 150 // 255))
    window = _porthole(size, box)
    canvas.paste(art, box[:2], window.crop((box[0], box[1], box[0] + art.width, box[1] + art.height)))
    return _rails(canvas, lambda g: _porthole(size, box, g), edge, base)


def _vertical_pips(mana_cost, pip):
    import re as _re

    pips = [mw.render_mana_cost_row(tok, pip) for tok in _re.findall(r"\{[^}]+\}", mana_cost or "")]
    pips = [p for p in pips if p]
    if not pips:
        return None
    gap = pip // 4
    col = Image.new("RGBA", (max(p.width for p in pips), sum(p.height for p in pips) + gap * (len(pips) - 1)))
    y = 0
    for p in pips:
        col.alpha_composite(p, ((col.width - p.width) // 2, y))
        y += p.height + gap
    return col


TYPE_ICON_ORDER = ("creature", "battle", "instant", "sorcery", "enchantment", "artifact", "land")


def _type_icon(info, size, base):
    """The card type's icon for Future Sight's badge (from the Mana font),
    as an RGBA image, or None."""
    type_line = (info.get("type_line") or "").split("//")[0].lower()
    code = next((t for t in TYPE_ICON_ORDER if t in type_line), None)
    char = mw._load_mana_map().get(code) if code else None
    font = mw._get_mana_font(size) if char else None
    if not font:
        return None
    l, t, r, b = font.getbbox(char)
    icon = Image.new("RGBA", (r - l + 4, b - t + 4), (0, 0, 0, 0))
    ImageDraw.Draw(icon).text((2 - l, 2 - t), char, font=font, fill=tuple(int(c * 0.35) for c in base) + (255,))
    return icon


def _socket(canvas, center, diameter, base, edge, pip=None, badge=False):
    """A round, rail-edged socket (Future Sight's pip holders and badge),
    with an optional image (pip or type icon) in it. Drawn on a small crop."""
    cx, cy = center
    pad = edge * 6
    r = diameter / 2
    crop = (round(cx - r - pad), round(cy - r - pad), round(cx + r + pad), round(cy + r + pad))
    region = canvas.crop(crop)
    lx, ly = cx - crop[0], cy - crop[1]

    def disc(g):
        m = Image.new("L", region.size, 0)
        ImageDraw.Draw(m).ellipse((lx - r - g, ly - r - g, lx + r + g, ly + r + g), fill=255)
        return m

    region.paste(_metal(base) if badge else tuple(int(c * 0.5) for c in base), (0, 0),
                 disc(0).point(lambda v: v * (150 if badge else 170) // 255))
    _rails(region, disc, edge, base)
    if pip is not None:
        region.paste(pip, (round(lx - pip.width / 2), round(ly - pip.height / 2)), pip)
    canvas.paste(region, crop[:2])


def future_arc_pips(canvas, box, info, base, show_mana=True, edge=None):
    """Future Sight's mana cost: a badge, then each mana symbol in its own
    railed socket, stepping down around the outside of the porthole's arc
    (in the frame the arc leaves at the top-left of the art's box)."""
    import re as _re

    x0, y0, x1, y1 = box
    h = y1 - y0
    radius = h * 0.62                      # same arc as _porthole
    cx, cy = x0 + radius, (y0 + y1) / 2
    edge = edge or max(2, min(canvas.size) // 300)
    pip_size = max(12, round(h * 0.066))
    socket = pip_size + edge * 4
    ring = radius + socket / 2 + edge * 6  # just outside the arc's rails
    items = [_type_icon(info, round(socket * 0.62), base)]   # the type badge first
    if show_mana:
        for tok in _re.findall(r"\{[^}]+\}", info.get("mana_cost") or ""):
            pip = mw.render_mana_cost_row(tok, pip_size)
            if pip:
                items.append(pip)
    if len(items) == 1 and not show_mana:
        return canvas
    angle = math.asin(min(1.0, (cy - y0 - socket * 0.75) / ring))
    step = (socket + edge * 3) / ring
    for i, item in enumerate(items):
        px, py = cx - ring * math.cos(angle), cy - ring * math.sin(angle)
        if py + socket / 2 > y1:
            break
        _socket(canvas, (px, py), socket, base, edge, item, badge=(i == 0))
        angle -= step
    return canvas


def rim_color(style, left, right, accent):
    if accent:
        a, b = accent_sides(accent)
        return tuple((x + y) // 2 for x, y in zip(PALETTES[style][a][0], PALETTES[style][b][0]))
    return tuple((a + b) // 2 for a, b in zip(PALETTES[style][left][0], PALETTES[style][right][0]))


def draw_side_borders(art, info, style, size, split_colors=False, show_mana=True):
    """The art as large as the screen allows, with the empty bars beside it
    (or above and below it, on a portrait screen) filled with the card's
    frame in the given era's style - the colored border of the card, run
    out to the edges of the monitor. split_colors: a two-color card gets
    one color per bar instead of gold (hybrid cards always do, as printed).
    Returns an RGB image of size."""
    style = resolve_style(style, info)
    art = art.convert("RGB")
    W, H = size
    scale = min(W / art.width, H / art.height)
    aw, ah = max(1, round(art.width * scale)), max(1, round(art.height * scale))
    ax, ay = (W - aw) // 2, (H - ah) // 2
    canvas = Image.new("RGB", size)
    if style is None:
        canvas.paste(art.resize((aw, ah), Image.LANCZOS), (ax, ay))
        return canvas
    first, second, accent = frame_kinds(info, style, split_colors)
    variant = frame_variant(info)
    if style == "future":
        # The porthole leaves frame showing inside the art's box too.
        canvas, _ = background_for(info, style, size, split_colors)
    # Texture only the bars (a full-screen texture would be slow for the
    # marble and heavy to cache): one strip per side, the second mirrored
    # so the two don't look copy-pasted.
    elif ax > 0:
        canvas.paste(frame_texture((ax + 1, H), first, style, 7, variant), (0, 0))
        canvas.paste(frame_texture((ax + 1, H), second, style, 7, variant).transpose(Image.FLIP_LEFT_RIGHT),
                     (W - ax - 1, 0))
    if ay > 0 and style != "future":
        canvas.paste(frame_texture((W, ay + 1), first, style, 7, variant), (0, 0))
        canvas.paste(frame_texture((W, ay + 1), second, style, 7, variant).transpose(Image.FLIP_TOP_BOTTOM),
                     (0, H - ay - 1))
    if aw >= W and ah >= H:
        canvas.paste(art.resize((aw, ah), Image.LANCZOS), (ax, ay))
        return canvas
    rim = rim_color(style, first, second, accent)
    accent_color = _accent(style, accent) if accent else None
    canvas = art_window(canvas, art.resize((aw, ah), Image.LANCZOS), (ax, ay, ax + aw, ay + ah), style, rim,
                        accent_color)
    border_w = screen_border(canvas, info, sides=ax > 0, ends=ay > 0)
    if ax > 0 and style != "future":
        canvas = draw_layout_marks(canvas, info, style, first, second, ax, border_w)
    if is_legendary(info) and style != "future":
        # The crown caps each bar (the top bar, on a portrait screen).
        if ax > 0:
            ch = min(H // 4, round(ax * 0.55))
            canvas = draw_crown(canvas, (border_w, border_w, ax - 1, border_w + ch), *PALETTES[style][first])
            canvas = draw_crown(canvas, (W - ax + 1, border_w, W - border_w, border_w + ch),
                                *PALETTES[style][second])
        elif ay > 0:
            ch = round(ay * 0.8)
            cw = min(W // 2, ch * 3)
            canvas = draw_crown(canvas, ((W - cw) // 2, 0, (W + cw) // 2, ch), *PALETTES[style][first])
    if accent_color:
        # The colored band that runs around a colored artifact's frame edge,
        # at the outer edges of the bars (inside the card's border, if any).
        band = max(4, min(W, H) // 90)
        d = ImageDraw.Draw(canvas)
        dark = tuple(int(c * 0.45) for c in accent_color)
        o = border_w
        a_left, a_right = (_accent(style, k) for k in accent_sides(accent))
        if ax > 0:
            for x0, color in ((o, a_left), (W - o - band, a_right)):
                d.rectangle((x0, 0, x0 + band - 1, H), fill=color)
            d.line((o + band, 0, o + band, H), fill=dark, width=max(1, band // 6))
            d.line((W - o - band - 1, 0, W - o - band - 1, H), fill=dark, width=max(1, band // 6))
        if ay > 0:
            for y0, color in ((o, a_left), (H - o - band, a_right)):
                d.rectangle((0, y0, W, y0 + band - 1), fill=color)
    if style == "future":
        canvas = future_arc_pips(canvas, (ax, ay, ax + aw, ay + ah), info, PALETTES[style][first][0], show_mana)
    return canvas


def screen_border(canvas, info, sides=True, ends=False):
    """The card's printed border (white, silver, gold) as a band along the
    screen's outer edges - left and right (sides) and/or top and bottom
    (ends). Black borders and borderless cards draw nothing (a black band
    at the screen edge would just look like letterboxing). Returns the
    band's width (0 if none)."""
    color = BORDER_COLORS.get((info or {}).get("border_color") or "black")
    if not color or (info or {}).get("border_color", "black") == "black":
        return 0
    W, H = canvas.size
    band = max(6, min(W, H) // 55)
    d = ImageDraw.Draw(canvas)
    inner = tuple(int(c * 0.55) for c in color)
    if sides:
        d.rectangle((0, 0, band - 1, H), fill=color)
        d.rectangle((W - band, 0, W, H), fill=color)
        d.line((band, 0, band, H), fill=inner, width=max(1, band // 8))
        d.line((W - band - 1, 0, W - band - 1, H), fill=inner, width=max(1, band // 8))
    if ends:
        d.rectangle((0, 0, W, band - 1), fill=color)
        d.rectangle((0, H - band, W, H), fill=color)
    return band


def background_for(info, style, size, split_colors=False):
    """A whole-screen frame surface (the multi-card layout's background):
    the main card's frame, split down the middle for split/hybrid cards."""
    style = resolve_style(style, info)
    first, second, accent = frame_kinds(info, style, split_colors)
    W, H = size
    variant = frame_variant(info)
    if first == second:
        return frame_texture(size, first, style, 7, variant).copy(), rim_color(style, first, second, accent)
    left = frame_texture(size, first, style, 7, variant)
    right = frame_texture(size, second, style, 7, variant)
    ramp = Image.linear_gradient("L").rotate(90).resize(size)   # 0 on the left, 255 on the right
    ramp = ramp.point(lambda v: 0 if v < 110 else 255 if v > 145 else (v - 110) * 255 // 35)
    return Image.composite(right, left, ramp), rim_color(style, first, second, accent)
