

def test_cjk_script_detection():
    from mtg_wallpapers import _cjk_script
    assert _cjk_script("李铁") == "zh"
    assert _cjk_script("天野喜孝 / かな") == "ja"
    assert _cjk_script("김민") == "ko"
    assert _cjk_script("Leinil Francis Yu") is None


def test_lead_artist_matches_split_credits():
    from mtg_wallpapers import _lead_artist
    assert _lead_artist("Leinil Francis Yu & Sunny Gho") == _lead_artist("Leinil Francis Yu")


def test_frame_info_reads_stats_per_face():
    from mtg_wallpapers import _frame_info
    card = {"type_line": "Creature — Elf", "power": "1", "toughness": "1", "frame": "2015"}
    assert _frame_info(card)["power"] == "1"
    dfc = {"card_faces": [], "frame": "2015"}
    front = {"type_line": "Legendary Creature — Human", "power": "2", "toughness": "3"}
    back = {"type_line": "Legendary Planeswalker — Jace", "loyalty": "5"}
    assert (_frame_info(dfc, front)["power"], _frame_info(dfc, front)["loyalty"]) == ("2", "")
    assert (_frame_info(dfc, back)["power"], _frame_info(dfc, back)["loyalty"]) == ("", "5")


def test_stats_tile_modes():
    from mtg_wallpapers import stats_tile
    creature = {"power": "3", "toughness": "*", "frame": "1997"}
    assert stats_tile(creature, "off", 20) is None
    assert stats_tile({"type_line": "Instant"}, "box", 20) is None
    plain = stats_tile(creature, "auto", 20)         # old frame: plain text
    box = stats_tile({**creature, "frame": "2015"}, "auto", 20)
    icons = stats_tile(creature, "icons", 20)
    assert plain and box and icons
    assert icons[0].width > plain[0].width            # icons add width
    assert stats_tile({"loyalty": "4"}, "icons", 20)  # loyalty falls back to the box
    portal = stats_tile({**creature, "set": "POR"}, "auto", 20)   # Portal printed sword and shield
    assert portal[0].width == icons[0].width
