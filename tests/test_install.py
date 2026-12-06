#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Installer and uninstaller tests using a temporary HOME and fake systemctl."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / "install-user.sh"
UNINSTALL = ROOT / "uninstall-user.sh"


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.home.mkdir()
        self.bin = base / "bin"
        self.bin.mkdir()
        self.log = base / "systemctl.log"
        systemctl = self.bin / "systemctl"
        systemctl.write_text(
            "#!/bin/bash\n"
            'printf "%s\\n" "$*" >> "$SYSTEMCTL_LOG"\n'
            "exit 0\n",
            encoding="utf-8",
        )
        systemctl.chmod(0o755)

    def run_script(self, script: Path, *args: str) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        env["HOME"] = str(self.home)
        env["XDG_CONFIG_HOME"] = str(self.home / ".config")
        env["XDG_STATE_HOME"] = str(self.home / ".local/state")
        env["SYSTEMCTL_LOG"] = str(self.log)
        env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
        return subprocess.run(
            ["bash", str(script), *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def config(self) -> Path:
        return self.home / ".config/gamemode.ini"

    def unit(self, name: str) -> Path:
        return self.home / ".config/systemd/user" / name

    def cli_link(self) -> Path:
        return self.home / ".local/bin/gaming-mode"

    def backups(self, target: Path) -> list[Path]:
        return sorted(target.parent.glob(target.name + ".bak.*"))

    def test_first_install_creates_user_files(self) -> None:
        result = self.run_script(INSTALL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(self.cli_link()), self.config().read_text(encoding="utf-8"))
        self.assertTrue(self.cli_link().is_symlink())
        self.assertEqual(
            os.readlink(self.cli_link()), str(ROOT / "bin/gaming-mode")
        )
        self.assertTrue(self.unit("gaming-mode-recover.service").is_file())
        self.assertTrue(self.unit("gaming-mode-guard.service").is_file())
        log = self.log.read_text(encoding="utf-8")
        self.assertIn("--user enable --now gaming-mode-recover.service", log)

    def test_second_install_preserves_config_and_does_not_backup_unchanged_files(
        self,
    ) -> None:
        self.assertEqual(self.run_script(INSTALL).returncode, 0)
        marker = "\n# user edit\n"
        with self.config().open("a", encoding="utf-8") as handle:
            handle.write(marker)

        result = self.run_script(INSTALL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(marker, self.config().read_text(encoding="utf-8"))
        self.assertEqual(self.backups(self.config()), [])
        self.assertEqual(self.backups(self.cli_link()), [])
        self.assertEqual(self.backups(self.unit("gaming-mode-recover.service")), [])
        self.assertEqual(self.backups(self.unit("gaming-mode-guard.service")), [])

    def test_changed_unit_is_backed_up_and_replaced(self) -> None:
        self.assertEqual(self.run_script(INSTALL).returncode, 0)
        guard = self.unit("gaming-mode-guard.service")
        marker = "\n# local edit\n"
        with guard.open("a", encoding="utf-8") as handle:
            handle.write(marker)

        result = self.run_script(INSTALL)
        self.assertEqual(result.returncode, 0, result.stderr)
        backups = self.backups(guard)
        self.assertEqual(len(backups), 1)
        self.assertIn(marker, backups[0].read_text(encoding="utf-8"))
        self.assertNotIn(marker, guard.read_text(encoding="utf-8"))

    def test_force_regenerates_config_with_backup(self) -> None:
        self.assertEqual(self.run_script(INSTALL).returncode, 0)
        marker = "\n# user edit\n"
        with self.config().open("a", encoding="utf-8") as handle:
            handle.write(marker)

        result = self.run_script(INSTALL, "--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        backups = self.backups(self.config())
        self.assertEqual(len(backups), 1)
        self.assertIn(marker, backups[0].read_text(encoding="utf-8"))
        self.assertNotIn(marker, self.config().read_text(encoding="utf-8"))

    def test_uninstall_keeps_user_config_by_default(self) -> None:
        self.assertEqual(self.run_script(INSTALL).returncode, 0)
        result = self.run_script(UNINSTALL)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.cli_link().exists())
        self.assertFalse(self.unit("gaming-mode-recover.service").exists())
        self.assertFalse(self.unit("gaming-mode-guard.service").exists())
        self.assertTrue(self.config().is_file())

    def test_uninstall_refuses_while_training_is_active(self) -> None:
        self.assertEqual(self.run_script(INSTALL).returncode, 0)
        state = self.home / ".local/state/gaming-mode"
        state.mkdir(parents=True)
        (state / "training.json").write_text(
            '{"active":true,"phase":"running"}', encoding="utf-8"
        )
        result = self.run_script(UNINSTALL)
        self.assertEqual(result.returncode, 1)
        self.assertTrue(self.cli_link().is_symlink())
        self.assertTrue(self.unit("gaming-mode-recover.service").is_file())

    def test_uninstall_purge_removes_generated_config_and_state(self) -> None:
        self.assertEqual(self.run_script(INSTALL).returncode, 0)
        config_dir = self.home / ".config/gaming-mode"
        state_dir = self.home / ".local/state/gaming-mode"
        config_dir.mkdir(parents=True)
        state_dir.mkdir(parents=True)
        (config_dir / "config.json").write_text("{}", encoding="utf-8")
        (state_dir / "marker").write_text("x", encoding="utf-8")

        result = self.run_script(UNINSTALL, "--purge")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.config().exists())
        self.assertFalse(config_dir.exists())
        self.assertFalse(state_dir.exists())

    def test_unknown_option_fails(self) -> None:
        result = self.run_script(INSTALL, "--not-an-option")
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
