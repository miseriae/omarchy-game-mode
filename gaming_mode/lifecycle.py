# SPDX-License-Identifier: MIT
from __future__ import annotations
import json
import sys
from .constants import (
    CONFIG_DEFAULTS,
    COOL_EPP,
    COOL_MAX_PCT,
    COOL_MAX_PCT_MIN,
    COOL_MAX_PCT_MAX,
    DESIRED_GOVERNOR,
    SAFE_EPP,
)
from .config import load_config, save_config
from .paths import config_file
from .hardware import (
    cool_max_ok,
    cpu_profiles,
    epp,
    epp_mismatches,
    epp_supported,
    epp_supports,
    governor,
    governors,
    governors_ok,
    helper_available,
    helper_cool_pct_available,
    helper_status,
    legacy_helper_available,
    on_battery,
    ppd_get,
    ppd_set,
    profile_helper_available,
)
from .profiles import (
    apply_cool_profile,
    cancel_auto_cool,
    guard_active,
    restore_governor_profile,
    schedule_auto_cool,
    set_cpu_profile,
    set_governor,
    start_guard,
    stop_guard,
)
from .fan import recover_fan
from .state import load_state, locked, save_state, state_is_stale
from .training import recover_training, training_active
from .util import ipc_refresh, log, notify

def _activate(reason: str, allow_battery: bool) -> int:
    if training_active():
        print(
            "Training mode is active; run `gaming-mode train off` before "
            "enabling Game Mode.",
            file=sys.stderr,
        )
        return 4
    with locked():
        state = load_state()
        battery = on_battery()

        if battery and reason == "manual" and not allow_battery:
            message = (
                "On battery: open the Game Mode panel to confirm, or use "
                "`gaming-mode on --reason manual --allow-battery`."
            )
            notify(
                "Game mode needs confirmation",
                "On battery. Open the Game Mode panel to enable it.",
            )
            log().info("refused manual game mode on battery")
            print(message, file=sys.stderr)
            return 3

        if state["active"]:
            if reason not in state["reasons"]:
                state["reasons"].append(reason)
            state["battery"] = battery
            state["helper"] = helper_status()
            config = load_config()

            # Adding a reason is also a good moment to self-heal if the helper
            # was installed after the session started or the profile drifted.
            profile = state.get("cpu_profile")
            if profile not in ("cool", "max"):
                profile = "safe"
            cool_pct = state.get("cool_max_pct") or config["cool_max_pct"]
            desired_governor = "performance" if profile == "max" else DESIRED_GOVERNOR
            desired_epp = (
                "performance"
                if profile == "max"
                else COOL_EPP if profile == "cool" else SAFE_EPP
            )
            if profile_helper_available():
                if (
                    not governors_ok(desired_governor)
                    or bool(epp_mismatches(desired_epp))
                    or (profile == "cool" and not cool_max_ok(cool_pct))
                ):
                    if profile == "cool":
                        ok, error, effective = apply_cool_profile(cool_pct)
                        if ok:
                            state["cool_max_pct"] = effective
                    else:
                        ok, error = set_cpu_profile(profile)
                    if ok:
                        state["governor_managed"] = True
                        state["epp_managed"] = (
                            epp_supported() and epp_supports(desired_epp)
                        )
                    else:
                        log().warning("could not reapply CPU profile %s: %s", profile, error)
            elif legacy_helper_available() and not governors_ok(desired_governor):
                ok, error = set_governor(desired_governor)
                if ok:
                    state["governor_managed"] = True
                else:
                    log().warning("could not reapply governor %s: %s", desired_governor, error)

            if (
                config["adaptive_cool"]
                and "cool" in cpu_profiles()
                and profile != "max"
            ):
                if not guard_active():
                    ok, error = start_guard()
                    if not ok:
                        log().warning(
                            "could not start adaptive COOL guard: %s", error
                        )
            else:
                stop_guard()

            state["governor"] = governor()
            state["epp"] = epp()
            save_state(state)
            ipc_refresh()
            print(f"Game mode already active; added reason: {reason}.")
            return 0

        baseline_governor = governor()
        baseline_epp = epp()
        baseline = ppd_get()
        config = load_config()
        profiles = cpu_profiles()
        profile = config["default_cpu_profile"]
        apply_profile = profile in profiles
        if not apply_profile:
            if "safe" in profiles:
                log().warning(
                    "CPU profile %s is not supported here; using safe", profile
                )
                profile = "safe"
                apply_profile = True
            elif profiles:
                log().warning(
                    "CPU profile %s is not supported here; leaving governor/EPP untouched",
                    profile,
                )
                profile = "safe"
            else:
                log().info("No supported CPU profile is available; using PPD only")
                profile = "safe"
        cool_pct = config["cool_max_pct"]
        desired_epp = COOL_EPP if profile == "cool" else SAFE_EPP

        ppd_active = False
        if baseline:
            if ppd_set("performance"):
                ppd_active = True
            else:
                log().warning(
                    "PPD is available but performance could not be applied; "
                    "continuing with the CPU profile"
                )
        else:
            log().info("PPD unavailable; applying the CPU profile only")

        if not ppd_active and not apply_profile:
            if baseline:
                print(
                    "Could not set PPD performance and no supported CPU profile "
                    "is available.",
                    file=sys.stderr,
                )
            else:
                print(
                    "No supported power controls found (PPD unavailable and no "
                    "CPU helper/profile).",
                    file=sys.stderr,
                )
            return 4

        current_governor = governor()
        current_epp = epp()
        governor_managed = False
        epp_managed = False
        if apply_profile and profile_helper_available():
            if profile == "cool":
                ok, error, cool_pct = apply_cool_profile(cool_pct)
            else:
                ok, error = set_cpu_profile(profile)
            if ok:
                governor_managed = True
                epp_managed = epp_supported() and epp_supports(desired_epp)
            else:
                log().warning("could not apply %s CPU profile: %s", profile, error)
                cool_pct = 0
        elif apply_profile and legacy_helper_available():
            desired_legacy = "performance" if profile == "max" else DESIRED_GOVERNOR
            if current_governor != desired_legacy:
                ok, error = set_governor(desired_legacy)
                if ok:
                    governor_managed = True
                else:
                    log().warning(
                        "governor is %s; could not set %s: %s",
                        current_governor or "unknown",
                        desired_legacy,
                        error,
                    )
        elif apply_profile:
            log().warning("CPU helper is not installed; governor/EPP left unchanged")

        current_governor = governor()
        current_epp = epp()
        helper = helper_status()
        cool_ok = profile == "cool" and cool_max_ok(cool_pct)

        state.update(
            {
                "active": True,
                "reasons": [reason],
                "ppd": "performance" if ppd_active else "",
                "baseline": baseline if ppd_active else "",
                "governor": current_governor,
                "epp": current_epp,
                "governor_baseline": baseline_governor,
                "epp_baseline": baseline_epp,
                "battery": battery,
                "cpu_profile": (
                    "cool" if profile == "cool" else ("max" if profile == "max" else "auto")
                ),
                "cool_max_pct": cool_pct if profile == "cool" else 0,
                "helper": helper,
                "governor_managed": governor_managed,
                "epp_managed": epp_managed,
            }
        )
        save_state(state)
        ipc_refresh()

        auto_cool_delay = config["auto_cool_delay_s"]
        if (
            config["adaptive_cool"]
            and "cool" in profiles
            and profile != "max"
        ):
            ok, error = start_guard()
            if ok:
                cancel_auto_cool()
                log().info("adaptive COOL guard enabled")
            else:
                log().warning("could not start adaptive COOL guard: %s", error)
                if profile == "safe" and auto_cool_delay > 0:
                    ok, error = schedule_auto_cool(auto_cool_delay)
                    if not ok:
                        log().warning("could not schedule automatic COOL: %s", error)
                else:
                    cancel_auto_cool()
        else:
            if profile == "safe" and auto_cool_delay > 0 and "cool" in profiles:
                ok, error = schedule_auto_cool(auto_cool_delay)
                if not ok:
                    log().warning("could not schedule automatic COOL: %s", error)
                else:
                    log().info(
                        "scheduled automatic COOL in %s seconds", auto_cool_delay
                    )
            else:
                cancel_auto_cool()

        cpu_problem = apply_profile and (
            not governors_ok("performance" if profile == "max" else DESIRED_GOVERNOR)
            or bool(epp_mismatches(desired_epp))
            or (profile == "cool" and not cool_ok)
        )
        if helper == "installed" and not apply_profile:
            cpu_problem = True
        if cpu_problem:
            if helper == "legacy":
                detail = (
                    "The CPU helper is outdated and cannot set EPP. Reinstall it "
                    "with `gaming-mode install-helper`, then `gaming-mode cpu auto`."
                )
            elif not apply_profile:
                detail = (
                    "No supported CPU profile was found for this machine. "
                    "Run `gaming-mode doctor` for details."
                )
            elif helper == "absent":
                detail = (
                    "The CPU helper is not installed. Run `gaming-mode install-helper` "
                    "in a terminal, then `gaming-mode cpu auto`."
                )
            else:
                detail = (
                    "The %s CPU profile was not fully applied. Run "
                    "`gaming-mode cpu auto` or reinstall the helper."
                    % ("COOL" if profile == "cool" else "safe")
                )
            notify("Game mode: CPU profile not fully applied", detail)

        if battery:
            notify(
                "Game mode on battery",
                "Performance profile active; battery will drain faster.",
            )

        print(f"Game mode on (reason: {reason}).")
        return 0


def _deactivate(force: bool, reason: str | None, quiet: bool = False) -> int:
    with locked():
        state = load_state()
        if not state["active"]:
            if not quiet:
                print("Game mode is already off.")
            return 0

        reasons = list(state["reasons"])
        if force:
            reasons = []
        elif reason:
            reasons = [item for item in reasons if item != reason]
        else:
            reasons = []

        if reasons:
            state["reasons"] = reasons
            state["battery"] = on_battery()
            state["helper"] = helper_status()
            save_state(state)
            ipc_refresh()
            if not quiet:
                print("Game mode remains active (%s)." % ", ".join(reasons))
            return 0

        actual = ppd_get()
        baseline = state.get("baseline") or ""
        baseline_governor = state.get("governor_baseline") or ""
        baseline_epp = state.get("epp_baseline") or ""
        if actual == "performance" and baseline:
            if not ppd_set(baseline):
                log().warning("failed to restore PPD baseline %s", baseline)
        elif actual and baseline and actual != baseline:
            log().info(
                "PPD profile changed externally to %s; not restoring %s",
                actual,
                baseline,
            )

        if (
            state.get("governor_managed")
            or state.get("epp_managed")
            or state.get("cpu_profile") in ("cool", "max")
            or (helper_available() and "performance" in governors())
            or (
                helper_available()
                and (state.get("governor_baseline") or state.get("epp_baseline"))
            )
        ):
            if helper_available():
                restore_governor = (
                    DESIRED_GOVERNOR if actual else (baseline_governor or DESIRED_GOVERNOR)
                )
                restore_epp = "" if actual else baseline_epp
                ok, error = restore_governor_profile(
                    restore_governor, restore_epp
                )
                if error:
                    log().warning("CPU restore: %s", error)
                if not ok:
                    log().warning("could not restore governor profile: %s", error)
            else:
                log().warning(
                    "governor/EPP changed but the CPU helper is not installed; "
                    "install it with `gaming-mode install-helper`"
                )

        cancel_auto_cool()
        stop_guard()
        state.update(
            {
                "active": False,
                "reasons": [],
                "ppd": "",
                "governor": governor(),
                "epp": epp(),
                "battery": on_battery(),
                "cpu_profile": "auto",
                "cool_max_pct": 0,
                "helper": helper_status(),
                "governor_managed": False,
                "epp_managed": False,
                "governor_baseline": "",
                "epp_baseline": "",
            }
        )
        save_state(state)
        ipc_refresh()
        if not quiet:
            print("Game mode off.")
        return 0


def _set_cpu_profile(mode: str, allow_battery: bool, automatic: bool = False) -> int:
    if training_active():
        print(
            "Training mode owns the CPU profile; run `gaming-mode train off` first.",
            file=sys.stderr,
        )
        return 4
    with locked():
        state = load_state()
        if not state["active"]:
            if automatic:
                return 0
            print("Game mode must be active before changing the CPU profile.", file=sys.stderr)
            return 4

        if automatic:
            if mode == "cool" and state.get("cpu_profile") != "auto":
                return 0
            if mode == "auto" and state.get("cpu_profile") != "cool":
                return 0
            if mode == "max":
                return 0
        else:
            cancel_auto_cool()
            stop_guard()

        if mode == "cool":
            config = load_config()
            ok, error, effective = apply_cool_profile(config["cool_max_pct"])
            if not ok:
                if "not installed" in error or "does not support" in error:
                    print(
                        "The COOL CPU profile needs the current CPU helper. "
                        "Run `gaming-mode install-helper` in a terminal.",
                        file=sys.stderr,
                    )
                    return 5
                print(f"Could not set the COOL CPU profile: {error}", file=sys.stderr)
                return 4

            state.update(
                {
                    "cpu_profile": "cool",
                    "cool_max_pct": effective,
                    "governor_managed": True,
                    "epp_managed": epp_supported() and epp_supports(COOL_EPP),
                    "governor": governor(),
                    "epp": epp(),
                    "helper": helper_status(),
                }
            )
            save_state(state)
            ipc_refresh()
            print(
                "CPU profile cool (powersave governor, EPP %s, %s%% max frequency)."
                % (COOL_EPP if epp_supports(COOL_EPP) else "n/a", effective)
            )
            return 0

        if mode == "max":
            if on_battery() and not allow_battery:
                message = (
                    "On battery: the performance profile will drain faster. "
                    "Use --allow-battery after confirming in the panel."
                )
                notify("MAX CPU needs confirmation", "On battery. Confirm in the Game Mode panel.")
                print(message, file=sys.stderr)
                return 3

            if profile_helper_available():
                ok, error = set_cpu_profile("max")
            elif legacy_helper_available():
                ok, error = set_governor("performance")
            else:
                print(
                    "CPU helper is not installed. Run `gaming-mode install-helper` "
                    "in a terminal.",
                    file=sys.stderr,
                )
                return 5

            if not ok:
                print(f"Could not set the MAX CPU profile: {error}", file=sys.stderr)
                return 4

            state.update(
                {
                    "cpu_profile": "max",
                    "cool_max_pct": 0,
                    "governor_managed": True,
                    "epp_managed": (
                        epp_supported()
                        and profile_helper_available()
                        and epp_supports("performance")
                    ),
                    "governor": governor(),
                    "epp": epp(),
                    "helper": helper_status(),
                }
            )
            save_state(state)
            ipc_refresh()
            print("CPU override on (performance governor/EPP).")
            return 0

        if profile_helper_available():
            ok, error = set_cpu_profile("safe")
        elif legacy_helper_available():
            ok, error = set_governor(DESIRED_GOVERNOR)
        else:
            print(
                "CPU helper is not installed. Run `gaming-mode install-helper` "
                "in a terminal.",
                file=sys.stderr,
            )
            return 5

        if not ok:
            log().warning("could not set safe CPU profile: %s", error)

        state.update(
            {
                "cpu_profile": "auto",
                "cool_max_pct": 0,
                "governor_managed": True,
                "epp_managed": (
                    epp_supported()
                    and profile_helper_available()
                    and epp_supports(SAFE_EPP)
                ),
                "governor": governor(),
                "epp": epp(),
                "helper": helper_status(),
            }
        )
        save_state(state)
        ipc_refresh()
        print("CPU profile auto (powersave governor).")
        return 0


def cmd_config(args: argparse.Namespace) -> int:
    config = load_config()
    if args.action == "set" and training_active():
        print(
            "Training mode is active; run `gaming-mode train off` before "
            "changing Game Mode defaults.",
            file=sys.stderr,
        )
        return 4
    if args.action == "show":
        out = {"path": str(config_file()), **config}
        print(json.dumps(out, indent=2, sort_keys=True))
        return 0

    key = args.key or ""
    value = args.value
    if key not in CONFIG_DEFAULTS or value is None:
        print(
            "Usage: gaming-mode config set default_cpu_profile safe|cool\n"
            "       gaming-mode config set auto_cool_delay_s 0..300\n"
            "       gaming-mode config set adaptive_cool true|false\n"
            "       gaming-mode config set cpu_pressure_max 5..50\n"
            "       gaming-mode config set gpu_busy_min 30..90\n"
            "       gaming-mode config set gpu_source auto|nvidia|amd|intel|none\n"
            "       gaming-mode config set cool_max_pct 50..95",
            file=sys.stderr,
        )
        return 2

    if key == "default_cpu_profile":
        text = str(value)
        if text not in ("safe", "cool"):
            print("default_cpu_profile must be safe or cool", file=sys.stderr)
            return 2
        config[key] = text
    elif key == "adaptive_cool":
        text = str(value).lower()
        if text in ("1", "true", "yes", "on"):
            config[key] = True
        elif text in ("0", "false", "no", "off"):
            config[key] = False
        else:
            print("adaptive_cool must be true or false", file=sys.stderr)
            return 2
    elif key == "gpu_source":
        text = str(value)
        if text not in ("auto", "nvidia", "amd", "intel", "none"):
            print("gpu_source must be auto, nvidia, amd, intel, or none", file=sys.stderr)
            return 2
        config[key] = text
    elif key in ("cpu_pressure_max", "gpu_busy_min", "cool_max_pct"):
        try:
            number = int(value)
        except ValueError:
            print("%s must be an integer" % key, file=sys.stderr)
            return 2
        if key == "cpu_pressure_max":
            low, high = 5, 50
        elif key == "gpu_busy_min":
            low, high = 30, 90
        else:
            low, high = COOL_MAX_PCT_MIN, COOL_MAX_PCT_MAX
        if number < low or number > high:
            print("%s must be between %s and %s" % (key, low, high), file=sys.stderr)
            return 2
        config[key] = number
    else:
        try:
            delay = int(value)
        except ValueError:
            print("auto_cool_delay_s must be an integer", file=sys.stderr)
            return 2
        if delay < 0 or delay > 300:
            print("auto_cool_delay_s must be between 0 and 300", file=sys.stderr)
            return 2
        config[key] = delay

    save_config(config)
    state = load_state()

    if (
        key == "cool_max_pct"
        and config[key] != COOL_MAX_PCT
        and not helper_cool_pct_available()
    ):
        print(
            "Installed helper supports only 80%% COOL; reinstall the helper "
            "to use %s%%." % config[key],
            file=sys.stderr,
        )

    if (
        key == "cool_max_pct"
        and state.get("active")
        and state.get("cpu_profile") == "cool"
        and "cool" in cpu_profiles()
    ):
        _set_cpu_profile("cool", False, automatic=False)
        state = load_state()
        if (
            state.get("cool_max_pct") != config[key]
            and helper_cool_pct_available()
        ):
            print(
                "The installed helper/polkit rule applied 80%% COOL; reinstall "
                "the helper to use %s%%." % config[key],
                file=sys.stderr,
            )

    if (
        state.get("active")
        and config["adaptive_cool"]
        and "cool" in cpu_profiles()
        and state.get("cpu_profile") in ("auto", "cool")
    ):
        stop_guard()
        ok, error = start_guard()
        if not ok:
            log().warning("could not restart adaptive COOL guard: %s", error)
            if (
                state.get("cpu_profile") == "auto"
                and config["auto_cool_delay_s"] > 0
            ):
                auto_ok, auto_error = schedule_auto_cool(config["auto_cool_delay_s"])
                if not auto_ok:
                    log().warning(
                        "could not schedule automatic COOL: %s", auto_error
                    )
            else:
                cancel_auto_cool()
        else:
            cancel_auto_cool()
    elif key in (
        "adaptive_cool",
        "auto_cool_delay_s",
        "cpu_pressure_max",
        "gpu_busy_min",
        "gpu_source",
        "cool_max_pct",
    ):
        stop_guard()
        if key in ("auto_cool_delay_s", "adaptive_cool"):
            if (
                state.get("active")
                and state.get("cpu_profile") == "auto"
                and config["auto_cool_delay_s"] > 0
                and "cool" in cpu_profiles()
            ):
                ok, error = schedule_auto_cool(config["auto_cool_delay_s"])
                if not ok:
                    log().warning("could not schedule automatic COOL: %s", error)
            elif config["auto_cool_delay_s"] == 0:
                cancel_auto_cool()

    ipc_refresh()
    print("%s = %s" % (key, config[key]))
    return 0


def cmd_recover(args: argparse.Namespace) -> int:
    training_rc = recover_training(quiet=True)
    fan_rc = recover_fan(quiet=True)
    state = load_state()
    if not state["active"]:
        return max(training_rc, fan_rc)
    if not state_is_stale(state):
        log().info("recover: state belongs to the current boot; leaving it active")
        return max(training_rc, fan_rc)
    log().info("recovering stale game mode state: %s", state.get("reasons"))
    rc = _deactivate(True, None, quiet=True)
    return max(training_rc, fan_rc, rc)
