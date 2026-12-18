

def test_cjk_script_detection():
    from mtg_wallpapers import _cjk_script
    assert _cjk_script("李铁") == "zh"
    assert _cjk_script("天野喜孝 / かな") == "ja"
    assert _cjk_script("김민") == "ko"
    assert _cjk_script("Leinil Francis Yu") is None


def test_lead_artist_matches_split_credits():
    from mtg_wallpapers import _lead_artist
    assert _lead_artist("Leinil Francis Yu & Sunny Gho") == _lead_artist("Leinil Francis Yu")
