# Changelog

## Unreleased

- **Windows:** a README section for running it without Docker; console output that a non-UTF-8 code page cannot show
  is replaced instead of failing; inspect reports have the same bytes on every OS; Inkscape runs without `xvfb-run`,
  Ghostscript is found as `gswin64c` and both in their usual places under Program Files; a converter timeout ends the
  whole process tree. CI runs the test suite and the quickstart's commands on Windows.
- **DXF:** numbers are written to 1e-9, so a file is byte-identical on Windows, Linux and macOS.
- **Docker:** the CA build secret is readable for apt's unprivileged user, so the full image builds behind a
  TLS-intercepting proxy, and the sources are made readable for the non-root user that runs the server.

## 0.1.0 — 2026-11-27

The first release: everything in `docs/SPEC.md` v1.

- **Import:** DXF (R12–R2018, layers, blocks, bulges, splines), SVG (units, nested transforms, cleaning of hostile
  content), PDF and PDF-based Illustrator, LightBurn, STEP/IGES flat bodies (optional `step` extra: OpenCASCADE
  topology pass in a process pool, cached per session); CorelDRAW, EPS/PS, legacy Illustrator, WMF/EMF and DWG through
  sandboxed Inkscape, Ghostscript and dwg2dxf where installed; the unit guess with one-click offers.
- **Repair:** degenerate segments, duplicates, wobbly lines, polygonised arcs, collinear pieces, angles, corner joins
  and gaps, with quality presets (precise, normal, rough, hand-drawn) and the hand-drawn offer; parts with holes and
  pockets.
- **Detection:** thickness groups from clustered measures; slots, mortises, housings, finger edges, tabs, notches and
  captive nuts; position links, mates, confidence, ids and keys; existing reliefs found and replaced by sharp corners.
- **Adjustment:** width and depth anchors, fit presets, position links, joints that adjust or roll back together,
  feature overrides by key, manual tags, blind housings that shorten their mated tabs, captive nuts that keep the screw
  length or the nut position and can change screw size.
- **Manufacturing:** dogbone, T-bone and fillet reliefs with a corner allowance, `corners: auto` placing them where the
  mating part hides them, kerf compensation, and the checks after regeneration; per-part chunks cached by digest and
  spatial indexes for 50 000-segment designs.
- **Output:** DXF and SVG with depth layers from layer-name templates, per-part files, report, comparison drawing and
  project file; the test coupon with a built-in single-stroke font.
- **Templates:** finger box, tray, egg-crate and tab box.
- **Interfaces:** the command line (`inspect`, `fit`, `new`, `coupon`, `formats`), the browser page (NiceGUI, generated
  forms, a shipped pan/zoom viewer, tag mode, the standard flow in five interactions), the online mode
  `serve --public` with limits and session isolation, and a Dockerfile.
