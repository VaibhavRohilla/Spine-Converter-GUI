# FNX Spine Forge desktop usage

Install the desktop dependencies and launch the existing application:

```sh
python -m pip install -e '.[desktop]'
fnx-spine-forge-desktop
```

On macOS arm64, install `.[macos-release]` and run `scripts/build_macos_app.sh` to build `dist/FNX Spine Forge.app`. The app is qualified for restricted internal engineering use and carries an ad hoc signature. Public distribution requires applicable runtime redistribution permission and Developer ID signing/notarization. See `docs/B5_C_REPORT.md` for the recorded acceptance and restrictions.

Choose a converter from the left navigation. Use **Open file…**, **Open folder…**, or drop a supported source onto the intake panel. Inspection and qualification run in background workers.

## Bundle converter

Open a project folder or ZIP. Review each logical bundle and its atlas/texture dependencies. When the backend reports ambiguity, select one of its listed candidates; the application reinspects with that explicit mapping. Conversion stays disabled while required dependencies remain unresolved. Choose target version, ZIP or folder output, destination and any required experimental/source-risk authorizations, then select **Convert**.

## Skeleton converter

Open `.json` or `.skel`. Select a backend-admitted target and output format. The destination must use `.json` for JSON or `.skel` for binary. Qualified Powerup 4.2.22 binary output is written by the registered binary codec and reopened for validation before publication. Existing destinations are rejected.

## Atlas converter

Open an `.atlas` file independently. Atlas files do not reliably encode the exact source patch, so choose the patch exported by Spine in **Source patch**, then choose an available target. Select a destination and required experimental authorization, then convert. The output is reparsed before publication; image files are not repacked.

## Jobs, validation and limitations

Use **Cancel** to request cancellation at the next safe checkpoint. The UI does not claim interruption during a noninterruptible backend call. Successful publication remains success if cancellation is requested afterward; prepublication cancellation leaves the destination unpublished. **Validate** reparses output in a worker. **Open output location** opens the containing directory. Failures appear in the Problems panel and remain available as typed terminal job diagnostics. The application accepts at most 12 active or queued jobs, uses at most three workers, and retains the latest 40 terminal records. Closing stops submissions, requests cancellation and waits asynchronously for worker cleanup.

The B5-A acceptance state and deferred publication matrix are recorded in `docs/B5_A_REPORT.md`. Screenshots under `docs/evidence/B5_A/offscreen/` are offscreen Qt renders; captures under `docs/evidence/B5_A/native/` are native Cocoa screenshots from the installed-wheel review. The installed wheel was exercised in a fresh Python 3.12 environment; these tests do not replace Spine Editor or runtime visual validation of converted assets.

## Spine Viewer

Choose **Spine Viewer** in the left navigation. Open a skeleton JSON file, or enter its filename and the folder containing the skeleton, atlas and texture pages. The viewer reinspects the asset set through B4 and reports missing dependencies or unsupported formats before starting a runtime. A standalone atlas is not a skeleton; **Open in Spine Viewer** from Atlas Converter asks you to select an associated skeleton.

After B4 reports runtime READY, select an animation or skin. Use Play, Pause, Resume, Stop, Loop, Speed, Mix and the timeline to control the official Spine runtime. Fit, zoom and pan buttons adjust the viewport; Debug and Background expose B4 rendering options. **Inspect pose** shows B4's runtime pose records for bones, slots, attachments, tracks and exposed constraints.

**Capture PNG…** asks for a new destination and writes a rendered PNG plus a `.capture.json` sidecar with the B4 capture metadata and pose. Existing files are rejected. The result is labeled runtime captured and visually unverified; capture does not establish artistic equivalence.

Choose **Compare two assets…** to load two distinct skeleton files through separate official runtime sessions. The embedded B4 comparison workspace finds exact shared animation names, supports normalized-time playback and paired capture, and reports image/pose difference metrics. The two runtime viewports fit side by side; B4's comparison controls remain available in that mode. It does not claim frames are visually equivalent. Closing the viewer or replacing the active asset disposes its session; navigating to another desktop tool retains the current viewer session.

Converted binary `.skel` files are not automatically trusted for playback. B4's approved-binary digest policy remains in force. Use an eligible JSON output for preview only when its atlas and texture dependencies are available. At laptop widths, the application inspector collapses and the playback/camera rows scroll horizontally so controls remain reachable. B5-B acceptance status and known viewer limitations are in `docs/B5_B_REPORT.md`.
