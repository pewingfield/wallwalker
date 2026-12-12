import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import changelog_section  # noqa: E402


def test_changelog_has_notes_for_the_current_version():
    # The release workflow uses this section as the GitHub release notes
    # (and the tray's "What's new..." shows them).
    version = (ROOT / "VERSION").read_text().strip()
    notes = changelog_section.section((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), "v" + version)
    assert notes, f"CHANGELOG.md has no '## {version}' section"


def test_section_stops_at_the_next_version():
    text = "# Changelog\n\n## 1.1.0\n\n- new\n\n## 1.0.0\n\n- old\n"
    assert changelog_section.section(text, "v1.1.0") == "- new"
    assert changelog_section.section(text, "1.0.0") == "- old"
    assert changelog_section.section(text, "2.0.0") == ""
