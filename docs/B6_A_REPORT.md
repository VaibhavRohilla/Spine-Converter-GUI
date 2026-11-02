# FNX Spine Forge B6-A report

## Decision: B6-A PARTIAL

B6-A delivers image admission for PNG, JPEG/JPG and static WebP, B1-backed asset discovery, automatic JSON/runtime selection, approved binary opening under B4 policy, improved desktop viewer controls, and packaged macOS acceptance. It is not closed because several requested recovery and qualification behaviors remain incomplete, and the full requested native GUI matrix has not been demonstrated.

## B6-A target-version defect

- **Confirmed root cause:** `MainWindow._refresh_controls()` cleared and repopulated each target combo during routine refresh. Skeleton refresh explicitly fell back to the detected source version when the old value was absent; bundle refresh selected the first registered row. `_populate_skeleton()` also initialized the target to source. This made source detection the target's effective authority. The controls were rebuilt on callbacks and inspection completion, so edits could be lost outside the combo itself.
- **Corrected ownership:** source evidence remains in the inspection model and a read-only source field; destination choice is held independently in `_selected_targets` and is cleared only when the source changes. Routine refresh does not rebuild targets. Format and qualification callbacks do not alter target state. Invalidated targets are explained and require a new selection. Requests read the independently selected destination.
- **Backend candidate contract:** Bundle candidates come from selected logical bundles' `TargetInspection` rows; Skeleton candidates come from `DesktopServices.skeleton_capabilities()` and `skeleton_output_formats()`; Atlas candidates come from `atlas_targets()` and `atlas_capability()`. The UI labels qualified, experimental, and unavailable states with backend diagnostics. Missing atlas patch evidence leaves route candidates visible but disabled with an evidence-required explanation.
- **Verified target dispatch:** the authentic `tests/fixtures/spine38/golden_ingot.json` source was detected as 3.8.75. A real registered 3.8.75 → 4.2.43 experimental conversion reported target 4.2.43; reinspection of output read 4.2.43. The fixture profile has no qualified cross-version route; this is not represented as qualified. `tests/fixtures/b2_semantic` sources also yielded no qualified targets under current evidence.
- **Dependency recovery boundary:** B1 dependency mappings accept members already inside a folder or ZIP. A selected external file cannot be safely reassociated through that contract. The UI reports the missing texture and validates the existing source mapping boundary; external textures must first be added to the project source. Arbitrary external-file copy/import remains incomplete.

## Implemented

- The viewer identifies PNG, JPEG and WebP from validated bytes rather than filename suffix. Pillow validates JPEG/WebP decode and bounded dimensions/pixel counts; animation and corrupt inputs are rejected. Atlas responses use the detected format MIME type and source bytes are served unchanged.
- B1 bundle inspection accepts recognized PNG/JPEG/WebP signatures so folder and ZIP discovery can identify textures. The viewer performs full raster validation before admission.
- The viewer accepts skeleton JSON, B4-approved `.skel`, atlas, folder and ZIP inputs through **Open Asset…**, **Open folder…**, and drag and drop. B1 supplies skeleton, atlas and texture candidates. Ambiguous skeletons and dependencies prompt for candidate selection rather than silently selecting a file.
- JSON source version is read from skeleton metadata and runtime selection uses the installed official runtime registry. Binary version is taken only from the approved B4 digest record; unknown binaries remain rejected. Atlas conversion associates exact version evidence when B1 has one unambiguous skeleton.
- Main shell styling, the Problems panel, viewer controls, dedicated timeline/transport rows, contextual inspector and narrow-window behavior were updated. Problems entries are deduplicated.
- The existing Bundle, Skeleton and Atlas converter workflows remain available and were exercised by the packaged acceptance harness.

## Current implementation batch

- Atlas version control now presents “Not selected · inspect only” and reports source-version evidence separately from atlas parsing. Conversion remains gated by the existing supported route registry and qualification policy.
- Converter controls show distinct source and target version fields. Source format and atlas source patch evidence are kept separate from destination selection.
- Missing texture diagnostics explain the missing page and preserve the existing folder/ZIP mapping boundary. There is no direct external-file reassociation because current B1 mappings only admit paths inside the selected source.
- Multi-page atlas inspection retains each parsed page and its regions through the existing atlas parser; conversion still validates through the existing atlas writer and route qualification.

## Verification

Environment: repository `.venv`, Python 3.12.15, PySide6 6.10.3, Pillow 12.3.0, PyInstaller 6.16.0, macOS arm64 graphical session.

- `ruff check src tests`, strict `mypy`, `npm run typecheck`, and `npm run lint`: passed.
- `pytest -q`: 571 passed, 12 skipped. `tests/test_desktop.py`: 31 passed, including target selection persistence, target output version, source replacement, missing atlas evidence and unavailable route explanations.
- `FNX_RUN_QT_WEBENGINE=1 pytest tests/test_desktop_viewer.py -q`: 19 passed, 2 failed. Failures: exclusive frame capture destination already exists; renderer termination emitted Qt's human-readable message while the test expected a diagnostic token. Ordinary run: 9 passed, 12 skipped.
- `scripts/verify_b4.sh`: Python, Ruff, mypy, package build, TypeScript, lint and viewer build passed; browser suite was started (146 tests) but its final summary was not retained in the command output.
- `scripts/build_macos_app.sh`: passed for macOS arm64; `codesign --verify --deep --strict` passed. Executable SHA-256: `5de5d4a21e856b36c0e751166d2adcc565257c9378168b73dfe8e727ecc61782`.
- `scripts/verify_packaged_app.sh`: passed with exit status 0. App, QtWebEngineCore and QtWebEngineProcess strict codesign passed; packaged B4 evidence hash was unchanged during acceptance (`71e05b1d5d2cb74115df83be27e4119840258d3d4cf2d5ab816f855f6c4a0319`).
- Native Qt widget captures for separate source/target fields: [`target-version-independent.png`](evidence/B6_A/native/target-version-independent.png) and [`target-route-experimental.png`](evidence/B6_A/native/target-route-experimental.png). These are widget captures from the live Qt window, not OS screen captures. `target-route-restricted-bundle.png` records the authentic restricted Bundle profile; `target-route-unavailable-atlas.png` records missing source-patch evidence. No qualified cross-version screenshot exists because the registry exposes no qualified route for the available fixtures.
- `git diff --check`: passed.

Screenshots: [native evidence directory](evidence/B6_A/native/).

## Remaining work

1. External texture reassociation is not complete because current `DependencyMappings` only accepts source members; support requires a backend-owned explicit-file dependency contract.
2. The requested qualified cross-version conversion could not be demonstrated: current fixture/evidence profiles report no qualified cross-version targets. An experimental registered route was executed and its output version validated separately.
3. The explicit native WebEngine suite retains two failures described above. No qualified-route screenshot can be produced from the available supported fixtures. Experimental and unavailable states are captured; native-dialog/drag-drop and multi-page rendering evidence remain incomplete.
4. No Scatter export files were supplied in the repository or acceptance fixtures, so no claim is made that the specific Scatter export is fixed.
5. The available packaged build is locally signed ad hoc; Developer ID notarization/distribution signing was not supplied or demonstrated.

B6-A remains PARTIAL until external texture reassociation is supported by the backend contract, a real qualified cross-version fixture is available and verified, the native WebEngine failures are resolved or explained by stable evidence, and the remaining required GUI state captures/interactions are demonstrated. Unrelated `.DS_Store` and B4 evidence changes remain outside this change. The implementation commit is recorded in the repository history.
