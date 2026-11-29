# SPDX-License-Identifier: MIT
from __future__ import annotations
import re
from . import paths
from .constants import (
    AUTO_COOL_UNIT,
    COOL_MAX_PCT,
    COOL_MAX_PCT_MIN,
    COOL_MAX_PCT_MAX,
    DESIRED_GOVERNOR,
    GUARD_UNIT,
    RESTORE_EPP,
    RESTORE_GOVERNORS,
)
from .config import load_config
from .hardware import (
    epp,
    governor,
    helper_capabilities,
    helper_cool_available,
    helper_cool_pct_available,
    helper_status,
    legacy_helper_available,
    profile_helper_available,
)
from .state import load_state, locked, save_state
from .util import ipc_refresh, read_text, run, to_number

def set_governor(gov: str) -> tuple[bool, str]:
    if gov not in ("powersave", "performance"):
        return False, f"invalid governor: {gov}"
    if not legacy_helper_available():
        return False, "legacy CPU governor helper is not installed"
    proc = run(
        [
            "systemctl",
            "start",
            "--no-ask-password",
            f"gaming-mode-governor@{gov}.service",
        ],
        5.0,
    )
    if proc.returncode == 0:
        return True, ""
    return False, (proc.stderr or proc.stdout).strip() or "systemctl start failed"


def set_cpu_profile(profile: str) -> tuple[bool, str]:
    valid = profile in ("safe", "max", "governor-powersave") or bool(
        re.fullmatch(r"cool(?:[5-8][0-9]|9[0-5])?", profile)
    )
    if profile.startswith("governor-"):
        valid = profile.removeprefix("governor-") in RESTORE_GOVERNORS
    elif profile.startswith("epp-"):
        valid = profile.removeprefix("epp-").replace("-", "_") in RESTORE_EPP
    if not valid:
        return False, f"invalid CPU profile: {profile}"
    if not profile_helper_available():
        return False, "CPU profile helper is not installed"
    proc = run(
        [
            "systemctl",
            "start",
            "--no-ask-password",
            f"gaming-mode-cpu-profile@{profile}.service",
        ],
        5.0,
    )
    if proc.returncode == 0:
        return True, ""
    return False, (proc.stderr or proc.stdout).strip() or "systemctl start failed"


def apply_safe_profile() -> tuple[bool, str]:
    if profile_helper_available():
        return set_cpu_profile("safe")
    if legacy_helper_available():
        return set_governor(DESIRED_GOVERNOR)
    return False, "CPU helper is not installed"


def apply_max_profile() -> tuple[bool, str]:
    if profile_helper_available():
        return set_cpu_profile("max")
    if legacy_helper_available():
        return set_governor("performance")
    return False, "CPU helper is not installed"


def apply_cool_profile(pct: int = COOL_MAX_PCT) -> tuple[bool, str, int]:
    if not profile_helper_available():
        return False, "CPU helper is not installed", pct
    if not helper_cool_available():
        return False, "the installed CPU helper does not support the cool profile", pct
    requested = max(COOL_MAX_PCT_MIN, min(COOL_MAX_PCT_MAX, int(pct)))
    effective = requested
    if requested != COOL_MAX_PCT and not helper_cool_pct_available():
        effective = COOL_MAX_PCT
    profile = "cool" if effective == COOL_MAX_PCT else f"cool{effective}"
    ok, error = set_cpu_profile(profile)
    if not ok and effective != COOL_MAX_PCT:
        detail = error.lower()
        if "not authorized" in detail or "access denied" in detail or "polkit" in detail:
            fallback_ok, fallback_error = set_cpu_profile("cool")
            if fallback_ok:
                return True, "", COOL_MAX_PCT
            return False, fallback_error, COOL_MAX_PCT
    return ok, error, effective


def restore_governor_profile(
    governor_baseline: str = "", epp_baseline: str = ""
) -> tuple[bool, str]:
    if profile_helper_available():
        caps = helper_capabilities()
        restore_governors = caps.get("restore_governors")
        if not isinstance(restore_governors, list):
            restore_governors = []
        restore_epp = bool(caps.get("restore_epp"))

        governor = (
            governor_baseline
            if restore_governors and governor_baseline in restore_governors
            else DESIRED_GOVERNOR
        )
        profile = (
            "governor-powersave"
            if governor == "powersave"
            else f"governor-{governor}"
        )
        ok, error = set_cpu_profile(profile)
        if not ok:
            return False, error

        warning = ""
        if epp_baseline:
            if restore_epp and epp_baseline in RESTORE_EPP:
                epp_profile = "epp-" + epp_baseline.replace("_", "-")
                ok, error = set_cpu_profile(epp_profile)
                if not ok:
                    return False, error
            elif not restore_epp:
                warning = (
                    "installed helper cannot restore EPP baseline %s"
                    % epp_baseline
                )
            else:
                warning = "unsupported EPP baseline %s" % epp_baseline
        return True, warning

    if legacy_helper_available():
        ok, error = set_governor(DESIRED_GOVERNOR)
        warning = "legacy helper cannot restore EPP baseline" if ok and epp_baseline else ""
        return (ok, warning if ok else error)
    return False, "CPU helper is not installed"


def auto_cool_active() -> bool:
    proc = run(
        ["systemctl", "--user", "is-active", f"{AUTO_COOL_UNIT}.timer"],
        2.0,
    )
    return proc.returncode == 0 and proc.stdout.strip() == "active"


def cancel_auto_cool() -> None:
    run(["systemctl", "--user", "stop", f"{AUTO_COOL_UNIT}.timer"], 3.0)
    run(["systemctl", "--user", "stop", f"{AUTO_COOL_UNIT}.service"], 3.0)


def schedule_auto_cool(delay_s: int) -> tuple[bool, str]:
    cancel_auto_cool()
    cli = str(paths.cli_path())
    proc = run(
        [
            "systemd-run",
            "--user",
            "--on-active",
            str(max(1, int(delay_s))),
            "--unit",
            AUTO_COOL_UNIT,
            "--collect",
            cli,
            "cpu",
            "cool",
            "--automatic",
        ],
        5.0,
    )
    if proc.returncode == 0:
        return True, ""
    return False, (proc.stderr or proc.stdout).strip() or "systemd-run failed"


def guard_active() -> bool:
    proc = run(
        ["systemctl", "--user", "is-active", GUARD_UNIT],
        2.0,
    )
    return proc.returncode == 0 and proc.stdout.strip() == "active"


def start_guard() -> tuple[bool, str]:
    proc = run(["systemctl", "--user", "start", GUARD_UNIT], 5.0)
    if proc.returncode == 0:
        return True, ""
    return False, (proc.stderr or proc.stdout).strip() or "guard start failed"


def stop_guard() -> None:
    run(["systemctl", "--user", "stop", GUARD_UNIT], 3.0)


def guard_decision(pressure: float, util: float, config: dict) -> str:
    """Return 'cool', 'safe', or 'hold' for one guard sample."""
    low = pressure <= config["cpu_pressure_max"] and util >= config["gpu_busy_min"]
    high = (
        pressure >= config["cpu_pressure_max"] + 10
        or util <= max(20, config["gpu_busy_min"] - 20)
    )
    if low:
        return "cool"
    if high:
        return "safe"
    return "hold"


def cpu_pressure_some() -> float | None:
    text = read_text("/proc/pressure/cpu")
    match = re.search(r"some\s+avg10=([0-9.]+)", text)
    return to_number(match.group(1)) if match else None


def _repair_cpu_profile(profile: str) -> tuple[bool, str]:
    """Reapply the current guard-managed profile after PPD drift."""
    with locked():
        state = load_state()
        if not state.get("active"):
            return True, ""
        cool_pct = state.get("cool_max_pct") or load_config()["cool_max_pct"]
        if profile == "cool":
            ok, error, effective = apply_cool_profile(cool_pct)
            if ok:
                state["cool_max_pct"] = effective
        elif profile == "auto":
            ok, error = set_cpu_profile("safe")
        else:
            return True, ""
        if ok:
            state.update(
                {
                    "governor": governor(),
                    "epp": epp(),
                    "helper": helper_status(),
                }
            )
            save_state(state)
            ipc_refresh()
        return ok, error
