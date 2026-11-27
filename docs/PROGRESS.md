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
- [ ] 7. Detection, unit guess
- [ ] 8. Adjustment; exporters with layer templates and per-part files; report and compare SVG; `inspect`, `fit`, `new`
- [ ] 9. Corner styles, matchers, auto; kerf; checks; part chunks and spatial indexes
- [ ] 10. Blind housings, captive nuts, `slotfit coupon`
- [ ] 11. Project files: save and load, `--project`, manual tags, corner overrides
- [ ] 12. GUI
- [ ] 13. Online mode; Dockerfile
- [ ] 14. Finish: README, CHANGELOG, version 0.1.0, tag v0.1.0

## Next

Milestone 7: detection (measures, clustering, groups, the seven detectors, position links, confidence, mates, ids and
keys) and the unit guess. Tests: Detection, Unit guess, Samples (detection part), detection in Messiness and Hand-drawn,
the corpus runner with the two samples. Pending at a later milestone: the viewer-SVG assertion of the hostile test (M8,
when render exists); the full counting-stub test of the STEP pass through the pipeline stage cache (M8).

## Half-finished

Nothing.
