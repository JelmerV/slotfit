"""Shared test helpers: segment set comparison within a tolerance."""

from __future__ import annotations

import math
from collections import defaultdict

from slotfit.geom import Arc, Line, Pt, Segment
from slotfit.model import Drawing

CELL = 1.0  # [mm] grid hash cell


def _cells(p: Pt) -> list[tuple[int, int]]:
    cx, cy = math.floor(p[0] / CELL), math.floor(p[1] / CELL)
    return [(cx + dx, cy + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]


def same_segment(s: Segment, t: Segment, tol: float) -> bool:
    if type(s) is not type(t):
        return False
    forward = math.dist(s.a, t.a) <= tol and math.dist(s.b, t.b) <= tol
    backward = math.dist(s.a, t.b) <= tol and math.dist(s.b, t.a) <= tol
    if isinstance(s, Line):
        return forward or backward
    assert isinstance(t, Arc)
    if math.dist(s.c, t.c) > tol:
        return False
    return (forward and s.ccw == t.ccw) or (backward and s.ccw != t.ccw)


def unmatched(a: list[Segment], b: list[Segment], tol: float) -> tuple[list[Segment], list[Segment]]:
    """Segments of a without a partner in b and of b without a partner in a (one-to-one, within tol)."""
    index: dict[tuple[int, int], list[int]] = defaultdict(list)
    for i, t in enumerate(b):
        index[(math.floor(t.a[0] / CELL), math.floor(t.a[1] / CELL))].append(i)
        index[(math.floor(t.b[0] / CELL), math.floor(t.b[1] / CELL))].append(i)
    used: set[int] = set()
    missing: list[Segment] = []
    for s in a:
        found = None
        for cell in _cells(s.a):
            for i in index.get(cell, []):
                if i not in used and same_segment(s, b[i], tol):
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
