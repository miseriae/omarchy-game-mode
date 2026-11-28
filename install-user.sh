#!/bin/bash
# SPDX-License-Identifier: MIT
# User-level setup for the Game Mode widget and service.
#
# This script never uses sudo/pkexec and never installs the root CPU helper.
# It links the CLI into ~/.local/bin, writes ~/.config/gamemode.ini (backing up
# an existing file), and installs the login recovery and adaptive-guard user
# units. The keybind and bar placement are printed for you to add explicitly.
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bin_dir="$HOME/.local/bin"
cfg="$HOME/.config/gamemode.ini"
unit_dir="$HOME/.config/systemd/user"
service="$here/systemd/gaming-mode-recover.service"
guard_service="$here/systemd/gaming-mode-guard.service"
template="$here/gamemode.ini.in"
cli="$here/bin/gaming-mode"

if [[ ! -x $cli ]]; then
  echo "Missing executable: $cli" >&2
  exit 1
fi
if [[ ! -f $template ]]; then
  echo "Missing template: $template" >&2
  exit 1
fi
if [[ ! -f $service ]]; then
  echo "Missing user unit: $service" >&2
  exit 1
fi
if [[ ! -f $guard_service ]]; then
  echo "Missing guard unit: $guard_service" >&2
  exit 1
fi

mkdir -p "$bin_dir" "$HOME/.config" "$unit_dir"

# Link the CLI where the widget and the recovery unit expect it. Preserve a
# pre-existing command at that path instead of silently replacing it.
if [[ -e $bin_dir/gaming-mode ]] && [[ $(readlink -f "$bin_dir/gaming-mode") != $(readlink -f "$cli") ]]; then
  backup_bin="$bin_dir/gaming-mode.bak.$(date +%s)"
  cp -a "$bin_dir/gaming-mode" "$backup_bin"
  echo "Backed up existing CLI: $backup_bin"
fi
chmod +x "$cli"
ln -sfn "$cli" "$bin_dir/gaming-mode"

# Generate the GameMode config with this user's absolute CLI path.
if [[ -e $cfg ]]; then
  backup="$cfg.bak.$(date +%s)"
  cp -a "$cfg" "$backup"
  echo "Backed up existing config: $backup"
fi
escaped=$(printf '%s' "$bin_dir/gaming-mode" | sed 's/[&|\\]/\\&/g')
tmp=$(mktemp "$cfg.XXXXXX")
trap 'rm -f "$tmp"' EXIT
sed "s|@GAMING_MODE_BIN@|$escaped|g" "$template" > "$tmp"
chmod 0644 "$tmp"
mv -f "$tmp" "$cfg"
trap - EXIT
echo "Wrote $cfg"

# Install the login recovery unit that clears a stale active state.
unit="$unit_dir/gaming-mode-recover.service"
if [[ -e $unit ]]; then
  backup_unit="$unit.bak.$(date +%s)"
  cp -a "$unit" "$backup_unit"
  echo "Backed up existing user unit: $backup_unit"
fi
install -Dm0644 "$service" "$unit"

guard_unit="$unit_dir/gaming-mode-guard.service"
if [[ -e $guard_unit ]]; then
  backup_guard="$guard_unit.bak.$(date +%s)"
  cp -a "$guard_unit" "$backup_guard"
  echo "Backed up existing guard unit: $backup_guard"
fi
install -Dm0644 "$guard_service" "$guard_unit"

systemctl --user daemon-reload
systemctl --user enable --now gaming-mode-recover.service
echo "Enabled gaming-mode-recover.service"
echo "Installed gaming-mode-guard.service (started only while game mode is active)"

cat <<EOF

User-level setup complete. No root changes were made.

Add this to ~/.config/hypr/bindings.lua (and reload Hyprland):
  o.bind("SUPER + SHIFT + F12", "Toggle game mode", "$bin_dir/gaming-mode toggle --reason manual")

Install/enable the bar widget if the marketplace did not:
  omarchy plugin enable io.github.miseriae.game-mode
  # optional placement:
  omarchy bar move io.github.miseriae.game-mode --section right

The safe/COOL/MAX CPU profiles require the narrow root helper. Run this once in
a terminal and enter your password:
  $bin_dir/gaming-mode install-helper

Then apply it to the current session:
  $bin_dir/gaming-mode cpu auto
EOF
