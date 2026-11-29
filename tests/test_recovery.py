#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Boot-aware recovery tests that never touch real hardware."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from gaming_mode import lifecycle, state as state_mod


class RecoveryTests(unittest.TestCase):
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

    def test_save_state_records_boot_id(self) -> None:
        with mock.patch.object(state_mod, "current_boot_id", return_value="boot-a"):
            state_mod.save_state(
                {"active": True, "reasons": ["manual"], "cpu_profile": "auto"}
            )
        saved = state_mod.load_state()
        self.assertEqual(saved["boot_id"], "boot-a")
        self.assertTrue(saved["active"])

    def test_state_is_stale_compares_boot_id(self) -> None:
        with mock.patch.object(state_mod, "current_boot_id", return_value="boot-a"):
            self.assertTrue(state_mod.state_is_stale({"boot_id": "boot-b"}))
            self.assertFalse(state_mod.state_is_stale({"boot_id": "boot-a"}))

    def test_state_is_stale_without_boot_id_uses_timestamp(self) -> None:
        with (
            mock.patch.object(state_mod, "current_boot_id", return_value=""),
            mock.patch.object(state_mod, "boot_time", return_value=1_000),
        ):
            self.assertTrue(state_mod.state_is_stale({"updated": 500}))
            self.assertFalse(state_mod.state_is_stale({"updated": 1_500}))

    def test_state_is_stale_without_boot_time_is_conservative(self) -> None:
        with (
            mock.patch.object(state_mod, "current_boot_id", return_value=""),
            mock.patch.object(state_mod, "boot_time", return_value=None),
        ):
            self.assertTrue(state_mod.state_is_stale({"updated": 0}))
            self.assertFalse(state_mod.state_is_stale({"updated": 1}))

    def test_recover_leaves_current_boot_state_active(self) -> None:
        state_mod.save_state({"active": True, "reasons": ["manual"]})
        with (
            mock.patch.object(lifecycle, "state_is_stale", return_value=False),
            mock.patch.object(lifecycle, "_deactivate") as deactivate,
        ):
            rc = lifecycle.cmd_recover(None)
        self.assertEqual(rc, 0)
        deactivate.assert_not_called()
        self.assertTrue(state_mod.load_state()["active"])

    def test_recover_deactivates_stale_state(self) -> None:
        state_mod.save_state({"active": True, "reasons": ["manual"]})
        with (
            mock.patch.object(lifecycle, "state_is_stale", return_value=True),
            mock.patch.object(lifecycle, "_deactivate", return_value=0) as deactivate,
        ):
            rc = lifecycle.cmd_recover(None)
        self.assertEqual(rc, 0)
        deactivate.assert_called_once_with(True, None, quiet=True)


if __name__ == "__main__":
    unittest.main()
