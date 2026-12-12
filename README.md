# Game Mode for Omarchy

![Game Mode panel](preview.png)

On the desktop:

![Game Mode panel on the Omarchy bar](preview-screen.png)

A reversible game-mode controller and Omarchy bar widget for Linux laptops and
desktops. It is tested on an ASUS AMD/NVIDIA hybrid, but detects CPU, GPU,
platform, power-manager, and GameMode capabilities instead of assuming that
specific hardware is present.

The default game-mode profile is:

- PPD profile **performance** (platform profile, fans), when PPD is available
- CPU governor **powersave** (the load-scaling governor), when available
- EPP **balance_performance** from the safe CPU profile, when EPP is exposed
- CPU profile **auto** (no all-core frequency pinning)

PPD is optional. If it is not installed, Game Mode can still apply the CPU
profile through the helper. At least one of PPD or the CPU helper must be
present; otherwise the CLI refuses to activate and explains why.

On `amd-pstate-epp`, `powersave` + EPP `balance_performance` removes the
all-core frequency pin but still lets the active threads boost. EPP remains the
dominant knob; the panel shows the actual governor and EPP, and the Advanced
override is available for CPU-bound games.

For thermally limited machines there is also an optional **COOL CPU** profile:
governor `powersave`, EPP `power` when available, and a configurable cap
(default 80%) on the hardware maximum frequency. It is session-only and
reversible. The default cap is about 4.25 GHz on the 7940HX.

> **CPU helper note:** on some Omarchy/PPD setups, PPD `performance` sets the CPU
> governor to `performance`, and Feral GameMode's `cpugovctl` is not authorized
> to change it. The narrow CPU helper is therefore required for the safe, COOL,
> and MAX profiles. The widget itself never runs `sudo`; you install the helper
> explicitly in a terminal.

## Features

- Bar icon and popup panel: state, reasons, PPD profile, governor, EPP,
  GPU/CPU temperatures, SoC power/edge temperature, iGPU busy/clock,
  throttling, active fullscreen game, and fan RPM.
- Manual toggle plus automatic enter/exit through Feral GameMode's custom
  hooks. Keybind for games launched without `gamemoderun`. The manual toggle
  and keybind work even when GameMode is not installed.
- Battery confirmation: enabling game mode manually on battery requires
  confirmation.
- Collapsed Advanced section with a session-only COOL CPU profile (configurable
  max-frequency cap, default 80%) and a performance-governor MAX CPU override.
  Both are off by default and restored on exit; MAX CPU requires confirmation.
- Adaptive COOL guard: an optional user service that applies COOL only while
  CPU pressure is low and the GPU is busy, and restores the safe profile in
  CPU-bound scenes. It also repairs governor/EPP drift after PPD changes.
- Persistent defaults: choose safe/cool for new GameMode sessions, choose the
  COOL cap, and optionally apply COOL after a shader-compilation delay.
  `gaming-mode doctor` checks helper, PPD, profiles, GameMode, auto-COOL,
  telemetry, and optional performance tooling.
- Optional training mode: a separate, reversible workload for local model
  training with PPD balanced, CPU COOL, an 80 W default NVIDIA power cap, and a
  thermal/power guard. It never shares state or config with Game Mode.
- Optional fan boost: an independent ASUS-only fan-curve preset for manual
  thermal intervention. It is off by default, hidden under **CPU & fan controls
  (advanced)** in the panel, and restores the exact captured curves on shutdown.
- Capability detection: AMD/Intel/other CPU, EPP availability across every
  cpufreq policy, available governors, integrated/discrete GPU roles,
  NVIDIA/AMD/Intel telemetry, DMI/platform data, ASUS/vendor tools, and
  GameMode. The panel hides profiles that the machine or helper cannot apply.
- Modern AC detection: USB-C PD/type-C chargers and multiple batteries are
  treated correctly, so battery confirmation matches the actual power source.
- Optional PPD: CPU-only operation works when PPD is missing; PPD-only
  operation works when the root helper is not installed.
- `gaming-mode doctor` warns about the Omarchy 4.5 Agents refresh burst when
  many unused providers are enabled.
- Main panel labels and buttons use `Commons.Translations` with English
  catalogs in `i18n/en.json`; additional language catalogs can be added
  without changing the panel code.
- Event-driven updates: the service writes state and pushes an Omarchy shell
  IPC refresh. The bar does not poll `nvidia-smi`; thermal data is read only
  when the panel opens.
- Normal Game Mode does not change MUX, GPU power-limit, PPT, fan-curve, or
  background-service settings. Training mode has its own separate GPU power
  cap and restore path.
- No network access, telemetry, accounts, or remote code execution.

## Telemetry

The panel prefers NVIDIA telemetry through `nvidia-smi`, then NVML when the
command-line tool is missing, then AMD `amdgpu` or Intel `i915`/`xe` hwmon and
DRM sysfs. It distinguishes integrated and discrete GPUs, including Intel Arc
local memory, and never assumes NVIDIA is the only GPU.

On a hybrid system the panel keeps the iGPU and dGPU roles separate. The guard
uses discrete-GPU telemetry when a discrete GPU exists; if that telemetry is
unavailable, it holds rather than silently using the iGPU. Set
`gpu_source` explicitly if the automatic choice is wrong for your MUX/PRIME
configuration.

The panel reads the amdgpu `PPT` hwmon sensor and labels it **SoC PPT** only
when the card is integrated. On an APU the kernel documents that value as SoC
power **including the CPU**, not iGPU-only power. The iGPU row therefore shows
only busy percentage and sclk; the SoC row shows the package power and the
amdgpu edge temperature. The instantaneous value can occasionally glitch low,
so the service takes a short median. Treat it as a trend rather than a precise
power measurement.

## Requirements

- Omarchy Quattro (Hyprland + Omarchy shell)
- Python 3 (the user-level service)
- A systemd user session and `polkit`
- `power-profiles-daemon` (PPD) — optional; when absent, Game Mode can still
  apply the CPU profile through the helper
- A CPU with a `powersave` governor for the safe/COOL profiles; EPP is used
  when exposed. Intel `intel_pstate`, AMD `amd-pstate-epp`, and
  `acpi-cpufreq` are detected. Profiles that the CPU or helper cannot apply are
  hidden.
- Feral GameMode (`gamemode`) — optional, for automatic enter/exit; the widget
  and keybind work without it
- `nvidia-smi` — optional; NVML is used as a fallback when the command is
  missing
- AMD `amdgpu` or Intel `i915`/`xe` hwmon — optional, for non-NVIDIA telemetry
- `lm_sensors` — optional, for CPU/fan telemetry
- The narrow root CPU helper — required for the safe/COOL/MAX profiles;
  installed explicitly by the user. PPD-only operation is supported without it.

The service uses `busctl`/`powerprofilesctl` when present, `hyprctl`,
`systemctl`, and `notify-send`, all standard on Omarchy.

## Layout

```text
manifest.json                     Omarchy plugin manifest
BarWidget.qml                     bar icon + panel host
Panel.qml                         status panel
i18n/en.json                      translatable UI strings
bin/gaming-mode                   thin executable launcher
gaming_mode/
  cli.py                          argparse and command entry points
  lifecycle.py                    activation/deactivation/config
  guard.py                        adaptive COOL service loop
  status.py                       status payload and text formatting
  doctor.py                       capability and health checks
  hardware.py                     CPU/PPD/GPU/helper detection
  telemetry.py                    hwmon/NVML/thermal/window reads
  profiles.py                     CPU profiles and auto-COOL helpers
  training.py                     separate training workload and safety guard
  fan.py                          opt-in ASUS fan-curve snapshot/boost/restore
  config.py, state.py             persistent config/state
  paths.py, constants.py, util.py shared foundations
install-user.sh                   links the CLI, creates config if missing,
                                  installs the recovery/guard user units
uninstall-user.sh                 removes the user link and units (--purge also
                                  removes generated config/state)
gamemode.ini.in                   portable GameMode config template
systemd/gaming-mode-recover.service
systemd/gaming-mode-guard.service
helper/
  set-governor                    root-owned governor helper (legacy)
  set-cpu-profile                 root-owned governor/EPP/max-frequency helper
  set-gpu-power                   root-owned NVIDIA power-limit helper
  gaming-mode-governor@.service
  gaming-mode-cpu-profile@.service
  gaming-mode-gpu-power@.service
  49-gaming-mode-governor.rules
  install.sh
  uninstall.sh
scripts/check.sh                  local/CI validation
tests/test_logic.py               pure-logic tests
tests/test_hardware.py            mocked CPU/PPD/helper/Agents fixtures
tests/test_recovery.py            boot-aware recovery tests
tests/test_install.py             installer tests in a temporary HOME
tests/test_hybrid.py              multi-policy CPU and AC/battery fixtures
tests/test_gpu.py                 hybrid GPU role and guard selection
tests/test_platform.py            DMI, power-manager, and fan fallbacks
tests/test_training.py            training-mode apply/restore and preflight mocks
tests/test_fan.py                 mocked ASUS fan snapshot/boost/restore
CHANGELOG.md
```

## Install

### 1. Install the plugin

From the marketplace, or:

```sh
omarchy plugin add https://github.com/miseriae/omarchy-game-mode --enable
```

The plugin is a `bar-widget`; the widget alone does not install the user
service or the root helper. The widget needs the user service from step 2; the
advertised safe governor needs the helper from step 4. Step 3 is the optional
keybind.

### 2. Run the user-level setup

```sh
PLUGIN_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/io.github.miseriae.game-mode"
"$PLUGIN_DIR/install-user.sh"
```

The script:

- links `bin/gaming-mode` into `~/.local/bin/gaming-mode`
- creates `~/.config/gamemode.ini` only when it is missing; an existing file is
  preserved, and `--force` regenerates it after making a backup
- installs or updates the `gaming-mode-recover` and `gaming-mode-guard` user
  units only when their content changes
- enables the boot-aware `gaming-mode-recover` unit, which clears state only
  from an earlier boot
- prints the keybind, bar, helper, and `cpu auto` commands

It does not use `sudo`/`pkexec` and does not edit `bindings.lua` or
`shell.json`. It backs up an existing CLI link before replacing it. Re-running
the script is safe: it does not rewrite an existing `gamemode.ini` and does not
create duplicate unit/config backups.

The setup script prints the absolute CLI path. The examples below use
`gaming-mode`; Omarchy normally has `~/.local/bin` on `PATH`. If yours does not,
use the absolute path printed by the script.

### 3. Add the keybind

Add this to `~/.config/hypr/bindings.lua`, then reload Hyprland:

```lua
o.bind("SUPER + SHIFT + F12", "Toggle game mode", os.getenv("HOME") .. "/.local/bin/gaming-mode toggle --reason manual")
```

### 4. Install the CPU helper

The safe, COOL, and MAX profiles require the narrow root helper. Run this in a
terminal and enter your password once:

```sh
gaming-mode install-helper
```

It installs:

```text
/usr/local/lib/gaming-mode/set-governor
/usr/local/lib/gaming-mode/set-cpu-profile
/usr/local/lib/gaming-mode/set-gpu-power
/usr/local/lib/gaming-mode/LICENSE
/etc/systemd/system/gaming-mode-governor@.service
/etc/systemd/system/gaming-mode-cpu-profile@.service
/etc/systemd/system/gaming-mode-gpu-power@.service
/etc/polkit-1/rules.d/49-gaming-mode-governor.rules
```

The helper also supports `set-cpu-profile --capabilities`, which reports its
version, profile support, and restore capabilities as JSON. The CLI uses that
contract when available and falls back to script inspection for older helpers.
Helper capability version 3 adds baseline governor/EPP restore profiles.
Training mode additionally requires the GPU power-limit helper and helper
capability v3; both are installed by `gaming-mode install-helper`. An existing
v2 helper must be reinstalled before training can start.

The polkit rule allows only the local desktop user to start only the fixed
governor/profile instances. There is no sudoers grant, no daemon, and no
password prompt from the widget.

Then apply it to the current session:

```sh
gaming-mode cpu auto
```

`cpu auto` requires an active game-mode session. If game mode is off, enable the
widget first; otherwise the helper is used on the next game start. You can also
open the Game Mode panel and click **Reapply safe CPU profile**.

The helper applies the CPU profile:

- **safe:** governor `powersave`, EPP `balance_performance` when available
- **cool:** governor `powersave`, EPP `power` when available, max frequency
  `cool_max_pct` (default 80%) of the hardware maximum
- **max:** governor `performance`, EPP `performance` when available
- **governor-powersave:** governor only; resets the max-frequency cap. With
  PPD, PPD restores EPP on exit. Without PPD, helper capability v3 also restores
  the governor/EPP captured at activation; older helpers leave EPP unchanged.
- **governor-schedutil / ondemand / conservative / performance:** restore a
  captured baseline governor without changing EPP.
- **epp-default / balance-power / balance-performance / power / performance:**
  restore a captured baseline EPP without changing the governor or cap.

`cpu auto` applies **safe**; `cpu cool` applies **cool**; `cpu max` applies
**max**. A helper installed before 0.3.0 cannot set EPP; one installed before
0.4.0 cannot apply the COOL CPU cap; one installed before 0.6.0 only supports a
fixed 80% cap. A v2 helper adds the capability contract; v3 adds baseline
restore profiles. Older helpers continue to work, but PPD-less EPP restore
requires v3. Re-run `gaming-mode install-helper` to update.

The helper writes to every cpufreq policy and reports partial failures instead
of aborting after the first policy. This matters on Intel P/E hybrids and
multi-policy AMD/Intel systems.

The panel shows the actual governor and EPP and warns if either is not the
expected value for the active profile. It shows `COOL CPU` with the active cap
and `MAX CPU` for the performance override. MAX CPU requires a second
confirmation; on battery it also requires confirmation.

#### COOL CPU profile

The cool profile targets thermally limited hybrid laptops where the CPU and GPU
share a heatsink. It trades some CPU boost for cooling headroom:

```sh
gaming-mode cpu cool
gaming-mode config set cool_max_pct 85   # 50–95; default 80
```

It is session-only. `gaming-mode cpu auto` restores the safe profile and the
hardware maximum frequency; turning game mode off or uninstalling the helper
also resets the cap. The panel offers 75%, 80%, and 85% shortcuts when the
installed helper supports custom caps.

On a G713PV (Ryzen 9 7940HX + RTX 4060), a 4.2 GHz test cap (the default profile
is 80%, about 4.25 GHz) dropped CPU Tctl from ~96 °C to ~82 °C and let the GPU
hold 2460 MHz / 89–98 W. The game was GPU-bound, so the cap did not reduce FPS.
Results will vary with the game and chassis.

#### Persistent defaults and automatic COOL

The default profile and an optional delayed or adaptive COOL are stored in
`~/.config/gaming-mode/config.json`:

```sh
gaming-mode config show
gaming-mode config set default_cpu_profile safe   # or cool
gaming-mode config set auto_cool_delay_s 45       # 0 disables
gaming-mode config set cool_max_pct 80            # 50–95
gaming-mode config set adaptive_cool true         # opt-in guard
```

`auto_cool_delay_s` starts the session on the safe profile and applies COOL after
the delay, provided the user has not selected `max`, `cool`, or `auto` in the
meantime. It is intended to let shader compilation/loading use full CPU boost and
then move to the cooler profile for gameplay. Turning game mode off, or running
`gaming-mode cpu auto`, cancels a pending timer.

The plugin default is `safe` with auto-COOL and adaptive COOL disabled. A helper
from before 0.4.0 cannot apply COOL; the timer is not scheduled in that case.

#### Doctor

```sh
gaming-mode doctor
gaming-mode doctor --json
gaming-mode doctor --json-only
```

`--json` keeps the human-readable report and appends the JSON summary;
`--json-only` prints just the JSON object for scripts.

Checks the helper and its versioned capability contract, per-policy CPU
governors/EPP/frequency limits, PPD (optional), governor/EPP/max-frequency,
GameMode daemon (optional), stale state, auto-COOL/guard state, training state,
malformed config/state JSON, the CLI link and user units, `gamemode.ini` hook paths, the
`gamemodeauto` preload, DMI/platform/kernel data, battery/AC supplies, GPU
topology and telemetry, PSI, conflicting power managers, vendor tools/modules,
fan sources, shader caches, PPD actions, Hyprland VRR, and the Omarchy Agents
refresh burst. It returns status 1 for a broken configured state (profiles,
hooks, or config/state JSON), not for optional tools that are absent.

### 5. Confirm the bar widget

The `--enable` install normally places it on the bar. If it is not there:

```sh
omarchy plugin enable io.github.miseriae.game-mode
omarchy bar move io.github.miseriae.game-mode --section right
```

## Usage

```sh
gaming-mode on --reason manual
gaming-mode off --reason manual
gaming-mode toggle --reason manual
gaming-mode status
gaming-mode status --json --thermal
gaming-mode cpu cool                  # EPP power (when available) + COOL cap
gaming-mode cpu max --allow-battery   # Advanced helper required
gaming-mode cpu auto
gaming-mode config show
gaming-mode config set auto_cool_delay_s 45
gaming-mode config set adaptive_cool true
gaming-mode config set cool_max_pct 85
gaming-mode config set gpu_source auto
gaming-mode doctor
gaming-mode doctor --json-only  # machine-readable summary
gaming-mode train on            # separate model-training profile
gaming-mode train status
gaming-mode train off           # restore all captured baselines
gaming-mode fan status          # read-only ASUS fan state
gaming-mode fan boost on        # opt-in aggressive curves
gaming-mode fan boost off       # restore exact captured curves
gaming-mode recover
./scripts/check.sh        # local validation (qmllint/plugin validate when available)
```

`scripts/check.sh` is the primary gate. GitHub Actions runs it only for `v*`
tags and manual dispatches, not on every push.

`gaming-mode doctor` prints the detected CPU driver/profiles, GPU telemetry
sources, PPD actions, optional tools, shader caches, and Hyprland VRR state. It
returns status 1 only for a broken configured state, not for optional tools.

Exit codes: `3` = battery confirmation required, `4` = profile/governor action
failed, `5` = CPU helper not installed.

Feral GameMode's custom hooks use the absolute path written by the setup
script, e.g.:

```ini
[custom]
start=/absolute/path/to/gaming-mode on --reason gamemode
end=/absolute/path/to/gaming-mode off --reason gamemode
```

The service keeps a reason set, so manual, keybind, and automatic GameMode
activation coexist. The last reason restores the PPD baseline.

## Capabilities and fallbacks

The CLI and panel detect what the machine can actually do:

- **CPU:** vendor (`amd`, `intel`, `other`), cpufreq driver, per-policy
  governors/EPP/frequency limits, and whether EPP is exposed. The safe/COOL/MAX
  choices require support across all policies, not just `policy0`. Missing EPP
  is not an error; the helper still applies the governor and frequency cap.
- **GPU:** NVIDIA via `nvidia-smi` or NVML; AMD via `amdgpu` DRM and hwmon;
  Intel via `i915`/`xe` hwmon and GT frequency. Cards are classified as
  integrated or discrete (including Intel Arc local memory), and a system with
  only an AMD or Intel GPU shows its telemetry instead of “No NVIDIA data”.
- **Power:** USB-C PD/type-C/CDP/DCP supplies, multiple batteries, and removable
  batteries are recognized. `gpu_source` can override automatic GPU selection.
- **Vendor/platform:** DMI vendor/product/BIOS, kernel command line, platform
  profile, vendor tools/modules, and conflicting power managers are reported by
  `doctor`. MUX, fan curves, charge thresholds, and vendor performance modes
  remain manual.
- **GameMode:** optional. Without `gamemoded`, the bar, keybind, and
  `gaming-mode on/off` still work; only automatic enter/exit is lost.
- **PPD:** optional actions such as AMD panel power savings are reported by
  `doctor`, not enabled automatically.
- **COOL cap:** `cool_max_pct` accepts 50–95. The panel offers 75%, 80%, and
  85% shortcuts. A helper older than 0.6.0 only understands 80%; the CLI falls
  back to 80% and tells you to reinstall the helper.

## Hybrid laptops

Hybrid laptops vary more in firmware and power topology than in CPU vendor, so
the plugin treats several things as capability-based:

- **Multi-policy CPUs:** every cpufreq policy is checked for governor, EPP, and
  frequency limits. A COOL cap is only considered active when every policy is
  within the requested percentage. The guard repairs all policies after PPD
  changes them. This covers Intel P/E hybrids and systems that expose a policy
  per core cluster.
- **Integrated + discrete GPUs:** NVIDIA, AMD, and Intel cards are classified
  as integrated or discrete using DRM, VRAM/local-memory, and runtime state.
  Intel Arc local memory is detected instead of being treated as an iGPU.
  `gpus` in `status --json` lists every DRM card with its role.
- **Guard GPU choice:** when a discrete GPU exists, its utilization is
  authoritative. If the dGPU is runtime-suspended or its telemetry is missing,
  the guard holds instead of using the iGPU. Use
  `gaming-mode config set gpu_source nvidia|amd|intel` if the automatic choice
  is wrong for a MUX/PRIME setup, or `none` to disable the GPU signal.
- **Battery/AC:** USB-C PD and type-C supplies count as AC; multiple and
  removable batteries are handled. This keeps battery confirmation aligned
  with the actual power source on modern laptops.
- **PPD-less operation:** with PPD absent, the helper captures the governor and
  EPP before Game Mode starts and restores them on exit. Helper capability v3
  is required; older helpers leave EPP at its last value.
- **Power managers:** `doctor` reports active TLP, tuned, auto-cpufreq, and
  system76-power services because they can override governor/EPP. It also
  reports the ACPI platform profile.
- **MUX, fan curves, charge thresholds:** detected/reported where possible,
  but never changed automatically. Vendor tools such as `asusctl`,
  `supergfxctl`, Legion, Framework, MSI-EC, HP-WMI, and TUXEDO modules are
  reported for diagnostics only.

For a support report, include `gaming-mode doctor --json-only` and the CPU
policy/GPU topology lines. The plugin is tested on one ASUS AMD/NVIDIA laptop;
other hybrid combinations rely on the fallbacks above and benefit from
reported results.

## Fan boost

Fan boost is a separate, manual intervention for cases where the ASUS fan
curves are too conservative. It does not require Game Mode or training mode:

```sh
gaming-mode fan status
gaming-mode fan boost on
gaming-mode fan boost off
gaming-mode fan recover
```

`fan boost on` snapshots the exact CPU/GPU curves and enabled flags for the
Quiet, Balanced, and Performance ASUS profiles, then applies a cooling preset.
`fan boost off` restores those exact values. It never calls `asusctl
fan-curve --default`, which would restore factory curves instead of the user's
previous state.

ASUS stores fan curves persistently in `/etc/asusd/fan_curves.ron`, so fan
boost is not a temporary, in-memory setting. It remains active until `fan boost
off` or the next stale-state recovery. `gaming-mode recover` restores the saved
baseline after a crash or reboot. The default state is always **ASUS auto**;
the plugin never writes fan curves on install, login, Game Mode changes, or
training-mode changes.

The preset is:

```text
CPU/GPU:
50 °C: 30%
55 °C: 40%
60 °C: 50%
65 °C: 62%
70 °C: 75%
75 °C: 87%
80 °C: 100%
85 °C: 100%
```

ASUS requires exactly eight curve points, so the four anchor temperatures are
expanded into eight points.

The GPU curve is enabled as part of the preset. Use `fan boost off` if you
prefer the original ASUS behavior. Fan boost does not change PPD, CPU governor,
EPP, CPU frequency caps, or GPU power limits.

## Training mode

Training is a separate workload, not a variation of COOL:

```sh
gaming-mode train on
gaming-mode train status
gaming-mode train off
gaming-mode train recover
```

`train on` applies the profile and starts a background safety guard, then
returns. Start the training job separately (for example in tmux). It refuses to
run if Game Mode is active, the laptop is on battery, the CPU/GPU are already
hot, another GPU compute process exists, or the helper capabilities are
incomplete. It captures the current PPD/CPU/GPU baselines, then applies:

- PPD `balanced`
- CPU COOL (helper cap)
- NVIDIA power limit 80 W, or the current lower limit if one is already set

The training guard samples temperatures and power every two seconds. It applies
a safe CPU profile and a 60 W GPU limit after three samples above 81 °C GPU or
85 °C CPU (or above 85 W GPU / 55 W CPU package). It aborts the profile after
two samples at 86 °C GPU / 90 °C CPU, or immediately at 87 °C GPU / 92 °C CPU
or on AC loss. It never kills unrelated processes; stop the training process
before `train off` unless you use `--force`.

`train off` restores the exact captured GPU power limit, CPU governor/EPP/cap,
and PPD profile. It refuses while a GPU compute process is still running or the
CPU/GPU are still hot, so a training job cannot be left running with its safety
caps removed. Use `--force` only after stopping the job. `train recover` handles
a stale state after a power loss or reboot.

Training mode intentionally does **not** change NVIDIA clock locks, ASUS fan
curves, BIOS/EC settings, or the normal Game Mode config. Clock locks are not
reliably queryable, and fan-curve changes are not safely reversible without a
full snapshot. Use `nvidia-smi -q -d POWER` and `asusctl fan-curve --get-enabled`
in a terminal to inspect the hardware; the mode reports when the GPU fan curve is
disabled but does not rewrite it.

Game Mode and training mode are mutually exclusive. `gaming-mode on` refuses
while training is active, and `train on` refuses while Game Mode is active.

## Adaptive COOL guard

The guard is an optional user service started only while game mode is active.
It waits for `auto_cool_delay_s` before its first sample, then samples
`/proc/pressure/cpu` and GPU utilization every 10 seconds. After three
low-pressure/high-GPU samples it applies COOL; after three high-pressure or
low-GPU samples it restores safe. It also re-applies the current profile if PPD
changes the governor or EPP underneath it, checking every cpufreq policy. On
NVIDIA it reads utilization through NVML rather than spawning `nvidia-smi`
every interval; AMD/Intel use direct sysfs reads. When a discrete GPU exists,
its telemetry is authoritative for guard decisions.

```sh
gaming-mode config set adaptive_cool true
gaming-mode config set cpu_pressure_max 10   # 5–50
gaming-mode config set gpu_busy_min 50       # 30–90
gaming-mode config set gpu_source auto       # auto|nvidia|amd|intel|none
```

The guard respects explicit choices: manually selecting COOL or MAX stops it
for the session. The guard is a heuristic, not an FPS measurement. If a game is
GPU-bound but still sensitive to CPU boost, validate with MangoHud 1% lows
before leaving it enabled.

## Widget settings

```sh
omarchy bar set io.github.miseriae.game-mode icon 󰊗
omarchy bar set io.github.miseriae.game-mode label GAME
omarchy bar set io.github.miseriae.game-mode showLabel true
omarchy bar set io.github.miseriae.game-mode iconScale 1.33
omarchy bar set io.github.miseriae.game-mode pollInterval 60
omarchy bar set io.github.miseriae.game-mode confirmBattery true
omarchy bar set io.github.miseriae.game-mode showAdvanced true
```

`iconScale` is clamped to 0.8–2.0; the default 1.33 renders the 12 px glyph at
16 px for the 󰊗 shape.

Left click toggles manual mode when no game is active, and opens the panel when
GameMode already activated automatically. Middle click refreshes. Right click
opens the panel.

The panel shows the actual governor and EPP for the active profile. The
Advanced section offers COOL CPU (configurable max-frequency cap, default 80%)
and MAX CPU (performance governor/EPP, confirmation required). Both are
session-only. The bar stays icon-only; the active profile uses the accent/urgent
color and the tooltip/panel carries the `COOL CPU` / `MAX CPU` text.

## Optional performance experiments

These are not required, not enabled by the plugin, and easy to reverse. Measure
with MangoHud 1% lows, not only average FPS.

### PPD AMD panel power savings

PPD 0.30 on Omarchy exposes `amdgpu_panel_power`:

```sh
powerprofilesctl list-actions
powerprofilesctl configure-action amdgpu_panel_power --enable
# revert:
powerprofilesctl configure-action amdgpu_panel_power --disable
```

It reduces panel power at a small color-accuracy cost and should not change
FPS. The action is system-wide, not session-scoped; `doctor` reports whether it
is available and enabled.

### sched_ext / `scx_lavd`

Kernels with `CONFIG_SCHED_CLASS_EXT=y` can use sched_ext schedulers. Arch has
`scx-scheds` and `scx-tools` in `extra`:

```sh
sudo pacman -S --needed scx-scheds scx-tools
scxctl switch -s lavd
# back to the configured/default scheduler:
scxctl restore
# or stop the current scheduler immediately:
scxctl stop
```

`scx_lavd` targets gaming latency and 1% lows; average FPS is usually neutral
and some workloads regress. The plugin does not install or switch schedulers.
Close the game before switching, then compare with `DXVK_HUD=compiler` or
MangoHud.

### Shader caches

Keep DXVK/VKD3D and NVIDIA shader caches persistent. They prevent first-use
pipeline-compilation stutter. Do not add launch options that clear them, and do
not delete `~/.steam/steam/steamapps/shadercache`, `~/.cache/nvidia/GLCache`, or
per-game `vkd3d-proton.cache` files while tuning. `doctor` reports the cache
directories it finds.

For WoW/Battle.net, the prefix may keep `vkd3d-proton.cache` in the game
directory; that is normal. Use `DXVK_HUD=compiler` only as a diagnostic, not as
a permanent setting.

### Hyprland VRR / explicit sync

Multi-monitor NVIDIA VRR can stutter even when the game is otherwise smooth.
Test one change at a time:

- per-monitor `vrr = false` in `monitors.lua` (keep other monitors unchanged)
- global `misc:vrr = 0` versus per-monitor VRR
- fullscreen versus borderless
- single monitor (unplug HDMI) to isolate the copy/scanout path
- explicit sync only if your Hyprland build exposes it; this build does not

`doctor` warns when NVIDIA is present, multiple monitors are connected, and
per-monitor VRR is active. The structural fix on a hybrid laptop is the MUX
switching the internal panel to the dGPU; that requires `supergfxctl`, a reboot,
and a recovery plan.

## Permissions and security

- The plugin runs inside the long-lived, unsandboxed Omarchy shell with your
  user permissions. It makes no network requests and collects no telemetry.
- The widget calls the user-level `gaming-mode` CLI. The widget's actions never
  invoke `sudo`/`pkexec`; the only privileged path is the separate
  `gaming-mode install-helper` command, which runs in a terminal.
- `install-user.sh` writes only user-owned files: `~/.local/bin`,
  `~/.config/gamemode.ini` (only when missing), and
  `~/.config/systemd/user/gaming-mode-recover.service` plus
  `gaming-mode-guard.service`. It prints the keybind and bar commands rather
  than editing those configs.
- The root helper is separate and explicit. It is a set of root-owned scripts
  plus oneshot systemd units and a polkit rule; no sudoers entry, no long-running
  daemon, and no automatic installation. The GPU helper only sets a validated
  NVIDIA power limit; it never changes clock locks, BIOS, EC, or fan firmware.
  It cannot be edited by the user.
- Training mode uses a separate state file and lock. It never writes
  `config.json` or the normal Game Mode state. Game Mode and training mode
  refuse to run at the same time. Training restores the exact captured GPU
  power limit, CPU cap/governor/EPP, and PPD profile on exit. `nvidia-smi -pl`
  is volatile and also resets on reboot.
- Fan boost is independent and uses `asusctl`/`asusd`; it does not use the root
  CPU helper. ASUS stores the curves in `/etc/asusd/fan_curves.ron`, so the
  panel warns that the setting is persistent until restored. The plugin saves
  the exact previous curves and restores them on `fan boost off` or stale-boot
  recovery.
- The safe/cool profiles are session-scoped. Turning game mode off restores the
  PPD baseline and the `powersave` governor; the helper also resets any COOL CPU
  max-frequency cap. With PPD absent, helper capability v3 restores the
  governor/EPP captured at activation. `uninstall-helper` restores the governor,
  cap, and (when PPD is inactive) a balanced EPP before removing the helper
  files.
- No user configuration is overwritten silently: an existing `gamemode.ini` is
  preserved unless `install-user.sh --force` is used, and that path backs up the
  old file first. The root helper is installed only by the explicit
  `install-helper` command.
- The marketplace's automated security baseline may report the `installer`,
  `privilege`, and `service-management` capabilities because of the user setup
  script, the root helper, and the systemd units. These are documented above
  and are intentional, narrow, user-initiated pieces.
- Marketplace approval is a listing decision, not a security audit,
  certification, or endorsement. Review the source and the helper before
  enabling it.

## Marketplace metadata

- Plugin ID: `io.github.miseriae.game-mode`
- Version: `0.7.1`
- Category: `System`
- Tags: `bar`, `games`, `power-management`
- Preview: `preview.png`
- License: MIT

## Tested on

- ASUS ROG Strix G713PV: Ryzen 9 7940HX (`amd-pstate-epp`), RTX 4060 Laptop
  8 GB, Radeon 610M iGPU, 2560×1440 240 Hz internal panel + HDMI
- Arch/Omarchy Quattro, kernel 7.2.11, NVIDIA 615.78, Hyprland 0.56
- PPD 0.30, Feral GameMode 1.8, MangoHud 0.8, `asusctl` installed,
  `supergfxctl`/`scx_lavd` not installed

Capability detection and the non-NVIDIA fallbacks are designed for other
AMD/Intel/NVIDIA combinations, but those paths need wider testing. Please
include `gaming-mode doctor` output in bug reports.

## Troubleshooting

### PPD is unavailable

That is supported. Game Mode can apply the CPU profile through the helper
without PPD. The panel shows `Profile: unavailable` and `doctor` reports PPD as
optional. Activation fails only when both PPD and a usable CPU profile are
missing.

### Random frame hitches every 15 minutes on Omarchy 4.5

The Omarchy 4.5 Agents widget can start all 23 usage collectors at once on its
default 900-second refresh. `gaming-mode doctor` warns when many providers are
enabled. Disable unused providers in the Agents widget configuration, disable
the `omarchy.agents` widget while gaming, or raise `refreshIntervalSec` to 3600.
Upstream issue: `omacom/omarchy#17982`.

### `gamemodeauto: dlopen failed - libgamemode.so`

The GameMode daemon and the custom hooks still work, and the service's PPD/CPU
profile is independent of the client preload. The client-side GameMode hints
may not be applied inside the Steam runtime. To address it, add
`/run/host/usr/lib` to `LD_LIBRARY_PATH` in the game's launch options, or launch
without `gamemoderun` and use the widget/keybind instead (the automatic
GameMode hook will then not fire).

### The panel says “helper legacy” or shows an EPP warning

Re-run `gaming-mode install-helper` in a terminal. A helper from before 0.3.0
can set the governor but not EPP; one from before 0.4.0 cannot apply the COOL
CPU cap. After installing, use `gaming-mode cpu auto` or
`gaming-mode cpu cool`, or the panel's **Reapply** button.

### COOL CPU is missing or says the helper does not support it

The installed helper predates 0.4.0. Re-run `gaming-mode install-helper`, then
`gaming-mode cpu cool` or use the panel's **Enable COOL CPU** button. Custom
`cool_max_pct` values need a 0.6.0 helper; older helpers apply 80% and the CLI
reports the fallback.

### `gaming-mode cpu auto` says game mode must be active

Enable the widget first, or wait for the next GameMode start. `cpu auto` only
changes the current session; the safe profile is applied automatically on the
next game start.

### The adaptive guard stays on safe with a game running

Check `gaming-mode doctor` for the GPU topology and source. If a discrete GPU
exists but its telemetry is unavailable (runtime-suspended NVIDIA, missing
driver, or an unusual MUX state), the guard deliberately holds instead of using
the iGPU. Reboot after a MUX change, confirm the dGPU is awake, or set the
source explicitly:

```sh
gaming-mode config set gpu_source nvidia
# or amd / intel / none
```

### EPP stays on power after turning game mode off without PPD

Reinstall the helper so it has capability v3, then try again:

```sh
gaming-mode install-helper
gaming-mode on --reason manual
gaming-mode off --reason manual
```

v3 restores the governor/EPP captured at activation. Older helpers intentionally
leave EPP to PPD and cannot restore it when PPD is absent.

### Battery confirmation appears while plugged into USB-C

The CLI reads `/sys/class/power_supply`; USB-PD/type-C supplies are treated as
AC. If yours reports an unusual type, include the `doctor --json-only` output
and the contents of `/sys/class/power_supply/*/type` in a report.

### Training mode says the helper is incomplete

Training requires helper capability v3 and the GPU power-limit helper:

```sh
gaming-mode install-helper
gaming-mode train status
```

The GPU helper only accepts validated power-limit values and is removed by
`gaming-mode uninstall-helper`.

### `train off` refuses because a GPU process is running

The mode will not remove its GPU/CPU caps while a training process is still
using the GPU. Stop the training process first, then:

```sh
gaming-mode train off
```

Use `--force` only after you have stopped the process, for example if the GPU
driver is still reporting a stale process.

### Training guard went into emergency

The guard applies CPU safe + 60 W GPU caps when temperatures or AC state cross
the emergency limits. Stop the training job and run `gaming-mode train off` to
restore the pre-training baseline. Do not restart training until the laptop has
cooled and the AC adapter is recognized.

## Uninstall

```sh
PLUGIN_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/io.github.miseriae.game-mode"

gaming-mode fan boost off         # if fan boost is active
gaming-mode train off             # if training mode is active
gaming-mode off --force
gaming-mode uninstall-helper      # restores the session, governor, cap, and EPP
"$PLUGIN_DIR/uninstall-user.sh"   # keeps user config/state
# or: "$PLUGIN_DIR/uninstall-user.sh" --purge

omarchy plugin disable io.github.miseriae.game-mode
omarchy plugin remove io.github.miseriae.game-mode
```

`uninstall-user.sh` stops the user units, removes the CLI link and unit files,
and calls `gaming-mode off --force` first. It keeps `~/.config/gamemode.ini` and
the `gaming-mode` config/state directories unless `--purge` is given. The root
helper is never removed by that script.

Remove the `SUPER + SHIFT + F12` line from `~/.config/hypr/bindings.lua` and
reload Hyprland.

## License

MIT © 2026 miseriae. See `LICENSE`.

The SPDX identifier in each source file is `MIT`.
