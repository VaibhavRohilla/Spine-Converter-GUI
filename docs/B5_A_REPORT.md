# FNX Spine Forge B5-A acceptance report

## Release decision

**B5-A PARTIAL — three converter workflows, dependency ambiguity resolution, deterministic cancellation/publication checks, installed-wheel GUI workflows, and native visual review pass. A complete source/destination fault matrix across every request variant remains incomplete.**

B5-C packaging work does not change this qualification. The all-variant source immutability and publication-race matrix remains a release blocker; see `B5_C_REPORT.md`.

## Implemented behavior

- Bundle, Skeleton and Atlas pages compose the existing B1/B2/B3 conversion services through `DesktopServices`. Bundle inputs accept folders and ZIPs. Skeleton output format and extension are coupled, including qualified 4.2.22 JSON/binary conversion. Atlas source patch selection is explicit because the atlas does not encode it reliably.
- Bundle dependency options are populated from backend diagnostic candidates. Atlas and texture mappings are reinspected through `DependencyMappings`; missing and ambiguous dependencies have distinct diagnostics. Ambiguous bundles remain disabled until reinspection reports a ready bundle.
- The job controller owns typed request/result variants, a shared cancellation token per job, normalized destination ownership, a maximum of 12 accepted active/queued jobs, at most three worker threads and a 40-entry terminal history. Terminal failures retain typed diagnostics. Worker cleanup has an explicit Qt signal. Window close rejects new work, requests cancellation and returns without a blocking thread wait. Inspection cancellation is checked after parsing and qualification.
- Standalone skeleton/atlas output uses the existing exclusive atomic publisher with a cancellation checkpoint immediately before publication. Successful publication remains successful after a later cancellation request. BundleService retains its transactional publication behavior.
- Mapping candidates now appear in a bounded scroll area, and output paths wrap. This was the only demonstrated native visual defect fixed during review.

## Verification

- `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/test_desktop.py -q` — **28 passed**. Coverage includes real Bundle/Skeleton/Atlas Qt workflows, folder and ZIP sources, two competing atlas candidates, two competing texture candidates, missing atlas/texture diagnostics, backend-provided options, selected mapping ownership through reinspection into conversion/publication, reinspections, cancellation and publication boundaries, destination conflicts, worker cleanup, repeated nonblocking close, failed diagnostics, validation failure, conversion exception, queue bounds and stale source results.
- Full Python suite — **553 passed**.
- `.venv/bin/ruff check src tests`, `.venv/bin/mypy` (68 source files), and `git diff --check` — passed.
- `bash scripts/verify_b4.sh` — passed: 553 Python tests, strict typing/lint/build checks, and 146 browser tests. The script rewrites performance timings in frozen B4 JSON evidence; generated timing-only changes were restored. No frozen B4 evidence was edited.
- Updated wheel built at `/tmp/fnx-b5a-hardening-wheel/fnx_spine_forge-0.2.0-py3-none-any.whl`, installed into fresh isolated Python 3.12 environment `/tmp/fnx-b5a-hardening-env312`. Imports resolved from that environment's `site-packages`. Offscreen Qt workflows passed for bundle ZIP publication and inspection, genuine 4.2.22 JSON→binary→JSON conversion with UI reopen, and explicit-source atlas conversion/reparse. B3 qualification restriction and three-converter navigation were checked.
- Native Cocoa review ran using the installed wheel at 1440×900 logical window size. Six 2880×1800 Retina captures are in `docs/evidence/B5_A/native/`. The original six offscreen renders remain in `docs/evidence/B5_A/offscreen/` and are labeled offscreen evidence. Text, QSS, contrast, disabled controls, inspector, scroll overflow and path clipping were reviewed. A routine macOS font alias warning (`Sans Serif`) appeared at startup; it did not affect rendering or legibility.
- `git diff --check` — passed.

## Remaining release gate

The final suite exercises the principal cancellation/publication guarantees and controlled failures, but it does not prove every requested failure and race case for every inspection and conversion variant. In particular, repeated conversion/source immutability and synchronized publication contention are not yet exhaustively asserted across all tool types. The release state remains **B5-A PARTIAL** for that specific acceptance gap, despite successful installed-wheel and native visual evidence.

Historical Spine conversion routes and JSON trust-boundary types remain active supported behavior; they are not compatibility shims. No broad `Any`, `object`, casts, type suppressions, dead aliases, or GUI blocking wait helper remain in the desktop modules. The broad worker exception boundary converts backend failures into typed accessible diagnostics; the codec capability `ValueError` boundary represents unsupported output capability. No B1–B4 behavior was intentionally changed.
