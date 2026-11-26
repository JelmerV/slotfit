"""Contours → parts with holes and pockets; numbering; validity (SPEC §4.3)."""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any

from slotfit.geom import Contour
from slotfit.model import Part, Problem

NUMBER_ROW_MM = 10.0  # [mm] bounding-box centre Y is rounded down to a multiple of this when numbering
VALIDITY_FLATTEN = 0.01  # [mm] arcs are flattened this closely for validity and containment
INSIDE_NUDGE = 1e-4  # [mm] fallback inside point offset from a contour's first segment


def _order_key(bbox: tuple[float, float, float, float]) -> tuple[float, float]:
    x0, y0, _, y1 = bbox
    cy = (y0 + y1) / 2.0
    row = math.floor(cy / NUMBER_ROW_MM + 1e-9) * NUMBER_ROW_MM
    return (-row, x0)


def number_parts(parts: list[Part]) -> list[str]:
    """Labels P1, P2, … in reading order: centre Y rounded down to 10 mm (highest first), then min X."""
    order = sorted(range(len(parts)), key=lambda i: _order_key(parts[i].bbox()))
    labels = [""] * len(parts)
    for n, i in enumerate(order, start=1):
        labels[i] = f"P{n}"
    return labels


def order_contours(contours: list[Contour]) -> list[int]:
    """Indices of a part's holes and pockets in numbering order (SPEC §5.6)."""
    return sorted(range(len(contours)), key=lambda i: _order_key(contours[i].bbox()))


def _polygon(c: Contour) -> Any:
    from shapely.geometry import Polygon

    pts = c.points(VALIDITY_FLATTEN)
    if len(pts) < 3:
        return None
    return Polygon(pts)


def _inside_point(c: Contour, poly: Any) -> tuple[float, float]:
    try:
        if poly is not None and poly.is_valid and not poly.is_empty:
            p = poly.representative_point()
            return (float(p.x), float(p.y))
    except Exception:
        pass
    s = c.segs[0]
    m = s.midpoint()
    d = s.start_tangent() if hasattr(s, "start_tangent") else (1.0, 0.0)
    nudge = INSIDE_NUDGE if c.signed_area() > 0 else -INSIDE_NUDGE
    return (m[0] - d[1] * nudge, m[1] + d[0] * nudge)


def build_parts(through: list[Contour], pockets: list[Contour]) -> tuple[list[Part], list[Problem], list[Contour]]:
    """Nest closed through contours by containment, attach pockets, validate, orient and number (SPEC §4.3).

    Returns the parts, the problems (invalid contours) and pocket contours that lie in no part.
    """
    import shapely
    from shapely.strtree import STRtree

    polys = [_polygon(c) for c in through]
    areas = [abs(c.signed_area()) for c in through]
    order = sorted(range(len(through)), key=lambda i: -areas[i])
    boxes = [shapely.box(*c.bbox()) for c in through]
    tree = STRtree(boxes) if boxes else None
    parent: dict[int, int] = {}
    depth: dict[int, int] = {}
    for i in order:
        p = _inside_point(through[i], polys[i])
        best = -1
        if tree is not None:
            for j in tree.query(shapely.Point(p)):
                j = int(j)
                if j == i or areas[j] <= areas[i] or polys[j] is None:
                    continue
                if shapely.contains_xy(polys[j], p[0], p[1]) and (best < 0 or areas[j] < areas[best]):
                    best = j
        parent[i] = best
        depth[i] = 0 if best < 0 else depth[best] + 1

    outlines = [i for i in order if depth[i] % 2 == 0]
    holes: dict[int, list[Contour]] = defaultdict(list)
    for i in order:
        if depth[i] % 2 == 1:
            holes[parent[i]].append(through[i])
    out_polys = {i: polys[i] for i in outlines}
    out_tree = STRtree([boxes[i] for i in outlines]) if outlines else None
    stray: list[Contour] = []
    for pk in pockets:
        p = _inside_point(pk, _polygon(pk))
        best = -1
        if out_tree is not None:
            for k in out_tree.query(shapely.Point(p)):
                j = outlines[int(k)]
                if (
                    out_polys[j] is not None
                    and shapely.contains_xy(out_polys[j], p[0], p[1])
                    and (best < 0 or areas[j] < areas[best])
                ):
                    best = j
        if best < 0:
            stray.append(pk)
        else:
            holes[best].append(pk)

    parts: list[Part] = []
    problems: list[Problem] = []
    for i in outlines:
        outer = through[i].canonical(ccw=True)
        inner = [h.canonical(ccw=False) for h in holes[i]]
        inner = [inner[k] for k in order_contours(inner)]
        part = Part(label="", contours=[outer, *inner])
        parts.append(part)
    labels = number_parts(parts)
    for part, label in zip(parts, labels, strict=True):
        part.label = label
    parts.sort(key=lambda p: int(p.label[1:]))
    for part in parts:
        for k, c in enumerate(part.contours):
            reason = validity(c)
            if reason is not None:
                text, where = reason
                part.valid = False
                part.invalid_reason = text
                part.invalid_at = where
                what = "outline" if k == 0 else f"contour {k}"
                problems.append(
                    Problem(
                        severity="error",
                        code="invalid_contour",
                        message=f"{part.label}: {what} is invalid ({text}); shown and exported but not adjusted",
                        part=part.label,
                        location=where,
                    )
                )
                break
    return parts, problems, stray


def validity(c: Contour) -> tuple[str, tuple[float, float] | None] | None:
    """None for a valid contour, else (reason, location)."""
    import re

    import shapely

    poly = _polygon(c)
    if poly is None:
        return ("fewer than three points", c.segs[0].a if c.segs else None)
    reason = shapely.is_valid_reason(poly)
    if reason == "Valid Geometry":
        return None
    m = re.search(r"\[([-0-9.e+]+) ([-0-9.e+]+)\]", reason)
    where = (float(m.group(1)), float(m.group(2))) if m else None
    text = reason.split("[")[0].strip().lower()
    return (text, where)
