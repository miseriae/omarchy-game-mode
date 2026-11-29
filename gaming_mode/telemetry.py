# SPDX-License-Identifier: MIT
from __future__ import annotations
import ctypes
import glob
import json
import os
import re
import time
from pathlib import Path
from .constants import THROTTLE_BITS
from .hardware import drm_cards
from .util import read_text, run, to_number

class _NvmlUtilization(ctypes.Structure):
    _fields_ = [
        ("gpu", ctypes.c_uint),
        ("memory", ctypes.c_uint),
    ]


_nvml_lib = None
_nvml_handle: int | None = None
_nvml_unavailable = False

def nvidia_utilization_nvml() -> float | None:
    """Read NVIDIA utilization through NVML without spawning nvidia-smi."""
    global _nvml_lib, _nvml_handle, _nvml_unavailable
    if _nvml_unavailable:
        return None
    try:
        if _nvml_handle is None:
            lib = ctypes.CDLL("libnvidia-ml.so.1")
            lib.nvmlInit_v2.restype = ctypes.c_int
            if lib.nvmlInit_v2() != 0:
                _nvml_unavailable = True
                return None
            count = ctypes.c_uint()
            lib.nvmlDeviceGetCount_v2.argtypes = [ctypes.POINTER(ctypes.c_uint)]
            lib.nvmlDeviceGetCount_v2.restype = ctypes.c_int
            if lib.nvmlDeviceGetCount_v2(ctypes.byref(count)) != 0 or count.value < 1:
                _nvml_unavailable = True
                return None
            handle = ctypes.c_void_p()
            lib.nvmlDeviceGetHandleByIndex_v2.argtypes = [
                ctypes.c_uint,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            lib.nvmlDeviceGetHandleByIndex_v2.restype = ctypes.c_int
            if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0:
                _nvml_unavailable = True
                return None
            lib.nvmlDeviceGetUtilizationRates.argtypes = [
                ctypes.c_void_p,
                ctypes.POINTER(_NvmlUtilization),
            ]
            lib.nvmlDeviceGetUtilizationRates.restype = ctypes.c_int
            _nvml_lib = lib
            _nvml_handle = handle.value
        util = _NvmlUtilization()
        if _nvml_lib.nvmlDeviceGetUtilizationRates(
            ctypes.c_void_p(_nvml_handle), ctypes.byref(util)
        ) != 0:
            return None
        return float(util.gpu)
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        _nvml_unavailable = True
        return None


def gpu_busy_percent() -> float | None:
    """Read only GPU utilization; the guard runs every few seconds.

    Keep this path deliberately small: NVML when available, then a direct
    sysfs read for AMD/Intel. The full thermal snapshot is for the panel, not
    the guard.
    """
    value = nvidia_utilization_nvml()
    if value is not None:
        return value

    proc = run(
        [
            "nvidia-smi",
            "--query-gpu=utilization.gpu",
            "--format=csv,noheader,nounits",
        ],
        1.5,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        first = proc.stdout.strip().splitlines()
        value = to_number(first[0]) if first else None
        if value is not None:
            return value

    best: tuple[float, float] | None = None
    for card in glob.glob("/sys/class/drm/card[0-9]*"):
        if not re.fullmatch(r"card\d+", os.path.basename(card)):
            continue
        device = os.path.join(card, "device")
        if read_text(os.path.join(device, "vendor")) not in ("0x1002", "0x8086"):
            continue
        value = to_number(read_text(os.path.join(device, "gpu_busy_percent")))
        if value is None:
            continue
        vram = to_number(read_text(os.path.join(device, "mem_info_vram_total"))) or 0
        if best is None or vram >= best[0]:
            best = (vram, value)
    return best[1] if best else None


def _sensor_value(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text)
    if not match:
        return None
    return to_number(match.group(1))


def _median_power_w(path: str | Path, samples: int = 5, delay: float = 0.04) -> float | None:
    """Return a median SoC power sample in watts.

    The amdgpu hwmon ``power1_input`` value is instantaneous and occasionally
    reports a low glitch. A short median is stable enough for the panel and
    still reflects the current load.
    """
    values: list[float] = []
    for _ in range(samples):
        value = to_number(read_text(path))
        if value is not None:
            values.append(value / 1_000_000.0)
        time.sleep(delay)
    if not values:
        return None
    values.sort()
    return values[len(values) // 2]


def _hwmon_temp_c(path: str) -> float | None:
    value = to_number(read_text(path))
    return value / 1000.0 if value is not None else None


def _hwmon_power_w(path: str) -> float | None:
    value = to_number(read_text(path))
    return value / 1_000_000.0 if value is not None else None


def _card_snapshot(card: dict) -> dict:
    device = Path("/sys/class/drm") / card["card"] / "device"
    snapshot = {
        "name": "",
        "vendor": card["vendor"],
        "source": card["driver"] or card["vendor"],
        "integrated": False,
        "util_percent": to_number(read_text(device / "gpu_busy_percent")),
        "power_w": None,
        "clock_mhz": None,
        "temp_c": None,
        "edge_c": None,
        "junction_c": None,
        "memory_used_mib": None,
        "memory_total_mib": card.get("vram_total_mib"),
        "throttle_hex": "0x0",
        "throttle": [],
    }

    uevent = read_text(device / "uevent")
    pci_id = ""
    match = re.search(r"^PCI_ID=([0-9A-Fa-f:]+)$", uevent, re.M)
    if match:
        pci_id = match.group(1)
    product = read_text(device / "product_name")
    if product:
        snapshot["name"] = product
    elif card["vendor"] == "amd":
        snapshot["name"] = "AMD GPU" + (f" {pci_id}" if pci_id else "")
    elif card["vendor"] == "intel":
        snapshot["name"] = "Intel GPU" + (f" {pci_id}" if pci_id else "")
    else:
        snapshot["name"] = (card["driver"] or card["vendor"]).title() + " GPU"

    vram_total = card.get("vram_total_mib")
    if card["vendor"] == "intel":
        snapshot["integrated"] = True
    elif vram_total is not None:
        snapshot["integrated"] = vram_total < 1024

    used = to_number(read_text(device / "mem_info_vram_used"))
    if used is not None:
        snapshot["memory_used_mib"] = used / (1024 * 1024)

    for hwmon in glob.glob(os.path.join(device, "hwmon", "hwmon*")):
        if read_text(os.path.join(hwmon, "name")) not in ("amdgpu", "i915", "xe"):
            continue
        edge = _hwmon_temp_c(os.path.join(hwmon, "temp1_input"))
        junction = _hwmon_temp_c(os.path.join(hwmon, "temp2_input"))
        memory = _hwmon_temp_c(os.path.join(hwmon, "temp3_input"))
        snapshot["edge_c"] = edge
        snapshot["junction_c"] = max(
            [value for value in (junction, memory) if value is not None],
            default=None,
        )
        temperatures = [
            value
            for value in (edge, junction, memory)
            if value is not None
        ]
        if temperatures:
            snapshot["temp_c"] = max(temperatures)
        average = _hwmon_power_w(os.path.join(hwmon, "power1_average"))
        snapshot["power_w"] = (
            average
            if average is not None
            else _median_power_w(os.path.join(hwmon, "power1_input"))
        )
        frequency = to_number(read_text(os.path.join(hwmon, "freq1_input")))
        if frequency is not None:
            snapshot["clock_mhz"] = frequency / 1_000_000.0
        break

    if snapshot["clock_mhz"] is None:
        for path in (
            device / "gt_cur_freq_mhz",
            device / "tile0" / "gt0" / "freq0" / "cur_freq",
        ):
            value = to_number(read_text(path))
            if value is not None:
                snapshot["clock_mhz"] = value
                break

    return snapshot


def _cpu_hwmon_snapshot() -> dict:
    for hwmon in glob.glob("/sys/class/hwmon/hwmon*"):
        if read_text(os.path.join(hwmon, "name")) not in (
            "k10temp",
            "zenpower",
            "coretemp",
            "cpu_thermal",
        ):
            continue
        values: dict[str, float] = {}
        for sensor in glob.glob(os.path.join(hwmon, "temp*_input")):
            match = re.fullmatch(r"temp(\d+)_input", os.path.basename(sensor))
            if not match:
                continue
            value = _hwmon_temp_c(sensor)
            if value is None:
                continue
            label = read_text(os.path.join(hwmon, f"temp{match.group(1)}_label"))
            values[label or f"temp{match.group(1)}"] = value
        if not values:
            continue
        package = (
            values.get("Tctl")
            or values.get("Package id 0")
            or values.get("Package")
            or values.get("temp1")
        )
        return {
            "tctl_c": values.get("Tctl"),
            "package_c": package,
            "tccd1_c": values.get("Tccd1"),
            "tccd2_c": values.get("Tccd2"),
        }
    return {}


def thermal_snapshot() -> dict:
    out: dict = {}

    proc = run(
        [
            "nvidia-smi",
            "--query-gpu=name,utilization.gpu,power.draw,clocks.sm,temperature.gpu,"
            "memory.used,memory.total,clocks_throttle_reasons.active",
            "--format=csv,noheader,nounits",
        ],
        2.0,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        parts = [part.strip() for part in proc.stdout.strip().splitlines()[0].split(",")]
        if len(parts) >= 8:
            try:
                throttle_hex = int(parts[7], 16)
            except ValueError:
                throttle_hex = 0
            out["gpu"] = {
                "name": parts[0],
                "vendor": "nvidia",
                "source": "nvidia-smi",
                "integrated": False,
                "util_percent": to_number(parts[1]),
                "power_w": to_number(parts[2]),
                "clock_mhz": to_number(parts[3]),
                "temp_c": to_number(parts[4]),
                "memory_used_mib": to_number(parts[5]),
                "memory_total_mib": to_number(parts[6]),
                "throttle_hex": parts[7],
                "throttle": decode_throttle(throttle_hex),
            }

    cards = drm_cards()
    card_snapshots = [_card_snapshot(card) for card in cards]

    # AMD APU telemetry is separate from the dGPU the game renders on. The
    # amdgpu power1_input on an APU is SoC PPT including the CPU, so it must
    # stay labelled SoC, never "iGPU power".
    amd_cards = [
        snapshot
        for snapshot in card_snapshots
        if snapshot["vendor"] == "amd"
    ]
    integrated = [
        snapshot
        for snapshot in amd_cards
        if snapshot["integrated"]
    ]
    apu = min(
        integrated or amd_cards,
        key=lambda snapshot: snapshot.get("memory_total_mib") or 0,
        default=None,
    )
    if apu and apu.get("integrated"):
        out["igpu_busy_percent"] = apu.get("util_percent")
        out["igpu_sclk_mhz"] = apu.get("clock_mhz")
        out["soc_ppt_w"] = apu.get("power_w")
        out["soc_edge_c"] = apu.get("edge_c")

    if "gpu" not in out:
        usable = [
            snapshot
            for snapshot in card_snapshots
            if any(
                snapshot.get(key) is not None
                for key in ("util_percent", "temp_c", "power_w", "clock_mhz")
            )
        ]
        # Prefer the discrete card with the most VRAM; on an APU-only system
        # this falls back to the integrated GPU. A DRM card with no readable
        # telemetry is not presented as a GPU reading.
        if usable:
            out["gpu"] = max(
                usable,
                key=lambda snapshot: (
                    not snapshot.get("integrated", False),
                    snapshot.get("memory_total_mib") or 0,
                ),
            )

    out["gpus"] = card_snapshots

    proc = run(["sensors"], 2.0)
    if proc.returncode == 0 and proc.stdout.strip():
        text = proc.stdout
        out["cpu"] = {
            "tctl_c": _sensor_value(r"Tctl:\s+\+?([0-9.]+)\s*°C", text),
            "package_c": _sensor_value(r"Package id 0:\s+\+?([0-9.]+)\s*°C", text),
            "tccd1_c": _sensor_value(r"Tccd1:\s+\+?([0-9.]+)\s*°C", text),
            "tccd2_c": _sensor_value(r"Tccd2:\s+\+?([0-9.]+)\s*°C", text),
        }
        out["fans"] = {
            "cpu_rpm": _sensor_value(r"cpu_fan:\s+([0-9]+)\s*RPM", text),
            "gpu_rpm": _sensor_value(r"gpu_fan:\s+([0-9]+)\s*RPM", text),
        }

    cpu = out.get("cpu") or {}
    if not any(cpu.values()):
        fallback_cpu = _cpu_hwmon_snapshot()
        if fallback_cpu:
            out["cpu"] = fallback_cpu

    if "fans" not in out or not any((out.get("fans") or {}).values()):
        fans: dict[str, float] = {}
        for hwmon in glob.glob("/sys/class/hwmon/hwmon*"):
            name = read_text(os.path.join(hwmon, "name"))
            value = to_number(read_text(os.path.join(hwmon, "fan1_input")))
            if value is None:
                continue
            if name == "amdgpu":
                fans.setdefault("gpu_rpm", value)
            elif name in ("asus", "nct6775", "it87", "thinkpad", "dell_smm"):
                fans.setdefault("cpu_rpm", value)
        if fans:
            out["fans"] = fans

    proc = run(["hyprctl", "clients", "-j"], 1.5)
    window = None
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            clients = json.loads(proc.stdout)
            if isinstance(clients, list):
                fullscreen = [
                    client
                    for client in clients
                    if isinstance(client, dict)
                    and (client.get("fullscreen") == 2 or client.get("fullscreenClient") == 2)
                ]
                if fullscreen:
                    window = fullscreen[0]
        except ValueError:
            pass

    if window:
        out["window"] = {
            "class": str(window.get("class", "")),
            "title": str(window.get("title", "")),
            "fullscreen": window.get("fullscreen", 0),
            "monitor": window.get("monitor", ""),
        }

    return out


def decode_throttle(value: int) -> list[str]:
    return [name for bit, name in THROTTLE_BITS if value & bit]


def hypr_monitors() -> list[dict]:
    proc = run(["hyprctl", "monitors", "-j"], 1.5)
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return []
    return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
