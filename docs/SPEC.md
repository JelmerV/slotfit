# slotfit — Specification

> **Status:** draft 8 (2026-11-26), complete and ready to build. MIT licence.
>
> **Illustrated:** [CHOICES.md](CHOICES.md) explains every design and configuration choice with diagrams (`img/`,
> drawn by `diagrams/make_diagrams.py` from the same formulas as this spec). Where this spec and CHOICES.md differ,
> this spec wins.
>
> **How to read it.** Every behaviour, setting and default is stated here. Where something is still left open, the
> builder decides, keeps it simple, and logs the decision as one line in `docs/DECISIONS.md` — never stops to ask.

## 0. In one paragraph

You download a flat-pack design (a box, a lamp, an egg-crate shelf) as a DXF, SVG, PDF, CorelDRAW, STEP or other
common design file — or draw one by hand. It was drawn for 3 mm plywood
and you have 4 mm MDF, a laser that burns 0.15 mm, or a CNC router with a 6 mm cutter that cannot cut sharp inside
corners. slotfit opens the file, **cleans it up**, **finds every slot, mortise, tab, finger joint and captive-nut slot
that depends on the material thickness**, shows them **highlighted in a viewer**, and lets you **set the thickness, the
fit, which edge stays put and the corner relief for a router** in one short form, with the result redrawn as you type.
Then it writes a clean DXF or SVG. Without a file, four built-in templates make a box, a tray with dividers, an
egg-crate or a tab-and-slot box from a handful of fields.

```
DXF, SVG, PDF, CDR, STEP, … ──► import ──► repair ──► parts ──► detect ──► thickness groups ──► adjust ──► corners ──► kerf ──► check ──► DXF / SVG
template ─────────────────────────────────────────────── (features known exactly) ─┘
```

## 1. Goals and non-goals

### 1.1 Goals
1. **Open what people download, and make it sound.** DXF, SVG, PDF/AI, HPGL, LightBurn, STEP/IGES (flat bodies),
   and through a converter CorelDRAW, EPS, WMF/EMF and DWG (§4.1). Disjoint lines, gaps, double lines, splines,
   blocks, odd units, shared edges and even traced or hand-drawn wobbly lines become straight, closed parts (§4.2), and
   every repair is listed, never silent.
2. **Find what depends on the thickness, without being told.** Estimate the design thickness and find the features
   that use it — their size and, where it follows the thickness, their position — with a confidence per feature. The
   user confirms; tagging by hand is a safety net, not the workflow.
3. **One small form.** Target thickness, fit, anchor, process (laser / router / none) with tool diameter and corner
   handling. Sensible defaults: most files need one number changed.
4. **See it.** Every feature highlighted by kind, the original as a ghost, problems pointed at on the drawing.
5. **Router-smart corners.** Reliefs that are as small as the joint allows (corner allowance, §7.4) and placed where
   the mating part hides them (§7.5), including invisible reliefs in blind housings.
6. **Robust output.** Valid closed contours, true arcs where possible, depths on layers, deterministic files, and a
   check that refuses to call a result good when a slot became narrower than the cutter, two features collided or the
   two sides of a joint no longer match (§7.8).
7. **Small and extendable.** New feature kinds, corner styles, templates, importers and exporters plug in through
   registries with their own settings models, so the form grows without new UI code — and without growing the
   default form (§1.3).
8. **Local first, online-ready.** Runs as a local single-page app; built so a public instance is a deployment, not a
   rewrite (§10).

### 1.2 Non-goals (v1)
- CAM, toolpaths, G-code, nesting. slotfit writes layers a CAM program can map, including per-part files (§8.3).
- A CAD editor. slotfit does not draw new shapes, except reliefs, templates and test coupons.
- Reconstructing the 3D assembly. Features are understood per part, in 2D, with mates found where the evidence is
  unambiguous (§5.7).
- Sizes that depend on the thickness without any joint (a loose divider that just spans a box): not adjusted, because
  nothing in a 2D file says so. Templates avoid them (§4.6).
- Turning a whole design from through-cut to blind joinery automatically. Blind housings are per feature, opt-in
  (§6.6).
- Curved slot walls, dovetails, angled fingers, living hinges, output units other than mm.
- Raster images (PNG, JPG, BMP): refused with "trace it to vectors first". Mesh formats (STL, 3MF, OBJ): later.
- Parsing CorelDRAW or DWG files natively (both are closed formats): they go through an external converter (§4.1.7).
- Writing 3D files: STEP and IGES are input only.

### 1.3 Keeping it simple (a rule, not a wish)
- The default form shows at most **eight fields** for a single-thickness file: thickness, fit, depth anchor ("Keep
  outer / inner size"), process, tool diameter, corners, corner allowance, kerf. Tool, corners and allowance show for
  routers only, kerf for lasers only. Step ① File adds one: **Drawing quality** (§4.2). Everything else is under
  Advanced, in a feature's own override form, or in the project file.
- A template shows at most **six fields** (a size of L × W × H is one field); the rest are Advanced.
- A new setting, template or feature kind is added only when a common file or use case cannot be handled without it.
  "Another tool has it" is not a reason on its own.

## 2. Users, flows and the command line

The user: a maker with a laser cutter or a hobby/workshop CNC router who downloads designs and wants them to fit
their stock. Not a CAD user. Also a workshop that batch-converts a library of designs, and, later, anyone on the web.

- **Flow G, the GUI (primary):** `slotfit` (or `slotfit design.svg`) opens the browser on a local page. Drop a file,
  read the summary, check the highlighted features, change the thickness, export.
- **Flow T, template:** in the GUI, *New from template*; or `slotfit new finger_box --size 200x150x100 --thickness 4
  -o box.svg`.
- **Flow I, inspect:** `slotfit inspect design.dxf` prints the repairs, parts, thickness estimate and features.
- **Flow F, fit:** `slotfit fit design.svg --thickness 4 --process router --tool 6 -o out/`.
- **Flow C, coupon:** `slotfit coupon --thickness 4 --process router --tool 6 -o coupon.svg` (§7.7).

### 2.1 Command reference

| Command | Arguments and options |
|---|---|
| `slotfit [gui] [FILE]` | opens the GUI, optionally with a design or a `.slotfit.yaml`; `--port 8080`, `--no-browser` |
| `slotfit serve --public` | the online mode (§10; `--public` is required); `--host 0.0.0.0`, `--port 8080`, `--max-upload 10` [MB], `--session-ttl 3600` [s], `--max-jobs 4`, `--job-timeout 10` [s], `--convert-url URL` (the converter worker; without it the converter formats are unavailable) |
| `slotfit convert-worker` | the converter worker (§4.1.7); `--host 127.0.0.1`, `--port 8081`, `--max-upload 10` [MB], `--max-jobs 2`, `--timeout 60` [s] |
| `slotfit formats` | lists every format of §4.1 with its suffixes and how it is read here: built in, a program on this computer (path and version), the converter worker, or unavailable (what to install) |
| `slotfit inspect FILE` | `--project P`, `--quality Q`, `--page N`, `-o DIR` (default `.`): prints the summary and writes `<stem>.report.md` and `<stem>.report.svg` (the viewer's drawing, §9.3) |
| `slotfit fit FILE` | `--project P`; `--quality precise\|normal\|rough\|hand_drawn`; `--page N` (PDF); `--thickness T` (target of every group); `--group NAME=T` (repeatable, per group); `--design T` (skip detection, one group at T); `--fit press\|snug\|slip\|loose\|<number>` (a number is a custom clearance); `--anchor outside\|inside`; `--process laser\|router\|none`; `--tool D`; `--corners auto\|dogbone\|tbone\|none`; `--allowance U`; `--kerf K`; `--format same\|dxf\|svg\|part-dxf`; `--layers cam\|simple`; `--force`; `-o DIR` (required) |
| `slotfit new TEMPLATE` | `TEMPLATE` is `finger_box`, `tray`, `egg_crate` or `tab_box`; `--size LxWxH`, `--thickness T`, `--inside` (sizes are inside sizes), `--set key=value` (repeatable, any template field), `--format svg\|dxf`, `-o FILE` (required) |
| `slotfit coupon` | `--thickness T` (required), `--process`, `--tool`, `--corners`, `--material`, `--format svg\|dxf`, `-o FILE` (required) |

- `FILE` may be any format of §4.1; the suffix (and for `.ai` the content) picks the importer.
- `--convert-url URL` (or the environment variable `SLOTFIT_CONVERT_URL`, §11.5), accepted by `gui`, `serve`, `formats`,
  `inspect` and `fit`: converter formats are converted by a converter worker (§4.1.7) instead of programs on this
  computer.
- Command-line options override the project file, which overrides defaults. The CLI reads a project file only through
  `--project`; the GUI opened with a `.slotfit.yaml` reads `source.file` from the same folder.
- `--format same` writes the input's format when it is DXF or SVG, otherwise DXF; a template's `same` is SVG. `new` and
  `coupon` take their format from the suffix of `-o` unless `--format` is given.
- **Exit codes:** 0 success; 1 the result has errors (§7.8) and `--force` was not given — files are still written,
  marked as having errors; 2 bad usage, unreadable input or invalid settings (message names the file and field).
- **Output names** (`fit`): `<stem>-<target>mm.<ext>` with the first group's target (`%g`), plus
  `<stem>-<target>mm.report.md`, `<stem>-<target>mm.compare.svg` and `<stem>.slotfit.yaml`. `part-dxf` writes a folder
  `<stem>-<target>mm/` with `P1.dxf`, `P2.dxf`, …. Existing outputs are overwritten; the input file never is (an output
  path equal to the input is an error, exit 2).

## 3. Conventions (fixed)

- **Millimetres inside and out.** Input units are converted on import (§4.1); output is always mm (DXF `$INSUNITS` 4).
- Python ≥ 3.13 (`requires-python = ">=3.13"`); develop, CI and Docker on 3.14 (`.python-version` 3.14; CI also
  runs the tests on 3.13; ruff `target-version` and mypy `python_version` are 3.13, so the code stays valid on the
  floor). uv + hatchling, `src/` layout, Pydantic v2 for every config and result model, pytest, ruff (128 columns),
  strict mypy, GitHub Actions.
- Runtime dependencies: `ezdxf`, `shapely` (≥ 2), `pydantic` (≥ 2.11), `pyyaml`, `svgelements`, `pdfminer.six`,
  `defusedxml`, `nicegui`. Optional extra `step`: `cadquery-ocp` (the OpenCASCADE kernel, for STEP/IGES). External
  programs, optional and never needed to install or run slotfit: Inkscape ≥ 1.0 (CorelDRAW, WMF/EMF; with Xvfb's
  `xvfb-run` when no display is set), Ghostscript (EPS/PS, old AI) and LibreDWG's `dwg2dxf` (DWG). Only the `convert`
  module runs them, sandboxed, on this computer or in a separate converter worker (§4.1.7).
  Dev: `pytest`, `hypothesis`, `mypy`, `ruff`, `types-PyYAML`; an optional `browser` group with `playwright`. No other
  runtime dependency without a line in `docs/DECISIONS.md`. All are permissively licensed or run as separate programs.
- Every user setting is a Pydantic model that is both a valid form (scalar fields, nested models, lists of models,
  enums as `Literal`s, all with defaults; **no dicts, unions or `None`** — sentinels instead, e.g. `0` = auto,
  `"group"` = follow the group) **and** pleasant YAML by hand. Units in `[brackets]` in field descriptions.
  `extra="forbid"` everywhere; errors read `file: field: message`.
- Geometry is **lines and arcs** (`Segment = Line | Arc` internally; the union rule is for settings only). Splines and
  Béziers are flattened on import and arcs are re-fitted where they fit (§4.2).
- A contour carries a **depth**: `through` (default) or a pocket depth in mm.
- Coordinates: X right, Y up, as in DXF. SVG's Y-down is flipped on import and back on export.
- **Deterministic**: the same file and settings give byte-identical output and the same ids and keys. Numbers are
  written with 4 decimals in SVG; DXF uses ezdxf's fixed-metadata option (no timestamps or GUIDs).
- **Nothing silent.** A repair, a skipped feature, an ambiguity or an out-of-range result is a message with a severity
  and a location the viewer can zoom to. Errors name the file, part and feature.
- Tolerances a user may need to change live in one settings model (§11.2). Every other number in this spec is a
  named constant in the module that uses it; no unnamed numbers in code.

## 4. Sources: files and templates

### 4.1 Formats

An `Importer` protocol, registered by file suffix (and for `.ai` by content), returns a `RawDrawing`: a flat list of
segments with their source entity, layer, colour, stroke/fill, a kind hint, a depth hint and (3D formats) a body, plus
units, pass-through entities, bodies and warnings. Everything after import is the same for every format.

| Format | Suffixes | How | Needs |
|---|---|---|---|
| DXF | `.dxf` | native (§4.1.1) | ezdxf |
| SVG | `.svg`, `.svgz` | native (§4.1.2) | svgelements |
| PDF, and Illustrator files saved PDF-compatible (the default since CS) | `.pdf`, `.ai` | native: vector paths (§4.1.3) | pdfminer.six |
| HPGL / PLT (cutter and plotter files) | `.plt`, `.hpgl`, `.hpg` | native (§4.1.4) | — |
| LightBurn | `.lbrn`, `.lbrn2` | native, XML (§4.1.5) | defusedxml |
| STEP, IGES — 3D, flat bodies | `.step`, `.stp`, `.iges`, `.igs` | native (§4.1.6) | extra `step` |
| CorelDRAW, WMF, EMF | `.cdr`, `.wmf`, `.emf` | converter → SVG (§4.1.7) | Inkscape (and Xvfb when there is no display), or a converter worker |
| EPS, PostScript, old Illustrator (not PDF-based) | `.eps`, `.ps`, `.ai` | converter → PDF, then §4.1.3 | Ghostscript, or a converter worker |
| DWG | `.dwg` | converter → DXF | `dwg2dxf`, or a converter worker |

A format whose extra or converter is missing still appears in Open and in `slotfit formats`; choosing it says in one
line what to install, or that a converter worker can do it (`--convert-url`) — never a crash. Raster images are
refused (§1.2). An `.ai` file starting with `%PDF` is read as PDF, otherwise converted.

**Nothing outside the file.** An importer reads only the bytes it is given, in every mode. It never follows a
reference to another file or to a URL: SVG `href`s and CSS `url()`, DXF external references and IMAGE files, PDF links
and external streams. Such references are dropped, or kept as inert pass-through, and counted in the summary.
XML-based formats (SVG, LightBurn) are parsed with defusedxml (§4.1.2).

#### 4.1.1 DXF

- LINE, ARC, CIRCLE, LWPOLYLINE (with bulges), POLYLINE (2D), SPLINE, ELLIPSE, INSERT (exploded with its transform,
  nested blocks included, mirrored inserts flip arc direction); POINT ignored.
- TEXT, MTEXT, DIMENSION, HATCH, LEADER, IMAGE: **pass-through** entities (copied to the output untouched, shown greyed
  in the viewer), never cut geometry.
- Units from `$INSUNITS`: inches, feet, mm, cm and m are converted to mm; unitless (0) is read as mm and checked by the
  unit guess; any other unit is an error naming it.
- Paper-space content is ignored with a warning; only model space is read.

#### 4.1.2 SVG

- svgelements resolves transforms, `<use>`, viewBox and CSS units.
- path, line, polyline, polygon, rect (rounded too), circle, ellipse; groups flattened with their transforms; Inkscape
  layer names (`inkscape:label` on `inkscape:groupmode="layer"` groups) read as layer names, else the nearest group
  `id`.
- Units: user units → mm from `width`/`height` in mm, cm, in or pt against the viewBox; without them, px at 96 per inch
  (CSS). The unit guess flags 72 dpi and 90 dpi files.
- A shape with a stroke is cut geometry; a shape with only a fill is an **engrave** hint (pass-through); `<text>` and
  `<image>` are pass-through. Hidden elements (`display:none`, `visibility:hidden`) are ignored with a warning.
- **Cleaned before parsing**, in every mode, the same code locally and online. svgelements receives only the cleaned
  tree, serialised again, never the original bytes:
  - `.svgz` is decompressed as a stream and refused beyond 100 MB, so a small file cannot unpack into gigabytes.
  - The XML is parsed with defusedxml. A document type that declares entities (billion laughs, quadratic blow-up), or
    any external entity, is refused with "this SVG declares XML entities; save it again as plain SVG".
  - `<script>`, `<foreignObject>`, event attributes (`on…`) and `@import` rules in `<style>` are removed.
  - Every `href` / `xlink:href` must be a reference within the document (`#id`), or a `data:` URI on an `<image>`. An
    `<image>` or `<use>` with any other reference is removed; on any other element only the attribute goes. A CSS
    `url(…)` that does not start with `#` is removed.
  - Each kind of removal is counted in the summary ("2 external references ignored, 1 script removed").
- The viewer draws pass-through text from the model, escaped, and a pass-through image only as its outline box. It
  never inserts markup from a file into the page.

#### 4.1.3 PDF and PDF-based Illustrator

- One page: `import.page` (default 1; `--page`); the summary says how many pages there are, and the GUI shows a page
  picker when there is more than one.
- Coordinates in points → mm (× 25.4 / 72); PDF's Y is already up.
- Paths (lines, cubic Béziers flattened by `curve_tolerance` and re-fitted, rectangles, close-path) with a stroke are
  cut geometry; fill-only paths are engrave hints. Layer names come from optional content groups (PDF layers) when the
  file has them, else from the stroke colour (`#rrggbb`), so colour rules (§4.1.8) work.
- Text and images are not imported; the summary counts them ("12 text items not imported"). Clipping paths are ignored.

#### 4.1.4 HPGL / PLT

- Commands `IN`, `SP`, `PU`, `PD`, `PA`, `PR`, `CI`, `AA`, `AR` are read; `LT`, `VS`, `FS` and other settings are
  ignored; any other command is listed once in a warning.
- 40 plotter units per mm; absolute mode unless `PR`. `PD` with several points is a polyline; `CI` a full circle;
  `AA`/`AR` arcs. The pen number is the layer (`PEN1`, `PEN2`, …).

#### 4.1.5 LightBurn

- The XML is read with defusedxml. Shapes `Rect` (with corner radius), `Ellipse`, `Path` (vertex list with line and
  cubic Bézier primitives) and `Group`, each with its `XForm` matrix applied; units are mm.
- The layer is the shape's cut index, named `C00`, `C01`, … with the layer's colour. A layer whose cut setting is a
  fill or image mode is an engrave hint; cut and line modes are cut geometry. Text shapes are not imported (counted in
  the summary).

#### 4.1.6 STEP and IGES: flat bodies

*Figure: [step-flatten.svg](img/step-flatten.svg) · explained in [CHOICES.md](CHOICES.md#17-file-formats).*

- Read with OpenCASCADE (`cadquery-ocp`): STEP or IGES reader, units converted to mm by the reader. Each solid is a
  **body**; assemblies are flattened (each instance with its placement is a body). Body names come from the product
  names in the file, else `Body 1`, `Body 2`, ….
- A body is **flat** when there is a direction n such that every face is either planar and perpendicular to n, or
  parallel to n (planes, cylinders and other extruded faces whose straight generators run along n), within
  `import.flat_angle` (default 0.5°) and `import.flat_distance` (default 0.01 mm). n is the normal of the body's
  largest planar face. Its **thickness** is the distance between its two extreme planes along n.
- A body that is not flat (chamfered or filleted face edges, drafts, curved panels) is listed by name with the reason
  and not imported; the rest of the file still is.
- **Machined face:** the extreme face from which most pocket floors are visible (on a tie: the one facing +n, then +Z).
  The body is seen from that face:
  - outline = the outer loop of the body's extent (its projection along n);
  - through holes = loops that run through the whole thickness;
  - **pockets** = planar faces between the extreme planes that face the machined face; depth = their distance from
    it; their loops are pocket contours (depth hint), so they take part in detection like pockets of §4.1.8;
  - pockets that open to the other face are imported with layer kind `pocket_back` and their depth from that face,
    with a warning that they need the part turned over.
- Edges: lines → lines, circles and circular arcs → arcs, ellipses and B-splines → flattened by `curve_tolerance`
  then re-fitted (§4.2).
- **Layout:** bodies are laid flat in one row, left to right in file order, `import.part_spacing` (default 5 mm)
  apart, bottoms at y = 0, each turned in its plane so its minimum-area bounding rectangle is axis-aligned with the
  long side along X. Body names are shown next to the part numbers and kept in the report.
- Each body's thickness is known (from its record, below); §5.2 uses it.

**Read once: the topology pass and its cache.** OpenCASCADE is slow to load and slower to read a large assembly, and
its calls can hold Python's interpreter lock for seconds. So it is used in one place, at most once per file:

- The **topology pass** reads the file and turns each solid into a plain **body record**: its name, its placement,
  and for each face the surface type, normal or axis, plane offset, area and loops (lines, arcs, and other curves
  flattened by `curve_tolerance`) in the body's coordinates. It is the only code that imports OCP. The flatness test,
  the machined face, outline, holes, pockets and layout above, and every later step, work on records. Records are
  Pydantic models that serialise to JSON.
- It always runs in a separate process: the process pool of §10, with a pool of one for the CLI. It never runs in the
  GUI's process, so the page stays responsive. It reports progress per body ("reading STEP: body 3 of 12") and is
  cancelled by ending its process. If OCP crashes, only that process ends, and the crash is reported as an import error
  naming the file.
- **Cache.** Records are stored under a key made of the SHA-256 of the file's bytes, `curve_tolerance`, and the slotfit
  and OCP versions. They are kept in the session's memory (the last 8 files) and, locally, on disk through `Files` in
  the user cache folder (§10; at most 256 MB, least recently used removed first). Re-opening the file, or a batch of
  `slotfit fit` runs on it, skips the pass. An entry that fails to load is deleted and the pass is run again; that is
  never an error. Online, the cache belongs to the session and is deleted with it (§10).
- **What re-runs** (the stage cache of §12.1): changing `import.flat_angle`, `import.flat_distance` or
  `import.part_spacing` re-runs only the flattening, from the records. Drawing quality, the repair and detection
  tolerances (including the clustering of step and gap measures and the body-thickness bonus of §5.2) and every
  adjust, corner and export setting re-run their own stage and the ones after it, never the topology pass. Body
  thicknesses are read from the records. The topology pass runs again only for another file or another
  `curve_tolerance`.

#### 4.1.7 External converters

The converter formats need programs that slotfit does not install, and those programs parse untrusted files in C and
C++. So they are kept out of the core, out of its process and, online, out of its container:

- **One optional module.** Only `slotfit.convert` runs external programs. It registers the converter importers through
  the `slotfit.importers` entry point, like any plugin (§12.3). The core, the native importers and the pipeline import
  nothing from it, and nothing outside it starts a process; a test checks the imports (§13). A standard install has
  none of the programs: every other format works, and the converter formats are listed as unavailable (§4.1). The
  core's tests and the app's Docker image need none of the programs.
- **Two backends, one interface:** `convert(data, suffix) -> (bytes, "svg" | "pdf" | "dxf")`. The SVG, PDF or DXF
  importer then reads the result.
  - *local* (the default): runs the program on this computer, in the sandbox below;
  - *worker*: used when `--convert-url` / `SLOTFIT_CONVERT_URL` is set. It posts the bytes to a converter worker
    (below). `slotfit serve --public` uses only this backend: the public app never starts a converter itself, and
    without a worker URL the converter formats are unavailable there.
- **Sandbox** (the local backend, and the same code inside the worker):
  - The input is copied into a new temporary folder, and the program runs there with a fixed argument list and no
    shell, in its own process group.
  - It gets a clean environment: `PATH`, `LC_ALL=C.UTF-8`, `HOME` and `TMPDIR` set to the temporary folder, `DISPLAY`
    only when it is set, and what the OS needs to start a program. Nothing else is passed, so no credentials or proxy
    settings leak, and the user's Inkscape preferences and extensions do not change the result.
  - On POSIX it also gets a CPU-time limit equal to the timeout and a 100 MB file-size limit.
  - Timeout: `SLOTFIT_CONVERT_TIMEOUT` (default 60 s), or the worker's `--timeout`; `serve --public` uses
    `--job-timeout` × 3, and the compose file gives the worker the same `--timeout` (§10). A client waits for a worker
    that long plus 5 s. On a timeout or a cancel, the whole process tree is ended, so `xvfb-run`'s Xvfb does not linger.
  - The folder is deleted afterwards, whatever happened. On failure, the last 4 KB of the program's error output are
    shown.
- **Programs** are found on `PATH`, or at `SLOTFIT_INKSCAPE`, `SLOTFIT_GHOSTSCRIPT` or `SLOTFIT_DWG2DXF` when set. These
  are host settings (§11.5), never project settings: a project file travels with a design and is offered for applying
  (§9.4), so it must not be able to choose a program to run.
- **Cache.** Converted files are cached like STEP records (§4.1.6), under a key made of the SHA-256 of the input and
  the converting program's name and version. The version is asked once per process, or read from the worker's
  `GET /formats`. Re-opening a CorelDRAW file does not run Inkscape again.
- Inkscape (CorelDRAW, WMF, EMF): `inkscape --export-type=svg --export-plain-svg --export-filename=OUT.svg IN`.
  Inkscape's import needs a display: when `DISPLAY` is not set, the command is run as `xvfb-run -a inkscape …`, and a
  missing `xvfb-run` is reported like a missing program. The converted SVG keeps the source's layer names as groups.
- Ghostscript (EPS, PS, old AI): `gs -q -dSAFER -dBATCH -dNOPAUSE -dEPSCrop -sDEVICE=pdfwrite -o OUT.pdf IN`, then the
  PDF importer. (Inkscape's own PostScript import waits for a dialog and is not used.) An old Illustrator file that
  Ghostscript cannot read gets the message "save it as PDF-compatible .ai, PDF or SVG".
- DWG: `dwg2dxf` from LibreDWG writes a DXF next to the copy; the exact flags are taken from the installed program's
  `--help` and covered by the converter's test.

**The converter worker** (`slotfit convert-worker`) is the local backend behind a small HTTP server from Python's
standard library. It imports neither NiceGUI nor the geometry core, and it is stateless: each request's folder is
deleted with its response, and its logs hold no file contents or names.

| Request | Answer |
|---|---|
| `POST /convert`; the body is the file; header `X-Slotfit-Suffix: .cdr` | 200 with the converted file and `X-Slotfit-Format: svg \| pdf \| dxf`; 413 too large; 415 a suffix it cannot convert here; 422 the program failed (JSON with its error output); 504 timeout |
| `GET /formats` | the suffixes it can convert, with program versions (used by `slotfit formats` and Open) |
| `GET /health` | `ok` |

A request carries only the file and its suffix. Programs, limits and timeouts are the worker's own options, never part
of a request. At most `--max-jobs` conversions run at once; more wait in a queue. When `SLOTFIT_CONVERT_TOKEN` is set,
the worker requires it as a bearer token and the client sends it. The worker listens on 127.0.0.1 unless told
otherwise. In the online deployment it sits on an internal network with no route out and no published port (§10).

#### 4.1.8 For every format

**Unit guess.** It runs after detection (§5.2). It is not offered for STEP/IGES, whose units are explicit. An
interpretation of the file's units is *plausible* when both of these hold:
- **thickness:** the design thickness `t0` is near a stock thickness (§11.3). This test is skipped when no thickness
  was detected;
- **size:** the longest side of the bounding box of all cut geometry lies between `size_min` and `size_max` (§11.2,
  default 5 mm and 3 100 mm, a little more than a 10-foot sheet).

The candidates are the other values of `units`: mm, cm, in, px96, px90, px72, worth 1, 10, 25.4, 25.4/96, 25.4/90 and
25.4/72 mm per unit. A candidate scales the drawing as read by (its value) / (the value of the unit it was read in); a
file read in any other unit, or through an SVG viewBox, counts as read in mm. `units: auto` is the file's own units.
- If the file's own interpretation is plausible, nothing is offered.
- Otherwise, if exactly one candidate is plausible, the summary offers it: "This file is probably in inches: scale
  ×25.4?". Accepting sets `units` and re-imports. The offer is one click, never automatic.
- If several candidates are plausible, the notice lists them as choices, none preselected.
- If none is, a warning says what looks wrong ("this design is 15.2 m wide"; "1.1 mm matches no stock thickness").

The size test is what keeps the guess from false alarms. Take a 600 × 400 mm design with 1 mm slots, which matches no
stock thickness. On thickness alone it would get an inch offer, since 1 × 25.4 = 25.4 mm is close to 25 mm stock. At
×25.4 the design would be 15 m wide, so the size test drops the offer. A design declared in inches whose numbers are
really millimetres gets ÷25.4.

Stock thicknesses only decide whether this offer is made. They never change the design thickness, which is always the
measured value. The summary names the nearest stock thickness. When two lie within the tolerance (3 mm and 1/8″ =
3.175 mm), it names both, so the user measures their sheet rather than trusting a label.

**Layer rules.** `layers` is a list of `LayerRule {match, as, depth}`: `match` is a layer-name glob
(case-insensitive) or a colour (`#rrggbb`, or `aci:N` for DXF colour indices); `as` is `cut | pocket | engrave |
ignore`. The first matching rule wins; after the user's rules come the defaults: `*ENGRAV*`, `*ETCH*`, `*SCORE*`,
`*MARK*`, `*TEXT*` → engrave; `DIM*`, `DEFPOINTS`, `*CONSTRUCT*`, `*HIDDEN*` → ignore; stroke `#0000ff` → engrave;
everything else → cut. Layers that fell through to `cut` are listed once in the summary so the user can reassign them.
Engrave geometry is pass-through: never adjusted, written to the engrave layer.

**Pockets in the input.** A layer whose name contains `POCKET`, `DADO` or `HOUSING` (case-insensitive) is a pocket
layer; its depth is read from the first number in the name written as `Z6`, `6MM`, `_6` or `-6` (decimal point or
comma). A rule `{match: "#00ff00", as: pocket, depth: 6}` makes any layer or colour a pocket layer. A pocket layer
without a readable depth asks for it once in the summary (`depth: 0` until answered; such pockets are drawn but not
adjusted). STEP/IGES pockets carry their depth. Pockets are shaded by depth in the viewer and take part in detection
(§5.3 `housing`).

### 4.2 Repair

*Figure: [repair.svg](img/repair.svg) and [straighten.svg](img/straighten.svg) · explained in [CHOICES.md](CHOICES.md#3-cleaning-up-a-file).*

Repair runs automatically on import, in this order. Each step is a registered `RepairStep` with an on/off switch in
`repair` and writes `Repair` records (`kind, count, max_distance, locations`) that the summary shows as one line per
kind ("37 duplicate lines removed", "4 gaps closed, largest 0.08 mm", "212 wobbly lines straightened, moved ≤ 0.4 mm").

**Drawing quality** (`tolerances.quality`, one field in step ①, `--quality`) sets every repair and matching tolerance
at once (§11.2), so a CAD export, a traced logo and a hand-drawn sketch are all processable:

| Quality | For | Effect |
|---|---|---|
| `precise` | clean CAD exports | tight tolerances; nothing moves more than 0.01 mm |
| `normal` (default) | most downloads | small gaps, double lines and near-square lines fixed |
| `rough` | traced bitmaps, sloppy exports | lines straightened within 0.15 mm, squared within 2°; gaps up to 0.3 mm fixed, up to 1.5 mm offered |
| `hand_drawn` | sketches drawn by hand or with a mouse | lines straightened within 0.5 mm, squared within 5°; overshoots and gaps up to 1 mm fixed, up to 3 mm offered |

After repair with `precise` or `normal`, slotfit measures how *hand-drawn* the drawing looks: the share of line length
that lies within 5° of its part's dominant directions but not within `angle_snap`, and the median gap at the open ends
that remain. If that share is above 20 % or the median gap above 0.1 mm, step ① offers "This drawing looks traced or
hand-drawn: straighten it? (Drawing quality: rough / hand-drawn)" — one click, with the result previewed and the
original ghosted.

| Step | What it does | Tolerances (§11.2) |
|---|---|---|
| `drop_degenerate` | zero-length lines, zero-radius arcs, segments shorter than `min_segment` | `min_segment` |
| `dedupe` | identical and overlapping collinear segments (double lines are very common in laser files), also reversed and partially overlapping ones; overlaps are cut to one copy | `dedupe_distance` |
| `straighten` | runs of consecutive segments (polylines, flattened curves, traced outlines) that stay within `straighten_tolerance` of one straight line become that line (least-squares fit, ends projected onto it); a run is split at the point of largest deviation until every piece fits or is shorter than 3 × `straighten_tolerance` | `straighten_tolerance` |
| `refit_arcs` | runs of ≥ 6 segments that did not become lines and fit a circle within `arc_fit_tolerance` become one arc | `arc_fit_tolerance` |
| `merge_collinear` | consecutive collinear lines into one (within `straighten_tolerance` and `angle_snap`), arcs of the same circle into one | `straighten_tolerance`, `angle_snap` |
| `snap_angles` | per part, the **dominant directions**: line directions weighted by length, folded modulo 90°; the strongest gives an orthogonal pair (d, d + 90°) — so rotated parts work too. Lines within `angle_snap` of d or d + 90° are rotated about their midpoint onto it; deliberate other angles (beyond `angle_snap`) are left alone. Neighbouring vertices are recomputed as line intersections | `angle_snap` |
| `join` | first **corners**: two line ends within `join_tolerance` of their lines' intersection are extended or trimmed to it (fixes undershoots and overshoots without bending the lines); then endpoint to endpoint; then endpoint onto a segment, which splits it; gaps up to `max_gap` are **offered** in the summary and closed only when accepted (`repair.close_offered_gaps`) | `join_tolerance`, `max_gap` |
| `split_shared` | an edge used by two parts (common-line cutting) is split into one copy per part, so every part is its own closed contour; remembered for `merge_shared_lines` on export | — |
| `orient` | outer contours counter-clockwise, holes clockwise | — |

At the start of the apply stage (§12.1), before adjustment, the two walls of every enabled width feature that are
within `parallel_tolerance` of each other are made **exactly parallel** (each rotated about its midpoint onto their
mean direction), and the walls of depth features square to their edge within `angle_snap`, so a re-fitted slot fits
along its whole depth; this is listed as a repair ("squared 12 slot walls").

Chaining uses a spatial index (a grid hash or Shapely's STRtree), not pairwise search: designs of 50 000 segments
must open, repair and detect within the budget of §12.4.

### 4.3 Building parts

1. Chain the repaired segments into contours. Closed contours go on; open chains stay as **loose geometry**, drawn red
   in the viewer with their end points marked, and are written out unchanged (never dropped).
2. Nest closed through contours by containment. Even depth = part outline, odd depth = hole in the part around it;
   deeper levels (a part inside a hole of another, as in nested laser layouts) are parts again. Pocket contours belong
   to the part they lie in.
3. Validate each part with Shapely (`is_valid`): a self-intersecting contour is an error naming the part and the
   crossing point; the part is shown and exported but not adjusted.
4. **Number parts** top to bottom, then left to right: sort by the bounding-box centre Y rounded down to a multiple of
   10 mm (highest first), then by bounding-box min X. Label them `P1, P2, …`.

Pass-through entities keep their position; parts never move, so an engraved label stays where it was.

### 4.4 Normalising existing corner reliefs

Downloaded router files often already have dogbones, T-bones or fillets at slot corners, made for someone else's
cutter. Before detection, each concave corner pattern is matched against the registered `CornerStyle`s (§7.4): an arc
of radius r in [0.5, 8] mm that bites past the corner (dogbone/T-bone, with or without allowance) or rounds it
(fillet). A match is replaced by the sharp corner it relieves, and the corner remembers `relief: tbone r=3.175`. The
summary says "found reliefs for a 6.35 mm cutter on 32 corners", and §7 re-adds reliefs for *your* cutter. With
`repair.keep_existing_reliefs` on, matched reliefs stay as they are and their features are not adjusted.

### 4.5 Templates

*Figure: [templates.svg](img/templates.svg) · explained in [CHOICES.md](CHOICES.md#12-templates).*

Four built-in generators make a design from a few fields instead of a file. Each is a registered `Template` with a
Pydantic settings model of **at most six visible fields** (the rest Advanced) and returns a `Drawing` with its
features and their mates **already known** (`source: template`, confidence 1). Detection is skipped; everything after
it — fit, corners, kerf, checks, export — is the same pipeline as for a file. The template's thickness is its group's
`design` and `target`, so step ③ shows only the fit; changing the thickness re-runs the generator, which is exact.
Templates draw slots and mortises exactly `t` wide and tabs and fingers exactly `t` deep (the design); fit and reliefs
are applied by the pipeline like for any file.

| Template | Visible fields | Advanced |
|---|---|---|
| `finger_box` — closed or open box, finger joints | size L × W × H, `sizes: outside \| inside`, thickness, finger width (`0` = auto), top `closed \| open` | `finger_count` (0 = auto), `labels`, `part_spacing` |
| `tray` — open box with a divider grid | size, `sizes`, thickness, rows, columns | `divider_height` (0 = auto), `finger_width`, `part_spacing` |
| `egg_crate` — interlocking slotted strips | size, thickness, cells along L, cells along W | `overhang`, `part_spacing` |
| `tab_box` — open box, tabs through mortises | size, `sizes`, thickness, tabs per edge (`0` = auto), fastening `none \| M3 \| M4` | `tab_width` (0 = auto), `tab_pitch` (0 = auto), `screw_length`, `part_spacing` |

Layout: parts are placed left to right in one row, `part_spacing` (default 5 mm) apart, bottoms aligned at y = 0, in
the order listed in §4.6. With `labels` on, each part's name is engraved at its centre in the built-in font (§7.7),
5 mm high.

### 4.6 Template construction

All sizes in mm; `t` is the template thickness. Outside sizes L (along X), W (along Y), H (along Z). With
`sizes: inside`, the outside sizes are computed from the inside ones as stated per template.

**Rule that makes the test oracle work (§13):** every position that is not a feature size is defined so that it does
not move when only `t` changes — relative to the outer extent with `sizes: outside`, relative to the inner faces with
`sizes: inside`, or symmetric about a part's centre. The exception is the tray's divider spacing (stated below).

**`finger_box`** — panels front, back (L × H), left, right (W × H), bottom, top (L × W); `top: open` drops the top
and leaves the top edges of the walls plain. `sizes: inside`: L = Li + 2t, W = Wi + 2t, H = Hi + 2t (closed) or
Hi + t (open).
- Each panel is drawn as its full outer rectangle minus **notches** t deep where the mating panel's fingers sit.
- Every joint edge of outer length E is divided into n segments, n odd and ≥ 3: n = `finger_count`, else the odd
  number nearest to E / fw with fw = `finger_width` or 2.5 t. With `sizes: outside`, segment boundaries are at
  j · E / n from one end; with `sizes: inside`, at a + j · (E − a − b) / n, where a and b are the distances from the
  edge's ends to the inner faces: t at an end closed by a panel, 0 at an open top, 2t at the foot of a `tab_box` wall.
  Either way they stay put when t changes.
- Rank: front/back > left/right > bottom/top. On each joint, the higher-ranked panel keeps the **even** segments
  (0, 2, …, n − 1: both end segments) and is notched on the odd ones; the lower-ranked panel is the complement.
- A corner square (t × t) is removed from a panel when either of its two edges is notched there. Result: each box
  corner belongs to its front or back panel only, with no gaps or overlaps.

**`tray`** — the walls and bottom of an open `finger_box` (same rules) plus a divider grid: `columns` compartments
along L and `rows` along W. `sizes: inside` as for the open box.
- `columns − 1` dividers run along W (ends at front and back), `rows − 1` along L (ends at left and right). Divider
  height hd = `divider_height`, or H − t computed at the template's thickness (top flush with the walls).
- Each divider is a strip as long as the inner span, plus a **tab** t deep at each end that passes through a
  **mortise** in the wall (flush with the wall's outer face). Tab and mortise are hd / 2 long, centred hd / 2 above the
  bottom's top face.
- Where dividers cross, cross-lap **slots** t wide: dividers along L are slotted from the top, dividers along W from
  the bottom, each hd / 2 deep.
- Compartments are equal: inner span S, k compartments, compartment width c = (S − (k − 1) t) / k, divider centre
  lines at `inner_face + j · c + (j − ½) · t` for j = 1 … k − 1. These positions, the divider height and the mortise
  heights shift slightly when t changes, which a re-fit of a file cannot know; the oracle allows for it (§13).

**`egg_crate`** — strips that interlock: `cells_w + 1` strips along L (length L, height H) and `cells_l + 1` strips
along W (length W, height H). Crossing centre lines along L at `overhang + j · (L − 2 · overhang) / cells_l`,
j = 0 … cells_l (likewise along W), `overhang` default 10 mm, so every slot is inside its strip and nothing depends on
t except slot widths. Strips along L are slotted from the top, strips along W from the bottom, each H / 2 deep, t
wide.

**`tab_box`** — an open box whose bottom is held by tabs through mortises: front, back (L × H), left, right (W × H),
bottom. `sizes: inside`: L = Li + 2t, W = Wi + 2t, H = Hi + 2t.
- The four walls are joined at the vertical corners by finger joints, exactly as the walls of an open `finger_box`;
  their top and bottom edges are plain.
- The bottom is **raised one thickness**: its lower face at z = t. Its body spans between the walls' inner faces and
  it has **tabs** t deep on all four edges that pass through **mortises** in the walls, flush with the walls' outer
  faces. A mortise's near wall is t from its wall's bottom edge: a position link k = 1.
- Each tab is tw long, tw = `tab_width` or max(10 mm, 3t). Tabs per edge: `tabs_per_edge`, else max(1, ⌊E / (3 · tw)⌋)
  for the edge's body length E. Tabs are placed **symmetrically about the edge's midpoint** at pitch `tab_pitch` (auto
  = E / tabs, computed from the size at the template's thickness and then fixed), so they do not move when t changes.
  Mortises sit opposite their tabs.
- Fastening M3/M4: one captive-nut joint per bottom edge, at the edge's midpoint if no tab is there, else in the middle
  of the largest gap between tabs. The T-slot is cut into the bottom's body edge: a slot of the screw's clearance
  width, and a nut cross-cut (across-flats + 0.2 along the edge, nut thickness + 0.2 across it) whose centre is
  `screw_length − t − 2` from the body edge; `screw_length` default 16 (M3) / 20 (M4). The clearance hole in the wall
  is centred 1.5 t from the wall's bottom edge (a centre link k = 1.5), at the joint's position along the wall.

### 4.7 Samples

Two sample files ship with the app (`src/slotfit/samples/`) and are offered on the empty page: `box-3mm.svg` (a
`finger_box` 160 × 120 × 80, outside, 3 mm, fixed finger count 5, exported as SVG) and `egg-crate-3mm.dxf` (an
`egg_crate` 240 × 160 × 50, 3 × 2 cells, exported as DXF). Both are deliberately made messy by `tests/make_samples.py`
(each closed contour split into separate lines, three lines doubled, gaps of 0.02 and 0.04 mm, all within the
`normal` join tolerance), which writes them and is re-run when templates change (tests: §13).

## 5. Detection

### 5.1 The idea

*Figure: [measures.svg](img/measures.svg) · explained in [CHOICES.md](CHOICES.md#2-what-counts-as-a-thickness-feature).*

A thickness feature is a place where **another sheet passes through or sits in this one**. That shows up in exactly
two ways, which is what makes it detectable:

- a **gap measure**: two facing, parallel walls with empty space between them at distance ≈ t (a slot, a mortise, a
  housing) — the *width* of the receiving opening;
- a **step measure**: a part edge that steps in or out by ≈ t (fingers, tabs, notches) — the *depth* through which the
  other sheet's thickness passes.

A third, weaker signal is **position**: a feature or hole whose distance from a parallel edge is a simple multiple of t
(§5.4). slotfit looks at the outline, holes and pockets of each part. It never needs to know which part mates with
which to adjust a feature, so it works on any file, but it uses mates as extra evidence where it finds them (§5.7).

### 5.2 Design thickness estimate

*Figure: [thickness-estimate.svg](img/thickness-estimate.svg) · explained in [CHOICES.md](CHOICES.md#2-what-counts-as-a-thickness-feature).*

1. On every contour, after repair, collect **candidate measures**, each tagged *gap* or *step*:
   - *U patterns*: three consecutive segments where the outer two are antiparallel lines (within `parallel_tolerance`)
     and the middle one joins them. Concave U (both turns concave) = a notch into the material: its width is a gap
     measure and its depth (length of the shorter wall) a step measure. Convex U = a protrusion: its depth is a step
     measure (its width is not a measure).
   - *Closed rectangles and stadiums*, as holes or pockets: their short side (or the stadium's width) is a gap measure.
   - Short lead-in segments (≤ `lead_in_max`) at a slot mouth and normalised reliefs (§4.4) are skipped when matching,
     so chamfered slot entries still count.
2. Keep measures from `thickness_min` to `thickness_max` (default 0.8–30 mm). **Cluster** them: sort the values; start
   a new cluster wherever the step to the previous value exceeds `cluster_bandwidth`. A cluster's value is its median;
   it records how many gap and step measures it holds.
3. **Fit pairing:** a cluster with only gap measures and a cluster with only step measures whose values differ by at
   most `fit_pairing` (0 = max(0.3 mm, 2 × `cluster_bandwidth`)) are one cluster (closest pairs first): its `design`
   is the step value and its `design_gap` the gap value. Any other cluster has `design = design_gap =` its value.
4. **Score:** number of measures × 1.5 if it holds both gap and step measures × 1.1 if `design` is near a stock
   thickness (§11.3) × 2 if `design` is within `match_tolerance` of a body thickness (STEP/IGES). Clusters with fewer
   than `min_cluster_size` (default 3) measures are dropped.
5. **Groups:** the best cluster (on a tie, the smaller value) becomes the first thickness group; any other cluster
   whose score is at least `group_score_ratio` (default 0.3) of the best becomes a group too. The remaining clusters
   are offered in the summary as alternatives ("also 6.0 mm, 4 features — add as a group"). The user can also type the
   design thickness (`detect.design`, `--design`): then there is exactly one group, `design = design_gap =` that
   value.
6. **Project groups.** A group in the project file gives its settings to the detected group of the same name; its
   `design` and `design_gap`, when not 0, replace the detected values. A project group with no detected match is
   added as a group, so a batch run keeps its groups when detection drifts.

**Built-in fit.** When `design_gap ≠ design`, the summary reports it ("slots are 0.15 mm narrower than the finger
depth: a press fit for a 0.15 mm kerf"). Width features are matched against `design_gap`, depth features against
`design`; the chosen fit then replaces the built-in one (§6.5).

**Several thicknesses.** A slot measures the sheet that *enters* it, not the part it is cut in: a 3 mm part can carry
6 mm slots. Groups are therefore named by thickness (`"<design %g> mm sheet"`), not by part. A feature belongs to the
group whose `design` (step) or `design_gap` (gap) is nearest to its measure within `match_tolerance`; measures that
fit no group are not features.

**A part's own sheet.** Some rules need the thickness of the part itself (blind housing depth, §6.6). Every part is
taken to be cut from the first group's sheet unless the project says otherwise
(`parts: [{part: P4, sheet: "6 mm sheet"}]`, also settable in the GUI on a selected part). For STEP/IGES bodies the
part's own sheet is the group matching its body thickness; a body thickness that matches no group becomes a group of
its own (it may carry no features), with `design` = the body thickness.

### 5.3 Feature kinds (v1)

Each kind is a registered `Detector` with a settings model. A detector receives a part and the groups and returns
features. Detectors run in the order of this table; a segment claimed by an earlier feature is not used again, except
by position links.

| Kind | Looks like | Adjusted | Measure |
|---|---|---|---|
| `captive_nut` | a T-shaped cut-out from an edge: a slot whose width matches a screw clearance (±0.3 mm) crossed by a rectangle matching a nut (across-flats and thickness ±0.5 mm), from the hardware table (§11.3) | nut position (§6.7); size on request | hardware table |
| `finger_edge` | a run of alternating protrusions and notches with depth ≈ t (≥ 2 of each) that reaches both ends of the part's edge (its corners): one feature for the whole edge, not one per finger | depth | step |
| `slot` | an open notch from an edge with parallel walls ≈ t apart, deeper than wide or ≥ 2t deep (egg-crate, cross-lap, edge slot); square, chamfered or round bottom | width | gap |
| `tab` | one or more protrusions with depth ≈ t standing on an edge line that continues beyond them at both ends (shoulders), meant for mortises; one feature per edge | depth | step |
| `notch` | a single rectangular notch of depth ≈ t whose width is not t (a corner rebate, a half-lap step) | depth | step |
| `mortise` | a closed rectangular or stadium through-hole whose short side ≈ t | width (short side), position | gap |
| `housing` | a pocket (from the input or made blind, §6.6) whose short side ≈ t | width, position; depth per §6.6 | gap |

Plain round holes are not features, but can be **positioned** (§5.4), like the clearance hole of a captive-nut joint.

A protrusion whose *width* ≈ t (a tongue t wide) is reported as `ambiguous`, not adjusted. Arcs inside a feature are
allowed only where they are rigid (a round slot bottom, a stadium end, a lead-in); any other curved wall makes the
feature `not_adjustable` with the reason.

**Lines of a depth feature.** Every depth feature has an *outer line* (farther from the part's interior) and an *inner
line*: for a finger edge, the finger tips and the notch bottoms; for a tab, its tip and the edge it stands on (its
shoulders); for a notch, the edge it opens onto and its bottom.

### 5.4 Position that follows the thickness

Some features sit where they are *because of* a thickness: a mortise in a base plate for a wall that stands one
thickness in from the plate's edge (near wall at t), a slot whose near wall is t from an edge, the screw hole of a
captive-nut joint 1.5 t or t/2 from its part's edge. A mortise as wide as the sheet cannot be centred t/2 from an edge
— it would break through — so mortise links are wall links (k ≥ 1), and centre links with k = ½ are for holes
narrower than t.

- For every mortise, housing, slot, captive nut and round hole, measure the distance from its centre line, near wall
  and far wall to each parallel outer edge of its part within 3 × the group's `design` (a round hole tries each group
  in order; the first with a link wins).
- A distance ≈ k × design with k in {0.5, 1, 1.5, 2} (within `match_tolerance`) is a **position link**
  `(edge, reference: centre | near | far, k)`. Of several matches: the nearest edge (equal distance: the first in
  contour order), then the smallest k; on a tie a centre match for k = 0.5 and 1.5, a wall match for k = 1 and 2.
- Two links are **consistent** when they place the same sheet: a near-wall link at k, a centre link at k + ½ and a
  far-wall link at k + 1 to the same edge, or to parallel edges, at equal distance (a wall mortise one thickness in and
  the screw hole 1.5 t in describe one bottom sheet). Link confidence: 0.4 alone; 0.8 when at least two features or
  holes of the same part have consistent links. Links below `min_confidence` are shown but off.
- Adjustment: §6.4.

### 5.5 Manual tagging

The safety net for what detection misses or gets wrong, in the viewer (§9.3):
- **Tag**: click two parallel edges of a part; slotfit offers the kinds that fit what they form (a width between
  facing walls: slot, mortise or housing; a step between parallel lines: tab or notch) and creates the feature with
  `source: manual`, confidence 1, in the group nearest to its measure.
- **Retag**: on a selected feature, change its kind, turn it off, edit its position link (pick the edge, k), or edit
  its mates: unlink them, or link it to a feature on another part (click it). Joints follow the links (§6.8).
- **Corner**: mark a concave corner as non-mating (`none` or `fillet`) or force a relief on it.

Manual features and edits are stored in the project file by keys (§5.6), so they survive re-opening the same file; a
key that no longer matches is reported, not dropped silently.

### 5.6 The feature record, ids and keys

```
Feature
  id            "P3.slot.2"
  key           8 hex characters, see below
  kind          captive_nut | finger_edge | slot | tab | notch | mortise | housing | (plugin kinds)
  source        detected | template | manual
  part, contour, depth
  group         thickness group name
  roles         segment ids by role: walls, bottom, mouth, outer, inner, connectors, nut, screw
  axis          direction into the slot / out of the edge, and the reference line
  measured      width or depth as drawn, plus other dimensions for display (slot depth, finger count, screw size)
  position      position link (edge, reference, k, on) or none
  mates         ids of the matching features on other parts (§5.7); empty when there are none
  confidence    0–1
  status        ok | ambiguous | not_adjustable
  enabled       confidence ≥ min_confidence and not switched off by the user
```

- **Ids:** contours of a part are numbered outer first, then holes and pockets in the order of §4.3 step 4. Each
  contour's canonical start is its vertex nearest the contour's bounding-box lower-left corner, walking
  counter-clockwise. Features of a part are ordered by (contour number, index of their first segment from the
  canonical start) and numbered per kind from 1.
- **Keys:** the first 8 hex characters of SHA-1 over `kind|W×H|` + the feature's segment end points relative to the
  part's bounding-box lower-left corner, rounded to 0.01 mm and sorted, where W × H is the part's bounding-box size
  rounded to 0.1 mm. An **edge key** is the same with kind `edge` and one segment; a **corner key** uses kind `corner`
  and the vertex. Keys survive re-opening the same file and moving the part. Identical parts share keys, so an override
  applies to every copy.

### 5.7 Confidence and mates

**Confidence** of a detected feature, clamped to [0, 1]:
`0.5 + 0.3 × (1 − |measure − design| / match_tolerance)` (design or design_gap per §5.2)
`+ 0.15` walls parallel and square to the edge within 0.1° · `+ 0.10` a slot open on the outer contour or a finger
edge with a regular pitch (±0.05 mm) · `+ 0.05` an existing relief at its corners · `+ 0.10` a shared position link ·
`+ 0.20` a mate found · `− 0.30` a wall shorter than design / 2 · `− 0.20` a slot or mortise in a part whose bounding
box is smaller than 3 × design in either direction (decorative cut-outs).
So a square feature within tolerance starts at ≥ 0.65 (enabled) and a decorative or stubby one below 0.5 (off).
Template and manual features have confidence 1. Tests check which features are enabled, not exact scores.

**Mates** are recorded only when the match is **unambiguous** (each of the two has exactly one candidate, the other),
between features of the same group on different parts:
- two `slot`s with equal widths (±0.05 mm) whose depths add up to the height of the other part measured along the
  slot axis (±0.5 mm): a cross-lap;
- a `tab` and a `mortise` or `housing` whose tab width equals the mortise length (±0.2 mm): for parts with several
  tabs, the tab pattern (count and spacing ±0.2 mm) must match a row of mortises, and the tab edge is linked to each
  mortise of the row;
- two `finger_edge`s of equal length (±0.2 mm) whose finger boundaries coincide and whose patterns are inverse;
- a `captive_nut` and a round hole of the same screw size on another part, when the counts per part pair match.

Mates are stored as links in both directions, and a feature can have several. Hovering a feature highlights its
mates; §6.6 shortens a mate's tab; §6.8 adjusts linked features together as a joint; §7.5 checks a mate's shoulder. A
link made or removed by hand (§5.5) is stored as the feature's `mate` override (§11.4).

## 6. Adjustment

### 6.1 Settings, per thickness group

```yaml
groups:
  - name: 3 mm sheet
    design: 3.0          # detected (step value); editable in YAML to override detection
    design_gap: 2.85     # detected (gap value); equals design when there is no built-in fit
    target: 4.0          # [mm] the sheet you have — measure it, nominal "4 mm" is often 3.7
    fit: snug            # press | snug | slip | loose | custom
    clearance: 0.10      # [mm] used when fit is custom; otherwise the preset's value (§6.5) is used and shown
    depth_offset: 0.0    # [mm] added to finger, tab and notch depths: + leaves them proud to sand flush
    width_anchor: centre # centre | left | right
    depth_anchor: keep_outside   # keep_outside | keep_inside
    anchor_asked: false  # set when the user has answered the "keep outer / inner size" question (§6.3)
```

`target` defaults to `design`, so an untouched file comes out unchanged except for fit, reliefs and kerf.

### 6.2 Width features (slot, mortise, housing)

*Figure: [width-anchor.svg](img/width-anchor.svg) · explained in [CHOICES.md](CHOICES.md#4-width-anchor).*

New width `w = target + clearance`, absolute — so a messy file with slots of 2.97, 3.02 and 3.05 comes out uniform.
The change `Δw = w − measured` is applied by moving the walls along their normals:

- `centre` (default) keeps the centre line: each wall moves Δw / 2.
- `left` / `right` keep one wall (looking into the slot from its mouth; for a mortise or housing, looking from the
  nearest outer edge); the other wall moves Δw. In the GUI the user clicks the wall that stays.
- A feature with a position link (§6.4) ignores the width anchor: its link decides where it sits.
- Slot depth does not change, except by `machine.slot_extra_depth` (default 0), which deepens every slot so cross-laps
  seat fully. Stadium ends and round slot bottoms are rebuilt with radius w / 2.

### 6.3 Depth features (finger_edge, tab, notch)

*Figure: [depth-anchor.svg](img/depth-anchor.svg) · explained in [CHOICES.md](CHOICES.md#5-depth-anchor).*

New depth `d = target + depth_offset`. The change `Δd = d − measured` moves one of the two lines (§5.3):

- `keep_outside` (default): the outer line stays; the inner line moves inward by Δd. The part's outer size is kept; the
  inside of a box shrinks.
- `keep_inside`: the inner line stays; the outer line moves outward by Δd. The inside of the box is kept; the part
  grows.

Both sides of a joint follow the same rule, so a finger edge and its mating edge stay complementary.

When a file has finger edges and `anchor_asked` is false, the summary asks once, with one click: **Keep outer size**
(default) or **Keep inner size**. The answer sets `depth_anchor` and `anchor_asked` for every group and is saved with
the project. The CLI never asks; it uses the setting.

### 6.4 Position links

*Figure: [position-link.svg](img/position-link.svg) · explained in [CHOICES.md](CHOICES.md#position-links).*

A linked feature keeps its link at the new thickness: its reference line (centre, near or far wall) ends at
`k × target` from the linked edge, measured from where that edge is *after* adjustment.

- With `keep_outside`, outer edges stay: a mortise one thickness in (near-wall link, k = 1) moves inward by Δ and
  grows by Δ, so the wall still stands one (new) thickness in.
- With `keep_inside`, the inside stays: the face of the linked sheet farther from the edge stays where it is, and the
  edge moves outward by m × Δ, with m = k + 1 for a near-wall link, k + ½ for a centre link and k for a far-wall link
  (2Δ for the mortise one thickness in or a hole 1.5 t in; Δ for a hole t/2 in). That is an ordinary edge move (§6.8);
  if the same edge also carries a finger edge or another link, all must ask for the same move, else it is a conflict.
- Width changes of a linked feature grow around its reference line (centre link: both walls; near-wall link: the far
  wall moves; far-wall link: the near wall moves).
- Round holes keep their diameter; only their centre moves.

### 6.5 Fit presets

*Figure: [fit-kerf.svg](img/fit-kerf.svg) · explained in [CHOICES.md](CHOICES.md#7-fit-and-kerf).*

Clearance is the total extra width of a slot over the sheet. The presets are **starting points**, per process; the
test coupon (§7.7) is how a user finds their own.

| Preset | laser | router | none |
|---|---|---|---|
| press | −0.05 | 0.00 | 0.00 |
| snug (default) | 0.00 | +0.10 | +0.05 |
| slip | +0.10 | +0.20 | +0.15 |
| loose | +0.20 | +0.40 | +0.30 |

The laser values assume the laser software does *not* compensate kerf; with slotfit's kerf compensation (§7.6) on,
the clearance is applied to the geometry before the kerf offset.

### 6.6 Blind housings (router, per feature, opt-in)

*Figure: [blind-housing.svg](img/blind-housing.svg) · explained in [CHOICES.md](CHOICES.md#10-blind-housings).*

A downloaded laser design is all through-cuts. On a router a joint can instead be a **blind housing**: part A gets a
pocket, part B's tab stops in it, and nothing shows on A's other face.

- On a selected `mortise` (or `slot`, which becomes a stopped housing open at the edge), the override form offers
  **Blind** with `depth` [mm] (0 = half the target of A's own sheet, §5.2; more than that target − 1.5 mm is an error).
  Blind is offered only with `process: router`; the default stays through.
- The feature becomes a `housing`: a pocket of that depth on the depth layer (§8.1). Its corners get the hidden relief
  of §7.5.
- If the feature has a mate (§5.7), the mate's tab depth becomes `depth − machine.bottom_clearance` (default 0.2 mm, so
  the shoulder seats before the tab bottoms out), moving its outer line. Without a mate, the report says "shorten the
  tab that enters P2.mortise.1 to 5.8 mm" and the check warns until the user links the mate (§5.5).
- Housings that are pockets in the input keep their depth unless `features[].depth_rule: fraction` is set, which keeps
  depth / the own sheet's target constant.

### 6.7 Captive nuts

*Figure: [captive-nut.svg](img/captive-nut.svg) · explained in [CHOICES.md](CHOICES.md#11-captive-nuts).*

The T-slot screw joint of laser boxes: a screw goes through a clearance hole in B, through B's thickness, into a slot
in A's edge (the *mouth*), and into a nut held in A's cross-cut.

- Detection uses the **hardware table** (§11.3). The size found is shown ("M3 captive nut").
- The screw's head rests on B's outer face, so when B's thickness changes by Δ the distance from the mouth to the nut
  cross-cut **shrinks by Δ** (the slot end beyond the nut moves with it) and the same screw still reaches the nut:
  `keep: screw_length` (default). `keep: nut_position` leaves the cut where it is (longer screws needed; the report
  says how long).
- The clearance hole in B follows its position link (§6.4).
- Advanced, per feature: change the screw size (re-cuts slot, cross-cut and mated hole from the table) or the screw
  length (moves the nut by the difference).

### 6.8 Regenerating geometry

Features never edit vertices directly. Each one turns into **edge moves**: for each of its segments, a displacement
along that segment's normal (position links, blind tabs and captive nuts too). Regeneration then:

1. Moves every line by its displacement. A segment moved by several features (the base line between two tabs) must
   get the same displacement from each (±1e-9 mm); different values are a **conflict**: reported (error), and those
   features keep their original geometry.
2. Recomputes each vertex as the intersection of its two neighbouring lines. A **connector** — a segment between a
   moved and an unmoved segment, such as a slot wall between the moved bottom and the fixed edge — is stretched by
   this, because it is not parallel to either. Closed features that only move (a linked mortise) translate all their
   segments.
3. Moves rigid members (round slot bottoms, stadium ends, lead-ins) with the line that owns them; round ends are
   rebuilt with radius w / 2.
4. Fails cleanly when two neighbouring moved lines are parallel (no intersection) or any segment would flip direction
   or become shorter than `min_segment` (a wall or web shorter than the move): the feature becomes `not_adjustable`,
   the original geometry is kept, and the problem names the feature.

Untouched segments stay exactly as drawn and arcs stay arcs.

**Joints adjust together.** Mate links (§5.7) connect features into **joints**: a cross-lap pair, a finger edge and
its partner, a tab edge and its row of mortises, a captive nut and its screw hole. Like a transaction, a joint is
adjusted as a whole or not at all, so the two sides of a joint never end up cut for different sheets:

- Before regeneration, a joint is left out entirely when any of its features is disabled, `ambiguous` or
  `not_adjustable`: none of its features asks for a move. When the user switches a feature off, its override form
  names the mates that stay with it.
- When a feature fails during regeneration (a conflict in step 1, or step 4), every feature of its joint withdraws its
  moves and keeps its original geometry. A withdrawn feature asks its segments to stay where they are. That can put a
  feature sharing one of those segments into conflict, and then that feature's joint is withdrawn too. The withdrawn
  set only grows, so this ends. The chunks of every part it touched run again (§12.4).
- A rolled-back joint is an error (§7.8) that lists every feature of the joint and why: "P2.slot.1 and P5.slot.3 kept
  their 3.0 mm geometry because a wall of P5.slot.3 is shorter than the move: they will not fit 4 mm sheet". A joint
  left out because the user switched a feature off is a warning, listed with the skipped features.
- A feature without a mate cannot be protected this way. When a failed or skipped feature has no mate, the problem
  says that its partner on another part may have been adjusted, and offers to link it (§5.5). Template features
  always have their mates (§4.5).

## 7. Manufacturing

### 7.1 Process

`machine.process: laser | router | none` (default `laser`; the GUI remembers the last choice in browser storage)
picks defaults: fit presets, `corners` (`none` for laser and none, `auto` for router), kerf (laser only), whether Blind
is offered (router only) and the router checks of §7.8. It changes defaults only; every setting stays editable.

### 7.2 Tool and material

`tool_diameter` [mm] (router, default 6.0; r = half of it) and `relief_extra` [mm] (default 0.05: the relief circle's
radius is r + relief_extra so it does not rub; all formulas below use that radius as r).

`material: wood | acrylic | metal | other` (Advanced, default `wood`) sets the default corner allowance (§7.4): wood
0.2 mm, others 0.

### 7.3 Which corners get relief

`relief_on: feature_corners | all_inside_corners | none`. With `feature_corners` (default), the concave corners where a
mating sheet's square corner must seat: a slot's bottom corners, a mortise's or housing's four corners, the inside
corners of a finger edge, a tab's shoulders and a notch's bottom corners. Each corner can be switched in the viewer
(§5.5).

### 7.4 Relief shapes and the corner allowance

*Figure: [corner-styles.svg](img/corner-styles.svg) · explained in [CHOICES.md](CHOICES.md#8-relief-shape-and-corner-allowance).*

A registered `CornerStyle` turns a concave corner (vertex, the two wall directions, radius r, allowance u) into
replacement segments (lines and true arcs). Each style also provides the **matcher** used by §4.4. The relief geometry
is exactly the boundary a cutter of radius r follows: wall, tangent or intersecting arc, wall.

**Corner allowance** `u` [mm] (`corner_allowance`, `-1` = from `material`) is how far the cut may stay short of the
true corner, measured from the corner to the nearest point of the cut. Sheet corners are never perfectly sharp and wood
gives a little, so a small u makes reliefs far less visible. Every style places its circle as far back as u allows.

- `dogbone`: circle centred on the bisector at `s = r + u` from the vertex, into the opening. It bites equally into
  both walls; the visible gap beside the mating part is `g = r − s·sin(θ/2)` for a corner of opening angle θ (90° →
  `g = 0.293 r − 0.707 u`). Example, 3 mm cutter (no relief_extra): u = 0 → 0.44 mm, u = 0.3 → 0.23 mm. When `g ≤ 0`
  the cutter's own round corner is within the allowance and no relief is cut.
- `tbone`: the relief cuts into one wall W only and leaves the other wall K a full, straight bearing face. Circle
  tangent to K's line, centre r from K, moved back from W's line into the opening by `e = √(2ru + u²)`; it reaches
  `r − e` into W (u = 0: a full r; 6 mm cutter with u = 0.3: 1.63 mm instead of 3 mm). When `e ≥ r` no relief is cut.
  The lobe spans 2r along W, so it needs `2r ≤` the length of W; otherwise this corner falls back to a dogbone, with a
  note.
- `fillet`: the corner rounded with radius r. Not a relief — the mating corner will not seat — so it is used only on
  corners marked non-mating; the check warns if it lands on a feature corner.
- `none`: the corner is left sharp in the file (the cutter rounds it).

The form shows `corners` (auto / dogbone / tbone / none) and `corner_allowance`, with the resulting visible gap
("visible gap 0.23 mm") for the current tool next to the field.

### 7.5 Where the relief goes: `corners: auto`

*Figure: [auto-relief.svg](img/auto-relief.svg) · explained in [CHOICES.md](CHOICES.md#9-where-reliefs-go-corners-auto).*

The default for routers. A relief is placed where **the mating part covers it**, so it disappears in the assembled
piece wherever the joint allows:

| Feature | Relief with `auto` | Why it is hidden |
|---|---|---|
| `slot` (egg-crate, cross-lap) | `tbone` into the **slot bottom** | the lobes lie in the strip the crossing sheet passes through, so its body covers them on both faces |
| `mortise` (through) | `tbone` into the **short end walls** | the lobes lie under the tab's shoulders on the entry face; they show on the exit face |
| `housing` (blind) | `tbone` into the **short end walls**, cut as a pocket at the housing's depth | covered by the shoulders and nothing goes through: invisible |
| `finger_edge`, `tab` shoulders, `notch` | `dogbone` with allowance | no wall is covered by the mate; the allowance keeps the gap small |
| `captive_nut` | `dogbone` with `nut_allowance` (default 0.5 mm) | not hidden; nut corners are chamfered, so a small relief seats the nut |

- "Hidden" needs the mate to have a shoulder at least as long as the lobe (r − e) beyond each tab end. With a mate
  (§5.7) the check verifies it (warning if not); without one the report says "hidden if the entering part's shoulder
  covers 1.9 mm beyond each end".
- `corners: dogbone` or `tbone` uses that style everywhere (a `tbone` cuts into the wall `auto` would choose; where
  `auto` would choose a dogbone, the longer wall is cut, on equal lengths the one after the corner in contour order);
  a feature can override `corners`.

### 7.6 Kerf compensation

`kerf` [mm] (default 0; used only with `process: laser`, by users whose laser software does not compensate, e.g.
0.15): outer contours grow by kerf / 2, holes and pockets shrink by kerf / 2. Done last, on each whole contour, by
offsetting each line and arc (an offset arc is an arc) and intersecting neighbours, falling back to a Shapely mitre
buffer with `refit_arcs` when a contour self-intersects after offsetting. Router CAM offsets the tool itself.

Kerf compensation has to stay within the budget of §12.4 at 50 000 segments, so it is partitioned in space:

- **By part and by contour.** Kerf is the last step of each part's chunk (§12.4). A contour's offset never reads
  another contour, so a part whose input did not change is not offset again.
- **Self-intersection through a spatial index.** Whether an offset contour self-intersects is decided with a spatial
  index over its offset segments: a grid hash with about one segment per cell, or Shapely's STRtree. Only segments
  whose boxes overlap and that are not neighbours are tested, so the test costs about n log n for n segments, not n².
  The Shapely fallback (n log n) runs only on contours that fail the test, one contour at a time.

### 7.7 Test coupon and the built-in font

`slotfit coupon` (and a button in the GUI) writes a test set for the chosen thickness t, process, tool, corners and
material, parts laid out in a row 5 mm apart:
- a **comb**: a strip 40 mm high and 12 pitches long with 11 slots from the edge, 15 mm deep, widths t − 0.10 …
  t + 0.40 in 0.05 steps, pitch max(12 mm, 3t), the first slot centred one pitch from the end, each labelled below with
  its clearance (`-0.10` … `+0.40`), 3 mm high on the engrave layer;
- a **test strip** 20 × 80 mm to push into the slots and mortises;
- router only: a strip 40 mm high with five mortises t + 0.10 wide and 20 mm long, 30 mm apart, with
  `corner_allowance` 0, 0.1, 0.2, 0.3, 0.4 (labelled), and one blind housing t + 0.10 × 20 mm, t / 2 deep, with hidden
  reliefs.

Widths are exact (no fit clearance); reliefs and kerf are applied as for any design.

Labels use a **built-in single-stroke font** (`font` module): A–Z, 0–9 and `+ - . = / _ :`, drawn as lines on the
engrave layer, cap height as requested. Unsupported characters are left as gaps.

### 7.8 Checks after regeneration

Run on every result, shown in the problems list and the viewer, and written to the report. **E** = error (§2.1 exit
code 1), **W** = warning.

- E: a contour is invalid or open after adjustment; a conflict or a regeneration failure (§6.8), with every feature
  of its joint that was rolled back with it;
- E: two features of a part overlap; W: they come closer than `min_web` (§11.2);
- W: a feature closer to the outer edge than `min_web` (linked features at k = 0.5 exempt);
- W: parts that did not overlap on input now overlap (they grew); the report suggests `one_file_per_part`;
- router — E: a slot, mortise or housing narrower than `tool_diameter + 0.1`; E: a captive-nut cross-cut narrower than
  the tool; W: a relief that does not fit (fell back to a dogbone, or no room); W: an enabled feature corner without
  relief ("this corner will be round: r = 3 mm");
- blind housings — E: depth more than the own sheet's target − 1.5 mm; W: the mate's tab not shortened (no mate);
  W: hidden reliefs not covered by the mate's shoulder;
- captive nuts — E: the cross-cut leaves the part; W: it comes closer than `min_web` to the edge;
- W: every feature skipped (`ambiguous`, `not_adjustable`, disabled), with the mates left out with it (§6.8); W: a
  failed or skipped feature without a mate (its partner may have been adjusted); W: the position links that are off,
  listed;
- E: the result does not have the same number of parts, holes, pockets and loose chains as the input.

Checks that compare features or parts with each other (overlaps, `min_web`, parts that now overlap) query a spatial
index of bounding boxes grown by `min_web`; they never test all pairs. A part's own checks run in its chunk (§12.4);
the checks across parts run after all chunks.

A result with errors can still be exported (the user may know better), but the export says so, and `slotfit fit`
exits 1 unless `--force` is given.

## 8. Output

### 8.1 Files and depth layers

- **DXF** (R2010, ezdxf, fixed metadata), lines and true arcs, closed contours as LWPOLYLINEs with bulges, `$INSUNITS`
  4 (mm).
- **SVG** in mm (`width="…mm"`, `height="…mm"`, viewBox in mm), Y flipped back to SVG's down, stroke width 0.1 mm, no
  fill, arcs as SVG arcs, 4 decimals.
- **Layer naming is a template**, `export.layers`, with tokens `{kind}` (`cut`, `cut_inner`, `pocket`, `pocket_back`,
  `engrave`, `loose`), `{depth}` (`%g`, e.g. `6` or `6.5`), `{part}`. Presets:

  | Preset | outline | inner cut-outs | pockets | back pockets | engraving | loose |
  |---|---|---|---|---|---|---|
  | `cam` (default for routers) | `OUTLINE` | `CUT_IN` | `POCKET_Z{depth}` | `BACK_POCKET_Z{depth}` | `ENGRAVE` | `LOOSE` |
  | `simple` (default for lasers and none) | `CUT` | `CUT` | `POCKET_{depth}MM` | `BACK_POCKET_{depth}MM` | `ENGRAVE` | `LOOSE` |
  | `custom` | `export.custom.outline` … one template string per kind, tokens allowed | | | | | |

- SVG: one group per layer (`inkscape:groupmode="layer"`, `inkscape:label` = layer name, `id` = layer name), and **one
  colour per layer**: cut and outline `#ff0000`, inner cut-outs `#ff0000`, engrave `#0000ff`, loose `#ff00ff`, pocket
  depths in order of depth from `#00a000`, `#00a0a0`, `#a0a000`, `#a000a0`, `#606060` (then repeating), back pockets
  `#ff8000`, listed in the report ("#00a000 = pocket 6 mm"). DXF layers get the matching true colour.
- Engrave geometry on the engrave layer; other pass-through entities on their original layers (SVG: a group named
  after the source layer).
- Parts keep the positions they had in the input. `merge_shared_lines: true` merges edges that were shared on input
  and are still identical after adjustment back into one (common-line cutting).
- `one_file_per_part`: one file per part, as for `part-dxf` but in the chosen format.

### 8.2 Alongside
- `report.md`: input, units and scale, repairs, thickness groups, settings, every feature with its before/after size
  and position, every blind housing and the tab to shorten, the layer and colour legend, every problem with severity,
  every skipped feature.
- `compare.svg`: the original as a grey ghost under the result, features coloured as in the viewer.
- `.slotfit.yaml`: the project file (§11.1), so the same conversion can be repeated or batch-run.

### 8.3 Per-part files for CAM

`--format part-dxf` writes each part as its own DXF on the `cam` preset, moved so its bounding box starts at (0, 0),
for CAM and nesting software that takes one part per file. An exporter plugin like any other (§12.3).

## 9. GUI

### 9.1 Stack

A single-page NiceGUI app, opened in the browser. Forms are generated from the Pydantic settings models by slotfit's
own `forms` package (§12.2). The viewer's pan/zoom is a small hand-written JavaScript component shipped with the
package (no CDN, so it works offline and online alike). The core, the CLI and the tests of the core do not import
NiceGUI.

### 9.2 Layout

*Figure: [ui-layout.svg](img/ui-layout.svg) · explained in [CHOICES.md](CHOICES.md#14-the-page).*

One page: a top bar (file name, Open, New from template, Save project, Coupon, Export), and three areas:

- **Left: four numbered steps**, top to bottom: ① File (parts, units, repairs, consent offers, **Drawing quality**,
  the page picker for multi-page PDFs, bodies skipped from STEP), ② Design thickness (estimate, alternatives, add
  group), ③ Your sheet (target, fit, keep outer/inner size; one row per group), ④ Machine (process, tool, corners,
  allowance with the visible gap, kerf for lasers, ▸ Advanced). Steps ③ and ④ are all most files need. With a
  template, ① is the template's form and ② disappears.
- **Centre: the viewer**, always showing the result with highlights; toggles under it: original, features, reliefs,
  problems, dimensions, tag mode, fit view.
- **Bottom: tabs** Features, Problems, Repairs as sortable lists. Clicking a row zooms to it and selects it; clicking
  in the viewer selects the row.

Viewer colours (each with a second cue: dash pattern or hatch, and a legend): slot/mortise/housing blue `#2563eb`,
finger edge orange `#ea580c`, tab/notch purple `#7c3aed`, captive nut teal `#0d9488`, reliefs dark red `#b91c1c`,
problems red `#dc2626` (thick), skipped amber `#d97706`, pockets shaded grey by depth, pass-through grey `#9ca3af`,
loose magenta `#c026d3` with end markers, original ghost light grey dashed.

### 9.3 Viewer

- Server-rendered SVG (a pure function `render(result, options) -> str`), each feature, corner and problem a group
  with a `data-id`. The JS component does pan/zoom (wheel, drag, pinch) and reports hover/click ids back.
  Re-renders replace the drawing without losing the view.
- **Hover** a feature: a tooltip ("Slot · 3.02 → 4.10 mm wide · 22 mm deep · centre · confidence 0.95") and its mates
  highlighted.
- **Select** a feature: the left panel shows its override form (enabled, anchor, own clearance, corners, Blind and
  depth for routers, position link, screw size and length for captive nuts), and the viewer shows its dimensions
  before and after. "Reset to group" clears the overrides. Selecting a part shows its sheet (§5.2).
- **Tag mode** (✎ or `T`, §5.5): click two edges to tag a feature, click a corner to mark it; Esc leaves the mode.
- **Original** toggle: the input as a grey ghost under the result; Space flips between input and result.
- Keys: `F` fits the view, `Esc` clears the selection, `↑/↓` walks the feature list, `T` tag mode, Space before/after.

### 9.4 Behaviour

- Drop a file anywhere, or Open. A file with no thickness features still opens: the summary says so and offers to type
  the design thickness or tag features.
- Every valid edit re-runs adjust → corners → kerf → check in the background after 0.3 s of quiet and redraws; import,
  repair and detection re-run only when their own settings change (§12.1). A spinner on the viewer, never a frozen
  page; background errors are shown, never swallowed.
- Reading a STEP/IGES file or converting a file shows its progress and a Cancel button. The work runs in the process
  pool or the converter worker, never in the page's process (§4.1.6, §4.1.7).
- Offers that need consent (unit scale, closing larger gaps, straightening a hand-drawn drawing, a pocket depth to
  type, keep outer/inner size) appear as one-click notices at the top of step ①.
- Open accepts every format of §4.1; one that needs a missing program or extra says what to install.
- Nothing is written until Export or Save project. Export opens a dialog: format, layer preset, file name, what to
  include (design, report, compare, project), and the problems if there are any ("Export anyway").
- A `<stem>.slotfit.yaml` next to the file (local) or uploaded with it (online) is offered for applying.
- Empty state: a drop zone, *New from template*, and the two samples (§4.7).
- The **standard flow** (open the box sample → thickness 4 → process router → Export) takes at most five
  interactions; a GUI test holds this.

## 10. Running local and online

slotfit is local first, built to online rules from the start, so a public instance is a deployment, not a rewrite.

| | Local (`slotfit`) | Online (`slotfit serve --public`) |
|---|---|---|
| Listens on | `127.0.0.1`, opens the browser | `0.0.0.0` behind a reverse proxy (TLS there) |
| Files | upload/download; Open also reads a path; Save project writes next to the design | upload/download only; no filesystem access at all |
| State | per browser tab | per browser tab; nothing global, nothing shared between visitors |
| Kept | while the tab is open | uploads and results deleted when the tab closes or after `--session-ttl` (1 h) |
| Limits | none | `--max-upload` 10 MB, 100 000 segments, `--job-timeout` 10 s per step, `--max-jobs` 4 per instance (more wait in a queue with a notice) |
| Preferences | the browser's own `localStorage` (last process, tool, material, allowance), never server-side storage | the same, so any instance can serve any visitor |
| Converter formats | programs on this computer, sandboxed; or a converter worker (`--convert-url`) | only through the converter worker; the app never starts a program |
| Cache (STEP records, conversions) | session memory, and on disk in the user cache folder | the session's memory, deleted with it |

- All file access goes through one `Files` interface with a local and a session implementation; the core never
  touches the filesystem (it takes and returns bytes and models). `Files` also holds the cache of §4.1.6 and §4.1.7.
  Locally, that cache lives in the user cache folder: `$XDG_CACHE_HOME/slotfit` (default `~/.cache/slotfit`) on Linux,
  `~/Library/Caches/slotfit` on macOS and `%LOCALAPPDATA%\slotfit\Cache` on Windows. Online, it lives in the session's
  memory.
- The STEP topology pass and the local converter backend run only in a process pool (a pool of one for the CLI),
  never in the GUI's process. The other stages run off the page's event loop, in a thread or a per-session process
  (the builder's choice, logged in DECISIONS.md, keeping the caches of §12.1 and §12.4 usable). A new edit cancels the
  stale run at the next stage or chunk boundary; online, a stage that exceeds `--job-timeout` is stopped there and
  reported.
- Online: a short privacy note on the page (files are processed in memory, deleted with the session, never logged);
  logs hold no file contents or names. A `/health` endpoint returns `ok`.
- Uploads go through the same importers as local files. Their safety rules (nothing outside the file, cleaned SVG,
  size limits; §4.1, §4.1.2) hold locally and online alike.
- Two Docker images ship with v1, so the public app stays small and the programs that parse untrusted files run
  apart from it:
  - `Dockerfile`, the app: python:3.14-slim, uv, the `step` extra, plus the shared libraries its wheel loads (the build
    imports OCP to check them). It has no Inkscape, Xvfb or Ghostscript. It runs `slotfit serve --public`.
  - `Dockerfile.convert`, the converter worker: python:3.14-slim, uv, slotfit without extras, and Inkscape, Xvfb, xauth
    and Ghostscript from the distribution. LibreDWG's `dwg2dxf` is included if the distribution has it; otherwise DWG
    is listed as unavailable. It runs as a non-root user with `slotfit convert-worker --host 0.0.0.0`.
  - `compose.yaml` runs both. The app publishes its port and starts with `--convert-url http://convert:8081`. The worker
    has no published port and sits on an internal network with no route out. It has a read-only root filesystem with
    a temporary `/tmp`, all capabilities dropped, `no-new-privileges`, a 1 GB memory limit, and a `--timeout` equal to
    the app's `--job-timeout` × 3.
  - The app also runs without the worker; then the converter formats are listed as unavailable.
- **Several app instances.** A tab's state lives in the process that served its page, and NiceGUI talks to the tab
  over a websocket. Every request of a tab (the page, the websocket and its uploads) must therefore reach the same
  instance: sticky sessions. That is the price of one simple process per tab. Two ready presets in `deploy/` pay it,
  and the README's deployment section explains both:
  - `deploy/compose.traefik.yaml` (recommended) is an override for `compose.yaml`. It adds a Traefik service (pinned
    version) in front of the app. Stickiness is by cookie (`slotfit_lb`, HttpOnly, Secure, SameSite=Lax); Traefik
    passes websocket upgrades by default. HTTPS comes from an ACME resolver (`SLOTFIT_DOMAIN`, `SLOTFIT_ACME_EMAIL`),
    HTTP is redirected to HTTPS, and the app no longer publishes its own port. Run it with
    `docker compose -f compose.yaml -f deploy/compose.traefik.yaml up --scale app=3`.
  - `deploy/nginx.conf`, with `deploy/compose.nginx.yaml` that runs it, is for sites that already use nginx:
    - an upstream with `ip_hash` (open-source nginx has no sticky cookie);
    - `proxy_http_version 1.1`, with the `Upgrade` and `Connection` headers set from a `map`;
    - the `Host`, `X-Forwarded-For` and `X-Forwarded-Proto` headers;
    - `client_max_body_size` above `--max-upload`, and read timeouts longer than the websocket ping interval;
    - TLS with certificate paths to fill in.
    Its limit is stated in the file's comments and in the README: a visitor whose IP address changes mid-session (a
    phone moving between networks) lands on another instance and loses the session.
  - Instances are disposable. A tab whose instance stops, or that lands on another instance, shows "This session has
    ended — reload to start again"; nothing was stored. Converter workers are stateless and scale freely behind
    their compose service name.

## 11. Configuration

### 11.1 Project file

One YAML file per design, `<stem>.slotfit.yaml`: the GUI's Save project and the CLI's `--project`. Only values that
differ from the defaults are written (with the format key always first). The first key, `slotfit: 1`, names the format
and version; a file without it, or with another value, is refused (exit 2) rather than read as defaults. Short forms are
accepted and written: `size: 200x150x100`, `fit: 0.12` (= custom with that clearance).

```yaml
slotfit: 1
source: {file: box-3mm.svg, sha256: 9f2c…}       # or: {template: finger_box}
layers:
  - {match: "ENGRAVE*", as: engrave}
  - {match: "#00ff00", as: pocket, depth: 6}
repair: {close_offered_gaps: true}
groups:
  - {name: 3 mm sheet, design: 3.0, design_gap: 3.0, target: 4.0, anchor_asked: true}
machine: {process: router, corners: auto, corner_allowance: 0.2}
features:
  - {key: 5b1e0c7a, enabled: false}              # a decorative cut-out that looked like a slot
  - {key: 77a0d2f1, blind: true, depth: 9}
  - {key: 1c93aa04, position: {mode: manual, edge: 3, reference: centre, k: 0.5}}
  - {key: 3e9d01b2, mate: c41f7a90}              # a tab edge linked by hand to the mortise it enters
manual:
  - {kind: slot, edges: [a81f2c03, 0b7d1144]}
corners:
  - {key: 4f00aa12, mode: none}
export: {format: dxf, layers: cam}
```

If `source.sha256` does not match the opened file, a warning says so and overrides are matched by key as usual.

### 11.2 Tolerances (`tolerances`)

`quality` (one field in step ①) picks a column; any single tolerance can still be set (Advanced, `0` = from
`quality`; a hand-set `match_tolerance` is in mm).

| Name | precise | normal (default) | rough | hand_drawn | Meaning |
|---|---|---|---|---|---|
| `min_segment` | 0.001 | 0.001 | 0.001 | 0.001 | shorter segments are dropped [mm] |
| `dedupe_distance` | 0.005 | 0.01 | 0.1 | 0.3 | overlapping segments this close are one [mm] |
| `straighten_tolerance` | 0.005 | 0.01 | 0.15 | 0.5 | a run of segments this close to a line becomes the line [mm] |
| `arc_fit_tolerance` | 0.005 | 0.01 | 0.1 | 0.3 | a run this close to a circle becomes an arc [mm] |
| `curve_tolerance` | 0.01 | 0.01 | 0.01 | 0.01 | splines and Béziers flattened this closely [mm] |
| `angle_snap` | 0.05 | 0.1 | 2 | 5 | lines this close to the dominant directions are made exact [°] |
| `parallel_tolerance` | 0.2 | 0.5 | 3 | 6 | walls this close count as parallel (and are made parallel, §4.2) [°] |
| `join_tolerance` | 0.01 | 0.05 | 0.3 | 1.0 | ends joined automatically [mm] |
| `max_gap` | 0.2 | 0.5 | 1.5 | 3.0 | larger gaps up to this are offered, not closed [mm] |
| `cluster_bandwidth` | 0.05 | 0.1 | 0.25 | 0.5 | thickness clustering (§5.2) [mm] |
| `match_tolerance` | max(0.1, 3 %) | max(0.15, 5 %) | max(0.3, 10 %) | max(0.5, 15 %) | a measure belongs to a group [mm, % of design] |

Not part of the presets: `thickness_min` 0.8 and `thickness_max` 30 [mm] (plausible sheet thicknesses),
`size_min` 5 and `size_max` 3 100 [mm] (plausible longest side of a whole design, for the unit guess, §4.1.8),
`min_confidence` 0.5 (below this a feature or link starts off), `lead_in_max` 1.5 [mm] (longest slot lead-in skipped
by matching), `min_web` 0 [mm] (0 = max(1.5 mm, 0.5 × target); the thinnest web the checks accept, §7.8).

### 11.3 Stock thicknesses and hardware

- `stock` (editable list): 1.5, 2, 3, 4, 5, 6, 8, 9, 10, 12, 15, 16, 18, 19, 22, 25 mm and 1.5875, 3.175, 4.7625,
  6.35, 9.525, 12.7, 15.875, 19.05 mm (1/16″ … 3/4″). A value is **near** a stock thickness when within
  max(0.1 mm, 3 %) of it. Used only for the score bonus (§5.2), the unit guess and the summary (§4.1.8).
- `hardware` (editable list, marked "verify for your hardware"), ISO 273 medium clearance holes and ISO 4032 nuts:

  | size | clearance | nut across flats | nut thickness |
  |---|---|---|---|
  | M2.5 | 2.9 | 5.0 | 2.0 |
  | M3 | 3.4 | 5.5 | 2.4 |
  | M4 | 4.5 | 7.0 | 3.2 |
  | M5 | 5.5 | 8.0 | 4.7 |
  | M6 | 6.6 | 10.0 | 5.2 |

### 11.4 Settings reference

The complete project model, with defaults. Everything not named in §1.3's default form is Advanced in the GUI.

```yaml
slotfit: 1
source:     {file: "", sha256: "", template: ""}            # template: "" | finger_box | tray | egg_crate | tab_box
templates:                                                   # settings of each template; only source.template is used
  finger_box: {size: 200x150x100, sizes: outside, thickness: 3.0, finger_width: 0, top: closed,
               finger_count: 0, labels: false, part_spacing: 5.0}
  tray:       {size: 240x160x60, sizes: outside, thickness: 3.0, rows: 2, columns: 3,
               divider_height: 0, finger_width: 0, part_spacing: 5.0}
  egg_crate:  {size: 300x200x60, thickness: 3.0, cells_l: 4, cells_w: 3, overhang: 10.0, part_spacing: 5.0}
  tab_box:    {size: 200x150x100, sizes: outside, thickness: 3.0, tabs_per_edge: 0, fastening: none,
               tab_width: 0, tab_pitch: 0, screw_length: 0, part_spacing: 5.0}   # screw_length 0 = 16 (M3) / 20 (M4)
units: auto            # auto | mm | cm | in | px96 | px90 | px72 | scale
scale: 1.0             # used when units: scale
import: {page: 1, part_spacing: 5.0, flat_angle: 0.5, flat_distance: 0.01}   # converter programs: §11.5
layers: []             # LayerRule {match: "", as: cut, depth: 0.0}
repair: {drop_degenerate: true, dedupe: true, straighten: true, refit_arcs: true, merge_collinear: true,
         snap_angles: true, join: true, split_shared: true, orient: true, close_offered_gaps: false, keep_existing_reliefs: false}
tolerances: {quality: normal, …}   # §11.2; every other field 0 = from quality
detect: {design: 0.0, min_cluster_size: 3, fit_pairing: 0.0, group_score_ratio: 0.3}   # design 0 = detect; fit_pairing 0 = auto
groups: []             # filled by detection; Group fields in §6.1 (target 0 = design)
parts: []              # PartSheet {part: "P1", sheet: ""}  ("" = the first group)
machine: {process: laser, tool_diameter: 6.0, relief_extra: 0.05, material: wood, corners: default,
          corner_allowance: -1.0, nut_allowance: 0.5, relief_on: feature_corners, kerf: 0.0,
          bottom_clearance: 0.2, slot_extra_depth: 0.0}
          # corners: default (= by process) | auto | dogbone | tbone | none; corner_allowance -1 = by material
features: []           # FeatureOverride, below
manual: []             # ManualFeature {kind: slot, edges: ["", ""]}
corners: []            # CornerOverride {key: "", mode: relief}   mode: relief | none | fillet
export: {format: same, layers: default, merge_shared_lines: false, one_file_per_part: false,
         report: true, compare: true, project: true,
         custom: {outline: "OUTLINE", cut_inner: "CUT_IN", pocket: "POCKET_Z{depth}", pocket_back: "BACK_POCKET_Z{depth}",
                  engrave: "ENGRAVE", loose: "LOOSE"}}
          # format: same | dxf | svg | part-dxf; layers: default (= by process) | cam | simple | custom
stock: [ … ]           # §11.3
hardware: [ … ]        # Screw {size: M3, clearance: 3.4, nut_af: 5.5, nut_t: 2.4}
```

`FeatureOverride {key: "", enabled: true, width_anchor: group, depth_anchor: group, own_clearance: false,
clearance: 0.0, corners: group, blind: false, depth: 0.0, depth_rule: fixed, position: {mode: auto, edge: 0,
reference: centre, k: 1.0}, screw: auto, screw_length: 0.0, keep: screw_length, mate: auto}` — `group` / `auto` /
`0` mean "follow the group or detection"; `position.mode`: auto | off | manual; `depth_rule`: fixed | fraction;
`mate`: auto (as detected) | none (no mate links) | the key of a feature on another part (replaces the detected links
with a link to that feature; links work both ways, §5.7).

### 11.5 Host settings (not in the project file)

Some settings belong to the computer or the deployment, not to a design. They form one Pydantic model,
`HostSettings`, read from environment variables and from the command-line options named below, never from a project
file. A project file that came with a download therefore cannot choose a program to run or a place to send files.
`extra="forbid"` refuses such keys in a project file (exit 2).

| Variable | Option | Default | Meaning |
|---|---|---|---|
| `SLOTFIT_INKSCAPE`, `SLOTFIT_GHOSTSCRIPT`, `SLOTFIT_DWG2DXF` | — | `""` = find on `PATH` | converter program paths (§4.1.7) |
| `SLOTFIT_CONVERT_TIMEOUT` | `convert-worker --timeout` | 60 [s] | time limit of one conversion |
| `SLOTFIT_CONVERT_URL` | `--convert-url` | `""` = programs on this computer | the converter worker (§4.1.7) |
| `SLOTFIT_CONVERT_TOKEN` | — | `""` = none | bearer token between the app and the worker |

## 12. Architecture

### 12.1 Repository and package

```
pyproject.toml  uv.lock  LICENSE  README.md  Dockerfile  Dockerfile.convert  compose.yaml  .github/workflows/ci.yml
src/slotfit/
  __init__.py  __main__.py  cli.py  pipeline.py  settings.py  geom.py  parts.py  kerf.py  check.py
  render.py  report.py  font.py  files.py
  importers/ (dxf, svg, pdf, hpgl, lightburn, step)  repair/  detect/  adjust/  corners/  templates/
  exporters/  forms/  gui/
  convert/ (backend, programs, importers, worker)   optional; the only code that runs external programs (§4.1.7)
  samples/  box-3mm.svg  egg-crate-3mm.dxf
deploy/  compose.traefik.yaml  compose.nginx.yaml  nginx.conf          proxy presets for several app instances (§10)
tests/  (one test module per module; tests/corpus/ with a README; tests/make_samples.py; tests/golden/;
        tests/fixtures/ with a writer per format for the fixtures of §13)
docs/   SPEC.md  CHOICES.md  img/  diagrams/  ARCHITECTURE.md  DECISIONS.md  PROGRESS.md
```

```
importers/ (dxf, svg, pdf, hpgl, lightburn, step) + convert/ (→ svg, pdf, dxf) ─► RawDrawing ─► repair/ (steps) ─► Drawing (parts, contours, pockets, loose, pass-through)
templates/ (finger_box, tray, egg_crate, tab_box) ─────────► Drawing + Features ───────────────┐
                         detect/ (thickness, detectors, positions, mates) ─► Analysis (groups, features)
           settings (Project) ──► adjust ─► corners/ ─► kerf ─► check ─► Result
                                  exporters/ (dxf, svg, part-dxf) · render (viewer and compare SVG) · report
cli ─► pipeline ◄─ gui (page, viewer component, forms, Files)
```

| Module | Role |
|---|---|
| `geom` | `Line`, `Arc`, `Contour` (closed list of segments with stable ids and a depth), intersections, offsets, bulge ↔ arc, Shapely conversion for validity/area/containment only |
| `importers` | `Importer` protocol by suffix (and content for `.ai`); DXF, SVG, PDF/AI, HPGL, LightBurn, STEP/IGES (flat bodies, optional extra: the topology pass and body records, §4.1.6); units; layer rules; depth patterns; the format table for `slotfit formats` |
| `convert` | optional, §4.1.7: the program table, the sandboxed local backend, the worker client and the `convert-worker` server, and the converter importers registered through the entry point; imports no geometry module and no NiceGUI |
| `repair` | `RepairStep` registry; straightening, dominant directions, corner joining; quality presets and the hand-drawn offer; chaining with a spatial index; `Repair` records |
| `parts` | contours → parts with holes and pockets; numbering; validity |
| `templates` | `Template` registry; the four generators (§4.6); the test oracle |
| `detect` | candidate measures, clustering, groups; `Detector` registry; position links; mates; confidence; ids and keys |
| `adjust` | features + settings → edge moves → regenerated contours (§6.8); blind housings; captive nuts |
| `corners` | `CornerStyle` registry: relief geometry with allowance, the `auto` table, matchers for §4.4 |
| `kerf`, `check` | §7.6 and §7.8, per part chunk, with spatial indexes (§12.4) |
| `exporters`, `render`, `report` | `Exporter` registry and layer templates; the viewer/compare SVG; report.md |
| `font` | the single-stroke font (§7.7) |
| `settings` | every Pydantic model a user edits, with YAML short forms; loading and saving the project file |
| `pipeline` | `analyse(source, project) -> Analysis` and `apply(analysis, project) -> Result`, with the stage cache below and the part chunks of §12.4; `export(result, project) -> dict[str, bytes]` |
| `files` | the `Files` interface (§10) and the cache it holds (§4.1.6) |
| `forms` | Pydantic models as NiceGUI forms (§12.2) |
| `cli`, `gui` | thin; no geometry |

**Stage cache.** `pipeline` keeps the output of each stage. A stage re-runs only when one of its inputs changes, and
then the stages after it run too. Every stage is a pure function of its inputs, so the cache never changes a result.

| Stage | Inputs besides the previous stage's output |
|---|---|
| read | the file's bytes, `import.page`, `units`, `scale`, `curve_tolerance`. The STEP/IGES topology pass and conversions have their own cache keys (§4.1.6, §4.1.7), so a re-read repeats them only when their keys change |
| flatten (STEP/IGES) | `import.flat_angle`, `import.flat_distance`, `import.part_spacing` |
| classify | `layers` |
| repair, parts | `repair`; the repair tolerances `min_segment`, `dedupe_distance`, `straighten_tolerance`, `arc_fit_tolerance`, `angle_snap`, `join_tolerance`, `max_gap` |
| detect (with the unit guess) | `detect`, `manual`, `stock`, `hardware`, `groups[].design` and `design_gap`, `size_min`, `size_max`; the matching tolerances `parallel_tolerance`, `cluster_bandwidth`, `match_tolerance`, `thickness_min`, `thickness_max`, `min_confidence`, `lead_in_max` |
| apply, per part chunk (§12.4) | the rest of `groups`, `parts`, `machine`, `features` (`mate` included: it changes joints, not detection), `corners`, `hardware` |
| render, export | the viewer toggles; `export` |

`quality` changes tolerances, not stages. It re-runs repair and what follows when a tolerance it sets changes. It
never re-runs the read stage, because `curve_tolerance` is the same in every preset.

### 12.2 Forms

`slotfit/forms/` turns the Pydantic settings models into NiceGUI forms, so a new setting needs no UI code:

- `fields`: markers for `Advanced` fields, sliders and dropdowns (from `Literal`s or a supplied list); units read from
  `[brackets]` in field descriptions and shown after the input;
- `panel`: `SettingsPanel(model, on_change)` — a form for a nested model with `on_change(model)` after every valid
  edit (debounced 0.3 s, §9.4), list fields with add/remove, inline validation errors on the field, a read-only mode, an
  Advanced switch, and open/closed sections remembered per tab;
- `storage`: YAML load/save with the format-key check of §11.1 and crash-safe writes (write to a temporary file in the
  same folder, then rename).

It is small, tested on its own (models in, events out), and has no knowledge of geometry.

### 12.3 Extension points

Every registry is a dict filled by the package itself and by Python **entry points** (`slotfit.importers`,
`slotfit.repairs`, `slotfit.detectors`, `slotfit.corners`, `slotfit.templates`, `slotfit.exporters`). A plugin is a
class with a `key`, a `label`, a Pydantic `Settings` model (shown in Advanced automatically) and one method. Built-in
plugins' settings are the fields of §11.4; how a third-party plugin's settings join the project model is the builder's
choice (DECISIONS.md). A plugin that fails to load is an error naming it, never skipped. Unknown keys give "unknown X
'y'; known: a, b, c". slotfit's own converter importers (§4.1.7) are registered through the `slotfit.importers` entry
point too, so the package itself uses the plugin path.

### 12.4 Performance targets

On a laptop:

| Design | open + repair + detect | apply (adjust + corners + kerf + check) + render, after an edit |
|---|---|---|
| 5 000 segments | < 1 s | < 150 ms, so the preview follows typing |
| 50 000 segments | < 10 s | < 1.5 s |

Cost grows about linearly with the number of segments, never with its square. Three rules keep it so:

- **Part chunks.** Apply runs in two passes. First, every feature turns into edge moves (§6.8). This pass is cheap,
  and it is the only one that crosses parts (a blind housing shortens its mate's tab, §6.6). Then the moves are grouped
  by part, and each part is a **chunk**: regenerate → corners → kerf → the part's own checks. A chunk reads nothing
  outside its part and its moves. Its result is cached by a digest of its input (the part's contours, its edge moves,
  and the settings it uses), so an edit re-runs only the chunks whose input changed. A feature that fails in its
  chunk rolls back its joint (§6.8), which can withdraw moves on other parts; those parts' chunks run again, until no
  feature fails. The checks across parts run after the chunks. In v1 the chunks run one after another; they share
  nothing, so a later version can run them in parallel.
- **Spatial indexes, never all pairs:** for chaining (§4.2), for kerf's self-intersection test (§7.6), and for the
  checks between features and between parts (§7.8).
- **Stage cache** (§12.1): a setting re-runs only its own stage and the ones after it. A STEP/IGES file's topology
  pass and a file's conversion run once per file (§4.1.6, §4.1.7).

Tests use generated designs of 5 000 and 50 000 segments: many parts with features, plus one part whose outline alone
has 20 000 segments, with kerf on. They check that:
- every measured time is below 3 × its budget (CI machines are slower than a laptop);
- after a thickness change (every chunk re-runs), the 50 000-segment apply time divided by the 5 000-segment one stays
  below 20, taking the median of three runs. Linear cost gives 10 and quadratic 100, so this holds on any machine;
- with counting stubs, an edit of one feature's override re-runs exactly the chunk of its part (and of its mate's part,
  if the edit reaches the mate);
- with counting stubs, changing Drawing quality or a detection tolerance on a STEP file runs no topology pass.

## 13. Quality bar

- **Template oracle (the main test).** For each template and random sizes and thicknesses (`hypothesis`, fixed
  derandomised profile in CI; the builder picks ranges in which every segment, web and tab is at least 2 × max(t₁, t₂)
  long, and logs them): generate at t₁ with **explicit** values (finger count, tabs per edge, tab width, tab pitch —
  `auto` values change with t), export to DXF and SVG, re-open as a file, detect, re-fit to t₂ (keep_outside with
  `sizes: outside`; keep_inside with `sizes: inside`), and compare with the template's own output at t₂: same set of
  segments within 1e-6 mm, same features by kind and count, same position links. Tray: walls and bottom exactly except
  the divider mortises; dividers, their mortises and cross-laps within |t₂ − t₁| (§4.6).
- **Messiness fixtures.** The template outputs, corrupted on purpose: lines split and doubled, gaps up to 0.3 mm,
  arcs polygonised, curves as splines, parts in blocks, mirrored inserts, inches, SVG at 72/90/96 dpi with nested
  transforms, shared edges, pockets on colour layers. Each must repair to the clean design and detect the same
  features.
- **Hand-drawn fixtures.** Template outputs made to look drawn by hand, from a fixed seed: every line replaced by a
  polyline whose points wander up to 0.1 mm (`rough`) or 0.4 mm (`hand_drawn`) from it, directions off by up to 1.5° /
  4°, the whole part rotated by 17°, corners with overshoots and gaps up to 0.25 / 0.9 mm (inside `join_tolerance`),
  and one outline traced as wobbly Béziers. With the matching quality each must repair to closed parts, detect the
  same features, and after re-fitting have exactly straight, parallel slot walls; the geometry lies within 2 ×
  `straighten_tolerance` of the clean template's. The hand-drawn offer (§4.2) appears for them and not for the clean
  outputs.
- **Formats.** Each template part set is written by test-side writers as DXF, SVG, PDF, HPGL and LightBurn and must
  import to the same geometry (within 0.01 mm; HPGL within its 0.025 mm unit). STEP/IGES: the templates' parts are
  extruded to bodies with OpenCASCADE (one with a pocket from the top, one with a pocket from the back, one chamfered,
  i.e. not flat, inside an assembly with a placement) and must import as the same parts with the right thickness,
  pockets and back pocket, and the chamfered body listed as skipped. A counting stub around the topology pass shows
  it runs once per file. After opening, changing Drawing quality, `cluster_bandwidth`, `match_tolerance`, `flat_angle`,
  `part_spacing`, the thickness or the machine settings runs no second pass. Re-opening the same bytes in the session
  runs none, and neither does re-opening them locally after a restart (from the disk cache). A corrupted cache entry
  is rebuilt without an error.
- **Converters.** Tested with a stand-in program on `PATH` that writes a known SVG/PDF/DXF and records what it was
  given. This covers the arguments, the timeout, the failure message, the `xvfb-run` wrapper and the sandbox: the clean
  environment, the temporary `HOME`, the process tree ended on a timeout (no child left behind), and the folder
  deleted. The worker runs the same stand-in behind `slotfit convert-worker` on a free port. Its tests cover a round
  trip, every error answer, the token, the size limit, and a client result byte-identical to the local backend's.
  With the programs installed, EPS, WMF and EMF fixtures exported from a template SVG by Inkscape (export needs no
  display) must import to the same geometry, EPS through Ghostscript and WMF/EMF through Inkscape. A real CorelDRAW
  file and a DWG file cannot be generated with open tools: `tests/fixtures/external/` runs any `.cdr`/`.dwg` placed
  there with an expectation file, like the corpus.
- **Environment-dependent tests** are marked `needs_inkscape`, `needs_ghostscript`, `needs_step`, `needs_dwg2dxf` and
  skip **only** when that program or extra is missing — that is not weakening a test. The full CI job installs
  Inkscape, Xvfb, Ghostscript and the `step` extra, so they run there.
- **Import boundary.** A test reads the imports of every module in `src/slotfit` with `ast` and checks these rules:
  - only `slotfit.convert` imports `subprocess`;
  - `slotfit.convert` is reached only through its entry point, and from `cli` for the `convert-worker` command;
  - `slotfit.convert` imports no geometry module and no NiceGUI;
  - only the STEP topology pass imports OCP;
  - only `gui` and `forms` import NiceGUI.
- **Performance.** The tests of §12.4.
- **Reliefs.** Unit tests of the relief formulas against the numbers in §7.4 and CHOICES.md's table; a design with
  dogbones for 6.35 mm, re-targeted for 6 mm with u = 0.2, has only the new reliefs; `auto` puts each style where §7.5
  says.
- **Blind and nuts.** A `tab_box` whose wall mortises are made blind shortens every mated bottom tab; an M3 `tab_box`
  re-fitted keeps the screw length reaching the nut.
- **Joints.** An `egg_crate` strip edited so that two of its slots are 0.3 mm apart is re-fitted 1 mm thicker, so the
  web between the slots would flip. The failing slots and every mate of theirs keep their original geometry; the
  error lists each joint; and `fit` exits 1. Switching off one feature of a mated pair leaves its mate unchanged, with
  a warning. `mate: none` lets the other feature adjust alone. Every template feature has its mates, and the template
  oracle never rolls a joint back.
- **Hostile files.** The fixtures are SVGs with a billion-laughs DTD, an external entity, `<image>`, `<use>` and CSS
  `url()` pointing at `http://` and `file://` URLs, `<script>`, `<foreignObject>`, an `on…` attribute and an `.svgz`
  bomb, plus a LightBurn file with an entity bomb and a DXF with an external reference. Each is refused with its
  message or imports with the references counted. Meanwhile a guard fails any socket connection, and any file open
  outside the test's input, so a test shows that nothing is fetched. The viewer's SVG of these files contains no
  script, event attribute or external reference.
- **Unit guess.** Fixtures: the messiness fixtures in inches and at 72/90/96 dpi (one offer each); a mm design declared
  as inches (offer ÷25.4); a 600 × 400 mm design with 1 mm slots (no inch offer, since at ×25.4 it would be 15 m
  wide); a design whose thickness is between 3 mm and 1/8″ (no offer; both stock sizes named); and a STEP file
  (never offered).
- **CLI.** Every command and exit code; `fit` output names; the input never overwritten; the same run twice gives
  byte-identical files; GUI export and CLI `fit` give byte-identical files for the same project.
- **Real files.** `tests/corpus/` runs every file present there against an expectation file next to it
  (`<name>.expect.yaml`: parts, features per kind, design thickness). The repository ships copies of the two samples
  there as the first entries; real downloaded designs are added later by their owners — no code change needed.
- Golden output files for DXF and SVG of each template (byte-identical), rewritten with `SLOTFIT_UPDATE_GOLDEN=1`.
- GUI: page tests with NiceGUI's `User` test fixture (open a sample, change thickness, see the list change, tag a
  feature, the standard flow in ≤ 5 interactions, export); one Playwright test of the viewer's hover/click (in the
  optional browser group); the online mode's limits and session isolation.
- CI on every push runs two jobs:
  - **core**: Python 3.13 and 3.14 with no extras and no external programs, as a standard user installs it. It runs
    ruff, ruff format, strict mypy and every test; the environment-dependent tests skip.
  - **full**: 3.14 with the `step` extra, Inkscape, Xvfb and Ghostscript, where those tests run.

## 14. Code conventions

- Paths as `(x, y, bulge)` vertices, as in DXF LWPOLYLINE, so arcs survive import, editing and export exactly;
  endpoint chaining with a close tolerance; canonical start points so ids are stable.
- DXF written with ezdxf's fixed-metadata option (no timestamps or GUIDs), so output is byte-identical.
- Registries filled by the package and by entry points, with "unknown X; known: …" errors.
- One pipeline: the GUI and the CLI produce output through the same functions.
- The GUI keeps drafts separate from saved files, works in the background after a quiet period, and never fails
  silently: every background error is shown.
- Steps with their own settings (repair steps, detectors, corner styles, templates) run in a fixed order; no
  user-reorderable pipeline.
- Docs: a one-page `docs/ARCHITECTURE.md`, a one-line-per-decision `docs/DECISIONS.md`, and `docs/PROGRESS.md` (the
  milestone checklist, kept current, so another session can continue the work).

## 15. Milestones

Build in this order; tests, ruff and mypy green after each; commit after each with the milestone in the message; tick
it in `docs/PROGRESS.md`. The CLI works from milestone 8.

1. Repo skeleton: `pyproject.toml`, uv lock, CI (the core and full jobs, §13), LICENSE, README stub,
   `docs/ARCHITECTURE.md`, `DECISIONS.md`, `PROGRESS.md`; `settings` models (§11.4) with YAML round-trip tests; the
   `forms` package with its tests.
2. `geom` (lines, arcs, bulges, intersections, offsets); `font`; the four templates (§4.6) with SVG/DXF export of a
   plain drawing; `tests/make_samples.py` and the samples.
3. DXF import (all entity types, blocks, units, depth layers), `RawDrawing`.
4. Repair steps with the quality presets, straightening, dominant directions and corner joining; part building; the
   messiness and hand-drawn fixtures; the hand-drawn offer.
5. SVG import with its cleaning (§4.1.2), units, and the unit guess with its thickness and size tests (§4.1.8); the
   hostile-file and unit-guess fixtures.
6. More formats: PDF/AI, HPGL, LightBurn, STEP/IGES flat bodies (extra `step`) with the topology pass and its cache
   (§4.1.6); the `convert` module with the sandboxed local backend (§4.1.7) for Inkscape (CorelDRAW, WMF/EMF),
   Ghostscript (EPS/PS, old AI) and `dwg2dxf` (DWG); the import-boundary test; `slotfit formats`; the format fixtures.
7. Detection: measures, clustering, groups, the seven detectors, position links, confidence, mates, ids and keys.
8. Adjustment (§6.8) with wall squaring, position links and joint rollback, passing the template oracle and the joint
   tests; layer templates;
   `slotfit inspect`, `fit`, `new`.
9. Corner styles with allowance and matchers, `auto` placement, kerf, checks, report, compare SVG; the part chunks,
   the spatial indexes and the performance tests (§12.4).
10. Blind housings and captive nuts.
11. Project files with overrides, tags and keys; `--project`.
12. GUI: layout, viewer, forms, live preview, tag mode, templates, export dialog, samples, the standard-flow test.
13. Online mode (the session `Files`, limits, session cleanup, `/health`); the converter worker (`slotfit
    convert-worker`, `--convert-url`); `Dockerfile`, `Dockerfile.convert` and `compose.yaml`; the proxy presets in
    `deploy/`; coupon, per-part exporter.
14. Finish: README (what it is, install with `uv` and nothing else, the optional converter programs or worker for
    CorelDRAW, EPS, WMF/EMF and DWG, quickstart for GUI and CLI, screenshots of the page with a sample
    made with Playwright, the safety and privacy notes, how to add corpus files), `CHANGELOG.md`, version 0.1.0 in
    `pyproject.toml`, a git tag `v0.1.0`. Nothing is published to a package index.

**Later (keep the code ready, do not build):** dovetails and angled fingers, crush ribs, whole-assembly mating,
automatic through-to-blind conversion of a whole design, more templates only by the rule of §1.3, a desktop package.

## 16. Definition of done (v1)

- All milestones ticked in `docs/PROGRESS.md`; CI green in both jobs (ruff, ruff format, strict mypy, tests), the
  core job with no extras and no external programs.
- The two samples and every template open, repair, detect and re-target correctly from the GUI and the CLI, with
  byte-identical output between the two; the corpus test passes on what is in `tests/corpus/`.
- Every format of §4.1 imports its fixtures. Converter formats do so where the program is installed, both locally and
  through the worker; the converter image has the programs, and DWG where the distribution provides `dwg2dxf`. The
  hand-drawn fixtures straighten and re-fit.
- The standard GUI flow takes ≤ 5 interactions (test).
- Every repair, skipped feature, position link and problem is visible in the GUI and the report.
- The online mode passes its limit and isolation tests. Both Docker images build, and `compose.yaml` runs them with a
  converter format (EPS) imported through the worker. If Docker is not available in the build environment, the files
  are written and the README says they were not built there.
- Both proxy presets in `deploy/` start with three app instances and the converter worker, and `nginx -t` accepts
  `nginx.conf`. Through each preset, the standard GUI flow passes ten times in a row in Playwright. Without sticky
  sessions it would fail about two times in three.
- The performance targets of §12.4 hold at 5 000 and 50 000 segments.
- The quality bar of §13 holds.

## 17. Decisions

- **Name:** slotfit (package `slotfit`, command `slotfit`).
- **Platform:** a single-page NiceGUI app; local first, online-ready (§10).
- **Forms:** slotfit's own `forms` package (§12.2); no dependency on any other application framework.
- **Licence:** MIT; all code, the templates included, is slotfit's own.
- **Templates:** four own generators with at most six visible fields each (§4.5, §4.6).
- **Hidden relief:** in blind housings, T-bones into the housing's end walls, cut at pocket depth, under the entering
  part's shoulders (§7.5). Generalised as `corners: auto`, which puts every relief where the mating part hides it.
- **Minimal reliefs:** a corner allowance that lets reliefs stop short of the true corner, for dogbones and T-bones
  (§7.4); its default comes from `material` (wood 0.2 mm, others 0).
- **Depth in output:** a layer-name template with presets, `cam` the default for routers; one colour per depth in SVG
  (§8.1).
- **Blind housings:** router only, per feature, opt-in; a mated tab is shortened (§6.6).
- **In v1:** manual tagging, position links, captive nuts, pockets in the input.
- **Depth anchor default:** `keep_outside`, with a one-click question once per file that has finger edges (§6.3).
- **Python:** ≥ 3.13, developed and shipped on 3.14; every dependency, the `step` extra included, installs on both
  (the `step` extra caps at < 3.15 for now).
- **Default process:** `laser` (most downloaded designs are laser files); the GUI remembers the last choice.
- **Formats:** native DXF, SVG, PDF/AI, HPGL, LightBurn and STEP/IGES flat bodies (optional extra); CorelDRAW and
  WMF/EMF through Inkscape, EPS/PS and old AI through Ghostscript, DWG through LibreDWG's `dwg2dxf`, as separate
  programs (§4.1).
- **Converter isolation:** external programs run only in the optional `convert` module, sandboxed, either on this
  computer or in a separate converter worker with its own Docker image. The public app never runs them and its image
  does not contain them. Their paths are host settings, never project settings (§4.1.7, §10, §11.5). OpenCASCADE stays
  in the app as the `step` extra, because it is a Python wheel rather than a system program; the process pool contains
  its crashes.
- **OpenCASCADE once per file:** a topology pass in a separate process turns a STEP/IGES file into body records. The
  records are cached by file hash; nothing after the pass calls OCP (§4.1.6).
- **Scaling:** apply runs in part chunks with a digest cache, and every pairwise test uses a spatial index, so cost
  grows linearly up to 50 000 segments (§7.6, §12.4).
- **Joints adjust together:** mated features form joints that adjust as a whole or roll back together. A rolled-back
  joint is an error, so a result whose two sides of a joint do not match is never reported as good (§6.8, §7.8).
- **Untrusted files:** importers never follow references outside the file. SVG is parsed with defusedxml and cleaned
  before svgelements sees it, the same way locally and online (§4.1, §4.1.2).
- **Unit guess:** a unit interpretation must make both the thickness and the overall size plausible; offers stay one
  click, never automatic (§4.1.8).
- **Several online instances:** per-tab state on one instance means sticky sessions. Presets for Traefik (cookie, the
  recommended one) and nginx (IP hash) ship in `deploy/`, and preferences stay in the browser (§10).
- **Imperfect drawings:** one *Drawing quality* field with four presets sets all repair and matching tolerances;
  straightening, dominant-direction squaring, corner joining and wall squaring make traced and hand-drawn files
  processable (§4.2).
