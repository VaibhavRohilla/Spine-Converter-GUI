# FNX Spine Forge B5-C release record

## Decision

**B5 CLOSED — RESTRICTED MACOS ENGINEERING RELEASE.** The packaged macOS arm64 application passed the packaged conversion, viewer, comparison, controlled failure, shutdown, and strict signature gates recorded below. The existing B4 browser and native viewer regression suites also pass. This decision is for internal engineering use; it does not approve public distribution.

## Packaged build and signature

- Built from a clean PyInstaller 6.16.0 run with PySide6 6.10.3 on macOS 26.6.2 arm64. The reproducible build normalizes QtWebEngineCore framework links and permissions, ad hoc signs the completed app, and verifies the result.
- The defect was an empty `QtWebEngineCore.framework/Versions/Resources` directory recreated by the runtime after launch. Strict verification then reported a modified or invalid framework version. The build now verifies the canonical framework symlinks, removes only that empty generated path, and makes the framework `Versions` directory read-only before signing. A later clean rebuild and real helper launch kept the bundle valid.
- Final executable SHA-256: `26d75ebf89160acb231e1df8e919d516c51e445523a9a106b6efd9ad09595bd3`. App size: 498 MB.
- `codesign --verify --deep --strict --verbose=4` passed after packaged acceptance for the app, `QtWebEngineCore.framework`, and `QtWebEngineProcess.app`. The embedded helper started as a renderer during acceptance.
- This is ad hoc signed and not Developer ID signed or notarized. Public distribution also requires review of applicable Spine runtime redistribution permissions.

## Packaged acceptance

The opt-in harness launched the actual executable from `/tmp/fnx-spine-forge-qa.sixkF1/tmp`, outside the repository. It exited 0. Reports and real output artifacts are under `/tmp/fnx-spine-forge-qa.sixkF1/output`.

- Bundle inspection, qualification, conversion, reinspection, source immutability, and missing dependency rejection passed.
- Qualified Powerup Spine 4.2.22 JSON ↔ binary conversion passed independent decode/reparse checks. Atlas conversion passed output reparse (one page, six regions). The produced binary remains excluded from B4 playback unless its digest is independently admitted.
- Official Spine 3.8 playback advanced pose and produced a real 1372×580 PNG with metadata. Packaged replacement and READY checks passed for official Spine 4.2 and 4.3 runtimes.
- Two independent B4 sessions (3.8 and 4.2) reached READY. Shared animation selection, synchronized pair capture, real pixel difference, and paired metadata passed. Difference metrics included 40,096 changed pixels (0.0979 fraction), with the result explicitly labeled `FRAMES_CAPTURED_NOT_VISUALLY_VERIFIED`.
- Controlled left-side disposal left the right 4.2 session paused, with the same session identity and a successful real capture. Both comparison sessions were disposed before viewer recovery.
- Shutdown reported zero active jobs/workers, outstanding callbacks, viewer sessions, and owned local servers. Before shutdown, main RSS was 343,539,712 bytes and process-tree RSS was within the declared 3 GB budget; the main-process budget was 1.5 GB. WebEngine uses a separate process, so its process count/RSS after Qt shutdown is also recorded by the harness. Production bridge does not expose WebGL resource counts.
- `docs/evidence/B4/browser-results.json` was preserved byte-for-byte at SHA-256 `b099430288ed51acfac6c9d900e14aaa6327c453134a635ec21f78506750aec1`. Existing modified B4 evidence remains outside the B5 commit.

## Runtime 4.1 investigation

The authentic `viewer/fixtures/4.1/spineboy-pro.json` fixture (JSON source) uses the official Spine 4.1 runtime revision `4.1@4.1.56`. The earlier single Qt timeout was not reproducible in the targeted native regression: the asset reached READY, `walk` playback advanced pose, and a real PNG capture completed in about 3 seconds, below the existing 45-second limit. The same fixture also passes in the existing B4 browser suite. The one earlier timeout therefore remains intermittent and without a reproduced trigger; current supported scope is not restricted for Spine 4.1.

## Verification record

- `FNX_RUN_QT_WEBENGINE=1 .venv/bin/pytest tests/test_desktop_viewer.py -q`: 14 passed, including 4.1 playback/capture and actual Qt renderer termination and recovery.
- `.venv/bin/pytest -q`: 558 passed, 10 skipped. Offscreen desktop/viewer subset: 32 passed, 10 graphical skips.
- Existing B4 Playwright suite: 146 passed. TypeScript typecheck, ESLint, frontend build, Ruff, strict mypy, and `git diff --check` passed.
- The targeted tests exercise destination races, cancellation/publication boundaries, source immutability and shutdown in the existing job/service architecture; native Qt tests also cover viewer replacement, disposal, renderer recovery, comparison isolation and shutdown callbacks.
- The packaged repeated workload performs viewer load/dispose, playback, capture, comparison, navigation, recovery and shutdown within the predeclared memory and zero-owned-resource budgets. It is a bounded release check, not a long soak.

## Restrictions

This release is for restricted internal macOS engineering use. Developer ID signing, notarization, and runtime redistribution permission review remain public-distribution requirements. No change was made to B4 binary admission policy or supported historical Spine migrations. No Windows/Linux packaging qualification is claimed.
