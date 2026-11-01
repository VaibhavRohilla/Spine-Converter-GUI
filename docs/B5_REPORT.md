# FNX Spine Forge B5 report

## Status

**B5 PARTIAL — the three desktop converter workflows are integrated and verified; B5-A remains partial because exhaustive fault and publication-race coverage across all request variants is incomplete.**

The three converter pages use the existing B1/B2/B3 services through `DesktopServices`. The B4 Viewer is not part of this batch. This report makes no desktop-release or native screenshot claim.

## Desktop architecture

- `desktop.contracts` contains finite inspection/conversion request and result variants, typed progress/failure data, publication status and active-job records.
- `desktop.jobs` owns `QRunnable` workers, job cancellation events, normalized destination locks, bounded terminal history, Qt signals and worker cleanup.
- `desktop.services` composes BundleService, SkeletonConverter, AtlasConverter, BinaryCodecRegistry and the existing exclusive atomic publisher. It does not implement another conversion engine.
- `desktop.window` provides bundle dependency selection, skeleton format controls, explicit atlas source patch selection, diagnostics, validation and output-location actions.

## Qualification and publication boundaries

Bundle diagnostics and candidate paths come from backend inspection context. Mapping selections are passed back as `DependencyMappings` and reinspected. The UI does not infer a filename association or choose the first candidate.

Skeleton format and destination suffix must agree. Qualified Powerup 4.2.22 JSON to binary uses the registered writer and decodes the produced bytes before publication. Binary to JSON uses the registered decoder and validates the JSON. Experimental 4.2.43 remains behind explicit authorization.

Atlas files do not independently identify an exact source patch. The user selects the patch; the backend checks its exact route and reparses converted output. Texture pages are reported from AtlasConverter metadata; texture payloads are not repacked.

Standalone file publication runs a job-owned cancellation checkpoint immediately before exclusive atomic publication. A successful publication is never relabeled cancelled or removed. BundleService uses its cooperative cancellation contract. An operation already inside a noninterruptible backend call can only stop at the next safe boundary.

## Verification and evidence

Current verification results and limitations are recorded in `docs/B5_A_REPORT.md`. Offscreen screenshots are under `docs/evidence/B5_A/offscreen/`; native Cocoa screenshots are under `docs/evidence/B5_A/native/`. The B4 regression verifier passed, and generated timing changes to frozen B4 evidence were restored.

The fresh installed-wheel Qt smoke passed for all three workflows. Native Cocoa visual review passed at 1440×900 logical size; screenshots are 2880×1800 Retina captures. The six offscreen captures remain separately identified. B5-A remains partial for exhaustive cross-variant source immutability and publication-race evidence. The final hardening checkpoint and exact commit IDs are recorded in the delivery report after commit.
