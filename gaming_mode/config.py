# SPDX-License-Identifier: MIT
from __future__ import annotations
import json
import os
import tempfile
from .constants import (
    CONFIG_DEFAULTS,
    COOL_MAX_PCT_MIN,
    COOL_MAX_PCT_MAX,
)
from .paths import config_dir, config_file

def load_config() -> dict:
    config = dict(CONFIG_DEFAULTS)
    try:
        raw = json.loads(config_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return config
    if not isinstance(raw, dict):
        return config

    profile = str(raw.get("default_cpu_profile", config["default_cpu_profile"]))
    if profile in ("safe", "cool"):
        config["default_cpu_profile"] = profile

    try:
        delay = int(raw.get("auto_cool_delay_s", config["auto_cool_delay_s"]))
    except (TypeError, ValueError):
        delay = config["auto_cool_delay_s"]
    config["auto_cool_delay_s"] = max(0, min(300, delay))

    adaptive = raw.get("adaptive_cool", config["adaptive_cool"])
    if isinstance(adaptive, bool):
        config["adaptive_cool"] = adaptive
    else:
        text = str(adaptive).lower()
        if text in ("1", "true", "yes", "on"):
            config["adaptive_cool"] = True
        elif text in ("0", "false", "no", "off"):
            config["adaptive_cool"] = False

    source = str(raw.get("gpu_source", config["gpu_source"]))
    if source in ("auto", "nvidia", "amd", "intel", "none"):
        config["gpu_source"] = source

    for key, low, high in (
        ("cpu_pressure_max", 5, 50),
        ("gpu_busy_min", 30, 90),
        ("cool_max_pct", COOL_MAX_PCT_MIN, COOL_MAX_PCT_MAX),
    ):
        try:
            value = int(raw.get(key, config[key]))
        except (TypeError, ValueError):
            value = config[key]
        config[key] = max(low, min(high, value))

    return config


def save_config(config: dict) -> None:
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass

    target = config_file()
    fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".json", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
