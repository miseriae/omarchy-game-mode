#!/bin/bash
# SPDX-License-Identifier: MIT
# Local and CI validation for the Game Mode plugin.
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"

fail=0
note() { printf '%s\n' "$*"; }
ok() { printf 'ok   %s\n' "$*"; }
warn() { printf 'warn %s\n' "$*"; }
bad() { printf 'FAIL %s\n' "$*" >&2; fail=1; }

# Python syntax and version consistency without writing __pycache__.
python3 - <<'PY'
import json
import pathlib
import re

root = pathlib.Path.cwd()
source = (root / "bin/gaming-mode").read_text(encoding="utf-8")
compile(source, "bin/gaming-mode", "exec")
match = re.search(r'^VERSION = "([^"]+)"$', source, re.M)
manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
if not match:
    raise SystemExit("VERSION not found in bin/gaming-mode")
if match.group(1) != manifest["version"]:
    raise SystemExit(
        "version mismatch: bin/gaming-mode=%s manifest=%s"
        % (match.group(1), manifest["version"])
    )
print("ok   python syntax and version %s" % match.group(1))
PY

python3 -m json.tool manifest.json >/dev/null
for file in i18n/*.json; do
  python3 -m json.tool "$file" >/dev/null
done
ok "manifest and i18n JSON are valid"

if [[ -x helper/set-cpu-profile ]]; then
  helper/set-cpu-profile --capabilities | python3 -m json.tool >/dev/null
  ok "helper capability JSON"
fi

python3 -m unittest discover -s tests -v
ok "unit tests"

for file in install-user.sh helper/*.sh helper/set-cpu-profile helper/set-governor scripts/*.sh; do
  if [[ ! -e $file ]]; then
    continue
  fi
  bash -n "$file"
done
ok "shell syntax"

for file in bin/gaming-mode BarWidget.qml Panel.qml install-user.sh helper/*.sh helper/set-cpu-profile helper/set-governor scripts/*.sh tests/*.py; do
  if ! grep -q "SPDX-License-Identifier: MIT" "$file"; then
    bad "missing SPDX MIT header: $file"
  fi
done
ok "SPDX headers"

if command -v qmllint >/dev/null 2>&1; then
  qmllint BarWidget.qml Panel.qml
  ok "qmllint"
else
  warn "qmllint not installed; skipped"
fi

if command -v shellcheck >/dev/null 2>&1; then
  shellcheck -x install-user.sh helper/*.sh helper/set-cpu-profile helper/set-governor scripts/*.sh
  ok "shellcheck"
else
  warn "shellcheck not installed; skipped"
fi

if command -v omarchy >/dev/null 2>&1; then
  omarchy plugin validate .
  ok "omarchy plugin validate"
else
  warn "omarchy not installed; skipped plugin validate"
fi

if (( fail != 0 )); then
  exit 1
fi
ok "checks passed"
