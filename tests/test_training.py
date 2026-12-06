#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mocked training-mode lifecycle and rollback tests."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

from gaming_mode import cli, hardware, lifecycle, training


class TrainingTests(unittest.TestCase):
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

    def test_training_state_round_trip(self) -> None:
        training.save_training_state(
            {"active": True, "phase": "running", "baseline": {"ppd": "balanced"}}
        )
        state = training.load_training_state()
        self.assertTrue(state["active"])
        self.assertEqual(state["phase"], "running")
        self.assertEqual(state["baseline"]["ppd"], "balanced")
        self.assertTrue(training.training_active())

    def _preflight_patches(self):
        return (
            mock.patch.object(training, "load_state", return_value={"active": False}),
            mock.patch.object(training, "training_active", return_value=False),
            mock.patch.object(training, "on_battery", return_value=False),
            mock.patch.object(
                training,
                "power_supply_summary",
                return_value=[
                    {"type": "Mains", "online": "1", "status": ""},
                    {"type": "Battery", "online": "", "status": "Full"},
                ],
            ),
            mock.patch.object(training, "helper_status", return_value="installed"),
            mock.patch.object(training, "profile_helper_available", return_value=True),
            mock.patch.object(training, "helper_restore_epp_available", return_value=True),
            mock.patch.object(training, "gpu_helper_available", return_value=True),
            mock.patch.object(training, "ppd_get", return_value="balanced"),
            mock.patch.object(
                training,
                "gpu_power_info",
                return_value={"current_w": 140.0, "default_w": 100.0},
            ),
            mock.patch.object(
                training,
                "thermal_snapshot",
                return_value={
                    "cpu": {"tctl_c": 60.0},
                    "gpu": {"temp_c": 45.0, "power_w": 10.0},
                },
            ),
            mock.patch.object(training, "gpu_compute_processes", return_value=[]),
            mock.patch.object(training, "_fan_curve_warning", return_value=""),
            mock.patch.object(training, "cpu_max_freqs", return_value=[5000.0]),
            mock.patch.object(training, "cpu_hw_max_freqs", return_value=[5000.0]),
        )

    def test_preflight_passes_with_safe_mocks(self) -> None:
        patches = self._preflight_patches()
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7], patches[8], patches[9], patches[10], patches[11], patches[12], patches[13], patches[14]:
            errors, warnings = training.preflight()
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_preflight_rejects_game_mode(self) -> None:
        with (
            mock.patch.object(training, "load_state", return_value={"active": True}),
            mock.patch.object(training, "training_active", return_value=False),
            mock.patch.object(training, "on_battery", return_value=False),
            mock.patch.object(
                training,
                "power_supply_summary",
                return_value=[{"type": "Mains", "online": "1", "status": ""}],
            ),
        ):
            errors, _ = training.preflight()
        self.assertTrue(any("Game Mode is active" in error for error in errors))

    def test_preflight_rejects_hot_gpu(self) -> None:
        patches = list(self._preflight_patches())
        patches[10] = mock.patch.object(
            training,
            "thermal_snapshot",
            return_value={
                "cpu": {"tctl_c": 60.0},
                "gpu": {"temp_c": 82.0, "power_w": 70.0},
            },
        )
        with patches[0], patches[1], patches[2], patches[3], patches[4], patches[5], patches[6], patches[7], patches[8], patches[9], patches[10], patches[11], patches[12], patches[13], patches[14]:
            errors, _ = training.preflight()
        self.assertTrue(any("GPU is too hot" in error for error in errors))

    def test_apply_and_restore_use_exact_gpu_baseline(self) -> None:
        training.save_training_state(
            {
                "active": True,
                "phase": "applying",
                "baseline": {
                    "ppd": "balanced",
                    "governor": "powersave",
                    "epp": "balance_power",
                    "gpu_power_w": 140.0,
                },
                "applied": {"gpu_power_w": 80},
            }
        )
        with (
            mock.patch.object(training, "ppd_set", return_value=True) as ppd_set,
            mock.patch.object(
                training, "apply_cool_profile", return_value=(True, "", 80)
            ),
            mock.patch.object(
                training, "_set_gpu_power", return_value=(True, "")
            ) as gpu_set,
            mock.patch.object(
                training, "gpu_power_info", return_value={"current_w": 80.0}
            ),
            mock.patch.object(training, "ppd_get", return_value="balanced"),
            mock.patch.object(training, "cool_max_ok", return_value=True),
        ):
            ok, error = training.apply_training(training.load_training_state())
        self.assertTrue(ok)
        self.assertEqual(error, "")
        ppd_set.assert_called_once_with("balanced")
        gpu_set.assert_called_once_with(80)

        with (
            mock.patch.object(training, "ppd_set", return_value=True) as ppd_restore,
            mock.patch.object(
                training,
                "restore_governor_profile",
                return_value=(True, ""),
            ) as cpu_restore,
            mock.patch.object(
                training, "_set_gpu_power", return_value=(True, "")
            ) as gpu_restore,
        ):
            self.assertTrue(training.restore_training())
        ppd_restore.assert_called_once_with("balanced")
        cpu_restore.assert_called_once_with("powersave", "balance_power")
        gpu_restore.assert_called_once_with(140)
        self.assertFalse(training.load_training_state()["active"])

    def test_restore_without_ppd_uses_helper_baseline(self) -> None:
        training.save_training_state(
            {
                "active": True,
                "phase": "running",
                "baseline": {
                    "ppd": "",
                    "governor": "schedutil",
                    "epp": "balance_power",
                    "gpu_power_w": 100.0,
                },
                "applied": {"gpu_power_w": 80},
            }
        )
        with (
            mock.patch.object(
                training,
                "helper_restore_governors",
                return_value=["powersave", "schedutil"],
            ),
            mock.patch.object(
                training,
                "restore_governor_profile",
                return_value=(True, ""),
            ) as restore,
            mock.patch.object(training, "_set_gpu_power", return_value=(True, "")),
        ):
            self.assertTrue(training.restore_training())
        restore.assert_called_once_with("schedutil", "balance_power")

    def test_train_off_waits_for_apply_phase(self) -> None:
        training.save_training_state(
            {"active": True, "phase": "applying", "baseline": {}}
        )
        rc = training.train_off(mock.Mock(force=False))
        self.assertEqual(rc, 1)
        self.assertTrue(training.load_training_state()["active"])

    def test_uninstall_helper_refuses_while_training_active(self) -> None:
        with (
            mock.patch.object(cli, "training_active", return_value=True),
            redirect_stderr(io.StringIO()),
        ):
            rc = cli.cmd_uninstall_helper(mock.Mock())
        self.assertEqual(rc, 1)

    def test_game_mode_refuses_while_training_active(self) -> None:
        with (
            mock.patch.object(lifecycle, "training_active", return_value=True),
            redirect_stderr(io.StringIO()),
        ):
            rc = lifecycle._activate("manual", False)
        self.assertEqual(rc, 4)

    def test_cli_parses_training_commands(self) -> None:
        parser = cli.build_parser()
        self.assertIs(parser.parse_args(["train", "on"]).func, training.train_on)
        self.assertIs(parser.parse_args(["train", "off"]).func, training.train_off)
        args = parser.parse_args(["train", "status", "--json"])
        self.assertTrue(args.json)

    def test_gpu_power_info_parser(self) -> None:
        output = (
            "    GPU Power Readings\n"
            "        Current Power Limit                        : 140.00 W\n"
            "        Default Power Limit                        : 100.00 W\n"
            "        Min Power Limit                            : 5.00 W\n"
            "        Max Power Limit                            : 140.00 W\n"
        )
        with mock.patch.object(
            hardware, "run", return_value=mock.Mock(returncode=0, stdout=output)
        ):
            info = hardware.gpu_power_info()
        self.assertEqual(info["current_w"], 140.0)
        self.assertEqual(info["default_w"], 100.0)
        self.assertEqual(info["min_w"], 5.0)
        self.assertEqual(info["max_w"], 140.0)


if __name__ == "__main__":
    unittest.main()
