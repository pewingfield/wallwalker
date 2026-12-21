import lighting_conflicts as lc


def test_matches_vendor_lighting_software():
    assert lc.match("LEDKeeper2") == "MSI Mystic Light / MSI Center"
    assert lc.match("MSI.CentralServer") == "MSI Mystic Light / MSI Center"
    assert lc.match("iCUE") == "Corsair iCUE"
    assert lc.match("ArmouryCrate.Service") == "ASUS Armoury Crate / Aura"
    assert lc.match("LightingService") == "ASUS Armoury Crate / Aura"
    assert lc.match("L-Connect 3") == "Lian Li L-Connect"


def test_never_matches_our_own_stack_or_bystanders():
    for name in ("OpenRGB", "RazerAppEngine", "Razer Synapse Service", "RzChromaSDKService", "pythonw",
                 "Wallwalker", "explorer", "WlanConnect", "dellconnect", "svchost", "MSIAfterburner"):
        assert lc.match(name) is None, name


def test_detect_groups_by_vendor():
    found = lc.detect(["explorer.exe", "LEDKeeper2.exe", "LEDKeeper2.exe", "iCUE.exe", "OpenRGB.exe"])
    assert found == {"MSI Mystic Light / MSI Center": ["LEDKeeper2.exe"], "Corsair iCUE": ["iCUE.exe"]}


def test_ps1_pattern_matches_python_list():
    import re
    from pathlib import Path
    ps1 = (Path(lc.__file__).parent / "fix_lighting_conflicts.ps1").read_text()
    pattern = re.search(r"\$pattern = '\(\?i\)(.*)'", ps1).group(1)
    assert pattern == "|".join(p for _, p in lc.KNOWN)
