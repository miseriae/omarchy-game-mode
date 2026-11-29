#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Platform, power-manager, and fan fallback tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gaming_mode import hardware, telemetry


class PlatformTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dmi = Path(self.tmp.name) / "dmi"
        self.acpi = Path(self.tmp.name) / "acpi"
        self.hwmon = Path(self.tmp.name) / "hwmon"
        self.dmi.mkdir()
        self.acpi.mkdir()
        self.hwmon.mkdir()

    def test_dmi_and_kernel_metadata(self) -> None:
        (self.dmi / "sys_vendor").write_text("LENOVO\n", encoding="utf-8")
        (self.dmi / "product_name").write_text("Legion 7\n", encoding="utf-8")
        (self.dmi / "board_name").write_text("Legion Board\n", encoding="utf-8")
        (self.dmi / "bios_version").write_text("BIOS-1\n", encoding="utf-8")
        with (
            mock.patch.object(hardware, "DMI_ROOT", self.dmi),
            mock.patch.object(hardware, "kernel_info", return_value={"release": "6.12"}),
        ):
            info = hardware.dmi_info()
            kernel = hardware.kernel_info()
        self.assertEqual(info["vendor"], "LENOVO")
        self.assertEqual(info["product"], "Legion 7")
        self.assertEqual(kernel["release"], "6.12")

    def test_platform_profile(self) -> None:
        (self.acpi / "platform_profile").write_text("performance\n", encoding="utf-8")
        (self.acpi / "platform_profile_choices").write_text(
            "quiet balanced performance\n", encoding="utf-8"
        )
        with mock.patch.object(hardware, "PLATFORM_ROOT", self.acpi):
            info = hardware.platform_profile_info()
        self.assertEqual(info["profile"], "performance")
        self.assertEqual(info["choices"], ["quiet", "balanced", "performance"])

    def test_power_manager_detection(self) -> None:
        def fake_run(cmd, timeout=3.0):
            unit = cmd[-1]
            active = unit in ("power-profiles-daemon.service", "tlp.service")
            return mock.Mock(
                returncode=0 if active else 3,
                stdout="active\n" if active else "inactive\n",
            )

        with mock.patch.object(hardware, "run", side_effect=fake_run):
            info = hardware.power_management_info()
        self.assertTrue(info["ppd"])
        self.assertTrue(info["tlp"])
        self.assertFalse(info["tuned"])

    def test_fan_fallback_uses_labels_and_drivers(self) -> None:
        asus = self.hwmon / "hwmon0"
        asus.mkdir()
        (asus / "name").write_text("asus\n", encoding="utf-8")
        (asus / "fan1_input").write_text("2800\n", encoding="utf-8")
        (asus / "fan1_label").write_text("CPU Fan\n", encoding="utf-8")
        (asus / "fan2_input").write_text("2300\n", encoding="utf-8")
        (asus / "fan2_label").write_text("GPU Fan\n", encoding="utf-8")
        unknown = self.hwmon / "hwmon1"
        unknown.mkdir()
        (unknown / "name").write_text("unknown\n", encoding="utf-8")
        (unknown / "fan1_input").write_text("1000\n", encoding="utf-8")
        with mock.patch.object(telemetry, "HWMON_ROOT", self.hwmon):
            fans = telemetry._fans_from_hwmon()
        self.assertEqual(fans["cpu_rpm"], 2800)
        self.assertEqual(fans["gpu_rpm"], 2300)
        self.assertIn("other", fans)

    def test_sensors_fan_parser(self) -> None:
        text = "cpu_fan: 2800 RPM\nGPU Fan: 2300 RPM\nchassis: 1000 RPM\n"
        fans = telemetry._sensor_fans(text)
        self.assertEqual(fans["cpu_rpm"], 2800)
        self.assertEqual(fans["gpu_rpm"], 2300)


if __name__ == "__main__":
    unittest.main()
