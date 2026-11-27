# Game Mode for Omarchy

A small, reversible game-mode controller and Omarchy bar widget for hybrid
NVIDIA laptops. Built for a ROG Strix G713PV (Ryzen 9 7940HX + RTX 4060
Laptop), but the CPU/power logic is generic.

The default mode is deliberately conservative:

- PPD profile **performance** (platform profile, fans, EPP)
- CPU governor **powersave** (the load-scaling governor)
- EPP **performance** (PPD keeps the boost bias)
- CPU profile **auto** (no all-core frequency pinning)

On `amd-pstate-epp`, `powersave` + `EPP=performance` is the correct pairing:
the active game threads still boost, while idle cores stop burning the shared
CPU/GPU thermal budget. The GPU is usually the thermally limited part, so
lowering idle CPU heat can give it more headroom.

## Features

- Bar icon + popup panel: state, reasons, PPD, governor, EPP, GPU/CPU temps,
  thermal-throttle state, active game, and fan RPM.
- Manual toggle, plus automatic enter/exit through Feral GameMode's custom
  hooks. Keybind for games launched without `gamemoderun`.
- Battery confirmation: manual game mode on battery opens the panel warning.
- Optional Advanced CPU override (performance governor) for CPU-bound games.
  Off by default, requires an explicit confirmation, and uses a narrow
  systemd/polkit helper instead of sudoers.
- Event-driven updates: the service writes state and pushes a shell IPC
  refresh. The bar does not poll `nvidia-smi`; thermal data is read only when
  the panel opens.
- No MUX, GPU power-limit, PPT, fan-curve, or background-service changes.

> **Helper note:** on this Omarchy setup PPD `performance` also sets the CPU
> governor to `performance`, and Feral GameMode's `desiredgov` cannot change it
> without authorization (`cpugovctl ... Not authorized`). The narrow CPU helper
> is therefore required for the safe `powersave` governor, not just for the
> Advanced override. Install it once with `gaming-mode install-helper` in a
> terminal. After that, the widget/service applies it without prompts.

## Layout

```text
manifest.json                     Omarchy plugin manifest
BarWidget.qml                     bar icon + panel host
Panel.qml                         status panel
bin/gaming-mode                   CLI/service logic
gamemode.ini                      Feral GameMode config template
systemd/gaming-mode-recover.service
helper/
  set-governor                    root-owned governor helper
  gaming-mode-governor@.service
  49-gaming-mode-governor.rules
  install.sh
  uninstall.sh
```

## Install

### 1. Widget

For local development, symlink the checkout into the user plugin directory:

```sh
ln -s ~/Work/omarchy-game-mode ~/.config/omarchy/plugins/miseriae.game-mode
omarchy plugin validate ~/Work/omarchy-game-mode
omarchy plugin enable miseriae.game-mode
omarchy bar put miseriae.game-mode --after miseriae.display-refresh
```

If the widget does not appear:

```sh
omarchy-shell shell rescanPlugins
```

### 2. Service

```sh
ln -s ~/Work/omarchy-game-mode/bin/gaming-mode ~/.local/bin/gaming-mode
chmod +x ~/Work/omarchy-game-mode/bin/gaming-mode
install -m 0644 ~/Work/omarchy-game-mode/gamemode.ini ~/.config/gamemode.ini
```

Add the keybind to `~/.config/hypr/bindings.lua`:

```lua
o.bind("SUPER + SHIFT + F12", "Toggle game mode", "/home/miseriae/.local/bin/gaming-mode toggle --reason manual")
```

Install the login recovery unit:

```sh
install -Dm0644 ~/Work/omarchy-game-mode/systemd/gaming-mode-recover.service \
  ~/.config/systemd/user/gaming-mode-recover.service
systemctl --user daemon-reload
systemctl --user enable --now gaming-mode-recover.service
```

`gamemoded` reads `~/.config/gamemode.ini` at daemon start. After installing,
restart it when no game is running:

```sh
systemctl --user restart gamemoded
```

### 3. CPU helper (required for the safe governor)

PPD `performance` sets the governor to `performance`; GameMode cannot change it
without authorization. The safe `powersave` governor and the Advanced override
both use the narrow systemd/polkit helper. Run this in a terminal, not from the
bar:

```sh
gaming-mode install-helper
```

It installs a root-owned `set-governor` script, a `gaming-mode-governor@.service`
oneshot unit, and a polkit rule limited to the local desktop user starting the
`powersave`/`performance` instances. No sudoers grant, no password prompt from
the widget.

After installing it, reapply the safe governor for the current session:

```sh
gaming-mode cpu auto
```

Or open the Game Mode panel and click **Reapply powersave governor**.

Remove the helper with:

```sh
gaming-mode uninstall-helper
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

Feral GameMode hooks call:

```ini
[custom]
start=/home/miseriae/.local/bin/gaming-mode on --reason gamemode
end=/home/miseriae/.local/bin/gaming-mode off --reason gamemode
```

The service keeps a reason set, so a manual toggle, a keybind, and the
automatic GameMode hook can coexist. The last reason restores the baseline.

## Widget settings

```sh
omarchy bar set miseriae.game-mode icon 󰊗
omarchy bar set miseriae.game-mode label GAME
omarchy bar set miseriae.game-mode showLabel true
omarchy bar set miseriae.game-mode pollInterval 60
omarchy bar set miseriae.game-mode confirmBattery true
omarchy bar set miseriae.game-mode showAdvanced true
```

Left click toggles manual mode when no game is active, and opens the panel when
GameMode has already activated automatically. Middle click refreshes. Right
click opens the panel.

The panel shows the actual governor and warns if it is not `powersave`. The
Advanced section shows `MAX CPU` while the performance governor is active and
requires a second confirmation. On battery it also requires confirmation.

## Safety notes

- With the CPU helper installed, the default profile is strictly less
  aggressive than the previous `performance` governor: same PPD
  performance/fans/EPP, but idle cores downclock. Only the Advanced override
  can add heat; it is opt-in, visible, and restored on exit. Until the helper
  is installed, the governor stays at `performance` and the panel warns.
- The service restores the PPD baseline only if the active profile is still the
  one it set. A manual PPD change is left alone and shown in the panel.
- `gaming-mode recover` runs at login to clear a stale active state after a
  crash or logout.
- The helper cannot be edited by the user; the polkit rule allows only the two
  governor instances and only the `start` verb, for the local desktop user.
- The widget uses `Text.PlainText` for game titles and command output, makes no
  network requests, and never runs `sudo`/`pkexec`.

## Uninstall

```sh
gaming-mode off --force
gaming-mode uninstall-helper   # if installed; restores powersave first
omarchy plugin disable miseriae.game-mode
rm ~/.config/omarchy/plugins/miseriae.game-mode
rm ~/.local/bin/gaming-mode
rm ~/.config/gamemode.ini
systemctl --user disable --now gaming-mode-recover.service
rm ~/.config/systemd/user/gaming-mode-recover.service
```

Also remove the `SUPER + SHIFT + F12` line from `~/.config/hypr/bindings.lua`
and reload Hyprland.

The PPD baseline is restored by `gaming-mode off --force` before removing the
files.

## License

MIT © 2026 miseriae. See `LICENSE`.

The SPDX identifier in each source file is `MIT`.
