#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mocked multi-policy CPU and AC/battery fixtures."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gaming_mode import hardware


class HybridHardwareTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cpu = Path(self.tmp.name) / "cpu"
        self.power = Path(self.tmp.name) / "power_supply"
        self.cpu.mkdir()
        self.power.mkdir()
        self.addCleanup(hardware._helper_capabilities_cache.clear)

    def policy(
        self,
        name: str,
        *,
        governor: str = "powersave",
        epp: str = "balance_performance",
        prefs: str = "performance balance_performance balance_power power",
        governors: str = "performance powersave",
        max_khz: int = 3_000_000,
        hw_khz: int = 5_000_000,
    ) -> Path:
        path = self.cpu / "cpufreq" / name
        path.mkdir(parents=True)
        (path / "scaling_governor").write_text(governor, encoding="utf-8")
        if epp:
            (path / "energy_performance_preference").write_text(epp, encoding="utf-8")
            (path / "energy_performance_available_preferences").write_text(
                prefs, encoding="utf-8"
            )
        (path / "scaling_available_governors").write_text(
            governors, encoding="utf-8"
        )
        (path / "scaling_max_freq").write_text(str(max_khz), encoding="utf-8")
        (path / "cpuinfo_max_freq").write_text(str(hw_khz), encoding="utf-8")
        return path

    def supply(
        self, name: str, kind: str, *, online: str = "", present: str = ""
    ) -> None:
        path = self.power / name
        path.mkdir()
        (path / "type").write_text(kind, encoding="utf-8")
        if online:
            (path / "online").write_text(online, encoding="utf-8")
        if present:
            (path / "present").write_text(present, encoding="utf-8")

    def test_policy_snapshots_and_intersection(self) -> None:
        self.policy("policy0", governors="performance powersave")
        self.policy("policy1", governors="powersave schedutil")
        with mock.patch.object(hardware, "CPU_ROOT", self.cpu):
            self.assertEqual(hardware.available_governors(), ["powersave"])
            self.assertEqual(len(hardware.cpu_policy_snapshots()), 2)

    def test_governor_ok_checks_every_policy(self) -> None:
        self.policy("policy0", governor="powersave")
        self.policy("policy1", governor="performance")
        with mock.patch.object(hardware, "CPU_ROOT", self.cpu):
            self.assertFalse(hardware.governors_ok("powersave"))
            self.assertEqual(hardware.governors(), ["powersave", "performance"])

    def test_epp_mismatches_are_deduplicated(self) -> None:
        self.policy("policy0", epp="power")
        self.policy("policy1", epp="power")
        self.policy("policy2", epp="balance_performance")
        with mock.patch.object(hardware, "CPU_ROOT", self.cpu):
            self.assertEqual(
                hardware.epp_mismatches("balance_performance"), ["power"]
            )
            self.assertEqual(hardware.epp_mismatches("power"), ["balance_performance"])

    def test_cool_cap_checks_every_policy(self) -> None:
        self.policy("policy0", max_khz=3_000_000, hw_khz=5_000_000)
        self.policy("policy1", max_khz=4_500_000, hw_khz=5_000_000)
        with mock.patch.object(hardware, "CPU_ROOT", self.cpu):
            self.assertFalse(hardware.cool_max_ok(80))
            self.assertTrue(hardware.cool_max_ok(95))

    def test_cool_cap_rejects_missing_hw_limit(self) -> None:
        path = self.policy("policy0")
        (path / "cpuinfo_max_freq").unlink()
        with mock.patch.object(hardware, "CPU_ROOT", self.cpu):
            self.assertFalse(hardware.cool_max_ok(80))

    def test_usb_pd_online_is_ac(self) -> None:
        self.supply("BAT0", "Battery", present="1")
        self.supply("AC", "Mains", online="0")
        self.supply("USBC", "USB_PD", online="1")
        with mock.patch.object(hardware, "POWER_SUPPLY_ROOT", self.power):
            self.assertFalse(hardware.on_battery())

    def test_usb_c_offline_is_battery(self) -> None:
        self.supply("BAT0", "Battery", present="1")
        self.supply("USBC", "USB_TYPE_C", online="0")
        with mock.patch.object(hardware, "POWER_SUPPLY_ROOT", self.power):
            self.assertTrue(hardware.on_battery())

    def test_removed_battery_is_not_a_battery(self) -> None:
        self.supply("BAT0", "Battery", present="0")
        with mock.patch.object(hardware, "POWER_SUPPLY_ROOT", self.power):
            self.assertFalse(hardware.on_battery())

    def test_multiple_batteries_and_one_online_ac(self) -> None:
        self.supply("BAT0", "Battery", present="1")
        self.supply("BAT1", "Battery", present="1")
        self.supply("AC", "USB_CDP", online="1")
        with mock.patch.object(hardware, "POWER_SUPPLY_ROOT", self.power):
            self.assertFalse(hardware.on_battery())


if __name__ == "__main__":
    unittest.main()
