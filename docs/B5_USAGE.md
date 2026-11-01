# Desktop converter usage

Install the desktop dependencies and launch the existing application:

```sh
python -m pip install -e '.[desktop]'
fnx-spine-forge-desktop
```

Choose a converter from the left navigation. Use **Open file…**, **Open folder…**, or drop a supported source onto the intake panel. Inspection and qualification run in background workers.

## Bundle converter

Open a project folder or ZIP. Review each logical bundle and its atlas/texture dependencies. When the backend reports ambiguity, select one of its listed candidates; the application reinspects with that explicit mapping. Conversion stays disabled while required dependencies remain unresolved. Choose target version, ZIP or folder output, destination and any required experimental/source-risk authorizations, then select **Convert**.

## Skeleton converter

Open `.json` or `.skel`. Select a backend-admitted target and output format. The destination must use `.json` for JSON or `.skel` for binary. Qualified Powerup 4.2.22 binary output is written by the registered binary codec and reopened for validation before publication. Existing destinations are rejected.

## Atlas converter

Open an `.atlas` file independently. Atlas files do not reliably encode the exact source patch, so choose the patch exported by Spine in **Source patch**, then choose an available target. Select a destination and required experimental authorization, then convert. The output is reparsed before publication; image files are not repacked.

## Jobs, validation and limitations

Use **Cancel** to request cancellation at the next safe checkpoint. The UI does not claim interruption during a noninterruptible backend call. **Validate** reparses output in a worker. **Open output location** opens the containing directory. Failures appear in the Problems panel.

The three converter workflows are integrated. The current acceptance state and remaining release limitation are recorded in `docs/B5_A_REPORT.md`. Screenshots under `docs/evidence/B5_A/offscreen/` are offscreen Qt renders; captures under `docs/evidence/B5_A/native/` are native Cocoa screenshots from the installed-wheel review.
