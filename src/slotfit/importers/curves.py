"""Flattening of cubic Béziers, shared by the SVG, PDF and LightBurn importers."""

from __future__ import annotations

import math

Pt = tuple[float, float]
MAX_DEPTH = 18  # subdivision depth limit
FLATNESS = 0.75  # a cubic deviates from its chord by at most 3/4 of its control points' distance


def flatten_cubic(p0: Pt, c1: Pt, c2: Pt, p3: Pt, tol: float) -> list[Pt]:
    """Points along the curve (ends exact) with chord deviation ≤ tol, by adaptive subdivision."""
    out: list[Pt] = [p0]
    _subdivide((p0, c1, c2, p3), max(tol, 1e-12), out, 0)
    out[-1] = p3
    return out


def quadratic_to_cubic(p0: Pt, q: Pt, p3: Pt) -> tuple[Pt, Pt, Pt, Pt]:
    return (
        p0,
        (p0[0] + 2 / 3 * (q[0] - p0[0]), p0[1] + 2 / 3 * (q[1] - p0[1])),
        (p3[0] + 2 / 3 * (q[0] - p3[0]), p3[1] + 2 / 3 * (q[1] - p3[1])),
        p3,
    )


def _subdivide(c: tuple[Pt, Pt, Pt, Pt], tol: float, out: list[Pt], depth: int) -> None:
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = c
    dx, dy = x3 - x0, y3 - y0
    n = math.hypot(dx, dy)
    if n > 0:
        d = max(abs((x1 - x0) * dy - (y1 - y0) * dx), abs((x2 - x0) * dy - (y2 - y0) * dx)) / n
    else:
        d = max(math.hypot(x1 - x0, y1 - y0), math.hypot(x2 - x0, y2 - y0))
    if d * FLATNESS <= tol or depth >= MAX_DEPTH:
        out.append((x3, y3))
        return
    m01 = ((x0 + x1) / 2, (y0 + y1) / 2)
    m12 = ((x1 + x2) / 2, (y1 + y2) / 2)
    m23 = ((x2 + x3) / 2, (y2 + y3) / 2)
    m012 = ((m01[0] + m12[0]) / 2, (m01[1] + m12[1]) / 2)
    m123 = ((m12[0] + m23[0]) / 2, (m12[1] + m23[1]) / 2)
    mid = ((m012[0] + m123[0]) / 2, (m012[1] + m123[1]) / 2)
    _subdivide(((x0, y0), m01, m012, mid), tol, out, depth + 1)
    _subdivide((mid, m123, m23, (x3, y3)), tol, out, depth + 1)
