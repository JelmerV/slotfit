"""Cyclic access to a contour's segments for the detectors, with directions, turns and line distances.

Every contour has the material on its left (outlines counter-clockwise, holes and pockets clockwise), so a left turn
is a convex corner of the material and a right turn a concave one.
"""

from __future__ import annotations

import math

from slotfit.geom import Arc, Contour, Line, Pt, Segment, cross, dot, sub, unit

TURN_EPS = 1e-9


class Ring:
    def __init__(self, contour: Contour) -> None:
        self.c = contour
        self.segs = contour.segs
        self.n = len(contour.segs)

    def i(self, k: int) -> int:
        return k % self.n

    def seg(self, k: int) -> Segment:
        return self.segs[k % self.n]

    def is_line(self, k: int) -> bool:
        return isinstance(self.segs[k % self.n], Line)

    def d(self, k: int) -> Pt:
        """Direction of a line (unit)."""
        s = self.segs[k % self.n]
        return unit(sub(s.b, s.a))

    def turn(self, k: int) -> int:
        """+1 left, -1 right, 0 straight at the vertex between segment k and k + 1."""
        a = self.seg(k).end_tangent()
        b = self.seg(k + 1).start_tangent()
        c = cross(a, b)
        if abs(c) <= TURN_EPS:
            return 0
        return 1 if c > 0 else -1


def angle_between(a: Pt, b: Pt) -> float:
    """Unsigned angle between two unit directions [rad]."""
    return math.atan2(abs(cross(a, b)), dot(a, b))


def parallel(a: Pt, b: Pt, tol_deg: float) -> bool:
    """Same direction within tol."""
    return dot(a, b) > 0 and angle_between(a, b) <= math.radians(tol_deg)


def antiparallel(a: Pt, b: Pt, tol_deg: float) -> bool:
    return dot(a, b) < 0 and angle_between(a, (-b[0], -b[1])) <= math.radians(tol_deg)


def perpendicular(a: Pt, b: Pt, tol_deg: float) -> bool:
    return abs(math.degrees(angle_between(a, b)) - 90.0) <= tol_deg


def line_distance(s: Segment, t: Segment) -> float:
    """Distance between the (parallel) lines of two segments, measured from t's midpoint to s's line."""
    d = unit(sub(s.b, s.a))
    m = t.midpoint()
    return abs(cross(d, sub(m, s.a)))


def signed_offset(edge: Segment, p: Pt) -> float:
    """Distance of p from the edge's line, positive on the material side (left of the edge's direction)."""
    d = unit(sub(edge.b, edge.a))
    return cross(d, sub(p, edge.a))


def is_arc(s: Segment) -> bool:
    return isinstance(s, Arc)
