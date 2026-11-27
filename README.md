# Game Mode for Omarchy

![Game Mode panel](preview.png)

A reversible game-mode controller and Omarchy bar widget for hybrid laptops.

The default game-mode profile is:

- PPD profile **performance** (platform profile, fans, EPP)
- CPU governor **powersave** (the load-scaling governor)
- EPP **performance** (PPD keeps the boost bias)
- CPU profile **auto** (no all-core frequency pinning)

On `amd-pstate-epp`, `powersave` + EPP `performance` removes the all-core
frequency pin and lets PPD keep the boost bias for active threads. EPP remains
the dominant knob; the panel shows the actual governor and EPP, and the
Advanced override is available for CPU-bound games.

> **CPU helper note:** on this Omarchy/PPD setup, PPD `performance` sets the CPU
> governor to `performance`, and Feral GameMode's `cpugovctl` is not authorized
> to change it. The narrow CPU helper is therefore required for the advertised
> `powersave` governor, not just for the Advanced override. The widget itself
> never runs `sudo`; you install the helper explicitly in a terminal.

## Features

- Bar icon and popup panel: state, reasons, PPD profile, governor, EPP,
  GPU/CPU temperatures, throttling, active fullscreen game, and fan RPM.
- Manual toggle plus automatic enter/exit through Feral GameMode's custom
  hooks. Keybind for games launched without `gamemoderun`.
- Battery confirmation: enabling game mode manually on battery requires
  confirmation.
- Collapsed Advanced section with an explicit, session-only performance
  governor override. Off by default, requires confirmation, and is restored on
  exit.
- Event-driven updates: the service writes state and pushes an Omarchy shell
  IPC refresh. The bar does not poll `nvidia-smi`; thermal data is read only
  when the panel opens.
- No MUX, GPU power-limit, PPT, fan-curve, or background-service changes.
- No network access, telemetry, accounts, or remote code execution.

## Requirements

- Omarchy Quattro (Hyprland + Omarchy shell)
- Python 3 (the user-level service)
- `power-profiles-daemon` (PPD)
- A systemd user session and `polkit`
- Feral GameMode (`gamemode`) — optional, for automatic enter/exit; the widget
  and keybind work without it
- `nvidia-smi` — optional, for NVIDIA GPU telemetry
- `lm_sensors` — optional, for CPU/fan telemetry
- The narrow root CPU helper — required for the safe `powersave` governor and
  the Advanced override; installed explicitly by the user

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
  set-governor                    root-owned governor helper
  gaming-mode-governor@.service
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

The safe `powersave` governor requires the narrow root helper. Run this in a
terminal and enter your password once:

```sh
gaming-mode install-helper
```

It installs:

```text
/usr/local/lib/gaming-mode/set-governor
/usr/local/lib/gaming-mode/LICENSE
/etc/systemd/system/gaming-mode-governor@.service
/etc/polkit-1/rules.d/49-gaming-mode-governor.rules
```

The polkit rule allows only the local desktop user to start only the
`powersave` and `performance` governor instances. There is no sudoers grant,
no daemon, and no password prompt from the widget.

Then apply it to the current session:

```sh
gaming-mode cpu auto
```

`cpu auto` requires an active game-mode session. If game mode is off, enable the
widget first; otherwise the helper is used on the next game start. You can also
open the Game Mode panel and click **Reapply powersave governor**.

The helper currently sets the CPU scaling governor only. PPD continues to
manage EPP: the `performance` profile sets EPP `performance`, and the baseline
profile sets its own EPP when game mode ends. The Advanced override changes the
governor to `performance` for the session.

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
gaming-mode cpu max --allow-battery   # Advanced helper required
gaming-mode cpu auto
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
omarchy bar set io.github.miseriae.game-mode pollInterval 60
omarchy bar set io.github.miseriae.game-mode confirmBattery true
omarchy bar set io.github.miseriae.game-mode showAdvanced true
```

Left click toggles manual mode when no game is active, and opens the panel when
GameMode already activated automatically. Middle click refreshes. Right click
opens the panel.

The panel shows the actual governor and warns if it is not `powersave`. The
Advanced section shows `MAX CPU` while the performance governor is active and
requires a second confirmation. On battery it also requires confirmation.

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
- The root helper is separate and explicit. It is a root-owned script plus a
  oneshot systemd unit and a polkit rule; no sudoers entry, no long-running
  daemon, and no automatic installation. It cannot be edited by the user.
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
- Category: `System`
- Tags: `bar`, `games`, `power-management`
- Preview: `preview.png`
- License: MIT

## Uninstall

```sh
gaming-mode off --force
gaming-mode uninstall-helper      # if installed; restores powersave first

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
