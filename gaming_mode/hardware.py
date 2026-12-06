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
    HELPER_GPU_SCRIPT,
    HELPER_GPU_UNIT,
    HELPER_PROFILE_SCRIPT,
    HELPER_PROFILE_UNIT,
    HELPER_SCRIPT,
    HELPER_UNIT,
    PPD_IFACE,
    PPD_NAME,
    PPD_PATH,
)
from .util import log, read_first, read_text, run, to_number

CPU_ROOT = Path("/sys/devices/system/cpu")
POWER_SUPPLY_ROOT = Path("/sys/class/power_supply")
DRM_ROOT = Path("/sys/class/drm")
DMI_ROOT = Path("/sys/class/dmi/id")
PLATFORM_ROOT = Path("/sys/firmware/acpi")
AC_SUPPLY_TYPES = {
    "Mains",
    "USB",
    "USB_ACA",
    "USB_CDP",
    "USB_DCP",
    "USB_PD",
    "USB_PD_DRP",
    "USB_TYPE_C",
}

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


def cpu_policy_dirs() -> list[Path]:
    """Return unique cpufreq policy directories, with a cpu0 fallback."""
    dirs: list[Path] = []
    for pattern in ("cpufreq/policy[0-9]*", "cpu[0-9]*/cpufreq"):
        found = sorted(CPU_ROOT.glob(pattern))
        if found:
            dirs = found
            break
    unique: list[Path] = []
    seen: set[str] = set()
    for path in dirs:
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def cpu_attr_values(name: str) -> list[str]:
    values: list[str] = []
    for path in cpu_policy_dirs():
        value = read_text(path / name)
        if value:
            values.append(value)
    if values:
        return values
    fallback = read_first(
        [
            str(CPU_ROOT / "cpu0" / "cpufreq" / name),
            str(CPU_ROOT / "cpufreq" / "policy0" / name),
        ]
    )
    return [fallback] if fallback else []


def cpu_attr(name: str) -> str:
    values = cpu_attr_values(name)
    return values[0] if values else ""


def cpu_policy_snapshots() -> list[dict]:
    """Return per-policy governor/EPP/frequency data for hybrid CPUs."""
    snapshots: list[dict] = []
    for path in cpu_policy_dirs():
        max_freq = to_number(read_text(path / "scaling_max_freq"))
        hw_max = to_number(read_text(path / "cpuinfo_max_freq"))
        snapshots.append(
            {
                "policy": path.name,
                "governor": read_text(path / "scaling_governor"),
                "epp": read_text(path / "energy_performance_preference"),
                "epp_preferences": read_text(
                    path / "energy_performance_available_preferences"
                ).split(),
                "governors": read_text(path / "scaling_available_governors").split(),
                "max_freq_mhz": max_freq / 1000.0 if max_freq is not None else None,
                "hw_max_freq_mhz": hw_max / 1000.0 if hw_max is not None else None,
            }
        )
    if snapshots:
        return snapshots

    # Older kernels may expose only cpu0/cpufreq or policy0/cpufreq.
    fallback = CPU_ROOT / "cpu0" / "cpufreq"
    if not fallback.is_dir():
        fallback = CPU_ROOT / "cpufreq" / "policy0"
    if fallback.is_dir():
        max_freq = to_number(read_text(fallback / "scaling_max_freq"))
        hw_max = to_number(read_text(fallback / "cpuinfo_max_freq"))
        snapshots.append(
            {
                "policy": "policy0",
                "governor": read_text(fallback / "scaling_governor"),
                "epp": read_text(fallback / "energy_performance_preference"),
                "epp_preferences": read_text(
                    fallback / "energy_performance_available_preferences"
                ).split(),
                "governors": read_text(
                    fallback / "scaling_available_governors"
                ).split(),
                "max_freq_mhz": max_freq / 1000.0 if max_freq is not None else None,
                "hw_max_freq_mhz": hw_max / 1000.0 if hw_max is not None else None,
            }
        )
    return snapshots


def governor() -> str:
    return cpu_attr("scaling_governor")


def governors() -> list[str]:
    values: list[str] = []
    for snapshot in cpu_policy_snapshots():
        value = snapshot["governor"]
        if value and value not in values:
            values.append(value)
    return values or ([governor()] if governor() else [])


def epp() -> str:
    return cpu_attr("energy_performance_preference")


def epps() -> list[str]:
    values: list[str] = []
    for snapshot in cpu_policy_snapshots():
        value = snapshot["epp"]
        if value and value not in values:
            values.append(value)
    return values or ([epp()] if epp() else [])


def cpu_max_freq() -> float | None:
    value = to_number(cpu_attr("scaling_max_freq"))
    return value / 1000.0 if value is not None else None


def cpu_max_freqs() -> list[float]:
    values: list[float] = []
    for snapshot in cpu_policy_snapshots():
        value = snapshot["max_freq_mhz"]
        if value is not None:
            values.append(value)
    return values


def cpu_hw_max_freq() -> float | None:
    value = to_number(cpu_attr("cpuinfo_max_freq"))
    return value / 1000.0 if value is not None else None


def cpu_hw_max_freqs() -> list[float]:
    values: list[float] = []
    for snapshot in cpu_policy_snapshots():
        value = snapshot["hw_max_freq_mhz"]
        if value is not None:
            values.append(value)
    return values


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
    lists = [
        snapshot["governors"]
        for snapshot in cpu_policy_snapshots()
        if snapshot["governors"]
    ]
    if not lists:
        return cpu_attr("scaling_available_governors").split()
    return [item for item in lists[0] if all(item in other for other in lists[1:])]


def epp_supported() -> bool:
    return any(snapshot["epp"] for snapshot in cpu_policy_snapshots()) or bool(
        cpu_attr("energy_performance_preference")
    )


def available_epp() -> list[str]:
    lists = [
        snapshot["epp_preferences"]
        for snapshot in cpu_policy_snapshots()
        if snapshot["epp_preferences"]
    ]
    if not lists:
        return cpu_attr("energy_performance_available_preferences").split()
    return [item for item in lists[0] if all(item in other for other in lists[1:])]


def epp_supports(value: str) -> bool:
    prefs = available_epp()
    return value in prefs if prefs else epp_supported()


def governors_ok(expected: str) -> bool:
    values = [snapshot["governor"] for snapshot in cpu_policy_snapshots()]
    values = [value for value in values if value]
    return bool(values) and all(value == expected for value in values)


def epp_mismatches(expected: str) -> list[str]:
    mismatches: list[str] = []
    for snapshot in cpu_policy_snapshots():
        value = snapshot["epp"]
        if not value:
            continue
        prefs = snapshot["epp_preferences"]
        if prefs and expected not in prefs:
            continue
        if value != expected and value not in mismatches:
            mismatches.append(value)
    return mismatches


def cpu_profiles() -> list[str]:
    """Return the CPU profiles this machine and the installed helper support."""
    helper = helper_status()
    if helper == "absent":
        return []
    governors = available_governors()
    if not governors:
        governors = [governor()] if governor() else []
    policies = cpu_policy_snapshots()
    if policies:
        # A profile is safe to advertise only when every policy exposes the
        # governor it needs; otherwise the helper would apply it partially.
        governors = [
            item
            for item in governors
            if all(
                not snapshot["governors"] or item in snapshot["governors"]
                for snapshot in policies
            )
        ]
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
    policies = cpu_policy_snapshots()
    return {
        "vendor": cpu_vendor(),
        "model": cpu_model(),
        "driver": cpufreq_driver(),
        "governor": governor(),
        "governors": governors(),
        "epp": epp(),
        "epps": epps(),
        "epp_supported": epp_supported(),
        "epp_preferences": available_epp(),
        "governors_available": available_governors(),
        "policies": policies,
        "profiles": cpu_profiles(),
        "helper": helper,
        "helper_version": caps.get("version", 0),
        "cool_pct_supported": bool(caps.get("cool_pct")),
    }


def _mib(value: str) -> float | None:
    number = to_number(value)
    return number / (1024 * 1024) if number is not None else None


def _gpu_role(vendor: str, driver: str, vram_mib: float | None, lmem_mib: float | None) -> str:
    if vendor == "nvidia":
        return "discrete"
    if vendor == "intel":
        if lmem_mib is not None and lmem_mib > 0:
            return "discrete"
        if driver == "xe" and vram_mib is not None and vram_mib >= 1024:
            return "discrete"
        return "integrated"
    if vendor == "amd":
        if vram_mib is not None and vram_mib < 1024:
            return "integrated"
        return "discrete"
    return "unknown"


def drm_cards() -> list[dict]:
    cards: list[dict] = []
    for card in glob.glob(str(DRM_ROOT / "card[0-9]*")):
        if not re.fullmatch(r"card\d+", os.path.basename(card)):
            continue
        device = Path(card) / "device"
        vendor_id = read_text(device / "vendor")
        vendor = {
            "0x1002": "amd",
            "0x10de": "nvidia",
            "0x8086": "intel",
        }.get(vendor_id, "other")
        driver = os.path.basename(os.path.realpath(device / "driver"))
        vram_mib = _mib(read_text(device / "mem_info_vram_total"))
        lmem_mib = _mib(read_text(device / "lmem_total_bytes"))
        role = _gpu_role(vendor, driver, vram_mib, lmem_mib)
        uevent = read_text(device / "uevent")
        match = re.search(r"^PCI_ID=([0-9A-Fa-f:]+)$", uevent, re.M)
        cards.append(
            {
                "card": os.path.basename(card),
                "vendor_id": vendor_id,
                "vendor": vendor,
                "driver": driver,
                "role": role,
                "integrated": role == "integrated",
                "boot_vga": read_text(device / "boot_vga") == "1",
                "runtime_status": read_text(device / "power/runtime_status"),
                "pci_id": match.group(1) if match else "",
                "product_name": read_text(device / "product_name"),
                "vram_total_mib": vram_mib,
                "lmem_total_mib": lmem_mib,
            }
        )
    return cards


def gpu_capabilities() -> dict:
    cards = drm_cards()
    vendors = []
    for card in cards:
        if card["vendor"] not in vendors:
            vendors.append(card["vendor"])
    integrated = [card for card in cards if card["role"] == "integrated"]
    discrete = [card for card in cards if card["role"] == "discrete"]
    nvidia_smi = shutil.which("nvidia-smi") is not None
    return {
        "vendors": vendors,
        "cards": cards,
        "integrated": integrated,
        "discrete": discrete,
        "has_integrated": bool(integrated),
        "has_discrete": bool(discrete),
        "nvidia_smi": nvidia_smi,
        "nvidia_driver": Path("/proc/driver/nvidia/version").is_file(),
        "nvml": bool(glob.glob("/usr/lib*/libnvidia-ml.so*")),
        "amdgpu": "amd" in vendors,
        "intel": "intel" in vendors,
        "asusctl": shutil.which("asusctl") is not None,
        "supergfxctl": shutil.which("supergfxctl") is not None,
    }


def dmi_info() -> dict:
    return {
        "vendor": read_text(DMI_ROOT / "sys_vendor"),
        "product": read_text(DMI_ROOT / "product_name"),
        "version": read_text(DMI_ROOT / "product_version"),
        "board": read_text(DMI_ROOT / "board_name"),
        "bios": read_text(DMI_ROOT / "bios_version"),
    }


def kernel_info() -> dict:
    return {
        "release": os.uname().release,
        "cmdline": read_text("/proc/cmdline"),
    }


def platform_profile_info() -> dict:
    return {
        "profile": read_text(PLATFORM_ROOT / "platform_profile"),
        "choices": read_text(PLATFORM_ROOT / "platform_profile_choices").split(),
    }


def module_loaded(name: str) -> bool:
    return (Path("/sys/module") / name).is_dir()


def power_management_info() -> dict:
    units = {
        "ppd": "power-profiles-daemon.service",
        "tlp": "tlp.service",
        "tuned": "tuned.service",
        "auto_cpufreq": "auto-cpufreq.service",
        "system76_power": "system76-power.service",
    }
    info = {}
    for key, unit in units.items():
        proc = run(["systemctl", "is-active", unit], 2.0)
        info[key] = proc.returncode == 0 and proc.stdout.strip() == "active"
    return info


def system_capabilities() -> dict:
    return {
        "cpu": cpu_capabilities(),
        "gpu": gpu_capabilities(),
        "platform": dmi_info(),
        "kernel": kernel_info(),
        "platform_profile": platform_profile_info(),
        "tools": {
            "gamemode": shutil.which("gamemoded") is not None,
            "ppd": shutil.which("powerprofilesctl") is not None,
            "sensors": shutil.which("sensors") is not None,
            "mangohud": shutil.which("mangohud") is not None,
            "sched_ext": Path("/sys/kernel/sched_ext/state").is_file(),
            "scx_lavd": shutil.which("scx_lavd") is not None,
            "tlp": shutil.which("tlp-stat") is not None,
            "tuned": shutil.which("tuned-adm") is not None,
            "auto_cpufreq": shutil.which("auto-cpufreq") is not None,
            "system76_power": shutil.which("system76-power") is not None,
            "framework_tool": shutil.which("framework_tool") is not None,
            "legion_laptop": module_loaded("legion_laptop"),
            "msi_ec": module_loaded("msi_ec"),
            "hp_wmi": module_loaded("hp_wmi"),
            "dell_smm_hwmon": module_loaded("dell_smm_hwmon"),
            "tuxedo_io": module_loaded("tuxedo_io"),
        },
    }


def cool_max_ok(pct: int = COOL_MAX_PCT) -> bool:
    checked = 0
    for snapshot in cpu_policy_snapshots():
        current = snapshot["max_freq_mhz"]
        hw_max = snapshot["hw_max_freq_mhz"]
        if current is None:
            continue
        if hw_max is None:
            return False
        checked += 1
        if current > hw_max * pct / 100.0 + 1.0:
            return False
    return checked > 0


def power_supply_summary() -> list[dict]:
    supplies: list[dict] = []
    for entry in sorted(POWER_SUPPLY_ROOT.glob("*")):
        kind = read_text(entry / "type")
        if not kind:
            continue
        supplies.append(
            {
                "name": entry.name,
                "type": kind,
                "online": read_text(entry / "online"),
                "present": read_text(entry / "present"),
                "status": read_text(entry / "status"),
            }
        )
    return supplies


def on_battery() -> bool:
    ac_online = False
    battery_present = False
    for supply in power_supply_summary():
        kind = supply["type"]
        if kind == "Battery":
            if supply["present"] not in ("0", "false"):
                battery_present = True
        elif kind in AC_SUPPLY_TYPES or kind.startswith("USB"):
            if supply["online"] == "1":
                ac_online = True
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


def gpu_helper_available() -> bool:
    return (
        HELPER_GPU_SCRIPT.is_file()
        and os.access(HELPER_GPU_SCRIPT, os.X_OK)
        and HELPER_GPU_UNIT.is_file()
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


def helper_restore_governors() -> list[str]:
    if not profile_helper_available():
        return []
    value = helper_capabilities().get("restore_governors")
    return [str(item) for item in value] if isinstance(value, list) else []


def helper_restore_epp_available() -> bool:
    if not profile_helper_available():
        return False
    return bool(helper_capabilities().get("restore_epp"))


def gpu_power_info() -> dict:
    proc = run(["nvidia-smi", "-q", "-d", "POWER"], 3.0)
    if proc.returncode != 0:
        return {}
    values: dict[str, float] = {}
    labels = {
        "Current Power Limit": "current_w",
        "Default Power Limit": "default_w",
        "Min Power Limit": "min_w",
        "Max Power Limit": "max_w",
    }
    for line in proc.stdout.splitlines():
        label, separator, raw = line.partition(":")
        if not separator:
            continue
        key = labels.get(label.strip())
        if key is None:
            continue
        value = raw.strip().split()[0] if raw.strip() else ""
        number = to_number(value)
        if number is not None:
            values[key] = number
    return values


def gpu_compute_processes() -> list[dict]:
    proc = run(
        [
            "nvidia-smi",
            "--query-compute-apps=pid,process_name,used_memory",
            "--format=csv,noheader,nounits",
        ],
        2.0,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    processes = []
    for line in proc.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 2 or parts[0] in ("", "N/A"):
            continue
        processes.append(
            {
                "pid": parts[0],
                "name": parts[1],
                "memory": parts[2] if len(parts) > 2 else "",
            }
        )
    return processes
