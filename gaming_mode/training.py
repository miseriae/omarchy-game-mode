# SPDX-License-Identifier: MIT
"""Separate, reversible training workload for Game Mode.

Training mode deliberately owns its own state and lock. It never writes the
normal Game Mode state/config, and it refuses to run while Game Mode is active.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from .constants import COOL_MAX_PCT, RESTORE_EPP
from .hardware import (
    cool_max_ok,
    cpu_hw_max_freqs,
    cpu_max_freqs,
    epp,
    governor,
    gpu_compute_processes,
    gpu_helper_available,
    gpu_power_info,
    helper_restore_epp_available,
    helper_restore_governors,
    helper_status,
    on_battery,
    ppd_get,
    ppd_set,
    power_supply_summary,
    profile_helper_available,
)
from .paths import (
    cli_path,
    ensure_state_dir,
    training_lock_file,
    training_log_file,
    state_dir,
    training_state_file,
)
from .profiles import apply_cool_profile, restore_governor_profile
from .state import current_boot_id, load_state, state_is_stale
from .telemetry import thermal_snapshot
from .util import log, run

TRAINING_VERSION = 1
TRAINING_GPU_POWER_W = 80
TRAINING_EMERGENCY_GPU_POWER_W = 60
TRAINING_PAUSE_GPU_C = 81
TRAINING_ABORT_GPU_C = 86
TRAINING_EMERGENCY_GPU_C = 87
TRAINING_PAUSE_CPU_C = 85
TRAINING_ABORT_CPU_C = 90
TRAINING_EMERGENCY_CPU_C = 92
TRAINING_GPU_POWER_PAUSE_W = 85
TRAINING_CPU_POWER_PAUSE_W = 55
TRAINING_PAUSE_SAMPLES = 3
TRAINING_ABORT_SAMPLES = 2
TRAINING_SAMPLE_S = 2
TRAINING_IDLE_CPU_C = 70
TRAINING_IDLE_GPU_C = 50
TRAINING_OFF_CPU_C = 70
TRAINING_OFF_GPU_C = 65


def default_training_state() -> dict:
    return {
        "version": TRAINING_VERSION,
        "active": False,
        "phase": "idle",
        "boot_id": "",
        "guard_pid": 0,
        "started": 0,
        "updated": 0,
        "emergency": False,
        "emergency_reason": "",
        "last_error": "",
        "baseline": {},
        "applied": {},
    }


def load_training_state() -> dict:
    state = default_training_state()
    try:
        parsed = json.loads(training_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return state
    if isinstance(parsed, dict):
        state.update(parsed)
    state["active"] = bool(state.get("active"))
    state["emergency"] = bool(state.get("emergency"))
    try:
        state["guard_pid"] = int(state.get("guard_pid", 0))
    except (TypeError, ValueError):
        state["guard_pid"] = 0
    return state


def save_training_state(state: dict) -> None:
    ensure_state_dir()
    state = dict(state)
    state["version"] = TRAINING_VERSION
    state["active"] = bool(state.get("active"))
    state["boot_id"] = current_boot_id()
    state["updated"] = int(time.time())

    fd, tmp = tempfile.mkstemp(prefix=".training.", dir=state_dir())
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, separators=(",", ":"), sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, training_state_file())
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def training_active() -> bool:
    return bool(load_training_state().get("active"))


@contextlib.contextmanager
def training_locked():
    ensure_state_dir()
    with open(training_lock_file(), "a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _gpu_power_target(current: float | None) -> int:
    if current is None:
        return TRAINING_GPU_POWER_W
    return max(5, min(TRAINING_GPU_POWER_W, int(current)))


def _set_gpu_power(power_w: int) -> tuple[bool, str]:
    proc = run(
        [
            "systemctl",
            "start",
            "--no-ask-password",
            f"gaming-mode-gpu-power@{int(power_w)}.service",
        ],
        8.0,
    )
    if proc.returncode == 0:
        return True, ""
    return False, (proc.stderr or proc.stdout).strip() or "GPU helper failed"


def _cpu_temp(snapshot: dict) -> float | None:
    cpu = snapshot.get("cpu") or {}
    values = [
        value
        for value in (
            cpu.get("tctl_c"),
            cpu.get("tccd1_c"),
            cpu.get("tccd2_c"),
            cpu.get("package_c"),
        )
        if isinstance(value, (int, float))
    ]
    return max(values) if values else None


def _fan_curve_warning() -> str:
    proc = run(["asusctl", "fan-curve", "--get-enabled"], 2.0)
    if proc.returncode == 0 and "GPU: enabled: false" in proc.stdout:
        return "GPU fan curve is disabled; EC fan control remains active. Set an aggressive GPU curve manually for training."
    return ""


def preflight() -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    if load_state().get("active"):
        errors.append("Game Mode is active. Run `gaming-mode off` before training.")
    if training_active():
        errors.append("Training mode is already active. Run `gaming-mode train off` first.")

    if on_battery():
        errors.append("Training requires AC power; the laptop is on battery.")
    supplies = power_supply_summary()
    if any(
        supply.get("type") == "Battery" and supply.get("status") == "Discharging"
        for supply in supplies
    ):
        errors.append("Battery is discharging while training expects AC power.")
    if not any(
        supply.get("type") != "Battery" and supply.get("online") == "1"
        for supply in supplies
    ):
        errors.append("No online AC supply was detected.")

    if helper_status() != "installed":
        errors.append("CPU helper is not installed. Run `gaming-mode install-helper`.")
    if not profile_helper_available():
        errors.append("CPU profile helper is unavailable.")
    if not helper_restore_epp_available():
        errors.append(
            "Training requires helper capability v3 for exact governor/EPP "
            "restore. Run `gaming-mode install-helper`."
        )
    if not gpu_helper_available():
        errors.append(
            "GPU power helper is not installed. Run `gaming-mode install-helper`."
        )

    ppd = ppd_get()
    if not ppd and not helper_restore_epp_available():
        errors.append("PPD is unavailable and the helper cannot restore EPP.")
    baseline_governor = governor()
    baseline_epp = epp()
    restore_governors = helper_restore_governors()
    if restore_governors and baseline_governor not in restore_governors:
        errors.append(
            "helper cannot restore the baseline governor: "
            + (baseline_governor or "unknown")
        )
    if baseline_epp and baseline_epp not in RESTORE_EPP:
        errors.append("helper cannot restore the baseline EPP: " + baseline_epp)

    gpu = gpu_power_info()
    if not gpu.get("current_w") or not gpu.get("default_w"):
        errors.append("Could not read NVIDIA GPU power limits.")
    elif gpu["current_w"] < 50:
        errors.append("GPU power limit is already below 50 W; refusing to train.")

    snapshot = thermal_snapshot()
    cpu_temp = _cpu_temp(snapshot)
    gpu_info = snapshot.get("gpu") or {}
    gpu_temp = gpu_info.get("temp_c")
    if cpu_temp is None:
        errors.append("CPU temperature telemetry is unavailable.")
    elif cpu_temp >= TRAINING_IDLE_CPU_C:
        errors.append(
            "CPU is too hot to start (%s °C; require below %s °C)."
            % (round(cpu_temp, 1), TRAINING_IDLE_CPU_C)
        )
    if gpu_temp is None:
        errors.append("GPU temperature telemetry is unavailable.")
    elif gpu_temp >= TRAINING_IDLE_GPU_C:
        errors.append(
            "GPU is too hot to start (%s °C; require below %s °C)."
            % (round(gpu_temp, 1), TRAINING_IDLE_GPU_C)
        )

    processes = gpu_compute_processes()
    if processes:
        errors.append(
            "Another GPU compute process is running: "
            + ", ".join(
                "%s (PID %s)" % (proc.get("name") or "?", proc.get("pid") or "?")
                for proc in processes
            )
        )

    warning = _fan_curve_warning()
    if warning:
        warnings.append(warning)

    if cpu_max_freqs() and cpu_hw_max_freqs():
        capped = [
            current
            for current, hw in zip(cpu_max_freqs(), cpu_hw_max_freqs())
            if hw and current < hw * 0.99 - 1.0
        ]
        if capped:
            errors.append(
                "A CPU max-frequency cap is already active. Restore the stock CPU "
                "profile before training so the exact baseline can be restored."
            )
    return errors, warnings


def capture_baseline() -> dict:
    gpu = gpu_power_info()
    return {
        "ppd": ppd_get(),
        "governor": governor(),
        "epp": epp(),
        "gpu_power_w": gpu.get("current_w"),
        "gpu_default_w": gpu.get("default_w"),
        "cpu_max_freqs": cpu_max_freqs(),
        "cpu_hw_max_freqs": cpu_hw_max_freqs(),
        "battery": on_battery(),
    }


def apply_training(state: dict) -> tuple[bool, str]:
    baseline = state.get("baseline") or {}
    target = int(state.get("applied", {}).get("gpu_power_w") or TRAINING_GPU_POWER_W)

    if baseline.get("ppd"):
        if not ppd_set("balanced"):
            return False, "could not set PPD balanced"

    ok, error, effective = apply_cool_profile(COOL_MAX_PCT)
    if not ok:
        return False, error or "could not apply CPU COOL profile"
    state["applied"]["cool_max_pct"] = effective

    ok, error = _set_gpu_power(target)
    if not ok:
        return False, error

    # Verify that the requested limits actually took effect.
    for _ in range(10):
        current = gpu_power_info().get("current_w")
        if current is not None and current <= target + 1:
            break
        time.sleep(0.2)
    else:
        return False, "GPU power limit did not take effect"

    if baseline.get("ppd") and ppd_get() != "balanced":
        return False, "PPD did not remain on balanced"
    if not cool_max_ok(COOL_MAX_PCT):
        return False, "CPU COOL cap did not take effect"
    return True, ""


def _restore_cpu(state: dict) -> list[str]:
    errors: list[str] = []
    baseline = state.get("baseline") or {}
    governor_baseline = str(baseline.get("governor") or "")
    epp_baseline = str(baseline.get("epp") or "")
    restore_governors = helper_restore_governors()
    if restore_governors and governor_baseline not in restore_governors:
        errors.append("baseline governor is not supported for restore: " + governor_baseline)
    if epp_baseline and epp_baseline not in RESTORE_EPP:
        errors.append("baseline EPP is not supported for restore: " + epp_baseline)

    if baseline.get("ppd"):
        if not ppd_set(baseline["ppd"]):
            errors.append("PPD restore failed: %s" % baseline["ppd"])

    ok, error = restore_governor_profile(governor_baseline, epp_baseline)
    if not ok:
        errors.append(error or "CPU restore failed")
    elif error:
        errors.append(error)
    return errors


def restore_training(state: dict | None = None, quiet: bool = False) -> bool:
    with training_locked():
        current = load_training_state()
        if not current.get("active"):
            return True
        state = current
        baseline = state.get("baseline") or {}
        errors = _restore_cpu(state)

        gpu_power = baseline.get("gpu_power_w")
        if gpu_power is not None:
            ok, error = _set_gpu_power(int(gpu_power))
            if not ok:
                errors.append("GPU restore: " + error)

        if errors:
            state["phase"] = "restore-error"
            state["last_error"] = "; ".join(errors)
            save_training_state(state)
            if not quiet:
                for error in errors:
                    print(error, file=sys.stderr)
            return False

        state.update(
            {
                "active": False,
                "phase": "idle",
                "guard_pid": 0,
                "emergency": False,
                "emergency_reason": "",
                "last_error": "",
                "applied": {},
            }
        )
        save_training_state(state)
        if not quiet:
            print("Training mode off; CPU/PPD/GPU baselines restored.")
        return True


def _training_guard_pid(state: dict) -> int:
    try:
        pid = int(state.get("guard_pid", 0))
    except (TypeError, ValueError):
        return 0
    if pid <= 0:
        return 0
    try:
        cmdline = Path("/proc/%d/cmdline" % pid).read_bytes().split(b"\0")
    except OSError:
        return 0
    if any(part == b"_guard" or part.endswith(b"_guard") for part in cmdline):
        return pid
    return 0


def _start_guard() -> int:
    ensure_state_dir()
    log_handle = open(training_log_file(), "a", encoding="utf-8", buffering=1)
    try:
        proc = subprocess.Popen(
            [str(cli_path()), "train", "_guard"],
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=log_handle,
            start_new_session=True,
            close_fds=True,
        )
    finally:
        log_handle.close()
    return int(proc.pid)


def train_on(args: argparse.Namespace) -> int:
    with training_locked():
        state = load_training_state()
        if state.get("active"):
            print("Training mode is already active.", file=sys.stderr)
            return 1
        errors, warnings = preflight()
        if errors:
            for error in errors:
                print("ERROR: " + error, file=sys.stderr)
            for warning in warnings:
                print("WARN: " + warning, file=sys.stderr)
            return 1
        for warning in warnings:
            print("WARN: " + warning, file=sys.stderr)

        baseline = capture_baseline()
        gpu_current = baseline.get("gpu_power_w")
        target = _gpu_power_target(
            float(gpu_current) if gpu_current is not None else None
        )
        state = default_training_state()
        state.update(
            {
                "active": True,
                "phase": "applying",
                "started": int(time.time()),
                "baseline": baseline,
                "applied": {"ppd": "balanced", "cpu_profile": "cool", "gpu_power_w": target},
            }
        )
        save_training_state(state)

    ok, error = apply_training(state)
    if not ok:
        state = load_training_state()
        state["last_error"] = error
        save_training_state(state)
        restore_training(state, quiet=True)
        print("Training mode could not be applied: " + error, file=sys.stderr)
        return 1

    state = load_training_state()
    state["phase"] = "running"
    save_training_state(state)
    try:
        pid = _start_guard()
    except OSError as exc:
        state["last_error"] = "could not start training guard: %s" % exc
        save_training_state(state)
        restore_training(state, quiet=True)
        print("Training mode could not start its guard: %s" % exc, file=sys.stderr)
        return 1

    time.sleep(0.25)
    if not Path("/proc/%d" % pid).exists():
        state = load_training_state()
        state["last_error"] = "training guard exited immediately"
        save_training_state(state)
        restore_training(state, quiet=True)
        print("Training guard exited immediately; restored baselines.", file=sys.stderr)
        return 1

    state = load_training_state()
    state["guard_pid"] = pid
    save_training_state(state)
    print(
        "Training mode on: PPD balanced, CPU COOL, GPU power %s W. "
        "Guard PID %s. Run `gaming-mode train off` when finished."
        % (state["applied"].get("gpu_power_w"), pid)
    )
    return 0


def train_off(args: argparse.Namespace) -> int:
    state = load_training_state()
    if not state.get("active"):
        print("Training mode is already off.")
        return 0
    if state.get("phase") == "applying":
        print(
            "Training mode is still being applied; wait for the apply/rollback "
            "to finish before turning it off.",
            file=sys.stderr,
        )
        return 1

    if not getattr(args, "force", False):
        snapshot = thermal_snapshot()
        cpu_temp = _cpu_temp(snapshot)
        gpu_temp = (snapshot.get("gpu") or {}).get("temp_c")
        if (
            (cpu_temp is not None and cpu_temp >= TRAINING_OFF_CPU_C)
            or (gpu_temp is not None and gpu_temp >= TRAINING_OFF_GPU_C)
        ):
            print(
                "CPU/GPU are still hot. Wait for cooldown before turning "
                "training mode off, or use `--force`.",
                file=sys.stderr,
            )
            return 1
        processes = gpu_compute_processes()
        if processes:
            print(
                "A GPU compute process is still running. Stop it before turning "
                "training mode off, or use `--force`:\n  "
                + "\n  ".join(
                    "%s (PID %s)" % (proc.get("name") or "?", proc.get("pid") or "?")
                    for proc in processes
                ),
                file=sys.stderr,
            )
            return 1

    pid = _training_guard_pid(state)
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        for _ in range(300):
            time.sleep(0.2)
            if not load_training_state().get("active"):
                print("Training mode off; CPU/PPD/GPU baselines restored.")
                return 0
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

    if restore_training(load_training_state()):
        return 0
    return 1


def train_status(args: argparse.Namespace) -> int:
    state = load_training_state()
    if getattr(args, "json", False):
        print(json.dumps(state, indent=2, sort_keys=True))
        return 0
    if not state.get("active"):
        print("Training mode: OFF")
        return 0
    print("Training mode: ON")
    print("Phase: %s" % state.get("phase", "?"))
    applied = state.get("applied") or {}
    print(
        "Applied: PPD %s; CPU %s; GPU power %s W"
        % (
            applied.get("ppd", "?"),
            applied.get("cpu_profile", "?"),
            applied.get("gpu_power_w", "?"),
        )
    )
    if state.get("emergency"):
        print("EMERGENCY: " + (state.get("emergency_reason") or "thermal/power limit"))
    if state.get("last_error"):
        print("Last error: " + str(state["last_error"]))
    return 0


def recover_training(quiet: bool = False) -> int:
    state = load_training_state()
    if not state.get("active"):
        return 0
    pid = _training_guard_pid(state)
    if pid and not state_is_stale(state):
        if not quiet:
            print("Training mode is still active in this boot; leaving it alone.")
        return 0
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if restore_training(state, quiet=quiet):
        if not quiet:
            print("Recovered stale training mode and restored baselines.")
        return 0
    return 1


def _emergency(reason: str, state: dict) -> None:
    if state.get("emergency"):
        return
    state["emergency"] = True
    state["emergency_reason"] = reason
    state["phase"] = "emergency"
    save_training_state(state)
    ok, error = set_cpu_profile("safe")
    if not ok:
        log().warning("training emergency: CPU safe failed: %s", error)
    ok, error = _set_gpu_power(TRAINING_EMERGENCY_GPU_POWER_W)
    if not ok:
        log().warning("training emergency: GPU limit failed: %s", error)
    log().warning("training emergency: %s", reason)


def train_guard(args: argparse.Namespace) -> int:
    stopping = False

    def _stop(signum, frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    cool_samples = 0
    abort_samples = 0
    try:
        while not stopping:
            state = load_training_state()
            if not state.get("active") or state.get("phase") not in ("running", "emergency"):
                return 0
            if on_battery():
                _emergency("AC power lost", state)
            snapshot = thermal_snapshot()
            cpu_temp = _cpu_temp(snapshot)
            gpu = snapshot.get("gpu") or {}
            gpu_temp = gpu.get("temp_c")
            gpu_power = gpu.get("power_w")
            cpu_power = snapshot.get("soc_ppt_w")

            emergency = (
                (gpu_temp is not None and gpu_temp >= TRAINING_EMERGENCY_GPU_C)
                or (cpu_temp is not None and cpu_temp >= TRAINING_EMERGENCY_CPU_C)
            )
            if emergency:
                _emergency(
                    "immediate temperature limit (CPU %s C, GPU %s C)"
                    % (cpu_temp, gpu_temp),
                    state,
                )
                abort_samples = 0
                cool_samples = 0
            elif gpu_temp is not None and gpu_temp >= TRAINING_ABORT_GPU_C:
                abort_samples += 1
            elif cpu_temp is not None and cpu_temp >= TRAINING_ABORT_CPU_C:
                abort_samples += 1
            else:
                abort_samples = 0

            if not emergency and (
                (gpu_temp is not None and gpu_temp >= TRAINING_PAUSE_GPU_C)
                or (cpu_temp is not None and cpu_temp >= TRAINING_PAUSE_CPU_C)
                or (gpu_power is not None and gpu_power > TRAINING_GPU_POWER_PAUSE_W)
                or (cpu_power is not None and cpu_power > TRAINING_CPU_POWER_PAUSE_W)
                or (gpu_temp is not None and gpu_temp >= TRAINING_ABORT_GPU_C)
                or (cpu_temp is not None and cpu_temp >= TRAINING_ABORT_CPU_C)
            ):
                cool_samples += 1
            else:
                cool_samples = 0

            if abort_samples >= TRAINING_ABORT_SAMPLES:
                _emergency(
                    "temperature abort limit (CPU %s C, GPU %s C)"
                    % (cpu_temp, gpu_temp),
                    state,
                )
                abort_samples = 0

            if cool_samples >= TRAINING_PAUSE_SAMPLES:
                _emergency(
                    "temperature/power pause limit (CPU %s C, GPU %s C, GPU %s W)"
                    % (cpu_temp, gpu_temp, gpu_power),
                    state,
                )
                cool_samples = 0
            time.sleep(TRAINING_SAMPLE_S)
    finally:
        state = load_training_state()
        if state.get("active"):
            restore_training(state, quiet=True)
    return 0
