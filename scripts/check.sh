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
compile((root / "bin/gaming-mode").read_text(encoding="utf-8"), "bin/gaming-mode", "exec")
for source in sorted((root / "gaming_mode").glob("*.py")):
    compile(source.read_text(encoding="utf-8"), str(source), "exec")
init = (root / "gaming_mode/__init__.py").read_text(encoding="utf-8")
match = re.search(r'^VERSION = "([^"]+)"$', init, re.M)
manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
if not match:
    raise SystemExit("VERSION not found in gaming_mode/__init__.py")
if match.group(1) != manifest["version"]:
    raise SystemExit(
        "version mismatch: gaming_mode=%s manifest=%s"
        % (match.group(1), manifest["version"])
    )
print("ok   python syntax and version %s" % match.group(1))
PY

python3 -m json.tool manifest.json >/dev/null
for file in i18n/*.json; do
  python3 -m json.tool "$file" >/dev/null
done
ok "manifest and i18n JSON are valid"

python3 - <<'PY'
import json
import pathlib
import re

root = pathlib.Path.cwd()
keys = set(json.loads((root / "i18n/en.json").read_text(encoding="utf-8")))
used = set()
for name in ("BarWidget.qml", "Panel.qml"):
    text = (root / name).read_text(encoding="utf-8")
    used.update(re.findall(r'strings\.t\("([^"]+)"\)', text))
missing = sorted(used - keys)
if missing:
    raise SystemExit("i18n keys missing from i18n/en.json: " + ", ".join(missing))
print("ok   i18n keys cover QML strings")
PY

if [[ -x helper/set-cpu-profile ]]; then
  python3 - <<'PY'
import json
import subprocess

caps = json.loads(
    subprocess.check_output(["helper/set-cpu-profile", "--capabilities"], text=True)
)
if int(caps.get("version", 0)) < 3:
    raise SystemExit("helper capability version is older than 3")
for name in ("restore_governors", "restore_epp", "cool", "cool_pct"):
    if not caps.get(name):
        raise SystemExit("helper capability missing: " + name)
print("ok   helper capability JSON")
PY
fi

./bin/gaming-mode --version >/dev/null
./bin/gaming-mode --help >/dev/null
ok "launcher smoke test"

python3 -m unittest discover -s tests -v
ok "unit tests"

for file in install-user.sh uninstall-user.sh helper/*.sh helper/set-cpu-profile helper/set-governor helper/set-gpu-power scripts/*.sh; do
  if [[ ! -e $file ]]; then
    continue
  fi
  bash -n "$file"
done
ok "shell syntax"

for file in bin/gaming-mode gaming_mode/*.py BarWidget.qml Panel.qml install-user.sh uninstall-user.sh helper/*.sh helper/set-cpu-profile helper/set-governor helper/set-gpu-power scripts/*.sh tests/*.py; do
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
  shellcheck -x install-user.sh uninstall-user.sh helper/*.sh helper/set-cpu-profile helper/set-governor helper/set-gpu-power scripts/*.sh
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
