# Progress

The milestone checklist of SPEC §15, kept current so a new session can resume from this file alone.

## Check the state

```bash
uv sync --extra step                 # dev tools come with the default group
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

System programs for the environment-dependent tests: `apt-get install -y inkscape ghostscript xvfb xauth`
(LibreDWG's `dwg2dxf` is not packaged for Ubuntu; its tests skip).

## Milestones

- [x] 1. Skeleton: pyproject, uv lock, CI, LICENSE, README stub, ARCHITECTURE, DECISIONS, PROGRESS; settings models and forms
- [x] 2. geom, font, the four templates with DXF/SVG export of a plain drawing; make_samples.py and the samples
- [x] 3. DXF import, layer rules, depth layers, RawDrawing
- [x] 4. Repair with quality presets and the hand-drawn offer; part building
- [x] 5. SVG import with its cleaning
- [x] 6. PDF/AI, LightBurn, STEP/IGES with the topology pass and cache; convert module; `slotfit formats`
- [x] 7. Detection, unit guess
- [x] 8. Adjustment; exporters with layer templates and per-part files; report and compare SVG; `inspect`, `fit`, `new`
- [x] 9. Corner styles, matchers, auto; kerf; checks; part chunks and spatial indexes
- [x] 10. Blind housings, captive nuts, `slotfit coupon`
- [x] 11. Project files: save and load, `--project`, manual tags, corner overrides
- [ ] 12. GUI
- [ ] 13. Online mode; Dockerfile
- [ ] 14. Finish: README, CHANGELOG, version 0.1.0, tag v0.1.0

## Next

Milestone 12: the GUI (SPEC §9): NiceGUI page (`slotfit [gui] [FILE]`, `--port`, `--no-browser`), the server-rendered
viewer component (render.py), the settings forms (forms/), the standard flow of §9.4 in ≤ 5 interactions, export
byte-identical to CLI `fit`, Save project, tag mode, the Files interface (§10, `files.py`). Tests: GUI (User fixture:
box sample + thickness 4 → finger edges read 3.00 → 4.00; tagging adds to the list; the standard flow ≤ 5 interactions
and the same files as CLI fit; repairs, skipped features, links and problems of the messiness fixtures in the lists and
the report; one Playwright test in the optional browser group: hover tooltip, click selects the row).

Where things are: M9 `corners/`, `kerf.py`, `check.py`, chunk + stage cache in `pipeline.py`; M10 `adjust/blind.py`,
nut re-cut in `adjust/moves.captive_nut_moves`, `coupon.py`; M11 `detect/manual.py` (tags by edge key, wired in
`pipeline._detect_stage`), the sha256 warning in `pipeline.analyse`, `_unmatched_corners` in `pipeline.apply`.

## Half-finished

Nothing.
