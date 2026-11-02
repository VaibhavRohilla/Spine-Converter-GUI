# FNX Spine Forge B5-C release record

## Decision

**B5 PARTIAL — DESKTOP FUNCTIONAL, RELEASE UNQUALIFIED.** A standalone macOS arm64 app builds and launches, but packaged workflow acceptance, lifecycle crash recovery, converter immutability/publication races, and resource workload qualification remain incomplete.

## Packaging

- `fnx_spine_forge.spec` and `scripts/build_macos_app.sh` build a PyInstaller 6.16.0 macOS arm64 `.app` with the existing PySide6 6.10.3 runtime.
- The app contains Qt WebEngine and its helper/resources, B4 viewer assets, runtime manifest, binary admission policy, and conversion qualification evidence. Frozen resource lookup handles macOS `Contents/Resources` and the PyInstaller framework root.
- Artifact: `dist/FNX Spine Forge.app` (497 MB). Executable SHA-256: `9dea53451ee95ef3d5d92d8927827437b33aa34692340234bf4e9fd542e61bdd`. `codesign --verify --deep --strict` passes with an ad hoc signature. The app is not Developer ID signed or notarized.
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

No B1–B4 qualification change or Windows/Linux testing is claimed.
