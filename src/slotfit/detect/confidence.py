"""Confidence of detected features (SPEC §5.7)."""

from __future__ import annotations

import math
import statistics

from slotfit.detect.shape import Ring, angle_between
from slotfit.model import DEPTH_KINDS, WIDTH_KINDS, Drawing, Feature
from slotfit.settings import Group, ResolvedTolerances

BASE = 0.5
MEASURE_WEIGHT = 0.3
SQUARE_BONUS = 0.15
SQUARE_DEG = 0.1
OPEN_OR_REGULAR_BONUS = 0.10
REGULAR_PITCH = 0.05  # [mm]
RELIEF_BONUS = 0.05
LINK_BONUS = 0.10
MATE_BONUS = 0.20
PENALTY = 0.4
SMALL_PART = 3.0  # × design


def _square(ring: Ring, f: Feature) -> bool:
    tol = math.radians(SQUARE_DEG)
    if f.kind in WIDTH_KINDS and len(f.roles.walls) >= 2:
        a, b = f.roles.walls[0], f.roles.walls[-1]
        if not (ring.is_line(a) and ring.is_line(b)):
            return False
        if angle_between(ring.d(a), (-ring.d(b)[0], -ring.d(b)[1])) > tol:
            return False
        for m in f.roles.mouth:
            if ring.is_line(m) and abs(angle_between(ring.d(m), ring.d(a)) - math.pi / 2) > tol:
                return False
        return True
    if f.kind in DEPTH_KINDS:
        pieces = f.roles.outer + f.roles.inner
        for s in f.roles.connectors:
            for p in pieces[:1]:
                if abs(angle_between(ring.d(s), ring.d(p)) - math.pi / 2) > tol:
                    return False
        return all(angle_between(ring.d(p), ring.d(pieces[0])) <= tol for p in pieces)
    return False


def score(
    drawing: Drawing,
    features: list[Feature],
    groups: list[Group],
    tol: ResolvedTolerances,
    relieved: set[tuple[str, int, int]] | None = None,
) -> None:
    """Confidence and the enabled flag of every feature; ``relieved``: corners (part, contour, vertex) that had a relief
    in the file (§4.4)."""
    from slotfit.corners import feature_corners

    by_name = {g.name: g for g in groups}
    parts = {p.label: p for p in drawing.parts}
    for f in features:
        if f.source != "detected":
            f.confidence = 1.0
            continue
        g = by_name.get(f.group)
        if g is None:
            f.confidence = 0.0
            continue
        part = parts[f.part]
        ring = Ring(part.contours[f.contour])
        ref = g.design_gap if f.kind in WIDTH_KINDS else g.design
        mt = tol.match_tolerance(g.design)
        c = BASE
        if f.kind in WIDTH_KINDS or f.kind in DEPTH_KINDS:
            c += MEASURE_WEIGHT * (1 - abs(f.measured.value - ref) / mt)
        else:
            c += MEASURE_WEIGHT
        if _square(ring, f):
            c += SQUARE_BONUS
        if f.kind == "slot" and f.contour == 0:
            c += OPEN_OR_REGULAR_BONUS
        if f.kind == "finger_edge":
            inner = sorted(f.roles.outer + f.roles.inner)
            lengths = [ring.seg(k).length for k in inner[1:-1]] if len(inner) > 2 else []
            if lengths and max(lengths) - min(lengths) <= 2 * REGULAR_PITCH:
                c += OPEN_OR_REGULAR_BONUS
        if f.position is not None and f.position.confidence >= 0.8:
            c += LINK_BONUS
        if f.mates:
            c += MATE_BONUS
        if relieved and any((f.part, f.contour, k) in relieved for k in feature_corners(f, part.contours[f.contour])):
            c += RELIEF_BONUS
        walls = [ring.seg(k).length for k in (f.roles.walls or f.roles.connectors)]
        x0, y0, x1, y1 = part.bbox()
        small = min(x1 - x0, y1 - y0) < SMALL_PART * g.design
        short_wall = f.kind != "captive_nut" and walls and min(walls) < g.design / 2
        if short_wall or (f.kind in ("slot", "mortise") and small):
            c *= PENALTY
        f.confidence = max(0.0, min(1.0, c))
        f.enabled = f.confidence >= tol.min_confidence
    _ = statistics
