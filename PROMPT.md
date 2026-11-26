# Build prompt

Paste the block below as the first message of a fresh session in this repository. If the session ends before the
work is done, start a new one with the short prompt at the bottom.

---

```text
Build slotfit, the application specified in this repository, completely and in this session.

Read first, in full: docs/SPEC.md (the source of truth), then docs/CHOICES.md and the diagrams in docs/img/.
Where CHOICES.md and SPEC.md differ, SPEC.md wins.

How to work:
1. Build milestones 1 to 14 of SPEC §15 in order. After each milestone: `uv run ruff check .`,
   `uv run ruff format --check .`, `uv run mypy` (strict) and `uv run pytest` all pass; tick the milestone in
   docs/PROGRESS.md; commit with the milestone number and name in the message; push if a remote is configured.
2. Do not stop at a plan, a skeleton or a partial milestone, and do not ask me questions. Where the spec leaves a
   detail open, choose the simplest option that keeps every stated rule, write one line in docs/DECISIONS.md, and
   go on. If you find a real contradiction in the spec, resolve it the same way and say so in DECISIONS.md.
3. Never make a test pass by weakening it: no skips (other than the environment skips of point 7), xfails,
   loosened tolerances or deleted assertions. If a rule of the spec cannot be met, keep the failing test, log why in
   DECISIONS.md and report it at the end.
4. Keep docs/PROGRESS.md current enough that a new session can resume from it alone: done milestones, the next
   one, any half-finished item, and the commands to check the state.
5. Do not change docs/SPEC.md, docs/CHOICES.md, docs/img/ or docs/diagrams/, except to fix a contradiction you
   logged. Replace the top-level README.md at milestone 14 as SPEC §15 says.
6. The template oracle (SPEC §13) is the main test: build the templates early (milestone 2) and use them to test
   every later milestone.
7. Install what the environment allows so the environment-dependent tests run instead of skipping:
   `uv sync --extra step`, and Inkscape, Xvfb, Ghostscript and LibreDWG's dwg2dxf from the system package manager.
   Tests marked needs_inkscape / needs_ghostscript / needs_step / needs_dwg2dxf may skip only when that program or
   extra is truly unavailable; say which ones skipped in the final report. In a cloud session: `apt-get update &&
   apt-get install -y inkscape ghostscript xvfb xauth` works; dwg2dxf is not packaged for Ubuntu, so its tests are
   expected to skip.
8. Docker: if `docker info` cannot reach a daemon, start one in the background with `dockerd`. Build both images
   (`Dockerfile` and `Dockerfile.convert`, SPEC §10) and run them with `compose.yaml` (or two `docker run`s on one
   network) to verify the online mode, including an EPS file imported through the converter worker. Then start each
   proxy preset in `deploy/` with three app instances and run the standard flow through it (SPEC §10, §16) with a
   self-signed certificate. If no Docker daemon can run here, follow the fallback of SPEC §16 and say so.

Before you say it is done, verify like a user:
- run every CLI command of SPEC §2.1 on both samples and on each template, including the exit codes and a
  second run that must be byte-identical;
- start the GUI, open the box sample in a headless browser (Playwright; Chromium is installed), do the standard
  flow of SPEC §9.4, look at the screenshots yourself, and save them in docs/img/screenshots/;
- run the test suite once as the CI core job does (SPEC §13): a fresh environment without the `step` extra and with
  Inkscape, Ghostscript and dwg2dxf hidden from `PATH`; everything passes or skips for that reason only;
- go through SPEC §16 point by point.

End with a short report: what was built, the test counts, each §16 point with its evidence, every entry added to
DECISIONS.md, and anything that is not done or not verified (for example a Docker image that could not be built
in this environment).
```

---

To continue in a new session:

```text
Continue building slotfit from docs/PROGRESS.md, following PROMPT.md and docs/SPEC.md exactly as before.
```
