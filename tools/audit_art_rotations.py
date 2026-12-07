#!/usr/bin/env python3
"""
audit_art_rotations.py

Finds art_series cards whose art_crop is mis-oriented (sideways or
upside-down), WITHOUT needing a human to screenshot each one.

How it works
------------
Every art_series card is a standalone reprint of the artwork from some
other, normal printing of the same card - and that normal printing's full
card image is *always* correctly oriented (it's what got printed and
sold). So for each art_series card:

  1. Find its "sibling" - a non-art_series card with the same face name
     and artist, that has a real image.
  2. Crop the sibling's illustration region out of its full card image.
     This is the ground truth for "what this art looks like right-side up".
  3. Try rotating the art_series card's own raw art_crop by 0/90/180/270
     degrees, and compare each candidate against the sibling's art region
     (downscaled grayscale, normalized cross-correlation).
  4. Whichever rotation scores highest is almost certainly correct. If
     that's not 0 (i.e. not "leave it alone"), the card gets flagged.

This mirrors exactly the manual check done card-by-card in chat (fetch
raw art, fetch a reference, compare candidate rotations) - just run
across the whole set instead of one screenshot at a time.

Output: prints a ready-to-paste block of MANUAL_ROTATION_OVERRIDES
entries for mtg_wallpapers.py, plus a CSV log of every card checked (for
review - correlation-based detection isn't perfect, low-confidence hits
are flagged separately so you can eyeball them before trusting them).

Usage:
    python audit_art_rotations.py [--limit N] [--workers N] [--min-margin F]

Requires: requests, Pillow, numpy
"""

import argparse
import csv
import gzip
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import requests
from PIL import Image

HEADERS = {
    "User-Agent": "MTGWallpaperAuditTool/1.0 (+personal use)",
    "Accept": "application/json;q=0.9,*/*;q=0.8",
}
TIMEOUT = 15
SAMPLE_SIZE = (64, 64)  # downscale target for correlation - coarse on purpose


def fetch_bulk_cards(cache_path="unique-artwork.jsonl.gz", max_age_hours=6):
    """Download (or reuse a recent local copy of) Scryfall's unique-artwork
    bulk file, and return it parsed as a list of dicts."""
    cache = Path(cache_path)
    fresh_enough = cache.exists() and (time.time() - cache.stat().st_mtime) < max_age_hours * 3600
    if not fresh_enough:
        r = requests.get("https://api.scryfall.com/bulk-data", headers=HEADERS, timeout=30)
        r.raise_for_status()
        entry = next(e for e in r.json()["data"] if e["type"] == "unique_artwork")
        print(f"Downloading bulk data ({entry['compressed_size'] / 1e6:.1f} MB)...", file=sys.stderr)
        with requests.get(entry["jsonl_download_uri"], headers=HEADERS, timeout=120, stream=True) as resp:
            resp.raise_for_status()
            with open(cache, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1 << 20):
                    f.write(chunk)

    cards = []
    with gzip.open(cache, "rt", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                cards.append(json.loads(line))
    return cards


def build_sibling_index(cards):
    """Two lookup indexes for finding each art_series card's reference
    printing:
      by_illustration: {illustration_id: (card, face_or_None)} - exact,
        unambiguous match (same underlying art asset, confirmed via
        Scryfall's own illustration_id field - not just a name/artist
        guess). Preferred whenever available.
      by_name_artist: {(face_name, artist): (card, face_or_None)} -
        fallback for the cases (a real minority) where illustration_id
        is missing on one side.
    Only indexes non-art_series cards that have an art_crop, since that's
    what direct art-to-art comparison needs - see check_one_card."""
    by_illustration = {}
    by_name_artist = {}
    for c in cards:
        if c.get("layout") == "art_series":
            continue
        if "card_faces" in c:
            for f in c["card_faces"]:
                images = f.get("image_uris") or c.get("image_uris") or {}
                if "art_crop" not in images:
                    continue
                illust = f.get("illustration_id")
                if illust:
                    by_illustration.setdefault(illust, (c, f))
                key = (f.get("name"), f.get("artist") or c.get("artist"))
                by_name_artist.setdefault(key, (c, f))
        else:
            images = c.get("image_uris") or {}
            if "art_crop" not in images:
                continue
            illust = c.get("illustration_id")
            if illust:
                by_illustration.setdefault(illust, (c, None))
            key = (c.get("name"), c.get("artist"))
            by_name_artist.setdefault(key, (c, None))
    return by_illustration, by_name_artist


def find_sibling(art_card, by_illustration, by_name_artist):
    face0 = art_card["card_faces"][0]
    illust = face0.get("illustration_id")
    if illust and illust in by_illustration:
        return by_illustration[illust]
    key = (face0.get("name"), face0.get("artist") or art_card.get("artist"))
    return by_name_artist.get(key)


def normalized_corr(a, b):
    a = a.astype(float) - a.mean()
    b = b.astype(float) - b.mean()
    denom = np.sqrt((a**2).sum()) * np.sqrt((b**2).sum())
    return float((a * b).sum() / denom) if denom else 0.0


def fetch_image(url, session):
    r = session.get(url, headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    return Image.open(io.BytesIO(r.content))


def check_one_card(art_card, sibling_card, sibling_face, session):
    """Returns dict with the best rotation and confidence, or None on
    fetch/processing failure (logged separately, not treated as 'fine').

    Compares the art_series card's raw art_crop DIRECTLY against the
    sibling's own art_crop - NOT a guessed sub-region of the sibling's
    full bordered card image (the earlier approach). That guessed-region
    approach was the actual source of the false positives found during
    manual spot-checking (busy, multi-element scenes especially - trees,
    crowded compositions - where a wrong guessed crop boundary let noise
    dominate the correlation, even at margins previously assumed safe).
    Scryfall generates art_crop the same algorithmic way for every
    printing, so two art_crops of the same illustration (same
    illustration_id - see build_sibling_index) line up far better than
    art vs "my best guess at where the art box is"."""
    face0 = art_card["card_faces"][0]
    art_url = face0.get("image_uris", {}).get("art_crop")
    if not art_url:
        return None

    ref_images = (sibling_face or {}).get("image_uris") or sibling_card.get("image_uris", {})
    ref_url = ref_images.get("art_crop")
    if not ref_url:
        return None

    try:
        art_img = fetch_image(art_url, session).convert("L")
        ref_img = fetch_image(ref_url, session).convert("L")
    except Exception as exc:
        return {"error": str(exc)}

    ref_small = np.array(ref_img.resize(SAMPLE_SIZE))
    scores = {}
    for angle in (0, 90, 180, 270):
        candidate = art_img.rotate(angle, expand=True) if angle else art_img
        cand_small = np.array(candidate.resize(SAMPLE_SIZE))
        scores[angle] = normalized_corr(ref_small, cand_small)

    best_angle = max(scores, key=scores.get)
    non_zero_scores = {a: s for a, s in scores.items() if a != 0}
    ranked = sorted(non_zero_scores.values(), reverse=True)
    return {
        "scores": scores,
        "best_angle": best_angle,
        "best_score": scores[best_angle],
        "zero_score": scores[0],
        "margin": scores[best_angle] - scores[0],
        "direction_margin": ranked[0] - ranked[1] if len(ranked) > 1 else ranked[0],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="Only check the first N art_series cards (for a quick test run)")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--min-margin", type=float, default=0.25,
                     help="Minimum (best_score - zero_score) to flag a card as needing rotation. "
                          "0.25 is evidence-based, not a guess: spot-checking against real cards "
                          "found every single check above ~0.24 correct, while the 0.15-0.2 band "
                          "had a real error rate (roughly 1 in 3 wrong in a small manual sample) "
                          "- 'obviously fine as printed' cards like Turtle-Duck scored in that low "
                          "band too. Lower this at your own risk; it trades precision for recall.")
    ap.add_argument("--log-csv", default="rotation_audit_log.csv")
    args = ap.parse_args()

    cards = fetch_bulk_cards()
    print(f"Loaded {len(cards)} cards from bulk data", file=sys.stderr)

    art_series = [c for c in cards if c.get("layout") == "art_series"]
    if args.limit:
        art_series = art_series[: args.limit]
    print(f"Checking {len(art_series)} art_series cards...", file=sys.stderr)

    by_illustration, by_name_artist = build_sibling_index(cards)

    jobs = []
    matched_by_illustration = 0
    for c in art_series:
        sibling = find_sibling(c, by_illustration, by_name_artist)
        if sibling:
            face0 = c["card_faces"][0]
            if face0.get("illustration_id") in by_illustration:
                matched_by_illustration += 1
            jobs.append((c, sibling[0], sibling[1]))

    print(f"{len(jobs)} of {len(art_series)} have a findable sibling reference "
          f"({matched_by_illustration} matched by exact illustration_id); "
          f"{len(art_series) - len(jobs)} skipped (no match)", file=sys.stderr)

    flagged = []
    errors = []
    checked = 0
    session = requests.Session()

    log_rows = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {
            pool.submit(check_one_card, art_card, sib_card, sib_face, session): art_card
            for art_card, sib_card, sib_face in jobs
        }
        for fut in as_completed(futures):
            art_card = futures[fut]
            checked += 1
            if checked % 100 == 0:
                print(f"  ...{checked}/{len(jobs)} checked, {len(flagged)} flagged so far", file=sys.stderr)
            try:
                result = fut.result()
            except Exception as exc:
                result = {"error": str(exc)}

            if result is None:
                continue
            if "error" in result:
                errors.append((art_card, result["error"]))
                continue

            row = {
                "id_prefix": art_card["id"][:8],
                "name": art_card["card_faces"][0].get("name"),
                "set": art_card["set"].upper(),
                "collector_number": art_card.get("collector_number"),
                "artist": art_card["card_faces"][0].get("artist") or art_card.get("artist"),
                "best_angle": result["best_angle"],
                "margin": round(result["margin"], 3),
                "score_0": round(result["scores"][0], 3),
                "score_90": round(result["scores"][90], 3),
                "score_180": round(result["scores"][180], 3),
                "score_270": round(result["scores"][270], 3),
                "direction_margin": round(result["direction_margin"], 3),
            }
            log_rows.append(row)

            if result["best_angle"] != 0 and result["margin"] >= args.min_margin:
                flagged.append(row)

    # Write the full log for manual spot-checking.
    if log_rows:
        with open(args.log_csv, "w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(log_rows[0].keys()))
            writer.writeheader()
            writer.writerows(log_rows)
        print(f"\nFull log written to {args.log_csv} ({len(log_rows)} rows)", file=sys.stderr)

    if errors:
        print(f"\n{len(errors)} cards failed to fetch/process (network hiccups, not orientation issues):", file=sys.stderr)
        for c, err in errors[:10]:
            print(f"  {c['name']} ({c['set']}): {err}", file=sys.stderr)
        if len(errors) > 10:
            print(f"  ... and {len(errors) - 10} more", file=sys.stderr)

    print(f"\n{'='*70}")
    print(f"Checked {checked} cards, {len(flagged)} flagged as likely mis-oriented")
    print(f"{'='*70}\n")

    if not flagged:
        print("Nothing flagged - either everything's fine, or try a lower --min-margin.")
        return

    # PIL rotate() takes counterclockwise-positive degrees; our override
    # dict's convention is "degrees to rotate clockwise" (negated at
    # apply time - see MANUAL_ROTATION_OVERRIDES in mtg_wallpapers.py).
    # best_angle here IS the counterclockwise-positive PIL rotate() angle
    # that was applied (candidate_imgs uses rotate(angle) directly), so
    # translate: override_value = -best_angle, wrapped to the -180..180
    # range for readability.
    #
    # Two confidence dimensions, not one: "margin" (best vs no rotation)
    # is reliable - trust it. "direction_margin" (best non-zero vs
    # runner-up non-zero) is NOT always reliable - a 180-degree call only
    # has one non-zero rival (itself doesn't apply) so it's naturally
    # confident, but a 90-vs-270 call can score close together on a
    # visually balanced composition. Tested against 7 manually-verified
    # cards: every 180-degree case nailed both the "needs fixing" and
    # "which way" calls; one 90-degree case (of five) got "needs fixing"
    # right but "which way" wrong, with a low direction_margin - so that
    # number is a real, useful warning sign, not just noise.
    # Threshold calibrated against the 7 known-correct cases: the one
    # mismatch (a 90-vs-270 call) scored direction_margin=0.087, while
    # every correct 90/270 call scored 0.19-0.58. 0.15 sits cleanly
    # between them with room on both sides - not a promise this never
    # misses, just the best cut point the known cases support.
    confident = [r for r in flagged if r["direction_margin"] >= 0.15 or r["best_angle"] == 180]
    uncertain = [r for r in flagged if r not in confident]

    confident.sort(key=lambda r: r["margin"], reverse=True)
    uncertain.sort(key=lambda r: r["margin"], reverse=True)

    if confident:
        print(f"CONFIDENT ({len(confident)}) - both 'needs fixing' and 'which way' agree well.")
        print("Ready to paste into MANUAL_ROTATION_OVERRIDES as-is:\n")
        for row in confident:
            override_deg = -row["best_angle"]
            if override_deg <= -180:
                override_deg += 360
            print(
                f'    "{row["id_prefix"]}": {override_deg},  '
                f'# {row["name"]} ({row["set"]}-{row["collector_number"]}, {row["artist"]}) '
                f"- margin {row['margin']}"
            )

    if uncertain:
        print(f"\nNEEDS A VISUAL CHECK ({len(uncertain)}) - confidently mis-oriented, "
              f"but 90-vs-270 direction is a close call. Verify each before adding:\n")
        for row in uncertain:
            override_deg = -row["best_angle"]
            if override_deg <= -180:
                override_deg += 360
            print(
                f'    "{row["id_prefix"]}": {override_deg}?  '
                f'# {row["name"]} ({row["set"]}-{row["collector_number"]}, {row["artist"]}) '
                f"- margin {row['margin']}, direction_margin {row['direction_margin']}"
            )


if __name__ == "__main__":
    main()
