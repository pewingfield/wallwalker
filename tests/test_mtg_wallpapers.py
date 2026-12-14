"""Renderer download safety - fake HTTP session, no network."""
import io
import types

import pytest
from PIL import Image

import mtg_wallpapers


class _Session:
    def __init__(self, status=200, content=b"", content_type="image/jpeg"):
        self.resp = types.SimpleNamespace(status_code=status, content=content,
                                          headers={"Content-Type": content_type})

        def raise_for_status():
            if status >= 400:
                raise RuntimeError(f"HTTP {status}")
        self.resp.raise_for_status = raise_for_status

    def get(self, url, headers=None, timeout=None):
        return self.resp


def _target():
    return {"filename": "Mox Ruby [30A-558] 25447654.jpg", "url": "https://cards.scryfall.io/x.jpg",
            "rotate_if_portrait": False, "manual_rotation": 0, "name": "Mox Ruby", "artist": "Dan Frazier",
            "set": "30a", "rarity": "rare", "mana_cost": "{0}"}


@pytest.fixture
def images_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(mtg_wallpapers, "IMAGES_DIR", tmp_path)
    monkeypatch.setattr(mtg_wallpapers, "REQUEST_DELAY_MS", 0)
    return tmp_path


BLOCK_PAGE = b"<html><title>Attention Required! | Cloudflare</title>" + b" " * 4000 + b"</html>"


def test_block_page_with_200_is_not_saved(images_dir):
    name, status, err = mtg_wallpapers.download_image(_target(), _Session(200, BLOCK_PAGE, "text/html; charset=UTF-8"))
    assert status == "error" and "not an image" in err
    assert list(images_dir.iterdir()) == []


def test_undecodable_image_is_not_saved_as_is(images_dir):
    name, status, err = mtg_wallpapers.download_image(_target(), _Session(200, b"\xff\xd8garbage" * 200, "image/jpeg"))
    assert status == "error" and "image processing failed" in err
    assert list(images_dir.iterdir()) == []


def test_403_is_an_error(images_dir):
    assert mtg_wallpapers.download_image(_target(), _Session(403, BLOCK_PAGE, "text/html"))[1] == "error"


def test_real_image_is_saved(images_dir):
    buf = io.BytesIO()
    Image.new("RGB", (626, 457), (200, 30, 30)).save(buf, "JPEG")
    name, status, err = mtg_wallpapers.download_image(_target(), _Session(200, buf.getvalue() * 1, "image/jpeg"))
    assert status == "downloaded", err
    saved = images_dir / _target()["filename"]
    with Image.open(saved) as img:
        assert img.format == "JPEG"


def test_scryfall_icon_cache_follows_icon_url(tmp_path, monkeypatch):
    """Scryfall swaps placeholder set icons for the real one after reveal,
    with a new versioned URL - the cached icon must follow it."""
    pytest.importorskip("svg.path")
    square = '<svg viewBox="0 0 10 10"><path d="m0 0h10v10h-10z"/></svg>'
    bars = '<svg viewBox="0 0 10 10"><path d="m0 0h2v10h-2zm8 0h2v10h-2z"/></svg>'
    served = {"https://svgs.scryfall.io/sets/slz.svg?1": square, "https://svgs.scryfall.io/sets/slz.svg?2": bars}
    info = {"parent": {}, "icon": {"slz": "https://svgs.scryfall.io/sets/slz.svg?1"}}
    monkeypatch.setattr(mtg_wallpapers, "KEYRUNE_DIR", tmp_path)
    monkeypatch.setattr(mtg_wallpapers, "_load_scryfall_set_info", lambda: info)
    monkeypatch.setattr(mtg_wallpapers.requests, "get", lambda url, **kw: types.SimpleNamespace(
        content=served[url].encode(), raise_for_status=lambda: None))
    monkeypatch.setattr(mtg_wallpapers, "_SCRYFALL_ICON_RASTER_CACHE", {})
    first = mtg_wallpapers.get_scryfall_raster_icon("slz", "rare", 40)
    info["icon"]["slz"] = "https://svgs.scryfall.io/sets/slz.svg?2"
    monkeypatch.setattr(mtg_wallpapers, "_SCRYFALL_ICON_RASTER_CACHE", {})  # a later run
    second = mtg_wallpapers.get_scryfall_raster_icon("slz", "rare", 40)
    assert first.tobytes() != second.tobytes()
    assert len(list((tmp_path / "scryfall_svgs").iterdir())) == 2


def _art_bytes(size=(626, 457), color=(200, 30, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def test_saved_art_carries_card_info_and_no_canvas(images_dir):
    name, status, err = mtg_wallpapers.download_image(_target(), _Session(200, _art_bytes(), "image/jpeg"))
    assert status == "downloaded", err
    path = images_dir / _target()["filename"]
    info = mtg_wallpapers.read_card_info(path)
    assert info["name"] == "Mox Ruby" and info["mana_cost"] == "{0}" and info["schema"] == mtg_wallpapers.INFO_SCHEMA
    with Image.open(path) as img:
        assert img.size == (626, 457)          # just the art - the host composes the screen
    assert mtg_wallpapers.is_current_render(path)


def test_older_renders_are_replaced_in_place(images_dir):
    old = images_dir / _target()["filename"]
    old.write_bytes(_art_bytes((3840, 2160)))   # an old burned-in render: no card info
    assert not mtg_wallpapers.is_current_render(old)
    # Without "replace" an existing file is left alone; with it, re-rendered.
    assert mtg_wallpapers.download_image(_target(), _Session(200, _art_bytes()))[1] == "skipped"
    assert mtg_wallpapers.download_image({**_target(), "replace": True}, _Session(200, _art_bytes()))[1] == "downloaded"
    assert mtg_wallpapers.is_current_render(old)


def test_frame_info_colors():
    card = {"colors": [], "color_identity": ["R"], "type_line": "Artifact", "frame": "1993", "border_color": "black"}
    assert mtg_wallpapers._frame_info(card)["colors"] == []        # colorless stays colorless
    assert mtg_wallpapers._frame_info({"color_identity": ["U"]})["colors"] == ["U"]
    face = {"colors": ["G"], "type_line": "Creature - Wolf"}
    info = mtg_wallpapers._frame_info({"colors": ["G", "U"], "frame": "2015"}, face)
    assert info["colors"] == ["G"] and info["type_line"] == "Creature - Wolf" and info["frame"] == "2015"


def test_overlay_style_sanitizes_hand_edited_values():
    s = mtg_wallpapers.overlay_style({"caption_corner": "middle", "scale": "big", "margin": 99, "background": "x"})
    assert s["caption_corner"] == "bottom-right" and s["scale"] == 1.0 and s["margin"] == 10.0
    assert s["background"] == "blur"


def _ink_box(img, background):
    diff = Image.eval(Image.new("RGB", img.size, background), lambda v: v)
    from PIL import ImageChops
    return ImageChops.difference(img, diff).convert("L").point(lambda v: 255 if v > 40 else 0).getbbox()


@pytest.mark.parametrize("corner", mtg_wallpapers.OVERLAY_CORNERS)
def test_caption_goes_in_its_corner_and_clears_the_taskbar(corner, monkeypatch):
    monkeypatch.setattr(mtg_wallpapers, "get_set_icon_content", lambda *a: None)  # no font downloads
    base = Image.new("RGB", (1920, 1080), (60, 60, 60))
    info = {"name": "Mox Ruby", "artist": "Dan Frazier"}
    out = mtg_wallpapers.draw_overlay(base, info, {"caption_corner": corner, "mana_cost": False},
                                      insets=(0, 0, 0, 100))
    left, top, right, bottom = _ink_box(out, (60, 60, 60))
    assert (right > 1500) == corner.endswith("right") and (left < 400) == corner.endswith("left")
    if corner.startswith("bottom"):
        assert 1080 - 100 - 40 < bottom <= 1080 - 100      # above the 100px taskbar, near it
    else:
        assert top < 60
    assert base.getpixel((0, 0)) == (60, 60, 60)         # the input isn't modified


def test_nothing_drawn_when_everything_is_off():
    base = Image.new("RGB", (800, 600), (10, 10, 10))
    off = {"name": False, "artist": False, "set_symbol": False, "mana_cost": False}
    out = mtg_wallpapers.draw_overlay(base, {"name": "X", "artist": "Y", "mana_cost": "{R}"}, off)
    assert out.tobytes() == base.tobytes()


@pytest.mark.parametrize("background", mtg_wallpapers.BACKGROUNDS)
def test_render_to_canvas_backgrounds(background):
    art = Image.new("RGB", (400, 300), (200, 30, 30))
    out = mtg_wallpapers.render_to_canvas(art, (1920, 1080), background)
    assert out.size == (1920, 1080)
    edge = out.getpixel((5, 540))
    assert {"black": edge == (0, 0, 0), "color": edge == (200, 30, 30) or max(abs(a - b) for a, b in zip(edge, (200, 30, 30))) < 4,
            "blur": 0 < edge[0] < 200}[background]
    assert out.getpixel((960, 540))[0] > 190                # the art itself, centered


def test_frame_kind():
    import frames
    assert frames.frame_kind({"colors": ["U"], "type_line": "Creature"}) == "U"
    assert frames.frame_kind({"colors": ["R", "W"]}) == "gold"
    assert frames.frame_kind({"colors": [], "type_line": "Legendary Artifact"}) == "artifact"
    assert frames.frame_kind({"colors": [], "type_line": "Land"}) == "land"
    assert frames.resolve_style("card", {"frame": "1997"}) == "retro"
    assert frames.resolve_style("card", {"frame": "2015"}) == "modern"
    assert frames.resolve_style("none", {}) is None


@pytest.mark.parametrize("style", ["modern", "m2003", "retro", "classic"])
def test_framed_wallpaper_fits_the_screen_and_clears_the_taskbar(style, monkeypatch):
    monkeypatch.setattr(mtg_wallpapers, "get_set_icon_content", lambda *a: None)
    art = Image.new("RGB", (626, 457), (200, 30, 30))
    info = {"name": "Mox Ruby", "artist": "Dan Frazier", "type_line": "Artifact", "colors": [], "frame": "1993"}
    out = mtg_wallpapers.compose_wallpaper(art, (1920, 1080), info, {"frame": style, "frame_layout": "card",
                                                                     "background": "black", "mana_cost": False}, insets=(0, 0, 0, 100))
    assert out.size == (1920, 1080)
    rows = [y for y in range(1080) if out.crop((0, y, 1920, y + 1)).getextrema() != ((0, 0), (0, 0), (0, 0))]
    assert rows and rows[-1] < 1080 - 100                     # nothing drawn over the taskbar
    assert out.getpixel((960, 500))[0] > 150                  # the art is in the middle


@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1920)])   # bars at the sides, or above and below
def test_side_borders_fill_the_bars_with_the_frame(size, monkeypatch):
    monkeypatch.setattr(mtg_wallpapers, "get_set_icon_content", lambda *a: None)
    art = Image.new("RGB", (626, 457), (250, 250, 250))
    info = {"name": "", "colors": ["U"], "type_line": "Creature"}
    out = mtg_wallpapers.compose_wallpaper(art, size, info, {"frame": "modern", "frame_layout": "sides"})
    assert out.size == size
    corner = out.getpixel((3, 3))
    assert corner[2] > corner[0] + 60                     # blue frame where the black bar would be
    assert min(out.getpixel((size[0] // 2, size[1] // 2))) > 240   # the art, untouched, in the middle


@pytest.mark.parametrize("style", ["modern", "m2003", "retro", "classic"])
def test_artifacts_are_grey_and_lands_brown(style):
    import frames
    ar, ag, ab = frames.PALETTES[style]["artifact"][0]
    lr, lg, lb = frames.PALETTES[style]["land"][0]
    assert max(ar, ag, ab) - min(ar, ag, ab) < 30          # grey: channels close together
    assert lr > lg > lb and lr - lb > 35                    # brown: warm, red > green > blue


@pytest.mark.parametrize("style", ["modern", "m2003", "retro", "classic"])
def test_white_frames_have_visible_texture(style):
    import frames
    from PIL import ImageStat
    frames.frame_texture.cache_clear()
    tex = frames.frame_texture((300, 600), "W", style, 7)
    assert max(ImageStat.Stat(tex.convert("L")).stddev) > 6     # not a flat white bar


def test_split_kinds_use_pair_order():
    import frames
    assert frames.split_kinds({"colors": ["G", "R"]}) == ("R", "G")
    assert frames.split_kinds({"colors": ["W", "G"]}) == ("G", "W")
    assert frames.split_kinds({"colors": ["U"]}) is None
    assert frames.split_kinds({"colors": ["W", "U", "B"]}) is None


def test_split_side_borders_one_color_per_bar(monkeypatch):
    art = Image.new("RGB", (626, 457), (128, 128, 128))
    info = {"name": "", "colors": ["G", "R"], "type_line": "Creature"}
    style = {"frame": "modern", "frame_layout": "sides"}
    split = mtg_wallpapers.compose_wallpaper(art, (1920, 1080), info, {**style, "split_colors": True})
    left, right = split.crop((0, 0, 40, 1080)).resize((1, 1)).getpixel((0, 0)), \
        split.crop((1880, 0, 1920, 1080)).resize((1, 1)).getpixel((0, 0))
    assert left[0] > left[1] and right[1] > right[0]          # red on the left, green on the right
    gold = mtg_wallpapers.compose_wallpaper(art, (1920, 1080), info, style)
    g = gold.crop((0, 0, 40, 1080)).resize((1, 1)).getpixel((0, 0))
    assert g[0] > g[2] + 60 and g[1] > g[2] + 40               # gold without the option


@pytest.mark.parametrize("kind", ["W", "U", "B", "R", "G", "gold", "artifact", "land"])
def test_modern_frames_have_fine_detail(kind):
    import frames
    from PIL import ImageFilter, ImageStat
    frames.frame_texture.cache_clear()
    tex = frames.frame_texture((300, 800), kind, "modern", 7).convert("L")
    edges = tex.filter(ImageFilter.FIND_EDGES)
    assert ImageStat.Stat(edges).mean[0] > 2.5                 # more than a soft blur


def test_hybrid_cards_split_and_colored_artifacts_get_a_trim():
    import frames
    assert frames.frame_kinds({"colors": ["G", "R"], "mana_cost": "{R/G}{R/G}"}, "modern") == ("R", "G", None)
    assert frames.frame_kinds({"colors": ["G", "R"], "mana_cost": "{R}{G}"}, "modern") == ("gold", "gold", None)
    assert frames.frame_kinds({"colors": ["G", "R"], "mana_cost": "{R}{G}"}, "modern", True) == ("R", "G", None)
    art = {"colors": ["U"], "type_line": "Artifact Creature - Thopter"}
    assert frames.frame_kinds(art, "modern") == ("artifact", "artifact", "U")
    assert frames.frame_kinds(art, "m2003") == ("U", "U", None)      # 2003 printed these in color


@pytest.mark.parametrize("layout", ["sides", "card"])
def test_future_sight_frame_renders(layout, monkeypatch):
    import frames
    monkeypatch.setattr(mtg_wallpapers, "get_set_icon_content", lambda *a: None)
    assert frames.resolve_style("card", {"frame": "future"}) == "future"
    art = Image.new("RGB", (626, 457), (250, 250, 250))
    info = {"name": "Tarmogoyf", "artist": "Justin Murray", "colors": ["G"], "type_line": "Creature", "frame": "future"}
    out = mtg_wallpapers.compose_wallpaper(art, (1920, 1080), info, {"frame": "card", "frame_layout": layout,
                                                                     "mana_cost": False})
    assert out.size == (1920, 1080)
    corner = out.getpixel((5, 5))
    if layout == "sides":
        assert corner[1] > corner[0] and corner[1] > corner[2]       # green frame in the bar


def test_hybrid_pip_colors_match_their_glyph_halves():
    # {G/W}: green top-left, white bottom-right, as printed.
    pip = mtg_wallpapers.render_mana_pip("g/w", 60).convert("RGB")
    g, w = mtg_wallpapers.MANA_COLORS["g"], mtg_wallpapers.MANA_COLORS["w"]
    near = lambda px, c: sum(abs(a - b) for a, b in zip(px, c)) < 60
    assert near(pip.getpixel((14, 30)), g) or near(pip.getpixel((30, 10)), g)     # left / top edge: green
    assert near(pip.getpixel((46, 30)), w) or near(pip.getpixel((30, 50)), w)     # right / bottom edge: white


@pytest.mark.parametrize("layout,size", [("sides", (1920, 1080)), ("sides", (1080, 1920)), ("card", (1920, 1080))])
def test_future_sight_mana_goes_around_the_arc_not_in_a_corner(layout, size):
    from PIL import ImageChops
    art = Image.new("RGB", (626, 457), (128, 128, 128))
    info = {"name": "", "colors": ["G"], "type_line": "Creature", "mana_cost": "{3}{G}{G}", "frame": "future"}
    style = {"frame": "future", "frame_layout": layout}
    with_mana = mtg_wallpapers.compose_wallpaper(art, size, info, {**style, "mana_cost": True})
    without = mtg_wallpapers.compose_wallpaper(art, size, info, {**style, "mana_cost": False})
    diff = ImageChops.difference(with_mana, without).convert("L").point(lambda v: 255 if v > 30 else 0).getbbox()
    assert diff is not None                                       # the pips were drawn...
    assert diff[2] < size[0] * 0.6                                # ...on the left, around the arc,
    assert diff[3] < size[1] * 0.75                               # ...and not in the top-right corner


def test_colored_artifact_color_hugs_the_art():
    # As printed: the frame is artifact grey, the card's color is the line
    # around the art - nothing colored at the screen's outer edge.
    art = Image.new("RGB", (626, 457), (128, 128, 128))
    info = {"name": "", "colors": ["U"], "type_line": "Artifact", "frame": "2015"}
    out = mtg_wallpapers.compose_wallpaper(art, (1920, 1080), info, {"frame": "modern", "frame_layout": "sides"})
    ax = (1920 - round(626 * 1080 / 457)) // 2
    trim = out.getpixel((ax - 12, 540))                # just outside the art
    assert trim[2] > trim[0] + 80                      # blue
    for x in (3, 60):                                  # the bar, out to the screen edge, stays grey
        px = out.getpixel((x, 540))
        assert max(px) - min(px) < 40


def test_mana_token_parsing():
    assert mtg_wallpapers._parse_mana_token("G/P") == ("phyrexian", "g")
    assert mtg_wallpapers._parse_mana_token("G/U/P") == ("split_phyrexian", ("g", "u"))
    assert mtg_wallpapers._parse_mana_token("W/U") == ("split", ("w", "u"))
    assert mtg_wallpapers._parse_mana_token("C") == ("simple", "c")


def test_unknown_symbols_are_not_blank():
    pip = mtg_wallpapers.render_mana_pip("e", 60).convert("L")
    center = pip.crop((20, 20, 40, 40))
    assert center.getextrema()[0] < 100            # something dark drawn in the middle


def test_set_symbol_rarity_gradient(monkeypatch):
    from PIL import ImageFont
    font = ImageFont.load_default(size=80) if hasattr(ImageFont, "load_default") else None
    monkeypatch.setattr(mtg_wallpapers, "get_set_icon_content",
                        lambda s, r, size: {"kind": "glyph", "char": "#", "font": font})
    mtg_wallpapers._SET_SYMBOL_CACHE.clear()
    rare = mtg_wallpapers.set_symbol_image("xyz", "rare", 80)
    common = mtg_wallpapers.set_symbol_image("xyz", "common", 80)
    def colors(im):
        px = im.load()
        return [px[x, y][:3] for y in range(im.height) for x in range(im.width) if px[x, y][3] == 255]
    assert any(r > 200 and g > 170 and b < 160 for r, g, b in colors(rare))       # gold
    assert any(max(p) < 60 for p in colors(common))                             # black body...
    assert any(min(p) > 220 for p in colors(common))                            # ...with a white edge


@pytest.mark.parametrize("border,expect", [("white", True), ("silver", True), ("black", False), ("borderless", False)])
def test_printed_border_at_the_screen_edges(border, expect):
    art = Image.new("RGB", (626, 457), (128, 128, 128))
    info = {"name": "", "colors": ["R"], "type_line": "Creature", "border_color": border}
    out = mtg_wallpapers.compose_wallpaper(art, (1920, 1080), info, {"frame": "retro", "frame_layout": "sides"})
    edge = out.getpixel((7, 540))   # mid-band
    assert (min(edge) > 150 and max(edge) - min(edge) < 30) == expect     # a light, neutral band


def test_frame_info_records_full_art_and_layout():
    info = mtg_wallpapers._frame_info({"full_art": True, "layout": "saga", "colors": []})
    assert info["full_art"] is True and info["layout"] == "saga"
    assert mtg_wallpapers._frame_info({})["full_art"] is False


def test_patch_card_info_keeps_the_pixels(tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(
        buf, format="JPEG", quality=94,
        comment=mtg_wallpapers.encode_card_info({"schema": "7.0", "name": "Shock"}))
    path = tmp_path / "card.jpg"
    path.write_bytes(buf.getvalue())
    scan = buf.getvalue()[buf.getvalue().index(b"\xff\xda"):]
    assert mtg_wallpapers.patch_card_info(path, {"schema": "7.1", "name": "Shock", "full_art": True})
    data = path.read_bytes()
    assert data.endswith(scan)  # image data untouched
    info = mtg_wallpapers.read_card_info(path)
    assert info == {"schema": "7.1", "name": "Shock", "full_art": True}
    assert data.count(mtg_wallpapers.CARD_INFO_PREFIX) == 1
    with Image.open(path) as img:
        img.load()
        assert img.size == (64, 48)
    assert not (tmp_path / "card.tmp").exists()


def test_patch_card_info_refuses_non_jpeg(tmp_path):
    path = tmp_path / "x.jpg"
    path.write_bytes(b"not a jpeg")
    assert not mtg_wallpapers.patch_card_info(path, {"schema": "7.1"})
    assert path.read_bytes() == b"not a jpeg"


@pytest.mark.parametrize("info", [
    {"border_color": "borderless", "frame": "2015"},
    {"full_art": True, "frame": "2015", "border_color": "black"},
    {"frame_effects": ["extendedart"], "frame": "2015", "border_color": "black"},
])
def test_borderless_and_full_art_printings_get_no_frame_as_their_own_era(info):
    import frames

    assert frames.frameless(info)
    assert frames.resolve_style("card", info) is None
    assert frames.resolve_style("modern", info) == "modern"  # an explicit style still frames them


def test_showcase_keeps_its_era_frame():
    import frames

    info = {"frame_effects": ["showcase", "legendary"], "frame": "2015", "border_color": "black"}
    assert not frames.frameless(info) and frames.resolve_style("card", info) == "modern"


def test_frame_variants_from_frame_effects():
    import frames

    assert frames.frame_variant({"frame_effects": ["nyxtouched"]}) == "nyx"
    assert frames.frame_variant({"frame_effects": ["legendary", "enchantment"]}) == "nyx"
    assert frames.frame_variant({"frame_effects": ["snow"]}) == "snow"
    assert frames.frame_variant({"frame_effects": ["colorshifted"]}) == "colorshifted"
    assert frames.frame_variant({"frame_effects": ["showcase"]}) == ""


def test_vehicles_and_devoid_frame_kinds():
    import frames

    assert frames.frame_kind({"type_line": "Artifact — Vehicle", "colors": []}) == "vehicle"
    assert frames.frame_kind({"type_line": "Artifact — Vehicle", "colors": ["R"]}) == "R"
    devoid = {"type_line": "Instant", "colors": [], "frame_effects": ["devoid"], "mana_cost": "{3}{U}"}
    assert frames.frame_kind(devoid) == "U"
    assert all("vehicle" in p for p in frames.PALETTES.values())


@pytest.mark.parametrize("effects", [["enchantment"], ["snow"], ["devoid"],
                                     ["colorshifted"], ["miracle"]])
@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1920)])
def test_variant_side_borders_render(effects, size):
    import frames

    info = {"colors": ["G"], "type_line": "Creature", "frame": "2015", "frame_effects": effects,
            "border_color": "black", "mana_cost": "{G}"}
    plain = frames.draw_side_borders(Image.new("RGB", (626, 457), (90, 90, 90)), {**info, "frame_effects": []},
                                     "card", size)
    img = frames.draw_side_borders(Image.new("RGB", (626, 457), (90, 90, 90)), info, "card", size)
    assert img.size == size and img.mode == "RGB"
    assert img.tobytes() != plain.tobytes()   # the variant shows


@pytest.mark.parametrize("info,accent", [
    ({"type_line": "Basic Land — Forest"}, "G"),
    ({"type_line": "Land — Island Swamp"}, ("U", "B")),
    ({"type_line": "Land", "produced_mana": ["G", "U"]}, ("G", "U")),
    ({"type_line": "Land", "produced_mana": ["W", "U", "B", "R", "G"]}, "gold"),
    ({"type_line": "Land", "produced_mana": ["C"]}, None),
])
def test_land_trim_follows_the_mana_it_makes(info, accent):
    import frames

    full = {"colors": [], "frame": "2015", **info}
    assert frames.land_accent(full) == accent
    assert frames.frame_kinds(full, "modern") == ("land", "land", accent)
    assert frames.frame_kinds(full, "retro")[2] is None   # no colored trim before 2015
    img = frames.draw_side_borders(Image.new("RGB", (626, 457)), full, "modern", (1920, 1080))
    assert img.size == (1920, 1080)


def test_frame_info_records_produced_mana():
    assert mtg_wallpapers._frame_info({"produced_mana": ["U", "B"]})["produced_mana"] == ["U", "B"]


def test_progress_survives_a_closed_stdout(monkeypatch):
    class Gone:
        def write(self, _):
            raise OSError(22, "Invalid argument")

        def flush(self):
            raise OSError(22, "Invalid argument")

    monkeypatch.setattr("sys.stdout", Gone())
    mtg_wallpapers.progress("\r[ 50%]", end="")   # must not raise


@pytest.mark.parametrize("type_line", ["Legendary Planeswalker — Ajani", "Enchantment — Saga",
                                       "Enchantment — Class", "Creature — Faerie // Sorcery — Adventure"])
def test_special_card_types_get_the_plain_frame(type_line):
    # Badges, banners and panels drawn on the bars couldn't line up with
    # anything in the art, so these get the color's frame like any card.
    import frames

    info = {"colors": ["B"], "type_line": type_line, "frame": "2015", "frame_effects": [], "border_color": "black"}
    art = Image.new("RGB", (626, 457), (90, 90, 90))
    plain = frames.draw_side_borders(art, {**info, "type_line": "Creature"}, "modern", (1920, 1080))
    assert frames.draw_side_borders(art, info, "modern", (1920, 1080)).tobytes() == plain.tobytes()


def test_caption_has_a_dark_halo_on_pale_backgrounds():
    img = Image.new("RGB", (1920, 1080), (235, 235, 230))
    out = mtg_wallpapers.draw_overlay(img, {"name": "Aron, Benalia's Ruin", "artist": "Mark Winters"},
                                      {"caption_corner": "top-right"})
    region = out.crop((1300, 0, 1920, 160))
    dark = sum(region.convert("L").histogram()[:140])
    assert dark > 2000   # a glow around the letters, not just a 1-2px drop shadow


def _scene(size=(320, 240)):
    from PIL import ImageDraw as _D
    img = Image.new("RGB", size, (30, 60, 120))
    d = _D.Draw(img)
    d.rectangle((0, size[1] * 2 // 3, size[0], size[1]), fill=(40, 140, 40))      # ground
    d.ellipse((size[0] - 90, 20, size[0] - 30, 80), fill=(250, 230, 120))          # sun, top right
    d.polygon([(40, size[1] * 2 // 3), (110, 60), (180, size[1] * 2 // 3)], fill=(120, 110, 100))
    return img


@pytest.mark.parametrize("served,expected", [(0, 0), (90, 270), (270, 90), (180, 180)])
def test_best_orientation_turns_sideways_art_back(served, expected):
    ref = _scene()
    art = _scene((420, 300)).rotate(served, expand=True)   # the Art Series painting, wider than the card's crop
    angle, _ = mtg_wallpapers.best_orientation(art, ref)
    # 90 vs 270: the prior favors 90 unless 270 is far better - the scene
    # here makes 270 clear when that's the answer.
    assert angle == expected


def test_fix_art_series_orientation_turns_the_file_once(tmp_path, monkeypatch):
    art_name, ref_name = "Bag End Banquet [AHOC-5] face1 967d1cb8.jpg", "Bag End Banquet [HOC-5] 028f284b.jpg"
    _scene().save(tmp_path / ref_name)
    _scene().rotate(270, expand=True).save(tmp_path / art_name,
                                           comment=mtg_wallpapers.encode_card_info({"schema": "7.2", "name": "Bag End Banquet"}))
    targets = {"art": {"filename": art_name, "art_series": True, "illustration_id": "x", "name": "Bag End Banquet",
                       "artist": "Dmitry Burmak", "manual_rotation": 0},
               "ref": {"filename": ref_name, "art_series": False, "illustration_id": "y", "name": "Bag End Banquet",
                       "artist": "Dmitry Burmak", "manual_rotation": 0}}
    monkeypatch.setattr(mtg_wallpapers, "image_targets", lambda card: [targets[card]])
    state = {}
    assert mtg_wallpapers.fix_art_series_orientation(["art", "ref"], state, tmp_path) == 1
    with Image.open(tmp_path / art_name) as img:
        assert img.size == (320, 240)
    assert mtg_wallpapers.read_card_info(tmp_path / art_name)["name"] == "Bag End Banquet"
    assert state["orientation_checked"] == {art_name: 90}
    assert mtg_wallpapers.fix_art_series_orientation(["art", "ref"], state, tmp_path) == 0   # checked already


def test_orientation_picks_the_printing_with_the_same_art(tmp_path, monkeypatch):
    # Tameshi: ANEO-53 is sideways; NEO-375 has its art, NEO-82 (same name
    # and artist) a different painting that matches no rotation well.
    from PIL import ImageDraw as _D
    other = Image.new("RGB", (320, 240), (90, 40, 120))
    _D.Draw(other).ellipse((100, 40, 220, 200), fill=(200, 200, 230))
    other.save(tmp_path / "other.jpg")
    _scene().save(tmp_path / "same.jpg")
    _scene().rotate(270, expand=True).save(tmp_path / "art.jpg")
    t = lambda fn, art_series: {"filename": fn, "art_series": art_series, "illustration_id": "", "name": "Tameshi",
                                "artist": "Koji Nishino", "manual_rotation": 0}
    targets = {"art": t("art.jpg", True), "other": t("other.jpg", False), "same": t("same.jpg", False)}
    monkeypatch.setattr(mtg_wallpapers, "image_targets", lambda card: [targets[card]])
    state = {}
    assert mtg_wallpapers.fix_art_series_orientation(["art", "other", "same"], state, tmp_path) == 1
    assert state["orientation_checked"] == {"art.jpg": 90}
