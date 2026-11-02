# FNX Spine Forge B6-A report

## Decision: B6-A PARTIAL

B6-A delivers image admission for PNG, JPEG/JPG and static WebP, B1-backed asset discovery, automatic JSON/runtime selection, approved binary opening under B4 policy, improved desktop viewer controls, and packaged macOS acceptance. It is not closed because several requested recovery and qualification behaviors remain incomplete, and the full requested native GUI matrix has not been demonstrated.

## Implemented

- The viewer identifies PNG, JPEG and WebP from validated bytes rather than filename suffix. Pillow validates JPEG/WebP decode and bounded dimensions/pixel counts; animation and corrupt inputs are rejected. Atlas responses use the detected format MIME type and source bytes are served unchanged.
- B1 bundle inspection accepts recognized PNG/JPEG/WebP signatures so folder and ZIP discovery can identify textures. The viewer performs full raster validation before admission.
- The viewer accepts skeleton JSON, B4-approved `.skel`, atlas, folder and ZIP inputs through **Open Asset…**, **Open folder…**, and drag and drop. B1 supplies skeleton, atlas and texture candidates. Ambiguous skeletons and dependencies prompt for candidate selection rather than silently selecting a file.
- JSON source version is read from skeleton metadata and runtime selection uses the installed official runtime registry. Binary version is taken only from the approved B4 digest record; unknown binaries remain rejected. Atlas conversion associates exact version evidence when B1 has one unambiguous skeleton.
- Main shell styling, the Problems panel, viewer controls, dedicated timeline/transport rows, contextual inspector and narrow-window behavior were updated. Problems entries are deduplicated.
- The existing Bundle, Skeleton and Atlas converter workflows remain available and were exercised by the packaged acceptance harness.

## Verification

Environment: repository `.venv`, Python 3.12.15, PySide6 6.10.3, Pillow 12.3.0, PyInstaller 6.16.0, macOS arm64 graphical session.

- `ruff check src tests`: passed.
- `mypy`: passed, 71 source files.
- `pytest -q`: 568 passed, 12 skipped.
- `FNX_RUN_QT_WEBENGINE=1 pytest tests/test_desktop_viewer.py -q`: 21 passed, including Qt WebEngine JPEG and WebP rendering.
- `scripts/build_macos_app.sh`: passed; local ad hoc signature validation passed. Pillow is included by the PyInstaller analysis; packaged WebEngine JPEG and WebP renders passed.
- `scripts/verify_packaged_app.sh`: passed with exit status 0 on the final rebuilt app. Packaged acceptance exercised Bundle inspection/conversion, missing dependency rejection, Skeleton conversion, Atlas conversion and reparse, B1 folder discovery, official runtime READY, animation playback, frame capture, JPEG/WebP WebEngine renders, runtime replacement, 3.8/4.2 comparison with paired capture, session cleanup and app shutdown. B4 browser-results hash was unchanged (`b099430288ed51acfac6c9d900e14aaa6327c453134a635ec21f78506750aec1`).
- Rebuilt executable SHA-256: `9576bef1b478dd9003e97380c37f2afa8a7ff7be11d99d75d069f33a724a0b67`.
- Native macOS Qt window captures were saved at Retina device scale for 1440×900 and 1024×700 logical sizes. Screenshots include Bundle, Skeleton, Atlas, viewer empty, loaded, missing-texture failure, and loaded narrow-window states. They are widget captures of the running application, including its live WebEngine content.
- `git diff --check`: passed.

Screenshots: [native evidence directory](evidence/B6_A/native/).

## Remaining work

1. A missing texture diagnostic does not yet provide a dedicated **Locate/Resolve** button that maps the missing page to a user-selected file. Candidate selection exists when B1 reports ambiguity, but not a direct recovery action for a missing file.
2. The Atlas converter still requests a source patch for standalone or ambiguous atlases when it cannot qualify a route. The requested behavior is to defer that question until a selected conversion route actually requires exact source patch identification.
3. The packaged harness proves automated folder discovery after a test-only candidate selection, and verifies rendering/playback/capture/comparison. It does not automate every requested native-dialog, drag/drop, multi-page atlas, missing-dependency recovery, or unsupported-runtime interaction.
4. No Scatter export files were supplied in the repository or acceptance fixtures, so no claim is made that the specific Scatter export is fixed.
5. Native screenshots were captured at Retina 2× device scale using Qt's live widget capture. An OS-level screen capture could not be produced by the available display capture utility; the screenshots are not mockups.

B6-A must remain PARTIAL until the remaining recovery, atlas qualification, and acceptance coverage gaps are addressed and verified.
