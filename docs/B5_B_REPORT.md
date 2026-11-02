# FNX Spine Forge B5-B report

## Release decision

**B5-B PARTIAL — the fourth desktop tool hosts the existing B4 official Spine viewer, and native Qt playback, capture, mixed-runtime comparison and all three converter handoff paths have been exercised. The full lifecycle and capture-publication acceptance matrix remains open.**

B5-C produced a launchable macOS app bundle, but did not complete packaged viewer acceptance or renderer-loss recovery. See `B5_C_REPORT.md`.

The viewer renders actual Spine skeletons through the official runtime adapters. This report does not claim B5-B closure, conversion visual certification or production release.

## Viewer architecture and ownership

`desktop.viewer_page.SpineViewerPage` owns an off-record `QWebEngineProfile`, locked `QWebEnginePage`, local-only request interceptor, WebEngine view, typed command queue, active B4 local server, pending callbacks and session teardown. Asset preparation runs in `QThreadPool` workers and results carry a load generation; stale preparation completions are ignored. Replacement sends typed B4 `DISPOSE` and waits for acknowledgment before releasing the prior capability server. Comparison disposal addresses both iframe sessions. The desktop retains a loaded viewer when navigating between tools and disposes it when replaced or when the application closes. Unused WebEngine objects are explicitly released in page/view/profile order.

The viewer reuses B4 `ViewerService.prepare`, `RuntimeRegistry`, `ViewerServer`, `ViewerRequest`, `frame.html`, `window.fnxBridge`, official runtime adapters and the existing TypeScript `ComparisonSession` and image-difference renderer. It does not implement a second Spine parser or animation evaluator. The Qt shell chooses runtime capability from B4's manifest. Supported embedded families are 3.8, 4.0, 4.1, 4.2 and 4.3. The built B4 frontend and its five licensed runtime adapter bundles are packaged in the wheel at `fnx_spine_forge/viewer/web`.

Qt and JavaScript exchange the existing serialized B4 protocol. Python validates decoded JSON recursively, matches request/session identities, serializes commands and rejects old-generation asset work. Qt page load is not treated as skeleton readiness; native playback becomes available after a B4 runtime state reports READY. The page accepts only the session's loopback capability origin, blocks remote navigation and uses an off-record profile. The comparison view uses B4's existing host with two independent iframe runtime contexts and sizes those frames to the native viewport.

## Desktop behavior

The native controls expose runtime animations and skins, play/pause/resume/stop, loop, speed, mix, timeline seek, frame step, fit/zoom/pan, background, supported debug overlays, pose inspection and rendered PNG capture. The embedded B4 canvas retains its pointer-drag pan and wheel zoom handlers, alongside native directional controls. Frame capture uses B4's canvas capture API, validates the PNG signature and SHA-256, reserves the PNG and metadata destinations exclusively, rolls back files created by a failed publication, and emits the B4 metadata to a `.capture.json` sidecar. A command deadline and request/session-generation checks reject stale bridge callbacks; replacing or shutting down a session cancels queued requests. The UI labels a result `FRAME_CAPTURED · RUNTIME_VERIFIED · VISUAL_REFERENCE_UNVERIFIED`.

Comparison loads two separately admitted sources and uses B4 exact shared-animation matching, normalized-time synchronization, paired capture, pose comparison and difference-image measurements. Native comparison controls and iframes fit the desktop viewport side by side. Desktop playback controls are hidden while the B4 comparison host supplies synchronized controls. Successful captures remain unverified as artistic equivalence.

Each converter exposes **Open in Spine Viewer** only after successful publication. The Bundle Converter preserves selected logical bundle identity and the viewer reinspects the published archive. The Skeleton Converter handoff reinspects the output set and resolves dependencies. The Atlas Converter prompts for an associated skeleton; a real flow using a skeleton converted to the matching 4.2 family loaded the converted atlas and texture pages. An atlas by itself is never described as an animation asset.

Binary policy remains unchanged. B3 conversion success does not establish B4 playback trust. A generated `.skel` is not added to the immutable approved-digest list and is rejected by B4 admission unless its exact fixture identity is already approved. JSON previews remain identified as JSON previews and require their own complete dependencies.

## Native evidence and measurements

The native screenshots in `docs/evidence/B5_B/native/` were captured from the running Cocoa application at 2× device-pixel ratio. `01` shows a loaded 4.2 skeleton; `02` shows a moving animation; `03` shows the B4 bone overlay; `04` shows the actual captured frame and save result; `05` is the 1024×700 logical layout; `06` shows the two runtime sessions side by side; `07` shows Skeleton Converter handoff; and `unapproved-binary-final/08` shows the blocked binary diagnostic at 1440×900 logical size. The PNGs are 2× physical dimensions. `captured-frame-final6.png` and its sidecar are the actual B4 frame capture. `handoff-output/` contains the output set used by the native handoff review.

On this Cocoa host at DPR 2.0, one measured run reported 0.759 s from single-asset request to runtime READY, 0.083 s from frame-capture request to callback, 0.686 s for the two-runtime comparison to report READY and 0.558 s for asynchronous disposal completion. These are observations from one machine and one fixture, not universal performance guarantees. An installed-wheel Qt run loaded official 4.2@4.2.43, captured a valid 212,107-byte PNG and completed disposal.

## Verification performed

- `bash scripts/verify_b4.sh`: 557 Python tests passed and 9 graphical-only tests skipped in the offscreen run; Ruff and strict mypy passed across 69 product source files; source distribution and wheel built; TypeScript typecheck, lint and production build passed; all 146 B4 browser tests passed.
- `FNX_RUN_QT_WEBENGINE=1 .venv/bin/pytest tests/test_desktop_viewer.py -q`: 13 passed after the final changes. This includes real Qt initialization for 3.8, 4.0, 4.1, 4.2 and 4.3; 4.2 playback/capture and native save collision; rapid reload while capture is queued; exact disposal identity; 3.8 plus 4.2 comparison with side-by-side geometry and actual difference result; missing-texture and unapproved-binary rejection; and Bundle Converter and Atlas Converter output handoffs.
- `QT_QPA_PLATFORM=offscreen .venv/bin/pytest tests/test_desktop_viewer.py tests/test_desktop.py -q`: 32 passed, 9 graphical-only skipped. Changed product module passes Ruff and strict mypy.
- Skeleton Converter output handoff was exercised in the native application and is captured in screenshot `07`.
- An installed wheel was separately installed under a clean target path and exercised with actual Qt WebEngine READY, frame capture, DPR 2 and asynchronous disposal.
- B4 evidence records regenerated by the verification runner were restored from the committed baseline. The pre-existing user edit to `docs/evidence/B4/browser-results.json` was preserved and excluded from both B5-B commits.
- The impeccable detector reported no findings for the UI targets. `git diff --check`, Ruff and strict mypy on the changed product module passed after the final code changes.

## Remaining acceptance gates

B5-B remains partial because this batch did not complete the exhaustive viewer lifecycle/failure matrix: repeated rapid replacement during concurrent preparation, renderer crash and recovery, repeated close, one-side runtime load failure after the other side succeeds, and listener/session counts across a soak are not all covered by real Qt integration tests. Real Qt now exercises rapid reload while capture is queued, exact DISPOSE identity matching, and a native save-path collision with an actual captured PNG; the pre-existing sidecar is preserved and no partial PNG remains. Bundle and Atlas handoff passes, but the automated cross-tool matrix is fixture-specific rather than exhaustive for multi-bundle selection and dependency-edge cases. Incomplete dependency sets report the missing dependency; the desktop does not provide an additional dependency-mapping editor.

The B5-A source-immutability and publication-race matrix remains assigned to B5-C. B1–B4 qualification and independent visual-reference acceptance remain unchanged. The original B5-B implementation is `05897bbff05ef74daca0fdbf80fe217af378eedc`; viewer lifecycle and capture hardening is `c675a35c42b405a1a9344f46df8c280128816b70`; disposal identity and queued cancellation hardening is `0eca2c5a5b6c49937c1c55ae42b96a600c3601a7`.
