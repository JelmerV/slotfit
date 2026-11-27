"""The seven detectors of SPEC §5.3, run in their fixed order; a segment claimed by one is not used again."""

from __future__ import annotations

import itertools
import math
import statistics
from dataclasses import dataclass, field
from typing import Literal, Protocol

from slotfit.detect.measures import closed_shape_width, u_patterns
from slotfit.detect.shape import Ring, antiparallel, line_distance, parallel, perpendicular
from slotfit.detect.thickness import group_for
from slotfit.geom import Arc, Contour, Line, Pt, add, dot, mul, rot_neg90, sub
from slotfit.model import Drawing, Feature, Part
from slotfit.registry import Registry
from slotfit.settings import Group, Project, ResolvedTolerances, Screw

NUT_CLEARANCE_TOL = 0.3  # [mm] a captive-nut slot matches a screw clearance this closely
NUT_SIZE_TOL = 0.5  # [mm] its cross-cut matches the nut's across-flats and thickness this closely
ROW_TOL = 0.2  # [mm] tab widths and spacings match a row of mortises this closely
PIECE_TOL = 1e-6  # [mm] collinearity of the inner pieces of runs split by a captive nut


@dataclass
class Ctx:
    drawing: Drawing
    groups: list[Group]
    tol: ResolvedTolerances
    project: Project
    claimed: dict[tuple[str, int], set[int]] = field(default_factory=dict)
    runs: dict[tuple[str, int], list[Run]] = field(default_factory=dict)
    rows: list[Row] = field(default_factory=list)
    holes: list[tuple[str, int]] = field(default_factory=list)  # round through holes (part, contour)

    def taken(self, part: str, contour: int) -> set[int]:
        return self.claimed.setdefault((part, contour), set())

    def free(self, part: str, contour: int, indices: list[int]) -> bool:
        return not (set(indices) & self.taken(part, contour))

    def claim(self, part: str, contour: int, indices: list[int]) -> None:
        self.taken(part, contour).update(indices)


@dataclass
class Step:
    index: int
    inward: bool
    depth: float


@dataclass
class Run:
    pieces: list[int]
    steps: list[Step]
    outer: list[int]
    inner: list[int]
    group: Group
    extra: list[int] = field(default_factory=list)  # inner pieces added when runs split by a captive nut merge

    @property
    def starts_inner(self) -> bool:
        return self.pieces[0] in self.inner

    @property
    def ends_inner(self) -> bool:
        return self.pieces[-1] in self.inner


@dataclass
class Row:
    part: str
    direction: Pt  # along the row (the walls' direction)
    centres: list[float]  # positions along the row, sorted
    lengths: list[float]


class Detector(Protocol):
    @property
    def key(self) -> str: ...
    @property
    def label(self) -> str: ...

    def detect(self, part: Part, ctx: Ctx) -> list[Feature]: ...


# --------------------------------------------------------------------------------------------------------------------
# Steps and runs (finger edges, tabs, notches)


def find_steps(ring: Ring, ctx: Ctx) -> list[tuple[Step, Group]]:
    out: list[tuple[Step, Group]] = []
    ptol = ctx.tol.parallel_tolerance
    for k in range(ring.n):
        if not (ring.is_line(k - 1) and ring.is_line(k) and ring.is_line(k + 1)):
            continue
        da, dk, db = ring.d(k - 1), ring.d(k), ring.d(k + 1)
        if not parallel(da, db, ptol) or parallel(dk, da, ptol) or antiparallel(dk, da, ptol):
            continue
        t1, t2 = ring.turn(k - 1), ring.turn(k)
        if (t1, t2) not in ((1, -1), (-1, 1)):
            continue
        depth = line_distance(ring.seg(k - 1), ring.seg(k + 1))
        g = group_for(depth, "step", ctx.groups, ctx.tol)
        if g is None:
            continue
        out.append((Step(k, t1 == 1, depth), g))
    return out


def find_runs(ring: Ring, ctx: Ctx) -> list[Run]:
    steps = find_steps(ring, ctx)
    if not steps:
        return []
    by_index = {s.index: (s, g) for s, g in steps}
    n = ring.n

    def follows(a: Step, ga: Group, b: Step, gb: Group) -> bool:
        return (a.index + 2) % n == b.index and a.inward != b.inward and ga.name == gb.name

    starts = []
    for s, g in steps:
        prev = by_index.get((s.index - 2) % n)
        if prev is None or not follows(prev[0], prev[1], s, g):
            starts.append((s, g))
    runs: list[Run] = []
    for s, g in starts:
        chain = [s]
        while True:
            nxt = by_index.get((chain[-1].index + 2) % n)
            if nxt is None or not follows(chain[-1], g, nxt[0], nxt[1]) or nxt[0] is chain[0]:
                break
            chain.append(nxt[0])
        pieces = [ring.i(chain[0].index - 1)] + [ring.i(st.index + 1) for st in chain]
        outer: list[int] = []
        inner: list[int] = []
        for j, st in enumerate(chain):
            before, after = pieces[j], pieces[j + 1]
            o, i = (before, after) if st.inward else (after, before)
            if o not in outer and o not in inner:
                outer.append(o)
            if i not in inner and i not in outer:
                inner.append(i)
        runs.append(Run(pieces=pieces, steps=chain, outer=outer, inner=inner, group=g))
    return runs


def mortise_rows(drawing: Drawing, ctx: Ctx) -> list[Row]:
    """Rows of mortise and housing candidates per part: parallel, with their centres on one line along the walls."""
    rows: list[Row] = []
    for part in drawing.parts:
        cands: list[tuple[Pt, Pt, float]] = []
        for ci, c in enumerate(part.contours):
            if ci == 0:
                continue
            shape = closed_shape_width(c, ctx.tol)
            if shape is None or group_for(shape[0], "gap", ctx.groups, ctx.tol) is None:
                continue
            w = c.segs[shape[2][0]]
            d = (w.b[0] - w.a[0], w.b[1] - w.a[1])
            norm = math.hypot(*d)
            d = (d[0] / norm, d[1] / norm)
            if d[0] < -1e-9 or (abs(d[0]) <= 1e-9 and d[1] < 0):
                d = (-d[0], -d[1])
            x0, y0, x1, y1 = c.bbox()
            cands.append((((x0 + x1) / 2, (y0 + y1) / 2), d, shape[1]))
        used: set[int] = set()
        for i, (ci_, di, _) in enumerate(cands):
            if i in used:
                continue
            members = [i]
            for j in range(i + 1, len(cands)):
                cj, dj, _ = cands[j]
                if j in used or not parallel(di, dj, ctx.tol.parallel_tolerance):
                    continue
                off = abs((cj[0] - ci_[0]) * di[1] - (cj[1] - ci_[1]) * di[0])
                if off <= ROW_TOL:
                    members.append(j)
            used.update(members)
            pos = sorted((dot(cands[m][0], di), cands[m][2]) for m in members)
            rows.append(Row(part.label, di, [p for p, _ in pos], [length for _, length in pos]))
    return rows


def row_matches(run: Run, ring: Ring, part: str, rows: list[Row], ptol: float) -> bool:
    """Whether the run's protrusions match a row of mortises in another part (count, widths and spacing ±0.2 mm)."""
    d = ring.d(run.outer[0])
    centres = sorted(dot(ring.seg(k).midpoint(), d) for k in run.outer)
    widths = [ring.seg(k).length for k in run.outer]
    for row in rows:
        if row.part == part or len(row.centres) != len(centres):
            continue
        if any(abs(w - length) > ROW_TOL for w, length in zip(sorted(widths), sorted(row.lengths), strict=True)):
            continue
        gaps_a = [b - a for a, b in itertools.pairwise(centres)]
        gaps_b = [b - a for a, b in zip(row.centres, row.centres[1:], strict=False)]
        if all(abs(a - b) <= ROW_TOL for a, b in zip(gaps_a, gaps_b, strict=True)):
            return True
    return False


def classify_run(run: Run, ring: Ring, part: str, ctx: Ctx) -> Literal["finger_edge", "tab", "notch"]:
    n_out, n_in = len(run.outer), len(run.inner)
    shouldered = run.starts_inner and run.ends_inner
    if len(run.steps) >= 3 and n_out >= 2 and n_in >= 2:
        if shouldered and row_matches(run, ring, part, ctx.rows, ctx.tol.parallel_tolerance):
            return "tab"
        return "finger_edge"
    if shouldered and n_out >= 1:
        return "tab"
    return "notch"


def merge_split_runs(runs: list[Run], ring: Ring, taken: set[int]) -> list[Run]:
    """Join runs on one edge line that a claimed feature (a captive nut's T-slot) cut apart."""
    if len(runs) < 2:
        return runs
    out = [runs[0]]
    for r in runs[1:]:
        prev = out[-1]
        a, b = prev.pieces[-1], r.pieces[0]
        between = [ring.i(k) for k in range(a + 1, a + ((b - a) % ring.n))]
        if (
            prev.ends_inner
            and r.starts_inner
            and between
            and all(k in taken for k in between)
            and parallel(ring.d(a), ring.d(b), 1e-6)
            and line_distance(ring.seg(a), ring.seg(b)) <= PIECE_TOL
            and prev.group.name == r.group.name
        ):
            merged = Run(prev.pieces + r.pieces, prev.steps + r.steps, prev.outer + r.outer, prev.inner + r.inner, prev.group)
            out[-1] = merged
        else:
            out.append(r)
    return out


def _run_feature(kind: str, run: Run, ring: Ring, part: Part, ci: int, measured_len: float) -> Feature:
    d = ring.d(run.pieces[0])
    outward = rot_neg90(d)  # the material is on the left, so outward is to the right
    depth = statistics.median(s.depth for s in run.steps)
    f = Feature(kind=kind, source="detected", part=part.label, contour=ci, depth=part.contours[ci].depth, group=run.group.name)
    f.roles.outer = sorted(run.outer)
    f.roles.inner = sorted(run.inner)
    f.roles.connectors = sorted(s.index for s in run.steps)
    f.measured.value = depth
    f.measured.length = measured_len
    f.measured.count = len(run.outer)
    f.axis.direction = outward
    f.axis.origin = ring.seg(run.outer[0]).midpoint() if run.outer else ring.seg(run.pieces[0]).midpoint()
    return f


class _RunDetector:
    key = ""
    label = ""
    kind = ""

    def detect(self, part: Part, ctx: Ctx) -> list[Feature]:
        out: list[Feature] = []
        for ci, c in enumerate(part.contours):
            if c.kind != "through":
                continue
            ring = Ring(c)
            key = (part.label, ci)
            if key not in ctx.runs:
                ctx.runs[key] = merge_split_runs(find_runs(ring, ctx), ring, ctx.taken(part.label, ci))
            for run in ctx.runs[key]:
                segs = run.pieces + [s.index for s in run.steps]
                if not ctx.free(part.label, ci, segs):
                    continue
                kind = classify_run(run, ring, part.label, ctx)
                if kind != self.kind:
                    continue
                if kind == "notch":
                    out.extend(self._notches(run, ring, part, ci, ctx))
                    continue
                length = (
                    sum(ring.seg(k).length for k in run.pieces)
                    if kind == "finger_edge"
                    else statistics.median(ring.seg(k).length for k in run.outer)
                )
                f = _run_feature(kind, run, ring, part, ci, length)
                ctx.claim(part.label, ci, segs)
                out.append(f)
        return out

    def _notches(self, run: Run, ring: Ring, part: Part, ci: int, ctx: Ctx) -> list[Feature]:
        return []


class FingerEdgeDetector(_RunDetector):
    key = "finger_edge"
    label = "Finger edge"
    kind = "finger_edge"


class TabDetector(_RunDetector):
    key = "tab"
    label = "Tab"
    kind = "tab"


class NotchDetector(_RunDetector):
    key = "notch"
    label = "Notch"
    kind = "notch"

    def _notches(self, run: Run, ring: Ring, part: Part, ci: int, ctx: Ctx) -> list[Feature]:
        out = []
        for k in run.inner:
            j = run.pieces.index(k)
            steps = [run.steps[m] for m in (j - 1, j) if 0 <= m < len(run.steps)]
            outer = [
                p
                for p in (run.pieces[j - 1] if j > 0 else None, run.pieces[j + 1] if j + 1 < len(run.pieces) else None)
                if p is not None
            ]
            segs = [k, *outer, *(s.index for s in steps)]
            if not ctx.free(part.label, ci, segs):
                continue
            sub = Run(pieces=[p for p in run.pieces if p in segs], steps=steps, outer=outer, inner=[k], group=run.group)
            f = _run_feature("notch", sub, ring, part, ci, ring.seg(k).length)
            width = ring.seg(k).length
            if abs(width - run.group.design_gap) <= ctx.tol.match_tolerance(run.group.design):
                f.status = "ambiguous"
                f.reason = "the notch is about as wide as the sheet: a slot or a step?"
            ctx.claim(part.label, ci, segs)
            out.append(f)
        return out


# --------------------------------------------------------------------------------------------------------------------
# Slots


class SlotDetector:
    key = "slot"
    label = "Slot"

    def detect(self, part: Part, ctx: Ctx) -> list[Feature]:
        out: list[Feature] = []
        for ci, c in enumerate(part.contours):
            if c.kind != "through" or (ci > 0 and closed_shape_width(c, ctx.tol) is not None):
                continue  # a closed rectangle or stadium is a mortise, not an open slot
            ring = Ring(c)
            for u in u_patterns(ring, ctx.tol):
                if not u.concave:
                    continue
                a, b = u.first, u.last
                middle = [ring.i(k) for k in range(a + 1, a + ((b - a) % ring.n))]
                if not ctx.free(part.label, ci, [a, b, *middle]):
                    continue
                g = group_for(u.width, "gap", ctx.groups, ctx.tol)
                if g is None:
                    continue
                lead_a = _lead_in(ring, a, before=True, tol=ctx.tol)
                lead_b = _lead_in(ring, b, before=False, tol=ctx.tol)
                depth = max(ring.seg(a).length, ring.seg(b).length) + max(
                    (ring.seg(k).length for k in lead_a + lead_b), default=0.0
                )
                if depth <= u.width:
                    continue
                if any(not isinstance(ring.seg(k), Line | Arc) for k in middle):
                    continue
                f = Feature(kind="slot", source="detected", part=part.label, contour=ci, depth=c.depth, group=g.name)
                f.roles.walls = [a, b]
                f.roles.bottom = middle
                f.roles.rigid = sorted([k for k in middle if isinstance(ring.seg(k), Arc)] + lead_a + lead_b)
                mouth_a = ring.i(a - 1 - len(lead_a))
                mouth_b = ring.i(b + 1 + len(lead_b))
                f.roles.mouth = sorted({mouth_a, mouth_b})
                f.measured.value = u.width
                f.measured.length = depth
                f.axis.direction = ring.d(a)
                f.axis.origin = ring.seg(a).a
                ctx.claim(part.label, ci, [a, b, *middle, *lead_a, *lead_b])
                out.append(f)
        return out


def _lead_in(ring: Ring, wall: int, before: bool, tol: ResolvedTolerances) -> list[int]:
    """A short segment between the wall and the edge at the slot's mouth (a chamfered entry), if there is one."""
    k = wall - 1 if before else wall + 1
    edge = wall - 2 if before else wall + 2
    s = ring.seg(k)
    if not ring.is_line(k) or s.length > tol.lead_in_max or not ring.is_line(edge):
        return []
    wd = ring.d(wall)
    if parallel(ring.d(k), wd, tol.parallel_tolerance) or antiparallel(ring.d(k), wd, tol.parallel_tolerance):
        return []
    if not perpendicular(ring.d(edge), wd, tol.parallel_tolerance):
        return []
    return [ring.i(k)]


# --------------------------------------------------------------------------------------------------------------------
# Closed features: mortises and housings


class _ClosedDetector:
    key = ""
    label = ""
    pocket = False

    def detect(self, part: Part, ctx: Ctx) -> list[Feature]:
        out: list[Feature] = []
        for ci, c in enumerate(part.contours):
            if ci == 0 or (c.kind != "through") == (not self.pocket):
                continue
            if not ctx.free(part.label, ci, list(range(len(c.segs)))):
                continue
            shape = closed_shape_width(c, ctx.tol)
            if shape is None:
                continue
            width, length, walls, ends = shape
            g = group_for(width, "gap", ctx.groups, ctx.tol)
            if g is None:
                continue
            f = Feature(kind=self.key, source="detected", part=part.label, contour=ci, depth=c.depth, group=g.name)
            f.roles.walls = walls
            if all(isinstance(c.segs[k], Arc) for k in ends):
                f.roles.rigid = ends
            else:
                f.roles.connectors = ends
            f.measured.value = width
            f.measured.length = length
            ring = Ring(c)
            f.axis.direction = ring.d(walls[0])
            f.axis.origin = c.segs[walls[0]].midpoint()
            if length - width <= ctx.tol.match_tolerance(g.design) and all(isinstance(c.segs[k], Line) for k in ends):
                f.status = "ambiguous"
                f.reason = "a square hole about as wide as the sheet: which pair of sides are the walls?"
            ctx.claim(part.label, ci, list(range(len(c.segs))))
            out.append(f)
        return out


class MortiseDetector(_ClosedDetector):
    key = "mortise"
    label = "Mortise"
    pocket = False


class HousingDetector(_ClosedDetector):
    key = "housing"
    label = "Housing"
    pocket = True


# --------------------------------------------------------------------------------------------------------------------
# Captive nuts


def _offset(ring: Ring, k: int, origin: Pt, axis: Pt) -> float:
    """Signed distance along ``axis`` from origin to the line of segment k (k perpendicular to axis)."""
    return dot(sub(ring.seg(k).midpoint(), origin), axis)


class CaptiveNutDetector:
    key = "captive_nut"
    label = "Captive nut"

    def detect(self, part: Part, ctx: Ctx) -> list[Feature]:
        c = part.contours[0]
        ring = Ring(c)
        out: list[Feature] = []
        if ring.n < 13:
            return out
        ptol = ctx.tol.parallel_tolerance
        for start in range(ring.n):
            idx = [ring.i(start + k) for k in range(11)]
            if not ctx.free(part.label, 0, idx) or not all(ring.is_line(k) for k in idx):
                continue
            w1, n1, s1, f1, w2, e, w3, f2, s2, n2, w4 = idx
            axis = ring.d(w1)
            if not (parallel(ring.d(s1), axis, ptol) and parallel(ring.d(w2), axis, ptol)):
                continue
            if not all(antiparallel(ring.d(k), axis, ptol) for k in (w3, s2, w4)):
                continue
            if not all(perpendicular(ring.d(k), axis, ptol) for k in (n1, f1, e, f2, n2)):
                continue
            before, after = ring.i(start - 1), ring.i(start + 11)
            if not (ring.is_line(before) and ring.is_line(after) and perpendicular(ring.d(before), axis, ptol)):
                continue
            clearance = line_distance(ring.seg(w1), ring.seg(w4))
            cross_cut = line_distance(ring.seg(s1), ring.seg(s2))
            mouth = ring.seg(w1).a
            nut_near = _offset(ring, n1, mouth, axis)
            nut_far = _offset(ring, f1, mouth, axis)
            nut_t = abs(nut_far - nut_near)
            screw = _match_screw(clearance, cross_cut, nut_t, ctx.project.hardware)
            if screw is None:
                continue
            centre = (nut_near + nut_far) / 2
            g = _edge_group(ctx, part, before) or (ctx.groups[0] if ctx.groups else None)
            if g is None:
                continue
            f = Feature(kind="captive_nut", source="detected", part=part.label, contour=0, depth=c.depth, group=g.name)
            f.roles.walls = [w1, w2, w3, w4]
            f.roles.nut = [n1, s1, f1, f2, s2, n2]
            f.roles.bottom = [e]
            f.roles.mouth = sorted({before, after})
            f.measured.screw = screw.size
            f.measured.length = centre
            f.measured.value = centre + g.design + 2.0
            f.measured.extra = [clearance, cross_cut, nut_t]
            f.axis.direction = axis
            f.axis.origin = mouth
            ctx.claim(part.label, 0, idx)
            out.append(f)
        return out


def _edge_group(ctx: Ctx, part: Part, edge: int) -> Group | None:
    """The group of a step run on the same edge line, if any (the sheet the screw passes through)."""
    ring = Ring(part.contours[0])
    for run in find_runs(ring, ctx):
        for k in run.inner + run.outer:
            if parallel(ring.d(k), ring.d(edge), 1e-6) and line_distance(ring.seg(k), ring.seg(edge)) <= PIECE_TOL:
                return run.group
    return None


def _match_screw(clearance: float, cross_cut: float, nut_t: float, hardware: list[Screw]) -> Screw | None:
    best: tuple[float, Screw] | None = None
    for s in hardware:
        e1, e2, e3 = abs(clearance - s.clearance), abs(cross_cut - s.nut_af), abs(nut_t - s.nut_t)
        if e1 <= NUT_CLEARANCE_TOL and e2 <= NUT_SIZE_TOL and e3 <= NUT_SIZE_TOL and (best is None or e1 + e2 + e3 < best[0]):
            best = (e1 + e2 + e3, s)
    return best[1] if best else None


# --------------------------------------------------------------------------------------------------------------------


def round_holes(part: Part) -> list[int]:
    """Through holes that are full circles (two arcs of one circle)."""
    out = []
    for ci, c in enumerate(part.contours):
        if ci == 0 or c.kind != "through" or len(c.segs) != 2:
            continue
        a, b = c.segs
        if isinstance(a, Arc) and isinstance(b, Arc) and math.dist(a.c, b.c) <= 1e-6 and abs(a.radius - b.radius) <= 1e-6:
            out.append(ci)
    return out


DETECTORS: Registry[Detector] = Registry("detector", "slotfit.detectors")
for _d in (
    CaptiveNutDetector(),
    FingerEdgeDetector(),
    SlotDetector(),
    TabDetector(),
    NotchDetector(),
    MortiseDetector(),
    HousingDetector(),
):
    DETECTORS.add(_d.key, _d)
ORDER: tuple[str, ...] = ("captive_nut", "finger_edge", "slot", "tab", "notch", "mortise", "housing")


def run_detectors(
    drawing: Drawing, groups: list[Group], project: Project, tol: ResolvedTolerances
) -> tuple[list[Feature], Ctx]:
    ctx = Ctx(drawing=drawing, groups=groups, tol=tol, project=project)
    if not groups:
        return [], ctx
    ctx.rows = mortise_rows(drawing, ctx)
    features: list[Feature] = []
    keys = list(ORDER) + [k for k in DETECTORS if k not in ORDER]
    for part in drawing.parts:
        if not part.valid:
            continue
        for key in keys:
            features.extend(DETECTORS.get(key).detect(part, ctx))
    _ = (Contour, add, mul)
    return features, ctx
