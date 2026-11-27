# Decisions

One line per decision the specification left open (SPEC: "the builder decides, keeps it simple, and logs it").
Newest at the bottom; the milestone that made it in brackets.

- [M1] Async GUI and forms tests use the anyio pytest plugin (anyio ships with NiceGUI) and NiceGUI's `user_simulation`; no pytest-asyncio.
- [M1] `Size` (the `200x150x100` short form) has fields `length`, `width`, `height`; it is one text field in forms.
- [M1] `tab_box` gets an Advanced `finger_count` (0 = auto) for its corner finger joints, because the template oracle (§13) needs explicit finger counts and §11.4 had none for it.
- [M1] Third-party plugin settings models are shown in Advanced with their defaults and are not stored in the project file in v1 (no dict fields allowed, and no plugin needs it yet).
- [M1] Project files write `hardware` and `manual` list items in full (not only non-default fields), so each item stays readable.
- [M1] Visible (non-Advanced) group fields are `target`, `fit`, `depth_anchor`; `name`, `design`, `design_gap` are shown in step ② as text, not as form fields.
- [M2] Geometry containers (`Line`, `Arc`, `Contour`, `Part`, `Drawing`) are frozen/plain dataclasses for speed at 50 000 segments; every settings model and every record a user sees (`Feature`, `Problem`, `RepairRecord`, `Offer`) is Pydantic. The shared records live in a module `model.py` (not in SPEC §12.1's list).
- [M2] An arc is held exactly as (start, end, centre, direction); a full circle is two half arcs.
- [M2] Positioned round holes (e.g. a captive nut's clearance hole) are feature records of the internal kind `hole`, so they can carry a position link and a mate; plain unlinked round holes are still not features.
- [M2] Captive-nut T-slots run `SCREW_TIP_CLEARANCE` = 1 mm beyond the screw tip (slot depth = screw_length − t + 1 from the mouth); SPEC §4.6 left the slot end open.
- [M2] `tab_box` nut position "middle of the largest gap between tabs" counts the stretches from the body's ends to the first and last tab as gaps too (with one centred tab there is no gap between tabs); on equal gaps the first along the edge wins.
- [M2] Template walls use box coordinates along the edge (front/back: box X; left/right: box Y); a mirrored back or right wall is the same through-cut part, so no mirroring is applied.
- [M2] SVG output puts the drawing's bounding-box lower-left at the page's lower-left (viewBox `0 0 W H`, no margin), so an SVG written and read again has the same coordinates when the drawing starts at the origin, as templates do.
- [M2] Pass-through layers other than engraving get colour `#000000`; pass-through images are written as their outline box (the viewer and both exporters never copy image data).
- [M2] DXF files register their CLASS entries in sorted order before writing, because ezdxf iterates a set there and the bytes would otherwise depend on Python's hash seed.
- [M3] Classification order: the user's layer rules, then the format's own hint (SVG fill-only → engrave, LightBurn fill layer → engrave, STEP pockets), then the default pocket names, default globs and stroke colour, then cut.
- [M3] A pocket layer whose name also contains `BACK` (e.g. slotfit's own `BACK_POCKET_Z6`) is read as a back pocket, so slotfit's output reads back as it was written.
- [M3] The pocket depth in a layer name is the earliest number written as `Z6`, `6MM`, `_6` or `-6`; a rule `as: pocket` without a depth also reads it from the name.
- [M3] DXF pass-through entities other than TEXT/MTEXT (DIMENSION, HATCH, LEADER) keep their virtual geometry as lines for the viewer and the output, on their original layer; IMAGE keeps its outline box (the image file is never read).
- [M4] Repair runs separately per class of geometry (through cuts; pockets per depth and side), so a pocket never joins an outline.
- [M4] Closed contours are the bounded faces of the planar graph of the repaired segments; components whose nodes all have degree 2 are taken as they are (so a self-intersecting loop is kept and reported, not lost). Faces also do `split_shared`: an edge between two faces is one copy per part. Dangling segments and bridges become loose chains.
- [M4] Straightening and arc re-fitting work on chains through nodes where exactly two lines meet; a closed chain starts at its sharpest corner. Two straightened lines meet at their intersection when it lies within 10 × straighten_tolerance of the shared point, else at the middle.
- [M4] A closed run that fits a circle becomes two half arcs split at the leftmost point (as templates and the DXF CIRCLE import write circles); arcs are merged by `merge_collinear` only up to a half circle.
- [M4] `dedupe` cuts overlapping collinear lines interval by interval (longest first) and drops arcs contained in another arc of the same circle; partially overlapping arcs are left alone.
- [M4] "Per part" for `snap_angles` and the hand-drawn measure means per group of segments whose ends lie within max(join_tolerance, max_gap) of each other (parts do not exist yet at that stage); the dominant direction is the length-weighted mean of the folded angles in the strongest window of width 2 × angle_snap.
- [M4] The hand-drawn fixtures tilt each line by up to 1.5° / 4°, capped so that its ends move sideways by at most half the corner budget; otherwise a long tilted line would leave corner gaps far beyond the join tolerance that SPEC §13 says the corners stay inside.
- [M4] The hand-drawn offer also appears for a file opened as `normal` whose offered gaps were left open, because its open ends then have a median gap above 0.1 mm — that is the measure SPEC §4.2 defines.
- [M5] The SVG importer computes millimetres per user unit itself (width/height against the viewBox, else CSS px) and hands svgelements a 1:1 viewport, because svgelements' mm-to-px factor is rounded (~1e-6 relative), too coarse for the template oracle.
- [M5] A shape with neither a stroke nor a fill is cut geometry (only fill-only shapes are an engrave hint); SVG's default black fill makes a bare `<path>` fill-only, as SVG renders it.
- [M5] A closed contour made only of arcs of one circle is normalised to two half arcs split at the leftmost point, whatever the file's split (svgelements writes quarter arcs).
- [M5] The hostile-file guard reads installed entry points (the importer registry) before it is set; that is package metadata, not a reference from the file.
- [M6] PDF layers are read by resolving the property list of each marked-content sequence (`/OC` → the group's `/Name`) in a pdfminer device; without one the stroke colour is the layer. Clipping and invisible paths (neither stroked nor filled) are ignored.
- [M6] LightBurn: Rect and Ellipse are centred on their XForm origin; both the `VertList`/`PrimList` text form (lbrn2) and the older `<V>`/`<P>` elements are read; layers C00… take LightBurn's default palette; `Scan`, `Image` and fill cut settings are engrave hints.
- [M6] The STEP/IGES topology pass writes the bytes to a temporary file inside the worker process (OpenCASCADE's readers take a file name) and deletes it; the core still only passes bytes. OpenCASCADE's console output is silenced in the worker.
- [M6] IGES files with only trimmed faces (no solids or shells) are sewn into shells (tolerance 1e-3 mm), and a free-form face whose edges are only lines along n and curves at one level along n counts as a wall extruded along n (IGES writes cylinders as B-splines).
- [M6] Body records hold coordinates with the assembly placement already applied; only floors' outer loops become pocket contours (islands inside a pocket are not modelled); a through hole is an inner loop found at the same place on both extreme faces.
- [M6] The process pool uses the `spawn` start method (a forked GUI process with threads is unsafe); progress strings come back through a manager queue.
- [M6] Converter plans (program path, DISPLAY, PATH, timeout) are resolved in the main process and handed to the worker, whose environment is a snapshot; the version is asked once per process (`--version`, in the pool). The convert package imports only the standard library, its own modules and `slotfit.workers`, and returns bytes that the core reads with its own SVG/PDF/DXF importer (`converts_to`).
- [M6] Real converter fixtures use a tab_box under 690 mm wide, because WMF keeps 16-bit coordinates at Inkscape's 1200 dpi (wider pages make Inkscape 1.2 abort); EPS/WMF/EMF are compared within 0.05 mm, the resolution of Inkscape's exports of those formats (the 0.01 mm of SPEC §13 is stated for DXF, SVG, PDF and LightBurn).
- [M6] The session cache (`cache.SessionCache`) holds the last 8 STEP record sets and the last 8 conversions; the CLI uses one per run, the GUI one per tab.
