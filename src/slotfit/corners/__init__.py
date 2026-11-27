"""Corner reliefs (SPEC §7.3–§7.5): which corners get one, of which style, and the relieved contours.

Runs per part, inside the part's chunk (§12.4): ``plan_part`` decides, ``relieve`` builds the geometry. A concave
corner is a line–line vertex where the boundary turns right (the material is on the left of every contour).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from slotfit.corners.match import CornerId, Remembered, normalise
from slotfit.corners.styles import (
    MATCH_TOL,
    Corner,
    CornerStyle,
    Cut,
    Dogbone,
    Fillet,
    NoRelief,
    Relief,
    Tbone,
    corner_of,
    tbone_depth,
    visible_gap,
)
from slotfit.geom import Arc, Contour, Line, Pt, Segment, cross, dist, dot, rot90, sub
from slotfit.model import Feature, Part, Problem, feature_key
from slotfit.registry import Registry
from slotfit.settings import Machine, fmt_g

CORNER_STYLES: Registry[CornerStyle] = Registry("corner style", "slotfit.corners")
for _s in (Dogbone(), Tbone(), Fillet(), NoRelief()):
    CORNER_STYLES.add(_s.key, _s)

CONCAVE_EPS = 1e-9  # |sin| of the turn below which a vertex is straight
SAME = 1e-9  # [mm] an unchanged corner, a shared circle


@dataclass(frozen=True)
class CornerSettings:
    """What the corner stage reads from the project (part of a chunk's digest)."""

    radius: float  # tool radius + relief_extra [mm]
    allowance: float  # u [mm]
    nut_allowance: float
    style: str  # auto | dogbone | tbone | none
    relief_on: str  # feature_corners | all_inside_corners | none
    router: bool
    keep_existing: bool
    min_segment: float

    @staticmethod
    def of(machine: Machine, keep_existing: bool, min_segment: float) -> CornerSettings:
        return CornerSettings(
            radius=machine.tool_diameter / 2 + machine.relief_extra,
            allowance=machine.allowance(),
            nut_allowance=machine.nut_allowance,
            style=machine.corners_style(),
            relief_on=machine.relief_on,
            router=machine.process == "router",
            keep_existing=keep_existing,
            min_segment=min_segment,
        )


@dataclass(frozen=True)
class Plan:
    contour: int
    vertex: int  # index of the segment that ends at the corner
    style: str  # a registered style, or "keep" (a relief found in the file, put back)
    cut: Cut = ""
    u: float = 0.0
    feature: str = ""
    key: str = ""


@dataclass(frozen=True)
class Applied:
    """A relief in the result (for the viewer, the report and the checks)."""

    key: str
    contour: int
    feature: str
    style: str
    at: Pt
    segs: tuple[Segment, ...]
    cut_wall: int = -1  # a T-bone's cut wall: index in the contour before relief (-1 for other styles)
    u: float = 0.0  # the corner allowance used [mm]


@dataclass
class CornerResult:
    part: Part
    applied: list[Applied] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)


def concave(a: Segment, b: Segment) -> bool:
    return isinstance(a, Line) and isinstance(b, Line) and cross(a.direction, b.direction) < -CONCAVE_EPS


def concave_corners(c: Contour) -> list[int]:
    n = len(c.segs)
    return [k for k in range(n) if concave(c.segs[k], c.segs[(k + 1) % n])]


def corner_segments(f: Feature) -> set[int]:
    """The segments whose shared concave corners are the feature's mating corners (§7.3)."""
    return set(f.roles.nut) if f.kind == "captive_nut" else set(f.roles.own())


def feature_corners(f: Feature, c: Contour) -> list[int]:
    own = corner_segments(f)
    n = len(c.segs)
    return [k for k in sorted(own) if (k + 1) % n in own and concave(c.segs[k], c.segs[(k + 1) % n])]


def choose(f: Feature | None, c: Contour, k: int, style: str) -> tuple[str, Cut]:
    """The style and cut wall of §7.5: `auto` by the table, `tbone` into the wall auto would cut (else the longer wall,
    on equal lengths the one after the corner), `dogbone` and `fillet` as they are."""
    if style not in ("auto", "tbone"):
        return style, ""
    n = len(c.segs)
    a, b = k, (k + 1) % n
    walls: set[int] = set()
    if f is not None and f.kind == "slot":
        walls = set(f.roles.bottom)
    elif f is not None and f.kind in ("mortise", "housing"):
        walls = set(f.roles.connectors)
    if (a in walls) != (b in walls):
        return "tbone", "arrive" if a in walls else "leave"
    if style == "auto":
        return "dogbone", ""
    la, lb = c.segs[a].length, c.segs[b].length
    return "tbone", "arrive" if la > lb + SAME else "leave"


def corner_key(part_box: tuple[float, float, float, float], v: Pt) -> str:
    return feature_key("corner", part_box, [v])


def plan_part(
    part: Part,
    features: list[Feature],
    cs: CornerSettings,
    overrides: dict[str, str],
    remembered: dict[tuple[int, int], Remembered],
    styles: dict[str, str] | None = None,
    designed: Part | None = None,
) -> tuple[list[Plan], list[Problem]]:
    """Which corners of a part get which relief. ``overrides``: corner key → relief | none | fillet; ``styles``:
    feature id → its own `corners` (a feature override); ``designed``: the part before its edge moves, whose
    vertices give the corner keys (§5.6), so an override survives a change of thickness."""
    styles = styles or {}
    keyed = designed if designed is not None else part
    owners: dict[tuple[int, int], Feature] = {}
    for f in features:
        if f.enabled and f.part == part.label and f.contour < len(part.contours):
            for k in feature_corners(f, part.contours[f.contour]):
                owners.setdefault((f.contour, k), f)
    box = keyed.bbox()
    plans: list[Plan] = []
    round_corners: dict[str, int] = {}
    fillets_on_features: list[str] = []
    for ci, c in enumerate(part.contours):
        n = len(c.segs)
        # keys from the designed contour; one that a blind slot changed (or added) keys by what is there now
        same = ci < len(keyed.contours) and len(keyed.contours[ci].segs) == n
        designed_c = keyed.contours[ci] if same else c
        if cs.relief_on == "all_inside_corners" or overrides:
            candidates = concave_corners(c)
        else:
            candidates = sorted({k for (cj, k) in owners if cj == ci} | {k for (cj, k) in remembered if cj == ci})
        for k in candidates:
            if not concave(c.segs[k], c.segs[(k + 1) % n]):
                continue
            owner = owners.get((ci, k))
            rem = remembered.get((ci, k))
            key = corner_key(box, designed_c.segs[k].b)
            mode = overrides.get(key, "")
            fid = owner.id if owner is not None else ""
            if mode == "none":
                continue
            if mode == "fillet":
                plans.append(Plan(ci, k, "fillet", "", 0.0, fid, key))
                if owner is not None:
                    fillets_on_features.append(fid)
                continue
            if rem is not None and cs.keep_existing:
                plans.append(Plan(ci, k, "keep", rem.cut, rem.allowance, fid, key))
                continue
            if mode == "relief":
                style = _feature_style(owner, cs, styles)
                style = "auto" if style == "none" else style
            elif owner is not None and cs.relief_on != "none":
                style = _feature_style(owner, cs, styles)
            elif cs.relief_on == "all_inside_corners":
                style = cs.style
            elif rem is not None:
                plans.append(Plan(ci, k, "keep", rem.cut, rem.allowance, fid, key))
                continue
            else:
                continue
            if style == "none":
                if owner is not None and cs.router:
                    round_corners[fid] = round_corners.get(fid, 0) + 1
                continue
            name, cut = choose(owner, c, k, style)
            u = cs.nut_allowance if owner is not None and owner.kind == "captive_nut" else cs.allowance
            plans.append(Plan(ci, k, name, cut, u, fid, key))
    problems = [
        Problem(
            severity="warning",
            code="corner_unrelieved",
            message=f"{fid}: {n} corner{'s' if n != 1 else ''} without relief will be round (r = "
            f"{fmt_g(round(cs.radius, 3))} mm)",
            part=part.label,
            feature=fid,
        )
        for fid, n in sorted(round_corners.items())
    ]
    problems += [
        Problem(
            severity="warning",
            code="fillet_on_feature",
            message=f"{fid}: a fillet on a mating corner: the mating part's square corner will not seat",
            part=part.label,
            feature=fid,
        )
        for fid in sorted(set(fillets_on_features))
    ]
    return plans, problems


def _feature_style(owner: Feature | None, cs: CornerSettings, styles: dict[str, str]) -> str:
    return cs.style if owner is None else styles.get(owner.id, cs.style)


# --------------------------------------------------------------------------------------------------------------------
# Geometry


def _relief_for(plan: Plan, corner: Corner, cs: CornerSettings, rem: Remembered | None) -> Relief | None:
    if plan.style == "keep":
        assert rem is not None
        old = rem.corner
        if dist(old.v, corner.v) <= SAME and dist(old.da, corner.da) <= SAME and dist(old.db, corner.db) <= SAME:
            return Relief(dist(corner.v, rem.arc.a), dist(corner.v, rem.arc.b), rem.arc, rem.style)
        return CORNER_STYLES.get(rem.style).relief(corner, rem.radius, rem.allowance, rem.cut)
    return CORNER_STYLES.get(plan.style).relief(corner, cs.radius, plan.u, plan.cut)


def _circle_intersections(c1: Pt, r1: float, c2: Pt, r2: float) -> list[Pt]:
    d = dist(c1, c2)
    if d <= SAME or d > r1 + r2 or d < abs(r1 - r2):
        return []
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)
    h = math.sqrt(max(r1 * r1 - a * a, 0.0))
    ex = ((c2[0] - c1[0]) / d, (c2[1] - c1[1]) / d)
    m = (c1[0] + ex[0] * a, c1[1] + ex[1] * a)
    return [(m[0] - ex[1] * h, m[1] + ex[0] * h), (m[0] + ex[1] * h, m[1] - ex[0] * h)]


def _on_arc(arc: Arc, p: Pt) -> bool:
    return arc.contains_angle(math.atan2(p[1] - arc.c[1], p[0] - arc.c[0]))


def _join(first: Arc, second: Arc, wall: Line) -> tuple[Arc, Arc] | Arc | None:
    """Two lobes that overlap on one wall, joined where their circles cross on the material side (one arc when they are
    the same circle), or None when they cannot be."""
    if first.ccw != second.ccw:
        return None
    if dist(first.c, second.c) <= SAME and abs(first.radius - second.radius) <= SAME:
        return Arc(first.a, second.b, first.c, first.ccw)
    pts = [p for p in _circle_intersections(first.c, first.radius, second.c, second.radius) if _on_arc(first, p)]
    pts = [p for p in pts if _on_arc(second, p)]
    if not pts:
        return None
    left = rot90(wall.direction)  # the material side of the wall
    x = max(pts, key=lambda p: dot(sub(p, wall.a), left))
    return Arc(first.a, x, first.c, first.ccw), Arc(x, second.b, second.c, second.ccw)


def relieve_contour(
    c: Contour, plans: list[Plan], cs: CornerSettings, remembered: dict[int, Remembered]
) -> tuple[Contour, dict[int, tuple[Segment, ...]], list[tuple[Plan, str]]]:
    """The contour with its planned reliefs; the relief segments per vertex; the plans that did not fit (with why)."""
    n = len(c.segs)
    segs = c.segs
    rel: dict[int, Relief] = {}
    plan_at: dict[int, Plan] = {}
    failed: list[tuple[Plan, str]] = []
    for p in plans:
        a, b = segs[p.vertex], segs[(p.vertex + 1) % n]
        if not (isinstance(a, Line) and isinstance(b, Line)):
            continue
        corner = corner_of(a, b)
        if corner is None:
            continue
        r = _relief_for(p, corner, cs, remembered.get(p.vertex))
        plan_at[p.vertex] = p
        if r is not None:
            rel[p.vertex] = r
    joined: dict[int, tuple[Arc, Arc] | Arc] = {}  # line index -> the joined arcs replacing it and its two lobes
    changed = True
    while changed:
        changed = False
        joined.clear()
        for j in range(n):
            s = segs[j]
            if not isinstance(s, Line):
                continue
            before, after = rel.get((j - 1) % n), rel.get(j)
            use = (before.d2 if before else 0.0) + (after.d1 if after else 0.0)
            if use <= s.length - cs.min_segment:
                continue
            if before is not None and after is not None and (j - 1) % n != j:
                both = _join(before.arc, after.arc, s)
                if both is not None:
                    joined[j] = both
                    continue
            drop = (j - 1) % n if after is None or (before is not None and before.d2 >= after.d1) else j
            failed.append((plan_at[drop], "no room"))
            del rel[drop]
            changed = True
            break
    # each lobe's start and end after the joins; None where it runs on into the next lobe on the same circle
    starts: dict[int, Pt | None] = {k: r.arc.a for k, r in rel.items()}
    ends: dict[int, Pt | None] = {k: r.arc.b for k, r in rel.items()}
    for j, both in joined.items():
        k1, k2 = (j - 1) % n, j
        if isinstance(both, Arc):
            ends[k1], starts[k2] = None, None
        else:
            ends[k1], starts[k2] = both[0].b, both[1].a
    out: list[Segment] = []
    by_vertex: dict[int, tuple[Segment, ...]] = {}
    for j in range(n):
        s = segs[j]
        if j not in joined:
            if isinstance(s, Line):
                prev = (j - 1) % n
                start = ends[prev] if prev in rel else s.a
                end = starts[j] if j in rel else s.b
                assert start is not None and end is not None
                out.append(Line(start, end))
            else:
                out.append(s)
        if j in rel and starts[j] is not None:
            a = rel[j].arc
            first = starts[j]
            assert first is not None
            k = j
            chain = [j]
            while ends[k] is None:
                k = (k + 1) % n
                chain.append(k)
            last = ends[k]
            assert last is not None
            arc = Arc(first, last, a.c, a.ccw)
            out.append(arc)
            for v in chain:
                by_vertex[v] = (arc,)
    return Contour(out, kind=c.kind, depth=c.depth, layer=c.layer), by_vertex, failed


def relieve(part: Part, plans: list[Plan], cs: CornerSettings, remembered: dict[tuple[int, int], Remembered]) -> CornerResult:
    """The part with its planned reliefs (SPEC §7.4), what was applied and the warnings of §7.8."""
    if not plans:
        return CornerResult(part)
    by_contour: dict[int, list[Plan]] = {}
    for p in plans:
        by_contour.setdefault(p.contour, []).append(p)
    contours: list[Contour] = []
    applied: list[Applied] = []
    problems: list[Problem] = []
    for ci, c in enumerate(part.contours):
        ps = by_contour.get(ci)
        if not ps:
            contours.append(c)
            continue
        ps = _fallbacks(c, ps, cs, problems, part.label)
        rem = {k: r for (cj, k), r in remembered.items() if cj == ci}
        nc, by_vertex, failed = relieve_contour(c, ps, cs, rem)
        contours.append(nc)
        for p in ps:
            segs = by_vertex.get(p.vertex)
            if segs:
                style = rem[p.vertex].style if p.style == "keep" else p.style
                cut = p.cut if style == "tbone" else ""
                wall = -1 if not cut else (p.vertex if cut == "arrive" else (p.vertex + 1) % len(c.segs))
                applied.append(Applied(p.key, ci, p.feature, style, c.segs[p.vertex].b, segs, wall, p.u))
        for p, why in failed:
            where = c.segs[p.vertex].b
            who = f"{p.feature}: " if p.feature else ""
            problems.append(
                Problem(
                    severity="warning",
                    code="relief_no_room",
                    message=f"{who}no room for the relief at ({fmt_g(round(where[0], 2))}, {fmt_g(round(where[1], 2))}) "
                    f"({why}): this corner will be round (r = {fmt_g(round(cs.radius, 3))} mm)",
                    part=part.label,
                    feature=p.feature,
                    location=where,
                )
            )
    new = Part(part.label, contours, part.valid, part.invalid_reason, part.invalid_at, part.body, part.thickness)
    return CornerResult(new, applied, problems)


def _fallbacks(c: Contour, plans: list[Plan], cs: CornerSettings, problems: list[Problem], part: str) -> list[Plan]:
    """A T-bone's lobe spans 2r along the cut wall: on a shorter wall the corner falls back to a dogbone (§7.4)."""
    n = len(c.segs)
    out = []
    for p in plans:
        if p.style == "tbone":
            w = c.segs[p.vertex] if p.cut == "arrive" else c.segs[(p.vertex + 1) % n]
            if 2 * cs.radius > w.length + SAME:
                where = c.segs[p.vertex].b
                who = f"{p.feature}: " if p.feature else ""
                problems.append(
                    Problem(
                        severity="warning",
                        code="relief_fallback",
                        message=f"{who}the T-bone at ({fmt_g(round(where[0], 2))}, {fmt_g(round(where[1], 2))}) needs "
                        f"{fmt_g(round(2 * cs.radius, 3))} mm of wall, which is {fmt_g(round(w.length, 3))} mm: it is a "
                        "dogbone instead",
                        part=part,
                        feature=p.feature,
                        location=where,
                    )
                )
                p = Plan(p.contour, p.vertex, "dogbone", "", p.u, p.feature, p.key)
        out.append(p)
    return out


__all__ = [
    "CORNER_STYLES",
    "MATCH_TOL",
    "Applied",
    "CornerId",
    "CornerResult",
    "CornerSettings",
    "Plan",
    "Remembered",
    "choose",
    "concave_corners",
    "feature_corners",
    "normalise",
    "plan_part",
    "relieve",
    "tbone_depth",
    "visible_gap",
]
