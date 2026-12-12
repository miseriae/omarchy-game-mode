# SPDX-License-Identifier: MIT
from __future__ import annotations
from .config import load_config
from .constants import COOL_EPP, DESIRED_GOVERNOR, SAFE_EPP
from .fan import asusctl_write_access, load_fan_state
from .hardware import (
    cool_max_ok,
    cpu_hw_max_freq,
    cpu_max_freq,
    cpu_profiles,
    cpu_vendor,
    cpufreq_driver,
    cpu_policy_snapshots,
    epp,
    epp_mismatches,
    epp_supported,
    epp_supports,
    governor,
    governors,
    governors_ok,
    epps,
    helper_status,
    on_battery,
    ppd_get,
    system_capabilities,
)
from .profiles import auto_cool_active, guard_active
from .state import load_state
from .telemetry import thermal_snapshot

def status_payload(thermal: bool = False) -> dict:
    state = load_state()
    fan_state = load_fan_state()
    actual = ppd_get()
    ppd_available = bool(actual)
    gov_values = governors()
    epp_values = epps()
    gov = gov_values[0] if gov_values else governor()
    energy_pref = epp_values[0] if epp_values else epp()
    battery = on_battery()
    helper = helper_status()
    active = bool(state.get("active"))
    cpu_profile = state.get("cpu_profile", "auto")
    desired = "performance" if cpu_profile == "max" else DESIRED_GOVERNOR
    current_max = cpu_max_freq()
    hw_max = cpu_hw_max_freq()
    config = load_config()
    caps = system_capabilities()
    gpu_caps = caps.get("gpu") if isinstance(caps.get("gpu"), dict) else None
    if gpu_caps is not None:
        gpu_caps["fan_write"] = asusctl_write_access()[0]
    cool_pct = state.get("cool_max_pct") or config["cool_max_pct"]
    cool_limit = hw_max * cool_pct / 100.0 if hw_max is not None else None
    profiles = cpu_profiles()
    cool_supported = "cool" in profiles
    epp_managed = epp_supported()

    if not active:
        epp_ok = True
        cool_ok = True
    elif cpu_profile == "max":
        epp_ok = (
            not epp_managed
            or not epp_supports("performance")
            or not epp_mismatches("performance")
        )
        cool_ok = True
    elif cpu_profile == "cool":
        epp_ok = (
            not epp_managed
            or not epp_supports(COOL_EPP)
            or (helper == "installed" and not epp_mismatches(COOL_EPP))
        )
        cool_ok = helper == "installed" and cool_max_ok(cool_pct)
    elif helper == "installed":
        epp_ok = (
            not epp_managed
            or not epp_supports(SAFE_EPP)
            or not epp_mismatches(SAFE_EPP)
        )
        cool_ok = True
    else:
        epp_ok = not epp_managed
        cool_ok = True

    payload = {
        "version": state.get("version", 1),
        "active": active,
        "reasons": state.get("reasons", []),
        "ppd": actual,
        "ppd_available": ppd_available,
        "ppd_set": state.get("ppd", ""),
        "baseline": state.get("baseline", ""),
        "governor": gov,
        "governors": gov_values,
        "governor_baseline": state.get("governor_baseline", ""),
        "epp": energy_pref,
        "epp_baseline": state.get("epp_baseline", ""),
        "epps": epp_values,
        "epp_supported": epp_managed,
        "cpu_policies": cpu_policy_snapshots(),
        "battery": battery,
        "cpu_profile": cpu_profile,
        "cpu_max_freq_mhz": current_max,
        "cpu_max_freq_limit_mhz": cool_limit,
        "cool_max_pct": cool_pct,
        "cool_ok": cool_ok,
        "cool_supported": cool_supported,
        "cpu_profiles": profiles,
        "cpu_vendor": cpu_vendor(),
        "cpufreq_driver": cpufreq_driver(),
        "default_cpu_profile": config["default_cpu_profile"],
        "auto_cool_delay_s": config["auto_cool_delay_s"],
        "auto_cool_active": (auto_cool_active() if active else False),
        "adaptive_cool": config["adaptive_cool"],
        "gpu_source": config["gpu_source"],
        "fan_boost": bool(fan_state.get("active")),
        "fan_boost_preset": fan_state.get("preset", ""),
        "fan_boost_phase": fan_state.get("phase", "idle"),
        "guard_active": (guard_active() if active else False),
        "helper": helper,
        "governor_managed": bool(state.get("governor_managed", False)),
        "epp_managed": bool(state.get("epp_managed", False)),
        "governor_ok": (not active) or governors_ok(desired),
        "epp_ok": epp_ok,
        "ppd_ok": (not active)
        or (not ppd_available)
        or (not state.get("ppd"))
        or (actual == state.get("ppd")),
        "capabilities": caps,
        "updated": state.get("updated", 0),
    }
    if thermal:
        payload.update(thermal_snapshot())
    return payload


def _joined(values: list | None, fallback: str | None) -> str:
    values = [str(value) for value in (values or []) if value]
    if len(set(values)) > 1:
        return "/".join(dict.fromkeys(values))
    return values[0] if values else (fallback or "?")


def _ppd_detail(payload: dict) -> str:
    if not payload.get("active"):
        return ""
    ppd_set = payload.get("ppd_set") or ""
    baseline = payload.get("baseline") or ""
    if ppd_set and baseline:
        return f" (set {ppd_set}, baseline {baseline})"
    if ppd_set:
        return f" (set {ppd_set})"
    if baseline:
        return f" (baseline {baseline})"
    return ""


def format_status(payload: dict) -> str:
    reasons = ", ".join(payload.get("reasons") or []) or "none"
    lines = [
        f"Game Mode: {'ON' if payload.get('active') else 'OFF'} ({reasons})",
        "PPD: %s%s"
        % (
            payload.get("ppd")
            or ("unavailable" if payload.get("ppd_available") is False else "?"),
            _ppd_detail(payload),
        ),
        "Governor: %s%s; EPP: %s%s"
        % (
            _joined(payload.get("governors"), payload.get("governor")),
            "" if payload.get("governor_ok") else "  [WARNING]",
            _joined(payload.get("epps"), payload.get("epp"))
            if payload.get("epp_supported")
            else "n/a",
            "" if payload.get("epp_ok") else "  [WARNING]",
        ),
        "CPU profile: %s%s; helper: %s; battery: %s"
        % (
            payload.get("cpu_profile") or "?",
            (
                "  (max %s MHz, %s%%)"
                % (
                    _fmt(payload.get("cpu_max_freq_mhz")),
                    _fmt(payload.get("cool_max_pct")),
                )
                if payload.get("cpu_profile") == "cool"
                else ""
            ),
            payload.get("helper") or "?",
            "yes" if payload.get("battery") else "no",
        ),
        "Defaults: CPU %s; auto COOL %ss; adaptive %s; COOL cap %s%%%s"
        % (
            payload.get("default_cpu_profile") or "?",
            _fmt(payload.get("auto_cool_delay_s")) if payload.get("auto_cool_delay_s") is not None else "?",
            "on" if payload.get("adaptive_cool") else "off",
            _fmt(payload.get("cool_max_pct")),
            " (guard running)" if payload.get("guard_active") else "",
        ),
        "CPU: %s %s; profiles: %s"
        % (
            payload.get("cpu_vendor") or "?",
            payload.get("cpufreq_driver") or "?",
            ", ".join(payload.get("cpu_profiles") or []) or "none",
        ),
    ]

    gpu = payload.get("gpu")
    if gpu:
        throttle = ", ".join(gpu.get("throttle") or [])
        throttle_hex = str(gpu.get("throttle_hex") or "")
        if throttle == "":
            if throttle_hex and throttle_hex not in ("0x0", "0x0000000000000000"):
                throttle = "raw " + throttle_hex
            else:
                throttle = "none"
        lines.append(
            "GPU: %s%% %s C %s W %s MHz; throttle: %s"
            % (
                _fmt(gpu.get("util_percent")),
                _fmt(gpu.get("temp_c")),
                _fmt(gpu.get("power_w")),
                _fmt(gpu.get("clock_mhz")),
                throttle,
            )
        )

    cpu = payload.get("cpu")
    if cpu:
        if cpu.get("tctl_c") is not None:
            lines.append(
                "CPU: Tctl %s C, CCD %s/%s C"
                % (
                    _fmt(cpu.get("tctl_c")),
                    _fmt(cpu.get("tccd1_c")),
                    _fmt(cpu.get("tccd2_c")),
                )
            )
        else:
            lines.append("CPU: package %s C" % _fmt(cpu.get("package_c")))

    soc_parts = []
    if payload.get("soc_ppt_w") is not None:
        soc_parts.append(
            "PPT %s W (includes CPU)" % _fmt(payload.get("soc_ppt_w"))
        )
    if payload.get("soc_edge_c") is not None:
        soc_parts.append("edge %s C" % _fmt(payload.get("soc_edge_c")))
    if soc_parts:
        lines.append("SoC: " + ", ".join(soc_parts))

    igpu_parts = []
    if payload.get("igpu_busy_percent") is not None:
        igpu_parts.append("busy %s%%" % _fmt(payload.get("igpu_busy_percent")))
    if payload.get("igpu_sclk_mhz") is not None:
        igpu_parts.append(_fmt(payload.get("igpu_sclk_mhz")) + " MHz")
    if igpu_parts:
        lines.append("iGPU: " + ", ".join(igpu_parts))

    fans = payload.get("fans")
    if fans:
        lines.append(
            "Fans: CPU %s RPM, GPU %s RPM"
            % (_fmt(fans.get("cpu_rpm")), _fmt(fans.get("gpu_rpm")))
        )

    window = payload.get("window")
    if window and window.get("title"):
        lines.append("Window: %s (%s)" % (window.get("title"), window.get("class")))

    return "\n".join(lines)


def _fmt(value) -> str:
    if value is None:
        return "?"
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.1f}"
