# FNX Spine Forge quick-start guide

How to install and use the CLI, the Python API, and the optional desktop
tools. Desktop/viewer specifics are documented separately in
[B5_USAGE.md](./B5_USAGE.md).

## Installation

Python 3.11 or newer is required.

### From a built wheel

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install build
python -m build                                   # produces dist/*.whl
pip install dist/fnx_spine_forge-0.2.0-py3-none-any.whl
```

### Editable development install

```bash
pip install -e '.[dev]'
```

### Optional extras

```bash
pip install 'dist/fnx_spine_forge-0.2.0-py3-none-any.whl[desktop]'  # GUI (PySide6 + Pillow)
pip install 'dist/fnx_spine_forge-0.2.0-py3-none-any.whl[viewer]'   # viewer server (Pillow)
pip install -e '.[windows-release]'                                  # Windows app packaging tools
```

Installed entry points: `fnx-spine-forge` (alias `spine-forge`),
`spine-forge-viewer`, and `fnx-spine-forge-desktop`.

## CLI usage

### Inspect assets

Detects Spine versions, skeletons, atlases, textures and source risks in a
folder or ZIP:

```bash
spine-forge inspect ./assets.zip
spine-forge inspect ./assets --json      # machine-readable manifest
spine-forge inspect ./assets --strict    # warnings fail with exit code 2
```

### Versions and migration routes

```bash
spine-forge versions
spine-forge plan --from-version 3.8.75 --to-version 4.2.43
```

`plan` reports candidate routes; qualified execution additionally requires
inspected source features.

### Convert a standalone skeleton or atlas

```bash
spine-forge convert skeleton --input source.json --target 4.2.43 --output target.json
spine-forge convert atlas --input source.atlas --source-version 3.8.99 \
  --target 4.2.43 --output target.atlas
```

### Convert a complete asset set

```bash
spine-forge convert-asset-set --input ./assets --skeleton skeleton.json \
  --target 4.2.43 --output-dir ./converted \
  --experimental-structural --allow-known-source-export-risk
```

### Bundle workflow (inspect → plan → convert)

```bash
spine-forge bundle inspect assets.zip                       # what is in it
spine-forge bundle list assets.zip                          # logical bundles
spine-forge bundle plan --input assets.zip --target 4.2.43  # dry-run rehearsal
spine-forge bundle convert --input assets.zip --target 4.2.43 \
  --container zip --output converted.zip
spine-forge binary-capabilities                             # exact binary ops
```

Useful flags for `bundle convert`:

- `--container zip|folder` — required; names never choose behavior.
- `--bundle-id <id>` — repeatable; restricts conversion to selected bundles.
- `--report-output report.json` — exports the final result as a sidecar.
- `--retention all` — preserves unrelated files in the output.
- `--skeleton-format binary` — experimental 4.2.43 hierarchy codec only.

### Qualification and authorization flags

Qualified mode is the default and only executes the vetted JSON routes
(seven direct 3.8.99 routes, hierarchy/setup subset). Outside that subset:

- `--experimental-structural` — explicitly authorizes unqualified structural
  output (required for complete atlas/texture bundles).
- `--allow-known-source-export-risk` — separate authorization required for
  known-risk 3.8.75 sources.

Neither flag certifies runtime or visual fidelity.

### Exit codes and output policy

- Exit code 2 signals unsafe/invalid input, error/blocker diagnostics, or
  warnings under `--strict`.
- Output paths are never overwritten — existing destinations are rejected.
  Pick a fresh output path per run.
- ZIP/folder publication is atomic per request.

## Python API

### Inspection

```python
from fnx_spine_forge import InspectionService

manifest = InspectionService().inspect("./assets.zip")
print(manifest.to_dict())
```

Resource limits are configured through `InspectionConfig` and `SourceLimits`.

### Standalone skeleton conversion

```python
from fnx_spine_forge.conversion import SkeletonConverter

result = SkeletonConverter().convert("source.json", "4.2.43")
if result.qualification is not None:
    print(result.qualification.to_json())
```

### Bundle service

```python
from pathlib import Path
from fnx_spine_forge.bundle import BundleService
from fnx_spine_forge.bundle_models import BundleRequest, PackageContainer
from fnx_spine_forge.progress import CancellationToken

service = BundleService()
inspection = service.inspect_source(Path("assets.zip"))
request = BundleRequest(Path("assets.zip"), "4.2.43", Path("converted.zip"),
                        container=PackageContainer.ZIP)
plan = service.plan_conversion(request)
result = service.convert_bundle(request, cancellation=CancellationToken())
print(result.report.output)
```

`BundleResult.report` is an immutable `BundleReport`; call `to_dict()` only at
a JSON boundary.

## Desktop GUI and viewer

```bash
pip install -e '.[desktop]'
fnx-spine-forge-desktop
```

See [B5_USAGE.md](./B5_USAGE.md) for the bundle/skeleton/atlas converter
panels, the Spine Viewer, comparison workspace, and macOS app packaging.

## Further reading

- [architecture.md](./architecture.md) — core interfaces and contracts
- [manifest-schema.md](./manifest-schema.md) — inspection manifest schema
- [version-registry.md](./version-registry.md) — recognized version families
