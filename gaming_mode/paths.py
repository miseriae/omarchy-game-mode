# SPDX-License-Identifier: MIT
from __future__ import annotations
import os
from pathlib import Path
from .constants import APP

def plugin_root() -> Path:
    return Path(__file__).resolve().parent.parent


def cli_path() -> Path:
    return plugin_root() / "bin" / "gaming-mode"

def state_dir() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / APP


def state_file() -> Path:
    return state_dir() / "state.json"


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / APP


def config_file() -> Path:
    return config_dir() / "config.json"


def lock_file() -> Path:
    return state_dir() / "state.lock"


def log_file() -> Path:
    return state_dir() / "gaming-mode.log"


def training_state_file() -> Path:
    return state_dir() / "training.json"


def training_lock_file() -> Path:
    return state_dir() / "training.lock"


def training_log_file() -> Path:
    return state_dir() / "training.log"


def fan_state_file() -> Path:
    return state_dir() / "fan.json"


def fan_lock_file() -> Path:
    return state_dir() / "fan.lock"


def fan_baseline_file() -> Path:
    return state_dir() / "fan-baseline.json"


def ensure_state_dir() -> Path:
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d
