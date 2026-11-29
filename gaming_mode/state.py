# SPDX-License-Identifier: MIT
from __future__ import annotations
import contextlib
import fcntl
import json
import os
import tempfile
import time
from pathlib import Path
from .constants import COOL_MAX_PCT_MIN, COOL_MAX_PCT_MAX, VALID_REASONS_RE
from .paths import ensure_state_dir, lock_file, state_dir, state_file

def default_state() -> dict:
    return {
        "version": 1,
        "active": False,
        "reasons": [],
        "ppd": "",
        "baseline": "",
        "governor": "",
        "epp": "",
        "governor_baseline": "",
        "epp_baseline": "",
        "battery": False,
        "cpu_profile": "auto",
        "cool_max_pct": 0,
        "helper": "absent",
        "governor_managed": False,
        "epp_managed": False,
        "boot_id": "",
        "updated": 0,
    }


def current_boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def boot_time() -> int | None:
    try:
        for line in Path("/proc/stat").read_text(encoding="utf-8").splitlines():
            if line.startswith("btime "):
                return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        return None
    return None


def state_is_stale(state: dict) -> bool:
    """Return True only when we can prove the state came from an earlier boot."""
    recorded = str(state.get("boot_id") or "")
    current = current_boot_id()
    if recorded and current:
        return recorded != current
    if recorded:
        return False

    # State written before boot_id was introduced. Compare its timestamp with
    # the kernel boot time so an upgrade during a live session does not recover
    # (and therefore deactivate) that session.
    try:
        updated = int(state.get("updated", 0))
    except (TypeError, ValueError):
        updated = 0
    started = boot_time()
    if started is None:
        return updated == 0
    return updated < started - 5


def load_state() -> dict:
    state = default_state()
    try:
        parsed = json.loads(state_file().read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            state.update(parsed)
    except (OSError, ValueError):
        pass

    reasons = state.get("reasons")
    if not isinstance(reasons, list):
        reasons = []
    clean_reasons = []
    for reason in reasons:
        text = str(reason)
        if VALID_REASONS_RE.fullmatch(text) and text not in clean_reasons:
            clean_reasons.append(text)
    state["reasons"] = clean_reasons
    state["active"] = bool(clean_reasons)
    state["cpu_profile"] = (
        state.get("cpu_profile")
        if state.get("cpu_profile") in ("cool", "max")
        else "auto"
    )
    try:
        cool_pct = int(state.get("cool_max_pct", 0))
    except (TypeError, ValueError):
        cool_pct = 0
    state["cool_max_pct"] = (
        cool_pct if COOL_MAX_PCT_MIN <= cool_pct <= COOL_MAX_PCT_MAX else 0
    )
    state["battery"] = bool(state.get("battery"))
    state["governor_managed"] = bool(state.get("governor_managed"))
    state["epp_managed"] = bool(state.get("epp_managed"))
    state["governor_baseline"] = str(state.get("governor_baseline") or "")
    state["epp_baseline"] = str(state.get("epp_baseline") or "")
    state["boot_id"] = str(state.get("boot_id") or "")
    return state


def save_state(state: dict) -> None:
    ensure_state_dir()
    state = dict(state)
    state["version"] = 1
    state["active"] = bool(state.get("reasons"))
    state["boot_id"] = current_boot_id()
    state["updated"] = int(time.time())

    fd, tmp = tempfile.mkstemp(prefix=".state.", dir=state_dir())
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, separators=(",", ":"), sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, state_file())
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


@contextlib.contextmanager
def locked():
    ensure_state_dir()
    with open(lock_file(), "a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
