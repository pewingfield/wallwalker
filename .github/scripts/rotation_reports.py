"""
Turns "Card turns" issues (Wallwalker's Tray > Tools > Share card turns)
into rotation overrides.

Every run re-reads all rotation-report issues, so it's idempotent:

- The repo owner's reports are applied to rotation_overrides.json and
  committed to the default branch (they ship in the next signed release).
- Anyone else's count as votes: one per GitHub account per card (their
  latest), from accounts at least MIN_ACCOUNT_DAYS old. A turn that
  VOTES_NEEDED different people agree on is proposed in a pull request
  (branch community-rotations) for the owner to merge.

A report line says how far the user turned the wallpaper file Wallwalker
had made. What the override has to say is the turn from Scryfall's own
image, so this works out how Wallwalker had processed that image first:
the current override for the card if there is one, else a quarter turn
clockwise if it's an Art Series card whose art_crop is portrait-shaped
(what the downloader does), else nothing. The automatic orientation check
can also have turned the file; Wallwalker already counts that in the
reported total.

Runs in GitHub Actions with GITHUB_TOKEN; needs Pillow for image sizes.
"""
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

VOTES_NEEDED = 3
MIN_ACCOUNT_DAYS = 30
MAX_LINES = 60
BRANCH = "community-rotations"
LINE = re.compile(r"^\s*([0-9a-fA-F]{8})\s+([A-Za-z0-9]{2,8})-(\S+)\s+(\d+)\s+(0|90|180|270)\b\s*(.*)$")

TOKEN = os.environ.get("GITHUB_TOKEN", "")
REPO = os.environ["GITHUB_REPOSITORY"]
OWNER = REPO.split("/")[0].lower()
API = f"https://api.github.com/repos/{REPO}"


def gh(url, method="GET", data=None):
    req = urllib.request.Request(url if url.startswith("http") else API + url, method=method,
                                 data=json.dumps(data).encode() if data is not None else None)
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Accept", "application/vnd.github+json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req) as r:
        body = r.read()
    return json.loads(body) if body else None


def scryfall(url):
    req = urllib.request.Request(url, headers={"User-Agent": "wallwalker-rotation-reports", "Accept": "*/*"})
    with urllib.request.urlopen(req) as r:
        data = r.read()
    time.sleep(0.15)
    return data


def all_reports():
    page, issues = 1, []
    while True:
        batch = gh(f"/issues?state=all&per_page=100&page={page}&sort=created&direction=asc")
        # The form adds the rotation-report label if the repo has one; the
        # title is the fallback.
        issues += [i for i in batch if "pull_request" not in i and (
            any(l.get("name") == "rotation-report" for l in i.get("labels") or [])
            or (i.get("title") or "").startswith("Card turns"))]
        if len(batch) < 100:
            return issues
        page += 1


def parse(body):
    out = []
    for line in (body or "").splitlines():
        m = LINE.match(line)
        if m:
            out.append({"id": m.group(1).lower(), "set": m.group(2).lower(), "num": m.group(3),
                        "face": int(m.group(4)), "total": int(m.group(5)), "name": m.group(6).strip()})
        if len(out) >= MAX_LINES:
            break
    return out


_account_age = {}


def old_enough(login):
    if login not in _account_age:
        user = gh(f"https://api.github.com/users/{login}")
        created = datetime.fromisoformat(user["created_at"].replace("Z", "+00:00"))
        _account_age[login] = (datetime.now(timezone.utc) - created).days
    return _account_age[login] >= MIN_ACCOUNT_DAYS


def override_value(rep, current):
    """The clockwise override (-90, 90, 180, or 0 for none) that makes the
    reported result, or None if the report doesn't check out."""
    from urllib.parse import quote
    card = json.loads(scryfall(f"https://api.scryfall.com/cards/{rep['set']}/{quote(rep['num'])}"))
    if not card.get("id", "").startswith(rep["id"]):
        return None
    if rep["id"] in current:
        pre = -current[rep["id"]]              # counter-clockwise, as Image.rotate takes it
    elif card.get("layout") == "art_series":
        faces = card.get("card_faces") or [card]
        face = faces[max(0, rep["face"] - 1)] if rep["face"] else faces[0]
        uris = face.get("image_uris") or card.get("image_uris") or {}
        from PIL import Image
        with Image.open(io.BytesIO(scryfall(uris["art_crop"]))) as im:
            pre = -90 if im.height > im.width else 0
    else:
        pre = 0
    cw = (-(pre + rep["total"])) % 360
    return {0: 0, 90: 90, 180: 180, 270: -90}[cw]


def main():
    import rotation_overrides
    current = dict(rotation_overrides.MANUAL_ROTATION_OVERRIDES)
    json_path = ROOT / "rotation_overrides.json"
    data = json.loads(json_path.read_text(encoding="utf-8"))
    overrides = data.setdefault("overrides", {})

    owner_changes, votes = {}, {}      # votes: id -> {login: (value, entry)}
    for issue in all_reports():
        login = issue["user"]["login"].lower()
        reports = parse(issue.get("body"))
        if not reports:
            continue
        is_owner = login == OWNER
        if not is_owner and not old_enough(login):
            continue
        results = []
        for rep in reports:
            try:
                value = override_value(rep, current)
            except Exception as exc:
                results.append(f"- {rep['set'].upper()}-{rep['num']}: couldn't check ({exc})")
                continue
            if value is None:
                results.append(f"- {rep['set'].upper()}-{rep['num']}: id doesn't match Scryfall, skipped")
                continue
            entry = {"value": value, "card": f"{rep['name']} [{rep['set'].upper()}-{rep['num']}]",
                     "issue": issue["number"]}
            if is_owner:
                owner_changes[rep["id"]] = {**entry, "source": "owner"}
            else:
                votes.setdefault(rep["id"], {})[login] = (value, entry)
            results.append(f"- {entry['card']}: override {value}")
        if issue["state"] == "open":
            note = ("Applied - ships in the next release." if is_owner else
                    f"Recorded. A fix is proposed once {VOTES_NEEDED} people report the same turn.")
            gh(f"/issues/{issue['number']}/comments", "POST", {"body": note + "\n\n" + "\n".join(results)})
            gh(f"/issues/{issue['number']}", "PATCH", {"state": "closed"})

    changed = False
    for key, entry in owner_changes.items():
        if overrides.get(key, {}).get("value") != entry["value"] or current.get(key, 0) != entry["value"]:
            overrides[key] = entry
            changed = True

    community = {}
    for key, by_user in votes.items():
        counts = {}
        for value, entry in by_user.values():
            counts.setdefault(value, []).append(entry)
        for value, entries in counts.items():
            if len(entries) >= VOTES_NEEDED and current.get(key, 0) != value and key not in owner_changes:
                community[key] = {**entries[-1], "source": f"{len(entries)} reports"}

    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, check=True)
    git("config", "user.name", "wallwalker-bot")
    git("config", "user.email", "wallwalker-bot@users.noreply.github.com")
    if changed:
        json_path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        git("add", "rotation_overrides.json")
        git("commit", "-m", f"Rotation overrides from the maintainer's reports ({len(owner_changes)})")
        git("push", "origin", "HEAD")
        print(f"Committed {len(owner_changes)} owner override(s)")
    if community:
        git("checkout", "-B", BRANCH)
        merged = json.loads(json_path.read_text(encoding="utf-8"))
        merged.setdefault("overrides", {}).update(community)
        json_path.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        git("add", "rotation_overrides.json")
        git("commit", "-m", f"Community rotation overrides ({len(community)})")
        git("push", "-f", "origin", BRANCH)
        base = gh("")["default_branch"]
        open_prs = gh(f"/pulls?head={OWNER}:{BRANCH}&state=open")
        lines = "\n".join(f"- {e['card']}: {e['value']} ({e['source']})" for e in community.values())
        body = (f"Cards that {VOTES_NEEDED}+ people turned the same way in Wallwalker. "
                "Check a few on Scryfall before merging.\n\n" + lines)
        if open_prs:
            gh(f"/pulls/{open_prs[0]['number']}", "PATCH", {"body": body})
        else:
            gh("/pulls", "POST", {"title": "Community card rotation fixes", "head": BRANCH, "base": base,
                                  "body": body})
        print(f"Proposed {len(community)} community override(s)")


if __name__ == "__main__":
    main()
