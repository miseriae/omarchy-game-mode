#!/bin/bash
# SPDX-License-Identifier: MIT
# User-level setup for the Game Mode widget and service.
#
# This script never uses sudo/pkexec and never installs the root CPU helper.
# It links the CLI into ~/.local/bin, installs the login recovery and
# adaptive-guard user units, and creates ~/.config/gamemode.ini only when it
# does not exist. The keybind and bar placement are printed for you to add
# explicitly.
set -euo pipefail

usage() {
  cat <<EOF
Usage: install-user.sh [--force]

  --force   Regenerate ~/.config/gamemode.ini even if it already exists.
            The existing file is backed up first.

The script never uses sudo and never edits Hyprland or shell configuration.
EOF
}

force_config=false
for arg in "$@"; do
  case $arg in
    --force) force_config=true ;;
    -h|--help) usage; exit 0 ;;
    *)
      echo "Unknown option: $arg" >&2
      usage >&2
      exit 2
      ;;
  esac
done

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ -z ${HOME:-} ]]; then
  echo "HOME is not set." >&2
  exit 1
fi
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
  echo "Missing user unit: $guard_service" >&2
  exit 1
fi
for cmd in python3 systemctl install cmp readlink sed mktemp; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Missing required command: $cmd" >&2
    exit 1
  fi
done
if ! systemctl --user show-environment >/dev/null 2>&1; then
  echo "No systemd user session. Log in to the desktop and retry." >&2
  exit 1
fi

backup_path() {
  local target=$1 stamp candidate n
  stamp=$(date +%s)
  candidate="${target}.bak.${stamp}"
  n=1
  while [[ -e $candidate || -L $candidate ]]; do
    candidate="${target}.bak.${stamp}.${n}"
    n=$((n + 1))
  done
  printf '%s\n' "$candidate"
}

backup_file() {
  local target=$1 label=$2 backup
  backup=$(backup_path "$target")
  cp -a "$target" "$backup"
  echo "Backed up existing $label: $backup"
}

install_unit() {
  local src=$1 dst=$2 label=$3
  if [[ -f $dst ]] && cmp -s "$src" "$dst"; then
    echo "$label is up to date: $dst"
    return
  fi
  if [[ -e $dst || -L $dst ]]; then
    backup_file "$dst" "$label"
  fi
  install -Dm0644 "$src" "$dst"
  echo "Installed $label: $dst"
}

write_config() {
  local escaped tmp
  escaped=$(printf '%s' "$bin_dir/gaming-mode" | sed 's/[&|\\]/\\&/g')
  tmp=$(mktemp "$cfg.XXXXXX")
  trap 'rm -f "$tmp"' EXIT
  sed "s|@GAMING_MODE_BIN@|$escaped|g" "$template" >"$tmp"
  chmod 0644 "$tmp"
  mv -f "$tmp" "$cfg"
  trap - EXIT
  echo "Wrote $cfg"
}

mkdir -p "$bin_dir" "$HOME/.config" "$unit_dir"

# Link the CLI where the widget and the recovery unit expect it. Preserve a
# pre-existing command at that path instead of silently replacing it.
cli_target=$(readlink -f "$cli" 2>/dev/null || true)
linked_target=$(readlink -f "$bin_dir/gaming-mode" 2>/dev/null || true)
if [[ -e $bin_dir/gaming-mode || -L $bin_dir/gaming-mode ]]; then
  if [[ -n $cli_target && $linked_target == "$cli_target" ]]; then
    echo "CLI is already linked: $bin_dir/gaming-mode"
  else
    backup_file "$bin_dir/gaming-mode" "CLI"
    ln -sfn "$cli" "$bin_dir/gaming-mode"
    echo "Linked CLI: $bin_dir/gaming-mode -> $cli"
  fi
else
  ln -sfn "$cli" "$bin_dir/gaming-mode"
  echo "Linked CLI: $bin_dir/gaming-mode -> $cli"
fi

# Generate the GameMode config with this user's absolute CLI path. Do not
# rewrite an existing file unless explicitly asked, so manual edits survive
# plugin updates.
if [[ -e $cfg ]]; then
  if [[ $force_config == true ]]; then
    backup_file "$cfg" "config"
    write_config
  else
    echo "Preserving existing $cfg (use --force to regenerate it with a backup)."
    if ! grep -Fq "$bin_dir/gaming-mode" "$cfg"; then
      echo "Warning: $cfg does not reference $bin_dir/gaming-mode; use --force to update the hooks." >&2
    fi
  fi
else
  write_config
fi

# Install the login recovery unit that clears a stale active state. The
# command is boot-aware, so running it now cannot end a current session.
install_unit "$service" "$unit_dir/gaming-mode-recover.service" "recovery unit"
install_unit "$guard_service" "$unit_dir/gaming-mode-guard.service" "guard unit"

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
