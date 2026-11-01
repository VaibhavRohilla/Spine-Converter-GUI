# FNX Spine Forge B5 report

## Status

**B5 PARTIAL — the three converter workflows and the fourth-tool Spine Viewer are implemented. Native Qt playback, capture, comparison, converter handoffs, rapid reload during queued capture and native capture-collision handling are verified. B5-B's exhaustive viewer lifecycle/failure matrix remains open; B5-A's exhaustive fault and publication-race matrix remains deferred to B5-C.**

The converter pages use the existing B1/B2/B3 services through `DesktopServices`. The Spine Viewer embeds the existing B4 official WebGL frontend through a local capability-protected server and an isolated Qt WebEngine profile. See `docs/B5_B_REPORT.md` for the exact partial decision and remaining gates. This report makes no B5-B completion or production-release claim.

## Desktop architecture

- `desktop.contracts` contains finite inspection/conversion request and result variants, typed progress/failure data, publication status and active-job records.
- `desktop.jobs` owns `QRunnable` workers, job cancellation events, normalized destination locks, bounded terminal history, Qt signals and worker cleanup.
- `desktop.services` composes BundleService, SkeletonConverter, AtlasConverter, BinaryCodecRegistry and the existing exclusive atomic publisher. It does not implement another conversion engine.
- `desktop.window` provides bundle dependency selection, skeleton format controls, explicit atlas source patch selection, diagnostics, validation and output-location actions.
- `desktop.viewer_page` owns the B4 WebEngine host, typed command sequencing, runtime state, playback/camera/debug controls, pose and PNG capture, and entry into the B4 two-session comparison host.

## Qualification and publication boundaries

Bundle diagnostics and candidate paths come from backend inspection context. Mapping selections are passed back as `DependencyMappings` and reinspected. The UI does not infer a filename association or choose the first candidate.

Skeleton format and destination suffix must agree. Qualified Powerup 4.2.22 JSON to binary uses the registered writer and decodes the produced bytes before publication. Binary to JSON uses the registered decoder and validates the JSON. Experimental 4.2.43 remains behind explicit authorization.

Atlas files do not independently identify an exact source patch. The user selects the patch; the backend checks its exact route and reparses converted output. Texture pages are reported from AtlasConverter metadata; texture payloads are not repacked.

Standalone file publication runs a job-owned cancellation checkpoint immediately before exclusive atomic publication. A successful publication is never relabeled cancelled or removed. BundleService uses its cooperative cancellation contract. An operation already inside a noninterruptible backend call can only stop at the next safe boundary.

## Verification and evidence

Current B5-A verification results and limitations are recorded in `docs/B5_A_REPORT.md`. Offscreen screenshots are under `docs/evidence/B5_A/offscreen/`; native Cocoa screenshots are under `docs/evidence/B5_A/native/`. B5-B native viewer screenshots are under `docs/evidence/B5_B/native/`. The B4 regression verifier passes, and generated timing changes to frozen B4 evidence are restored.

The installed-wheel converter smoke passed for all three converter workflows. B5-B's source-tree Qt WebEngine playback/capture, five-runtime initialization, comparison and Bundle/Atlas handoff tests pass. The installed wheel also loads a real 4.2 skeleton, captures a PNG and disposes its WebEngine session. B5-B's remaining gates are listed in `docs/B5_B_REPORT.md`; the prior B5-A native screenshots remain under `docs/evidence/B5_A/native/` and are not B5-B evidence. Commit IDs are recorded after publication.
