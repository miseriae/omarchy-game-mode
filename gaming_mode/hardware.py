# SPDX-License-Identifier: MIT
from __future__ import annotations
import glob
import json
import os
import re
import shutil
from pathlib import Path
from .constants import (
    COOL_MAX_PCT,
    COOL_MAX_PCT_MIN,
    COOL_MAX_PCT_MAX,
    HELPER_PROFILE_SCRIPT,
    HELPER_PROFILE_UNIT,
    HELPER_RULE,
    HELPER_SCRIPT,
    HELPER_UNIT,
    PPD_IFACE,
    PPD_NAME,
    PPD_PATH,
)
from .util import log, read_first, read_text, run, to_number

_helper_capabilities_cache: dict[tuple[float, int], dict] = {}

def ppd_get() -> str:
    """Read the active profile straight from the PPD daemon when possible."""
    proc = run(
        [
            "busctl",
            "--json=short",
            "get-property",
            PPD_NAME,
            PPD_PATH,
            PPD_IFACE,
            "ActiveProfile",
        ],
        2.0,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            data = json.loads(proc.stdout).get("data")
            if isinstance(data, str) and data.strip():
                return data.strip()
        except (ValueError, AttributeError):
            pass

    proc = run(["powerprofilesctl", "get"], 3.0)
    if proc.returncode == 0 and proc.stdout.strip():
        return proc.stdout.strip()
    return ""


def ppd_set(profile: str) -> bool:
    """Set PPD without spawning the Python powerprofilesctl wrapper by default."""
    proc = run(
        [
            "busctl",
            "set-property",
            PPD_NAME,
            PPD_PATH,
            PPD_IFACE,
            "ActiveProfile",
            "s",
            profile,
        ],
        3.0,
    )
    if proc.returncode == 0:
        return True

    detail = (proc.stderr or proc.stdout).strip()
    if detail:
        log().warning("busctl could not set PPD profile %s: %s", profile, detail)

    proc = run(["powerprofilesctl", "set", profile], 5.0)
    if proc.returncode == 0:
        return True
    log().error(
        "failed to set PPD profile %s: %s",
        profile,
        (proc.stderr or proc.stdout).strip(),
    )
    return False


def cpu_attr(name: str) -> str:
    return read_first(
        [
            f"/sys/devices/system/cpu/cpu0/cpufreq/{name}",
            f"/sys/devices/system/cpu/cpufreq/policy0/{name}",
        ]
    )


def governor() -> str:
    return cpu_attr("scaling_governor")


def epp() -> str:
    return cpu_attr("energy_performance_preference")


def cpu_max_freq() -> float | None:
    value = to_number(cpu_attr("scaling_max_freq"))
    return value / 1000.0 if value is not None else None


def cpu_hw_max_freq() -> float | None:
    value = to_number(cpu_attr("cpuinfo_max_freq"))
    return value / 1000.0 if value is not None else None


def cpu_model() -> str:
    text = read_text("/proc/cpuinfo")
    match = re.search(r"^model name\s*:\s*(.+)$", text, re.M)
    return match.group(1).strip() if match else ""


def cpu_vendor() -> str:
    text = read_text("/proc/cpuinfo")
    match = re.search(r"^vendor_id\s*:\s*(\S+)", text, re.M)
    vendor_id = match.group(1) if match else ""
    if "AMD" in vendor_id or "AuthenticAMD" in text:
        return "amd"
    if "Intel" in vendor_id or "GenuineIntel" in text:
        return "intel"
    return "other"


def cpufreq_driver() -> str:
    return cpu_attr("scaling_driver")


def available_governors() -> list[str]:
    return cpu_attr("scaling_available_governors").split()


def epp_supported() -> bool:
    return bool(cpu_attr("energy_performance_preference"))


def available_epp() -> list[str]:
    return cpu_attr("energy_performance_available_preferences").split()


def epp_supports(value: str) -> bool:
    prefs = available_epp()
    return value in prefs if prefs else epp_supported()


def cpu_profiles() -> list[str]:
    """Return the CPU profiles this machine and the installed helper support."""
    helper = helper_status()
    if helper == "absent":
        return []
    governors = available_governors()
    if not governors:
        governors = [governor()] if governor() else []
    profiles = []
    if "powersave" in governors:
        profiles.append("safe")
    if (
        "safe" in profiles
        and helper == "installed"
        and helper_cool_available()
        and cpu_max_freq() is not None
    ):
        profiles.append("cool")
    if "performance" in governors:
        profiles.append("max")
    return profiles


def cpu_capabilities() -> dict:
    helper = helper_status()
    caps = helper_capabilities()
    return {
        "vendor": cpu_vendor(),
        "model": cpu_model(),
        "driver": cpufreq_driver(),
        "governor": governor(),
        "epp": epp(),
        "epp_supported": epp_supported(),
        "epp_preferences": available_epp(),
        "governors": available_governors(),
        "profiles": cpu_profiles(),
        "helper": helper,
        "helper_version": caps.get("version", 0),
        "cool_pct_supported": bool(caps.get("cool_pct")),
    }


def drm_cards() -> list[dict]:
    cards: list[dict] = []
    for card in glob.glob("/sys/class/drm/card[0-9]*"):
        if not re.fullmatch(r"card\d+", os.path.basename(card)):
            continue
        device = os.path.join(card, "device")
        vendor_id = read_text(os.path.join(device, "vendor"))
        driver = os.path.basename(os.path.realpath(os.path.join(device, "driver")))
        vram = to_number(read_text(os.path.join(device, "mem_info_vram_total")))
        cards.append(
            {
                "card": os.path.basename(card),
                "vendor_id": vendor_id,
                "vendor": {
                    "0x1002": "amd",
                    "0x10de": "nvidia",
                    "0x8086": "intel",
                }.get(vendor_id, "other"),
                "driver": driver,
                "vram_total_mib": vram / (1024 * 1024) if vram is not None else None,
            }
        )
    return cards


def gpu_capabilities() -> dict:
    cards = drm_cards()
    vendors = []
    for card in cards:
        if card["vendor"] not in vendors:
            vendors.append(card["vendor"])
    nvidia_smi = shutil.which("nvidia-smi") is not None
    return {
        "vendors": vendors,
        "cards": cards,
        "nvidia_smi": nvidia_smi,
        "amdgpu": "amd" in vendors,
        "intel": "intel" in vendors,
        "asusctl": shutil.which("asusctl") is not None,
        "supergfxctl": shutil.which("supergfxctl") is not None,
    }


def system_capabilities() -> dict:
    return {
        "cpu": cpu_capabilities(),
        "gpu": gpu_capabilities(),
        "tools": {
            "gamemode": shutil.which("gamemoded") is not None,
            "ppd": shutil.which("powerprofilesctl") is not None,
            "sensors": shutil.which("sensors") is not None,
            "mangohud": shutil.which("mangohud") is not None,
            "sched_ext": Path("/sys/kernel/sched_ext/state").is_file(),
            "scx_lavd": shutil.which("scx_lavd") is not None,
        },
    }


def cool_max_ok(pct: int = COOL_MAX_PCT) -> bool:
    current = cpu_max_freq()
    hw_max = cpu_hw_max_freq()
    if current is None or hw_max is None:
        return False
    return current <= hw_max * pct / 100.0 + 1.0


def on_battery() -> bool:
    ac_online = False
    battery_present = False
    for entry in glob.glob("/sys/class/power_supply/*"):
        try:
            kind = Path(entry, "type").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if kind == "Battery":
            battery_present = True
        elif kind in ("Mains", "USB"):
            try:
                if Path(entry, "online").read_text(encoding="utf-8").strip() == "1":
                    ac_online = True
            except OSError:
                pass
    return battery_present and not ac_online


def legacy_helper_available() -> bool:
    return (
        HELPER_SCRIPT.is_file()
        and os.access(HELPER_SCRIPT, os.X_OK)
        and HELPER_UNIT.is_file()
    )


def profile_helper_available() -> bool:
    return (
        HELPER_PROFILE_SCRIPT.is_file()
        and os.access(HELPER_PROFILE_SCRIPT, os.X_OK)
        and HELPER_PROFILE_UNIT.is_file()
    )


def helper_available() -> bool:
    return profile_helper_available() or legacy_helper_available()


def helper_status() -> str:
    if profile_helper_available():
        return "installed"
    if legacy_helper_available():
        return "legacy"
    return "absent"


def helper_capabilities() -> dict:
    """Read the helper's machine-readable capabilities.

    The helper is user-readable and this mode never writes sysfs. Cache by
    mtime/size so reinstalling the helper is picked up without a restart.
    """
    if not profile_helper_available():
        return {}
    try:
        stat = HELPER_PROFILE_SCRIPT.stat()
    except OSError:
        return {}
    key = (stat.st_mtime, stat.st_size)
    if key in _helper_capabilities_cache:
        return _helper_capabilities_cache[key]

    proc = run([str(HELPER_PROFILE_SCRIPT), "--capabilities"], 2.0)
    caps: dict = {}
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            parsed = json.loads(proc.stdout)
            if isinstance(parsed, dict) and int(parsed.get("version", 0)) >= 2:
                caps = parsed
        except (TypeError, ValueError):
            caps = {}

    if not caps:
        text = read_text(HELPER_PROFILE_SCRIPT)
        caps = {
            "version": 1,
            "profiles": ["safe", "max", "governor-powersave"],
            "cool": "cool" in text,
            "cool_pct": bool(
                re.search(r"cool\[[0-9]", text) or "cool(?:[0-9]" in text
            ),
            "epp": bool(re.search(r"^\s*epp=\S+", text, re.M)),
        }
    _helper_capabilities_cache[key] = caps
    return caps


def helper_cool_available() -> bool:
    if not profile_helper_available():
        return False
    return bool(helper_capabilities().get("cool"))


def helper_cool_pct_available() -> bool:
    if not profile_helper_available():
        return False
    return bool(helper_capabilities().get("cool_pct"))
