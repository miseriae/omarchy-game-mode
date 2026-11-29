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
from .hardware import DRM_ROOT, drm_cards
from .util import read_text, run, to_number

HWMON_ROOT = Path("/sys/class/hwmon")
CPU_FAN_DRIVERS = {
    "acer",
    "asus",
    "asus_ec_sensors",
    "cros_ec",
    "dell_smm",
    "gigabyte",
    "hp",
    "it87",
    "msi",
    "nct6775",
    "system76",
    "thinkpad",
    "tuxedo",
}

class _NvmlUtilization(ctypes.Structure):
    _fields_ = [
        ("gpu", ctypes.c_uint),
        ("memory", ctypes.c_uint),
    ]


class _NvmlMemory(ctypes.Structure):
    _fields_ = [
        ("total", ctypes.c_ulonglong),
        ("free", ctypes.c_ulonglong),
        ("used", ctypes.c_ulonglong),
    ]


_nvml_lib = None
_nvml_handles: list[int] | None = None
_nvml_unavailable = False


def _nvml_ready() -> bool:
    global _nvml_lib, _nvml_handles, _nvml_unavailable
    if _nvml_unavailable:
        return False
    if _nvml_handles is not None:
        return True
    try:
        lib = ctypes.CDLL("libnvidia-ml.so.1")
        init = getattr(lib, "nvmlInit_v2", None) or lib.nvmlInit
        init.restype = ctypes.c_int
        if init() != 0:
            _nvml_unavailable = True
            return False

        count = ctypes.c_uint()
        get_count = getattr(lib, "nvmlDeviceGetCount_v2", None) or lib.nvmlDeviceGetCount
        get_count.argtypes = [ctypes.POINTER(ctypes.c_uint)]
        get_count.restype = ctypes.c_int
        if get_count(ctypes.byref(count)) != 0 or count.value < 1:
            _nvml_unavailable = True
            return False

        get_handle = (
            getattr(lib, "nvmlDeviceGetHandleByIndex_v2", None)
            or lib.nvmlDeviceGetHandleByIndex
        )
        get_handle.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
        get_handle.restype = ctypes.c_int
        handles: list[int] = []
        for index in range(count.value):
            handle = ctypes.c_void_p()
            if get_handle(index, ctypes.byref(handle)) == 0 and handle.value:
                handles.append(handle.value)
        if not handles:
            _nvml_unavailable = True
            return False

        optional = {
            "nvmlDeviceGetUtilizationRates": [
                ctypes.c_void_p,
                ctypes.POINTER(_NvmlUtilization),
            ],
            "nvmlDeviceGetTemperature": [
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.POINTER(ctypes.c_uint),
            ],
            "nvmlDeviceGetPowerUsage": [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_uint),
            ],
            "nvmlDeviceGetClockInfo": [
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.POINTER(ctypes.c_uint),
            ],
            "nvmlDeviceGetMemoryInfo": [
                ctypes.c_void_p,
                ctypes.POINTER(_NvmlMemory),
            ],
            "nvmlDeviceGetName": [
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_uint,
            ],
            "nvmlDeviceGetCurrentClocksThrottleReasons": [
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_ulonglong),
            ],
        }
        for name, argtypes in optional.items():
            function = getattr(lib, name, None)
            if function is not None:
                function.argtypes = argtypes
                function.restype = ctypes.c_int

        _nvml_lib = lib
        _nvml_handles = handles
        return True
    except (OSError, AttributeError, TypeError, ValueError, ctypes.ArgumentError):
        _nvml_unavailable = True
        return False


def nvidia_utilization_nvml() -> float | None:
    """Read NVIDIA utilization through NVML without spawning nvidia-smi."""
    if not _nvml_ready() or not hasattr(_nvml_lib, "nvmlDeviceGetUtilizationRates"):
        return None
    values: list[float] = []
    for handle in _nvml_handles or []:
        util = _NvmlUtilization()
        if _nvml_lib.nvmlDeviceGetUtilizationRates(
            ctypes.c_void_p(handle), ctypes.byref(util)
        ) == 0:
            values.append(float(util.gpu))
    return max(values) if values else None


def nvidia_nvml_telemetry() -> dict:
    """Read a basic NVIDIA telemetry snapshot through NVML."""
    if not _nvml_ready():
        return {}

    best_handle = (_nvml_handles or [0])[0]
    best_util = -1.0
    if hasattr(_nvml_lib, "nvmlDeviceGetUtilizationRates"):
        for handle in _nvml_handles or []:
            util = _NvmlUtilization()
            if _nvml_lib.nvmlDeviceGetUtilizationRates(
                ctypes.c_void_p(handle), ctypes.byref(util)
            ) == 0 and float(util.gpu) > best_util:
                best_util = float(util.gpu)
                best_handle = handle

    handle = ctypes.c_void_p(best_handle)
    snapshot = {
        "name": "NVIDIA GPU",
        "vendor": "nvidia",
        "source": "nvml",
        "role": "discrete",
        "integrated": False,
        "boot_vga": False,
        "runtime_status": "active",
        "util_percent": best_util if best_util >= 0 else None,
        "power_w": None,
        "clock_mhz": None,
        "temp_c": None,
        "memory_used_mib": None,
        "memory_total_mib": None,
        "throttle_hex": "0x0",
        "throttle": [],
    }

    name = ctypes.create_string_buffer(96)
    if hasattr(_nvml_lib, "nvmlDeviceGetName") and _nvml_lib.nvmlDeviceGetName(
        handle, name, ctypes.sizeof(name)
    ) == 0:
        decoded = name.value.decode("utf-8", "replace").strip()
        if decoded:
            snapshot["name"] = decoded

    temperature = ctypes.c_uint()
    if hasattr(_nvml_lib, "nvmlDeviceGetTemperature") and _nvml_lib.nvmlDeviceGetTemperature(
        handle, 0, ctypes.byref(temperature)
    ) == 0:
        snapshot["temp_c"] = float(temperature.value)

    power = ctypes.c_uint()
    if hasattr(_nvml_lib, "nvmlDeviceGetPowerUsage") and _nvml_lib.nvmlDeviceGetPowerUsage(
        handle, ctypes.byref(power)
    ) == 0:
        snapshot["power_w"] = power.value / 1000.0

    clock = ctypes.c_uint()
    if hasattr(_nvml_lib, "nvmlDeviceGetClockInfo") and _nvml_lib.nvmlDeviceGetClockInfo(
        handle, 0, ctypes.byref(clock)
    ) == 0:
        snapshot["clock_mhz"] = float(clock.value)

    memory = _NvmlMemory()
    if hasattr(_nvml_lib, "nvmlDeviceGetMemoryInfo") and _nvml_lib.nvmlDeviceGetMemoryInfo(
        handle, ctypes.byref(memory)
    ) == 0:
        snapshot["memory_total_mib"] = memory.total / (1024 * 1024)
        snapshot["memory_used_mib"] = memory.used / (1024 * 1024)

    reasons = ctypes.c_ulonglong()
    if (
        hasattr(_nvml_lib, "nvmlDeviceGetCurrentClocksThrottleReasons")
        and _nvml_lib.nvmlDeviceGetCurrentClocksThrottleReasons(
            handle, ctypes.byref(reasons)
        )
        == 0
    ):
        snapshot["throttle_hex"] = hex(reasons.value)
        snapshot["throttle"] = decode_throttle(reasons.value)

    return snapshot


def _nvidia_smi_utilization() -> float | None:
    proc = run(
        [
            "nvidia-smi",
            "--query-gpu=utilization.gpu",
            "--format=csv,noheader,nounits",
        ],
        1.5,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    values = []
    for line in proc.stdout.strip().splitlines():
        value = to_number(line)
        if value is not None:
            values.append(value)
    return max(values) if values else None


def _card_utilization(card: dict) -> float | None:
    path = DRM_ROOT / card["card"] / "device" / "gpu_busy_percent"
    return to_number(read_text(path))


def gpu_busy_percent(source: str = "auto") -> float | None:
    """Return utilization for the GPU the guard should observe.

    With ``auto``, a discrete GPU is authoritative: if one exists but has no
    readable telemetry, the guard holds instead of silently switching based on
    the iGPU. Integrated-only systems still use their iGPU.
    """
    source = source if source in ("auto", "nvidia", "amd", "intel", "none") else "auto"
    if source == "none":
        return None

    cards = drm_cards()
    nvidia_cards = [card for card in cards if card["vendor"] == "nvidia"]
    nvidia_present = bool(nvidia_cards) or Path(
        "/proc/driver/nvidia/version"
    ).is_file()
    nvidia_value = None
    if source == "nvidia" or (source == "auto" and nvidia_present):
        nvidia_value = nvidia_utilization_nvml()
        if nvidia_value is None:
            nvidia_value = _nvidia_smi_utilization()

    if source in ("nvidia", "amd", "intel"):
        if source == "nvidia":
            return nvidia_value
        values = [
            value
            for card in cards
            if card["vendor"] == source
            for value in [_card_utilization(card)]
            if value is not None
        ]
        return max(values) if values else None

    discrete = [card for card in cards if card["role"] == "discrete"]
    if discrete:
        values = []
        if nvidia_value is not None:
            values.append(nvidia_value)
        for card in discrete:
            if card["vendor"] == "nvidia":
                continue
            value = _card_utilization(card)
            if value is not None:
                values.append(value)
        if values:
            return max(values)
        # A discrete GPU exists but no source is readable. Do not let iGPU
        # utilization drive the guard in this hybrid configuration.
        return None

    values = []
    if nvidia_value is not None:
        values.append(nvidia_value)
    for card in cards:
        if card["vendor"] == "nvidia":
            continue
        value = _card_utilization(card)
        if value is not None:
            values.append(value)
    return max(values) if values else None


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
    device = DRM_ROOT / card["card"] / "device"
    snapshot = {
        "name": "",
        "vendor": card["vendor"],
        "source": card["driver"] or card["vendor"],
        "role": card.get("role", "unknown"),
        "integrated": bool(card.get("integrated", False)),
        "boot_vga": bool(card.get("boot_vga", False)),
        "runtime_status": card.get("runtime_status", ""),
        "util_percent": to_number(read_text(device / "gpu_busy_percent")),
        "power_w": None,
        "clock_mhz": None,
        "temp_c": None,
        "edge_c": None,
        "junction_c": None,
        "memory_used_mib": None,
        "memory_total_mib": card.get("vram_total_mib")
        or card.get("lmem_total_mib"),
        "throttle_hex": "0x0",
        "throttle": [],
    }

    pci_id = card.get("pci_id", "")
    if card.get("product_name"):
        snapshot["name"] = card["product_name"]
    elif card["vendor"] == "amd":
        snapshot["name"] = "AMD GPU" + (f" {pci_id}" if pci_id else "")
    elif card["vendor"] == "intel":
        snapshot["name"] = "Intel GPU" + (f" {pci_id}" if pci_id else "")
    else:
        snapshot["name"] = (card["driver"] or card["vendor"]).title() + " GPU"

    used = to_number(read_text(device / "mem_info_vram_used"))
    if used is None:
        used = to_number(read_text(device / "lmem_used_bytes"))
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
    for hwmon in glob.glob(str(HWMON_ROOT / "hwmon*")):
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


def _sensor_fans(text: str) -> dict:
    fans: dict[str, float] = {}
    extras: dict[str, float] = {}
    for line in text.splitlines():
        match = re.match(r"\s*([^:]+):\s*([0-9]+)\s*RPM\s*$", line)
        if not match:
            continue
        label = match.group(1).strip().lower()
        value = float(match.group(2))
        if "gpu" in label:
            fans.setdefault("gpu_rpm", value)
        elif "cpu" in label or "fan1" in label:
            fans.setdefault("cpu_rpm", value)
        else:
            extras[label] = value
    if extras:
        fans["other"] = extras
    return fans


def _fans_from_hwmon() -> dict:
    fans: dict[str, float] = {}
    extras: dict[str, float] = {}
    for hwmon in glob.glob(str(HWMON_ROOT / "hwmon*")):
        name = read_text(os.path.join(hwmon, "name"))
        for sensor in glob.glob(os.path.join(hwmon, "fan*_input")):
            value = to_number(read_text(sensor))
            if value is None:
                continue
            label = read_text(sensor.replace("_input", "_label")).strip().lower()
            if "gpu" in label:
                fans.setdefault("gpu_rpm", value)
            elif "cpu" in label:
                fans.setdefault("cpu_rpm", value)
            elif name == "amdgpu":
                fans.setdefault("gpu_rpm", value)
            elif name in CPU_FAN_DRIVERS:
                fans.setdefault("cpu_rpm", value)
            else:
                extras[os.path.basename(os.path.dirname(sensor)) + ":" + os.path.basename(sensor)] = value
    if extras:
        fans["other"] = extras
    return fans


def _nvidia_smi_telemetry() -> dict:
    proc = run(
        [
            "nvidia-smi",
            "--query-gpu=name,utilization.gpu,power.draw,clocks.sm,temperature.gpu,"
            "memory.used,memory.total,clocks_throttle_reasons.active",
            "--format=csv,noheader,nounits",
        ],
        2.0,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return {}

    best: dict = {}
    for line in proc.stdout.strip().splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 8:
            continue
        try:
            throttle_hex = int(parts[7], 16)
        except ValueError:
            throttle_hex = 0
        snapshot = {
            "name": parts[0],
            "vendor": "nvidia",
            "source": "nvidia-smi",
            "role": "discrete",
            "integrated": False,
            "boot_vga": False,
            "runtime_status": "active",
            "util_percent": to_number(parts[1]),
            "power_w": to_number(parts[2]),
            "clock_mhz": to_number(parts[3]),
            "temp_c": to_number(parts[4]),
            "memory_used_mib": to_number(parts[5]),
            "memory_total_mib": to_number(parts[6]),
            "throttle_hex": parts[7],
            "throttle": decode_throttle(throttle_hex),
        }
        if not best or (snapshot.get("util_percent") or 0) > (
            best.get("util_percent") or 0
        ):
            best = snapshot
    return best


def thermal_snapshot() -> dict:
    out: dict = {}

    nvidia = _nvidia_smi_telemetry()
    if not nvidia:
        nvidia = nvidia_nvml_telemetry()
    if nvidia:
        out["gpu"] = nvidia

    cards = drm_cards()
    card_snapshots = [_card_snapshot(card) for card in cards]

    # AMD APU telemetry is separate from the dGPU the game renders on. The
    # amdgpu power1_input on an APU is SoC PPT including the CPU, so it must
    # stay labelled SoC, never "iGPU power".
    integrated = [
        snapshot
        for snapshot in card_snapshots
        if snapshot.get("role") == "integrated"
    ]
    apu = min(
        integrated,
        key=lambda snapshot: snapshot.get("memory_total_mib") or 0,
        default=None,
    )
    if apu:
        out["igpu_busy_percent"] = apu.get("util_percent")
        out["igpu_sclk_mhz"] = apu.get("clock_mhz")
        if apu["vendor"] == "amd":
            out["soc_ppt_w"] = apu.get("power_w")
            out["soc_edge_c"] = apu.get("edge_c")
        elif apu.get("temp_c") is not None:
            out["igpu_temp_c"] = apu.get("temp_c")

    if "gpu" not in out:
        usable = [
            snapshot
            for snapshot in card_snapshots
            if any(
                snapshot.get(key) is not None
                for key in ("util_percent", "temp_c", "power_w", "clock_mhz")
            )
        ]
        discrete_usable = [
            snapshot for snapshot in usable if snapshot.get("role") == "discrete"
        ]
        if discrete_usable:
            out["gpu"] = max(
                discrete_usable,
                key=lambda snapshot: snapshot.get("memory_total_mib") or 0,
            )
        elif usable:
            # Preserve iGPU readings for display, but make it explicit that a
            # discrete card exists without usable telemetry. The guard does
            # not use this fallback for hybrid decisions.
            out["gpu"] = max(
                usable,
                key=lambda snapshot: snapshot.get("memory_total_mib") or 0,
            )
            if any(snapshot.get("role") == "discrete" for snapshot in card_snapshots):
                out["discrete_gpu_unavailable"] = True
    if "gpu" not in out and any(
        snapshot.get("role") == "discrete" for snapshot in card_snapshots
    ):
        out["discrete_gpu_unavailable"] = True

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
        fans = _sensor_fans(text)
        if fans:
            out["fans"] = fans

    cpu = out.get("cpu") or {}
    if not any(cpu.values()):
        fallback_cpu = _cpu_hwmon_snapshot()
        if fallback_cpu:
            out["cpu"] = fallback_cpu

    if "fans" not in out or not any((out.get("fans") or {}).values()):
        fans = _fans_from_hwmon()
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
