"""Regenerating contours from edge moves (SPEC §6.8 steps 1–4).

Lines move along their left normal (the material side) by their displacement; vertices next to a moved line are
recomputed as intersections of the neighbouring lines; rigid members translate with their owner; round ends are
rebuilt with radius w/2 between their (moved) walls. Untouched segments and vertices stay exactly as drawn.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from slotfit.geom import (
    Arc,
    Contour,
    Line,
    Pt,
    Segment,
    add,
    cross,
    dist,
    dot,
    line_circle_intersections,
    line_intersection,
    mul,
    rot90,
    sub,
    unit,
)

PARALLEL_EPS = 1e-12  # |sin| below which two neighbouring lines are parallel
SAME_VECTOR = 1e-9  # [mm]


@dataclass
class ContourMoves:
    """What moves on one contour."""

    disp: dict[int, float] = field(default_factory=dict)  # line index -> displacement along its left normal [mm]
    trans: dict[int, Pt] = field(default_factory=dict)  # rigid members (arcs, lead-ins) -> translation vector
    rebuild: dict[int, float] = field(default_factory=dict)  # round ends -> extra shift along the walls' direction
    radius: dict[int, float] = field(default_factory=dict)  # arcs of a re-cut round hole -> new radius

    def empty(self) -> bool:
        return (
            not any(abs(v) > 0 for v in self.disp.values())
            and not any(v != (0.0, 0.0) for v in self.trans.values())
            and not self.rebuild
            and not self.radius
        )


class RegenFailure(Exception):
    def __init__(self, segments: list[int], reason: str) -> None:
        super().__init__(reason)
        self.segments = segments
        self.reason = reason


def left_normal(s: Segment) -> Pt:
    return rot90(unit(sub(s.b, s.a)))


def _vector(c: Contour, k: int, m: ContourMoves) -> Pt:
    s = c.segs[k]
    if k in m.disp and isinstance(s, Line):
        return mul(left_normal(s), m.disp[k])
    return m.trans.get(k, (0.0, 0.0))


def regenerate(c: Contour, m: ContourMoves, min_segment: float) -> Contour:
    """The contour after the moves, or RegenFailure naming the segments that failed."""
    if m.empty():
        return c
    n = len(c.segs)
    segs = c.segs
    vec = [_vector(c, k, m) for k in range(n)]
    moved = [vec[k] != (0.0, 0.0) or k in m.rebuild or k in m.radius for k in range(n)]
    scaled: dict[int, Arc] = {}
    for k, r in m.radius.items():
        arc = segs[k]
        if isinstance(arc, Arc) and arc.radius > 0:
            f = r / arc.radius
            centre = add(arc.c, vec[k])
            scaled[k] = Arc(add(centre, mul(sub(arc.a, arc.c), f)), add(centre, mul(sub(arc.b, arc.c), f)), centre, arc.ccw)
    # new infinite lines (point, direction) for lines
    lines: dict[int, tuple[Pt, Pt]] = {}
    for k, s in enumerate(segs):
        if isinstance(s, Line):
            lines[k] = (add(s.a, vec[k]), unit(sub(s.b, s.a)))
    verts: list[Pt] = [segs[k].b for k in range(n)]  # vertex k is the end of segment k / start of segment k + 1
    rebuilt: dict[int, Arc] = {}
    for j in m.rebuild:
        rebuilt[j] = _rebuild(c, j, lines, m.rebuild[j])
    for k in range(n):
        k1 = (k + 1) % n
        if not (moved[k] or moved[k1]):
            continue
        a, b = segs[k], segs[k1]
        if k in rebuilt:
            verts[k] = rebuilt[k].b
        elif k1 in rebuilt:
            verts[k] = rebuilt[k1].a
        elif k in scaled or k1 in scaled:
            ends = [x for x in ((scaled[k].b if k in scaled else None), (scaled[k1].a if k1 in scaled else None)) if x]
            if len(ends) == 2 and not _same(ends[0], ends[1]):
                raise RegenFailure([k, k1], "a re-cut arc no longer meets its neighbour")
            if k not in scaled or k1 not in scaled:
                raise RegenFailure([k, k1], "only whole circles can be re-cut")
            verts[k] = ends[0]
        elif isinstance(a, Line) and isinstance(b, Line):
            (p, d), (q, e) = lines[k], lines[k1]
            if abs(cross(d, e)) <= PARALLEL_EPS:
                if _same(vec[k], vec[k1]):
                    verts[k] = add(a.b, vec[k])
                else:
                    raise RegenFailure([k, k1], "two neighbouring moved lines are parallel")
            else:
                x = line_intersection(p, d, q, e)
                assert x is not None
                verts[k] = x
        elif isinstance(a, Arc) and not isinstance(b, Arc):
            if moved[k] or not moved[k1]:
                verts[k] = add(a.b, vec[k])
            else:  # a moved line meets an untouched arc: slide along the arc so the line stays parallel
                verts[k] = _on_arc(a, a.b, lines[k1], [k, k1])
        elif isinstance(b, Arc) and not isinstance(a, Arc):
            if moved[k1] or not moved[k]:
                verts[k] = add(b.a, vec[k1])
            else:
                verts[k] = _on_arc(b, b.a, lines[k], [k, k1])
        else:  # two arcs: both must translate alike
            if not _same(vec[k], vec[k1]):
                raise RegenFailure([k, k1], "two neighbouring arcs move differently")
            verts[k] = add(a.b, vec[k])
    out: list[Segment] = []
    for k, s in enumerate(segs):
        start, end = verts[k - 1], verts[k]
        if k in rebuilt:
            out.append(rebuilt[k])
        elif k in scaled:
            out.append(scaled[k])
        elif isinstance(s, Line):
            if not (moved[k] or moved[k - 1] or moved[(k + 1) % n]):
                out.append(s)
                continue
            new = Line(start, end)
            if new.length < min_segment or dot(sub(new.b, new.a), sub(s.b, s.a)) <= 0:
                raise RegenFailure([k], "a wall or web is shorter than the move")
            out.append(new)
        else:
            t = vec[k]
            if t != (0.0, 0.0):
                out.append(Arc(add(s.a, t), add(s.b, t), add(s.c, t), s.ccw))
            elif _same(start, s.a) and _same(end, s.b):
                out.append(s)
            else:  # an untouched arc trimmed or extended to a moved neighbour
                new_arc = Arc(start, end, s.c, s.ccw)
                if (
                    new_arc.length < min_segment
                    or (new_arc.sweep > 0) != (s.sweep > 0)
                    or (abs(new_arc.sweep) > abs(s.sweep) + math.pi)
                ):
                    raise RegenFailure([k], "an arc is shorter than the move")
                out.append(new_arc)
    return Contour(out, kind=c.kind, depth=c.depth, layer=c.layer)


def _on_arc(arc: Arc, old: Pt, line: tuple[Pt, Pt], segments: list[int]) -> Pt:
    """Where a moved line meets the circle of an untouched arc: the intersection nearest the old vertex."""
    p, d = line
    hits = line_circle_intersections(p, d, arc.c, arc.radius)
    if not hits:
        raise RegenFailure(segments, "a moved line no longer meets its neighbouring arc")
    return min(hits, key=lambda x: dist(x, old))


def _same(a: Pt, b: Pt) -> bool:
    return abs(a[0] - b[0]) <= SAME_VECTOR and abs(a[1] - b[1]) <= SAME_VECTOR


def _rebuild(c: Contour, j: int, lines: dict[int, tuple[Pt, Pt]], shift: float) -> Arc:
    """A round end (slot bottom, stadium end) rebuilt between its two neighbouring walls with radius w/2."""
    n = len(c.segs)
    arc = c.segs[j]
    assert isinstance(arc, Arc)
    pa, da = lines[(j - 1) % n]
    pb, _db = lines[(j + 1) % n]
    na = rot90(da)
    width = dot(sub(pb, pa), na)
    mid_point = add(pa, mul(na, width / 2))
    # the old centre's position along the walls, moved by ``shift`` (slot extra depth)
    t = dot(sub(arc.c, mid_point), da) + shift
    centre = add(mid_point, mul(da, t))
    r = abs(width) / 2
    start = add(centre, mul(na, -width / 2))
    end = add(centre, mul(na, width / 2))
    return Arc(start, end, centre, arc.ccw) if r > 0 else arc
