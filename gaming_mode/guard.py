# SPDX-License-Identifier: MIT
from __future__ import annotations
import argparse
import time
from .constants import COOL_EPP, DESIRED_GOVERNOR, SAFE_EPP
from .config import load_config
from .hardware import cool_max_ok, cpu_profiles, epp, epp_supported, epp_supports, governor, helper_status
from .lifecycle import _set_cpu_profile
from .profiles import (
    _repair_cpu_profile,
    cpu_pressure_some,
    guard_decision,
)
from .state import load_state
from .telemetry import gpu_busy_percent
from .util import log

def cmd_guard(args: argparse.Namespace) -> int:
    config = load_config()
    if not config["adaptive_cool"]:
        return 0
    if "cool" not in cpu_profiles():
        log().info("adaptive COOL guard: COOL profile is unavailable")
        return 0

    delay = int(config["auto_cool_delay_s"])
    if delay > 0:
        time.sleep(delay)

    cool_streak = 0
    safe_streak = 0
    log().info("adaptive COOL guard started")
    while True:
        state = load_state()
        if not state.get("active"):
            log().info("adaptive COOL guard: game mode off")
            return 0

        profile = state.get("cpu_profile", "auto")
        if profile not in ("auto", "cool"):
            log().info("adaptive COOL guard: profile %s is not guard-managed", profile)
            return 0

        cool_pct = state.get("cool_max_pct") or config["cool_max_pct"]
        expected_epp = COOL_EPP if profile == "cool" else SAFE_EPP
        drift = (
            governor() != DESIRED_GOVERNOR
            or (
                epp_supported()
                and epp_supports(expected_epp)
                and epp() != expected_epp
            )
            or (profile == "cool" and not cool_max_ok(cool_pct))
        )
        if drift:
            ok, error = _repair_cpu_profile(profile)
            if ok:
                log().info(
                    "adaptive COOL: repaired %s profile drift", profile
                )
            else:
                log().warning("adaptive COOL: could not repair profile drift: %s", error)
            time.sleep(10)
            continue

        pressure = cpu_pressure_some()
        util = gpu_busy_percent()

        if pressure is None or util is None:
            cool_streak = 0
            safe_streak = 0
            time.sleep(10)
            continue

        decision = guard_decision(pressure, util, config)
        if decision == "cool":
            cool_streak += 1
            safe_streak = 0
        elif decision == "safe":
            safe_streak += 1
            cool_streak = 0
        else:
            cool_streak = 0
            safe_streak = 0

        # Three 10 s samples provide a 30 s dwell, so a transient shader/load
        # spike cannot flip the profile. CPU pressure is the primary signal;
        # low GPU utilization (loading, alt-tab) also restores safe.
        if cool_streak >= 3 and profile == "auto":
            rc = _set_cpu_profile("cool", False, automatic=True)
            if rc == 0:
                log().info(
                    "adaptive COOL: pressure %.1f%%, GPU %s%% -> COOL",
                    pressure,
                    util,
                )
            else:
                log().warning("adaptive COOL switch failed (rc=%s)", rc)
            cool_streak = 0
        elif safe_streak >= 3 and profile == "cool":
            rc = _set_cpu_profile("auto", False, automatic=True)
            if rc == 0:
                log().info(
                    "adaptive COOL: pressure %.1f%%, GPU %s%% -> safe",
                    pressure,
                    util,
                )
            else:
                log().warning("adaptive safe switch failed (rc=%s)", rc)
            safe_streak = 0

        time.sleep(10)
