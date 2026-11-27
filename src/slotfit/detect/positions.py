"""Position links (SPEC §5.4): a distance of k × design from a parallel outer edge."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

from slotfit.detect.shape import Ring, antiparallel, parallel, signed_offset
from slotfit.geom import Arc, Line, Pt, dot, sub, unit
from slotfit.model import Drawing, Feature, Part, PositionLink
from slotfit.settings import Group, ResolvedTolerances

K_VALUES = (0.5, 1.0, 1.5, 2.0)
REACH = 3.0  # edges within 3 × design are considered
ALONE = 0.4  # link confidence alone
SHARED = 0.8  # when at least two features or holes of the part have consistent links
LINKED_KINDS = frozenset({"mortise", "housing", "slot", "captive_nut"})
SHEET_EPS = 1e-9


@dataclass
class Candidate:
    edge: int
    reference: str
    k: float
    distance: float
    sheet: float  # where the linked sheet's near face sits, in thicknesses from the edge
    line: tuple[float, float, float]  # the edge's line (unit normal x, y, offset) for consistency checks


def _edge_line(seg: Line) -> tuple[float, float, float]:
    d = unit(sub(seg.b, seg.a))
    n = (-d[1], d[0])
    if n[0] < -1e-12 or (abs(n[0]) <= 1e-12 and n[1] < 0):
        n = (-n[0], -n[1])
    return (round(n[0], 9), round(n[1], 9), round(dot(n, seg.a), 6))


def reference_lines(part: Part, f: Feature) -> list[tuple[str, Pt, Pt]] | None:
    """(name, point, direction) of the near-wall, centre and far-wall lines of a feature, or of a hole's centre."""
    c = part.contours[f.contour]
    if f.kind == "hole":
        arc = c.segs[0]
        assert isinstance(arc, Arc)
        return [("centre", arc.c, (0.0, 0.0))]
    walls = f.roles.walls
    if len(walls) < 2:
        return None
    a, b = c.segs[walls[0]], c.segs[walls[-1]]
    if f.kind == "captive_nut":
        a, b = c.segs[walls[0]], c.segs[walls[-1]]
    if not (isinstance(a, Line) and isinstance(b, Line)):
        return None
    d = unit(sub(a.b, a.a))
    ma, mb = a.midpoint(), b.midpoint()
    centre = ((ma[0] + mb[0]) / 2, (ma[1] + mb[1]) / 2)
    return [("wall_a", ma, d), ("centre", centre, d), ("wall_b", mb, d)]


def candidates(part: Part, f: Feature, g: Group, tol: ResolvedTolerances) -> list[Candidate]:
    refs = reference_lines(part, f)
    if refs is None or g.design <= 0:
        return []
    outer = Ring(part.contours[0])
    mt = tol.match_tolerance(g.design)
    out: list[Candidate] = []
    feat = part.contours[f.contour]
    fx0, fy0, fx1, fy1 = feat.bbox()
    for k_edge in range(outer.n):
        e = outer.seg(k_edge)
        if not isinstance(e, Line) or e.length <= 0:
            continue
        ed = outer.d(k_edge)
        if f.kind != "hole":
            wd = refs[0][2]
            if not (parallel(ed, wd, tol.parallel_tolerance) or antiparallel(ed, wd, tol.parallel_tolerance)):
                continue
            # the edge must face the feature: their spans along the edge overlap
            ts = sorted((dot(sub(p, e.a), ed)) for p in ((fx0, fy0), (fx1, fy0), (fx0, fy1), (fx1, fy1)))
            if ts[-1] < -mt or ts[0] > e.length + mt:
                continue
        else:
            t = dot(sub(refs[0][1], e.a), ed)
            if t < 0 or t > e.length:
                continue
        dists = {name: signed_offset(e, p) for name, p, _ in refs}
        if any(v <= 0 for v in dists.values()) or min(dists.values()) > REACH * g.design + mt:
            continue
        if f.kind == "hole":
            named = [("centre", dists["centre"])]
        else:
            near_name = "wall_a" if dists["wall_a"] <= dists["wall_b"] else "wall_b"
            far_name = "wall_b" if near_name == "wall_a" else "wall_a"
            named = [("near", dists[near_name]), ("centre", dists["centre"]), ("far", dists[far_name])]
        for ref, dist in named:
            for k in K_VALUES:
                if f.kind != "hole" and k == 0.5:
                    continue  # a width feature as wide as the sheet cannot be centred t/2 from an edge
                if abs(dist - k * g.design) <= mt:
                    sheet = k if ref == "near" else (k - 0.5 if ref == "centre" else k - 1.0)
                    out.append(Candidate(k_edge, ref, k, dist, sheet, _edge_line(e)))
    return out


def choose(cands: list[Candidate]) -> Candidate | None:
    """The nearest edge (equal distance: the first in contour order), then the smallest k; on a tie a centre match for
    k = 0.5 and 1.5 and a wall match for k = 1 and 2."""
    if not cands:
        return None

    def pref(c: Candidate) -> int:
        centre_k = c.k in (0.5, 1.5)
        return 0 if (c.reference == "centre") == centre_k else 1

    edge_dist: dict[int, float] = {}
    for c in cands:
        edge_dist[c.edge] = min(edge_dist.get(c.edge, math.inf), c.distance)
    return min(cands, key=lambda c: (round(edge_dist[c.edge], 6), c.edge, c.k, pref(c)))


def link_positions(
    drawing: Drawing, features: list[Feature], holes: list[tuple[str, int]], groups: list[Group], tol: ResolvedTolerances
) -> list[Feature]:
    """Find links for linkable features; round holes with a link become features of the kind ``hole``."""
    by_name = {g.name: g for g in groups}
    parts = {p.label: p for p in drawing.parts}
    found: list[tuple[Feature, Candidate]] = []
    new_holes: list[Feature] = []
    for label, ci in holes:
        part = parts[label]
        arc = part.contours[ci].segs[0]
        assert isinstance(arc, Arc)
        for g in groups:  # a round hole tries each group in order; the first with a link wins
            probe = Feature(kind="hole", source="detected", part=label, contour=ci, group=g.name)
            probe.roles.walls = [0, 1]
            probe.measured.value = 2 * arc.radius
            chosen = choose(candidates(part, probe, g, tol))
            if chosen is not None:
                probe.axis.origin = arc.c
                new_holes.append(probe)
                found.append((probe, chosen))
                break
    for f in features:
        group = by_name.get(f.group)
        if f.kind not in LINKED_KINDS or group is None:
            continue
        chosen = choose(candidates(parts[f.part], f, group, tol))
        if chosen is not None:
            found.append((f, chosen))
    by_part: dict[str, list[Candidate]] = defaultdict(list)
    for f, cand in found:
        by_part[f.part].append(cand)
    for f, cand in found:
        consistent = sum(1 for o in by_part[f.part] if o.line == cand.line and abs(o.sheet - cand.sheet) < SHEET_EPS)
        confidence = SHARED if consistent >= 2 else ALONE
        f.position = PositionLink(
            edge=cand.edge,
            reference=cand.reference,
            k=cand.k,
            distance=cand.distance,
            confidence=confidence,
            on=confidence >= tol.min_confidence,
        )
    return new_holes
