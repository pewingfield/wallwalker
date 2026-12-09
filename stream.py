"""
Streaming ("lightweight") mode: instead of a pre-rendered library of every
card, keep a small rolling cache of wallpapers fetched from Scryfall on the
fly - for a laptop or anything without room for the full library.

Cards are rendered with exactly the same code as the full library
(mtg_wallpapers.image_targets / process_image_bytes), into a cache folder,
with the same filenames - so the host's rotator, DFC pairing, search and
RGB sampling work on the cache unchanged. The cache is capped by size and
the oldest files are evicted; when Scryfall is unreachable the host keeps
cycling whatever is already cached.

Scryfall API etiquette (https://scryfall.com/docs/api): a descriptive
User-Agent and an Accept header on every request (mtg_wallpapers.HEADERS),
and a request rate far below their 10/s guidance - a handful per minute.
"""
import logging
import time
from pathlib import Path

import mtg_wallpapers

log = logging.getLogger("stream")

API = "https://api.scryfall.com"
# Scryfall's limits (scryfall.com/docs/api/rate-limits): 2/s for
# /cards/search, /cards/named, /cards/random and /cards/collection, 10/s for
# everything else. A 429 locks the client out for 30 seconds. Kept a
# little under both.
MIN_GAP_SECONDS = 0.15
SLOW_GAP_SECONDS = 0.6
SLOW_ENDPOINTS = ("/cards/search", "/cards/named", "/cards/random", "/cards/collection")


def gap_for(path):
    return SLOW_GAP_SECONDS if path.startswith(SLOW_ENDPOINTS) else MIN_GAP_SECONDS


class StreamFetcher:
    """Fetches and renders cards into cache_dir. Network calls go through
    `session` (a requests.Session, or a fake in tests). Not thread-safe by
    itself - the host drives it from a single background thread."""

    def __init__(self, cache_dir, session=None, max_mb=300, query=""):
        self.cache_dir = Path(cache_dir)
        if session is None:
            import requests
            session = requests.Session()
        self.session = session
        self.max_bytes = int(max_mb) * 1024 * 1024
        self.query = query or ""
        self._last_call = 0.0

    # --- API ------------------------------------------------------------

    def _get_json(self, path, params=None):
        wait = self._last_call + gap_for(path) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self._last_call = time.monotonic()
        r = self.session.get(f"{API}{path}", params=params, headers=mtg_wallpapers.HEADERS,
                             timeout=mtg_wallpapers.TIMEOUT_API)
        if getattr(r, "status_code", 200) == 404:
            return None
        r.raise_for_status()
        return r.json()

    # --- rendering --------------------------------------------------------

    def _render_card(self, card):
        """Renders every image of a card (both faces of a DFC) into the
        cache. Returns the paths, front first; [] if the card isn't a
        usable wallpaper (same filters as the full library)."""
        targets = mtg_wallpapers.image_targets(card)
        if not targets:
            return []
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for t in targets:
            dest = self.cache_dir / t["filename"]
            if dest.exists() and dest.stat().st_size > 1000:
                dest.touch()  # recently wanted: keep it out of eviction for a while
                paths.append(dest)
                continue
            r = self.session.get(t["url"], headers=mtg_wallpapers.HEADERS, timeout=mtg_wallpapers.TIMEOUT_IMAGE)
            r.raise_for_status()
            content_type = r.headers.get("Content-Type", "")
            if content_type and not content_type.lower().startswith("image/"):
                raise ValueError(f"{t['filename']}: not an image ({content_type.split(';')[0]})")
            data = mtg_wallpapers.process_image_bytes(r.content, t)
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
            paths.append(dest)
        return paths

    # --- what the host calls ----------------------------------------------

    def fetch_random(self, attempts=5):
        """One new random card (all its faces) into the cache. Skips cards
        the library filters wouldn't render (tokens, art cards' backs...)."""
        for _ in range(attempts):
            params = {"q": self.query} if self.query else None
            card = self._get_json("/cards/random", params)
            if card is None:
                raise ValueError(f"Scryfall found no cards for the query {self.query!r}")
            paths = self._render_card(card)
            if paths:
                return paths
        return []

    def fetch_printing(self, set_code, number):
        """A specific printing, e.g. ("30A", "558"). [] if Scryfall has no such card."""
        card = self._get_json(f"/cards/{set_code.lower()}/{number}")
        return self._render_card(card) if card else []

    def fetch_named(self, name, set_code=None):
        """Best match for a (possibly partial) name via Scryfall's fuzzy search."""
        params = {"fuzzy": name}
        if set_code:
            params["set"] = set_code.lower().split("-")[0]
        card = self._get_json("/cards/named", params)
        return self._render_card(card) if card else []

    def evict(self, protect=()):
        """Deletes the least recently used files until the cache fits in
        max_mb. Files in `protect` (what's on screen right now) are kept.
        Returns how many were removed."""
        if not self.cache_dir.is_dir():
            return 0
        files = [p for p in self.cache_dir.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")]
        total = sum(p.stat().st_size for p in files)
        protect = {Path(p) for p in protect}
        removed = 0
        for p in sorted(files, key=lambda p: p.stat().st_mtime):
            if total <= self.max_bytes:
                break
            if p in protect:
                continue
            size = p.stat().st_size
            p.unlink(missing_ok=True)
            total -= size
            removed += 1
        return removed

    def count(self):
        if not self.cache_dir.is_dir():
            return 0
        return sum(1 for p in self.cache_dir.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))


def matching_ids(query, session=None, max_pages=1000, sleep=time.sleep):
    """The 8-hex id prefixes (what every wallpaper's filename ends with) of
    every printing matching a Scryfall search - how the full library is
    filtered without re-implementing Scryfall's search syntax. Returns a
    set; empty when nothing matches. Raises on network/API errors other
    than "no matches"."""
    if session is None:
        import requests
        session = requests.Session()
    ids = set()
    url, params = f"{API}/cards/search", {"q": query, "unique": "prints", "include_extras": "true"}
    for _ in range(max_pages):
        r = session.get(url, params=params, headers=mtg_wallpapers.HEADERS, timeout=mtg_wallpapers.TIMEOUT_API)
        if getattr(r, "status_code", 200) == 404:       # Scryfall's "no cards found"
            break
        r.raise_for_status()
        page = r.json()
        ids.update(c["id"][:8].lower() for c in page.get("data", []) if c.get("id"))
        if not page.get("has_more"):
            break
        url, params = page["next_page"], None
        sleep(SLOW_GAP_SECONDS)
    return ids
