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
