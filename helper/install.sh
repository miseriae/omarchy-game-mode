#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo "Run this with sudo: sudo bash $0" >&2
  exit 1
fi

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
user=${SUDO_USER:-}
if [[ -z $user || $user == root ]]; then
  user=${GAMING_MODE_USER:-}
fi
if [[ -z $user ]]; then
  echo "Could not determine the desktop user." >&2
  echo "Run: sudo GAMING_MODE_USER=$USER bash $0" >&2
  exit 1
fi
if [[ ! $user =~ ^[A-Za-z_][A-Za-z0-9_.-]{0,63}$ ]]; then
  echo "Invalid desktop user name: $user" >&2
  exit 1
fi
if ! id -u "$user" >/dev/null 2>&1; then
  echo "Desktop user does not exist: $user" >&2
  exit 1
fi

install -d -m 0755 -o root -g root /usr/local/lib/gaming-mode
install -m 0755 -o root -g root "$here/set-governor" /usr/local/lib/gaming-mode/set-governor
install -m 0755 -o root -g root "$here/set-cpu-profile" /usr/local/lib/gaming-mode/set-cpu-profile
install -m 0755 -o root -g root "$here/set-gpu-power" /usr/local/lib/gaming-mode/set-gpu-power
install -m 0644 -o root -g root "$here/../LICENSE" /usr/local/lib/gaming-mode/LICENSE

install -m 0644 -o root -g root "$here/gaming-mode-governor@.service" /etc/systemd/system/gaming-mode-governor@.service
install -m 0644 -o root -g root "$here/gaming-mode-cpu-profile@.service" /etc/systemd/system/gaming-mode-cpu-profile@.service
install -m 0644 -o root -g root "$here/gaming-mode-gpu-power@.service" /etc/systemd/system/gaming-mode-gpu-power@.service

install -d -m 0755 /etc/polkit-1/rules.d
tmp=$(mktemp /etc/polkit-1/rules.d/.49-gaming-mode-governor.XXXXXX)
trap 'rm -f "$tmp"' EXIT
sed "s|@USER@|$user|g" "$here/49-gaming-mode-governor.rules" > "$tmp"
chmod 0644 "$tmp"
chown root:root "$tmp"
mv -f "$tmp" /etc/polkit-1/rules.d/49-gaming-mode-governor.rules
trap - EXIT

systemctl daemon-reload
systemctl reset-failed \
  gaming-mode-governor@powersave.service \
  gaming-mode-governor@performance.service \
  'gaming-mode-cpu-profile@*' \
  'gaming-mode-gpu-power@*' 2>/dev/null || true

echo "Installed the narrow gaming-mode CPU helper for user: $user"
echo "Safe profile: governor powersave + EPP balance_performance"
echo "Cool profile: governor powersave + EPP power + 80% max frequency"
echo "Cool percentage profiles: cool50..cool95 (e.g. cool85)"
echo "Max profile:  governor performance + EPP performance"
echo "Restore profiles: governor-schedutil/ondemand/conservative/performance"
echo "                 and epp-default/balance-power/balance-performance/power/performance"
echo "GPU helper:   fixed power-limit values 5..250 W (training mode)"
echo "Apply to the current game-mode session with:"
echo "  gaming-mode cpu auto"
