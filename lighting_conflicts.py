"""
Spots other lighting software that fights OpenRGB for the same hardware.

Vendor lighting apps (MSI Center's Mystic Light, Corsair iCUE, ASUS
Armoury Crate, ...) keep their own background services writing to the
motherboard, RAM and fan controllers. With one running, OpenRGB's writes
are overwritten, or go to a device handle that no longer reaches the
hardware - the colors "send" fine and nothing changes (MSI red stuck on
the fans while the RAM kept syncing). Only Synapse and OpenRGB should
drive lighting.

detect() lists matching running processes (no admin needed). fix() runs
fix_lighting_conflicts.ps1 elevated - one UAC prompt, the user's own
click - which stops and disables the matching services, ends the matching
processes and restarts the OpenRGB service so it reopens its devices.
Razer, OpenRGB and Wallwalker never match.
"""
import csv
import io
import logging
import re
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("wallwalker")

HERE = Path(__file__).resolve().parent
FIX_SCRIPT = HERE / "fix_lighting_conflicts.ps1"
FIX_LOG = HERE / "lighting_conflicts.log"

# (label, regex on the process/service name). Kept in step with the
# pattern in fix_lighting_conflicts.ps1.
KNOWN = (
    ("MSI Mystic Light / MSI Center", r"ledkeeper|mystic.?light|msi\.?central|msi_central|msi\.?centerservice"),
    ("Corsair iCUE", r"^icue|corsair.?service|corsair.?cpuid|corsairdevicecontrol"),
    ("ASUS Armoury Crate / Aura", r"armoury.?crate|^lightingservice|aura.?service|asus.?aura"),
    ("Gigabyte RGB Fusion", r"rgb.?fusion|gigabyte.?rgb"),
    ("ASRock Polychrome", r"polychrome"),
    ("NZXT CAM", r"^nzxt.?cam"),
    ("Lian Li L-Connect", r"(^|[^a-z])l-?connect"),
    ("SignalRGB", r"signalrgb"),
    ("G.Skill Trident Z Lighting", r"trident.?z.?lighting|gskill"),
)
NEVER = re.compile(r"(?i)razer|openrgb|wallwalker|synapse|chroma")


def match(name):
    """The vendor label for a process/service name, or None."""
    n = (name or "").lower()
    if not n or NEVER.search(n):
        return None
    for label, pattern in KNOWN:
        if re.search(pattern, n):
            return label
    return None


def _processes():
    out = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True,
                         creationflags=0x08000000).stdout
    return [row[0] for row in csv.reader(io.StringIO(out)) if row]


def detect(processes=None):
    """{vendor label: [process names]} for lighting software running now."""
    if processes is None:
        if sys.platform != "win32":
            return {}
        try:
            processes = _processes()
        except Exception as exc:
            log.debug("Lighting conflict check failed: %s", exc)
            return {}
    found = {}
    for proc in processes:
        label = match(proc.rsplit(".", 1)[0] if proc.lower().endswith(".exe") else proc)
        if label:
            found.setdefault(label, [])
            if proc not in found[label]:
                found[label].append(proc)
    return found


def fix(timeout=180):
    """Run the elevated fix script and wait for it. Returns its log text,
    or raises if it didn't run (UAC declined, script missing)."""
    if sys.platform != "win32":
        raise OSError("Windows only")
    if not FIX_SCRIPT.exists():
        raise OSError(f"{FIX_SCRIPT.name} is missing")
    try:
        FIX_LOG.unlink()
    except OSError:
        pass
    inner = f"-NoProfile -ExecutionPolicy Bypass -File \"{FIX_SCRIPT}\" -LogPath \"{FIX_LOG}\""
    cmd = ("Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden "
           f"-ArgumentList '{inner}'")
    result = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True,
                            timeout=timeout, creationflags=0x08000000)
    if not FIX_LOG.exists():
        raise OSError("it didn't run (the administrator prompt was declined?)" +
                      (f" {result.stderr.strip()[:200]}" if result.stderr.strip() else ""))
    return FIX_LOG.read_text(encoding="utf-8", errors="replace")
