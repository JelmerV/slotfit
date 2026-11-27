"""Normalising existing corner reliefs before detection (SPEC §4.4).

Every concave line–arc–line pattern whose arc relieves or rounds the corner where the two lines meet (a registered
style's matcher accepts it) is replaced by that sharp corner. The corner remembers what was there, by
(part, contour, vertex): the vertex index is the index of the segment that ends at the corner, which adjustment keeps.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from slotfit.corners.styles import RADIUS_MAX, RADIUS_MIN, Corner, Cut, Match, corner_of
from slotfit.geom import Arc, Contour, Line, Pt, Segment, cross, dot, sub
from slotfit.model import Drawing, Part
from slotfit.settings import fmt_g

CornerId = tuple[str, int, int]  # part label, contour, vertex (index of the segment ending at the corner)


@dataclass(frozen=True)
class Remembered:
    """A relief found in the file: its style and size, and the exact arc to put back when the corner is unchanged."""

    style: str
    radius: float
    allowance: float
    cut: Cut
    arc: Arc
    corner: Corner

    def label(self) -> str:
        return f"{self.style} r={fmt_g(round(self.radius, 3))}"


def _concave(a: Line, b: Line) -> bool:
    return cross(a.direction, b.direction) < -1e-9


def find_match(a: Segment, arc: Segment, b: Segment) -> tuple[Corner, Match] | None:
    from slotfit.corners import CORNER_STYLES, MATCH_TOL

    if not (isinstance(a, Line) and isinstance(arc, Arc) and isinstance(b, Line)):
        return None
    if not RADIUS_MIN - MATCH_TOL <= arc.radius <= RADIUS_MAX + MATCH_TOL or not _concave(a, b):
        return None
    c = corner_of(a, b)
    if c is None:
        return None
    # the lines must end before the vertex: the arc stands in for the corner
    if dot(sub(c.v, a.b), a.direction) < -MATCH_TOL or dot(sub(b.a, c.v), b.direction) < -MATCH_TOL:
        return None
    for key in CORNER_STYLES:
        m = CORNER_STYLES.get(key).match(c, arc, MATCH_TOL)
        if m is not None:
            return c, m
    return None


def normalise_contour(c: Contour) -> tuple[Contour, dict[int, Remembered]]:
    segs = c.segs
    n = len(segs)
    if n < 3:
        return c, {}
    hits: dict[int, tuple[Corner, Match]] = {}  # arc index -> match
    for i in range(n):
        if not isinstance(segs[i], Arc):
            continue
        found = find_match(segs[(i - 1) % n], segs[i], segs[(i + 1) % n])
        if found is not None:
            hits[i] = found
    if not hits:
        return c, {}
    vertex: dict[int, Pt] = {i: hits[i][0].v for i in hits}
    out: list[Segment] = []
    new_index: dict[int, int] = {}
    for k, s in enumerate(segs):
        if k in hits:
            continue
        start = vertex.get((k - 1) % n, s.a)
        end = vertex.get((k + 1) % n, s.b)
        new_index[k] = len(out)
        out.append(Line(start, end) if isinstance(s, Line) else s)
    remembered: dict[int, Remembered] = {}
    for i, (corner, m) in hits.items():
        arc = segs[i]
        assert isinstance(arc, Arc)
        remembered[new_index[(i - 1) % n]] = Remembered(m.style, m.radius, m.allowance, m.cut, arc, corner)
    return Contour(out, kind=c.kind, depth=c.depth, layer=c.layer), remembered


def normalise(drawing: Drawing) -> tuple[Drawing, dict[CornerId, Remembered], list[str]]:
    """The drawing with every matched relief replaced by its sharp corner, what was there, and the summary lines."""
    remembered: dict[CornerId, Remembered] = {}
    parts: list[Part] = []
    for p in drawing.parts:
        contours = []
        for ci, c in enumerate(p.contours):
            nc, rem = normalise_contour(c)
            contours.append(nc)
            for v, r in rem.items():
                remembered[(p.label, ci, v)] = r
        parts.append(Part(p.label, contours, p.valid, p.invalid_reason, p.invalid_at, p.body, p.thickness))
    if not remembered:
        return drawing, {}, []
    out = Drawing(
        parts=parts,
        loose=drawing.loose,
        passthrough=drawing.passthrough,
        units=drawing.units,
        scale=drawing.scale,
        format=drawing.format,
    )
    sizes = Counter(round(2 * r.radius, 2) for r in remembered.values())
    summary = [
        f"found reliefs for a {fmt_g(d)} mm cutter on {n} corner{'s' if n != 1 else ''}" for d, n in sorted(sizes.items())
    ]
    return out, remembered, summary
