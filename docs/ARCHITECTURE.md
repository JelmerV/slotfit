# Architecture

One page; SPEC §12 is the full description.

```
importers/ (dxf, svg, pdf, lightburn, step) + convert/ ─► RawDrawing ─► classify (layer rules) ─► repair/ ─► parts ─► Drawing
templates/ ─────────────────────────────────────────────────────────────────────────────────────► Drawing + Features
Drawing ─► detect/ (measures, clusters, groups, detectors, positions, mates) ─► Analysis
Analysis + Project ─► adjust/ (edge moves, joints) ─► per-part chunks: regenerate ─► corners/ ─► kerf ─► part checks
                  ─► cross-part checks ─► Result ─► exporters/ (dxf, svg) · render (viewer, compare) · report
cli ─► pipeline ◄─ gui (NiceGUI page, viewer component, forms, Files)
```

- **Core** (`geom`, `importers`, `repair`, `parts`, `detect`, `adjust`, `corners`, `kerf`, `check`, `exporters`, `render`,
  `report`, `templates`, `font`, `settings`, `pipeline`) takes and returns bytes and models; it never touches the
  filesystem and never imports NiceGUI.
- **Geometry** is lines and arcs (`geom.Line`, `geom.Arc`), held in closed `Contour`s with stable segment ids. Arcs are
  exact (centre, ends, direction) from import to export.
- **Settings** (`settings.Project`) are Pydantic models that are forms and YAML at once; `forms` renders them.
- **Registries** (importers, repairs, detectors, corners, templates, exporters) are dicts filled by the package and by
  entry points; the external converters (`convert`) are registered only through the `slotfit.importers` entry point.
- **Pipeline**: `analyse(source, project) -> Analysis`, `apply(analysis, project) -> Result`, `export(result,
  project) -> dict[str, bytes]`. `analyse` keeps each stage's output in the session cache, keyed by that stage's own
  inputs (read → repair → detect). Before detection, `corners.normalise` replaces reliefs found in the file by sharp
  corners and remembers them. `apply` turns every feature into edge moves (the only pass that crosses parts), then runs
  one chunk per part — regenerate → corners → kerf → the part's own checks — cached by a digest of its input; a chunk
  that fails rolls back its joints and the chunks run again; the checks across parts run last.
- **Spatial indexes** (`repair.graph.BoxGrid`, `PointGrid`, `NodeIndex`) serve chaining, kerf's self-intersection test
  and the checks; nothing compares all pairs.
- **Processes**: the STEP topology pass and the converters run in a process pool (one worker for the CLI); the GUI runs
  the other stages in a worker thread off the event loop. A newer edit cancels the stale run through a context
  variable (`workers.CANCEL`) checked at every stage and chunk boundary.
- **GUI**: `gui/session.py` is a tab's state and actions (no NiceGUI, tested directly); `gui/page.py` shows it with the
  generated forms and the viewer component (`gui/viewer.js`, pan/zoom, hover, click); all file access goes through
  `files.Files` (local folder or session memory).
- **Online** (`slotfit serve --public`, `gui/server.py`): the same page with `SessionFiles` (uploads and downloads
  only), the session's own caches, limits from `host.HostSettings` (upload size, segments, step timeout, jobs, TTL),
  no converter programs, and `/health`. The `Dockerfile` ships it as a non-root image.
