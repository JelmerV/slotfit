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
- [ ] 10. Blind housings, captive nuts, `slotfit coupon`
- [ ] 11. Project files: save and load, `--project`, manual tags, corner overrides
- [ ] 12. GUI
- [ ] 13. Online mode; Dockerfile
- [ ] 14. Finish: README, CHANGELOG, version 0.1.0, tag v0.1.0

## Next

Milestone 10: blind housings (§6.6: per-feature `blind`, depth default half the own sheet, the mate's tab shortened to
depth − bottom_clearance, the housing pocket with hidden T-bone reliefs, the check "mate's tab not shortened"), captive
nut extras (§6.7: screw size change from the hardware table), `slotfit coupon` (§7.7) with golden files. Tests: Blind
and nuts (blind wall mortises give mated tabs depth − 0.2; an M3 nut centre stays screw_length − 2 from the wall's outer
face with either anchor), coupon golden files.

Where things are (M9): `corners/` (styles, §4.4 matcher `match.py`, planning and relief geometry in `__init__.py`),
`kerf.py`, `check.py`, and in `pipeline.py` the chunk (`ChunkInput`, `run_chunk`, `cached_chunk`) and the stage cache
(`stage_keys`, `analyse`). `adjust()` takes a chunk runner and rolls back joints whose chunk fails.

## Half-finished

Nothing.
