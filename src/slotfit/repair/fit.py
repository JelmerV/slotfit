"""Least-squares line and circle fits for straightening and arc re-fitting (SPEC §4.2)."""

from __future__ import annotations

import math
from collections.abc import Sequence

from slotfit.geom import Pt

DEGENERATE = 1e-12


def fit_line(points: Sequence[Pt]) -> tuple[Pt, Pt, float]:
    """Total least-squares line: (a point on it, unit direction, largest distance of a point from it).

    The direction points from the first towards the last point.
    """
    n = len(points)
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    sxx = sum((p[0] - mx) ** 2 for p in points)
    syy = sum((p[1] - my) ** 2 for p in points)
    sxy = sum((p[0] - mx) * (p[1] - my) for p in points)
    angle = 0.5 * math.atan2(2.0 * sxy, sxx - syy)
    d = (math.cos(angle), math.sin(angle))
    first, last = points[0], points[-1]
    if (last[0] - first[0]) * d[0] + (last[1] - first[1]) * d[1] < 0:
        d = (-d[0], -d[1])
    dev = max(abs((p[0] - mx) * d[1] - (p[1] - my) * d[0]) for p in points)
    return (mx, my), d, dev


def project(p: Pt, origin: Pt, d: Pt) -> Pt:
    t = (p[0] - origin[0]) * d[0] + (p[1] - origin[1]) * d[1]
    return (origin[0] + d[0] * t, origin[1] + d[1] * t)


def fit_circle(points: Sequence[Pt]) -> tuple[Pt, float, float] | None:
    """Algebraic (Kåsa) circle fit refined by Gauss–Newton: (centre, radius, largest radial deviation), or None."""
    n = len(points)
    if n < 3:
        return None
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    suu = suv = svv = suuu = svvv = suvv = svuu = 0.0
    for x, y in points:
        u, v = x - mx, y - my
        suu += u * u
        suv += u * v
        svv += v * v
        suuu += u * u * u
        svvv += v * v * v
        suvv += u * v * v
        svuu += v * u * u
    det = suu * svv - suv * suv
    if abs(det) < DEGENERATE * max(1.0, suu * svv):
        return None
    b1 = 0.5 * (suuu + suvv)
    b2 = 0.5 * (svvv + svuu)
    uc = (b1 * svv - b2 * suv) / det
    vc = (suu * b2 - suv * b1) / det
    cx, cy = uc + mx, vc + my
    r = math.sqrt(uc * uc + vc * vc + (suu + svv) / n)
    for _ in range(3):  # geometric refinement
        jtj = [[0.0] * 3 for _ in range(3)]
        jtr = [0.0, 0.0, 0.0]
        for x, y in points:
            dx, dy = x - cx, y - cy
            dist = math.hypot(dx, dy)
            if dist < DEGENERATE:
                return None
            res = dist - r
            j = (-dx / dist, -dy / dist, -1.0)
            for a in range(3):
                jtr[a] += j[a] * res
                for b in range(3):
                    jtj[a][b] += j[a] * j[b]
        step = _solve3(jtj, [-v for v in jtr])
        if step is None:
            break
        cx, cy, r = cx + step[0], cy + step[1], r + step[2]
    dev = max(abs(math.hypot(x - cx, y - cy) - r) for x, y in points)
    return (cx, cy), r, dev


def _solve3(a: list[list[float]], b: list[float]) -> list[float] | None:
    m = [[*row[:], b[i]] for i, row in enumerate(a)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < DEGENERATE:
            return None
        m[col], m[piv] = m[piv], m[col]
        for r in range(3):
            if r != col:
                f = m[r][col] / m[col][col]
                for c in range(col, 4):
                    m[r][c] -= f * m[col][c]
    return [m[i][3] / m[i][i] for i in range(3)]


def turning(points: Sequence[Pt]) -> float:
    """Sum of cross products of consecutive steps: > 0 when the polyline turns left (counter-clockwise)."""
    total = 0.0
    for i in range(1, len(points) - 1):
        ax, ay = points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]
        bx, by = points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]
        total += ax * by - ay * bx
    return total
