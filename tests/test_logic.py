#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Small pure-logic tests for the Game Mode CLI."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
LOADER = SourceFileLoader("gaming_mode", str(ROOT / "bin" / "gaming-mode"))
SPEC = importlib.util.spec_from_loader("gaming_mode", LOADER)
gm = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(gm)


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
        self.assertEqual(gm.to_number("12.5"), 12.5)
        self.assertIsNone(gm.to_number("N/A"))
        self.assertIsNone(gm.to_number(""))

    def test_decode_throttle(self) -> None:
        self.assertIn("SW thermal", gm.decode_throttle(0x20))
        self.assertIn("HW thermal", gm.decode_throttle(0x40))
        self.assertIn("board limit", gm.decode_throttle(0x200))
        self.assertIn("reliability", gm.decode_throttle(0x400))
        self.assertEqual(gm.decode_throttle(0x800), [])

    def test_guard_decision(self) -> None:
        config = {"cpu_pressure_max": 10, "gpu_busy_min": 50}
        self.assertEqual(gm.guard_decision(0, 100, config), "cool")
        self.assertEqual(gm.guard_decision(0, 10, config), "safe")
        self.assertEqual(gm.guard_decision(20, 100, config), "safe")
        self.assertEqual(gm.guard_decision(5, 40, config), "hold")

    def test_config_defaults_and_clamps(self) -> None:
        defaults = gm.load_config()
        self.assertEqual(defaults["cool_max_pct"], 80)
        self.assertFalse(defaults["adaptive_cool"])
        config_path = gm.config_file()
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps(
                {
                    "cool_max_pct": 200,
                    "cpu_pressure_max": -5,
                    "gpu_busy_min": 999,
                    "adaptive_cool": "yes",
                }
            ),
            encoding="utf-8",
        )
        config = gm.load_config()
        self.assertEqual(config["cool_max_pct"], 95)
        self.assertEqual(config["cpu_pressure_max"], 5)
        self.assertEqual(config["gpu_busy_min"], 90)
        self.assertTrue(config["adaptive_cool"])

    def test_profiles_without_helper(self) -> None:
        with mock.patch.object(gm, "helper_status", return_value="absent"):
            self.assertEqual(gm.cpu_profiles(), [])

    def test_profiles_with_helper(self) -> None:
        with (
            mock.patch.object(gm, "helper_status", return_value="installed"),
            mock.patch.object(gm, "helper_cool_available", return_value=True),
            mock.patch.object(gm, "cpu_max_freq", return_value=5000.0),
            mock.patch.object(
                gm,
                "available_governors",
                return_value=["performance", "powersave"],
            ),
        ):
            self.assertEqual(gm.cpu_profiles(), ["safe", "cool", "max"])

    def test_cool_percentage_falls_back_without_helper_support(self) -> None:
        with (
            mock.patch.object(gm, "profile_helper_available", return_value=True),
            mock.patch.object(gm, "helper_cool_available", return_value=True),
            mock.patch.object(gm, "helper_cool_pct_available", return_value=False),
            mock.patch.object(gm, "set_cpu_profile", return_value=(True, "")) as setter,
        ):
            ok, error, effective = gm.apply_cool_profile(85)
        self.assertTrue(ok)
        self.assertEqual(error, "")
        self.assertEqual(effective, 80)
        setter.assert_called_once_with("cool")

    def test_cool_percentage_uses_helper_support(self) -> None:
        with (
            mock.patch.object(gm, "profile_helper_available", return_value=True),
            mock.patch.object(gm, "helper_cool_available", return_value=True),
            mock.patch.object(gm, "helper_cool_pct_available", return_value=True),
            mock.patch.object(gm, "set_cpu_profile", return_value=(True, "")) as setter,
        ):
            ok, _, effective = gm.apply_cool_profile(85)
        self.assertTrue(ok)
        self.assertEqual(effective, 85)
        setter.assert_called_once_with("cool85")

    def _active_state(self, profile: str) -> None:
        gm.save_state(
            {
                "active": True,
                "reasons": ["manual"],
                "cpu_profile": profile,
                "cool_max_pct": 80 if profile == "cool" else 0,
            }
        )

    def test_automatic_safe_restore_from_cool(self) -> None:
        self._active_state("cool")
        with (
            mock.patch.object(gm, "set_cpu_profile", return_value=(True, "")) as setter,
            mock.patch.object(gm, "governor", return_value="powersave"),
            mock.patch.object(gm, "epp", return_value="balance_performance"),
            mock.patch.object(gm, "helper_status", return_value="installed"),
            mock.patch.object(gm, "epp_supported", return_value=True),
            mock.patch.object(gm, "ipc_refresh", lambda: None),
        ):
            with redirect_stdout(io.StringIO()):
                rc = gm._set_cpu_profile("auto", False, automatic=True)
        self.assertEqual(rc, 0)
        setter.assert_called_once_with("safe")
        self.assertEqual(gm.load_state()["cpu_profile"], "auto")

    def test_automatic_cool_from_safe(self) -> None:
        self._active_state("auto")
        with (
            mock.patch.object(
                gm,
                "apply_cool_profile",
                return_value=(True, "", 80),
            ) as apply,
            mock.patch.object(gm, "governor", return_value="powersave"),
            mock.patch.object(gm, "epp", return_value="power"),
            mock.patch.object(gm, "helper_status", return_value="installed"),
            mock.patch.object(gm, "epp_supported", return_value=True),
            mock.patch.object(gm, "ipc_refresh", lambda: None),
        ):
            with redirect_stdout(io.StringIO()):
                rc = gm._set_cpu_profile("cool", False, automatic=True)
        self.assertEqual(rc, 0)
        apply.assert_called_once_with(80)
        self.assertEqual(gm.load_state()["cpu_profile"], "cool")

    def test_automatic_does_not_override_max(self) -> None:
        self._active_state("max")
        with (
            mock.patch.object(gm, "apply_cool_profile") as apply,
            mock.patch.object(gm, "set_cpu_profile") as setter,
        ):
            rc = gm._set_cpu_profile("cool", False, automatic=True)
        self.assertEqual(rc, 0)
        apply.assert_not_called()
        setter.assert_not_called()
        self.assertEqual(gm.load_state()["cpu_profile"], "max")


if __name__ == "__main__":
    unittest.main()
