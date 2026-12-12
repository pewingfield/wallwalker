"""Print CHANGELOG.md's section for a version (v1.2.3 or 1.2.3), without its
heading - the release workflow uses it as the GitHub release notes. Prints
nothing if there's no such section."""
import re
import sys
from pathlib import Path


def section(text, version):
    version = version.lstrip("v")
    lines, out, inside = text.splitlines(), [], False
    for line in lines:
        if line.startswith("## "):
            if inside:
                break
            inside = line[3:].strip() == version
            continue
        if inside:
            out.append(line)
    return "\n".join(out).strip()


if __name__ == "__main__":
    changelog = Path(__file__).resolve().parent.parent / "CHANGELOG.md"
    notes = section(changelog.read_text(encoding="utf-8"), sys.argv[1])
    if notes:
        print(notes)
