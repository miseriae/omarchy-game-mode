#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mocked fan-boost snapshot/apply/restore tests."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from gaming_mode import cli, fan

SAMPLE = """\
Fan curves for Balanced

[
    (
        fan: CPU,
        pwm: (2, 12, 17, 43, 58, 76, 99, 99),
        temp: (47, 52, 57, 62, 67, 72, 77, 77),
        enabled: true,
    ),
    (
        fan: GPU,
        pwm: (2, 10, 22, 43, 58, 81, 104, 104),
        temp: (47, 52, 57, 62, 67, 72, 77, 77),
        enabled: false,
    ),
]
"""

BASELINE = {
    "quiet": {
        "CPU": {"pwm": [2, 12], "temp": [64, 69], "enabled": True},
        "GPU": {"pwm": [2, 10], "temp": [64, 69], "enabled": False},
    },
    "balanced": {
        "CPU": {"pwm": [2, 12], "temp": [47, 52], "enabled": True},
        "GPU": {"pwm": [2, 10], "temp": [47, 52], "enabled": False},
    },
    "performance": {
        "CPU": {"pwm": [17, 43], "temp": [43, 48], "enabled": True},
        "GPU": {"pwm": [22, 43], "temp": [43, 48], "enabled": False},
    },
}


class FanTests(unittest.TestCase):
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

    def test_parse_profile(self) -> None:
        curves = fan._parse_profile(SAMPLE)
        self.assertTrue(curves["CPU"]["enabled"])
        self.assertFalse(curves["GPU"]["enabled"])
        self.assertEqual(curves["CPU"]["pwm"][-1], 99)

    def test_snapshot_reads_all_profiles(self) -> None:
        calls = []

        def fake_run(cmd, timeout=3.0):
            calls.append(cmd)
            return mock.Mock(returncode=0, stdout=SAMPLE, stderr="")

        with mock.patch.object(fan, "run", side_effect=fake_run):
            profiles, error = fan.snapshot_profiles()
        self.assertEqual(error, "")
        self.assertEqual(set(profiles), set(fan.FAN_PROFILES))
        self.assertEqual(len(calls), 3)

    def test_apply_boost_sets_both_fans(self) -> None:
        calls = []

        def fake_run(cmd, timeout=3.0):
            calls.append(cmd)
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(fan, "run", side_effect=fake_run):
            ok, error = fan._apply_boost(BASELINE)
        self.assertTrue(ok)
        self.assertEqual(error, "")
        self.assertIn("50c:30%,55c:40%,60c:50%,65c:62%,70c:75%,75c:87%,80c:100%,85c:100%", calls[0])
        self.assertIn("--enable-fan-curve", calls[1])

    def test_restore_restores_data_and_enabled_flags(self) -> None:
        calls = []

        def fake_run(cmd, timeout=3.0):
            calls.append(cmd)
            return mock.Mock(returncode=0, stdout="", stderr="")

        with mock.patch.object(fan, "run", side_effect=fake_run):
            errors = fan._restore_baseline(BASELINE)
        self.assertEqual(errors, [])
        data_calls = [cmd for cmd in calls if "--data" in cmd]
        enable_calls = [cmd for cmd in calls if "--enable-fan-curve" in cmd]
        self.assertEqual(len(data_calls), 6)
        self.assertEqual(len(enable_calls), 6)
        self.assertTrue(any("false" in cmd for cmd in enable_calls))

    def test_status_and_off_are_read_only_when_inactive(self) -> None:
        with (
            mock.patch.object(fan, "run") as runner,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(fan.fan_status(mock.Mock(json=False)), 0)
            self.assertEqual(fan.fan_boost_off(mock.Mock()), 0)
            self.assertEqual(fan.recover_fan(quiet=True), 0)
        runner.assert_not_called()

    def test_write_access_accepts_wheel_group(self) -> None:
        with (
            mock.patch.object(fan.os, "geteuid", return_value=1000),
            mock.patch.object(fan.os, "getgroups", return_value=[1000]),
            mock.patch.object(fan.os, "getegid", return_value=1000),
            mock.patch.object(fan.grp, "getgrgid", return_value=mock.Mock(gr_name="wheel")),
        ):
            self.assertEqual(fan.asusctl_write_access(), (True, ""))

    def test_write_access_rejects_unlisted_group(self) -> None:
        with (
            mock.patch.object(fan.os, "geteuid", return_value=1000),
            mock.patch.object(fan.os, "getgroups", return_value=[1000]),
            mock.patch.object(fan.os, "getegid", return_value=1000),
            mock.patch.object(fan.grp, "getgrgid", return_value=mock.Mock(gr_name="video")),
        ):
            allowed, reason = fan.asusctl_write_access()
        self.assertFalse(allowed)
        self.assertIn("wheel/adm/sudo/users", reason)

    def test_write_access_allows_root(self) -> None:
        with mock.patch.object(fan.os, "geteuid", return_value=0):
            self.assertEqual(fan.asusctl_write_access(), (True, ""))

    def test_boost_on_refuses_without_write_access(self) -> None:
        with (
            mock.patch.object(fan.shutil, "which", return_value="/usr/bin/asusctl"),
            mock.patch.object(fan, "asusctl_write_access", return_value=(False, "no access")),
            mock.patch.object(fan, "snapshot_profiles") as snapshot,
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(fan.fan_boost_on(mock.Mock()), 1)
        snapshot.assert_not_called()
        self.assertFalse(fan.load_fan_state()["active"])

    def test_boost_on_and_off_snapshot_restore(self) -> None:
        with (
            mock.patch.object(fan.shutil, "which", return_value="/usr/bin/asusctl"),
            mock.patch.object(fan, "asusctl_write_access", return_value=(True, "")),
            mock.patch.object(fan, "snapshot_profiles", return_value=(BASELINE, "")),
            mock.patch.object(fan, "_apply_boost", return_value=(True, "")),
            mock.patch.object(fan, "_restore_baseline", return_value=[]),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(fan.fan_boost_on(mock.Mock()), 0)
            state = fan.load_fan_state()
            self.assertTrue(state["active"])
            self.assertEqual(state["baseline"], BASELINE)
            self.assertEqual(fan.fan_boost_off(mock.Mock()), 0)
            self.assertFalse(fan.load_fan_state()["active"])

    def test_cli_parses_fan_commands(self) -> None:
        parser = cli.build_parser()
        status = parser.parse_args(["fan", "status", "--json"])
        self.assertTrue(status.json)
        boost = parser.parse_args(["fan", "boost", "on"])
        self.assertEqual(boost.state, "on")
        off = parser.parse_args(["fan", "boost", "off"])
        self.assertEqual(off.state, "off")

    def test_status_json_includes_state(self) -> None:
        fan.save_fan_state(
            {
                "active": True,
                "phase": "active",
                "preset": "cooling-boost",
                "baseline": BASELINE,
            }
        )
        with redirect_stdout(io.StringIO()) as out:
            fan.fan_status(mock.Mock(json=True))
        parsed = json.loads(out.getvalue())
        self.assertTrue(parsed["active"])
        self.assertIn("baseline", parsed)


if __name__ == "__main__":
    unittest.main()
