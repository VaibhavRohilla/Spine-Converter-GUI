#!/usr/bin/env bash
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
app_path="${FNX_APP_PATH:-$repo/dist/FNX Spine Forge.app}"
executable="$app_path/Contents/MacOS/FNX Spine Forge"
if [[ ! -x "$executable" ]]; then
  echo "Packaged executable not found: $executable" >&2
  exit 2
fi

run_root="$(mktemp -d /tmp/fnx-spine-forge-qa.XXXXXX)"
fixture_root="$run_root/fixtures"
output_root="$run_root/output"
mkdir -p "$fixture_root" "$output_root"
cp -R "$repo/viewer/fixtures/3.8" "$fixture_root/viewer38"
cp -R "$repo/viewer/fixtures/4.2" "$fixture_root/viewer42"
cp -R "$repo/viewer/fixtures/4.3" "$fixture_root/viewer43"
mkdir -p "$fixture_root/converters/spine38"
cp "$repo/tests/fixtures/spine38/golden_ingot.json" "$fixture_root/converters/spine38/"
cp "$repo/tests/fixtures/spine38/golden_ingot.atlas" "$fixture_root/converters/spine38/"
cp "$repo/tests/fixtures/spine38/golden_ingot.png" "$fixture_root/converters/spine38/"
mkdir -p "$fixture_root/official42"
cp "$repo/tests/fixtures/binary/official42/powerup-ess.json" "$fixture_root/official42/"

b4_report="$repo/docs/evidence/B4/browser-results.json"
b4_hash="$(shasum -a 256 "$b4_report" | awk '{print $1}')"
printf '%s\n' "$b4_hash" > "$run_root/b4-browser-results.sha256"

unset PYTHONPATH PYTHONHOME PYTHONUSERBASE PYTHONSTARTUP PYTHONEXECUTABLE
unset QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH QML2_IMPORT_PATH QT_QPA_FONTDIR
unset QTWEBENGINEPROCESS_PATH QTWEBENGINE_RESOURCES_PATH QTWEBENGINE_LOCALES_PATH
unset NODE_PATH NODE_OPTIONS npm_config_prefix npm_config_cache
unset VIRTUAL_ENV CONDA_PREFIX CONDA_DEFAULT_ENV
export HOME="$run_root/home"
export TMPDIR="$run_root/tmp"
mkdir -p "$HOME" "$TMPDIR"
export QTWEBENGINE_DISABLE_SANDBOX=1
export FNX_QA_RUN_ROOT="$run_root"

cd "$TMPDIR"
export FNX_FIXTURE_ROOT="$fixture_root"
export FNX_OUTPUT_ROOT="$output_root"
"$executable" --qa-e2e --fixtures "$fixture_root" --output "$output_root" \
  > "$run_root/stdout.log" 2> "$run_root/stderr.log" &
app_pid=$!
status=0
wait "$app_pid" || status=$?

if [[ "$status" -eq 0 ]]; then
  codesign --verify --deep --strict --verbose=4 "$app_path"
  codesign --verify --deep --strict --verbose=4 \
    "$app_path/Contents/Frameworks/PySide6/Qt/lib/QtWebEngineCore.framework"
  codesign --verify --deep --strict --verbose=4 \
    "$app_path/Contents/Frameworks/PySide6/Qt/lib/QtWebEngineCore.framework/Versions/A/Helpers/QtWebEngineProcess.app"
fi

final_b4_hash="$(shasum -a 256 "$b4_report" | awk '{print $1}')"
if [[ "$final_b4_hash" != "$b4_hash" ]]; then
  echo "Frozen B4 browser report changed during acceptance" >&2
  exit 3
fi

cat > "$run_root/launcher.json" <<EOF
{
  "schema": "fnx-spine-forge-packaged-launch/v1",
  "application": "$app_path",
  "executable": "$executable",
  "pid": $app_pid,
  "exit_status": $status,
  "working_directory": "$TMPDIR",
  "fixture_root": "$fixture_root",
  "output_root": "$output_root",
  "b4_browser_results_sha256_before": "$b4_hash",
  "b4_browser_results_sha256_after": "$final_b4_hash"
}
EOF
echo "Acceptance artifacts: $run_root"
cat "$run_root/launcher.json"
exit "$status"
