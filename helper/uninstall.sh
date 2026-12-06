#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail
shopt -s nullglob

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo "Run this with sudo: sudo bash $0" >&2
  exit 1
fi

reset_epp() {
  local ppd_state file dir available target candidate
  local files=()
  local reset=0

  ppd_state=$(systemctl is-active power-profiles-daemon.service 2>/dev/null || true)
  if [[ $ppd_state == active ]]; then
    echo "PPD is active; leaving EPP to PPD."
    return
  fi

  files=(/sys/devices/system/cpu/cpufreq/policy*/energy_performance_preference)
  if (( ${#files[@]} == 0 )); then
    files=(/sys/devices/system/cpu/cpu*/cpufreq/energy_performance_preference)
  fi
  if (( ${#files[@]} == 0 )); then
    return
  fi

  for file in "${files[@]}"; do
    dir=${file%/energy_performance_preference}
    available=$(cat "$dir/energy_performance_available_preferences" 2>/dev/null || true)
    target=""
    for candidate in balance_power balance_performance; do
      if [[ -z $available || " $available " == *" $candidate "* ]]; then
        if printf '%s\n' "$candidate" >"$file" 2>/dev/null; then
          target=$candidate
          break
        fi
      fi
    done
    if [[ -n $target ]]; then
      reset=1
    fi
  done
  if (( reset )); then
    echo "Reset EPP to a balanced setting (PPD is not active)."
  fi
}

# Restore the governor before removing the helper. The PPD baseline decides
# the final EPP when the service turns game mode off.
if [[ -x /usr/local/lib/gaming-mode/set-cpu-profile ]]; then
  /usr/local/lib/gaming-mode/set-cpu-profile governor-powersave || true
elif [[ -x /usr/local/lib/gaming-mode/set-governor ]]; then
  /usr/local/lib/gaming-mode/set-governor powersave || true
fi
reset_epp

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
rm -f /etc/systemd/system/gaming-mode-gpu-power@.service
rm -f /etc/polkit-1/rules.d/49-gaming-mode-governor.rules
rm -f /usr/local/lib/gaming-mode/set-governor
rm -f /usr/local/lib/gaming-mode/set-cpu-profile
rm -f /usr/local/lib/gaming-mode/set-gpu-power
rm -f /usr/local/lib/gaming-mode/LICENSE
rmdir /usr/local/lib/gaming-mode 2>/dev/null || true

systemctl daemon-reload
systemctl reset-failed \
  gaming-mode-governor@powersave.service \
  gaming-mode-governor@performance.service \
  'gaming-mode-cpu-profile@*' \
  'gaming-mode-gpu-power@*' 2>/dev/null || true

echo "Removed the gaming-mode CPU helper."
