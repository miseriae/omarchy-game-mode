#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo "Run this with sudo: sudo bash $0" >&2
  exit 1
fi

# Restore the governor before removing the helper. The PPD baseline decides
# the final EPP when the service turns game mode off.
if [[ -x /usr/local/lib/gaming-mode/set-cpu-profile ]]; then
  /usr/local/lib/gaming-mode/set-cpu-profile governor-powersave || true
elif [[ -x /usr/local/lib/gaming-mode/set-governor ]]; then
  /usr/local/lib/gaming-mode/set-governor powersave || true
fi

# Reset any COOL CPU frequency cap even if an older helper is installed.
for file in /sys/devices/system/cpu/cpufreq/policy*/scaling_max_freq; do
  [[ -e $file ]] || continue
  hw=$(cat "${file%/scaling_max_freq}/cpuinfo_max_freq" 2>/dev/null || true)
  if [[ -n $hw ]]; then
    printf '%s\n' "$hw" > "$file"
  fi
done

systemctl stop gaming-mode-cpu-profile@safe.service 2>/dev/null || true
systemctl stop gaming-mode-cpu-profile@cool.service 2>/dev/null || true
systemctl stop gaming-mode-cpu-profile@max.service 2>/dev/null || true
systemctl stop gaming-mode-cpu-profile@governor-powersave.service 2>/dev/null || true
systemctl stop gaming-mode-governor@performance.service 2>/dev/null || true
systemctl stop gaming-mode-governor@powersave.service 2>/dev/null || true

rm -f /etc/systemd/system/gaming-mode-governor@.service
rm -f /etc/systemd/system/gaming-mode-cpu-profile@.service
rm -f /etc/polkit-1/rules.d/49-gaming-mode-governor.rules
rm -f /usr/local/lib/gaming-mode/set-governor
rm -f /usr/local/lib/gaming-mode/set-cpu-profile
rm -f /usr/local/lib/gaming-mode/LICENSE
rmdir /usr/local/lib/gaming-mode 2>/dev/null || true

systemctl daemon-reload
systemctl reset-failed \
  gaming-mode-governor@powersave.service \
  gaming-mode-governor@performance.service \
  gaming-mode-cpu-profile@safe.service \
  gaming-mode-cpu-profile@cool.service \
  gaming-mode-cpu-profile@max.service \
  gaming-mode-cpu-profile@governor-powersave.service 2>/dev/null || true

echo "Removed the gaming-mode CPU helper."
