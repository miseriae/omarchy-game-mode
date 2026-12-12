# SPDX-License-Identifier: MIT
from __future__ import annotations
import json
import os
import re
import shlex
import shutil
from pathlib import Path
from .config import load_config
from .constants import COOL_MAX_PCT, HELPER_PROFILE_UNIT, HELPER_RULE, VERSION
from .hardware import (
    cpu_capabilities,
    gpu_capabilities,
    helper_capabilities,
    helper_cool_available,
    gpu_helper_available,
    helper_cool_pct_available,
    helper_restore_epp_available,
    helper_status,
    power_management_info,
    power_supply_summary,
)
from .paths import config_file, plugin_root, state_file
from .profiles import auto_cool_active, guard_active
from .fan import load_fan_state
from .status import _fmt, status_payload
from .training import load_training_state, training_active
from .telemetry import hypr_monitors
from .util import read_text, run

def omarchy_agents_info(
    shell_path: Path | None = None, manifest_path: Path | None = None
) -> dict:
    """Return Omarchy Agents widget provider/refresh state, when present."""
    shell_path = shell_path or (Path.home() / ".config/omarchy/shell.json")
    manifest_path = manifest_path or Path(
        "/usr/share/omarchy/shell/plugins/agents/manifest.json"
    )
    try:
        shell = json.loads(shell_path.read_text(encoding="utf-8"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"present": False}

    entry = None
    for section in shell.get("bar", {}).get("layout", {}).values():
        if not isinstance(section, list):
            continue
        for item in section:
            if isinstance(item, dict) and item.get("id") == "omarchy.agents":
                entry = item
                break
        if entry:
            break
    if not entry:
        return {"present": False}

    defaults = (
        manifest.get("barWidget", {}).get("defaults", {}).get("providers", {})
    )
    settings = entry.get("providers") if isinstance(entry.get("providers"), dict) else {}
    enabled = 0
    for provider in set(defaults) | set(settings):
        configured = settings.get(provider)
        if not isinstance(configured, dict) or configured.get("enabled") is not False:
            enabled += 1
    try:
        refresh = int(entry.get("refreshIntervalSec", 900))
    except (TypeError, ValueError):
        refresh = 900
    return {
        "present": True,
        "enabled": enabled,
        "refresh": max(30, min(3600, refresh)),
    }


def ppd_actions() -> dict[str, bool]:
    proc = run(["powerprofilesctl", "list-actions"], 2.0)
    actions: dict[str, bool] = {}
    if proc.returncode != 0:
        return actions
    current = ""
    for line in proc.stdout.splitlines():
        match = re.match(r"^Name:\s*(\S+)\s*$", line)
        if match:
            current = match.group(1)
            actions.setdefault(current, False)
            continue
        match = re.match(r"^Enabled:\s*(True|False)\s*$", line, re.I)
        if match and current:
            actions[current] = match.group(1).lower() == "true"
    return actions


def shader_cache_paths() -> list[Path]:
    home = Path.home()
    candidates = [
        home / ".steam/steam/steamapps/shadercache",
        home / ".local/share/Steam/steamapps/shadercache",
        home / ".cache/nvidia/GLCache",
    ]
    for pattern in (
        "Games/*/vkd3d-proton.cache",
        "Games/*/*/vkd3d-proton.cache",
        "Games/*/*/*/vkd3d-proton.cache",
    ):
        candidates.extend(home.glob(pattern))
    unique: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        if not path.exists():
            continue
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def _doctor_line(lines: list[str], level: str, message: str) -> None:
    lines.append(f"[{level.upper()}] {message}")


def cmd_doctor(args: argparse.Namespace) -> int:
    lines: list[str] = []
    fails = 0
    config = load_config()
    _doctor_line(lines, "ok", f"gaming-mode {VERSION}")
    _doctor_line(
        lines,
        "ok",
        "config: default=%s auto_cool=%ss adaptive=%s cool_cap=%s%% (%s)"
        % (
            config["default_cpu_profile"],
            config["auto_cool_delay_s"],
            "on" if config["adaptive_cool"] else "off",
            config["cool_max_pct"],
            config_file(),
        ),
    )

    config_path = config_file()
    if config_path.is_file():
        try:
            raw_config = json.loads(config_path.read_text(encoding="utf-8"))
            if not isinstance(raw_config, dict):
                _doctor_line(lines, "warn", "config is not a JSON object: %s" % config_path)
                fails += 1
        except (OSError, ValueError) as exc:
            _doctor_line(
                lines,
                "warn",
                "config is not valid JSON: %s (%s)" % (config_path, exc),
            )
            fails += 1

    state_path = state_file()
    if state_path.is_file():
        try:
            raw_state = json.loads(state_path.read_text(encoding="utf-8"))
            if not isinstance(raw_state, dict):
                _doctor_line(lines, "warn", "state is not a JSON object: %s" % state_path)
                fails += 1
        except (OSError, ValueError) as exc:
            _doctor_line(
                lines,
                "warn",
                "state is not valid JSON: %s (%s)" % (state_path, exc),
            )
            fails += 1

    cli_link = Path.home() / ".local/bin/gaming-mode"
    expected_cli = plugin_root() / "bin/gaming-mode"
    if not cli_link.exists():
        _doctor_line(lines, "warn", "CLI link is missing; re-run install-user.sh")
    elif expected_cli.exists() and cli_link.resolve() != expected_cli.resolve():
        _doctor_line(
            lines,
            "warn",
            "CLI link points to %s instead of %s" % (cli_link.resolve(), expected_cli),
        )
    for unit_name in (
        "gaming-mode-recover.service",
        "gaming-mode-guard.service",
    ):
        unit_path = Path.home() / ".config/systemd/user" / unit_name
        if not unit_path.is_file():
            _doctor_line(
                lines,
                "warn",
                "user unit missing: %s; re-run install-user.sh" % unit_path,
            )

    helper = helper_status()
    if helper == "installed":
        caps = helper_capabilities()
        detail = "CPU helper installed (v%s" % (caps.get("version") or "?")
        if helper_cool_available():
            detail += "; safe/cool/max"
            detail += "; COOL percentage)" if helper_cool_pct_available() else "; COOL fixed at 80%)"
        else:
            detail += "; safe/max; COOL unavailable)"
        if caps.get("restore_epp"):
            detail += "; restore profiles"
        _doctor_line(lines, "ok", detail)
        if config["default_cpu_profile"] == "cool" and not helper_cool_available():
            _doctor_line(
                lines,
                "warn",
                "default profile is COOL but the installed helper cannot apply it",
            )
            fails += 1
        if (
            config["cool_max_pct"] != COOL_MAX_PCT
            and not helper_cool_pct_available()
        ):
            _doctor_line(
                lines,
                "warn",
                "configured COOL cap %s%% needs a 0.6.0 helper; 80%% will be applied"
                % config["cool_max_pct"],
            )
        if not helper_restore_epp_available() or not gpu_helper_available():
            _doctor_line(
                lines,
                "warn",
                "training mode needs helper capability v3 and the GPU power helper; "
                "re-run `gaming-mode install-helper`",
            )
    elif helper == "legacy":
        _doctor_line(
            lines,
            "warn",
            "legacy CPU helper; reinstall with install-helper for EPP/COOL",
        )
    else:
        _doctor_line(
            lines,
            "warn",
            "CPU helper is not installed; PPD performance still works, "
            "but safe/COOL/MAX CPU profiles are unavailable",
        )

    if helper == "installed" and not HELPER_PROFILE_UNIT.is_file():
        _doctor_line(lines, "warn", "CPU profile systemd unit is missing")
        fails += 1
    if not HELPER_RULE.is_file():
        _doctor_line(
            lines,
            "warn",
            "polkit rule is root-only/not visible to the user; cannot verify. "
            "Reinstall the helper if privileged profile starts fail.",
        )

    fan_state = load_fan_state()
    if fan_state.get("active"):
        _doctor_line(
            lines,
            "warn",
            "fan boost: ON (%s); ASUS curves are custom until restored"
            % (fan_state.get("preset") or "custom"),
        )
    else:
        _doctor_line(lines, "ok", "fan boost: off (ASUS auto)")

    training_state = load_training_state()
    if training_active():
        _doctor_line(
            lines,
            "ok" if not training_state.get("emergency") else "warn",
            "training mode: ON (%s%s)"
            % (
                training_state.get("phase") or "?",
                ", emergency" if training_state.get("emergency") else "",
            ),
        )
    else:
        _doctor_line(lines, "ok", "training mode: off")

    payload = status_payload(thermal=True)
    active = bool(payload.get("active"))
    capabilities = payload.get("capabilities") or {}
    platform = capabilities.get("platform") or {}
    kernel = capabilities.get("kernel") or {}
    profile = capabilities.get("platform_profile") or {}
    if platform.get("vendor") or platform.get("product"):
        _doctor_line(
            lines,
            "ok",
            "platform: %s %s; board %s; BIOS %s; kernel %s"
            % (
                platform.get("vendor") or "?",
                platform.get("product") or "?",
                platform.get("board") or "?",
                platform.get("bios") or "?",
                kernel.get("release") or "?",
            ),
        )
    if profile.get("profile"):
        _doctor_line(
            lines,
            "ok",
            "platform profile: %s%s"
            % (
                profile.get("profile"),
                " (" + ", ".join(profile.get("choices") or []) + ")"
                if profile.get("choices")
                else "",
            ),
        )
    supplies = power_supply_summary()
    ac_supplies = [
        supply["name"]
        for supply in supplies
        if supply.get("type") != "Battery" and supply.get("online") == "1"
    ]
    has_battery = any(
        supply.get("type") == "Battery"
        and supply.get("present") not in ("0", "false")
        for supply in supplies
    )
    battery_text = (
        "on battery"
        if payload.get("battery")
        else ("present" if has_battery else "none")
    )
    _doctor_line(
        lines,
        "ok",
        "battery: %s; AC online: %s"
        % (battery_text, ", ".join(ac_supplies) or "none"),
    )
    if not Path("/proc/pressure/cpu").is_file():
        _doctor_line(
            lines,
            "warn",
            "CPU pressure/PSI is unavailable; adaptive COOL cannot sample",
        )
    power = power_management_info()
    conflicting = [
        name
        for name, enabled in power.items()
        if enabled and name != "ppd"
    ]
    if power.get("ppd"):
        _doctor_line(lines, "ok", "PPD service is active")
    for name in conflicting:
        _doctor_line(
            lines,
            "warn",
            "%s is active and may override the gaming-mode governor/EPP"
            % name.replace("_", "-"),
        )
    vendor_tools = [
        name.replace("_", "-")
        for name, present in (capabilities.get("tools") or {}).items()
        if name
        in (
            "tlp",
            "tuned",
            "auto_cpufreq",
            "system76_power",
            "framework_tool",
            "legion_laptop",
            "msi_ec",
            "hp_wmi",
            "dell_smm_hwmon",
            "tuxedo_io",
        )
        and present
    ]
    if vendor_tools:
        _doctor_line(lines, "ok", "vendor tools/modules: " + ", ".join(vendor_tools))
    cpu_caps = capabilities.get("cpu") or cpu_capabilities()
    gpu_caps = capabilities.get("gpu") or gpu_capabilities()
    tools = capabilities.get("tools") or {}
    profiles = payload.get("cpu_profiles") or cpu_caps.get("profiles") or []

    _doctor_line(
        lines,
        "ok",
        "CPU: %s %s; EPP %s; profiles %s"
        % (
            cpu_caps.get("vendor") or "?",
            cpu_caps.get("driver") or "?",
            cpu_caps.get("epp") or "n/a",
            ", ".join(profiles) or "none",
        ),
    )
    policies = cpu_caps.get("policies") or []
    policy_governors = sorted(set(cpu_caps.get("governors") or []))
    policy_epps = sorted(set(cpu_caps.get("epps") or []))
    if policies:
        _doctor_line(
            lines,
            "ok",
            "CPU policies: %s; governor %s; EPP %s"
            % (
                len(policies),
                ", ".join(policy_governors) or "?",
                ", ".join(policy_epps) or "n/a",
            ),
        )
    if len(policy_governors) > 1 or len(policy_epps) > 1:
        _doctor_line(
            lines,
            "warn",
            "CPU policies disagree; the guard repairs all policies, but the "
            "display shows the first policy's values",
        )
        if payload.get("active"):
            fails += 1
    if not cpu_caps.get("epp_supported"):
        _doctor_line(
            lines,
            "ok",
            "EPP is not exposed; governor and max-frequency controls only",
        )
    if not profiles:
        _doctor_line(
            lines,
            "warn",
            "no managed CPU profiles are available on this system; "
            "game mode will still switch PPD",
        )

    if tools.get("gamemode"):
        gamemode = run(["gamemoded", "-s"], 2.0).stdout.strip() or "unknown"
        _doctor_line(lines, "ok", f"GameMode daemon: {gamemode}")
    else:
        gamemode = "not installed"
        _doctor_line(
            lines,
            "ok",
            "GameMode daemon: not installed (manual toggle and keybind still work)",
        )

    gamemode_ini = Path(os.path.expanduser("~/.config/gamemode.ini"))
    if gamemode_ini.is_file():
        text = read_text(gamemode_ini)
        if re.search(r"^\s*(desiredgov|defaultgov)\s*=", text, re.M):
            _doctor_line(
                lines,
                "warn",
                "gamemode.ini sets desiredgov/defaultgov; GameMode's cpugovctl is not authorized. "
                "The gaming-mode helper already sets the governor; remove those keys to reduce daemon errors.",
            )
        if "gaming-mode" not in text or "[custom]" not in text:
            _doctor_line(
                lines,
                "warn",
                "gamemode.ini custom start/end hooks are missing; re-run install-user.sh",
            )
        missing_hooks = set()
        for line in text.splitlines():
            match = re.match(r"^\s*(?:start|end)\s*=\s*(.+?)\s*$", line)
            if not match:
                continue
            try:
                argv = shlex.split(match.group(1))
            except ValueError:
                _doctor_line(
                    lines,
                    "warn",
                    "gamemode.ini hook is not parseable: %s" % line.strip(),
                )
                fails += 1
                continue
            if not argv:
                continue
            executable = argv[0]
            if not os.path.isabs(executable):
                executable = shutil.which(executable) or executable
            if not Path(executable).is_file():
                missing_hooks.add(executable)
        for executable in sorted(missing_hooks):
            _doctor_line(
                lines,
                "warn",
                "gamemode.ini hook points to a missing executable: %s" % executable,
            )
            fails += 1
    elif tools.get("gamemode"):
        _doctor_line(lines, "warn", "~/.config/gamemode.ini is missing")

    actions = ppd_actions()
    if "amdgpu_panel_power" in actions:
        _doctor_line(
            lines,
            "ok",
            "PPD panel power savings available (%s)"
            % ("enabled" if actions["amdgpu_panel_power"] else "disabled"),
        )
    elif actions:
        _doctor_line(lines, "ok", "PPD actions available; no AMD panel power action")

    if tools.get("sched_ext"):
        sched_state = read_text("/sys/kernel/sched_ext/state") or "?"
        _doctor_line(
            lines,
            "ok",
            "sched_ext present (state %s); %s"
            % (
                sched_state,
                "scx_lavd installed" if tools.get("scx_lavd") else "scx_lavd not installed (optional)",
            ),
        )
    else:
        _doctor_line(lines, "ok", "sched_ext not exposed (optional)")

    agents = omarchy_agents_info()
    if agents.get("present"):
        if agents["enabled"] > 4 and agents["refresh"] <= 900:
            _doctor_line(
                lines,
                "warn",
                "Omarchy Agents refresh uses %s providers every %ss; "
                "the 4.5 refresh burst can cause game frame hitches. "
                "Disable unused providers or raise refreshIntervalSec."
                % (agents["enabled"], agents["refresh"]),
            )
        else:
            _doctor_line(
                lines,
                "ok",
                "Omarchy Agents limited to %s providers every %ss"
                % (agents["enabled"], agents["refresh"]),
            )

    caches = shader_cache_paths()
    if caches:
        _doctor_line(
            lines,
            "ok",
            "shader caches present: " + ", ".join(str(path) for path in caches),
        )
    else:
        _doctor_line(lines, "ok", "no known shader cache directories (optional)")

    monitors = hypr_monitors()
    vrr_monitors = [str(monitor.get("name", "?")) for monitor in monitors if monitor.get("vrr")]
    if "nvidia" in (gpu_caps.get("vendors") or []) and len(monitors) > 1 and vrr_monitors:
        _doctor_line(
            lines,
            "warn",
            "VRR is active on %s with multiple monitors; NVIDIA multi-monitor VRR "
            "can stutter. Test per-monitor VRR if needed." % ", ".join(vrr_monitors),
        )

    if not payload.get("ppd_available"):
        _doctor_line(
            lines,
            "ok",
            "PPD unavailable (optional); CPU profiles can still operate",
        )

    if active:
        expected_governor = (
            "performance" if payload.get("cpu_profile") == "max" else "powersave"
        )
        if payload.get("governor_ok") is False:
            _doctor_line(
                lines,
                "fail",
                "governor is %s, expected %s"
                % (payload.get("governor") or "unknown", expected_governor),
            )
            fails += 1
        else:
            _doctor_line(lines, "ok", "governor %s" % expected_governor)

        if not payload.get("epp_supported"):
            _doctor_line(lines, "ok", "EPP not exposed; no EPP check")
        elif payload.get("epp_ok") is False:
            _doctor_line(
                lines,
                "warn",
                "EPP is %s for profile %s; expected %s"
                % (
                    payload.get("epp") or "unknown",
                    payload.get("cpu_profile") or "unknown",
                    (
                        "performance"
                        if payload.get("cpu_profile") == "max"
                        else "power"
                        if payload.get("cpu_profile") == "cool"
                        else "balance_performance"
                    ),
                ),
            )
        else:
            _doctor_line(lines, "ok", "EPP %s" % (payload.get("epp") or "n/a"))
        if payload.get("cpu_profile") == "cool" and payload.get("cool_ok") is False:
            _doctor_line(
                lines,
                "fail",
                "COOL %s%% max-frequency cap is not applied"
                % (payload.get("cool_max_pct") or config["cool_max_pct"]),
            )
            fails += 1

        if not payload.get("ppd_available"):
            pass
        elif payload.get("ppd_ok") is False:
            _doctor_line(
                lines,
                "warn",
                "PPD is %s, state expected %s"
                % (payload.get("ppd") or "unknown", payload.get("ppd_set") or "unknown"),
            )
        else:
            _doctor_line(lines, "ok", "PPD %s" % (payload.get("ppd") or "unknown"))

        if config["adaptive_cool"]:
            if guard_active():
                _doctor_line(lines, "ok", "adaptive COOL guard is running")
            elif payload.get("cpu_profile") in ("auto", "cool"):
                _doctor_line(
                    lines,
                    "warn",
                    "adaptive COOL is enabled but the guard service is not running",
                )
        else:
            timer_active = auto_cool_active()
            delay = config["auto_cool_delay_s"]
            if delay > 0 and payload.get("cpu_profile") == "auto":
                if timer_active:
                    _doctor_line(lines, "ok", f"automatic COOL pending in {delay}s")
                else:
                    _doctor_line(
                        lines,
                        "warn",
                        f"auto COOL is configured for {delay}s but no timer is active",
                    )
    else:
        _doctor_line(lines, "ok", "game mode is off; no active CPU profile")

    game_window = payload.get("window")
    if (
        active
        and tools.get("gamemode")
        and game_window is None
        and "inactive" in gamemode
    ):
        _doctor_line(
            lines,
            "warn",
            "state is active but GameMode is inactive and no fullscreen window is active; "
            "run `gaming-mode recover` if this is stale",
        )

    if tools.get("gamemode"):
        gm_log = run(
            ["journalctl", "--user", "-u", "gamemoded", "--since", "-30 min", "--no-pager", "-o", "cat"],
            3.0,
        )
        if gm_log.returncode == 0:
            text = gm_log.stdout
            if "Not authorized" in text:
                _doctor_line(
                    lines,
                    "warn",
                    "gamemoded log has 'Not authorized' cpugovctl/split-lock attempts; the gaming-mode helper covers the governor",
                )
            if "libgamemode" in text or "gamemodeauto" in text:
                _doctor_line(
                    lines,
                    "warn",
                    "gamemoded log has a gamemodeauto/libgamemode preload error; "
                    "the daemon and custom hooks still work. See README troubleshooting.",
                )

    gpu_cards = gpu_caps.get("cards") or []
    if gpu_cards:
        def _gpu_label(card: dict) -> str:
            return (
                card.get("product_name")
                or card.get("pci_id")
                or card.get("card")
                or card.get("driver")
                or "?"
            )

        integrated_names = [
            _gpu_label(card)
            for card in gpu_cards
            if card.get("role") == "integrated"
        ]
        discrete_names = [
            _gpu_label(card)
            for card in gpu_cards
            if card.get("role") == "discrete"
        ]
        _doctor_line(
            lines,
            "ok",
            "GPU topology: integrated %s; discrete %s; source %s"
            % (
                ", ".join(integrated_names) or "none",
                ", ".join(discrete_names) or "none",
                payload.get("gpu_source") or "auto",
            ),
        )
        source = payload.get("gpu_source") or "auto"
        if source in ("nvidia", "amd", "intel") and not any(
            card.get("vendor") == source for card in gpu_cards
        ):
            _doctor_line(
                lines,
                "warn",
                "gpu_source is %s but no %s GPU was detected" % (source, source),
            )
        if payload.get("discrete_gpu_unavailable"):
            _doctor_line(
                lines,
                "warn",
                "discrete GPU exists but its telemetry is unavailable; the "
                "adaptive guard will hold rather than use the iGPU",
            )

    gpu = payload.get("gpu")
    if gpu:
        throttle = ", ".join(gpu.get("throttle") or []) or "none"
        raw = str(gpu.get("throttle_hex") or "")
        if throttle == "none" and raw and raw not in ("0x0", "0x0000000000000000"):
            throttle = "raw " + raw
        level = "warn" if "thermal" in throttle.lower() else "ok"
        _doctor_line(
            lines,
            level,
            "GPU (%s, %s): %s%%, %s C, %s W, %s MHz, throttle=%s"
            % (
                gpu.get("vendor") or "?",
                gpu.get("role") or "?",
                _fmt(gpu.get("util_percent")),
                _fmt(gpu.get("temp_c")),
                _fmt(gpu.get("power_w")),
                _fmt(gpu.get("clock_mhz")),
                throttle,
            ),
        )
    else:
        _doctor_line(
            lines,
            "warn",
            "GPU telemetry unavailable (optional; install nvidia-smi or use amdgpu hwmon)",
        )

    cpu = payload.get("cpu") or {}
    cpu_temp = cpu.get("tctl_c")
    cpu_label = "Tctl"
    if cpu_temp is None:
        cpu_temp = cpu.get("package_c")
        cpu_label = "package"
    if cpu_temp is not None:
        _doctor_line(
            lines,
            "ok",
            "CPU telemetry available (%s %s C)" % (cpu_label, _fmt(cpu_temp)),
        )
    else:
        _doctor_line(lines, "warn", "CPU telemetry unavailable (optional: lm_sensors)")
    if payload.get("fans") and any((payload.get("fans") or {}).values()):
        _doctor_line(lines, "ok", "fan telemetry available")
    else:
        _doctor_line(lines, "ok", "fan telemetry unavailable (optional)")

    _doctor_line(
        lines,
        "ok",
        "optional tools: gamemode=%s asusctl=%s supergfxctl=%s mangohud=%s"
        % (
            "yes" if tools.get("gamemode") else "no",
            "yes" if gpu_caps.get("asusctl") else "no",
            "yes" if gpu_caps.get("supergfxctl") else "no",
            "yes" if tools.get("mangohud") else "no",
        ),
    )
    if gpu_caps.get("asusctl") or gpu_caps.get("supergfxctl"):
        _doctor_line(
            lines,
            "ok",
            "ASUS tools detected; MUX and fan curves remain manual/optional",
        )

    json_only = bool(getattr(args, "json_only", False))
    if not json_only:
        print("\n".join(lines))
    if args.json or json_only:
        print(
            json.dumps(
                {
                    "ok": fails == 0,
                    "version": VERSION,
                    "checks": lines,
                    "config": config,
                    "capabilities": capabilities,
                    "ppd_actions": actions,
                    "monitors": monitors,
                    "power": power,
                    "power_supplies": supplies,
                    "training": training_state,
                    "fan": fan_state,
                    "state": {
                        "active": active,
                        "reasons": payload.get("reasons", []),
                        "cpu_profile": payload.get("cpu_profile"),
                    },
                },
                indent=2,
                sort_keys=True,
            )
        )
    return 1 if fails else 0
