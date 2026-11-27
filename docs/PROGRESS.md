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
- [ ] 14. Finish: README, CHANGELOG, version 0.1.0, tag v0.1.0

## Next

Milestone 14 (finish): README replacing the stub (what it is, install with `uv` only, the optional converter
programs, deployment incl. the one-instance paragraph and Docker, quickstart GUI and CLI, Playwright screenshots of a
sample, safety and privacy notes, how to add corpus files), `CHANGELOG.md`, version 0.1.0 in `pyproject.toml` (and
`slotfit.__version__`), git tag `v0.1.0`, screenshots in `docs/img/screenshots/`. Then the final verification of
PROMPT.md: every CLI command of §2.1 on both samples and each template with exit codes and a byte-identical second
run; the GUI standard flow in Playwright with screenshots looked at; a CI-core-like run (fresh venv without the step
extra, Inkscape/Ghostscript/dwg2dxf hidden from PATH); §16 point by point; the final report.

Docker status: see DECISIONS [M13] (deb.debian.org blocked here: full image not built; a variant without the apt step
passed the standard flow). To retry: `nohup dockerd &`, then `docker build --network host --secret
id=ca,src=/root/.ccr/ca-bundle.crt --build-arg HTTPS_PROXY=$HTTPS_PROXY --build-arg
BASE=mirror.gcr.io/library/python:3.14-slim -t slotfit .`

Where things are (M13): `host.py` (HostSettings), `gui/server.py` (serve, /health, public config), `Dockerfile`,
`.dockerignore`; tests `test_online.py`.

## Half-finished

Nothing.
