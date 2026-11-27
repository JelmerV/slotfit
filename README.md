# slotfit

Re-fit downloaded flat-pack designs to the sheet you actually have.

slotfit opens a design for a laser or a CNC router — DXF, SVG, PDF, LightBurn, STEP/IGES, and with optional programs
CorelDRAW, EPS, WMF/EMF and DWG, even a traced or hand-drawn drawing — cleans it up, finds the slots, mortises, tabs,
finger joints and captive nuts that depend on the material thickness, and re-fits them to your thickness, fit and
machine. For routers it adds corner reliefs that stay small (a corner allowance) and, where the joint allows, hidden
under the mating part. Four built-in templates make a finger box, a tray, an egg-crate or a tab-and-slot box from a
few fields.

![The box sample re-fitted for 4 mm on a router](docs/img/screenshots/4-router.png)

## Install

slotfit needs Python 3.13 or newer and [uv](https://docs.astral.sh/uv/) — nothing else.

```bash
uv tool install git+https://github.com/jelmerstt/slotfit           # the `slotfit` command
uv tool install "slotfit[step] @ git+https://github.com/jelmerstt/slotfit"   # with STEP/IGES import (OpenCASCADE)
```

From a checkout: `uv sync` (add `--extra step` for STEP/IGES), then `uv run slotfit`.

### Windows

No Docker and no Python install needed: uv fetches Python itself. In PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"   # uv; then open a new window
uv tool install "slotfit[step] @ git+https://github.com/jelmerstt/slotfit"
slotfit                                    # opens the page in your browser; Ctrl+C in the window stops it
```

- The `git+https` install needs [Git for Windows](https://git-scm.com/download/win); it asks you to sign in to GitHub
  when the repository is private. Without Git: download the repository as a ZIP, unpack it, and run
  `uv tool install ".[step]"` in that folder.
- `slotfit` not found afterwards? Run `uv tool update-shell` and open a new window.
- `uv tool upgrade slotfit` updates it.
- Inkscape, Ghostscript and LibreDWG are optional, as below. slotfit also looks in their usual folders under Program
  Files; elsewhere, set `SLOTFIT_INKSCAPE` (for example `C:\Program Files\Inkscape\bin\inkscape.com`) and
  `SLOTFIT_GHOSTSCRIPT` (`gswin64c.exe`).

CI runs the test suite and the quickstart's commands on Windows.

### Optional converter programs

These formats are read through a program on your computer, run in a sandbox (a clean environment, a temporary home
folder, a time limit). `slotfit formats` lists every format and how it is read here.

| Format | Program |
|---|---|
| CorelDRAW (`.cdr`), WMF/EMF | Inkscape ≥ 1.0 (and Xvfb's `xvfb-run` without a display) |
| EPS, PS, Illustrator ≤ 8 | Ghostscript (`gs`) |
| DWG | LibreDWG's `dwg2dxf` |

Program paths can be set with `SLOTFIT_INKSCAPE`, `SLOTFIT_GHOSTSCRIPT` and `SLOTFIT_DWG2DXF`, the time limit with
`SLOTFIT_CONVERT_TIMEOUT` (seconds). A project file can never choose a program.

## Quickstart

### In the browser

```bash
slotfit                 # opens the page; or: slotfit box.svg
```

Open a file (or a sample, or *New from template*), then:

1. **② Design thickness** shows what slotfit measured (type it if it guessed wrong).
2. **③ Your sheet**: the thickness you measured, the fit, and whether the outer or inner size is kept.
3. **④ Machine**: laser, router or none; for routers the cutter, the corner style and the allowance.
4. **Export** writes the design, a report, a comparison drawing and the project file next to your design.

Every edit redraws the result. Hover a feature for its sizes, click it to change it (switch it off, anchor, own
clearance, corners, Blind for routers, position link, screw size), use ✎ tag mode to add a feature detection missed or
to mark a corner, and read the Problems list before cutting.

| | |
|---|---|
| ![Empty page](docs/img/screenshots/1-empty.png) | ![The box sample](docs/img/screenshots/2-box-sample-opened.png) |
| ![Thickness 4 mm](docs/img/screenshots/3-thickness-4.png) | ![A feature selected, with its tooltip](docs/img/screenshots/5-selected-feature-tooltip.png) |
| ![Export](docs/img/screenshots/6-export-dialog.png) | ![A tab box from the template](docs/img/screenshots/7-template-tab-box.png) |

### On the command line

```bash
slotfit inspect box.svg                                  # what slotfit finds: repairs, parts, thickness, features
slotfit fit box.svg --thickness 4 -o out/                # re-fit for 4 mm (laser, snug fit)
slotfit fit box.svg --thickness 6 --process router --tool 6 --corners auto -o out/
slotfit fit box.svg --project box.slotfit.yaml -o out/   # repeat a saved conversion (batch runs)
slotfit new tab_box --size 200x150x100 --thickness 4 --set fastening=M3 -o tab-box.svg
slotfit coupon --thickness 4 --process router --tool 6 -o coupon.svg   # a test set to find your fit
slotfit formats
```

`fit` writes `<stem>-<target>mm.<ext>`, `<stem>-<target>mm.report.md`, `<stem>-<target>mm.compare.svg` and
`<stem>.slotfit.yaml` (add `--per-part` for one file per part). It never overwrites its input and exits 0 on success,
1 when the result has errors (files are still written; `--force` exits 0), 2 on bad usage, an unreadable file or
invalid settings. The same run twice gives byte-identical files, and the GUI's Export gives the same files as `fit`
for the same project.

Quick recipes:

| You have | Set |
|---|---|
| a 3 mm laser box, and 4 mm MDF | thickness 4 (measured), fit snug, done |
| the same box, on a router with a 6 mm cutter | process router, tool 6, corners auto; check the problems for slots narrower than 6.1 mm |
| an egg-crate shelf in 18 mm plywood | thickness as measured (often 17.6), fit slip, corners auto (hidden T-bones) |
| a box that must hold a 200 mm object | keep inner size |
| a router job with clean faces | select the mortises → Blind; the tabs shorten themselves |
| no idea which fit | `slotfit coupon` first; cut, try, type the clearance that felt right |

How each choice works is explained, with diagrams, in [docs/CHOICES.md](docs/CHOICES.md).

## Running it for others

`slotfit serve --public` is the online mode: uploads and downloads only, nothing written to disk by slotfit, nothing
shared between visitors, limits on upload size (`--max-upload 10` MB), design size (100 000 segments) and time per
step (`--job-timeout 10` s), at most `--max-jobs 4` jobs at once (more wait in a queue), and each session's files and
results deleted when its tab closes or after `--session-ttl 3600` s. The converter formats are not available online —
the server never starts a program. `/health` answers `ok`. Put TLS in a reverse proxy in front of it.

```bash
docker build -t slotfit .
docker run --rm -p 8080:8080 slotfit        # slotfit serve --public as a non-root user, on port 8080
```

The image is python:3.14-slim with uv, the `step` extra and the libraries its OpenCASCADE wheel needs. Behind a
TLS-intercepting proxy, pass its CA as a build secret (`--secret id=ca,src=proxy-ca.crt`) with the usual
`--build-arg HTTPS_PROXY=…`; the CA never ends up in the image. Where Docker Hub limits pulls, `--build-arg
BASE=mirror.gcr.io/library/python:3.14-slim` uses a mirror.

**One instance.** A browser tab keeps its state in the process that served its page, over a websocket, so several
instances need a proxy with sticky sessions; v1 runs one. A tab whose instance restarts shows "This session has ended
— reload to start again" — nothing was stored, so a reload starts fresh.

## Safety and privacy

- Files are read as data: SVG and other XML are parsed without entities or external references; scripts, event
  attributes, `<foreignObject>` and external links are removed (each counted in the summary); decompression and
  entity "bombs" are refused. Nothing in a file is ever fetched from the network.
- The converter programs run sandboxed, only on your own computer, never online.
- Locally, nothing is written until you Export or Save project. Online, files are processed in memory, deleted with
  the session, and never logged; logs hold no file contents or names.
- slotfit changes thickness-dependent geometry and adds reliefs; it does not check that a design is safe or sensible
  to build. Read the report and the problems list, and cut a test piece first.

## Adding real files to the test corpus

`tests/corpus/` runs every design placed there against an expectation file next to it, `<name>.expect.yaml`
(number of parts, design thickness, features per kind, optionally the drawing quality). Drop a downloaded design (with
its owner's permission) and its expectation file there — no code change needed. See
[tests/corpus/README.md](tests/corpus/README.md).

## Development

```bash
uv sync --extra step --group browser      # dev tools, STEP support, Playwright for the browser test
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

| | |
|---|---|
| [docs/SPEC.md](docs/SPEC.md) | the specification |
| [docs/CHOICES.md](docs/CHOICES.md) | every design and configuration choice, with diagrams |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | one page on how the code is organised |
| [docs/DECISIONS.md](docs/DECISIONS.md) | the details the spec left open, and how they were settled |
| [CHANGELOG.md](CHANGELOG.md) | releases |

## Licence

MIT — see [LICENSE](LICENSE).
