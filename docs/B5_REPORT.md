# FNX Spine Forge B5 report

## Status

**B5 CLOSED — RESTRICTED MACOS ENGINEERING RELEASE.** The packaged macOS arm64 application passes the conversion, authentic Spine runtime, playback/capture, two-session comparison, controlled side-failure, shutdown, bounded resource, and strict code-signature gates. Native Qt 4.1 playback/capture and renderer recovery, existing B4 browser tests, and targeted Python reliability tests pass. See [`B5_C_REPORT.md`](B5_C_REPORT.md) for exact evidence, artifact hash, measured budgets, and remaining public-distribution restrictions.

This is an internal engineering release. It is ad hoc signed, not Developer ID signed or notarized, and does not establish Spine runtime redistribution rights. B4's approved-binary digest boundary remains unchanged.

## Desktop architecture

- `desktop.contracts` contains finite inspection/conversion request and result variants, typed progress/failure data, publication status and active-job records.
- `desktop.jobs` owns `QRunnable` workers, job cancellation events, normalized destination locks, bounded terminal history, Qt signals and worker cleanup.
- `desktop.services` composes BundleService, SkeletonConverter, AtlasConverter, BinaryCodecRegistry and the existing exclusive atomic publisher. It does not implement another conversion engine.
- `desktop.window` provides bundle dependency selection, skeleton format controls, explicit atlas source patch selection, diagnostics, validation and output-location actions.
- `desktop.viewer_page` owns the B4 WebEngine host, typed command sequencing, runtime state, playback/camera/debug controls, pose and PNG capture, and entry into the B4 two-session comparison host.

## Verification and evidence

The packaged artifacts were launched outside the repository by the existing opt-in harness. Real comparison captures, reports and checksums are documented in `B5_C_REPORT.md`; temporary raw artifacts are under `/tmp/fnx-spine-forge-qa.sixkF1/output`. The B4 browser evidence hash was preserved and generated B4 timing/evidence changes were excluded from the B5 commit. B5-A and B5-B historical reports remain historical records and are not claims about this final B5-C run.
