#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Capability and lifecycle tests that do not touch the real hardware."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
LOADER = SourceFileLoader("gaming_mode_hw", str(ROOT / "bin" / "gaming-mode"))
SPEC = importlib.util.spec_from_loader("gaming_mode_hw", LOADER)
gm = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(gm)


class HardwareTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old_config = os.environ.get("XDG_CONFIG_HOME")
        self.old_state = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp.name, "config")
        os.environ["XDG_STATE_HOME"] = os.path.join(self.tmp.name, "state")
        gm._helper_capabilities_cache.clear()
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

    def test_cpu_profiles_intel_epp(self) -> None:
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

    def test_cpu_profiles_acpi_without_epp(self) -> None:
        with (
            mock.patch.object(gm, "helper_status", return_value="installed"),
            mock.patch.object(gm, "helper_cool_available", return_value=True),
            mock.patch.object(gm, "cpu_max_freq", return_value=5000.0),
            mock.patch.object(
                gm,
                "available_governors",
                return_value=["conservative", "performance", "powersave"],
            ),
            mock.patch.object(gm, "epp_supported", return_value=False),
        ):
            self.assertEqual(gm.cpu_profiles(), ["safe", "cool", "max"])
            self.assertFalse(gm.epp_supported())

    def test_helper_capabilities_v2_from_repo_helper(self) -> None:
        helper = ROOT / "helper" / "set-cpu-profile"
        with (
            mock.patch.object(gm, "profile_helper_available", return_value=True),
            mock.patch.object(gm, "HELPER_PROFILE_SCRIPT", helper),
        ):
            caps = gm.helper_capabilities()
        self.assertEqual(caps["version"], 2)
        self.assertTrue(caps["cool"])
        self.assertTrue(caps["cool_pct"])
        self.assertIn("safe", caps["profiles"])

    def test_helper_capabilities_legacy_fallback(self) -> None:
        helper = ROOT / "helper" / "set-cpu-profile"
        with (
            mock.patch.object(gm, "profile_helper_available", return_value=True),
            mock.patch.object(gm, "HELPER_PROFILE_SCRIPT", helper),
            mock.patch.object(
                gm,
                "run",
                return_value=mock.Mock(returncode=2, stdout="", stderr="invalid"),
            ),
            mock.patch.object(gm, "read_text", return_value="cool)\nepp=power\n"),
        ):
            caps = gm.helper_capabilities()
        self.assertEqual(caps["version"], 1)
        self.assertTrue(caps["cool"])
        self.assertFalse(caps["cool_pct"])

    def _mock_activation(self, ppd: str, profiles: list[str], helper: str) -> list:
        notes = []
        patches = [
            mock.patch.object(gm, "load_config", return_value=dict(gm.CONFIG_DEFAULTS)),
            mock.patch.object(gm, "ppd_get", return_value=ppd),
            mock.patch.object(gm, "ppd_set", return_value=True),
            mock.patch.object(gm, "cpu_profiles", return_value=profiles),
            mock.patch.object(
                gm, "profile_helper_available", return_value=helper == "installed"
            ),
            mock.patch.object(
                gm, "legacy_helper_available", return_value=helper == "legacy"
            ),
            mock.patch.object(gm, "set_cpu_profile", return_value=(True, "")),
            mock.patch.object(
                gm, "apply_cool_profile", return_value=(True, "", 80)
            ),
            mock.patch.object(gm, "governor", return_value="powersave"),
            mock.patch.object(gm, "epp", return_value="balance_performance"),
            mock.patch.object(gm, "epp_supported", return_value=True),
            mock.patch.object(gm, "helper_status", return_value=helper),
            mock.patch.object(gm, "helper_cool_available", return_value=True),
            mock.patch.object(gm, "on_battery", return_value=False),
            mock.patch.object(gm, "notify", side_effect=lambda t, b: notes.append((t, b))),
            mock.patch.object(gm, "ipc_refresh", lambda: None),
            mock.patch.object(gm, "start_guard", return_value=(True, "")),
            mock.patch.object(gm, "stop_guard", lambda: None),
            mock.patch.object(gm, "schedule_auto_cool", return_value=(True, "")),
            mock.patch.object(gm, "cancel_auto_cool", lambda: None),
            mock.patch.object(gm, "auto_cool_active", return_value=False),
        ]
        self._patches = patches
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        return notes

    def test_ppd_absent_helper_still_activates(self) -> None:
        self._mock_activation("", ["safe", "cool", "max"], "installed")
        with (
            mock.patch.object(gm, "ppd_set") as ppd_set,
            redirect_stdout(io.StringIO()),
        ):
            rc = gm._activate("manual", False)
        self.assertEqual(rc, 0)
        ppd_set.assert_not_called()
        state = gm.load_state()
        self.assertTrue(state["active"])
        self.assertEqual(state["ppd"], "")
        self.assertEqual(state["baseline"], "")
        self.assertEqual(state["cpu_profile"], "auto")

    def test_ppd_only_activation(self) -> None:
        for patcher in getattr(self, "_patches", []):
            patcher.stop()
        self._mock_activation("balanced", [], "absent")
        with redirect_stdout(io.StringIO()):
            rc = gm._activate("manual", False)
        self.assertEqual(rc, 0)
        state = gm.load_state()
        self.assertTrue(state["active"])
        self.assertEqual(state["ppd"], "performance")
        self.assertEqual(state["baseline"], "balanced")

    def test_no_power_controls_fails_safely(self) -> None:
        for patcher in getattr(self, "_patches", []):
            patcher.stop()
        self._mock_activation("", [], "absent")
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            rc = gm._activate("manual", False)
        self.assertEqual(rc, 4)
        self.assertFalse(gm.load_state()["active"])

    def test_ppd_unavailable_format_status(self) -> None:
        text = gm.format_status(
            {
                "active": False,
                "ppd": "",
                "ppd_available": False,
                "governor": "powersave",
                "epp": "balance_power",
                "epp_supported": True,
                "cpu_profile": "auto",
                "helper": "absent",
                "default_cpu_profile": "safe",
                "auto_cool_delay_s": 0,
                "adaptive_cool": False,
                "cool_max_pct": 80,
                "cpu_profiles": [],
            }
        )
        self.assertIn("PPD: unavailable", text)

    def test_agents_limit_reported(self) -> None:
        home = Path(self.tmp.name) / "home"
        shell = home / ".config/omarchy/shell.json"
        shell.parent.mkdir(parents=True)
        manifest_path = home / "agents-manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "barWidget": {
                        "defaults": {
                            "providers": {
                                "opencode": {},
                                "deepseek": {},
                                "claude": {},
                            }
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        providers = {
            "opencode": {"enabled": True},
            "deepseek": {"enabled": True},
            "claude": {"enabled": False},
        }
        shell.write_text(
            json.dumps(
                {
                    "bar": {
                        "layout": {
                            "right": [
                                {
                                    "id": "omarchy.agents",
                                    "refreshIntervalSec": 900,
                                    "providers": providers,
                                }
                            ]
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        info = gm.omarchy_agents_info(shell, manifest_path)
        self.assertTrue(info["present"])
        self.assertEqual(info["enabled"], 2)
        self.assertEqual(info["refresh"], 900)


if __name__ == "__main__":
    unittest.main()
