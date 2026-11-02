# FNX Spine Forge B5-C release record

## Decision

**B5 PARTIAL — PACKAGED WORKFLOWS NOT QUALIFIED.** A rebuilt macOS arm64 app passed the implemented packaged converter and single-viewer workflows, but comparison acceptance, selected converter/viewer races, bounded repeated stability workload, strict signature verification, and one native 4.1 runtime test remain open.

## Packaging

- `fnx_spine_forge.spec` and `scripts/build_macos_app.sh` build a PyInstaller 6.16.0 macOS arm64 `.app` with the existing PySide6 6.10.3 runtime.
- The app contains Qt WebEngine and its helper/resources, B4 viewer assets, runtime manifest, binary admission policy, and conversion qualification evidence. Frozen resource lookup handles macOS `Contents/Resources` and the PyInstaller framework root.
- Artifact: `dist/FNX Spine Forge.app` (497 MB). Executable SHA-256: `a57a3c763d78b4e0721ce41ef4ccd2cd4787a87ec08b65cf1e24bbf4beededb4`. `codesign --verify --deep --strict` passes with an ad hoc signature. The app is not Developer ID signed or notarized.
- Launch from the packaged executable reached Qt/WebEngine startup. This is launch-only evidence; packaged conversion, playback, capture, comparison, offline workflow, rejection paths and repeated exit are not qualified.
- Public distribution remains subject to Spine runtime redistribution permissions and signing/notarization obligations. This build does not establish those rights.

## Verification

- `bash scripts/verify_b4.sh`: **557 passed, 9 graphical-only skipped**; Ruff, strict mypy, sdist/wheel builds, TypeScript, ESLint, frontend production build and 146 browser tests passed.
- `FNX_RUN_QT_WEBENGINE=1 .venv/bin/pytest tests/test_desktop_viewer.py -q`: **13 passed** on the native host.
- `git diff --check`: passed.
- The verifier regenerated timing fields in `docs/evidence/B4/browser-results.json`. That file was already modified before this batch and was not staged. Its exact pre-run bytes were not snapshotted, so the current working-tree version includes verifier-generated timing changes; it is not B5-C evidence.

## Remaining release gates

1. Run packaged acceptance across all four tools, WebGL playback, capture, comparison, offline behavior, rejection paths and shutdown ownership.
2. Add/run real Qt lifecycle tests for renderer loss/recovery, replacement/close races, pending requests, comparison partial failure/disposal and active application exit.
3. Complete deterministic source immutability, cancellation, backend/validation/publication failure and synchronized destination-race coverage for all three converters.
4. Capture final packaged-app screenshots and bounded desktop resource measurements; verify no app-owned workers or local servers remain after exit.
5. Complete redistribution/license review and Developer ID signing/notarization before public distribution.

## Packaged acceptance harness result (2026-11-02)

- Reusable opt-in harness: `scripts/verify_packaged_app.sh` launches the frozen executable with `--qa-e2e`; ordinary launch does not activate QA mode. It sanitizes Python, Qt and Node overrides, uses a temporary cwd under `/tmp`, copies explicit authentic fixtures, and writes reports, screenshots, captures and outputs under that temporary run directory.
- Final tested app: `dist/FNX Spine Forge.app`; executable SHA-256 `a5cd7180f0e185d1c055dfadad9404526d51a357c3d98c1eddaf7d4176a9e7a7`; package size 498 MB. The outside-checkout run `/tmp/fnx-spine-forge-qa.61aJpA` exited 0. `codesign --verify --deep --strict` failed: embedded `QtWebEngineCore.framework` has a modified or invalid version. This is not a signature pass.
- Packaged UI passes: authentic `tests/fixtures/spine38/golden_ingot.*` Bundle workflow inspected, qualified, converted to ZIP, reinspected and source hashes remained unchanged; missing texture dependency rejected as `INCOMPLETE`; authentic Powerup `4.2.22` JSON converted through GUI to `.skel`, independently decoded, and converted back to JSON; standalone atlas converted through GUI and reparsed with 1 page and 6 regions.
- Packaged viewer passes: approved `viewer/fixtures/3.8/spineboy-pro.json` reached official runtime READY; animation pose changed during PLAYING, pause/resume and camera controls ran, and production GUI capture save published a 1372×580 PNG (172,518 bytes, SHA-256 `eaaf3c0e2e999523a6374c7362cfbbe523cf9d804d3a5d21c5493e53ee072824`) with an 11-field metadata sidecar. Replacement reached READY for approved 4.2 and 4.3 fixture families. Shutdown reported 0 active jobs, workers, callbacks, viewer sessions, and owned local servers.
- Snapshot resource readings before process exit: main RSS 374,865,920 bytes; process-tree RSS 376,586,240 bytes. Budgets were set before execution at 1.5 GB main and 3 GB tree. Tracked WebGL resource counts are not exposed by the production bridge; this single run is not the requested repeated stability workload.
- Native tests: `tests/test_desktop.py tests/test_desktop_viewer.py`: 32 passed, 9 graphical skips offscreen. `FNX_RUN_QT_WEBENGINE=1 pytest tests/test_desktop_viewer.py -q`: 12 passed, 1 failed; the existing 4.1 fixture timed out before READY and remained at “Loading official runtime and resolving atlas pages…”. Packaged 4.3 reached READY. Full `scripts/verify_b4.sh` passed 558 Python tests (9 graphical skips), Ruff, strict mypy, package build, TypeScript, ESLint, frontend build and all 146 browser tests.
- The full verifier rewrote B4 browser, performance, fixture, feature and physics evidence. The B4 browser report was modified before this work and its initial SHA-256 was `7f75da6d3ca252ecd6983809cf5ac892ee06ebb4ec4c9b6f63596cab6505a6a4`; it is now `b099430288ed51acfac6c9d900e14aaa6327c453134a635ec21f78506750aec1`. Its original uncommitted bytes were not recovered. No B4 evidence modifications are included in the B5 commit.
- Not executed by the packaged harness: two-session desktop comparison and one-side comparison failure; repeated rapid replacement, renderer-process termination/recovery, disposal-during-capture, active-conversion close, same-destination races, cancellation/publication boundaries, and a repeated stability workload. Generated `.skel` remains outside B4 viewer admission unless its exact digest is separately approved. Public distribution remains blocked on valid Developer ID signing/notarization and runtime redistribution permissions.

No B1–B4 qualification change or Windows/Linux testing is claimed.
