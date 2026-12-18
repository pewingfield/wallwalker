"""
Update checks and installs for both kinds of install:

  - git clone (has a .git folder and git on PATH): compares HEAD with the
    upstream branch after a `git fetch`; installs with `git pull --ff-only`.
    Refuses to touch a working tree with local edits to tracked files.
  - release zip: compares the VERSION file with the latest GitHub release;
    installs by downloading that release's zip and copying it over the
    install folder, leaving user files (config, logs, caches) alone.

Signed releases install on their own; everything else waits for the user.
A release counts as signed only when its tag carries an SSH signature from
a key listed in this install's release_signing_keys (see signing.py) - a
key that lives on the publisher's own computer, not on GitHub. Its code is
then downloaded by the signed commit's hash, so a compromised GitHub
account can't swap in other code: without the key it can only publish
unsigned releases, which still need "Install update". Both kinds report
which files changed so the host can install new Python packages before
restarting into the new code. Commands and HTTP go
through injectable callables so this is testable without git, GitHub or
a network.
"""
import io
import json
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

import signing

REPO = "pewingfield/wallwalker"
API = f"https://api.github.com/repos/{REPO}"
RELEASES_API = f"{API}/releases/latest"
USER_AGENT = f"wallwalker-updater (+https://github.com/{REPO})"

# Never overwritten by a zip update: the user's settings, logs, transient
# files and anything generated on this machine.
PRESERVE = {"host_config.json", "host_config.json.bak", "host_app.quit", "mtg_wallpapers.ico", "host_state.json",
            "requests", "stream-cache", ".git", "__pycache__"}


class UpdateError(Exception):
    pass


def read_version(repo_dir):
    try:
        return (Path(repo_dir) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def parse_version(text):
    """"v1.2.3" / "1.2" -> (1, 2, 3) / (1, 2, 0); junk -> (0, 0, 0)."""
    parts = []
    for piece in str(text).strip().lstrip("vV").split(".")[:3]:
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def needs_packages(changed):
    return any(Path(name).name.startswith("requirements") for name in changed)


def _run(args, cwd, timeout=120):
    return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                          creationflags=0x08000000 if sys.platform == "win32" else 0)  # CREATE_NO_WINDOW


def install_packages(repo_dir, python=None, run=_run):
    """pip install both requirement files with the interpreter the host runs on."""
    repo_dir = Path(repo_dir)
    args = [python or sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--quiet",
            "-r", str(repo_dir / "requirements.txt"), "-r", str(repo_dir / "requirements-host.txt")]
    result = run(args, cwd=repo_dir, timeout=900)
    if result.returncode != 0:
        raise UpdateError("installing packages failed: " + _last_line(result))


def _last_line(result):
    lines = [l for l in ((result.stderr or "") + "\n" + (result.stdout or "")).splitlines() if l.strip()]
    return lines[-1] if lines else f"exit code {result.returncode}"


class GitUpdater:
    kind = "git"

    def __init__(self, repo_dir, run=_run):
        self.repo_dir = Path(repo_dir)
        self.run = run

    @staticmethod
    def applies(repo_dir):
        return (Path(repo_dir) / ".git").exists() and shutil.which("git") is not None

    def _git(self, *args, timeout=120):
        result = self.run(["git", *args], cwd=self.repo_dir, timeout=timeout)
        if result.returncode != 0:
            raise UpdateError(f"git {args[0]} failed: {_last_line(result)}")
        return result.stdout.strip()

    def check(self):
        """None if up to date, else {"kind", "label", "detail", "blocked"}."""
        self._git("fetch", "--quiet", timeout=90)
        behind = int(self._git("rev-list", "--count", "HEAD..@{u}") or 0)
        if behind == 0:
            return None
        commits = self._git("log", "--format=%s", "-n", "5", "HEAD..@{u}").splitlines()
        dirty = self._git("status", "--porcelain", "--untracked-files=no")
        head, upstream = self._git("rev-parse", "HEAD"), self._git("rev-parse", "@{u}")
        return {
            "kind": "git",
            "id": upstream,
            "review_url": f"https://github.com/{REPO}/compare/{head[:12]}...{upstream[:12]}",
            "label": f"{behind} new commit{'s' if behind != 1 else ''}",
            "detail": "; ".join(commits),
            "blocked": "you have local changes to tracked files - update with git yourself" if dirty else None,
        }

    def apply(self, info):
        """git pull --ff-only; returns the files that changed."""
        before = self._git("rev-parse", "HEAD")
        self._git("pull", "--ff-only", "--quiet", timeout=180)
        return [l for l in self._git("diff", "--name-only", before, "HEAD").splitlines() if l]


class ReleaseUpdater:
    kind = "release"

    def __init__(self, repo_dir, version=None, fetch=None):
        self.repo_dir = Path(repo_dir)
        self.version = version or read_version(repo_dir)
        self.fetch = fetch or self._fetch

    @staticmethod
    def _fetch(url, accept="application/vnd.github+json"):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()

    def check(self):
        try:
            release = json.loads(self.fetch(RELEASES_API))
        except Exception as exc:
            # 404 until the repo is public / has a release - not worth alarming anyone.
            raise UpdateError(f"couldn't read the latest release: {exc}") from exc
        tag = release.get("tag_name", "")
        if parse_version(tag) <= parse_version(self.version):
            return None
        asset = next((a for a in release.get("assets", []) if a.get("name", "").endswith(".zip")), None)
        info = {"kind": "release", "id": tag, "label": tag, "detail": (release.get("name") or tag),
                "review_url": release.get("html_url") or f"https://github.com/{REPO}/releases/tag/{tag}",
                "url": asset["browser_download_url"] if asset else None, "blocked": None,
                "signed": False, "unsigned_reason": None}
        try:
            commit = self.verify_tag(tag)
        except Exception as exc:
            info["unsigned_reason"] = str(exc)
        else:
            # The signed commit's own contents, by hash - not the release
            # asset, which anyone with access to the repo could replace.
            # codeload directly: api.github.com/.../zipball answers 415 to the
            # Accept header 1.0.15 sent, which broke its first signed install.
            info.update(signed=True, commit=commit, url=f"https://codeload.github.com/{REPO}/zip/{commit}")
        if info["url"] is None:
            raise UpdateError(f"release {tag} has no .zip asset and isn't signed")
        return info

    def verify_tag(self, tag):
        """The commit hash a release tag points to, if the tag is signed by a
        trusted key. Raises (with the reason) otherwise. GitHub's own
        "verified" flag is ignored: the signature is checked here, against
        the keys this install ships with."""
        keys = signing.load_keys(self.repo_dir)
        if not keys:
            raise signing.SignatureError("this install has no release signing keys")
        if not re.fullmatch(r"v?\d+(\.\d+){0,2}", tag):
            raise signing.SignatureError(f"unexpected tag name {tag!r}")
        ref = json.loads(self.fetch(f"{API}/git/ref/tags/{tag}"))
        obj = ref.get("object") or {}
        if obj.get("type") != "tag":
            raise signing.SignatureError("the tag isn't an annotated (signable) tag")
        tag_obj = json.loads(self.fetch(f"{API}/git/tags/{obj['sha']}"))
        verification = tag_obj.get("verification") or {}
        payload, signature = verification.get("payload"), verification.get("signature")
        if not payload or not signature:
            raise signing.SignatureError("the tag isn't signed")
        signing.verify_sshsig(signature, payload.encode("utf-8"), keys)
        fields = signing.parse_tag_payload(payload)
        if fields.get("tag") != tag or fields.get("type") != "commit" or not re.fullmatch(r"[0-9a-f]{40}", fields.get("object", "")):
            raise signing.SignatureError("the signed tag doesn't match the release")
        return fields["object"]

    def apply(self, info):
        """Downloads the release zip and copies it over the install folder.
        Returns the files that changed. Files in PRESERVE are never touched;
        files that no longer exist in the release are left in place."""
        data = self.fetch(info["url"], accept="*/*")
        changed = []
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            # Release zips have one top-level folder ("wallwalker/..."): strip it.
            tops = {n.split("/", 1)[0] for n in names}
            strip = len(tops) == 1 and all("/" in n for n in names)
            if info.get("signed"):
                version_name = next((n for n in names if (n.split("/", 1)[1] if strip else n) == "VERSION"), None)
                version = zf.read(version_name).decode("utf-8", "replace").strip() if version_name else ""
                if parse_version(version) != parse_version(info["id"]):
                    raise UpdateError(f"the signed code says version {version or '?'}, not {info['id']}")
            for name in names:
                rel = name.split("/", 1)[1] if strip else name
                if not rel or rel.split("/", 1)[0] in PRESERVE or ".." in Path(rel).parts:
                    continue
                dest = self.repo_dir / rel
                content = zf.read(name)
                if dest.exists() and dest.read_bytes() == content:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".update-tmp")
                tmp.write_bytes(content)
                tmp.replace(dest)
                changed.append(rel)
        return changed


def updater_for(repo_dir, run=_run):
    return GitUpdater(repo_dir, run=run) if GitUpdater.applies(repo_dir) else ReleaseUpdater(repo_dir)
