"""Shared test helpers: segment set comparison within a tolerance."""

from __future__ import annotations

import math
from collections import defaultdict

from slotfit.geom import Arc, Line, Pt, Segment
from slotfit.model import Drawing

CELL = 1.0  # [mm] grid hash cell


def _cells(p: Pt, tol: float = 0.0) -> list[tuple[int, int]]:
    cx, cy = math.floor(p[0] / CELL), math.floor(p[1] / CELL)
    r = 1 + math.ceil(tol / CELL)
    return [(cx + dx, cy + dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1)]


def _d(p: Pt, q: Pt, per_coordinate: bool) -> float:
    if per_coordinate:
        return max(abs(p[0] - q[0]), abs(p[1] - q[1]))
    return math.dist(p, q)


def same_segment(s: Segment, t: Segment, tol: float, per_coordinate: bool = False) -> bool:
    if type(s) is not type(t):
        return False
    forward = _d(s.a, t.a, per_coordinate) <= tol and _d(s.b, t.b, per_coordinate) <= tol
    backward = _d(s.a, t.b, per_coordinate) <= tol and _d(s.b, t.a, per_coordinate) <= tol
    if isinstance(s, Line):
        return forward or backward
    assert isinstance(t, Arc)
    if _d(s.c, t.c, per_coordinate) > tol:
        return False
    return (forward and s.ccw == t.ccw) or (backward and s.ccw != t.ccw)


def unmatched(
    a: list[Segment], b: list[Segment], tol: float, per_coordinate: bool = False
) -> tuple[list[Segment], list[Segment]]:
    """Segments of a without a partner in b and of b without a partner in a (one-to-one, within tol; with
    ``per_coordinate`` each coordinate within tol)."""
    index: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, t in enumerate(b):
        index[(math.floor(t.a[0] / CELL), math.floor(t.a[1] / CELL))].append(i)
        index[(math.floor(t.b[0] / CELL), math.floor(t.b[1] / CELL))].append(i)
    used: set[int] = set()
    missing: list[Segment] = []
    for s in a:
        found = None
        for cell in _cells(s.a, tol):
            for i in index.get(cell, []):
                if i not in used and same_segment(s, b[i], tol, per_coordinate):
                    found = i
                    break
            if found is not None:
                break
        if found is None:
            missing.append(s)
        else:
            used.add(found)
    extra = [t for i, t in enumerate(b) if i not in used]
    return missing, extra


def assert_same_segments(a: list[Segment], b: list[Segment], tol: float) -> None:
    missing, extra = unmatched(a, b, tol)
    assert not missing and not extra, f"{len(missing)} missing, e.g. {missing[:3]}; {len(extra)} extra, e.g. {extra[:3]}"


def drawing_segments(d: Drawing) -> list[Segment]:
    return [s for p in d.parts for c in p.contours for s in c.segs]


def sample_points(segs: list[Segment], step: float = 0.5) -> list[Pt]:
    pts: list[Pt] = []
    for s in segs:
        n = max(1, math.ceil(s.length / step))
        pts.extend(s.point_at(k / n) for k in range(n + 1))
    return pts


def max_distance(a: list[Segment], b: list[Segment]) -> float:
    """The largest distance from a point on a to the nearest segment of b (sampled every 0.5 mm)."""
    from slotfit.geom import closest_point
    from slotfit.repair.graph import BoxGrid

    index = BoxGrid(5.0)
    for i, t in enumerate(b):
        index.add(i, t.bbox())
    worst = 0.0
    for p in sample_points(a):
        near = index.query((p[0] - 0.5, p[1] - 0.5, p[0] + 0.5, p[1] + 0.5))
        d = min((math.dist(p, closest_point(p, b[i])) for i in near), default=math.inf)
        worst = max(worst, d)
    return worst


def assert_same_geometry(a: list[Segment], b: list[Segment], tol: float) -> None:
    """Both ways: every point of a is within tol of b and every point of b within tol of a."""
    ab, ba = max_distance(a, b), max_distance(b, a)
    assert ab <= tol and ba <= tol, f"geometry differs: {ab:.6f} / {ba:.6f} mm"
