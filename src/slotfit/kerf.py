"""Kerf compensation (SPEC §7.6): outlines grow and holes and pockets shrink by kerf / 2.

Each line and arc is offset (an offset arc is an arc) and neighbours are joined at their intersection. Whether the
result self-intersects is decided with a grid index over the offset segments (only non-neighbours whose boxes overlap
are tested). A contour that fails falls back to a Shapely mitre buffer whose arcs are fitted again; only that contour.
"""

from __future__ import annotations

import math

from slotfit.geom import (
    Arc,
    Contour,
    Line,
    Pt,
    Segment,
    cross,
    dist,
    dot,
    line_circle_intersections,
    line_intersection,
    offset_segment,
    seg_bbox,
    segments_intersect,
    sub,
)
from slotfit.model import Part
from slotfit.repair.graph import BoxGrid

SAME = 1e-9  # [mm] offset ends that already meet
FALLBACK_FLATTEN = 0.001  # [mm] chord tolerance of the polygon handed to Shapely
FALLBACK_ARC_FIT = 0.002  # [mm] arcs fitted back onto the buffered polygon


class OffsetFailure(Exception):
    pass


def _circle_circle(c1: Pt, r1: float, c2: Pt, r2: float) -> list[Pt]:
    d = dist(c1, c2)
    if d <= SAME or d > r1 + r2 + SAME or d < abs(r1 - r2) - SAME:
        return []
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    h = math.sqrt(max(r1 * r1 - a * a, 0.0))
    ex = ((c2[0] - c1[0]) / d, (c2[1] - c1[1]) / d)
    m = (c1[0] + ex[0] * a, c1[1] + ex[1] * a)
    return [(m[0] - ex[1] * h, m[1] + ex[0] * h), (m[0] + ex[1] * h, m[1] - ex[0] * h)]


def _junction(p: Segment, q: Segment, near: Pt) -> Pt:
    """Where offset segment p (ending near ``near``) meets offset segment q."""
    if dist(p.b, q.a) <= SAME:
        return p.b
    if isinstance(p, Line) and isinstance(q, Line):
        dp, dq = p.direction, q.direction
        if abs(cross(dp, dq)) <= 1e-12:
            raise OffsetFailure("parallel neighbours that do not meet")
        x = line_intersection(p.a, dp, q.a, dq)
        assert x is not None
        return x
    if isinstance(p, Line) and isinstance(q, Arc):
        pts = line_circle_intersections(p.a, p.direction, q.c, q.radius)
    elif isinstance(p, Arc) and isinstance(q, Line):
        pts = line_circle_intersections(q.a, q.direction, p.c, p.radius)
    else:
        assert isinstance(p, Arc) and isinstance(q, Arc)
        pts = _circle_circle(p.c, p.radius, q.c, q.radius)
    if not pts:
        raise OffsetFailure("neighbours that no longer meet")
    return min(pts, key=lambda x: dist(x, near))


def offset_contour(c: Contour, d: float) -> Contour:
    """Every segment moved to its right by d (away from the material), neighbours joined; OffsetFailure when a
    segment collapses or flips."""
    n = len(c.segs)
    try:
        off = [offset_segment(s, -d) for s in c.segs]
    except ValueError as exc:  # an arc smaller than the offset
        raise OffsetFailure(str(exc)) from exc
    joints = [_junction(off[k], off[(k + 1) % n], c.segs[k].b) for k in range(n)]
    out: list[Segment] = []
    for k, s in enumerate(c.segs):
        a, b = joints[k - 1], joints[k]
        o = off[k]
        if isinstance(o, Line):
            if dot(sub(b, a), sub(s.b, s.a)) <= 0:
                raise OffsetFailure("a segment collapses")
            out.append(Line(a, b))
        else:
            assert isinstance(s, Arc)
            arc = Arc(a, b, o.c, o.ccw)
            if abs(arc.sweep) > abs(s.sweep) + math.pi / 2 or dist(a, b) <= SAME < dist(s.a, s.b):
                raise OffsetFailure("an arc flips")
            out.append(arc)
    return Contour(out, kind=c.kind, depth=c.depth, layer=c.layer)


def _line_cross(a: Line, b: Line) -> bool:
    d1 = cross(sub(a.b, a.a), sub(b.a, a.a))
    d2 = cross(sub(a.b, a.a), sub(b.b, a.a))
    d3 = cross(sub(b.b, b.a), sub(a.a, b.a))
    d4 = cross(sub(b.b, b.a), sub(a.b, b.a))
    return d1 * d2 < 0 and d3 * d4 < 0


def self_intersects(c: Contour) -> bool:
    """Whether two non-neighbouring segments touch or cross, tested only where their boxes overlap."""
    n = len(c.segs)
    if n < 4:
        return False
    boxes = [s.bbox() for s in c.segs]
    x0, y0, x1, y1 = seg_bbox(c.segs)
    mean = sum(s.length for s in c.segs) / n
    cell = max(2.0 * mean, (max(x1 - x0, y1 - y0) or 1.0) / 4096, 1e-6)
    grid = BoxGrid(cell)
    for i, b in enumerate(boxes):
        grid.add(i, b)
    for i, s in enumerate(c.segs):
        bi = boxes[i]
        for j in grid.query(bi):
            if j <= i or j == (i + 1) % n or i == (j + 1) % n:
                continue
            bj = boxes[j]
            if bi[2] < bj[0] or bj[2] < bi[0] or bi[3] < bj[1] or bj[3] < bi[1]:
                continue
            t = c.segs[j]
            if isinstance(s, Line) and isinstance(t, Line):
                if _line_cross(s, t) or _touch(s, t):
                    return True
            elif segments_intersect(s, t, 1e-9):
                return True
    return False


def _touch(a: Line, b: Line) -> bool:
    from slotfit.geom import point_segment_distance

    return any(point_segment_distance(p, b) <= SAME for p in (a.a, a.b)) or any(
        point_segment_distance(p, a) <= SAME for p in (b.a, b.b)
    )


def buffered(c: Contour, d: float) -> Contour:
    """The Shapely fallback: the contour's region buffered with mitre joins by d (grow for outlines, shrink for holes
    and pockets), arcs fitted again; orientation and the canonical start of §5.6 kept."""
    import shapely
    from shapely.geometry import Polygon

    ccw = c.is_ccw()
    poly = Polygon(c.points(FALLBACK_FLATTEN))
    grown = poly.buffer(d if ccw else -d, join_style="mitre", mitre_limit=10.0)
    if grown.is_empty:
        raise OffsetFailure("the contour vanishes")
    if grown.geom_type != "Polygon":
        grown = max(shapely.get_parts(grown), key=lambda g: g.area)
    coords = [(float(x), float(y)) for x, y in grown.exterior.coords[:-1]]
    segs = _refit(coords)
    out = Contour(segs, kind=c.kind, depth=c.depth, layer=c.layer)
    return out.canonical(ccw)


def _refit(points: list[Pt]) -> list[Segment]:
    from slotfit.repair.steps import Context, Item, MergeCollinear, RefitArcs
    from slotfit.settings import RepairSettings, Tolerances

    tol = Tolerances(arc_fit_tolerance=FALLBACK_ARC_FIT).resolved()
    ctx = Context(tol=tol, settings=RepairSettings())
    n = len(points)
    items = [Item(Line(points[k], points[(k + 1) % n])) for k in range(n) if dist(points[k], points[(k + 1) % n]) > 0]
    items = MergeCollinear().run(items, ctx)
    items = RefitArcs().run(items, ctx)
    return _chain([it.seg for it in items])


def _chain(segs: list[Segment]) -> list[Segment]:
    """One closed chain of the segments, in order."""
    by_start: dict[tuple[float, float], Segment] = {}
    for s in segs:
        by_start[(round(s.a[0], 9), round(s.a[1], 9))] = s
    out = [segs[0]]
    while len(out) < len(segs):
        nxt = by_start.get((round(out[-1].b[0], 9), round(out[-1].b[1], 9)))
        if nxt is None or nxt is out[0]:
            break
        out.append(nxt)
    return out


def compensate(c: Contour, kerf: float) -> tuple[Contour, str]:
    """The contour with kerf compensation, and how: "offset", "buffered" (the Shapely fallback) or "kept" (it would
    vanish, so it is left as drawn)."""
    d = kerf / 2
    try:
        out = offset_contour(c, d)
        if not self_intersects(out):
            return out, "offset"
    except OffsetFailure:
        pass
    try:
        return buffered(c, d), "buffered"
    except OffsetFailure:
        return c, "kept"


def apply_kerf(part: Part, kerf: float) -> tuple[Part, int, list[int]]:
    """Every contour of the part compensated (each on its own); the number buffered by the fallback; the contours left
    as drawn because they would vanish."""
    if kerf <= 0:
        return part, 0, []
    contours = []
    fallbacks = 0
    kept: list[int] = []
    for ci, c in enumerate(part.contours):
        nc, how = compensate(c, kerf)
        contours.append(nc)
        fallbacks += how == "buffered"
        if how == "kept":
            kept.append(ci)
    new = Part(part.label, contours, part.valid, part.invalid_reason, part.invalid_at, part.body, part.thickness)
    return new, fallbacks, kept
