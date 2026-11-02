# Headless inspection and conversion architecture

`AssetSource` is the bounded, read-only folder/ZIP adapter. `InspectionService`
sequences discovery, typed classification, skeleton/atlas parsing, dependency
resolution, and immutable manifest construction. ZIP contents are read in place.
`SourceLimits` and `InspectionConfig` configure resource limits.

`json_types.py` owns the recursive JSON transport types and checked decoder.
Decoder output enters as `object`, then is reconstructed as validated JSON.
Duplicate keys, non-finite values, unsupported Python values and excessive
nesting reject. Inspection metadata is immutable JSON data, not arbitrary Python
objects; manifest serialization has explicit typed field ownership.

`conversion/registry.py` owns exact directed implementation edges, their writer
kinds, and operational patch policies. Each writer admits its edge through
`require_route()`. Historical version writers are supported conversion behavior;
they are distinct from compatibility wrappers.

`conversion/document.py`, `errors.py`, `schema.py` and `curves.py` own checked
mutable access, migration failures, shared schema operations and channel-aware
curve mathematics respectively. Route writers consume these owners directly;
shared functionality is not imported from a particular migration implementation.
`semantic.py` builds typed semantic records before source feature classification.

`conversion/qualification_evidence.json` contains the finite executed evidence
inventory, fixture identities, provenance and SHA-256 values. Its loader rejects
unknown fields, invalid paths/features, incomplete evidence and unsupported
certification claims. Records are immutable and the registry never derives a
composed qualification from constituent edges.

`QualificationService` is the qualification policy owner. Planner, skeleton
converter, executor, atlas converter and asset-set converter consume it.
`ConversionResult.qualification` and `AssetSetResult.qualification` expose the
same immutable `QualificationResult` used by planning. CLI JSON serializes it
under the top-level `qualification` field. `None` means admission failed before
a qualification result was available; it never denotes success.

Default execution requires semantic qualification. Explicit experimental
structural execution never asserts qualification. Skeleton execution captures
source bytes once. Asset-set qualification uses the staged source snapshot and
selected path; dependencies are reinspected at every stage and complete outputs
are published atomically. The known 3.8.75 export-risk policy remains independent.

Runtime and visual verification are separate evidence categories. Structural
inspection, schema conversion, numerical samples and engineering qualification
do not establish runtime or visual certification. The restricted support matrix
and current release evidence are in [B2_REPORT.md](B2_REPORT.md).

All production modules and the independent numerical test reader are checked
with strict mypy plus explicit/implicit `Any` rejection. No type suppressions or
unchecked casts are retained. There are no compatibility forwarders for removed
APIs or modules.


## B3 canonical owners (0.2)

- `source.py`: bounded folders/ZIPs/explicit selections and canonical member paths.
  Selection limits apply to selected files; unrelated siblings are not scanned.
- `detection.py` and `versions.py`: one typed JSON skeleton recognition operation
  and version syntax/family authority. Numeric/alternate version fields are not
  coerced into an export version.
- `parsers.py`: sole atlas grammar and region/page ownership, including indexed
  regions. B2 consumes its ownership records directly, without a second scan.
- `bundle_models.py`: immutable/slotted request, report, target and operation
  contracts. Operational state is typed; JSON is produced only at serialization.
- `progress.py`: one typed phase/event vocabulary shared by B2 and B3, with
  cooperative thread-safe cancellation.
- `bundle.py`: B1/B2 orchestration and selected-bundle transactions. Qualification
  still belongs to B2.
- `AssetSetConverter`: validates each staged atlas geometry schema against the
  exact Spine version read from its paired skeleton before migration and after
  every route hop. Generic B1 atlas parsing alone is not runtime compatibility.
- `packaging.py`: package construction, measured texture dependencies, deterministic
  archives, final validation and publication receipts.
- `atomic_io.py`: shared staging/path checks and native exclusive file/directory
  publication. CLI and bundle workflows use this owner; replacement is unsupported.
- `texture.py`: configured, streaming PNG structural validation. Image bytes are
  immutable artifacts, not rendered approximations.
- `binary.py`: exact registered codec evidence, typed capability features/errors
  and independent decode/encode operations. Capability records cannot be forged
  into a different version or wider qualification through codec construction.

Retired `registry.py`, root `errors.py`, and `protocols.py` have no forwarders.
`conversion/registry.py` is the only migration graph. Recognition does not expose
placeholder family-level reader/writer capability fields. Fixed binary/PNG/ZIP
wire constants are explicitly distinct from configured operational limits.

Every new public contract is checked by `tests/b3_contracts.py`. Installed clients
receive PEP 561 type information. There are no `Any` suppressions or missing-import
silencers. Checked FFI/unpack narrowing is limited to native integer/float formats.

## Desktop conversion composition (B5-A partial)

`desktop.services.DesktopServices` is the typed composition boundary for desktop
inspection and conversion calls. It delegates bundle transactions to
`BundleService`, skeleton parsing and migration to `SkeletonConverter`, atlas
parsing and migration to `AtlasConverter`, and standalone file publication to
the exclusive atomic writer. It does not own a second migration graph or infer
binary conversion qualification from runtime recognition. Capability records
carry the backend's immutable `QualificationResult`; experimental conversion is
an explicit operation argument.

The Qt window submits finite inspection and conversion request variants to the
shared `JobController`. Worker results carry operation-specific inspection or
conversion records. Atlas patch selection is explicit because the atlas format
does not independently identify an exact source patch. Bundle ambiguity choices
come from typed backend diagnostic context and are reinspected with
`DependencyMappings`.

Standalone skeleton and atlas bytes are validated before the shared exclusive
atomic publisher runs. Its optional `before_publish` callback is a cooperative
cancellation checkpoint used by desktop requests. A completed atomic
publication is reported as success even if a later cancellation request arrives.
The controller rejects duplicate normalized destinations, limits accepted jobs
to 12, uses at most three worker threads, retains the latest 40 typed terminal
records and emits cleanup completion after releasing worker ownership. Each job
owns the thread-safe cancellation token passed into cooperative backend
operations. Window close rejects new submissions, requests cancellation and is
deferred through Qt signals rather than synchronously waiting in `closeEvent`.

B5-A acceptance has 28 Qt integration tests, 553 total Python tests, and a fresh
installed-wheel GUI workflow smoke for all three converters. Native Cocoa
screenshots and the retained offscreen renders are stored under
`docs/evidence/B5_A/` with their provenance distinguished. Cancellation is
observed after inspection and qualification; stale completions do not replace a
new source selection. See `B5_A_REPORT.md` for the remaining exhaustive
cross-variant source/fault and publication-race cases and the release decision.

## Desktop Spine Viewer (B5-B partial)

`desktop.viewer_page.SpineViewerPage` embeds the existing B4 viewer build in a
Qt WebEngine view. `ViewerService` remains the only source/dependency admission
owner; `RuntimeRegistry` selects the official runtime from the inspected export
version; and `ViewerServer` retains its loopback capability URL, token,
Host/Origin checks and immutable asset snapshot. A loaded HTML document is not
treated as a loaded skeleton: native controls wait for B4 runtime state. Native
commands use the existing `ViewerRequest` protocol through the B4 bridge and are
serialized and correlated by session and request IDs. Browser payloads pass a
recursive JSON validation boundary before entering Qt domain code.

The desktop owns an off-record WebEngine profile, locked local-only page, local
asset server and session lifecycle. Replacing a single viewer session sends B4
DISPOSE and waits for its reply before serving the next snapshot. The existing
B4 comparison host owns two-runtime capture and image/pose comparison. Runtime
admission and B3 conversion qualification remain separate. The built B4 frontend,
including the five official runtime adapters, is packaged with the Python wheel
under `viewer/web`. Current implementation and acceptance gaps are in
[`B5_B_REPORT.md`](B5_B_REPORT.md).

Desktop resources are resolved by the typed
`desktop.resources.ApplicationResources` locator. The macOS arm64 PyInstaller
configuration is `fnx_spine_forge.spec`; its acceptance gaps are tracked in
[`B5_C_REPORT.md`](B5_C_REPORT.md).

## Desktop converter version state (B6-A)

Each converter keeps detected source evidence in its inspection result and the
selected destination version in independent window state. A converter refresh
never repopulates destination candidates. Candidate rows are projected from
backend `TargetInspection`, `ConversionCapability`, and atlas route/capability
records; route registration, experimental authorization and qualification
remain distinct. Conversion jobs carry the exact selected target and the
backend validates output using that target. Replacing a source clears the old
target and source-bound authorizations, then requires selection from the new
inspection result. Standalone atlases remain inspectable without patch evidence;
the atlas candidate view explains that exact source evidence is needed before
qualification or conversion.

Bundle dependency mappings resolve canonical members of the inspected folder or
ZIP. Native external-file location cannot create a valid mapping under this
contract; external texture import requires an explicit backend-owned source
selection/mapping extension and must not be simulated in the UI.
