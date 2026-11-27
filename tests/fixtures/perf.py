"""Generated designs for the performance tests (SPEC §12.4): many parts with features, plus one part whose outline alone
has a large share of the segments (20 000 of 50 000)."""

from __future__ import annotations

from slotfit.geom import Contour, Line, Segment
from slotfit.model import Drawing, Part
from slotfit.settings import FingerBoxSettings, Size
from slotfit.templates import TEMPLATES

TOOTH = 0.5  # [mm] width of one sawtooth along the big part's edge (two 45° segments)


def sawtooth_square(segments: int, x0: float = 0.0, y0: float = 0.0) -> Contour:
    """A square whose four edges are 45° sawtooth: every segment turns 90° (no two neighbours are collinear, no wall
    faces another, so it adds no thickness measure and nothing to straighten or refit)."""
    per_side = max(2, segments // 8)  # teeth per side, two segments each
    side = per_side * TOOTH
    pts: list[tuple[float, float]] = []
    corners = [(x0, y0), (x0 + side, y0), (x0 + side, y0 + side), (x0, y0 + side)]
    for k in range(4):
        (ax, ay), (bx, by) = corners[k], corners[(k + 1) % 4]
        dx, dy = (bx - ax) / side, (by - ay) / side
        nx, ny = dy, -dx  # outward (the square is counter-clockwise)
        for i in range(per_side):
            t0 = i * TOOTH
            pts.append((ax + dx * t0, ay + dy * t0))
            pts.append((ax + dx * (t0 + TOOTH / 2) + nx * TOOTH / 2, ay + dy * (t0 + TOOTH / 2) + ny * TOOTH / 2))
    segs: list[Segment] = [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    return Contour(segs)


def design(total: int, big: int) -> Drawing:
    """About ``total`` segments: finger boxes of varied sizes, plus one sawtooth part of ``big`` segments."""
    count = 0
    x = 0.0
    big_contour = sawtooth_square(big)
    count += len(big_contour.segs)
    bx0, _, bx1, by1 = big_contour.bbox()
    i = 0
    row_y = by1 + 20.0
    row_h = 0.0
    width = max(bx1 - bx0, 600.0)
    boxes: list[Part] = []
    while count < total:
        s = FingerBoxSettings(
            size=Size(length=100 + 6 * (i % 7), width=70 + 4 * (i % 5), height=50 + 3 * (i % 3)), thickness=3.0
        )
        d = TEMPLATES.get("finger_box").generate(s).drawing
        x0, y0, x1, y1 = d.bbox()
        if x + (x1 - x0) > width:
            x, row_y, row_h = 0.0, row_y + row_h + 10.0, 0.0
        for p in d.parts:
            moved = [c.translated((x - x0, row_y - y0)) for c in p.contours]
            boxes.append(Part("", moved))
            count += sum(len(c.segs) for c in moved)
        x += (x1 - x0) + 10.0
        row_h = max(row_h, y1 - y0)
        i += 1
    parts = [Part("", [big_contour]), *boxes]
    for n, p in enumerate(parts, 1):
        p.label = f"P{n}"
    return Drawing(parts=parts)
