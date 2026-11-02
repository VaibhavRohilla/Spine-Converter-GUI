#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "The verified application target is macOS arm64." >&2
  exit 2
fi

python_bin="${PYTHON:-.venv/bin/python}"
"$python_bin" -m PyInstaller --noconfirm --clean fnx_spine_forge.spec
app="dist/FNX Spine Forge.app"
test -x "$app/Contents/MacOS/FNX Spine Forge"
codesign --verify --deep --strict "$app"
shasum -a 256 "$app/Contents/MacOS/FNX Spine Forge"
echo "Unsigned local macOS arm64 application built at: $app"
