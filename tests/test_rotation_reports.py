import importlib.util
import io
import json
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


def _load(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "pewingfield/wallwalker")
    spec = importlib.util.spec_from_file_location("rotation_reports", ROOT / ".github/scripts/rotation_reports.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _jpeg(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h)).save(buf, "JPEG")
    return buf.getvalue()


def test_parse_issue_form_body(monkeypatch):
    rr = _load(monkeypatch)
    body = "### Turns\n\n```text\n761de504 AHOB-45 1 90 Plains (Summer)\nnot a line\n55630bab AMSH-11b 1 180 X\n```"
    reps = rr.parse(body)
    assert [(r["id"], r["set"], r["num"], r["face"], r["total"]) for r in reps] == [
        ("761de504", "ahob", "45", 1, 90), ("55630bab", "amsh", "11b", 1, 180)]


def test_override_value_accounts_for_how_the_file_was_made(monkeypatch):
    rr = _load(monkeypatch)
    card = {"id": "761de504-aaaa", "layout": "art_series",
            "card_faces": [{"image_uris": {"art_crop": "https://img/a.jpg"}}, {}]}
    images = {"landscape": _jpeg(972, 677), "portrait": _jpeg(626, 747)}
    shape = {"v": "landscape"}

    def fake(url):
        return json.dumps(card).encode() if "api.scryfall.com" in url else images[shape["v"]]
    monkeypatch.setattr(rr, "scryfall", fake)
    rep = {"id": "761de504", "set": "ahob", "num": "45", "face": 1, "total": 90}
    assert rr.override_value(rep, {}) == -90           # landscape crop, turned left: override -90 (cw)
    shape["v"] = "portrait"                            # downloader already turned it right once
    assert rr.override_value({**rep, "total": 180}, {}) == -90   # 90 cw at download, then 180
    assert rr.override_value({**rep, "total": 90}, {}) == 0      # undoes the download turn
    assert rr.override_value(rep, {"761de504": -90}) == 180      # on top of an existing override
    assert rr.override_value({**rep, "id": "ffffffff"}, {}) is None
