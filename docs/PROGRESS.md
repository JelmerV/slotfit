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
- [ ] 11. Project files: save and load, `--project`, manual tags, corner overrides
- [ ] 12. GUI
- [ ] 13. Online mode; Dockerfile
- [ ] 14. Finish: README, CHANGELOG, version 0.1.0, tag v0.1.0

## Next

Milestone 11: project files — save and load (`slotfit: 1` format key, `source.sha256` warning on another file),
`--project` (exists), manual tags (§5.5: `manual` entries by edge keys create features with source manual), corner
overrides (exist: `corners` by corner key, applied in `corners.plan_part`). Tests: Project files (a saved project loads
back equal; feature overrides, manual tags and corner overrides apply by key after the design is moved by (100, 50) mm; a
key that no longer matches is reported; another `source.sha256` warns; a file without `slotfit: 1` exits 2).

Where things are: M9 `corners/`, `kerf.py`, `check.py`, chunk + stage cache in `pipeline.py`; M10 `adjust/blind.py`
(blind conversion in the chunk), `blind_depths`/`own_group` in `adjust/__init__.py`, nut re-cut in
`adjust/moves.captive_nut_moves`, `coupon.py` + `slotfit coupon`.

## Half-finished

Nothing.
