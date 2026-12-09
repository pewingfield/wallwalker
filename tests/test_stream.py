"""stream.StreamFetcher against a fake Scryfall (no network), using the
real renderer code for filenames, filters and rendering."""
import io
import types

import pytest
from PIL import Image

import mtg_wallpapers
import stream


def _jpeg(color=(200, 40, 40), size=(626, 457)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def _card(name="Lightning Bolt", set_code="m10", number="146", cid="aaaa0001-0000", faces=None, layout="normal"):
    card = {"object": "card", "id": cid, "name": name, "set": set_code, "collector_number": number,
            "layout": layout, "lang": "en", "artist": "Christopher Rush", "rarity": "common", "mana_cost": "{R}"}
    if faces:
        card["card_faces"] = [{"name": f, "artist": "A", "mana_cost": "", "image_uris": {"art_crop": f"https://img/{i}.jpg"}}
                              for i, f in enumerate(faces)]
    else:
        card["image_uris"] = {"art_crop": "https://img/single.jpg"}
    return card


class _Resp:
    def __init__(self, status=200, json_data=None, content=b"", ctype="application/json"):
        self.status_code, self._json, self.content = status, json_data, content
        self.headers = {"Content-Type": ctype}

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Scryfall:
    """Answers /cards/random, /cards/<set>/<num>, /cards/named and image URLs."""
    def __init__(self, random_cards=(), printings=None, named=None):
        self.random_cards, self.printings, self.named = list(random_cards), printings or {}, named or {}
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append((url, params, headers))
        if url.startswith("https://img/"):
            return _Resp(content=_jpeg(), ctype="image/jpeg")
        path = url.replace(stream.API, "")
        if path == "/cards/random":
            return _Resp(json_data=self.random_cards.pop(0))
        if path == "/cards/named":
            card = self.named.get(params["fuzzy"].lower())
            return _Resp(json_data=card) if card else _Resp(status=404)
        card = self.printings.get(path)
        return _Resp(json_data=card) if card else _Resp(status=404)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(stream, "MIN_GAP_SECONDS", 0)
    monkeypatch.setattr(stream, "SLOW_GAP_SECONDS", 0)


def test_fetch_random_saves_art_with_card_info_and_library_filenames(tmp_path):
    api = _Scryfall(random_cards=[_card()])
    f = stream.StreamFetcher(tmp_path, session=api)
    paths = f.fetch_random()
    assert [p.name for p in paths] == [mtg_wallpapers.card_filename(_card())]
    info = mtg_wallpapers.read_card_info(paths[0])
    assert info["name"] == "Lightning Bolt" and info["schema"] == mtg_wallpapers.INFO_SCHEMA
    url, params, headers = api.calls[0]
    assert headers["User-Agent"].startswith("wallwalker/") and "Accept" in headers   # Scryfall etiquette


def test_fetch_random_skips_cards_the_library_would_skip(tmp_path):
    token = _card(name="Goblin", layout="token", cid="bbbb0001")
    api = _Scryfall(random_cards=[token, _card()])
    paths = stream.StreamFetcher(tmp_path, session=api).fetch_random()
    assert paths and "Lightning Bolt" in paths[0].name


def test_fetch_printing_dfc_gives_both_faces_front_first(tmp_path):
    dfc = _card(name="Delver of Secrets // Insectile Aberration", set_code="isd", number="51", cid="cccc0001",
                faces=["Delver of Secrets", "Insectile Aberration"], layout="transform")
    api = _Scryfall(printings={"/cards/isd/51": dfc})
    paths = stream.StreamFetcher(tmp_path, session=api).fetch_printing("ISD", "51")
    assert [p.name.split(" [")[0] for p in paths] == ["Delver of Secrets", "Insectile Aberration"]
    assert stream.StreamFetcher(tmp_path, session=api).fetch_printing("XXX", "1") == []   # 404 -> []


def test_fetch_named_passes_set_and_handles_misses(tmp_path):
    api = _Scryfall(named={"bolt": _card()})
    f = stream.StreamFetcher(tmp_path, session=api)
    assert f.fetch_named("Bolt", set_code="m10-146")
    assert api.calls[0][1] == {"fuzzy": "Bolt", "set": "m10"}
    assert f.fetch_named("zzz") == []


def test_already_cached_card_is_not_downloaded_again(tmp_path):
    api = _Scryfall(random_cards=[_card(), _card()])
    f = stream.StreamFetcher(tmp_path, session=api)
    f.fetch_random()
    images_before = sum(1 for c in api.calls if c[0].startswith("https://img/"))
    f.fetch_random()
    assert sum(1 for c in api.calls if c[0].startswith("https://img/")) == images_before


def test_block_page_is_not_cached(tmp_path):
    class Blocked(_Scryfall):
        def get(self, url, params=None, headers=None, timeout=None):
            if url.startswith("https://img/"):
                return _Resp(content=b"<html>blocked</html>" * 100, ctype="text/html")
            return super().get(url, params, headers, timeout)

    with pytest.raises(ValueError, match="not an image"):
        stream.StreamFetcher(tmp_path, session=Blocked(random_cards=[_card()])).fetch_random()
    assert list(tmp_path.iterdir()) == []


def test_evict_removes_oldest_but_never_whats_on_screen(tmp_path):
    import os
    f = stream.StreamFetcher(tmp_path, session=_Scryfall(), max_mb=0)   # 0 MB: evict everything allowed
    files = []
    for i in range(4):
        p = tmp_path / f"Card{i} [S-{i}] {i:08x}.jpg"
        p.write_bytes(b"x" * 2000)
        os.utime(p, (1000 + i, 1000 + i))
        files.append(p)
    assert f.evict(protect=[files[0]]) == 3
    assert [p.name for p in tmp_path.iterdir()] == [files[0].name]


def test_matching_ids_pages_through_results():
    pages = [
        {"data": [{"id": "AABBCCDD-1111"}, {"id": "11223344-2222"}], "has_more": True, "next_page": "https://x/p2"},
        {"data": [{"id": "99887766-3333"}], "has_more": False},
    ]
    calls = []

    class S:
        def get(self, url, params=None, **kw):
            calls.append((url, params))
            return types.SimpleNamespace(status_code=200, json=lambda: pages[len(calls) - 1],
                                         raise_for_status=lambda: None)

    ids = stream.matching_ids("t:dragon", session=S(), sleep=lambda s: None)
    assert ids == {"aabbccdd", "11223344", "99887766"}
    assert calls[0][1]["q"] == "t:dragon" and calls[1] == ("https://x/p2", None)


def test_matching_ids_no_results_is_empty():
    class S:
        def get(self, *a, **kw):
            return types.SimpleNamespace(status_code=404, json=lambda: {}, raise_for_status=lambda: None)

    assert stream.matching_ids("t:nothing", session=S(), sleep=lambda s: None) == set()


def test_scryfall_rate_limit_gaps():
    # scryfall.com/docs/api/rate-limits: 2/s for search, named, random and
    # collection; 10/s otherwise. (Read from a fresh copy of the module -
    # the autouse fixture zeroes the gaps in this one.)
    import importlib.util

    spec = importlib.util.spec_from_file_location("stream_fresh", stream.__file__)
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    for path in ("/cards/random", "/cards/named", "/cards/search", "/cards/collection"):
        assert fresh.gap_for(path) >= 0.5
    assert 0.1 <= fresh.gap_for("/cards/mh3/170") < 0.5
