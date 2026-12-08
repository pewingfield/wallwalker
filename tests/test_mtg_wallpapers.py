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
    monkeypatch.setattr(mtg_wallpapers, "ADD_TEXT_OVERLAY", False)  # no font/network needed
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
