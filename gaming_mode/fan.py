# SPDX-License-Identifier: MIT
"""Reversible ASUS fan-curve boost, independent of Game Mode and training."""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import grp
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

from .paths import (
    ensure_state_dir,
    fan_baseline_file,
    fan_lock_file,
    fan_state_file,
    state_dir,
)
from .state import current_boot_id, state_is_stale
from .util import run

FAN_VERSION = 1
FAN_PROFILES = ("quiet", "balanced", "performance")
FAN_NAMES = ("CPU", "GPU")
FAN_BOOST_DATA = "50c:30%,55c:40%,60c:50%,65c:62%,70c:75%,75c:87%,80c:100%,85c:100%"
FAN_PRESET = "cooling-boost"
FAN_WRITE_GROUPS = {"wheel", "adm", "sudo", "users"}

_BLOCK_RE = re.compile(
    r"\(\s*fan:\s*([A-Za-z]+),\s*"
    r"pwm:\s*\(([^)]*)\),\s*"
    r"temp:\s*\(([^)]*)\),\s*"
    r"enabled:\s*(true|false),",
    re.IGNORECASE | re.DOTALL,
)


def default_fan_state() -> dict:
    return {
        "version": FAN_VERSION,
        "active": False,
        "phase": "idle",
        "boot_id": "",
        "started": 0,
        "updated": 0,
        "preset": "",
        "baseline": {},
        "last_error": "",
    }


def load_fan_state() -> dict:
    state = default_fan_state()
    try:
        parsed = json.loads(fan_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if isinstance(parsed, dict):
        state.update(parsed)
    state["active"] = bool(state.get("active"))
    return state


def save_fan_state(state: dict) -> None:
    ensure_state_dir()
    state = dict(state)
    state["version"] = FAN_VERSION
    state["active"] = bool(state.get("active"))
    state["boot_id"] = current_boot_id()
    state["updated"] = int(time.time())

    fd, tmp = tempfile.mkstemp(prefix=".fan.", dir=state_dir())
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, separators=(",", ":"), sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, fan_state_file())
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def fan_active() -> bool:
    return bool(load_fan_state().get("active"))


def asusctl_write_access() -> tuple[bool, str]:
    """Return whether this user may write fan curves through asusd's D-Bus policy."""
    if os.geteuid() == 0:
        return True, ""
    gids = set(os.getgroups()) | {os.getegid()}
    names = set()
    for gid in gids:
        try:
            names.add(grp.getgrgid(gid).gr_name)
        except KeyError:
            continue
    if names & FAN_WRITE_GROUPS:
        return True, ""
    return (
        False,
        "user is not in a group allowed to write asusd fan curves "
        "(wheel/adm/sudo/users)",
    )


@contextlib.contextmanager
def fan_locked():
    ensure_state_dir()
    with open(fan_lock_file(), "a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _asusctl(args: list[str], timeout: float = 8.0):
    return run(["asusctl", "fan-curve", *args], timeout)


def _parse_profile(text: str) -> dict:
    curves: dict = {}
    for match in _BLOCK_RE.finditer(text):
        fan = match.group(1).upper()
        try:
            pwm = [int(item.strip()) for item in match.group(2).split(",") if item.strip()]
            temp = [int(item.strip()) for item in match.group(3).split(",") if item.strip()]
        except ValueError:
            continue
        if len(pwm) != len(temp) or len(pwm) < 2:
            continue
        curves[fan] = {
            "pwm": pwm,
            "temp": temp,
            "enabled": match.group(4).lower() == "true",
        }
    return curves


def _read_profile(profile: str) -> tuple[dict, str]:
    proc = _asusctl(["--mod-profile", profile])
    if proc.returncode != 0:
        return {}, (proc.stderr or proc.stdout).strip() or "asusctl failed"
    curves = _parse_profile(proc.stdout)
    if not curves:
        return {}, "could not parse asusctl fan curve for " + profile
    return curves, ""


def snapshot_profiles() -> tuple[dict, str]:
    profiles: dict = {}
    for profile in FAN_PROFILES:
        curves, error = _read_profile(profile)
        if error:
            return {}, error
        profiles[profile] = curves
    return profiles, ""


def _curve_data(curve: dict) -> str:
    return ",".join(
        "%sc:%s" % (temp, pwm) for temp, pwm in zip(curve["temp"], curve["pwm"])
    )


def _write_curve(profile: str, fan: str, data: str) -> tuple[bool, str]:
    proc = _asusctl(["--mod-profile", profile, "--fan", fan.lower(), "--data", data])
    if proc.returncode == 0:
        return True, ""
    return False, (proc.stderr or proc.stdout).strip() or "asusctl data write failed"


def _set_enabled(profile: str, fan: str, enabled: bool) -> tuple[bool, str]:
    proc = _asusctl(
        [
            "--mod-profile",
            profile,
            "--enable-fan-curve",
            "true" if enabled else "false",
            "--fan",
            fan.lower(),
        ]
    )
    if proc.returncode == 0:
        return True, ""
    return False, (proc.stderr or proc.stdout).strip() or "asusctl enable write failed"


def _apply_boost(baseline: dict) -> tuple[bool, str]:
    for profile, curves in baseline.items():
        for fan in FAN_NAMES:
            if fan not in curves:
                continue
            ok, error = _write_curve(profile, fan, FAN_BOOST_DATA)
            if not ok:
                return False, error
            ok, error = _set_enabled(profile, fan, True)
            if not ok:
                return False, error
    return True, ""


def _restore_baseline(baseline: dict) -> list[str]:
    errors: list[str] = []
    for profile, curves in baseline.items():
        for fan, curve in curves.items():
            if fan.upper() not in FAN_NAMES:
                continue
            ok, error = _write_curve(profile, fan, _curve_data(curve))
            if not ok:
                errors.append("%s/%s restore: %s" % (profile, fan, error))
                continue
            ok, error = _set_enabled(profile, fan, bool(curve.get("enabled")))
            if not ok:
                errors.append("%s/%s enable restore: %s" % (profile, fan, error))
    return errors


def _save_baseline(baseline: dict) -> None:
    ensure_state_dir()
    fd, tmp = tempfile.mkstemp(prefix=".fan-baseline.", dir=state_dir())
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(baseline, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, fan_baseline_file())
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def fan_status(args: argparse.Namespace) -> int:
    state = load_fan_state()
    if getattr(args, "json", False):
        print(json.dumps(state, indent=2, sort_keys=True))
        return 0
    if not state.get("active"):
        print("Fan boost: OFF (ASUS auto)")
        return 0
    print("Fan boost: ON (%s)" % (state.get("preset") or "custom"))
    if state.get("phase") != "active":
        print("Phase: %s" % state.get("phase", "?"))
    if state.get("last_error"):
        print("Last error: " + str(state["last_error"]))
    return 0


def fan_boost_on(args: argparse.Namespace) -> int:
    with fan_locked():
        state = load_fan_state()
        if state.get("active"):
            print("Fan boost is already active.", file=sys.stderr)
            return 1
        if shutil.which("asusctl") is None:
            print("asusctl is not installed; fan control is unavailable.", file=sys.stderr)
            return 1
        allowed, reason = asusctl_write_access()
        if not allowed:
            print("Fan boost needs asusd write permission: " + reason, file=sys.stderr)
            return 1

        baseline, error = snapshot_profiles()
        if error:
            print("Could not snapshot ASUS fan curves: " + error, file=sys.stderr)
            return 1
        _save_baseline(baseline)
        state = default_fan_state()
        state.update(
            {
                "active": True,
                "phase": "applying",
                "started": int(time.time()),
                "preset": FAN_PRESET,
                "baseline": baseline,
            }
        )
        save_fan_state(state)

        ok, error = _apply_boost(baseline)
        if not ok:
            state["last_error"] = error
            save_fan_state(state)
            errors = _restore_baseline(baseline)
            if errors:
                state["phase"] = "restore-error"
                state["last_error"] = "; ".join([error] + errors)
                save_fan_state(state)
                print(
                    "Fan boost failed and the original curves could not be fully "
                    "restored: " + state["last_error"],
                    file=sys.stderr,
                )
                return 1
            state.update(
                {
                    "active": False,
                    "phase": "idle",
                    "baseline": {},
                    "last_error": "",
                }
            )
            save_fan_state(state)
            print("Fan boost could not be applied: " + error, file=sys.stderr)
            print("Original curves restored.", file=sys.stderr)
            return 1

        state["phase"] = "active"
        save_fan_state(state)
        print("Fan boost ON: aggressive CPU/GPU curves applied to ASUS profiles.")
        return 0


def fan_boost_off(args: argparse.Namespace) -> int:
    with fan_locked():
        state = load_fan_state()
        if not state.get("active"):
            print("Fan boost is already off.")
            return 0
        baseline = state.get("baseline") or {}
        errors = _restore_baseline(baseline)
        if errors:
            state["phase"] = "restore-error"
            state["last_error"] = "; ".join(errors)
            save_fan_state(state)
            for error in errors:
                print(error, file=sys.stderr)
            return 1
        state.update(
            {
                "active": False,
                "phase": "idle",
                "baseline": {},
                "last_error": "",
            }
        )
        save_fan_state(state)
        print("Fan boost OFF; original ASUS fan curves restored.")
        return 0


def recover_fan(quiet: bool = False) -> int:
    state = load_fan_state()
    if not state.get("active"):
        return 0
    if not state_is_stale(state):
        if not quiet:
            print("Fan boost is active in this boot; leaving it alone.")
        return 0
    baseline = state.get("baseline") or {}
    errors = _restore_baseline(baseline)
    if errors:
        state["phase"] = "restore-error"
        state["last_error"] = "; ".join(errors)
        save_fan_state(state)
        if not quiet:
            for error in errors:
                print(error, file=sys.stderr)
        return 1
    state.update(
        {
            "active": False,
            "phase": "idle",
            "baseline": {},
            "last_error": "",
        }
    )
    save_fan_state(state)
    if not quiet:
        print("Recovered stale fan boost and restored ASUS curves.")
    return 0
