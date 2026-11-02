# FNX Spine Forge desktop

The desktop application is a local animation workspace for Spine artists and technical
animators. Its job is to inspect export evidence, preview eligible assets with the
official embedded runtime, and expose qualified conversion routes without guessing.

## Visual system

- **Surfaces:** window `#171a1f`, raised panels `#20242a`, fields `#1c2026`.
- **Text:** primary `#e4e7eb`, muted `#a1a9b4`, focus `#8bc4ff`.
- **Action:** qualified primary `#2768a7`; boundaries `#343b44` and `#414954`.
- **Type:** native system UI for controls and labels; runtime pose data stays in a
  readable diagnostic face. Controls use a 14 px baseline and generous hit areas.
- **Layout:** a persistent navigation rail, working canvas, contextual Inspector,
  and collapsible Problems area. The Spine viewport owns the central space; transport,
  timeline, camera, and diagnostics occupy separate groups below it.

The dark slate palette keeps the skeleton and transparency checkerboard as the visual
focus. Blue marks selection and the primary qualified action. Decoration does not
compete with the animation canvas.

## Behavioral owners

- B1 `BundleService` owns source discovery, version evidence, atlas and texture
  association, and ambiguity candidates. Qt presents those candidates and records the
  user choice; it does not implement a second scanner.
- `ViewerService` owns runtime selection, approved binary admission, image validation,
  immutable byte snapshots, and page mappings. The official Spine runtimes remain the
  only animation and rendering engines.
- `SpineViewerPage` owns the WebEngine profile, local asset server, viewer lifecycle,
  playback, camera, diagnostics, and frame capture. B4 trust policy remains in force.
- B1–B3 conversion services own source interpretation, route qualification,
  experimental authorization, output validation, and publication.

## Responsive and accessible behavior

The main Inspector collapses at narrow window widths. The viewer Inspector collapses
when the working page cannot keep both panels usable. Transport and camera actions wrap
into separate rows instead of requiring horizontal scrolling. Problems details expand
on demand and open when a converter reports a problem. Native dialogs and visible focus
styles preserve platform keyboard behavior.

## Verification

Native Cocoa captures live under `docs/evidence/B6_A/native/`. They are captured from
the running Qt widget tree at 2× device scale; WebEngine rendering tests separately
exercise real WebGL and image decoding. Product status and known acceptance gaps are in
`docs/B6_A_REPORT.md`.
