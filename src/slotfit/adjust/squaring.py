"""Wall squaring at the start of the apply stage (SPEC §4.2): the walls of every enabled width feature that are within
parallel_tolerance are made exactly parallel, and the walls of depth features square to their edge within angle_snap."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import replace

from slotfit.detect.shape import angle_between, line_distance
from slotfit.geom import Contour, Line, Pt, Segment, dot, line_intersection, mul, rot90, sub, unit
from slotfit.model import DEPTH_KINDS, WIDTH_KINDS, Drawing, Feature, Part, RepairRecord
from slotfit.settings import ResolvedTolerances

EXACT = 1e-15  # [rad] already parallel / square


def _rotated(s: Line, d: Pt) -> Line:
    m = s.midpoint()
    half = s.length / 2
    return Line((m[0] - d[0] * half, m[1] - d[1] * half), (m[0] + d[0] * half, m[1] + d[1] * half))


def apply_rotations(c: Contour, dirs: dict[int, Pt]) -> Contour:
    """Rotate the given lines about their midpoints and recompute the vertices they share with neighbouring lines."""
    n = len(c.segs)
    segs: list[Segment] = list(c.segs)
    for k, d in dirs.items():
        s = segs[k]
        assert isinstance(s, Line)
        segs[k] = _rotated(s, d)
    verts = [s.b for s in c.segs]
    for k in range(n):
        k1 = (k + 1) % n
        if k not in dirs and k1 not in dirs:
            continue
        a, b = segs[k], segs[k1]
        if isinstance(a, Line) and isinstance(b, Line):
            x = line_intersection(a.a, sub(a.b, a.a), b.a, sub(b.b, b.a))
            verts[k] = x if x is not None else a.b
        else:
            verts[k] = a.b if k in dirs else b.a
    out: list[Segment] = []
    for k, s in enumerate(segs):
        if isinstance(s, Line) and (k in dirs or (k - 1) % n in dirs or (k + 1) % n in dirs):
            out.append(Line(verts[k - 1], verts[k]))
        else:
            out.append(s)
    return replace(c, segs=out)


def square_walls(drawing: Drawing, features: list[Feature], tol: ResolvedTolerances) -> tuple[Drawing, list[RepairRecord]]:
    parts = {p.label: p for p in drawing.parts}
    dirs: dict[tuple[str, int], dict[int, Pt]] = defaultdict(dict)
    squared = 0
    where: list[tuple[float, float]] = []
    ptol = math.radians(tol.parallel_tolerance)
    snap = math.radians(tol.angle_snap)
    for f in features:
        if not f.enabled or f.status != "ok" or f.part not in parts:
            continue
        c = parts[f.part].contours[f.contour]
        if f.kind in WIDTH_KINDS and len(f.roles.walls) >= 2:
            a, b = f.roles.walls[0], f.roles.walls[-1]
            sa, sb = c.segs[a], c.segs[b]
            if not (isinstance(sa, Line) and isinstance(sb, Line)):
                continue
            da, db = unit(sub(sa.b, sa.a)), unit(sub(sb.b, sb.a))
            ang = angle_between(da, mul(db, -1.0))
            if EXACT < ang <= ptol:
                m = unit(sub(da, db))
                dirs[(f.part, f.contour)][a] = m
                dirs[(f.part, f.contour)][b] = mul(m, -1.0)
                squared += 2
                where.append(sa.midpoint())
        elif f.kind in DEPTH_KINDS and f.roles.connectors:
            pieces = [k for k in f.roles.outer + f.roles.inner if isinstance(c.segs[k], Line)]
            if not pieces:
                continue
            longest = max(pieces, key=lambda k: c.segs[k].length)
            e = unit(sub(c.segs[longest].b, c.segs[longest].a))
            for k in f.roles.connectors:
                s = c.segs[k]
                if not isinstance(s, Line):
                    continue
                d = unit(sub(s.b, s.a))
                target = rot90(e) if dot(d, rot90(e)) > 0 else mul(rot90(e), -1.0)
                ang = angle_between(d, target)
                if EXACT < ang <= snap:
                    dirs[(f.part, f.contour)][k] = target
                    squared += 1
                    where.append(s.midpoint())
    if not dirs:
        return drawing, []
    new_parts = []
    for p in drawing.parts:
        contours = [apply_rotations(c, dirs[(p.label, ci)]) if (p.label, ci) in dirs else c for ci, c in enumerate(p.contours)]
        new_parts.append(Part(p.label, contours, p.valid, p.invalid_reason, p.invalid_at, p.body, p.thickness))
    out = Drawing(
        parts=new_parts, loose=drawing.loose, passthrough=drawing.passthrough, units=drawing.units, format=drawing.format
    )
    by_label = {p.label: p for p in new_parts}
    for f in features:  # measure again what was squared
        if (f.part, f.contour) not in dirs:
            continue
        c = by_label[f.part].contours[f.contour]
        if f.kind in WIDTH_KINDS and len(f.roles.walls) >= 2:
            f.measured.value = line_distance(c.segs[f.roles.walls[0]], c.segs[f.roles.walls[-1]])
    record = RepairRecord(kind="square_walls", count=squared, locations=[(round(x, 4), round(y, 4)) for x, y in where[:50]])
    record.message = f"squared {squared} slot walls"
    return out, [record]
