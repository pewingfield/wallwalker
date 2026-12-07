"""updater.py with fake git / fake GitHub - no network, no real git."""
import io
import json
import types
import zipfile

import pytest

import updater


def test_parse_version_and_needs_packages():
    assert updater.parse_version("v1.2.3") == (1, 2, 3)
    assert updater.parse_version("1.10") == (1, 10, 0)
    assert updater.parse_version("v1.2.3") < updater.parse_version("v1.10.0")
    assert updater.parse_version("junk") == (0, 0, 0)
    assert updater.needs_packages(["host_app.py", "requirements-host.txt"])
    assert not updater.needs_packages(["host_app.py", "README.md"])


class _Git:
    """Fake `git` answering the handful of commands GitUpdater runs."""
    def __init__(self, behind=0, dirty="", changed="host_app.py\nrgb_sync.py", fail=None):
        self.behind, self.dirty, self.changed, self.fail, self.calls = behind, dirty, changed, fail, []

    def __call__(self, args, cwd=None, timeout=None):
        self.calls.append(args[1:])
        out, code = "", 0
        sub = args[1]
        if sub == self.fail:
            return types.SimpleNamespace(returncode=1, stdout="", stderr="fatal: could not read from remote")
        if sub == "rev-list":
            out = str(self.behind)
        elif sub == "log":
            out = "Fix fans\nAdd thing"
        elif sub == "status":
            out = self.dirty
        elif sub == "rev-parse":
            out = "a" * 40 if args[2] == "HEAD" else "b" * 40
        elif sub == "diff":
            out = self.changed
        return types.SimpleNamespace(returncode=code, stdout=out, stderr="")


def test_git_up_to_date(tmp_path):
    assert updater.GitUpdater(tmp_path, run=_Git(behind=0)).check() is None


def test_git_behind_reports_commits_and_review_link(tmp_path):
    info = updater.GitUpdater(tmp_path, run=_Git(behind=2)).check()
    assert info["label"] == "2 new commits" and info["detail"] == "Fix fans; Add thing"
    assert info["review_url"].endswith("/compare/" + "a" * 12 + "..." + "b" * 12)
    assert info["blocked"] is None


def test_git_local_edits_block_install(tmp_path):
    info = updater.GitUpdater(tmp_path, run=_Git(behind=1, dirty=" M host_app.py")).check()
    assert info["blocked"] and "local changes" in info["blocked"]


def test_git_apply_pulls_fast_forward_only_and_lists_changes(tmp_path):
    git = _Git(behind=1)
    assert updater.GitUpdater(tmp_path, run=git).apply({}) == ["host_app.py", "rgb_sync.py"]
    assert ["pull", "--ff-only", "--quiet"] in git.calls


def test_git_failure_is_an_update_error(tmp_path):
    with pytest.raises(updater.UpdateError, match="git fetch failed"):
        updater.GitUpdater(tmp_path, run=_Git(fail="fetch")).check()


def _release_zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(f"mtg-wallpapers/{name}", content)
    return buf.getvalue()


def _fake_github(tag, zip_bytes=None, assets=True):
    release = {"tag_name": tag, "name": f"MTG Wallpapers {tag}", "html_url": f"https://github.com/x/releases/tag/{tag}",
               "assets": [{"name": f"mtg-wallpapers-{tag}.zip", "browser_download_url": "https://dl/z.zip"}] if assets else []}

    def fetch(url, accept=None):
        if url == updater.RELEASES_API:
            return json.dumps(release).encode()
        return zip_bytes
    return fetch


def test_release_check_newer_older_and_missing_asset(tmp_path):
    assert updater.ReleaseUpdater(tmp_path, "0.9.0", _fake_github("v0.9.0")).check() is None
    assert updater.ReleaseUpdater(tmp_path, "1.0.0", _fake_github("v0.9.5")).check() is None
    info = updater.ReleaseUpdater(tmp_path, "0.9.0", _fake_github("v1.0.0")).check()
    assert info["label"] == "v1.0.0" and info["url"] == "https://dl/z.zip" and "releases/tag" in info["review_url"]
    with pytest.raises(updater.UpdateError, match="no .zip asset"):
        updater.ReleaseUpdater(tmp_path, "0.9.0", _fake_github("v1.0.0", assets=False)).check()


def test_release_check_unreachable_is_quiet_error(tmp_path):
    def fetch(url, accept=None):
        raise OSError("HTTP Error 404")
    with pytest.raises(updater.UpdateError, match="couldn't read the latest release"):
        updater.ReleaseUpdater(tmp_path, "0.9.0", fetch).check()


def test_release_apply_copies_changed_files_and_preserves_user_files(tmp_path):
    (tmp_path / "host_app.py").write_text("old")
    (tmp_path / "README.md").write_text("same")
    (tmp_path / "host_config.json").write_text('{"mine": true}')
    z = _release_zip({"host_app.py": "new", "README.md": "same", "host_config.json": "{}",
                      "browser-extension/background.js": "js", "../evil.txt": "x"})
    changed = updater.ReleaseUpdater(tmp_path, "0.9.0", _fake_github("v1.0.0", z)).apply({"url": "https://dl/z.zip"})
    assert sorted(changed) == ["browser-extension/background.js", "host_app.py"]
    assert (tmp_path / "host_app.py").read_text() == "new"
    assert (tmp_path / "host_config.json").read_text() == '{"mine": true}'      # never overwritten
    assert not (tmp_path.parent / "evil.txt").exists()


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="git not installed")
def test_git_updater_against_real_git(tmp_path):
    import subprocess

    def git(*args, cwd):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                       capture_output=True)

    remote, install, dev = tmp_path / "remote.git", tmp_path / "install", tmp_path / "dev"
    git("init", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    git("clone", str(remote), str(dev), cwd=tmp_path)
    (dev / "host_app.py").write_text("v1")
    (dev / "requirements-host.txt").write_text("a")
    git("add", ".", cwd=dev)
    git("commit", "-m", "first", cwd=dev)
    git("push", "-u", "origin", "main", cwd=dev)
    git("clone", str(remote), str(install), cwd=tmp_path)

    u = updater.GitUpdater(install)
    assert updater.GitUpdater.applies(install)
    assert u.check() is None                                   # up to date

    (dev / "host_app.py").write_text("v2")
    (dev / "requirements-host.txt").write_text("a\nb")
    git("commit", "-am", "Add b", cwd=dev)
    git("push", cwd=dev)

    info = u.check()
    assert info["label"] == "1 new commit" and info["detail"] == "Add b" and info["blocked"] is None
    assert (install / "host_app.py").read_text() == "v1"      # checking never changes anything

    (install / "host_app.py").write_text("my local edit")
    assert "local changes" in u.check()["blocked"]
    git("checkout", "--", "host_app.py", cwd=install)

    changed = u.apply(info)
    assert sorted(changed) == ["host_app.py", "requirements-host.txt"] and updater.needs_packages(changed)
    assert (install / "host_app.py").read_text() == "v2"
    assert u.check() is None
