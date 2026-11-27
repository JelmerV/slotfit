# Progress

The milestone checklist of SPEC §15, kept current so a new session can resume from this file alone.

## Check the state

```bash
uv sync --extra step --group browser # dev tools come with the default group; browser = Playwright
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
- [x] 12. GUI
- [x] 13. Online mode; Dockerfile
- [x] 14. Finish: README, CHANGELOG, version 0.1.0, tag v0.1.0

## Next

All fourteen milestones are done (v0.1.0, tag `v0.1.0`). What remains open is listed in the final report and in
DECISIONS [M13]: the full Docker image could not be built in the build environment (deb.debian.org blocked by its
network policy; a variant without the system-library step was built and passed the standard flow).

Verification done at the end (see the final report): every CLI command of §2.1 on both samples and every template
with exit codes and byte-identical second runs (158 checks); the GUI standard flow in Playwright with screenshots;
the CI core job's commands in fresh 3.13 and 3.14 environments without extras and with Inkscape, Ghostscript and
dwg2dxf hidden from PATH (444 passed, 8 skipped for the missing programs, extra and browser group); the full
environment (452 passed, none skipped).

## Half-finished

Nothing.
