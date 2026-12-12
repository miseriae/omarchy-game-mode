# Changelog

<!-- SPDX-License-Identifier: MIT -->

## Unreleased

- Made `install-user.sh` safe to re-run: an existing `gamemode.ini` is
  preserved unless `--force` is used, units are only replaced when they change,
  and unchanged CLI links no longer create backups.
- Made recovery boot-aware. State records the kernel boot ID, and the login
  unit only clears state from an earlier boot; pre-boot-ID state falls back to
  the boot timestamp so upgrading during a live session is safe.
- Added `uninstall-user.sh`, which stops the user units, restores the current
  session through `gaming-mode off`, and keeps user config/state unless
  `--purge` is given.
- Made `uninstall-helper` end game mode and stop the guard before removing the
  root helper. The helper uninstaller now resets EPP to a balanced value when
  PPD is not active.
- Validated the desktop user name before writing the polkit rule.
- Added `doctor --json-only`, malformed config/state warnings, CLI-link/user
  unit checks, and missing `gamemode.ini` hook-path checks.
- Fixed the `status` PPD detail when only a baseline is known, and translated
  the remaining panel/bar status strings. `scripts/check.sh` now verifies that
  every `strings.t(...)` key exists in `i18n/en.json`.
- Checked governor, EPP, and frequency caps across every cpufreq policy, so
  Intel P/E hybrids and multi-policy AMD/Intel systems cannot report a partial
  COOL cap as healthy. The helper now continues across policy failures and
  reports partial application.
- Recognized USB-C PD/type-C/CDP/DCP AC supplies and removable/multiple
  batteries in the CLI battery state.
- Added helper capability v3 and restore profiles for captured governor/EPP
  baselines, fixing exit behavior on PPD-less systems without changing the PPD
  path.
- Added integrated/discrete GPU role detection (including Intel Arc local
  memory and runtime state), NVML telemetry fallback, multi-GPU selection, and
  a `gpu_source` config override. The guard now holds instead of using the iGPU
  when a discrete GPU exists but has no telemetry.
- Added DMI/kernel/platform-profile diagnostics, PSI and power-manager conflict
  warnings, vendor tool/module detection, and broader fan hwmon coverage.
- Added a separate reversible model-training mode with PPD balanced, CPU COOL,
  an 80 W default NVIDIA power cap, a thermal/power guard, exclusive state/lock,
  exact baseline restore, and stale-state recovery. Game Mode and training mode
  cannot overlap.
- Added the narrow GPU power-limit helper and polkit unit; training refuses to
  start until the helper capability v3 and GPU helper are installed.
- Added an independent, opt-in ASUS fan boost with exact curve snapshots,
  profile-wide restore, stale-boot recovery, and a panel control. It is off by
  default, hidden under the Advanced section, and never writes fan curves on
  normal Game Mode/training operations.
- Made the panel body scrollable so expanded Advanced and fan controls remain
  reachable on shorter screens.
- Fixed fan boost apply: ASUS requires eight curve points, not four. The preset
  is now expanded to eight points, and apply failures report the real asusctl
  error instead of only a generic rollback message.
- Added installer, uninstaller, boot-aware recovery, multi-policy CPU, AC/battery,
  GPU topology, platform/fan, training-mode, and fan-boost tests (88 total).

## 0.7.1 — 2026-11-29

- Refactored the monolithic 3,000-line CLI into the `gaming_mode/` package.
  `bin/gaming-mode` is now a thin launcher, while lifecycle, telemetry,
  hardware, profiles, guard, status, doctor, and configuration live in focused
  modules.
- Preserved the CLI, systemd units, helper interfaces, status/doctor output,
  and mock-based hardware tests. No hardware behavior changed.

## 0.7.0 — 2026-11-29

- Made PPD optional. Game Mode now activates with PPD, with the CPU helper, or
  with both; it refuses safely only when neither control is available.
- Added the helper `--capabilities` contract (version 2) with a backward-
  compatible fallback for older helpers.
- Added a `doctor` warning for the Omarchy 4.5 Agents refresh burst when many
  unused providers share the default 900-second interval.
- Added English translation scaffolding via `i18n/en.json` and
  `Commons.Translations`.
- Added mocked hardware fixtures for Intel/AMD/no-EPP/no-PPD/no-helper and
  Agents configuration paths.
- Updated requirements and troubleshooting for PPD-less systems and the
  Omarchy Agents issue.

## 0.6.2 — 2026-11-28

- Clarified the off-state panel: the PPD baseline is no longer repeated when it
  matches the active profile, and COOL/auto/adaptive defaults are marked as
  defaults/next-session values.

## 0.6.1 — 2026-11-28

- Compacted the active COOL panel so the MAX controls fit on a 1440p screen.
- Refreshed the panel and full-desktop previews for the 0.6.x UI.

## 0.6.0 — 2026-11-28

- Added capability detection for AMD/Intel/other CPUs, cpufreq drivers,
  available governors, and EPP. The safe/COOL/MAX profiles are hidden when the
  CPU or helper cannot apply them.
- Added GPU telemetry fallbacks for AMD `amdgpu` and Intel `i915`/`xe`; the
  panel no longer says “No NVIDIA data” on non-NVIDIA systems. NVIDIA
  board-limit/reliability throttle bits are decoded instead of shown raw.
- Added an optional adaptive COOL guard. It applies COOL only while CPU
  pressure is low and the GPU is busy, restores safe in CPU-bound scenes, and
  repairs governor/EPP drift after PPD changes. NVIDIA sampling uses NVML
  instead of spawning `nvidia-smi` every interval.
- Added `cool_max_pct` (50–95, default 80) with panel shortcuts for 75/80/85%.
  Older helpers fall back to 80% and report the fallback.
- Made ASUS tools, GameMode, PPD actions, `scx_lavd`, MangoHud, and shader
  caches explicit optional capabilities in `gaming-mode doctor`.
- Defaults remain safe: COOL, auto-COOL, and adaptive COOL are opt-in.
- Added `scripts/check.sh`, pure-logic tests, and GitHub Actions validation.
- Added performance notes for PPD panel power savings, sched_ext/`scx_lavd`,
  shader caches, and Hyprland VRR.
- Fixed the bar widget dropping the `cool` profile from the state file.

## 0.5.2

- Restored the bar hit area and tooltip after the icon refactor.
- Added `iconScale`, active/inactive bar colors, and full-screen previews.
- Fixed helper detection when the polkit rule is root-only.
- Added delayed auto-COOL, configurable defaults, and `doctor` cleanup checks.

## 0.5.1

- Fixed the bar icon hover target and tooltip.
- Improved active/inactive icon coloring and panel header contrast.

## 0.5.0

- Added COOL/MAX CPU profiles, Default CPU/Auto COOL panel controls, and
  preview images.
- Added the narrow helper profiles and polkit rules.

## 0.4.0

- Added the COOL CPU max-frequency cap and helper support.

## 0.3.0

- Added EPP-aware CPU profiles and the safe governor helper.

## 0.2.0

- Added the GameMode custom hooks and login recovery unit.

## 0.1.0

- Initial bar widget and PPD game-mode toggle.
