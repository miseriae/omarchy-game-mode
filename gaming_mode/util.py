# SPDX-License-Identifier: MIT
from __future__ import annotations
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from logging.handlers import RotatingFileHandler
from .constants import APP
from .paths import ensure_state_dir, log_file

_logger: logging.Logger | None = None

def log() -> logging.Logger:
    global _logger
    if _logger is not None:
        return _logger

    ensure_state_dir()
    logger = logging.getLogger(APP)
    logger.setLevel(logging.INFO)
    logger.propagate = False

    try:
        handler = RotatingFileHandler(
            log_file(), maxBytes=256 * 1024, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        handler.setLevel(logging.INFO)
        logger.addHandler(handler)
        try:
            os.chmod(log_file(), 0o600)
        except OSError:
            pass
    except OSError:
        pass

    stderr = logging.StreamHandler(sys.stderr)
    stderr.setLevel(logging.WARNING)
    stderr.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    logger.addHandler(stderr)

    _logger = logger
    return logger


def run(cmd: list[str], timeout: float = 3.0) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(cmd, 124, "", str(exc))
    except OSError as exc:
        return subprocess.CompletedProcess(cmd, 126, "", str(exc))


def read_text(path: str | Path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def read_first(paths: list[str]) -> str:
    for path in paths:
        value = read_text(path)
        if value:
            return value
    return ""


def to_number(value: str) -> float | None:
    try:
        text = str(value).strip()
        if text in ("", "N/A", "[N/A]", "Not Supported"):
            return None
        return float(text)
    except (TypeError, ValueError):
        return None


def notify(title: str, body: str) -> None:
    if shutil.which("notify-send") is None:
        return
    try:
        subprocess.Popen(
            ["notify-send", "-a", "Game Mode", "-t", "5000", title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass


def ipc_refresh() -> None:
    binary = shutil.which("omarchy-shell")
    if binary is None:
        fallback = "/usr/share/omarchy/bin/omarchy-shell"
        if os.path.exists(fallback):
            binary = fallback
    if binary is None:
        return
    try:
        subprocess.Popen(
            [binary, "-q", "io.github.miseriae.game-mode", "refresh"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        pass
