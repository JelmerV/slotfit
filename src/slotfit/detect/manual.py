"""Manual tags (SPEC §5.5): a feature made from two edges picked by their edge keys (§5.6).

A width between facing walls is a slot (on the outline), a mortise (a hole) or a housing (a pocket); a step between
two parallel lines of the outline is a tab or a notch. The feature has `source: manual`, confidence 1, and the group
nearest to its measure; detected features that used its segments give way to it. Identical parts share keys, so a tag
applies to every copy.
"""

from __future__ import annotations

from collections import defaultdict

from slotfit.detect.shape import line_distance
from slotfit.geom import Arc, Line, Pt, cross, dot, rot_neg90, sub, unit
from slotfit.model import WIDTH_KINDS, Drawing, Feature, Part, Problem, feature_key
from slotfit.settings import Group, ManualFeature, fmt_g

PARALLEL_SIN = 0.02  # |sin| between the two picked edges


def _d(s: Line | Arc) -> Pt:
    return unit(sub(s.b, s.a))


def edge_key(box: tuple[float, float, float, float], seg: Line | Arc) -> str:
    return feature_key("edge", box, [seg.a, seg.b])


def edge_index(drawing: Drawing) -> dict[str, list[tuple[str, int, int]]]:
    """Edge key → every (part, contour, segment) with it."""
    out: dict[str, list[tuple[str, int, int]]] = defaultdict(list)
    for p in drawing.parts:
        box = p.bbox()
        for ci, c in enumerate(p.contours):
            for k, s in enumerate(c.segs):
                out[edge_key(box, s)].append((p.label, ci, k))
    return out


def _nearest_group(groups: list[Group], measure: float, width: bool) -> Group:
    if not groups:
        g = Group(name=f"{fmt_g(round(measure, 4))} mm sheet", design=measure, design_gap=measure)
        groups.append(g)
        return g
    return min(groups, key=lambda g: abs((g.design_gap if width and g.design_gap else g.design) - measure))


def _between(n: int, a: int, b: int) -> list[int]:
    out, k = [], (a + 1) % n
    while k != b:
        out.append(k)
        k = (k + 1) % n
    return out


def _width_feature(kind: str, part: Part, ci: int, a: int, b: int) -> Feature | str:
    c = part.contours[ci]
    sa, sb = c.segs[a], c.segs[b]
    if kind == "slot" and ci != 0:
        return "a slot opens on the outline; these edges are on a hole or pocket"
    if kind == "mortise" and (ci == 0 or c.kind != "through"):
        return "a mortise is a hole; these edges are not on one"
    if kind == "housing" and c.kind == "through":
        return "a housing is a pocket; these edges are not on one"
    if dot(_d(sa), _d(sb)) > 0:
        return "the walls of a width face each other; these two run the same way"
    f = Feature(kind=kind, source="manual", part=part.label, contour=ci, depth=c.depth)
    n = len(c.segs)
    if kind == "slot":
        first, second = (a, b) if len(_between(n, a, b)) <= len(_between(n, b, a)) else (b, a)
        f.roles.walls = [first, second]
        f.roles.bottom = _between(n, first, second)
        f.roles.rigid = [k for k in f.roles.bottom if isinstance(c.segs[k], Arc)]
        f.roles.mouth = sorted({(first - 1) % n, (second + 1) % n})
        f.axis.direction = _d(c.segs[first])
        f.axis.origin = c.segs[first].a
        f.measured.length = max(c.segs[first].length, c.segs[second].length)
    else:
        f.roles.walls = sorted([a, b])
        others = [k for k in range(n) if k not in (a, b)]
        f.roles.connectors = [k for k in others if isinstance(c.segs[k], Line)]
        f.roles.rigid = [k for k in others if isinstance(c.segs[k], Arc)]
        f.axis.direction = _d(sa)
        f.axis.origin = sa.midpoint()
        f.measured.length = max(sa.length, sb.length)
    f.measured.value = line_distance(sa, sb)
    return f


def _depth_feature(kind: str, part: Part, ci: int, a: int, b: int) -> Feature | str:
    if ci != 0:
        return f"a {kind} is a step of the outline; these edges are on a hole or pocket"
    c = part.contours[0]
    sa, sb = c.segs[a], c.segs[b]
    if dot(_d(sa), _d(sb)) < 0:
        return f"the lines of a {kind} run the same way; these two face each other"
    out_dir = rot_neg90(_d(sa))  # the material is on the left: outward is to the right
    outer, inner = (a, b) if dot(sub(sa.midpoint(), sb.midpoint()), out_dir) > 0 else (b, a)
    n = len(c.segs)
    core = outer if kind == "tab" else inner  # the protrusion's tip, or the notch's bottom
    other = inner if kind == "tab" else outer
    connectors = [k for k in ((core - 1) % n, (core + 1) % n) if isinstance(c.segs[k], Line)]
    side = {other}
    for k in ((core - 2) % n, (core + 2) % n):
        s = c.segs[k]
        if isinstance(s, Line) and abs(cross(_d(s), _d(c.segs[other]))) < PARALLEL_SIN:
            side.add(k)
    f = Feature(kind=kind, source="manual", part=part.label, contour=0, depth=c.depth)
    f.roles.outer = [core] if kind == "tab" else sorted(side)
    f.roles.inner = sorted(side) if kind == "tab" else [core]
    f.roles.connectors = sorted(connectors)
    f.measured.value = line_distance(sa, sb)
    f.measured.length = c.segs[core].length
    f.measured.count = 1
    f.axis.direction = out_dir
    f.axis.origin = c.segs[outer].midpoint()
    return f


def apply_manual(
    drawing: Drawing, features: list[Feature], groups: list[Group], manual: list[ManualFeature]
) -> tuple[list[Feature], list[Problem]]:
    """The features with the manual tags added (replacing detected ones on the same segments), and what did not match."""
    if not manual:
        return features, []
    index = edge_index(drawing)
    parts = {p.label: p for p in drawing.parts}
    problems: list[Problem] = []
    made: list[Feature] = []
    for m in manual:
        keys = [k for k in m.edges if k]
        if len(keys) != 2:
            problems.append(
                Problem(severity="warning", code="manual_invalid", message=f"a manual {m.kind} needs two edge keys")
            )
            continue
        hits_a, hits_b = index.get(keys[0], []), index.get(keys[1], [])
        pairs = [(x, y) for x in hits_a for y in hits_b if x[0] == y[0] and x[1] == y[1] and x[2] != y[2]]
        if not pairs:
            problems.append(
                Problem(
                    severity="warning",
                    code="manual_unmatched",
                    message=f"the manual {m.kind} on edges {keys[0]}, {keys[1]} matches no part (the design changed?)",
                )
            )
            continue
        for (label, ci, a), (_, _, b) in pairs:
            part = parts[label]
            sa, sb = part.contours[ci].segs[a], part.contours[ci].segs[b]
            if not (isinstance(sa, Line) and isinstance(sb, Line)) or abs(cross(sa.direction, sb.direction)) > PARALLEL_SIN:
                problems.append(
                    Problem(
                        severity="warning",
                        code="manual_invalid",
                        message=f"{label}: the manual {m.kind} needs two parallel straight edges",
                        part=label,
                    )
                )
                continue
            f = _width_feature(m.kind, part, ci, a, b) if m.kind in WIDTH_KINDS else _depth_feature(m.kind, part, ci, a, b)
            if isinstance(f, str):
                problems.append(Problem(severity="warning", code="manual_invalid", message=f"{label}: {f}", part=label))
                continue
            f.group = _nearest_group(groups, f.measured.value, f.kind in WIDTH_KINDS).name
            f.confidence = 1.0
            made.append(f)
    taken = {(f.part, f.contour, k) for f in made for k in f.roles.own()}
    kept = [f for f in features if not any((f.part, f.contour, k) in taken for k in f.roles.own())]
    return kept + made, problems


def renumber(drawing: Drawing, features: list[Feature]) -> None:
    """Ids and keys again after manual tags, with mates and captive-nut holes following their features."""
    from slotfit.detect.ids import assign_ids

    old = {f.id: f for f in features if f.id}
    mates = {id(f): [old[m] for m in f.mates if m in old] for f in features}
    holes = {id(f): old.get(f.hole) for f in features if f.hole}
    assign_ids(drawing, features)
    present = {id(f) for f in features}
    for f in features:
        f.mates = sorted(m.id for m in mates.get(id(f), []) if id(m) in present)
        h = holes.get(id(f))
        f.hole = h.id if h is not None and id(h) in present else ""
