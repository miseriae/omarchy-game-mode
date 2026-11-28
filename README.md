# Game Mode for Omarchy

![Game Mode panel](preview.png)

On the desktop:

![Game Mode panel on the Omarchy bar](preview-screen.png)

A reversible game-mode controller and Omarchy bar widget for hybrid laptops.

The default game-mode profile is:

- PPD profile **performance** (platform profile, fans)
- CPU governor **powersave** (the load-scaling governor)
- EPP **balance_performance** from the safe CPU profile (PPD manages the baseline EPP when game mode ends)
- CPU profile **auto** (no all-core frequency pinning)

On `amd-pstate-epp`, `powersave` + EPP `balance_performance` removes the
all-core frequency pin but still lets the active threads boost. EPP remains the
dominant knob; the panel shows the actual governor and EPP, and the Advanced
override is available for CPU-bound games.

For thermally limited laptops there is also an optional **COOL CPU** profile:
governor `powersave`, EPP `power`, and an 80% cap on the hardware maximum
frequency (about 4.25 GHz on the 7940HX). It is session-only and reversible.

> **CPU helper note:** on this Omarchy/PPD setup, PPD `performance` sets the CPU
> governor to `performance`, and Feral GameMode's `cpugovctl` is not authorized
> to change it. The narrow CPU helper is therefore required for the safe and
> cool profiles, not just for the Advanced override. The widget itself never
> runs `sudo`; you install the helper explicitly in a terminal.

## Features

- Bar icon and popup panel: state, reasons, PPD profile, governor, EPP,
  GPU/CPU temperatures, SoC power/edge temperature, iGPU busy/clock,
  throttling, active fullscreen game, and fan RPM.
- Manual toggle plus automatic enter/exit through Feral GameMode's custom
  hooks. Keybind for games launched without `gamemoderun`.
- Battery confirmation: enabling game mode manually on battery requires
  confirmation.
- Collapsed Advanced section with a session-only COOL CPU profile (EPP
  `power` + 80% max frequency) and a performance-governor MAX CPU override.
  Both are off by default and restored on exit; MAX CPU requires confirmation.
- Persistent defaults: choose safe/cool for new GameMode sessions and optionally
  apply COOL automatically after a shader-compilation delay. `gaming-mode
  doctor` checks helper, PPD, profiles, GameMode, auto-COOL, and telemetry.
- Event-driven updates: the service writes state and pushes an Omarchy shell
  IPC refresh. The bar does not poll `nvidia-smi`; thermal data is read only
  when the panel opens.
- No MUX, GPU power-limit, PPT, fan-curve, or background-service changes.
- No network access, telemetry, accounts, or remote code execution.

## Telemetry

The panel reads the amdgpu `PPT` hwmon sensor and labels it **SoC PPT**. On an
APU the kernel documents that value as SoC power **including the CPU**, not
iGPU-only power. The iGPU row therefore shows only busy percentage and sclk;
the SoC row shows the package power and the amdgpu edge temperature. The
instantaneous value can occasionally glitch low, so the service takes a short
median. Treat it as a trend rather than a precise power measurement.

## Requirements

- Omarchy Quattro (Hyprland + Omarchy shell)
- Python 3 (the user-level service)
- `power-profiles-daemon` (PPD)
- A systemd user session and `polkit`
- An `amd-pstate-epp` CPU for the safe/cool EPP profiles; on a CPU without EPP
  the helper sets the governor and max-frequency cap, and the panel reports an
  EPP warning
- Feral GameMode (`gamemode`) — optional, for automatic enter/exit; the widget
  and keybind work without it
- `nvidia-smi` — optional, for NVIDIA GPU telemetry
- `lm_sensors` — optional, for CPU/fan telemetry
- The narrow root CPU helper — required for the safe/cool profiles and the
  Advanced override; installed explicitly by the user

The service uses `busctl`/`powerprofilesctl`, `hyprctl`, `systemctl`, and
`notify-send`, all standard on Omarchy.

## Layout

```text
manifest.json                     Omarchy plugin manifest
BarWidget.qml                     bar icon + panel host
Panel.qml                         status panel
bin/gaming-mode                   user-level CLI/service
install-user.sh                   links the CLI, writes config, installs the
                                  login recovery user unit (no root)
gamemode.ini.in                   portable GameMode config template
systemd/gaming-mode-recover.service
helper/
  set-governor                    root-owned governor helper (legacy)
  set-cpu-profile                 root-owned governor/EPP/max-frequency helper
  gaming-mode-governor@.service
  gaming-mode-cpu-profile@.service
  49-gaming-mode-governor.rules
  install.sh
  uninstall.sh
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
- writes `~/.config/gamemode.ini` with your absolute CLI path, backing up an
  existing file first
- installs and enables the `gaming-mode-recover` user unit
- prints the keybind, bar, helper, and `cpu auto` commands

It does not use `sudo`/`pkexec` and does not edit `bindings.lua` or
`shell.json`. It backs up an existing CLI link, `gamemode.ini`, and recovery
unit instead of replacing them silently.

The setup script prints the absolute CLI path. The examples below use
`gaming-mode`; Omarchy normally has `~/.local/bin` on `PATH`. If yours does not,
use the absolute path printed by the script.

### 3. Add the keybind

Add this to `~/.config/hypr/bindings.lua`, then reload Hyprland:

```lua
o.bind("SUPER + SHIFT + F12", "Toggle game mode", os.getenv("HOME") .. "/.local/bin/gaming-mode toggle --reason manual")
```

### 4. Install the CPU helper

The safe and cool profiles require the narrow root helper. Run this in a
terminal and enter your password once:

```sh
gaming-mode install-helper
```

It installs:

```text
/usr/local/lib/gaming-mode/set-governor
/usr/local/lib/gaming-mode/set-cpu-profile
/usr/local/lib/gaming-mode/LICENSE
/etc/systemd/system/gaming-mode-governor@.service
/etc/systemd/system/gaming-mode-cpu-profile@.service
/etc/polkit-1/rules.d/49-gaming-mode-governor.rules
```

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

- **safe:** governor `powersave`, EPP `balance_performance`
- **cool:** governor `powersave`, EPP `power`, max frequency 80% of the
  hardware maximum
- **max:** governor `performance`, EPP `performance` (Advanced override)
- **governor-powersave:** governor only; the PPD baseline decides EPP on exit;
  resets the max-frequency cap

`cpu auto` applies **safe**; `cpu cool` applies **cool**; `cpu max` applies
**max**. A helper installed before 0.3.0 cannot set EPP; one installed before
0.4.0 cannot apply the COOL CPU cap. Re-run `gaming-mode install-helper` in
either case.

The panel shows the actual governor and EPP and warns if either is not the
expected value for the active profile. It shows `COOL CPU` for the 80% cap and
`MAX CPU` for the performance override. MAX CPU requires a second confirmation;
on battery it also requires confirmation.

#### COOL CPU profile

The cool profile targets thermally limited hybrid laptops where the CPU and GPU
share a heatsink. It trades some CPU boost for cooling headroom:

```sh
gaming-mode cpu cool
```

It is session-only. `gaming-mode cpu auto` restores the safe profile and the
hardware maximum frequency; turning game mode off or uninstalling the helper
also resets the cap.

On a G713PV (Ryzen 9 7940HX + RTX 4060), a 4.2 GHz test cap (the profile uses
80%, about 4.25 GHz) dropped CPU Tctl from ~96 °C to ~82 °C and let the GPU hold
2460 MHz / 89–98 W without `SW thermal` throttling. The game was GPU-bound, so
the cap did not reduce FPS. Results will vary with the game and chassis.

#### Persistent defaults and automatic COOL

The default profile and an optional delayed COOL are stored in
`~/.config/gaming-mode/config.json`:

```sh
gaming-mode config show
gaming-mode config set default_cpu_profile safe   # or cool
gaming-mode config set auto_cool_delay_s 45       # 0 disables
```

`auto_cool_delay_s` starts the session on the safe profile and applies COOL after
the delay, provided the user has not selected `max`, `cool`, or `auto` in the
meantime. It is intended to let shader compilation/loading use full CPU boost and
then move to the cooler profile for gameplay. Turning game mode off, or running
`gaming-mode cpu auto`, cancels a pending timer.

The plugin default is `safe` with auto-COOL disabled. A helper from before 0.4.0
cannot apply COOL; the timer is not scheduled in that case.

#### Doctor

```sh
gaming-mode doctor
```

Checks the helper and its COOL capability, PPD, governor/EPP/max-frequency,
GameMode daemon, stale state, auto-COOL timer, `gamemode.ini` hooks, the
`gamemodeauto` preload, and GPU/CPU telemetry. Warnings do not block the exit;
missing/broken helper pieces return exit status 1.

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
gaming-mode cpu cool                  # EPP power + 80% max frequency
gaming-mode cpu max --allow-battery   # Advanced helper required
gaming-mode cpu auto
gaming-mode config show
gaming-mode config set auto_cool_delay_s 45
gaming-mode doctor
gaming-mode recover
```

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
Advanced section offers COOL CPU (EPP `power` + 80% max frequency) and MAX CPU
(performance governor/EPP, confirmation required). Both are session-only. The
bar stays icon-only; the active profile uses the accent/urgent color and the
tooltip/panel carries the `COOL CPU` / `MAX CPU` text.

## Permissions and security

- The plugin runs inside the long-lived, unsandboxed Omarchy shell with your
  user permissions. It makes no network requests and collects no telemetry.
- The widget calls the user-level `gaming-mode` CLI. The widget's actions never
  invoke `sudo`/`pkexec`; the only privileged path is the separate
  `gaming-mode install-helper` command, which runs in a terminal.
- `install-user.sh` writes only user-owned files: `~/.local/bin`,
  `~/.config/gamemode.ini` (with a backup), and
  `~/.config/systemd/user/gaming-mode-recover.service`. It prints the keybind
  and bar commands rather than editing those configs.
- The root helper is separate and explicit. It is a root-owned script plus
  oneshot systemd units and a polkit rule; no sudoers entry, no long-running
  daemon, and no automatic installation. It cannot be edited by the user.
- The safe/cool profiles are session-scoped. Turning game mode off restores the
  PPD baseline and the `powersave` governor; the helper also resets any COOL CPU
  max-frequency cap. `uninstall-helper` restores the governor and cap before
  removing the helper files.
- No user configuration is overwritten without an explicit command: the helper
  install and the `install-user.sh` config write are both user-initiated, and
  an existing `gamemode.ini` is backed up.
- The marketplace's automated security baseline may report the `installer`,
  `privilege`, and `service-management` capabilities because of the user setup
  script, the root helper, and the systemd units. These are documented above
  and are intentional, narrow, user-initiated pieces.
- Marketplace approval is a listing decision, not a security audit,
  certification, or endorsement. Review the source and the helper before
  enabling it.

## Marketplace metadata

- Plugin ID: `io.github.miseriae.game-mode`
- Version: `0.5.1`
- Category: `System`
- Tags: `bar`, `games`, `power-management`
- Preview: `preview.png`
- License: MIT

## Troubleshooting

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
`gaming-mode cpu cool` or use the panel's **Enable COOL CPU** button.

### `gaming-mode cpu auto` says game mode must be active

Enable the widget first, or wait for the next GameMode start. `cpu auto` only
changes the current session; the safe profile is applied automatically on the
next game start.

## Uninstall

```sh
gaming-mode off --force
gaming-mode uninstall-helper      # if installed; restores powersave and the COOL cap

omarchy plugin disable io.github.miseriae.game-mode
omarchy plugin remove io.github.miseriae.game-mode

rm -f ~/.local/bin/gaming-mode
rm -f ~/.config/gamemode.ini

systemctl --user disable --now gaming-mode-recover.service
rm -f ~/.config/systemd/user/gaming-mode-recover.service
systemctl --user daemon-reload
```

Remove the `SUPER + SHIFT + F12` line from `~/.config/hypr/bindings.lua` and
reload Hyprland.

## License

MIT © 2026 miseriae. See `LICENSE`.

The SPDX identifier in each source file is `MIT`.
