#!/bin/bash
# SPDX-License-Identifier: MIT
# Remove the user-level Game Mode links and systemd units.
#
# This script never uses sudo and never removes the root CPU helper. Run
# `gaming-mode uninstall-helper` separately for that. User configuration and
# state are kept unless --purge is given.
set -euo pipefail

usage() {
  cat <<EOF
Usage: uninstall-user.sh [--purge]

  --purge   Also remove ~/.config/gamemode.ini and the gaming-mode config and
            state directories. The root helper is never removed by this script.

Run "gaming-mode uninstall-helper" separately to remove the root helper.
EOF
}

purge=false
for arg in "$@"; do
  case $arg in
    --purge) purge=true ;;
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
cli="$here/bin/gaming-mode"

have_systemctl=false
if command -v systemctl >/dev/null 2>&1; then
  have_systemctl=true
fi

training_state="${XDG_STATE_HOME:-$HOME/.local/state}/gaming-mode/training.json"
if [[ -f $training_state ]] && grep -q '"active":true' "$training_state"; then
  echo "Training mode is active. Run 'gaming-mode train off' before uninstalling." >&2
  exit 1
fi
fan_state="${XDG_STATE_HOME:-$HOME/.local/state}/gaming-mode/fan.json"
if [[ -f $fan_state ]] && grep -q '"active":true' "$fan_state"; then
  if [[ -x $bin_dir/gaming-mode ]]; then
    "$bin_dir/gaming-mode" fan boost off >/dev/null || {
      echo "Fan boost could not be restored. Run 'gaming-mode fan boost off' before uninstalling." >&2
      exit 1
    }
  else
    echo "Fan boost is active but the CLI is missing; restore it before uninstalling." >&2
    exit 1
  fi
fi

# Stop game mode first so PPD/governor state is restored while the helper and
# CLI are still available. Only run the link if it resolves to this plugin.
cli_target=$(readlink -f "$cli" 2>/dev/null || true)
linked_target=$(readlink -f "$bin_dir/gaming-mode" 2>/dev/null || true)
if [[ -L $bin_dir/gaming-mode && -n $cli_target && $linked_target == "$cli_target" ]]; then
  "$bin_dir/gaming-mode" off --force || true
fi

if [[ $have_systemctl == true ]]; then
  systemctl --user stop gaming-mode-guard.service 2>/dev/null || true
  systemctl --user disable --now gaming-mode-guard.service 2>/dev/null || true
  systemctl --user stop \
    gaming-mode-autocool.timer \
    gaming-mode-autocool.service 2>/dev/null || true
  systemctl --user disable --now gaming-mode-recover.service 2>/dev/null || true
fi

rm -f "$unit_dir/gaming-mode-recover.service"
rm -f "$unit_dir/gaming-mode-guard.service"

if [[ -L $bin_dir/gaming-mode ]]; then
  link_target=$(readlink "$bin_dir/gaming-mode" 2>/dev/null || true)
  resolved=$(readlink -f "$bin_dir/gaming-mode" 2>/dev/null || true)
  expected=$(readlink -f "$cli" 2>/dev/null || true)
  if [[ $link_target == "$cli" || ( -n $expected && $resolved == "$expected" ) ]]; then
    rm -f "$bin_dir/gaming-mode"
    echo "Removed CLI link: $bin_dir/gaming-mode"
  else
    echo "Leaving CLI link that points elsewhere: $bin_dir/gaming-mode -> $link_target"
  fi
elif [[ -e $bin_dir/gaming-mode ]]; then
  echo "Leaving non-symlink CLI: $bin_dir/gaming-mode"
fi

if [[ $have_systemctl == true ]]; then
  systemctl --user daemon-reload 2>/dev/null || true
  systemctl --user reset-failed \
    gaming-mode-guard.service \
    gaming-mode-recover.service 2>/dev/null || true
fi

echo "Removed the Game Mode user units."
if [[ $purge == true ]]; then
  if [[ -f $cfg ]] && grep -q "gaming-mode" "$cfg"; then
    rm -f "$cfg"
    echo "Removed $cfg"
  elif [[ -e $cfg ]]; then
    echo "Leaving $cfg because it does not reference gaming-mode"
  fi
  rm -rf "$HOME/.config/gaming-mode" "$HOME/.local/state/gaming-mode"
  echo "Removed the gaming-mode config and state directories."
else
  echo "Kept $cfg, ~/.config/gaming-mode, and ~/.local/state/gaming-mode."
  echo "Use --purge to remove them."
fi

echo "The root CPU helper was not touched. Remove it with:"
echo "  $cli uninstall-helper"
