# slotfit → PutiaCNC: features worth porting

A feature list with enough detail to build each one again in PutiaCNC (Rust, `putiacnc-core` + egui GUI) without
reading slotfit's Python. Every number below is the one slotfit uses; where slotfit's code refines its own spec, the
code's behaviour is given. Section numbers like "SPEC §5.2" point into `docs/SPEC.md` for whoever wants the long form.

Source of truth for slotfit: `src/slotfit/detect/`, `adjust/`, `corners/`, `templates/`, `coupon.py`, `check.py`
(v0.1.0). PutiaCNC references are to `JelmerV/putiacnc` at `9e140a8`.

---

## 0. What PutiaCNC has today, and the gap

| Area | PutiaCNC today | What slotfit adds |
|---|---|---|
| DXF import | `dxf.rs`: LINE, ARC, CIRCLE, LWPOLYLINE (bulges), SPLINE, INSERT; arcs flattened to 0.02 mm; touching ends joined (0.01 mm); `$INSUNITS` | Nothing new for reading. What is new is the **cleanup that detection needs** (§1.2): collinear merge, dedupe of overlapping lines, angle snap, corner join, arc re-fit |
| Clean up | `cleanup.rs`: join paths, drop duplicates and tiny shapes, count open contours | Same plus straightening and quality presets for traced or hand-drawn files |
| Thickness of a drawing | Not known. Only the box generator's own fingers know theirs (`FingerSpec.depth`, `joints::refit`) | **Detect the design thickness** of any imported flat-pack drawing, and **every slot, mortise, tab, finger edge, notch, housing and captive nut** that depends on it (§2) |
| Re-fit to another thickness | `joints::refit` re-cuts generated finger plates only, and only if they are untouched | **Re-fit any detected feature** to the stock thickness, with fit clearance, anchors, position links and joints that move together (§3) |
| Corner reliefs | `joints::reliefs`: dogbone or T-bone on **every** inside corner of the selection (Clipper capsule union). T-bone cuts into the **longer** wall. Relief reaches the exact corner (allowance 0) | **Feature-aware reliefs**: only mating corners, a **corner allowance** (press-fit under-size at the corner) that makes reliefs much smaller, and **hidden placement**: the T-bone goes into the wall the mating part covers (§4). For a slot or a mortise that is the *shorter* wall: the opposite of today |
| Blind joints | None | A mortise or slot becomes a **blind housing** (pocket) with **invisible** T-bones, and the mating tab is shortened (§4.5) |
| Generators | Finger box (`joints::box_panels`) with lid, dividers both ways (half-laps), dogbone/T-bone option | Egg-crate, tab-and-slot box with **captive nuts**, tray rules, inside/outside sizes, generators that emit their **features and mates** (so corners and re-fit are exact), and a **fit test coupon** (§5) |
| Checks | Toolpath checks (`checks.rs`) | Joint checks after a re-fit: slot narrower than the cutter, webs too thin, features colliding, hidden reliefs not covered, … (§6) |

Not worth porting: laser kerf compensation (PutiaCNC's toolpaths already offset for the cutter), the converter
sandbox, PDF/LightBurn/STEP importers, the browser GUI and online mode, the forms generator.

---

## Conventions used in this document

- Millimetres. A **contour** is a closed list of **segments** (`Line` or `Arc`).
- **Material on the left**: outer contours run counter-clockwise, holes and pockets clockwise. So a **left turn** is a
  convex corner of the material and a **right turn** a concave one.
- A segment's **left normal** points into the material. An **edge move** of `+x` moves a line `x` mm into the material
  along that normal (a slot wall moving `+0.5` makes the slot 0.5 mm narrower).
- `t` = thickness. `design` = the thickness the drawing was made for; `target` = the sheet you have (PutiaCNC:
  `Stock.t`). `Δ = target − design`.
- `r` = relief radius = tool diameter / 2 + `relief_extra` (0.05 mm).
- "Group" = a thickness group (§2.2): one sheet thickness a drawing uses.

---

## 1. Foundations

### 1.1 A segment model on top of `LoopData`

**Why.** Detection and re-fit reason about *lines* (walls, edges) and need rigid arcs (round slot bottoms, stadium
ends, existing reliefs). PutiaCNC stores every shape as an integer polyline (1/1000 mm) with arcs flattened. A
2 mm slot wall drawn as 40 points must be one line; a flattened half circle must be one arc.

**Build.**
1. `Seg = Line { a, b } | Arc { a, b, centre, ccw }`, in f64 mm. A full circle is two half arcs split at its leftmost
   point (stable ids).
2. `Contour { segs, kind: Through | Pocket, depth }`, `Part { label, contours }` (contour 0 = outline, then holes and
   pockets).
3. Convert `LoopData → Contour`: drop repeated points; merge runs of points within `straighten_tolerance` of one line
   (§1.2 `straighten`); fit runs of ≥ 6 points that turn one way and lie within `arc_fit_tolerance` of a circle as one
   arc (§1.2 `refit_arcs`). Rectangles/circles stored parametrically (`rc`, `cr`) convert directly.
4. Convert back `Contour → LoopData`: lines as two points, arcs flattened at the importer's tolerance (0.02 mm). Keep
   untouched contours byte-identical (do not round-trip a loop the re-fit did not change).
5. **Orient**: outlines CCW, holes CW. **Nest** closed contours by containment: even depth = part outline, odd = hole
   of the part around it, deeper = a new part again (parts nested in a laser layout). Pocket contours belong to the
   part they lie in.
6. **Number parts** `P1, P2, …`: sort by bounding-box centre Y rounded *down* to a multiple of 10 mm (highest first),
   then by bounding-box min X.
7. **Contour ids**: a contour's canonical start is its vertex nearest the contour's bounding-box lower-left corner,
   walking in its own direction. Segment index 0 starts there. Features refer to segments by these indices.

**PutiaCNC.** A new core module (e.g. `src/fit/geom.rs`). Clipper stays for booleans and offsets; this model is for
reasoning. `arcs.rs` already fits arcs to G-code runs and can share its circle fit.

### 1.2 Detection-grade cleanup

Detection only works on a sound drawing: every wall one straight line, walls exactly parallel, contours closed. Each
step is switchable and reports a count ("37 duplicate lines removed", "4 gaps closed, largest 0.08 mm"). Order:

| Step | What it does |
|---|---|
| `drop_degenerate` | zero-length lines, zero-radius arcs, segments shorter than `min_segment` (0.001) |
| `dedupe` | identical and overlapping collinear segments, also reversed and partly overlapping ones (double lines are common in laser files); overlaps are cut to one copy. Arcs contained in another arc of the same circle are dropped |
| `straighten` | a run of consecutive segments within `straighten_tolerance` of one line becomes that line (least-squares fit, ends projected onto it). Split the run at the point of largest deviation until every piece fits or is shorter than 3 × tolerance. Two straightened lines meet at their intersection when it lies within 10 × tolerance of the shared point, else at the middle |
| `refit_arcs` | runs of ≥ 6 segments that did not become lines and fit a circle within `arc_fit_tolerance` become one arc (check the window turns one way before fitting) |
| `merge_collinear` | consecutive collinear lines into one (within `straighten_tolerance` and `angle_snap`); arcs of one circle into one, up to a half circle |
| `snap_angles` | per group of connected segments, the **dominant direction** d: line angles folded modulo 90°, weighted by length; the strongest window of width 2 × `angle_snap` gives d (length-weighted mean). Lines within `angle_snap` of d or d + 90° are rotated about their midpoint onto it; other angles are left alone. Vertices recomputed as line intersections. Rotated parts work too |
| `join` | first **corners**: two line ends within `join_tolerance` of their lines' intersection are extended or trimmed to it (fixes overshoots/undershoots without bending lines); then end to end; then end onto a segment (splits it). Gaps up to `max_gap` are **offered**, closed only when the user accepts |
| `split_shared` | an edge used by two parts (common-line cutting) becomes one copy per part, so each part is its own closed contour |
| `orient` | outlines CCW, holes CW |

Run repair separately per class (through cuts; pockets per depth), so a pocket never joins an outline.

**Drawing quality** sets every tolerance at once (one dropdown):

| Tolerance [mm or °] | precise | **normal** | rough | hand_drawn |
|---|---|---|---|---|
| `dedupe_distance` | 0.005 | 0.01 | 0.1 | 0.3 |
| `straighten_tolerance` | 0.005 | 0.01 | 0.15 | 0.5 |
| `arc_fit_tolerance` | 0.005 | 0.01 | 0.1 | 0.3 |
| `angle_snap` [°] | 0.05 | 0.1 | 2 | 5 |
| `parallel_tolerance` [°] | 0.2 | 0.5 | 3 | 6 |
| `join_tolerance` | 0.01 | 0.05 | 0.3 | 1.0 |
| `max_gap` | 0.2 | 0.5 | 1.5 | 3.0 |
| `cluster_bandwidth` | 0.05 | 0.1 | 0.25 | 0.5 |
| `match_tolerance` | max(0.1, 3 %) | max(0.15, 5 %) | max(0.3, 10 %) | max(0.5, 15 %) |

Fixed: `min_segment` 0.001, `thickness_min` 0.8, `thickness_max` 30, `min_confidence` 0.5, `lead_in_max` 1.5,
`min_web` 0 (= max(1.5, 0.5 × target)). `match_tolerance` is absolute or a percentage of the group's design,
whichever is larger.

**Hand-drawn offer.** After repair at precise/normal, measure the share of line length within 5° of the dominant
directions but *not* within `angle_snap`, and the median gap at open ends. Share > 20 % or median gap > 0.1 mm →
offer "This drawing looks traced or hand-drawn: straighten it? (rough / hand-drawn)".

**PutiaCNC.** Extend `cleanup.rs` or put this in the fit module and run it on a scratch copy before detection (the
user's drawing changes only when they apply the re-fit). Show the counts in the Clean up / Fit window.

---

## 2. Thickness-feature detection on imported drawings

*The idea:* a thickness feature is a place where **another sheet passes through or sits in this one**. In 2D that
leaves exactly two traces:

- a **gap measure**: two facing parallel walls with empty space ≈ t between them (slot, mortise, housing): the width
  of the opening;
- a **step measure**: an edge that steps in or out by ≈ t (fingers, tabs, notches): the depth the other sheet passes.

A weaker third signal is **position**: a feature whose distance from a parallel edge is a simple multiple of t (§2.5).
Detection never needs to know which part mates with which, so it works on any file; mates are used as extra evidence
where they are unambiguous (§2.6).

### 2.1 Candidate measures

On every contour of every part, after cleanup:

**U patterns.** Three consecutive segments `a, mid, b` where `a` and `b` are lines, **antiparallel** within
`parallel_tolerance`, joined by the middle. The middle may also be a main segment with a short chamfer (≤
`lead_in_max`) at each end (five segments). Classify by the turns between them (and arc sweeps in the middle):
- all turns right (or zero) and at least one right turn or a concave arc → **concave U** (a notch into the material);
- all turns left → **convex U** (a protrusion);
- mixed → not a U.
- `width` = distance between the lines of `a` and `b` (from `b`'s midpoint to `a`'s line); `depth` = the shorter of
  the two walls.

**Which U gives which measure** (this matters: taken literally, slot depths and finger widths would form groups of
their own, e.g. a 50 mm egg-crate giving a "25 mm sheet"):
- concave U with `depth ≥ width` → **gap** measure = width (a slot);
- concave U with `depth ≤ width` → **step** measure = depth (an edge step);
- convex U with `depth ≤ width`, standing on a base line (the segments beyond both walls are lines that run the same
  way as the protrusion's middle: dot product with the chord > 0.5), and sharing no wall with a slot (a concave U
  deeper than wide) → **step** measure = depth. Material standing between two slots or a whole part end is not a step.

**Closed shapes** (holes and pockets, contour index > 0):
- a **rectangle**: 4 lines, sides 0/2 and 1/3 antiparallel → gap measure = the short side; walls = the long sides;
- a **stadium**: 2 lines + 2 arcs, lines opposite and antiparallel → gap measure = distance between the lines.

Skip lead-ins (≤ `lead_in_max`) at slot mouths and existing reliefs (§2.7) when matching, so chamfered entries and
dogboned corners still count.

### 2.2 Design thickness estimate and thickness groups

1. Keep measures in [`thickness_min`, `thickness_max`] = [0.8, 30].
2. **Cluster**: sort values; start a new cluster wherever the step to the previous value exceeds `cluster_bandwidth`.
   `design` = median of the cluster's step measures (or of its gaps if it has none); `design_gap` = median of its gaps
   (or `design`).
3. **Fit pairing**: a gap-only cluster and a step-only cluster whose medians differ by ≤ `fit_pairing` (0 = auto =
   max(0.3, 2 × `cluster_bandwidth`)) become one cluster, closest pairs first: `design` = the step median,
   `design_gap` = the gap median. This finds a **built-in fit**: slots drawn 0.15 mm narrower than the fingers are deep.
4. **Score** = number of measures × 1.5 if it has both gap and step measures × 1.1 if `design` is near a stock
   thickness. Drop clusters with fewer than `min_cluster_size` = 3 measures.
5. **Groups**: the best cluster (tie → the smaller value) is the first group; every other cluster with score ≥ 0.3 ×
   best is a group too. The rest are offered as alternatives ("also 6.0 mm, 4 features: add as a group").
6. A typed design thickness skips all this: one group with `design = design_gap =` the typed value.
7. Group name: `"<design> mm sheet"` (e.g. `3 mm sheet`). Name by thickness, not by part: a 3 mm part can carry 6 mm
   slots (a slot measures the sheet that *enters* it).
8. A measure belongs to the group whose `design` (step) or `design_gap` (gap) is nearest, within `match_tolerance`.
   Measures that fit no group are not features.

**Stock thicknesses** (for the ×1.1 bonus and the summary only, never to change the measured value): 1.5, 2, 3, 4, 5, 6,
8, 9, 10, 12, 15, 16, 18, 19, 22, 25 mm and 1/16″ … 3/4″ (1.5875, 3.175, 4.7625, 6.35, 9.525, 12.7, 15.875, 19.05).
"Near" = within max(0.1 mm, 3 %). When two stock sizes are near (3 mm and 3.175), name both so the user measures.

**Built-in fit message**: when `design_gap ≠ design`: "slots are 0.15 mm narrower than the finger depth: a press fit".
The chosen fit replaces it on re-fit (§3.2).

**A part's own sheet**: every part is assumed cut from the first group's sheet unless the user says otherwise. Needed
for blind housing depth (§4.5) and `min_web`.

### 2.3 Feature kinds and detectors

Detectors run in this fixed order; a segment claimed by an earlier feature is not used again (except by position
links): `captive_nut`, `finger_edge`, `slot`, `tab`, `notch`, `mortise`, `housing`.

| Kind | Looks like | Adjusted | Measure |
|---|---|---|---|
| `captive_nut` | T-shaped cut from an edge: a slot of screw-clearance width crossed by a nut-sized rectangle | nut position (§3.6) | hardware table |
| `finger_edge` | a run of alternating protrusions and notches of depth ≈ t, ≥ 2 of each: **one feature per edge** | depth | step |
| `slot` | open notch from an edge, parallel walls ≈ t apart, deeper than wide (egg-crate, cross-lap); square, chamfered or round bottom | width | gap |
| `tab` | one or more protrusions of depth ≈ t on an edge line that continues beyond them at both ends (shoulders); one feature per edge | depth | step |
| `notch` | a single rectangular notch of depth ≈ t whose width is not t (rebate, half-lap step) | depth | step |
| `mortise` | closed rectangular or stadium **through** hole, short side ≈ t | width, position | gap |
| `housing` | same as a mortise but a **pocket** | width, position, depth | gap |

**Roles** (segment indices on the feature's contour), used by re-fit and corners:
`walls`, `bottom`, `mouth` (edge segments either side of a slot), `outer` (finger tips / tab tip), `inner` (notch
bottoms / tab shoulders), `connectors` (the steps between them; a mortise's short ends), `nut`, `rigid` (arcs and
lead-ins that move with a wall).

**Steps and runs (finger edges, tabs, notches).**
- A **step** is a line `k` between lines `k−1` and `k+1` that are **parallel** (same direction) within
  `parallel_tolerance`, with `k` not parallel to them, and turns (left, right) or (right, left). Step depth = distance
  between the lines of `k−1` and `k+1`; it must match a group (as a step measure). `inward` = the first turn is left.
- A **run**: steps at indices `k, k+2, k+4, …`, alternating inward/outward, same group. `pieces` = the segments before,
  between and after the steps. For each step the piece farther out is **outer**, the other **inner**.
- **Classify** a run: ≥ 3 steps with ≥ 2 outer and ≥ 2 inner pieces → `finger_edge`, *unless* it is shouldered (first
  and last pieces are inner) **and** its protrusions match a **row of mortises** on another part (same count; widths and
  centre spacings within 0.2 mm) → `tab`. Otherwise shouldered with ≥ 1 outer piece → `tab`. Otherwise each inner
  piece is a `notch`.
- A row of mortises = closed rectangle/stadium holes or pockets of one part, walls parallel, centres on one line along
  the wall direction within 0.2 mm.
- Runs on one edge line that a claimed captive-nut T-slot splits are joined back into one feature.
- A notch about as wide as `design_gap` → `ambiguous` ("a slot or a step?"), not adjusted.
- Feature `measured.value` = median step depth; finger count = number of outer pieces.

**Slot.** A concave U on a through contour that is not itself a closed rectangle/stadium hole; width matches a gap
group; depth = the longer wall + any lead-in; **depth > width**. Middle segments may be arcs (round bottom → `rigid`).
`mouth` = the segments just outside the walls (past any lead-in). A **lead-in** is a line ≤ `lead_in_max` between a
wall and the edge, not parallel to the wall, with the edge perpendicular to the wall.

**Mortise / housing.** A hole (through) or pocket contour that is a rectangle or stadium with its short side matching
a gap group. `walls` = long sides; ends = `connectors` (lines) or `rigid` (arcs). A near-square (length − width ≤
`match_tolerance`) with straight ends → `ambiguous` ("which pair of sides are the walls?").

**Captive nut.** On the outline, 11 consecutive lines `w1 n1 s1 f1 w2 e w3 f2 s2 n2 w4`, with `axis` = direction of
`w1` (into the part):
- `s1`, `w2` parallel to the axis; `w3`, `s2`, `w4` antiparallel; `n1`, `f1`, `e`, `f2`, `n2` perpendicular;
- the segments just before and after are lines perpendicular to the axis (the edge);
- `clearance` = distance(w1, w4), `cross_cut` = distance(s1, s2), `nut_t` = |offset(f1) − offset(n1)| along the axis;
- matches a hardware row when |clearance − hole| ≤ 0.3 and |cross_cut − nut across flats| ≤ 0.5 and |nut_t − nut
  thickness| ≤ 0.5 (best total error wins).
- Group = the group of a step run on the same edge line (the sheet the screw passes through), else the first group.
- Measured screw length = nut centre's distance from the mouth + design + 2 mm.

Hardware table (ISO 273 medium clearance, ISO 4032 nuts; editable, "verify for your hardware"):

| size | clearance | nut across flats | nut thickness |
|---|---|---|---|
| M2.5 | 2.9 | 5.0 | 2.0 |
| M3 | 3.4 | 5.5 | 2.4 |
| M4 | 4.5 | 7.0 | 3.2 |
| M5 | 5.5 | 8.0 | 4.7 |
| M6 | 6.6 | 10.0 | 5.2 |

Plain round holes are not features, but a round hole with a position link (§2.5) becomes an internal feature `hole`
so it can move (e.g. a captive nut's screw hole).

Arcs inside a feature are allowed only where rigid (round slot bottom, stadium end, lead-in); any other curved wall →
`not_adjustable` with the reason. A protrusion whose *width* ≈ t (a tongue) → `ambiguous`.

### 2.4 Confidence

```
c = 0.5 + 0.3 × (1 − |measure − ref| / match_tolerance)     ref = design_gap (width kinds) or design (depth kinds)
  + 0.15  walls parallel and square to the edge within 0.1°
  + 0.10  a slot open on the outline, or a finger edge with a regular pitch (all pieces except the two end pieces
          have lengths within 0.1 mm of each other)
  + 0.05  an existing relief at its corners (§2.7)
  + 0.10  a shared position link (link confidence ≥ 0.8)
  + 0.20  a mate found
× 0.4     if a wall is shorter than design / 2 (not for captive nuts),
          or a slot/mortise in a part whose bounding box is < 3 × design in either direction (decorative cut-outs)
clamp to [0, 1]; enabled = c ≥ min_confidence (0.5)
```

A square feature within tolerance starts at ≥ 0.65 (on); a decorative or stubby one ends ≤ 0.4 (off). Generated and
hand-tagged features have confidence 1. Test which features are enabled, not exact scores.

### 2.5 Position links: positions that follow the thickness

Some features sit where they are *because of* a thickness: a mortise in a base plate for a wall standing one
thickness in from the edge (near wall at t), a screw hole 1.5 t from the edge.

- For each mortise, housing, slot, captive nut and round hole, measure the distance from its **near wall**, **centre
  line** and **far wall** to each outline edge that is parallel to its walls, **faces it** (their spans along the edge
  overlap), and lies within 3 × design. Round holes: centre only, and the centre must project onto the edge.
- A distance ≈ `k × design` (within `match_tolerance`) with k ∈ {0.5, 1, 1.5, 2} is a link `(edge, reference, k)`.
  Width features never use k = 0.5 (a feature as wide as the sheet cannot be centred t/2 from an edge).
- Several matches: the nearest edge (tie: first in contour order), then the smallest k; on a tie a centre match for
  k = 0.5 and 1.5, a wall match for k = 1 and 2. A round hole tries each group in order; the first with a link wins.
- **Consistent** links place the same sheet face on the same edge line: near-wall k, centre k + ½ and far-wall k + 1
  are the same sheet ("sheet position" = k for near, k − ½ for centre, k − 1 for far).
- Link confidence: **0.4 alone (so off by default)**, **0.8 when ≥ 2 features or holes of the part have consistent
  links** (on). A wall mortise one thickness in plus a screw hole 1.5 t in describe one bottom sheet: both turn on.

### 2.6 Mates and joints

Mates are recorded only when **unambiguous** (each of the two features has exactly one candidate: the other), between
features of the same group on different parts:
- two `slot`s with equal widths (±0.05) whose depths add up to the other part's height along the slot axis (±0.5): a
  cross-lap;
- a `tab` and a `mortise`/`housing` whose tab width equals the mortise length (±0.2); for several tabs, the pattern
  (count, spacing ±0.2) must match a row of mortises, and the tab edge links to each mortise of the row;
- two `finger_edge`s of equal length (±0.2) whose finger boundaries coincide and whose patterns are inverse.

A captive nut is mated to its screw hole only by a generator or by hand. Links go both ways. A **joint** = the
connected set of features under mate links (union-find). Joints are adjusted all-or-nothing (§3.8). Symmetric
generated boxes usually get no mates from detection (every panel has a twin, so it is ambiguous); generators supply
them instead.

To stay linear on big files: bucket candidates by group and size, and never test a pair whose two features both
already have two candidates (they are ambiguous anyway).

### 2.7 Normalising existing corner reliefs

Downloaded router files often already have dogbones, T-bones or fillets for *someone else's* cutter. Before
detection, each concave line–arc–line pattern with radius in [0.5, 8] mm whose arc is exactly what a relief style
(§4.1) would make for some allowance (tolerance 0.01 mm) is replaced by the sharp corner it relieves. The corner
remembers `{style, radius, allowance, cut wall}`. Summary: "found reliefs for a 6.35 mm cutter on 32 corners". The
re-fit then adds reliefs for *your* cutter. A remembered corner that ends up with no new relief (not a feature corner)
gets its old arc back, so decorative rounded corners survive. Option `keep_existing_reliefs`: leave them, and mark
features touching them `not_adjustable`.

Matching, with `V` the line intersection, `ha`/`hb` the arc centre's distances to the two wall lines:
- **dogbone**: `ha ≈ hb < r`, centre on the opening side of the bisector; `u = |centre − V| − r`; rebuild and compare
  arc ends;
- **T-bone**: one distance ≈ r (the kept wall), the other `e < r` (the cut wall); `u = √(r² + e²) − r`; rebuild and
  compare;
- **fillet**: the tangent fillet of radius r with the same centre.

Two arcs that meet without the wall between them (a narrow slot's joined lobes) are not matched.

### 2.8 Unit guess (optional)

After detection, an interpretation of the file's units is *plausible* when the design thickness is near a stock size
**and** the longest side of the drawing is between 5 and 3100 mm. Candidates: mm, cm, in, px at 96/90/72 dpi. If the
file's own units are not plausible and exactly one candidate is, offer it in one click ("This file is probably in
inches: scale ×25.4?"); several → list them; none → a warning ("this design is 15.2 m wide"). Never automatic. Re-run
the thickness estimate at each candidate scale. The size test prevents false alarms (1 mm slots in a 600 mm design
would otherwise get an inch offer).

---

## 3. Thickness tweaking: re-fit to the sheet you have

### 3.1 Settings per thickness group

```
name          "3 mm sheet"
design        3.00    detected (step value); editable
design_gap    2.85    detected (gap value); = design without a built-in fit
target        4.00    the sheet you have (default = design; PutiaCNC: Stock.t for the first group)
fit           snug    press | snug | slip | loose | custom
clearance     0.10    used when fit = custom
depth_offset  0.0     added to finger/tab/notch depths (+ leaves them proud to sand flush)
width_anchor  centre  centre | left | right
depth_anchor  keep_outside   keep_outside | keep_inside
anchor_asked  false   the "keep outer / inner size" question was answered
```

Per-feature overrides (§7.1) can replace `enabled`, anchors, clearance, corners, blind/depth, position link, screw
size/length and mates.

### 3.2 Fit presets

Clearance = total extra width of a slot over the sheet. Starting points per process; the coupon (§5.6) finds the real
one.

| Preset | router | laser | none |
|---|---|---|---|
| press | 0.00 | −0.05 | 0.00 |
| **snug** (default) | +0.10 | 0.00 | +0.05 |
| slip | +0.20 | +0.10 | +0.15 |
| loose | +0.40 | +0.20 | +0.30 |

A number typed instead of a preset is a custom clearance (negative = press fit). PutiaCNC is router-first: use the
router column (laser/pen machines: the laser column).

### 3.3 Width features (slot, mortise, housing)

- New width **`w = target + clearance`**, absolute, so a messy file with slots of 2.97, 3.02, 3.05 comes out uniform.
- `Δw = w − measured`, applied by moving the walls along their normals (into the slot = negative edge move):
  - `centre` (default): each wall moves `Δw / 2`;
  - `left` / `right`: keep one wall, the other moves `Δw`. Left/right = looking into a slot from its mouth; for a
    closed feature, looking from its nearest outline edge (walls parallel to that edge: "left" = the near wall).
- A feature with an active position link ignores the width anchor (§3.5).
- Slot depth is unchanged, except `slot_extra_depth` (default 0) to seat cross-laps fully.
- Round slot bottoms and stadium ends are rebuilt with radius `w / 2`; lead-ins translate with their wall.

### 3.4 Depth features (finger_edge, tab, notch) and the "keep outer / inner size" question

- New depth **`d = target + depth_offset`**, `Δd = d − measured`. Every depth feature has an **outer line** (finger tips,
  tab tip, the edge a notch opens onto) and an **inner line** (notch bottoms, tab shoulders, notch bottom).
- `keep_outside` (default): the outer line stays; the inner line moves **inward by Δd**. Outer size kept; the inside of
  a box shrinks.
- `keep_inside`: the inner line stays; the outer line moves **outward by Δd**. Inside kept; the part grows.
- Both sides of a joint use the same rule, so a finger edge and its partner stay complementary.
- When a file has finger edges and `anchor_asked` is false, ask once, one click: **Keep outer size** (default) or
  **Keep inner size**. The answer goes to every group and is saved with the project. The CLI never asks.

### 3.5 Position-linked features

A linked feature keeps its link at the new thickness: its reference line (near wall, centre, far wall) ends at
**`k × target` from where the linked edge is *after* adjustment**.
- `keep_outside`: outer edges stay, so a near-wall mortise one thickness in (k = 1) moves inward by Δ and grows by Δ.
- `keep_inside`: the inside stays; the linked **edge itself moves outward** by `m × Δ`, with `m = k + 1` (near-wall
  link), `k + ½` (centre), `k` (far wall). That is an ordinary edge move; if the edge also carries a finger edge or
  another link, all must ask the same move or it is a conflict.
- Width grows around the reference: centre link → both walls; near link → the far wall moves; far link → the near
  wall moves.
- Round holes keep their diameter; only the centre moves.

### 3.6 Captive nuts

The T-slot screw joint: a screw goes through a clearance hole in B, through B's thickness, into the slot in A's edge,
into a nut in A's cross-cut.
- `keep: screw_length` (default): the head rests on B's outer face, so when B gets Δ thicker the cross-cut and the
  slot end move **Δ closer to the mouth** (plus wherever the mouth itself moved). The same screw still reaches.
- `keep: nut_position`: the cut stays; the report says how long a screw is now needed.
- The clearance hole in B follows its position link.
- Per-feature: a new **screw size** re-cuts the slot (new clearance), cross-cut (new across-flats + the drawn play) and
  nut pocket (new thickness + drawn play), keeps the slot end's distance from the nut centre, and re-cuts the mated hole
  about its centre. A new **screw length** moves the nut by the difference.
- Corner relief: dogbone with `nut_allowance` = 0.5 mm (nut corners are chamfered).

### 3.7 Regeneration by edge moves

Features never edit vertices. Each turns into **edge moves**: per segment, a displacement along its normal (rigid
members: a translation; round ends: rebuild).

1. **Wall squaring first**: walls of every enabled width feature that are within `parallel_tolerance` are made
   *exactly* parallel (each rotated about its midpoint onto their mean direction); walls of depth features are squared
   to their edge within `angle_snap`. Reported as a repair ("squared 12 slot walls"). This is what makes a re-fitted
   slot fit along its whole depth on a traced file.
2. **Collect requests in two phases**: (A) depth features and the edge moves of `keep_inside` links; (B) width
   features, linked holes and captive nuts, placed from wherever their edge ended up in (A).
3. **Conflicts**: two features asking one segment for different moves (> 1e-9 mm) → both fail (error), keep original
   geometry.
4. **Regenerate**: move each line by its displacement; recompute each vertex as the intersection of its two
   neighbouring lines, **only next to a moved segment** (untouched geometry stays bit-identical). A **connector** (a slot
   wall between a moved bottom and a fixed edge) is stretched by this. Closed features that only move translate all
   segments. Rigid members follow their owner line.
5. **Fail cleanly** when two neighbouring moved lines are parallel (no intersection), or a segment would flip
   direction or get shorter than `min_segment` (a web thinner than the move): the feature becomes `not_adjustable`,
   original geometry kept, the problem names the feature.

In PutiaCNC this is pure core code on the segment model (§1.1); it does not need Clipper.

### 3.8 Joints adjust together, or roll back together

- Before regenerating, a joint is left out entirely when any member is disabled, `ambiguous` or `not_adjustable`
  (warning, listing the skipped features).
- When a member fails (conflict or step 5), every feature of its joint withdraws its moves and asks its segments to
  **stay** (displacement 0). That can put another feature sharing a segment into conflict → its joint withdraws too. The
  withdrawn set only grows; iterate to a fixed point (slotfit caps at 64 rounds). Re-run only the parts touched.
- A rolled-back joint is an **error** naming every feature and why: "P2.slot.1 and P5.slot.3 kept their 3.0 mm geometry
  because a wall of P5.slot.3 is shorter than the move: they will not fit 4 mm sheet".
- A failed/skipped feature *without* a mate: warn that its partner on another part may have been adjusted, and offer to
  link it by hand.

### 3.9 Performance rules (keep it linear)

- Apply in two passes: (1) all features → edge moves (the only pass that crosses parts: a blind housing shortens its
  mate's tab); (2) per part, a **chunk**: regenerate → blind → corners → that part's checks. A chunk reads nothing
  outside its part and its moves; cache it by a digest of its inputs, so an edit re-runs only changed parts.
- Spatial indexes (grid hash / R-tree), never all pairs: chaining, overlap and web checks, mates.
- Budgets slotfit meets: 5 000 segments open+repair+detect < 1 s, re-fit after an edit < 150 ms; 50 000 segments
  < 10 s and < 1.5 s.

---

## 4. Router corners: allowance and hidden placement

### 4.1 Relief styles with the corner allowance ("press-fit under-size at the corner")

A round cutter cannot cut a sharp inside corner, so the entering sheet's square corner does not seat. A **relief** cuts
a little further so it does. The **corner allowance `u`** is how far the cut may stay **short of the true corner**,
measured from the corner to the nearest point of the cut: the mating sheet's corner is never perfectly sharp and wood
gives, so it presses into those last tenths. A small `u` makes reliefs far smaller and less visible.

Defaults: `u` from material: **wood/plywood/MDF 0.2 mm; acrylic, HPL, metal 0**. Captive-nut corners use
`nut_allowance` 0.5. `r` = tool/2 + `relief_extra` (0.05: the relief circle is a hair larger than the cutter so it does
not rub, and so a toolpath offset by the cutter radius does not collapse to nothing; PutiaCNC uses 0.03 today for the
same reason).

A corner at vertex `V` joins an arriving wall (direction `da`) and a leaving wall (`db`). The opening (where the
cutter sits) is spanned by `e1 = −da` and `e2 = db`; `θ` = angle between e1 and e2 (90° for a square corner); bisector
`β = unit(e1 + e2)`. Each style returns the distances `d1`, `d2` from V along e1 and e2 where the walls are cut
back, and the arc between those points.

**Dogbone** (bites equally into both walls):
```
s     = r + u                        centre = V + β·s
h     = s·sin(θ/2)                   distance from the centre to each wall
if h ≥ r: no relief                  the cutter's own round corner is already within the allowance
reach = s·cos(θ/2) + √(r² − h²)      d1 = d2 = reach
arc from V+e1·reach to V+e2·reach, passing through V + β·u (the deepest point of the cut, exactly u from the corner)
visible gap beside the mating sheet: g = r − s·sin(θ/2)     (θ = 90°: g = 0.293·r − 0.707·u)
```

**T-bone** (cuts into one wall W only; the other wall K stays a full straight bearing face):
```
e = √(2·r·u + u²)
if e ≥ r: no relief
centre = intersection of (K's line offset r into the opening) and (W's line offset e into the opening)
it reaches r − e into W                 (u = 0: a full r)
arc from the tangent point on K to W's far crossing at  d_w = (centre projected on W) + √(r² − e²)
the lobe spans up to 2r along W: if 2r > length(W), this corner falls back to a dogbone (warning)
```

**Fillet**: the corner rounded with radius r. Not a relief (the mating corner will not seat): only for corners marked
non-mating; warn if it lands on a feature corner.

**None**: left sharp in the drawing (the cutter rounds it).

Relief size, `relief_extra` 0 — **dogbone visible gap / T-bone depth into the cut wall**, mm:

| Cutter | u = 0 | u = 0.1 | u = 0.2 | u = 0.3 |
|---|---|---|---|---|
| 3 mm | 0.44 / 1.50 | 0.37 / 0.94 | 0.30 / 0.70 | 0.23 / 0.51 |
| 6 mm | 0.88 / 3.00 | 0.81 / 2.22 | 0.74 / 1.89 | 0.67 / 1.63 |
| 6.35 mm | 0.93 / 3.17 | 0.86 / 2.37 | 0.79 / 2.03 | 0.72 / 1.76 |

UI: show the allowance field with the resulting gap for the current tool next to it ("visible gap 0.23 mm").

**PutiaCNC.** `joints::reliefs` today: dogbone centre at r along the bisector, cut out to `r / sin(ψ/2)` (u = 0), and
a T-bone into the longer wall. Replace the geometry with the formulas above, emitting a true arc (flattened when
written back), and keep the Clipper version as the fallback for corners that are not line–line.

### 4.2 Which corners get a relief

`relief_on`: `feature_corners` (default) | `all_inside_corners` | `none`.
- **Feature corners** = the concave line–line vertices between two of a feature's *own* segments: a slot's bottom
  corners, a mortise's/housing's four corners, the inside corners of a finger edge, a tab's shoulders, a notch's bottom
  corners. For a captive nut, only the cross-cut's corners (not the screw slot's end).
- Corners the user marks: `none`, `fillet`, or force a relief (§7.1).
- Concave = the boundary turns right (material on the left).

### 4.3 Hidden placement: `corners: auto` (router default)

Place each relief where **the mating part covers it**, so it disappears in the assembled piece wherever the joint
allows:

| Feature | Relief with `auto` | Why it is hidden |
|---|---|---|
| `slot` (egg-crate, cross-lap) | T-bone into the **slot bottom** | the lobes lie in the strip the crossing sheet passes through: its body covers them on both faces |
| `mortise` (through) | T-bone into the **short end walls** | the lobes lie under the tab's shoulders on the entry face (they show on the exit face) |
| `housing` (blind) | T-bone into the **short end walls**, cut as a pocket at the housing depth | covered by the shoulders and nothing goes through: **invisible** |
| `finger_edge`, `tab` shoulders, `notch` | dogbone with allowance | no wall is covered by the mate; the allowance keeps the gap small |
| `captive_nut` | dogbone with `nut_allowance` 0.5 | not hidden; nut corners are chamfered |

Choosing the cut wall: for a corner between segments `a` (arriving) and `b` (leaving), let `walls` = the slot's
`bottom` segments, or the mortise/housing's `connectors` (short ends). If exactly one of `a`, `b` is in `walls`, T-bone
cutting into that one. Otherwise `auto` → dogbone. With `corners: tbone` forced everywhere: cut where `auto` would; else
the longer wall; on equal lengths the one after the corner. `corners: dogbone` → dogbone everywhere. A feature can
override.

"Hidden" needs the mate's shoulder to be at least as long as the lobe (`r − e`) beyond each tab end. With a mate,
check it (warning `relief_not_hidden`); without one, the report says "hidden if the entering part's shoulder covers
1.9 mm beyond each end".

**The key difference from PutiaCNC today**: its T-bone goes into the *longer* wall. For an egg-crate slot that is the
slot side (visible next to the crossing strip on both faces); for a 3 × 20 mortise it is the long side (visible next
to the tab). slotfit cuts the *shorter*, covered wall. A slot only slightly wider than the cutter then just gets a
slightly deeper, round-ended bottom: invisible.

Quick win in PutiaCNC: `joints::box_panels` knows which holes are divider slots and which notches are half-laps; tag
them as `mortise`/`slot` features and run §4.3 on them instead of `Relief::TBone` on every corner.

### 4.4 Building the relieved contour

1. For each planned corner compute the relief (§4.1). Skip corners that are not line–line.
2. A T-bone whose cut wall is shorter than 2r → dogbone (warning `relief_fallback`, naming the lengths).
3. **Two lobes on one wall** (a slot bottom with T-bones at both corners): if together they use more than the wall's
   length − `min_segment`, **join** them where their circles cross on the material side; if they are the same circle (a
   slot exactly 2r wide), make one arc. If they cannot be joined, drop the one that uses more of the wall: warning
   `relief_no_room` "no room for the relief at (x, y): this corner will be round (r = 3.05 mm)". Repeat until stable.
4. Rebuild the contour: each wall trimmed back to its relief's end points, the arcs inserted.
5. An enabled feature corner left without relief on a router → warning "N corners without relief will be round".

### 4.5 Blind housings (router only, per feature, opt-in): invisible joints

A downloaded laser design is all through-cuts. On a router a joint can instead be a **blind housing**: part A gets a
pocket, part B's tab stops in it, nothing shows on A's other face.

- On a selected `mortise` (or `slot`), offer **Blind** with `depth` (0 = half the target of A's *own* sheet).
  Depth > own target − 1.5 mm is an error. Only with process router.
- A mortise becomes a `housing`: the same contour as a **pocket** of that depth (PutiaCNC: move that loop to a pocket
  operation at that depth, or create one).
- A slot becomes a **stopped housing** open at the edge: the outline runs straight across the old mouth (one new line),
  and the slot's walls + bottom + that line become a pocket contour. Re-map the other features' segment indices on the
  outline. The slot bottom becomes the housing's end wall (so it gets the hidden T-bones).
- Its corners get §4.3's T-bones into the end walls, cut at pocket depth: completely invisible.
- If it has a mate, the mate's **tab depth becomes `depth − bottom_clearance`** (0.2 mm, so the shoulder seats before
  the tab bottoms out): under keep_outside the shoulders move as usual and the tips stop that far beyond them; under
  keep_inside the tips move. Several blind housings on one tab: the shallowest wins.
- Without a mate: report "shorten the tab that enters P2.mortise.1 to 5.8 mm" and warn until the user links it.
- Housings that are pockets in the input keep their depth.
- Part counts change on purpose (one hole fewer per blind mortise, one pocket more per blind feature): the count check
  must expect it.

---

## 5. Generators: boxes, egg-crates and the test coupon

### 5.1 The construction rule that makes generators testable

Every generator returns geometry **plus its features and mates** (source `template`, confidence 1), so detection is
skipped and §3/§4 run exactly. Slots and mortises are drawn exactly `t` wide, tabs and fingers exactly `t` deep; fit
clearance and reliefs are applied by the same re-fit/corner code as for an imported file.

**Rule:** every position that is not a feature size is defined so it **does not move when only t changes**: relative
to the outer extent (outside sizes), to the inner faces (inside sizes), or symmetric about a part's centre. Then the
generator at t₂ equals "generator at t₁, exported, re-imported, detected and re-fitted to t₂" — the main test (§8).

Common: `sizes: outside | inside`, `part_spacing` 5 mm, parts laid left to right in one row, bottoms at y = 0. With
`labels` on, each part's name engraved at its centre, 5 mm high (PutiaCNC: `linetext` Hershey font). At most six
visible fields per generator; the rest Advanced.

### 5.2 `finger_box` (closed or open box)

Panels: front, back (L × H), left, right (W × H), bottom, top (L × W); `top: open` drops the top and leaves the wall
tops plain. Inside sizes: L = Li + 2t, W = Wi + 2t, H = Hi + 2t (closed) or Hi + t (open).
- Each panel = its full outer rectangle minus **notches** t deep where the mating panel's fingers sit.
- Each joint edge of outer length E is divided into **n segments, n odd and ≥ 3**: `finger_count`, else the odd number
  nearest E / fw with fw = `finger_width` or 2.5 t.
- Segment boundaries: outside sizes → at `j·E/n` from one end; inside sizes → at `a + j·(E − a − b)/n`, where a and b
  are the distances from the edge's ends to the inner faces (t at an end closed by a panel, 0 at an open top, 2t at
  the foot of a `tab_box` wall). Either way they do not move when t changes.
- Rank front/back > left/right > bottom/top. On each joint the higher-ranked panel keeps the **even** segments
  (0, 2, …, n−1: both end segments) and is notched on the odd ones; the lower-ranked panel is the complement.
- A corner square (t × t) is removed from a panel when either of its two edges is notched there. Result: each box
  corner belongs to one panel, no gaps or overlaps.
- Features: one `finger_edge` per joint edge; mates = the two edges of each joint.

PutiaCNC's `box_panels` already does most of this (its rank is bottom/top > front/back > left/right). Missing:
inside sizes with thickness-stable boundaries, and emitting features/mates.

### 5.3 `tray` (open box with a divider grid)

The walls and bottom of an open `finger_box`, plus `columns − 1` dividers running along W (ends at front and back) and
`rows − 1` along L (ends at left and right).
- Divider height `hd` = `divider_height`, or H − t computed at the template's thickness (top flush with the walls).
- Each divider: a strip as long as the inner span, plus a **tab** t deep at each end through a **mortise** in the wall
  (flush with the wall's outer face). Tab and mortise are hd/2 long, centred hd/2 above the bottom's top face.
- Where dividers cross: cross-lap **slots** t wide; dividers along L slotted from the top, along W from the bottom, each
  hd/2 deep.
- Equal compartments: inner span S, k compartments, `c = (S − (k − 1)·t) / k`; divider centre lines at
  `inner_face + j·c + (j − ½)·t`, j = 1 … k − 1. (These shift slightly with t; the test allows |t₂ − t₁| for them.)
- Features: `tab` per divider end, `mortise` per wall hole, `slot` per crossing; mates tab↔mortise and slot↔slot.

PutiaCNC has dividers held in slots with half-laps; adding the tab-through-mortise variant and the feature output is
the port.

### 5.4 `egg_crate` (interlocking strips)

`cells_w + 1` strips along L (length L, height H) and `cells_l + 1` strips along W (length W, height H).
- Crossing centre lines along L at `overhang + j·(L − 2·overhang) / cells_l`, j = 0 … cells_l (likewise along W).
  `overhang` default 10 mm, so every slot is inside its strip and nothing but slot widths depends on t.
- Strips along L slotted from the top, along W from the bottom, each H/2 deep, t wide.
- Features: one `slot` per crossing on each strip; mates = the two slots of each crossing.
- Defaults: 300 × 200 × 60, t 3, cells 4 × 3.
- With `corners: auto` every slot gets T-bones into its bottom: the classic invisible egg-crate relief.

### 5.5 `tab_box` (open box, bottom held by tabs through mortises, optional captive nuts)

Front, back (L × H), left, right (W × H), bottom. Inside sizes: L = Li + 2t, W = Wi + 2t, H = Hi + 2t.
- The four walls are finger-jointed at the vertical corners exactly like an open `finger_box`; top and bottom edges
  plain.
- The bottom is **raised one thickness** (lower face at z = t). Its body spans between the walls' inner faces and it has
  **tabs** t deep on all four edges, through **mortises** in the walls, flush with the walls' outer faces. A mortise's
  near wall is t from its wall's bottom edge: a position link k = 1.
- Tab length `tw` = `tab_width` or max(10 mm, 3t). Tabs per edge = `tabs_per_edge` or max(1, ⌊E / (3·tw)⌋) for the
  edge's body length E. Tabs placed **symmetrically about the edge midpoint** at pitch `tab_pitch` (auto = E / tabs,
  computed at the template thickness and then fixed). Mortises sit opposite their tabs.
- **Fastening M3 / M4**: one captive-nut joint per bottom edge, at the edge's midpoint if no tab is there, else in the
  middle of the largest gap between tabs (the stretches from the body's ends to the first/last tab count as gaps; on
  equal gaps the first along the edge). The T-slot is cut into the bottom's body edge:
  - slot of the screw's clearance width, running 1 mm beyond the screw tip (depth from the mouth = screw_length − t + 1);
  - nut cross-cut: across-flats + 0.2 along the edge, nut thickness + 0.2 across it, centre at `screw_length − t − 2`
    from the body edge;
  - `screw_length` default 16 (M3) / 20 (M4);
  - clearance hole in the wall centred 1.5 t from the wall's bottom edge (a centre link k = 1.5), at the joint's position
    along the wall.
  - After a re-fit with either anchor, each cross-cut centre stays `screw_length − 2` from its wall's outer face.
- Features: `finger_edge`s at the corners, a `tab` per bottom edge, `mortise`s, `captive_nut`s and `hole`s; mates
  tab↔mortise row, nut↔hole, finger edges pairwise.

### 5.6 Fit test coupon

Cut it before the real job to find the fit and allowance. Inputs: thickness t, process, tool, corners, material.
Parts in a row 5 mm apart:

1. **Comb**: a strip 40 mm high, 12 pitches long, with **11 slots from the top edge, 15 mm deep, widths t − 0.10 …
   t + 0.40 in 0.05 steps**. Pitch = max(12 mm, 3t); the first slot centred one pitch from the end. Each slot labelled
   just below it with its clearance (`-0.10`, `-0.05`, `+0.00` … `+0.40`), 3 mm cap height, engraved.
2. **Test strip** 20 × 80 mm to push into the slots and mortises.
3. Router only: a strip 40 mm high, 30 × 7 = 210 mm long, with **five mortises t + 0.10 wide and 20 mm long** (standing
   across the strip, y 12…32), centres 30 mm apart, cut with **corner allowance 0, 0.1, 0.2, 0.3, 0.4** (labelled `U0` …
   `U0.4`), and **one blind housing** t + 0.10 × 20 mm, t/2 deep, with hidden reliefs (labelled `BLIND`).

Widths are exact (no fit clearance). The slots and mortises are features, so reliefs come from §4 (each mortise with
its own allowance). The user cuts it, tries the strip, and types the clearance and allowance that felt right.

PutiaCNC: a generator in core (like `surface.rs`/`sample.rs`) plus a window; add the profile/pocket/engrave operations
the way the box generator adds its outside cut (depth t + 0.2).

---

## 6. Checks after a re-fit

**E** = error (export still allowed, but say so), **W** = warning. Each with a location the viewer can zoom to.

- E: a contour is invalid or open after adjustment. E: a conflict or regeneration failure, listing every feature of the
  rolled-back joint.
- E: two features of a part overlap; W: they come closer than `min_web` (max(1.5, 0.5 × target)).
- W: a mortise, housing, hole or nut cross-cut closer to the outline than `min_web` (links at k = 0.5 exempt).
- W: parts that did not overlap before now overlap (they grew).
- Router — E: a slot, mortise or housing **narrower than tool + 0.1**; E: a nut cross-cut narrower than the tool;
  W: a relief fell back to a dogbone or had no room; W: an enabled feature corner without relief ("this corner will be
  round: r = 3 mm").
- Blind — E: depth > own sheet target − 1.5; W: the mate's tab not shortened (no mate); W: hidden reliefs not covered by
  the mate's shoulder.
- Captive nuts — E: the cross-cut leaves the part. W: screw size not in the hardware table.
- W: every skipped feature (`ambiguous`, `not_adjustable`, disabled) with the mates left out with it; W: a failed or
  skipped feature without a mate; W: position links that are off, listed.
- E: the result does not have the same number of parts, holes, pockets and loose chains as the input (allowing for blind
  conversions).

Compare features and parts through a spatial index of bounding boxes grown by `min_web`. In PutiaCNC these belong next
to `checks.rs` (but they read the drawing, not the toolpath) and show in the warnings chip.

---

## 7. Persistence and UI

### 7.1 Overrides by stable key, manual tagging

- **Feature key**: first 8 hex chars of a hash (slotfit: SHA-1; PutiaCNC has `sha256.rs`) over
  `kind|W×H|` + the feature's segment end points **relative to the part's bounding-box lower-left**, rounded to
  0.01 mm and sorted; W × H = the part's bounding box rounded to 0.1 mm. **Edge key**: kind `edge`, one segment.
  **Corner key**: kind `corner`, the vertex, computed on the part *as designed* (before edge moves) so it survives a
  thickness change. Keys survive moving the part; identical parts share keys, so one override applies to every copy.
- **Feature ids** for display: `P3.slot.2` (features of a part ordered by contour, then first segment index from the
  canonical start, numbered per kind).
- **Override** (stored by key in the project, with serde defaults so old files load):
  `enabled`, `width_anchor` / `depth_anchor` (`group` = follow), `own_clearance` + `clearance`, `corners` (`group` |
  auto | dogbone | tbone | none), `blind` + `depth`, `position {mode: auto | off | manual, edge, reference, k}`,
  `screw`, `screw_length`, `keep`, `mate` (auto | none | key of a feature on another part).
- **Manual tagging** (the safety net): click two parallel edges of a part; offer the kinds they can form (facing walls:
  slot on the outline, mortise on a hole, housing on a pocket; parallel lines running the same way: tab or notch).
  Stored as `{kind, edges: [edge key, edge key]}`; it replaces any detected feature using those segments and joins the
  group nearest its measure (or makes one). Mark a corner: none / fillet / force relief.
- A key that no longer matches is a warning, never silently dropped. A changed source file (hash differs) warns;
  overrides still match by key.

**PutiaCNC.** Store the analysis inputs per imported group (`ProjectData::groups` entry of the import): design
thickness(es), overrides, manual tags, corner overrides. Re-run detection on load rather than storing features.

### 7.2 Viewer

- Highlight by kind, each colour with a second cue (dash or hatch) and a legend: slot/mortise/housing blue `#2563eb`,
  finger edge orange `#ea580c`, tab/notch purple `#7c3aed`, captive nut teal `#0d9488`, reliefs dark red `#b91c1c`,
  problems red `#dc2626` (thick), skipped amber `#d97706`, the original as a light-grey dashed ghost.
- Hover a feature: tooltip "Slot · 3.02 → 4.10 mm wide · 22 mm deep · centre · confidence 0.95", its mates highlighted.
- Select: its override form; dimensions before and after; "Reset to group".
- Lists: Features, Problems, Repairs; clicking a row zooms and selects. Space flips original/result.
- Every edit re-runs re-fit → corners → checks in the background and redraws (PutiaCNC: the `preview.rs` ghost pattern:
  run on a scratch copy, draw what would change, apply = exactly that, one undo step).

### 7.3 Report

Per re-fit: units and scale, repairs, thickness groups, settings, **every feature with its before/after size and
position**, every blind housing and the tab to shorten, every problem, every skipped feature. PutiaCNC could add it to
the setup sheet.

### 7.4 The one small form

Default form, at most eight fields: target thickness, fit, keep outer/inner size, process, tool diameter, corners,
corner allowance (+ visible gap), (kerf for lasers). Plus Drawing quality on the import step. Everything else Advanced
or per feature. Most files need one number changed: the thickness.

---

## 8. Suggested order and tests

1. **Segment model + cleanup** (§1). Test: template outputs corrupted on purpose (lines split and doubled, gaps up to
   0.3 mm, arcs polygonised, shared edges, rotated 17°, wobbly hand-drawn lines from a fixed seed) repair to the clean
   segments within 0.01 mm (2 × `straighten_tolerance` for hand-drawn).
2. **Generators emitting features** (§5), starting by adding features/mates to the existing `box_panels`; then
   egg-crate, tab box, coupon. Golden outputs.
3. **Detection** (§2.1–2.4). Tests: every generator output detects design t with every feature enabled; a tab box
   whose mortises are 0.15 mm narrower gives design t, design_gap t − 0.15; a 3 mm finger box beside a 6 mm one gives
   two groups, each with its own features; a 3 mm slot in a 7 × 20 mm part is off.
4. **Re-fit** (§3). **The template oracle**: for random sizes and thicknesses (explicit finger counts, tab counts and
   pitches, since `auto` values change with t), generate at t₁, write DXF, import, detect, re-fit to t₂ (keep_outside
   with outside sizes, keep_inside with inside sizes), and compare with the generator's own output at t₂: same segments
   within 1e-6 mm, same features by kind and count. slotfit's ranges: t multiples of 0.1 in [2, 6], ≥ 5 finger segments
   per edge of 14–24 mm, egg-crate cells 20–40 mm with 25 mm overhang.
5. **Corners** (§4.1–4.4). Tests: the formulas give the table of §4.1 to 0.01 mm; a finger box with dogbones for a
   6.35 mm cutter, re-targeted for 6 mm with u = 0.2, has only relief arcs of radius 3.05; with `auto` every relief of
   every generator has the style and wall of §4.3's table.
6. **Position links, mates, joints, rollback** (§2.5, 2.6, 3.5, 3.8). Joint test: an egg-crate 23.3 mm long with one
   cell, overhang 10, t = 3 (two slots 0.3 mm apart), linked by hand to their crossing slots, re-fitted to 4 mm: the web
   would flip, so those slots and their mates keep their geometry and the error lists each joint.
7. **Blind housings and captive nuts** (§4.5, 3.6). Tests: a tab box with blind wall mortises has every mated bottom tab
   `depth − 0.2` deep; in an M3 tab box re-fitted with either anchor each cross-cut centre stays `screw_length − 2` from
   its wall's outer face.
8. **Existing reliefs, unit guess, manual tags, overrides by key** (§2.7, 2.8, 7.1). Test: overrides apply by key after
   the design is moved by (100, 50) mm.
9. **Checks** (§6): one fixture per E and W; generator outputs raise none.

---

## Appendix: all defaults in one place

| Name | Default | Where |
|---|---|---|
| fit | snug (router +0.10) | §3.2 |
| depth anchor | keep_outside (asked once per file with finger edges) | §3.4 |
| width anchor | centre | §3.3 |
| depth_offset | 0 | §3.1 |
| slot_extra_depth | 0 | §3.3 |
| corners | auto for routers, none for lasers | §4.3 |
| relief_on | feature_corners | §4.2 |
| corner allowance u | wood 0.2, other 0 | §4.1 |
| nut_allowance | 0.5 | §3.6 |
| relief_extra | 0.05 | §4.1 |
| bottom_clearance (blind tab) | 0.2 | §4.5 |
| blind depth | ½ own target; max own target − 1.5 | §4.5 |
| keep (captive nut) | screw_length | §3.6 |
| min_cluster_size | 3 | §2.2 |
| group_score_ratio | 0.3 | §2.2 |
| fit_pairing | auto = max(0.3, 2 × cluster_bandwidth) | §2.2 |
| min_confidence | 0.5 | §2.4 |
| position k values | 0.5, 1, 1.5, 2 (0.5 holes only); reach 3 × design | §2.5 |
| link confidence | 0.4 alone, 0.8 shared | §2.5 |
| mate tolerances | slot width 0.05, depth sum 0.5, tab/finger 0.2 | §2.6 |
| nut match | clearance 0.3, nut 0.5 | §2.3 |
| relief matcher | radius 0.5–8 mm, 0.01 mm | §2.7 |
| min_web | max(1.5, 0.5 × target) | §6 |
| router min slot width | tool + 0.1 | §6 |
| generator part spacing | 5 mm | §5.1 |
| tab_box tab length | max(10, 3t); tabs max(1, ⌊E / 3tw⌋) | §5.5 |
| screw length | 16 (M3), 20 (M4) | §5.5 |
| finger width | 2.5 t; n odd ≥ 3 | §5.2 |
| egg-crate overhang | 10 | §5.4 |
| coupon | 11 slots t−0.10…t+0.40 step 0.05, 15 deep, pitch max(12, 3t); mortises t+0.10 × 20, u 0…0.4; housing t/2 deep | §5.6 |
