# FNX Spine Forge B5-A acceptance report

## Release decision

**B5-A PARTIAL — the three converter workflows and required acceptance checks pass, but the required destination/source acceptance matrix is not complete.** Native GUI review was completed; the remaining test gap prevents the requested closed release decision.

## Implemented behavior

- Bundle, Skeleton and Atlas pages compose the existing B1/B2/B3 conversion services through `DesktopServices`. Bundle inputs accept folders and ZIPs. Skeleton output format and extension are coupled, including qualified 4.2.22 JSON/binary conversion. Atlas source patch selection is explicit because the atlas does not encode it reliably.
- Bundle dependency options are populated from backend diagnostic candidates. Atlas and texture mappings are reinspected through `DependencyMappings`; missing and ambiguous dependencies have distinct diagnostics. Ambiguous bundles remain disabled until reinspection reports a ready bundle.
- The job controller owns typed request/result variants, a shared cancellation token per job, normalized destination ownership, at most three concurrent workers and a 40-entry terminal history. Window close rejects new work, requests cancellation and returns without a blocking thread wait. Inspection cancellation is checked again when the backend returns.
- Standalone skeleton/atlas output uses the existing exclusive atomic publisher with a cancellation checkpoint immediately before publication. Successful publication remains successful after a later cancellation request. BundleService retains its transactional publication behavior.
- Mapping candidates now appear in a bounded scroll area, and output paths wrap. This was the only demonstrated native visual defect fixed during review.

## Verification

- `QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/test_desktop.py` — **19 passed**. Coverage includes real Bundle/Skeleton/Atlas Qt workflows, folder and ZIP source, texture and atlas ambiguity, backend candidate choices, missing texture diagnostics, reinspection and selected mapping ownership, cancellation before dispatch and during inspection, cancellation before publication, cancellation after publication, existing destinations, duplicate normalized destination ownership, repeated nonblocking close, shutdown submission rejection, and stale inspection results.
- Full Python suite — **544 passed**.
- `.venv/bin/ruff check src tests` — passed.
- `.venv/bin/mypy` — passed for 68 source files.
- `bash scripts/verify_b4.sh` — passed: 542 Python tests at that point, strict typing/lint/build checks, and 146 browser tests. The script rewrites performance timings in frozen B4 JSON evidence; those generated changes were restored. The frozen B4 evidence itself was not changed.
- Final wheel built at `/tmp/fnx-b5a-wheel-final/fnx_spine_forge-0.2.0-py3-none-any.whl`, installed into fresh isolated Python 3.12 environment `/tmp/fnx-b5a-installed-env312`. Imports resolved from that environment's `site-packages`. Offscreen Qt workflows passed for bundle ZIP publication and validation, genuine 4.2.22 JSON→binary→JSON conversion with UI reopen, and explicit-source atlas conversion/reparse. B3 qualification restriction and the three-tool navigation were checked.
- Native Cocoa review ran using the installed wheel at 1440×900 logical window size. Six 2880×1800 Retina captures are in `docs/evidence/B5_A/native/`. The original six offscreen renders remain in `docs/evidence/B5_A/offscreen/` and are labeled offscreen evidence. Text, QSS, contrast, disabled controls, inspector, scroll overflow and path clipping were reviewed. A routine macOS font alias warning (`Sans Serif`) appeared at startup; it did not affect rendering or legibility.
- `git diff --check` — passed.

## Remaining release gate

The new deterministic suite covers important lifecycle cases but does not separately assert every requested case across every job type. In particular, backend exception retention, injected output-validation failure, source immutability/repeated conversion, and synchronized same-destination publication races are not fully covered. The final state is therefore **B5-A PARTIAL**, not closed, even though all three converter workflows pass in the installed wheel and native UI review was available.

The verified implementation and documentation checkpoint is committed; see the top-level commit report for the exact SHAs and working-tree state.
