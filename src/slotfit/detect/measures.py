"""Candidate measures (SPEC §5.2 step 1): gap and step measures on every contour."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from slotfit.detect.shape import Ring, antiparallel, line_distance
from slotfit.geom import Arc, Contour, Line, dot, sub, unit
from slotfit.model import Drawing
from slotfit.settings import ResolvedTolerances


@dataclass(frozen=True)
class Measure:
    value: float
    kind: Literal["gap", "step"]
    part: str
    contour: int
    index: int  # the middle segment of a U, or 0 for a closed shape


@dataclass(frozen=True)
class U:
    """Three (or five, with chamfers) consecutive segments: two antiparallel walls joined by a middle."""

    first: int  # index of the first wall
    last: int  # index of the second wall
    width: float
    depth: float  # the shorter wall
    concave: bool


def u_patterns(ring: Ring, tol: ResolvedTolerances) -> list[U]:
    """Concave U (a notch into the material) and convex U (a protrusion) patterns of a contour."""
    out: list[U] = []
    n = ring.n
    if n < 3:
        return out
    for mid in range(n):
        for span in (1, 3):  # a single middle segment, or a middle with a short chamfer at each end
            a, b = mid - 1, mid + span
            if span == 3 and (n < 5 or any(ring.seg(mid + k).length > tol.lead_in_max for k in (0, 2))):
                continue
            if b - a >= n:
                continue
            if not (ring.is_line(a) and ring.is_line(b)) or not antiparallel(ring.d(a), ring.d(b), tol.parallel_tolerance):
                continue
            turns = [ring.turn(k) for k in range(a, b)]
            sweeps = [s.sweep for s in (ring.seg(k) for k in range(a + 1, b)) if isinstance(s, Arc)]
            if all(t <= 0 for t in turns) and all(sw < 0 for sw in sweeps) and (any(t < 0 for t in turns) or sweeps):
                concave = True
            elif all(t >= 0 for t in turns) and all(sw > 0 for sw in sweeps) and (any(t > 0 for t in turns) or sweeps):
                concave = False
            else:
                continue
            sa, sb = ring.seg(a), ring.seg(b)
            out.append(U(ring.i(a), ring.i(b), line_distance(sa, sb), min(sa.length, sb.length), concave))
    return out


def on_base_line(ring: Ring, u: U) -> bool:
    """A protrusion stands on an edge line: the segments beyond both walls run the same way as its middle."""
    a, b = u.first, u.last
    if not (ring.is_line(a - 1) and ring.is_line(b + 1)):
        return False
    mid_a, mid_b = ring.seg(a + 1).a, ring.seg(b - 1).b
    chord = unit(sub(mid_b, mid_a))
    return dot(ring.d(a - 1), chord) > 0.5 and dot(ring.d(b + 1), chord) > 0.5


def closed_shape_width(c: Contour, tol: ResolvedTolerances) -> tuple[float, float, list[int], list[int]] | None:
    """(short side, long side, wall indices, end indices) of a rectangle or stadium contour, else None."""
    segs = c.segs
    if len(segs) == 4 and all(isinstance(s, Line) for s in segs):
        ring = Ring(c)
        if antiparallel(ring.d(0), ring.d(2), tol.parallel_tolerance) and antiparallel(
            ring.d(1), ring.d(3), tol.parallel_tolerance
        ):
            w02 = line_distance(segs[0], segs[2])
            w13 = line_distance(segs[1], segs[3])
            if w02 <= w13:  # sides 0 and 2 are w02 apart: they are the long walls
                return w02, w13, [0, 2], [1, 3]
            return w13, w02, [1, 3], [0, 2]
    if len(segs) == 4:
        lines = [k for k, s in enumerate(segs) if isinstance(s, Line)]
        arcs = [k for k, s in enumerate(segs) if isinstance(s, Arc)]
        if len(lines) == 2 and len(arcs) == 2 and abs(lines[0] - lines[1]) == 2:
            ring = Ring(c)
            if antiparallel(ring.d(lines[0]), ring.d(lines[1]), tol.parallel_tolerance):
                width = line_distance(segs[lines[0]], segs[lines[1]])
                long = max(segs[lines[0]].length, segs[lines[1]].length) + width
                return width, long, lines, arcs
    return None


def collect(drawing: Drawing, tol: ResolvedTolerances) -> list[Measure]:
    """Every gap and step measure of every part.

    A U's width is a gap measure when the U is at least as deep as it is wide (a slot), and its depth a step measure
    when it is no deeper than wide (an edge step); a convex U's width is never a measure, and its depth is none when a
    wall is shared with a slot (DECISIONS.md).
    """
    out: list[Measure] = []
    for part in drawing.parts:
        for ci, c in enumerate(part.contours):
            ring = Ring(c)
            if ci > 0:
                shape = closed_shape_width(c, tol)
                if shape is not None:
                    out.append(Measure(shape[0], "gap", part.label, ci, 0))
                    continue
            us = u_patterns(ring, tol)
            slot_walls = {w for u in us if u.concave and u.depth > u.width for w in (u.first, u.last)}
            for u in us:
                if u.concave:
                    if u.depth >= u.width:
                        out.append(Measure(u.width, "gap", part.label, ci, u.first))
                    if u.depth <= u.width:
                        out.append(Measure(u.depth, "step", part.label, ci, u.first))
                elif u.depth <= u.width and u.first not in slot_walls and u.last not in slot_walls and on_base_line(ring, u):
                    # material standing between two slots, or a whole part end, is not an edge step
                    out.append(Measure(u.depth, "step", part.label, ci, u.first))
    return out
