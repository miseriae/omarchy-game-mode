#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Small pure-logic tests for the Game Mode CLI."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from gaming_mode import (
    cli,
    config,
    hardware,
    lifecycle,
    paths,
    profiles,
    state,
    telemetry,
    util,
)


class LogicTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old_config = os.environ.get("XDG_CONFIG_HOME")
        self.old_state = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp.name, "config")
        os.environ["XDG_STATE_HOME"] = os.path.join(self.tmp.name, "state")
        self.addCleanup(self._restore_env)

    def _restore_env(self) -> None:
        for key, value in (
            ("XDG_CONFIG_HOME", self.old_config),
            ("XDG_STATE_HOME", self.old_state),
        ):
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_to_number(self) -> None:
        self.assertEqual(util.to_number("12.5"), 12.5)
        self.assertIsNone(util.to_number("N/A"))
        self.assertIsNone(util.to_number(""))

    def test_decode_throttle(self) -> None:
        self.assertIn("SW thermal", telemetry.decode_throttle(0x20))
        self.assertIn("HW thermal", telemetry.decode_throttle(0x40))
        self.assertIn("board limit", telemetry.decode_throttle(0x200))
        self.assertIn("reliability", telemetry.decode_throttle(0x400))
        self.assertEqual(telemetry.decode_throttle(0x800), [])

    def test_guard_decision(self) -> None:
        cfg = {"cpu_pressure_max": 10, "gpu_busy_min": 50}
        self.assertEqual(profiles.guard_decision(0, 100, cfg), "cool")
        self.assertEqual(profiles.guard_decision(0, 10, cfg), "safe")
        self.assertEqual(profiles.guard_decision(20, 100, cfg), "safe")
        self.assertEqual(profiles.guard_decision(5, 40, cfg), "hold")

    def test_config_defaults_and_clamps(self) -> None:
        defaults = config.load_config()
        self.assertEqual(defaults["cool_max_pct"], 80)
        self.assertFalse(defaults["adaptive_cool"])
        config_path = paths.config_file()
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps(
                {
                    "cool_max_pct": 200,
                    "cpu_pressure_max": -5,
                    "gpu_busy_min": 999,
                    "adaptive_cool": "yes",
                    "gpu_source": "nvidia",
                }
            ),
            encoding="utf-8",
        )
        loaded = config.load_config()
        self.assertEqual(loaded["cool_max_pct"], 95)
        self.assertEqual(loaded["cpu_pressure_max"], 5)
        self.assertEqual(loaded["gpu_busy_min"], 90)
        self.assertTrue(loaded["adaptive_cool"])
        self.assertEqual(loaded["gpu_source"], "nvidia")

    def test_profiles_without_helper(self) -> None:
        with mock.patch.object(hardware, "helper_status", return_value="absent"):
            self.assertEqual(hardware.cpu_profiles(), [])

    def test_profiles_with_helper(self) -> None:
        with (
            mock.patch.object(hardware, "helper_status", return_value="installed"),
            mock.patch.object(hardware, "helper_cool_available", return_value=True),
            mock.patch.object(hardware, "cpu_max_freq", return_value=5000.0),
            mock.patch.object(
                hardware,
                "available_governors",
                return_value=["performance", "powersave"],
            ),
            mock.patch.object(hardware, "cpu_policy_snapshots", return_value=[]),
        ):
            self.assertEqual(hardware.cpu_profiles(), ["safe", "cool", "max"])

    def test_cool_percentage_falls_back_without_helper_support(self) -> None:
        with (
            mock.patch.object(profiles, "profile_helper_available", return_value=True),
            mock.patch.object(profiles, "helper_cool_available", return_value=True),
            mock.patch.object(profiles, "helper_cool_pct_available", return_value=False),
            mock.patch.object(profiles, "set_cpu_profile", return_value=(True, "")) as setter,
        ):
            ok, error, effective = profiles.apply_cool_profile(85)
        self.assertTrue(ok)
        self.assertEqual(error, "")
        self.assertEqual(effective, 80)
        setter.assert_called_once_with("cool")

    def test_schedule_auto_cool_uses_launcher(self) -> None:
        with (
            mock.patch.object(profiles, "cancel_auto_cool", lambda: None),
            mock.patch.object(
                profiles,
                "run",
                return_value=mock.Mock(returncode=0, stdout="", stderr=""),
            ) as runner,
        ):
            ok, error = profiles.schedule_auto_cool(45)
        self.assertTrue(ok)
        self.assertEqual(error, "")
        command = runner.call_args.args[0]
        self.assertIn(str(paths.cli_path()), command)
        self.assertTrue(str(paths.cli_path()) in command)

    def test_cool_percentage_uses_helper_support(self) -> None:
        with (
            mock.patch.object(profiles, "profile_helper_available", return_value=True),
            mock.patch.object(profiles, "helper_cool_available", return_value=True),
            mock.patch.object(profiles, "helper_cool_pct_available", return_value=True),
            mock.patch.object(profiles, "set_cpu_profile", return_value=(True, "")) as setter,
        ):
            ok, _, effective = profiles.apply_cool_profile(85)
        self.assertTrue(ok)
        self.assertEqual(effective, 85)
        setter.assert_called_once_with("cool85")

    def _active_state(self, profile: str) -> None:
        state.save_state(
            {
                "active": True,
                "reasons": ["manual"],
                "cpu_profile": profile,
                "cool_max_pct": 80 if profile == "cool" else 0,
            }
        )

    def test_restore_profile_uses_captured_governor_and_epp(self) -> None:
        caps = {
            "version": 3,
            "restore_governors": ["powersave", "schedutil"],
            "restore_epp": True,
        }
        with (
            mock.patch.object(profiles, "profile_helper_available", return_value=True),
            mock.patch.object(profiles, "helper_capabilities", return_value=caps),
            mock.patch.object(profiles, "set_cpu_profile", return_value=(True, "")) as setter,
        ):
            ok, warning = profiles.restore_governor_profile(
                "schedutil", "balance_power"
            )
        self.assertTrue(ok)
        self.assertEqual(warning, "")
        self.assertEqual(
            setter.call_args_list,
            [mock.call("governor-schedutil"), mock.call("epp-balance-power")],
        )

    def test_restore_profile_falls_back_on_old_helper(self) -> None:
        caps = {"version": 2}
        with (
            mock.patch.object(profiles, "profile_helper_available", return_value=True),
            mock.patch.object(profiles, "helper_capabilities", return_value=caps),
            mock.patch.object(profiles, "set_cpu_profile", return_value=(True, "")) as setter,
        ):
            ok, warning = profiles.restore_governor_profile(
                "schedutil", "balance_power"
            )
        self.assertTrue(ok)
        self.assertIn("cannot restore EPP", warning)
        setter.assert_called_once_with("governor-powersave")

    def test_deactivation_restores_baseline_without_ppd(self) -> None:
        state.save_state(
            {
                "active": True,
                "reasons": ["manual"],
                "ppd": "",
                "baseline": "",
                "governor_baseline": "schedutil",
                "epp_baseline": "balance_power",
                "cpu_profile": "auto",
                "governor_managed": True,
            }
        )
        with (
            mock.patch.object(lifecycle, "ppd_get", return_value=""),
            mock.patch.object(lifecycle, "helper_available", return_value=True),
            mock.patch.object(lifecycle, "governor", return_value="powersave"),
            mock.patch.object(lifecycle, "epp", return_value="balance_power"),
            mock.patch.object(lifecycle, "helper_status", return_value="installed"),
            mock.patch.object(lifecycle, "on_battery", return_value=False),
            mock.patch.object(
                lifecycle, "restore_governor_profile", return_value=(True, "")
            ) as restore,
            mock.patch.object(lifecycle, "cancel_auto_cool", lambda: None),
            mock.patch.object(lifecycle, "stop_guard", lambda: None),
            mock.patch.object(lifecycle, "ipc_refresh", lambda: None),
        ):
            rc = lifecycle._deactivate(True, None, quiet=True)
        self.assertEqual(rc, 0)
        restore.assert_called_once_with("schedutil", "balance_power")
        self.assertFalse(state.load_state()["active"])

    def test_deactivation_lets_ppd_restore_epp(self) -> None:
        state.save_state(
            {
                "active": True,
                "reasons": ["manual"],
                "ppd": "performance",
                "baseline": "balanced",
                "governor_baseline": "schedutil",
                "epp_baseline": "balance_power",
                "cpu_profile": "auto",
                "governor_managed": True,
            }
        )
        with (
            mock.patch.object(lifecycle, "ppd_get", return_value="performance"),
            mock.patch.object(lifecycle, "ppd_set", return_value=True) as ppd_set,
            mock.patch.object(lifecycle, "helper_available", return_value=True),
            mock.patch.object(lifecycle, "governor", return_value="powersave"),
            mock.patch.object(lifecycle, "epp", return_value="balance_power"),
            mock.patch.object(lifecycle, "helper_status", return_value="installed"),
            mock.patch.object(lifecycle, "on_battery", return_value=False),
            mock.patch.object(
                lifecycle, "restore_governor_profile", return_value=(True, "")
            ) as restore,
            mock.patch.object(lifecycle, "cancel_auto_cool", lambda: None),
            mock.patch.object(lifecycle, "stop_guard", lambda: None),
            mock.patch.object(lifecycle, "ipc_refresh", lambda: None),
        ):
            rc = lifecycle._deactivate(True, None, quiet=True)
        self.assertEqual(rc, 0)
        ppd_set.assert_called_once_with("balanced")
        restore.assert_called_once_with("powersave", "")

    def test_automatic_safe_restore_from_cool(self) -> None:
        self._active_state("cool")
        with (
            mock.patch.object(lifecycle, "set_cpu_profile", return_value=(True, "")) as setter,
            mock.patch.object(lifecycle, "profile_helper_available", return_value=True),
            mock.patch.object(lifecycle, "legacy_helper_available", return_value=False),
            mock.patch.object(lifecycle, "governor", return_value="powersave"),
            mock.patch.object(lifecycle, "epp", return_value="balance_performance"),
            mock.patch.object(lifecycle, "helper_status", return_value="installed"),
            mock.patch.object(lifecycle, "epp_supported", return_value=True),
            mock.patch.object(lifecycle, "ipc_refresh", lambda: None),
        ):
            with redirect_stdout(io.StringIO()):
                rc = lifecycle._set_cpu_profile("auto", False, automatic=True)
        self.assertEqual(rc, 0)
        setter.assert_called_once_with("safe")
        self.assertEqual(state.load_state()["cpu_profile"], "auto")

    def test_automatic_cool_from_safe(self) -> None:
        self._active_state("auto")
        with (
            mock.patch.object(
                lifecycle,
                "apply_cool_profile",
                return_value=(True, "", 80),
            ) as apply,
            mock.patch.object(lifecycle, "governor", return_value="powersave"),
            mock.patch.object(lifecycle, "epp", return_value="power"),
            mock.patch.object(lifecycle, "helper_status", return_value="installed"),
            mock.patch.object(lifecycle, "epp_supported", return_value=True),
            mock.patch.object(lifecycle, "ipc_refresh", lambda: None),
        ):
            with redirect_stdout(io.StringIO()):
                rc = lifecycle._set_cpu_profile("cool", False, automatic=True)
        self.assertEqual(rc, 0)
        apply.assert_called_once_with(80)
        self.assertEqual(state.load_state()["cpu_profile"], "cool")

    def test_ppd_only_deactivation(self) -> None:
        state.save_state(
            {
                "active": True,
                "reasons": ["manual"],
                "ppd": "performance",
                "baseline": "balanced",
                "cpu_profile": "auto",
            }
        )
        with (
            mock.patch.object(lifecycle, "ppd_get", return_value="performance"),
            mock.patch.object(lifecycle, "ppd_set", return_value=True) as ppd_set,
            mock.patch.object(lifecycle, "helper_available", return_value=False),
            mock.patch.object(lifecycle, "governor", return_value="powersave"),
            mock.patch.object(lifecycle, "epp", return_value="balance_power"),
            mock.patch.object(lifecycle, "helper_status", return_value="absent"),
            mock.patch.object(lifecycle, "on_battery", return_value=False),
            mock.patch.object(lifecycle, "cancel_auto_cool", lambda: None),
            mock.patch.object(lifecycle, "stop_guard", lambda: None),
            mock.patch.object(lifecycle, "ipc_refresh", lambda: None),
        ):
            rc = lifecycle._deactivate(True, None, quiet=True)
        self.assertEqual(rc, 0)
        ppd_set.assert_called_once_with("balanced")
        self.assertFalse(state.load_state()["active"])

    def test_doctor_json_only_flag(self) -> None:
        args = cli.build_parser().parse_args(["doctor", "--json-only"])
        self.assertTrue(args.json_only)

    def test_uninstall_helper_turns_off_active_session_first(self) -> None:
        self._active_state("auto")
        with (
            mock.patch.object(cli.sys.stdout, "isatty", return_value=True),
            mock.patch.object(cli, "_deactivate", return_value=0) as deactivate,
            mock.patch.object(cli, "stop_guard") as stop,
            mock.patch.object(cli, "cancel_auto_cool") as cancel,
            mock.patch.object(cli, "_run_sudo_script", return_value=0) as run_sudo,
        ):
            rc = cli.cmd_uninstall_helper(None)
        self.assertEqual(rc, 0)
        deactivate.assert_called_once_with(True, None)
        stop.assert_called_once_with()
        cancel.assert_called_once_with()
        run_sudo.assert_called_once_with("uninstall.sh")

    def test_uninstall_helper_stops_guard_when_inactive(self) -> None:
        with (
            mock.patch.object(cli.sys.stdout, "isatty", return_value=True),
            mock.patch.object(cli, "_deactivate") as deactivate,
            mock.patch.object(cli, "stop_guard") as stop,
            mock.patch.object(cli, "cancel_auto_cool") as cancel,
            mock.patch.object(cli, "_run_sudo_script", return_value=0),
        ):
            rc = cli.cmd_uninstall_helper(None)
        self.assertEqual(rc, 0)
        deactivate.assert_not_called()
        stop.assert_called_once_with()
        cancel.assert_called_once_with()

    def test_uninstall_helper_does_not_change_state_without_terminal(self) -> None:
        with (
            mock.patch.object(cli.sys.stdout, "isatty", return_value=False),
            mock.patch.object(cli, "_deactivate") as deactivate,
            mock.patch.object(cli, "_run_sudo_script", return_value=1) as run_sudo,
        ):
            rc = cli.cmd_uninstall_helper(None)
        self.assertEqual(rc, 1)
        deactivate.assert_not_called()
        run_sudo.assert_called_once_with("uninstall.sh")

    def test_automatic_does_not_override_max(self) -> None:
        self._active_state("max")
        with (
            mock.patch.object(lifecycle, "apply_cool_profile") as apply,
            mock.patch.object(lifecycle, "set_cpu_profile") as setter,
        ):
            rc = lifecycle._set_cpu_profile("cool", False, automatic=True)
        self.assertEqual(rc, 0)
        apply.assert_not_called()
        setter.assert_not_called()
        self.assertEqual(state.load_state()["cpu_profile"], "max")


if __name__ == "__main__":
    unittest.main()
