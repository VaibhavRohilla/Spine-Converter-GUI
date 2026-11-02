#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "The verified application target is macOS arm64." >&2
  exit 2
fi

python_bin="${PYTHON:-.venv/bin/python}"
framework_versions="dist/FNX Spine Forge.app/Contents/Frameworks/PySide6/Qt/lib/QtWebEngineCore.framework/Versions"
if [[ -d "$framework_versions" ]]; then
  chmod u+w "$framework_versions"
fi
"$python_bin" -m PyInstaller --noconfirm --clean fnx_spine_forge.spec
app="dist/FNX Spine Forge.app"
test -x "$app/Contents/MacOS/FNX Spine Forge"
"$python_bin" scripts/normalize_macos_bundle.py "$app"
codesign --force --sign - "$app"
codesign --verify --deep --strict --verbose=4 "$app"
shasum -a 256 "$app/Contents/MacOS/FNX Spine Forge"
du -sh "$app"
echo "Unsigned local macOS arm64 application built at: $app"
