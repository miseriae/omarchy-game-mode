# SPDX-License-Identifier: MIT
from __future__ import annotations

import re
from pathlib import Path

from . import APP, VERSION

PPD_NAME = "net.hadess.PowerProfiles"
PPD_PATH = "/net/hadess/PowerProfiles"
PPD_IFACE = "net.hadess.PowerProfiles"

DESIRED_GOVERNOR = "powersave"
SAFE_EPP = "balance_performance"
COOL_EPP = "power"
COOL_MAX_PCT = 80
COOL_MAX_PCT_MIN = 50
COOL_MAX_PCT_MAX = 95
RESTORE_GOVERNORS = ("powersave", "schedutil", "ondemand", "conservative", "performance")
RESTORE_EPP = ("default", "balance_power", "balance_performance", "power", "performance")
CPU_PROFILES = ("auto", "cool", "max")
CONFIG_DEFAULTS = {
    "default_cpu_profile": "safe",
    "auto_cool_delay_s": 0,
    "adaptive_cool": False,
    "cpu_pressure_max": 10,
    "gpu_busy_min": 50,
    "gpu_source": "auto",
    "cool_max_pct": COOL_MAX_PCT,
}
AUTO_COOL_UNIT = "gaming-mode-autocool"
GUARD_UNIT = "gaming-mode-guard.service"
VALID_REASONS_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")

HELPER_SCRIPT = Path("/usr/local/lib/gaming-mode/set-governor")
HELPER_UNIT = Path("/etc/systemd/system/gaming-mode-governor@.service")
HELPER_PROFILE_SCRIPT = Path("/usr/local/lib/gaming-mode/set-cpu-profile")
HELPER_PROFILE_UNIT = Path("/etc/systemd/system/gaming-mode-cpu-profile@.service")
HELPER_RULE = Path("/etc/polkit-1/rules.d/49-gaming-mode-governor.rules")
HELPER_GPU_SCRIPT = Path("/usr/local/lib/gaming-mode/set-gpu-power")
HELPER_GPU_UNIT = Path("/etc/systemd/system/gaming-mode-gpu-power@.service")

THROTTLE_BITS = (
    (0x0001, "GPU idle"),
    (0x0002, "application clocks"),
    (0x0004, "SW power cap"),
    (0x0008, "HW slowdown"),
    (0x0010, "sync boost"),
    (0x0020, "SW thermal"),
    (0x0040, "HW thermal"),
    (0x0080, "HW power brake"),
    (0x0100, "display clock"),
    (0x0200, "board limit"),
    (0x0400, "reliability"),
)

__all__ = [
    "APP",
    "VERSION",
    "PPD_NAME",
    "PPD_PATH",
    "PPD_IFACE",
    "DESIRED_GOVERNOR",
    "SAFE_EPP",
    "COOL_EPP",
    "COOL_MAX_PCT",
    "COOL_MAX_PCT_MIN",
    "COOL_MAX_PCT_MAX",
    "RESTORE_GOVERNORS",
    "RESTORE_EPP",
    "CPU_PROFILES",
    "CONFIG_DEFAULTS",
    "AUTO_COOL_UNIT",
    "GUARD_UNIT",
    "VALID_REASONS_RE",
    "HELPER_SCRIPT",
    "HELPER_UNIT",
    "HELPER_PROFILE_SCRIPT",
    "HELPER_PROFILE_UNIT",
    "HELPER_RULE",
    "HELPER_GPU_SCRIPT",
    "HELPER_GPU_UNIT",
    "THROTTLE_BITS",
]
