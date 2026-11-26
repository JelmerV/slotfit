"""Geometry: lines, arcs and closed contours (SPEC §3, §12.1).

Segments are frozen dataclasses (not Pydantic) because designs reach 50 000 segments; an arc is held exactly by its
end points, centre and direction, so it survives import, adjustment and export unchanged. Shapely is used only for
validity, area and containment (``Contour.polygon``).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Literal

Pt = tuple[float, float]

EPS = 1e-9  # [mm] coincidence of computed points
ANGLE_EPS = 1e-12  # [rad]
FLATTEN_TOLERANCE = 0.01  # [mm] default chord deviation when arcs are drawn as polylines
TAU = 2.0 * math.pi


# --------------------------------------------------------------------------------------------------------------------
# Vectors


def add(a: Pt, b: Pt) -> Pt:
    return (a[0] + b[0], a[1] + b[1])


def sub(a: Pt, b: Pt) -> Pt:
    return (a[0] - b[0], a[1] - b[1])


def mul(a: Pt, k: float) -> Pt:
    return (a[0] * k, a[1] * k)


def dot(a: Pt, b: Pt) -> float:
    return a[0] * b[0] + a[1] * b[1]


def cross(a: Pt, b: Pt) -> float:
    return a[0] * b[1] - a[1] * b[0]


def norm(a: Pt) -> float:
    return math.hypot(a[0], a[1])


def dist(a: Pt, b: Pt) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def unit(a: Pt) -> Pt:
    n = math.hypot(a[0], a[1])
    if n == 0:
        return (0.0, 0.0)
    return (a[0] / n, a[1] / n)


def rot90(a: Pt) -> Pt:
    """Rotate by +90° (counter-clockwise)."""
    return (-a[1], a[0])


def rot_neg90(a: Pt) -> Pt:
    return (a[1], -a[0])


def rotate(p: Pt, angle: float, about: Pt = (0.0, 0.0)) -> Pt:
    c, s = math.cos(angle), math.sin(angle)
    x, y = p[0] - about[0], p[1] - about[1]
    return (about[0] + c * x - s * y, about[1] + s * x + c * y)


def lerp(a: Pt, b: Pt, t: float) -> Pt:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def same_point(a: Pt, b: Pt, tol: float = EPS) -> bool:
    return abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol


def angle_of(v: Pt) -> float:
    return math.atan2(v[1], v[0])


def norm_angle(a: float) -> float:
    """Angle in [0, 2π)."""
    a = math.fmod(a, TAU)
    return a + TAU if a < 0 else a


def clean(v: float) -> float:
    """Turn -0.0 into 0.0 (deterministic output)."""
    return 0.0 if v == 0 else v


# --------------------------------------------------------------------------------------------------------------------
# Segments


@dataclass(frozen=True, slots=True)
class Line:
    a: Pt
    b: Pt

    @property
    def length(self) -> float:
        return dist(self.a, self.b)

    @property
    def direction(self) -> Pt:
        return unit(sub(self.b, self.a))

    @property
    def normal(self) -> Pt:
        """Left normal (outward for a clockwise hole, inward for a counter-clockwise outline)."""
        return rot90(self.direction)

    def reversed(self) -> Line:
        return Line(self.b, self.a)

    def translated(self, d: Pt) -> Line:
        return Line(add(self.a, d), add(self.b, d))

    def point_at(self, t: float) -> Pt:
        return lerp(self.a, self.b, t)

    def midpoint(self) -> Pt:
        return lerp(self.a, self.b, 0.5)

    def bbox(self) -> tuple[float, float, float, float]:
        return (min(self.a[0], self.b[0]), min(self.a[1], self.b[1]), max(self.a[0], self.b[0]), max(self.a[1], self.b[1]))

    def points(self, tol: float = FLATTEN_TOLERANCE) -> list[Pt]:
        return [self.a, self.b]

    def start_tangent(self) -> Pt:
        return self.direction

    def end_tangent(self) -> Pt:
        return self.direction


@dataclass(frozen=True, slots=True)
class Arc:
    """A circular arc from ``a`` to ``b`` about centre ``c``, counter-clockwise when ``ccw``."""

    a: Pt
    b: Pt
    c: Pt
    ccw: bool = True

    @property
    def radius(self) -> float:
        return dist(self.c, self.a)

    @property
    def start_angle(self) -> float:
        return angle_of(sub(self.a, self.c))

    @property
    def end_angle(self) -> float:
        return angle_of(sub(self.b, self.c))

    @property
    def sweep(self) -> float:
        """Signed sweep [rad]: positive counter-clockwise; a full circle (a == b) is ±2π."""
        d = norm_angle(self.end_angle - self.start_angle)
        if self.ccw:
            return d if d > ANGLE_EPS else TAU
        return -(TAU - d) if d > ANGLE_EPS else -TAU

    @property
    def length(self) -> float:
        return abs(self.sweep) * self.radius

    def reversed(self) -> Arc:
        return Arc(self.b, self.a, self.c, not self.ccw)

    def translated(self, d: Pt) -> Arc:
        return Arc(add(self.a, d), add(self.b, d), add(self.c, d), self.ccw)

    def point_at_angle(self, angle: float) -> Pt:
        r = self.radius
        return (self.c[0] + r * math.cos(angle), self.c[1] + r * math.sin(angle))

    def point_at(self, t: float) -> Pt:
        return self.point_at_angle(self.start_angle + self.sweep * t)

    def midpoint(self) -> Pt:
        return self.point_at(0.5)

    def contains_angle(self, angle: float) -> bool:
        """Whether the direction ``angle`` from the centre lies on the arc."""
        s = self.sweep
        rel = norm_angle(angle - self.start_angle) if s > 0 else norm_angle(self.start_angle - angle)
        return rel <= abs(s) + ANGLE_EPS

    def bbox(self) -> tuple[float, float, float, float]:
        xs = [self.a[0], self.b[0]]
        ys = [self.a[1], self.b[1]]
        r = self.radius
        for k in range(4):
            ang = k * math.pi / 2
            if self.contains_angle(ang):
                p = (self.c[0] + r * math.cos(ang), self.c[1] + r * math.sin(ang))
                xs.append(p[0])
                ys.append(p[1])
        return (min(xs), min(ys), max(xs), max(ys))

    def points(self, tol: float = FLATTEN_TOLERANCE) -> list[Pt]:
        """Polyline through the arc with chord deviation ≤ tol (end points exact)."""
        n = arc_steps(self.radius, abs(self.sweep), tol)
        a0, s = self.start_angle, self.sweep
        pts = [self.a]
        pts.extend(self.point_at_angle(a0 + s * i / n) for i in range(1, n))
        pts.append(self.b)
        return pts

    def start_tangent(self) -> Pt:
        r = unit(sub(self.a, self.c))
        return rot90(r) if self.ccw else rot_neg90(r)

    def end_tangent(self) -> Pt:
        r = unit(sub(self.b, self.c))
        return rot90(r) if self.ccw else rot_neg90(r)


Segment = Line | Arc


def arc_steps(radius: float, sweep: float, tol: float) -> int:
    if radius <= tol or sweep <= 0:
        return max(1, math.ceil(sweep / (math.pi / 2)))
    step = 2.0 * math.acos(max(-1.0, min(1.0, 1.0 - tol / radius)))
    return max(2, math.ceil(sweep / max(step, 1e-6)))


def arc_from_angles(c: Pt, r: float, a0: float, a1: float, ccw: bool = True) -> Arc:
    return Arc(
        (c[0] + r * math.cos(a0), c[1] + r * math.sin(a0)),
        (c[0] + r * math.cos(a1), c[1] + r * math.sin(a1)),
        c,
        ccw,
    )


def circle_arcs(c: Pt, r: float, ccw: bool = True) -> list[Segment]:
    """A full circle as two half arcs, starting at the leftmost point."""
    left = (c[0] - r, c[1])
    right = (c[0] + r, c[1])
    return [Arc(left, right, c, ccw), Arc(right, left, c, ccw)]


def seg_length(s: Segment) -> float:
    return s.length


def seg_bbox(segs: Iterable[Segment]) -> tuple[float, float, float, float]:
    x0 = y0 = math.inf
    x1 = y1 = -math.inf
    for s in segs:
        a, b, c, d = s.bbox()
        x0, y0, x1, y1 = min(x0, a), min(y0, b), max(x1, c), max(y1, d)
    return (x0, y0, x1, y1)


def transform_point(p: Pt, m: Sequence[float]) -> Pt:
    """Apply an affine matrix (a, b, c, d, e, f): x' = a x + c y + e, y' = b x + d y + f."""
    return (m[0] * p[0] + m[2] * p[1] + m[4], m[1] * p[0] + m[3] * p[1] + m[5])


def transform_segment(s: Segment, m: Sequence[float]) -> Segment:
    """Apply a similarity transform (rotation, uniform scale, translation, mirror) to a segment."""
    if isinstance(s, Line):
        return Line(transform_point(s.a, m), transform_point(s.b, m))
    det = m[0] * m[3] - m[1] * m[2]
    return Arc(transform_point(s.a, m), transform_point(s.b, m), transform_point(s.c, m), s.ccw if det > 0 else not s.ccw)


# --------------------------------------------------------------------------------------------------------------------
# Lines and intersections


def line_intersection(p: Pt, d: Pt, q: Pt, e: Pt) -> Pt | None:
    """Intersection of the infinite lines p + s·d and q + t·e, or None when parallel."""
    den = cross(d, e)
    if abs(den) < 1e-14 * max(1.0, norm(d) * norm(e)):
        return None
    s = cross(sub(q, p), e) / den
    return (p[0] + d[0] * s, p[1] + d[1] * s)


def project_on_line(p: Pt, a: Pt, d: Pt) -> Pt:
    """Projection of p on the line a + t·d (d a unit vector)."""
    t = dot(sub(p, a), d)
    return (a[0] + d[0] * t, a[1] + d[1] * t)


def point_line_distance(p: Pt, a: Pt, b: Pt) -> float:
    """Distance from p to the infinite line through a and b."""
    d = sub(b, a)
    n = norm(d)
    if n == 0:
        return dist(p, a)
    return abs(cross(d, sub(p, a))) / n


def point_segment_distance(p: Pt, s: Segment) -> float:
    return dist(p, closest_point(p, s))


def closest_point(p: Pt, s: Segment) -> Pt:
    if isinstance(s, Line):
        d = sub(s.b, s.a)
        n2 = dot(d, d)
        if n2 == 0:
            return s.a
        t = max(0.0, min(1.0, dot(sub(p, s.a), d) / n2))
        return (s.a[0] + d[0] * t, s.a[1] + d[1] * t)
    ang = angle_of(sub(p, s.c))
    if s.contains_angle(ang):
        return s.point_at_angle(ang)
    return s.a if dist(p, s.a) <= dist(p, s.b) else s.b


def line_circle_intersections(p: Pt, d: Pt, c: Pt, r: float) -> list[Pt]:
    """Intersections of the line p + t·d (d unit) with a circle, ordered by t."""
    f = sub(p, c)
    b = dot(f, d)
    cc = dot(f, f) - r * r
    disc = b * b - cc
    if disc < -1e-12:
        return []
    disc = max(disc, 0.0)
    sq = math.sqrt(disc)
    return [add(p, mul(d, -b - sq)), add(p, mul(d, -b + sq))]


def segments_intersect(s: Segment, t: Segment, tol: float = EPS) -> bool:
    """Whether two segments touch or cross (by flattening arcs finely)."""
    for a1, b1 in pairwise(s.points(0.001)):
        for a2, b2 in pairwise(t.points(0.001)):
            if _seg_seg(a1, b1, a2, b2, tol):
                return True
    return False


def _seg_seg(a: Pt, b: Pt, c: Pt, d: Pt, tol: float) -> bool:
    d1 = cross(sub(b, a), sub(c, a))
    d2 = cross(sub(b, a), sub(d, a))
    d3 = cross(sub(d, c), sub(a, c))
    d4 = cross(sub(d, c), sub(b, c))
    if ((d1 > tol and d2 < -tol) or (d1 < -tol and d2 > tol)) and ((d3 > tol and d4 < -tol) or (d3 < -tol and d4 > tol)):
        return True
    return any(_point_seg_dist(p, q, r) <= tol for p, q, r in ((c, a, b), (d, a, b), (a, c, d), (b, c, d)))


def _point_seg_dist(p: Pt, a: Pt, b: Pt) -> float:
    return dist(p, closest_point(p, Line(a, b)))


def pairwise(pts: Sequence[Pt]) -> Iterator[tuple[Pt, Pt]]:
    for i in range(len(pts) - 1):
        yield pts[i], pts[i + 1]


# --------------------------------------------------------------------------------------------------------------------
# Bulges (DXF)


def arc_from_bulge(p1: Pt, p2: Pt, bulge: float) -> Segment:
    """The segment from p1 to p2 with a DXF bulge (tan of a quarter of the included angle; > 0 = counter-clockwise)."""
    if abs(bulge) < 1e-12 or same_point(p1, p2, 1e-12):
        return Line(p1, p2)
    chord = sub(p2, p1)
    half = norm(chord) / 2.0
    offset = half * (1.0 - bulge * bulge) / (2.0 * bulge)  # along the chord's left normal
    centre = add(lerp(p1, p2, 0.5), mul(rot90(unit(chord)), offset))
    return Arc(p1, p2, centre, bulge > 0)


def bulge_of(arc: Arc) -> float:
    return math.tan(arc.sweep / 4.0)


# --------------------------------------------------------------------------------------------------------------------
# Offsets


def offset_segment(s: Segment, d: float) -> Segment:
    """Offset to the left by d (right for d < 0). An offset arc is an arc."""
    if isinstance(s, Line):
        n = mul(s.normal, d)
        return s.translated(n)
    r = s.radius
    # left of a counter-clockwise arc is towards the centre
    new_r = r - d if s.ccw else r + d
    if new_r <= 0:
        raise ValueError("offset collapses the arc")
    k = new_r / r
    a = add(s.c, mul(sub(s.a, s.c), k))
    b = add(s.c, mul(sub(s.b, s.c), k))
    return Arc(a, b, s.c, s.ccw)


# --------------------------------------------------------------------------------------------------------------------
# Contours

ContourKind = Literal["through", "pocket", "pocket_back"]


@dataclass
class Contour:
    """A closed list of segments (each ends where the next starts) with a depth."""

    segs: list[Segment]
    kind: ContourKind = "through"
    depth: float = 0.0  # [mm] pocket depth; 0 for through cuts (or a pocket whose depth is not known yet)
    layer: str = ""
    tags: list[frozenset[str]] = field(default_factory=list)  # per-segment roles (templates only)

    def __len__(self) -> int:
        return len(self.segs)

    @property
    def is_pocket(self) -> bool:
        return self.kind != "through"

    def signed_area(self) -> float:
        """Shoelace area including arc segments; > 0 for counter-clockwise."""
        total = 0.0
        for s in self.segs:
            total += cross(s.a, s.b) / 2.0
            if isinstance(s, Arc):
                sw = s.sweep
                r = s.radius
                total += r * r * (sw - math.sin(sw)) / 2.0
        return total

    def is_ccw(self) -> bool:
        return self.signed_area() > 0

    def reversed(self) -> Contour:
        segs = [s.reversed() for s in reversed(self.segs)]
        tags = list(reversed(self.tags)) if self.tags else []
        return replace(self, segs=segs, tags=tags)

    def oriented(self, ccw: bool) -> Contour:
        return self if self.is_ccw() == ccw else self.reversed()

    def rotated(self, start: int) -> Contour:
        if start == 0:
            return self
        segs = self.segs[start:] + self.segs[:start]
        tags = (self.tags[start:] + self.tags[:start]) if self.tags else []
        return replace(self, segs=segs, tags=tags)

    def canonical_start(self) -> int:
        """Index of the segment starting at the vertex nearest the bounding-box lower-left corner (SPEC §5.6)."""
        x0, y0, _, _ = self.bbox()
        best = 0
        best_d = math.inf
        for i, s in enumerate(self.segs):
            d = (s.a[0] - x0) ** 2 + (s.a[1] - y0) ** 2
            if d < best_d - 1e-12:
                best, best_d = i, d
        return best

    def canonical(self, ccw: bool) -> Contour:
        c = self.oriented(ccw)
        return c.rotated(c.canonical_start())

    def bbox(self) -> tuple[float, float, float, float]:
        return seg_bbox(self.segs)

    def translated(self, d: Pt) -> Contour:
        return replace(self, segs=[s.translated(d) for s in self.segs])

    def points(self, tol: float = FLATTEN_TOLERANCE) -> list[Pt]:
        """Closed polyline (first point not repeated)."""
        pts: list[Pt] = []
        for s in self.segs:
            pts.extend(s.points(tol)[:-1])
        return pts

    def polygon(self, tol: float = FLATTEN_TOLERANCE) -> object:
        from shapely.geometry import Polygon

        return Polygon(self.points(tol))

    def is_closed(self, tol: float = EPS) -> bool:
        if not self.segs:
            return False
        return all(same_point(self.segs[i].b, self.segs[(i + 1) % len(self.segs)].a, tol) for i in range(len(self.segs)))

    def length(self) -> float:
        return sum(s.length for s in self.segs)

    def contains_point(self, p: Pt) -> bool:
        """Even-odd test against the flattened contour."""
        pts = self.points(0.001)
        inside = False
        n = len(pts)
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if (y1 > p[1]) != (y2 > p[1]):
                x = x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1)
                if x > p[0]:
                    inside = not inside
        return inside


def merge_collinear_lines(
    segs: list[Segment], tags: list[frozenset[str]] | None = None, tol: float = 1e-9
) -> tuple[list[Segment], list[frozenset[str]]]:
    """Drop zero-length segments and merge consecutive collinear lines of a closed contour (tags are united)."""
    items: list[tuple[Segment, frozenset[str]]] = [
        (s, (tags[i] if tags else frozenset())) for i, s in enumerate(segs) if s.length > tol
    ]
    changed = True
    while changed and len(items) > 2:
        changed = False
        out: list[tuple[Segment, frozenset[str]]] = []
        for s, t in items:
            if out:
                p, pt = out[-1]
                if isinstance(p, Line) and isinstance(s, Line) and _collinear(p, s, tol):
                    out[-1] = (Line(p.a, s.b), pt | t)
                    changed = True
                    continue
            out.append((s, t))
        if len(out) > 2:
            first, ft = out[0]
            last, lt = out[-1]
            if isinstance(first, Line) and isinstance(last, Line) and _collinear(last, first, tol):
                out[0] = (Line(last.a, first.b), ft | lt)
                out.pop()
                changed = True
        items = out
    return [s for s, _ in items], [t for _, t in items]


def _collinear(p: Line, s: Line, tol: float) -> bool:
    d1 = sub(p.b, p.a)
    d2 = sub(s.b, s.a)
    if dot(d1, d2) <= 0:
        return False
    return point_line_distance(s.b, p.a, p.b) <= tol and point_line_distance(p.a, s.a, s.b) <= tol


def polyline_segments(points: Sequence[Pt], closed: bool) -> list[Segment]:
    segs: list[Segment] = [Line(points[i], points[i + 1]) for i in range(len(points) - 1)]
    if closed and len(points) > 2 and not same_point(points[-1], points[0]):
        segs.append(Line(points[-1], points[0]))
    return segs


def rect_contour(x0: float, y0: float, x1: float, y1: float, kind: ContourKind = "through", depth: float = 0.0) -> Contour:
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return Contour(polyline_segments(pts, True), kind=kind, depth=depth)


def round_pt(p: Pt, digits: int = 6) -> Pt:
    return (clean(round(p[0], digits)), clean(round(p[1], digits)))


def segment_key(s: Segment, digits: int = 6) -> tuple[object, ...]:
    """An orientation-independent key of a segment, rounded (for set comparisons in tests and dedupe)."""
    a, b = round_pt(s.a, digits), round_pt(s.b, digits)
    if isinstance(s, Line):
        return ("L", *sorted([a, b]))
    c = round_pt(s.c, digits)
    lo, hi = (a, b) if s.ccw else (b, a)
    return ("A", lo, hi, c)
