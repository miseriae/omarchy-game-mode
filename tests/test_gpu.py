#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mocked hybrid GPU topology and guard selection tests."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gaming_mode import hardware, telemetry


def card(
    name: str,
    vendor: str,
    driver: str,
    *,
    role: str = "unknown",
    integrated: bool = False,
    vram: float | None = None,
    util: float | None = 50.0,
) -> dict:
    return {
        "card": name,
        "vendor": vendor,
        "driver": driver,
        "role": role,
        "integrated": integrated,
        "vram_total_mib": vram,
        "lmem_total_mib": None,
        "boot_vga": False,
        "runtime_status": "active",
        "pci_id": "",
        "product_name": "",
        "vendor_id": "",
        "util": util,
    }


class GpuTopologyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.drm = Path(self.tmp.name) / "drm"
        self.drm.mkdir()

    def make_card(
        self,
        name: str,
        vendor_id: str,
        driver: str,
        *,
        vram: int | None = None,
        lmem: int | None = None,
    ) -> None:
        device = self.drm / name / "device"
        device.mkdir(parents=True)
        (device / "vendor").write_text(vendor_id, encoding="utf-8")
        (device / "driver").mkdir()
        (device / "driver" / ".keep").write_text("", encoding="utf-8")
        if vram is not None:
            (device / "mem_info_vram_total").write_text(str(vram), encoding="utf-8")
        if lmem is not None:
            (device / "lmem_total_bytes").write_text(str(lmem), encoding="utf-8")
        (device / "uevent").write_text("PCI_ID=1234:5678\n", encoding="utf-8")

    def test_drm_roles_include_intel_arc(self) -> None:
        self.make_card("card0", "0x8086", "i915")
        self.make_card(
            "card1", "0x8086", "xe", lmem=8 * 1024 * 1024 * 1024
        )
        self.make_card("card2", "0x1002", "amdgpu", vram=512 * 1024 * 1024)
        self.make_card("card3", "0x1002", "amdgpu", vram=8 * 1024 * 1024 * 1024)
        self.make_card("card4", "0x10de", "nvidia")
        with mock.patch.object(hardware, "DRM_ROOT", self.drm):
            cards = {item["card"]: item for item in hardware.drm_cards()}
            caps = hardware.gpu_capabilities()
        self.assertEqual(cards["card0"]["role"], "integrated")
        self.assertEqual(cards["card1"]["role"], "discrete")
        self.assertEqual(cards["card2"]["role"], "integrated")
        self.assertEqual(cards["card3"]["role"], "discrete")
        self.assertEqual(cards["card4"]["role"], "discrete")
        self.assertTrue(caps["has_discrete"])
        self.assertTrue(caps["has_integrated"])

    def test_guard_does_not_fall_back_to_igpu_when_dgpu_has_no_telemetry(
        self,
    ) -> None:
        cards = [
            card("card0", "amd", "amdgpu", role="integrated", integrated=True, util=80),
            card("card1", "nvidia", "nvidia", role="discrete"),
        ]
        with (
            mock.patch.object(telemetry, "drm_cards", return_value=cards),
            mock.patch.object(telemetry, "nvidia_utilization_nvml", return_value=None),
            mock.patch.object(telemetry, "_nvidia_smi_utilization", return_value=None),
            mock.patch.object(
                telemetry,
                "_card_utilization",
                side_effect=lambda item: item.get("util"),
            ),
        ):
            self.assertIsNone(telemetry.gpu_busy_percent("auto"))

    def test_guard_uses_discrete_utilization(self) -> None:
        cards = [
            card("card0", "amd", "amdgpu", role="integrated", integrated=True, util=80),
            card("card1", "amd", "amdgpu", role="discrete", util=70),
        ]
        with (
            mock.patch.object(telemetry, "drm_cards", return_value=cards),
            mock.patch.object(
                telemetry,
                "_card_utilization",
                side_effect=lambda item: item.get("util"),
            ),
        ):
            self.assertEqual(telemetry.gpu_busy_percent("auto"), 70)
            self.assertEqual(telemetry.gpu_busy_percent("amd"), 80)

    def test_guard_uses_igpu_when_system_is_integrated_only(self) -> None:
        cards = [
            card("card0", "intel", "i915", role="integrated", integrated=True, util=80)
        ]
        with (
            mock.patch.object(telemetry, "drm_cards", return_value=cards),
            mock.patch.object(
                telemetry,
                "_card_utilization",
                side_effect=lambda item: item.get("util"),
            ),
        ):
            self.assertEqual(telemetry.gpu_busy_percent("auto"), 80)

    def test_guard_source_none_disables_gpu_signal(self) -> None:
        with mock.patch.object(telemetry, "drm_cards") as cards:
            self.assertIsNone(telemetry.gpu_busy_percent("none"))
            cards.assert_not_called()

    def test_card_snapshot_uses_role_and_lmem(self) -> None:
        self.make_card(
            "card1", "0x8086", "xe", lmem=8 * 1024 * 1024 * 1024
        )
        with mock.patch.object(hardware, "DRM_ROOT", self.drm):
            item = hardware.drm_cards()[0]
        with mock.patch.object(telemetry, "DRM_ROOT", self.drm):
            snapshot = telemetry._card_snapshot(item)
        self.assertEqual(snapshot["role"], "discrete")
        self.assertFalse(snapshot["integrated"])
        self.assertEqual(snapshot["memory_total_mib"], 8192.0)


if __name__ == "__main__":
    unittest.main()
