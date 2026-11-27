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
- [ ] 13. Online mode; Dockerfile
- [ ] 14. Finish: README, CHANGELOG, version 0.1.0, tag v0.1.0

## Next

Milestone 13: online mode — `slotfit serve --public` (required flag; `--host 0.0.0.0`, `--port`, `--max-upload 10` MB,
`--session-ttl 3600` s, `--max-jobs 4`, `--job-timeout 10` s), the converter formats unavailable online, uploads and
results only in the session (deleted when the tab closes or after the TTL), 100 000-segment limit, `/health` → `ok`,
privacy note, "This session has ended — reload to start again"; `HostSettings` from environment variables (§11.5);
the `Dockerfile` (python:3.14-slim, uv, the step extra and the libraries its wheel loads, non-root, `serve --public`).
Tests: Online (upload over --max-upload and a design over 100 000 segments refused with a message; two sessions never
see each other's files or results; a session's files gone after --session-ttl; a stage over --job-timeout stopped and
reported; /health answers ok) and the Docker point of §16 (start `dockerd` if `docker info` fails; build, run, pass the
standard flow through it; else the fallback of §16).

Where things are (M12): `gui/session.py` (state and actions, no NiceGUI), `gui/page.py` (the page), `gui/viewer.py` +
`viewer.js` (pan/zoom component), `files.py` (LocalFiles, SessionFiles), `slotfit gui` in `cli.py`; tests
`test_gui.py` (User simulation) and `test_gui_browser.py` (Playwright, `browser` marker).

## Half-finished

Nothing.
