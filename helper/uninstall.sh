#!/bin/bash
# SPDX-License-Identifier: MIT
set -euo pipefail

if [[ ${EUID:-$(id -u)} -ne 0 ]]; then
  echo "Run this with sudo: sudo bash $0" >&2
  exit 1
fi

if [[ -x /usr/local/lib/gaming-mode/set-governor ]]; then
  /usr/local/lib/gaming-mode/set-governor powersave || true
fi

systemctl stop gaming-mode-governor@performance.service 2>/dev/null || true
systemctl stop gaming-mode-governor@powersave.service 2>/dev/null || true

rm -f /etc/systemd/system/gaming-mode-governor@.service
rm -f /etc/polkit-1/rules.d/49-gaming-mode-governor.rules
rm -f /usr/local/lib/gaming-mode/set-governor
rm -f /usr/local/lib/gaming-mode/LICENSE
rmdir /usr/local/lib/gaming-mode 2>/dev/null || true

systemctl daemon-reload
systemctl reset-failed gaming-mode-governor@powersave.service gaming-mode-governor@performance.service 2>/dev/null || true

echo "Removed the gaming-mode CPU helper."
