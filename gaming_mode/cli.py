# SPDX-License-Identifier: MIT
from __future__ import annotations
import argparse
import json
import os
import sys
from .constants import APP, CPU_PROFILES, VERSION
from .doctor import cmd_doctor
from .fan import (
    fan_boost_off,
    fan_boost_on,
    fan_status,
    recover_fan,
)
from .guard import cmd_guard
from .lifecycle import (
    _activate,
    _deactivate,
    _set_cpu_profile,
    cmd_config,
    cmd_recover,
)
from .paths import plugin_root
from .profiles import cancel_auto_cool, stop_guard
from .state import load_state
from .status import format_status, status_payload
from .training import (
    recover_training,
    train_guard,
    train_off,
    train_on,
    train_status,
    training_active,
)
from .util import log

def cmd_on(args: argparse.Namespace) -> int:
    return _activate(args.reason, args.allow_battery)


def cmd_off(args: argparse.Namespace) -> int:
    return _deactivate(args.force, args.reason)


def cmd_toggle(args: argparse.Namespace) -> int:
    state = load_state()
    if state["active"] and args.reason in state["reasons"]:
        return _deactivate(False, args.reason)
    return _activate(args.reason, args.allow_battery)


def cmd_cpu(args: argparse.Namespace) -> int:
    return _set_cpu_profile(
        args.mode, args.allow_battery, getattr(args, "automatic", False)
    )


def cmd_status(args: argparse.Namespace) -> int:
    payload = status_payload(thermal=args.thermal)
    if args.json:
        print(json.dumps(payload, indent=2, sort_keys=True))
    else:
        print(format_status(payload))
    return 0


def cmd_train_recover(args: argparse.Namespace) -> int:
    return recover_training()


def cmd_fan_recover(args: argparse.Namespace) -> int:
    return recover_fan()


def _run_sudo_script(script_name: str) -> int:
    script = plugin_root() / "helper" / script_name
    if not script.is_file():
        print(f"Helper script not found: {script}", file=sys.stderr)
        return 1
    if not sys.stdout.isatty():
        print(
            f"Run this in a terminal: sudo bash {script}",
            file=sys.stderr,
        )
        return 1
    try:
        os.execvp("sudo", ["sudo", "bash", str(script)])
    except OSError as exc:
        print(f"Could not run sudo: {exc}", file=sys.stderr)
        return 1


def cmd_install_helper(args: argparse.Namespace) -> int:
    return _run_sudo_script("install.sh")


def cmd_uninstall_helper(args: argparse.Namespace) -> int:
    if training_active():
        print(
            "Training mode is active. Run `gaming-mode train off` before "
            "removing the helper.",
            file=sys.stderr,
        )
        return 1
    # Do not change the session if the privileged script cannot run (missing
    # helper or no terminal for sudo).
    script = plugin_root() / "helper" / "uninstall.sh"
    if not script.is_file() or not sys.stdout.isatty():
        return _run_sudo_script("uninstall.sh")

    # Restore the session before the helper disappears. Otherwise an active
    # guard keeps trying to repair a profile that no longer exists.
    state = load_state()
    if state.get("active"):
        rc = _deactivate(True, None)
        if rc != 0:
            print(
                "Warning: could not turn off game mode cleanly; continuing "
                "with helper removal.",
                file=sys.stderr,
            )
    stop_guard()
    cancel_auto_cool()
    return _run_sudo_script("uninstall.sh")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP,
        description="Session-scoped game mode for Omarchy laptops and desktops.",
    )
    parser.add_argument("--version", action="version", version=f"{APP} {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    on = sub.add_parser("on", help="enable game mode")
    on.add_argument(
        "--reason",
        choices=("manual", "gamemode"),
        default="manual",
        help="who requested game mode (default: manual)",
    )
    on.add_argument(
        "--allow-battery",
        action="store_true",
        help="allow manual game mode on battery",
    )
    on.set_defaults(func=cmd_on)

    off = sub.add_parser("off", help="disable game mode")
    off.add_argument(
        "--reason",
        choices=("manual", "gamemode"),
        default=None,
        help="remove only this reason",
    )
    off.add_argument("--force", action="store_true", help="remove every reason")
    off.set_defaults(func=cmd_off)

    toggle = sub.add_parser("toggle", help="toggle the manual reason")
    toggle.add_argument(
        "--reason",
        choices=("manual", "gamemode"),
        default="manual",
    )
    toggle.add_argument("--allow-battery", action="store_true")
    toggle.set_defaults(func=cmd_toggle)

    cpu = sub.add_parser("cpu", help="set the session CPU profile (auto, cool, max)")
    cpu.add_argument("mode", choices=CPU_PROFILES)
    cpu.add_argument("--allow-battery", action="store_true")
    cpu.add_argument("--automatic", action="store_true", help=argparse.SUPPRESS)
    cpu.set_defaults(func=cmd_cpu)

    status = sub.add_parser("status", help="show the current state")
    status.add_argument("--json", action="store_true", help="JSON output")
    status.add_argument("--thermal", action="store_true", help="include live GPU/CPU data")
    status.set_defaults(func=cmd_status)

    config = sub.add_parser("config", help="show or set persistent defaults")
    config.add_argument("action", choices=("show", "set"))
    config.add_argument("key", nargs="?")
    config.add_argument("value", nargs="?")
    config.set_defaults(func=cmd_config)

    doctor = sub.add_parser("doctor", help="check helper, profiles, GameMode, and telemetry")
    doctor.add_argument("--json", action="store_true", help="also print a JSON summary")
    doctor.add_argument(
        "--json-only",
        action="store_true",
        help="print only the JSON summary (for scripts)",
    )
    doctor.set_defaults(func=cmd_doctor)

    guard = sub.add_parser("guard", help="run the adaptive COOL guard (internal)")
    guard.set_defaults(func=cmd_guard)

    recover = sub.add_parser("recover", help="clear a stale active state")
    recover.set_defaults(func=cmd_recover)

    install = sub.add_parser("install-helper", help="install the narrow systemd/polkit helper")
    install.set_defaults(func=cmd_install_helper)

    uninstall = sub.add_parser("uninstall-helper", help="remove the helper")
    uninstall.set_defaults(func=cmd_uninstall_helper)

    train = sub.add_parser(
        "train", help="run model training with reversible CPU/GPU caps"
    )
    train_sub = train.add_subparsers(dest="train_action", required=True)

    train_on_parser = train_sub.add_parser(
        "on", help="apply the training profile and start the safety guard"
    )
    train_on_parser.set_defaults(func=train_on)

    train_off_parser = train_sub.add_parser(
        "off", help="stop the guard and restore CPU/PPD/GPU baselines"
    )
    train_off_parser.add_argument(
        "--force",
        action="store_true",
        help="restore even if a GPU compute process is still running",
    )
    train_off_parser.set_defaults(func=train_off)

    train_status_parser = train_sub.add_parser(
        "status", help="show the training mode state"
    )
    train_status_parser.add_argument("--json", action="store_true")
    train_status_parser.set_defaults(func=train_status)

    train_recover_parser = train_sub.add_parser(
        "recover", help="restore a stale training state after a reboot"
    )
    train_recover_parser.set_defaults(func=cmd_train_recover)

    train_guard_parser = train_sub.add_parser(
        "guard", help=argparse.SUPPRESS
    )
    train_guard_parser.set_defaults(func=train_guard)

    fan = sub.add_parser(
        "fan", help="temporary ASUS fan-curve boost, independent of Game Mode"
    )
    fan_sub = fan.add_subparsers(dest="fan_action", required=True)

    fan_status_parser = fan_sub.add_parser(
        "status", help="show the fan boost state"
    )
    fan_status_parser.add_argument("--json", action="store_true")
    fan_status_parser.set_defaults(func=fan_status)

    fan_boost_parser = fan_sub.add_parser(
        "boost", help="enable or restore the aggressive fan preset"
    )
    fan_boost_parser.add_argument("state", choices=("on", "off"))
    fan_boost_parser.set_defaults(func=lambda args: (
        fan_boost_on(args) if args.state == "on" else fan_boost_off(args)
    ))

    fan_recover_parser = fan_sub.add_parser(
        "recover", help="restore a stale fan boost after a reboot"
    )
    fan_recover_parser.set_defaults(func=cmd_fan_recover)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        log().exception("unhandled error: %s", exc)
        print(f"{APP}: {exc}", file=sys.stderr)
        return 1
