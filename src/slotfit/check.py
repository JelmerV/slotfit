"""Checks after regeneration (SPEC §7.8).

A part's own checks run in its chunk (§12.4) and read nothing outside the part; the checks across parts run after all
chunks. Comparisons between features or parts query a grid index of bounding boxes grown by ``min_web``, never all
pairs. The rolled-back joints, skipped features, missing mates and links that are off are reported by adjustment.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from slotfit.detect.shape import line_distance
from slotfit.geom import Arc, Contour, Line, Pt, Segment, cross, dot, sub
from slotfit.model import WIDTH_KINDS, Drawing, Feature, Part, Problem
from slotfit.parts import validity
from slotfit.repair.graph import BoxGrid
from slotfit.settings import fmt_g

ROUTER_SLOT_EXTRA = 0.1  # [mm] a router slot, mortise or housing must be at least tool + 0.1 wide
BLIND_FLOOR = 1.5  # [mm] a housing leaves at least this much of its own sheet
OVERLAP_AREA = 1e-6  # [mm²] parts overlap when their outlines share more than this
CLOSED_TOL = 1e-6  # [mm]
FLAT = 0.01  # [mm] arcs are flattened this closely for distances


@dataclass(frozen=True)
class CheckSettings:
    min_web: float  # [mm] already resolved for the part's own sheet
    router: bool
    tool_diameter: float
    own_target: float  # [mm] the target of the part's own sheet (blind depth limit)


def _n(v: float) -> str:
    return fmt_g(round(v, 2))


def _at(p: Pt) -> str:
    return f"({_n(p[0])}, {_n(p[1])})"


# --------------------------------------------------------------------------------------------------------------------
# Distances


def _poly(s: Segment) -> list[Pt]:
    return [s.a, s.b] if isinstance(s, Line) else s.points(FLAT)


def _pt_seg(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    dd = dx * dx + dy * dy
    if dd <= 0.0:
        return math.hypot(px - ax, py - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / dd
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def _pp_dist(a: Pt, b: Pt, c: Pt, d: Pt) -> float:
    """Distance between segments ab and cd (0 when they cross)."""
    d1 = cross(sub(b, a), sub(c, a))
    d2 = cross(sub(b, a), sub(d, a))
    d3 = cross(sub(d, c), sub(a, c))
    d4 = cross(sub(d, c), sub(b, c))
    if d1 * d2 < 0 and d3 * d4 < 0:
        return 0.0
    return min(
        _pt_seg(a[0], a[1], c[0], c[1], d[0], d[1]),
        _pt_seg(b[0], b[1], c[0], c[1], d[0], d[1]),
        _pt_seg(c[0], c[1], a[0], a[1], b[0], b[1]),
        _pt_seg(d[0], d[1], a[0], a[1], b[0], b[1]),
    )


def segment_distance(s: Segment, t: Segment) -> float:
    ps, pt = _poly(s), _poly(t)
    best = math.inf
    for i in range(len(ps) - 1):
        for j in range(len(pt) - 1):
            best = min(best, _pp_dist(ps[i], ps[i + 1], pt[j], pt[j + 1]))
            if best == 0.0:
                return 0.0
    return best


def _grown(box: tuple[float, float, float, float], g: float) -> tuple[float, float, float, float]:
    return (box[0] - g, box[1] - g, box[2] + g, box[3] + g)


def _boxes_meet(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def _segs_box(segs: list[Segment]) -> tuple[float, float, float, float]:
    boxes = [s.bbox() for s in segs]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _cell(boxes: list[tuple[float, float, float, float]], grow: float) -> float:
    if not boxes:
        return 1.0
    sizes = sorted(max(b[2] - b[0], b[3] - b[1]) for b in boxes)
    return max(sizes[len(sizes) // 2] + 2 * grow, 1e-3)


def _min_distance(
    a: list[tuple[int, Segment]], b: list[tuple[int, Segment]], n: int, same_contour: bool, limit: float = math.inf
) -> tuple[float, Pt]:
    """Smallest distance between two sets of (index, segment), or inf when none is closer than ``limit``; on one
    contour, segments sharing a vertex are skipped. Pairs whose boxes are farther apart than the limit are not
    measured."""
    best, where = math.inf, (0.0, 0.0)
    b_boxes = [(j, t, t.bbox()) for j, t in b]
    for i, s in a:
        x0, y0, x1, y1 = s.bbox()
        for j, t, (u0, v0, u1, v1) in b_boxes:
            g = min(best, limit)
            if u0 > x1 + g or x0 > u1 + g or v0 > y1 + g or y0 > v1 + g:
                continue
            if i == j or (same_contour and ((i + 1) % n == j or (j + 1) % n == i)):
                continue
            d = segment_distance(s, t)
            if d < best:
                best, where = d, s.midpoint()
                if d == 0.0:
                    return best, where
    return best, where


# --------------------------------------------------------------------------------------------------------------------
# A part's own checks (in its chunk)


def contour_checks(part: Part, label: str) -> list[Problem]:
    """E: a contour that is open or invalid after adjustment (corners and kerf included)."""
    out: list[Problem] = []
    for ci, c in enumerate(part.contours):
        what = "the outline" if ci == 0 else f"contour {ci}"
        if not c.is_closed(CLOSED_TOL):
            out.append(
                Problem(severity="error", code="contour_open", message=f"{label}: {what} is open after adjustment", part=label)
            )
            continue
        bad = validity(c)
        if bad is not None:
            reason, where = bad
            at = f" at {_at(where)}" if where else ""
            out.append(
                Problem(
                    severity="error",
                    code="contour_invalid",
                    message=f"{label}: {what} is invalid after adjustment ({reason}{at})",
                    part=label,
                    location=where,
                )
            )
    return out


def _feature_segments(part: Part, f: Feature) -> list[tuple[int, Segment]]:
    c = part.contours[f.contour]
    return [(k, c.segs[k]) for k in f.roles.own() if k < len(c.segs)]


def feature_checks(part: Part, features: list[Feature], cs: CheckSettings) -> list[Problem]:
    """Overlaps and webs between features, edge distances, router widths, nut cross-cuts and housing depths."""
    feats = [f for f in features if f.enabled and f.part == part.label and f.contour < len(part.contours)]
    out: list[Problem] = []
    out += _feature_pairs(part, feats, cs)
    out += _edge_distances(part, feats, cs)
    if cs.router:
        out += _router_widths(part, feats, cs)
    out += _nut_checks(part, feats)
    out += _housing_depths(part, feats, cs)
    return out


def _feature_pairs(part: Part, feats: list[Feature], cs: CheckSettings) -> list[Problem]:
    segs = {f.id: _feature_segments(part, f) for f in feats if f.kind != "hole"}
    segs.update({f.id: [(k, s) for k, s in enumerate(part.contours[f.contour].segs)] for f in feats if f.kind == "hole"})
    items = [f for f in feats if segs.get(f.id)]
    boxes = [_grown(_segs_box([s for _, s in segs[f.id]]), cs.min_web) for f in items]
    grid = BoxGrid(_cell(boxes, cs.min_web))
    for i, b in enumerate(boxes):
        grid.add(i, b)
    out: list[Problem] = []
    for i, f in enumerate(items):
        for j in sorted(grid.query(boxes[i])):
            if j <= i or not _boxes_meet(boxes[i], boxes[j]):
                continue
            g = items[j]
            same = f.contour == g.contour
            fa = [(k, s) for k, s in segs[f.id] if k not in {x for x, _ in segs[g.id]}] if same else segs[f.id]
            fb = [(k, s) for k, s in segs[g.id] if k not in {x for x, _ in segs[f.id]}] if same else segs[g.id]
            if not fa or not fb:
                continue
            d, where = _min_distance(fa, fb, len(part.contours[f.contour].segs), same, cs.min_web)
            if d <= 1e-9:
                out.append(
                    Problem(
                        severity="error",
                        code="features_overlap",
                        message=f"{f.id} and {g.id} overlap",
                        part=part.label,
                        feature=f.id,
                        features=[f.id, g.id],
                        location=where,
                    )
                )
            elif d < cs.min_web - 1e-9:
                out.append(
                    Problem(
                        severity="warning",
                        code="thin_web",
                        message=f"{f.id} and {g.id} are {_n(d)} mm apart, less than the {_n(cs.min_web)} mm min_web",
                        part=part.label,
                        feature=f.id,
                        features=[f.id, g.id],
                        location=where,
                    )
                )
    return out


def _edge_distances(part: Part, feats: list[Feature], cs: CheckSettings) -> list[Problem]:
    """W: a mortise, housing or hole, or a nut cross-cut, closer to the outer edge than min_web (k = ½ links exempt)."""
    outer = part.contours[0]
    n = len(outer.segs)
    boxes = [_grown(s.bbox(), cs.min_web) for s in outer.segs]
    grid = BoxGrid(_cell(boxes, cs.min_web))
    for i, b in enumerate(boxes):
        grid.add(i, b)
    out: list[Problem] = []
    for f in feats:
        if f.position is not None and f.position.on and abs(f.position.k - 0.5) <= 1e-9:
            continue
        if f.kind == "captive_nut":
            mine = [(k, outer.segs[k]) for k in f.roles.nut]
            skip = set(f.roles.all())
        elif f.contour != 0:
            mine = list(enumerate(part.contours[f.contour].segs))
            skip = set()
        else:
            continue
        if not mine:
            continue
        box = _grown(_segs_box([s for _, s in mine]), cs.min_web)
        near = [k for k in sorted(grid.query(box)) if k not in skip]
        if f.kind == "captive_nut":
            near = [k for k in near if all(k != (m + 1) % n and m != (k + 1) % n for m, _ in mine)]
        if not near:
            continue
        d, where = _min_distance(mine, [(k, outer.segs[k]) for k in near], n, False, cs.min_web)
        if d < cs.min_web - 1e-9:
            what = "its nut cross-cut is" if f.kind == "captive_nut" else "it is"
            out.append(
                Problem(
                    severity="warning",
                    code="near_edge",
                    message=f"{f.id}: {what} {_n(d)} mm from the outer edge, less than the {_n(cs.min_web)} mm min_web",
                    part=part.label,
                    feature=f.id,
                    location=where,
                )
            )
    return out


def _width(c: Contour, f: Feature) -> float | None:
    if len(f.roles.walls) < 2:
        return None
    a, b = c.segs[f.roles.walls[0]], c.segs[f.roles.walls[-1]]
    if not (isinstance(a, Line) and isinstance(b, Line)):
        return None
    return line_distance(a, b)


def _router_widths(part: Part, feats: list[Feature], cs: CheckSettings) -> list[Problem]:
    out: list[Problem] = []
    need = cs.tool_diameter + ROUTER_SLOT_EXTRA
    for f in feats:
        c = part.contours[f.contour]
        if f.kind in WIDTH_KINDS:
            w = _width(c, f)
            if w is not None and w < need - 1e-9:
                out.append(
                    Problem(
                        severity="error",
                        code="narrower_than_tool",
                        message=f"{f.id} is {_n(w)} mm wide: a {_n(cs.tool_diameter)} mm cutter needs at least {_n(need)} mm",
                        part=part.label,
                        feature=f.id,
                    )
                )
        elif f.kind == "captive_nut" and len(f.roles.nut) == 6:
            n1, s1, f1, _f2, s2, _n2 = (c.segs[k] for k in f.roles.nut)
            if not all(isinstance(s, Line) for s in (n1, s1, f1, s2)):
                continue
            narrow = min(line_distance(n1, f1), line_distance(s1, s2))
            if narrow < cs.tool_diameter - 1e-9:
                out.append(
                    Problem(
                        severity="error",
                        code="nut_narrower_than_tool",
                        message=f"{f.id}: the nut cross-cut is {_n(narrow)} mm wide, narrower than the "
                        f"{_n(cs.tool_diameter)} mm cutter",
                        part=part.label,
                        feature=f.id,
                    )
                )
    return out


def _nut_checks(part: Part, feats: list[Feature]) -> list[Problem]:
    """E: a captive nut's cross-cut that leaves the part (crosses another segment of the outline)."""
    out: list[Problem] = []
    outer = part.contours[0]
    n = len(outer.segs)
    for f in feats:
        if f.kind != "captive_nut" or f.contour != 0:
            continue
        own = set(f.roles.all())
        mine = [(k, outer.segs[k]) for k in f.roles.nut + f.roles.walls + f.roles.bottom]
        box = _segs_box([s for _, s in mine])
        others = [(k, s) for k, s in enumerate(outer.segs) if k not in own and _boxes_meet(box, s.bbox())]
        d, where = _min_distance(mine, others, n, True, 1e-6)
        if d <= 1e-9:
            out.append(
                Problem(
                    severity="error",
                    code="nut_leaves_part",
                    message=f"{f.id}: the nut cross-cut leaves the part",
                    part=part.label,
                    feature=f.id,
                    location=where,
                )
            )
    return out


def _housing_depths(part: Part, feats: list[Feature], cs: CheckSettings) -> list[Problem]:
    out: list[Problem] = []
    limit = cs.own_target - BLIND_FLOOR
    for f in feats:
        if f.kind != "housing" or cs.own_target <= 0:
            continue
        depth = part.contours[f.contour].depth
        if depth > limit + 1e-9:
            out.append(
                Problem(
                    severity="error",
                    code="housing_too_deep",
                    message=f"{f.id} is {_n(depth)} mm deep: at most {_n(limit)} mm in {_n(cs.own_target)} mm sheet "
                    f"({_n(BLIND_FLOOR)} mm must stay)",
                    part=part.label,
                    feature=f.id,
                )
            )
    return out


# --------------------------------------------------------------------------------------------------------------------
# Checks across parts (after all chunks)


def counts(drawing: Drawing) -> tuple[int, int, int, int]:
    holes = sum(len(p.holes()) for p in drawing.parts)
    pockets = sum(len(p.pockets()) for p in drawing.parts)
    return len(drawing.parts), holes, pockets, len(drawing.loose)


def count_check(before: Drawing, after: Drawing, change: tuple[int, int, int, int] = (0, 0, 0, 0)) -> list[Problem]:
    """E: other numbers of parts, holes, pockets and loose chains than the input's (plus the intended ``change``: blind
    housings turn holes into pockets)."""
    a = tuple(x + d for x, d in zip(counts(before), change, strict=True))
    b = counts(after)
    if a == b:
        return []
    names = ("parts", "holes", "pockets", "loose chains")
    diff = ", ".join(f"{name} {x} → {y}" for name, x, y in zip(names, a, b, strict=True) if x != y)
    return [Problem(severity="error", code="counts_changed", message=f"the result does not match the input: {diff}")]


def _outline_polygon(p: Part) -> object:
    return p.outer.polygon(0.05)


def overlap_check(before: Drawing, after: Drawing) -> list[Problem]:
    """W: parts that did not overlap on input and now do (they grew)."""
    parts = [p for p in after.parts if p.valid]
    if len(parts) < 2:
        return []
    old = {p.label: p for p in before.parts}
    boxes = [p.bbox() for p in parts]
    grid = BoxGrid(_cell(boxes, 0.0))
    for i, b in enumerate(boxes):
        grid.add(i, b)
    polys: dict[str, object] = {}

    def poly(p: Part, key: str) -> object:
        if key not in polys:
            polys[key] = _outline_polygon(p)
        return polys[key]

    out: list[Problem] = []
    for i, p in enumerate(parts):
        for j in sorted(grid.query(boxes[i])):
            if j <= i or not _boxes_meet(boxes[i], boxes[j]):
                continue
            q = parts[j]
            now = poly(p, "a" + p.label).intersection(poly(q, "a" + q.label)).area  # type: ignore[attr-defined]
            if now <= OVERLAP_AREA:
                continue
            if p.label in old and q.label in old:
                was = poly(old[p.label], "b" + p.label).intersection(poly(old[q.label], "b" + q.label)).area  # type: ignore[attr-defined]
                if was > OVERLAP_AREA:
                    continue
            out.append(
                Problem(
                    severity="warning",
                    code="parts_overlap",
                    message=f"{p.label} and {q.label} overlap now (they grew): export one file per part (--per-part) "
                    "or move them apart",
                    part=p.label,
                )
            )
    return out


def shoulder_check(drawing: Drawing, features: list[Feature], lobes: dict[str, float]) -> tuple[list[Problem], list[str]]:
    """W: hidden reliefs (T-bones into a mortise's or housing's ends) not covered by the mate's shoulders; without a
    mate, a note. ``lobes``: feature id → how far its T-bones reach beyond its ends [mm]."""
    by_id = {f.id: f for f in features}
    parts = {p.label: p for p in drawing.parts}
    problems: list[Problem] = []
    notes: list[str] = []
    for fid, lobe in sorted(lobes.items()):
        f = by_id.get(fid)
        if f is None or lobe <= 0:
            continue
        tabs = [by_id[m] for m in f.mates if m in by_id and by_id[m].kind in ("tab", "finger_edge")]
        if not tabs:
            notes.append(f"{fid}: hidden if the entering part's shoulder covers {_n(lobe)} mm beyond each end")
            continue
        for t in tabs:
            part = parts.get(t.part)
            if part is None:
                continue
            c = part.contours[t.contour]
            shoulders = [c.segs[k].length for k in t.roles.inner if k < len(c.segs)]
            if shoulders and min(shoulders) < lobe - 1e-9:
                problems.append(
                    Problem(
                        severity="warning",
                        code="relief_not_hidden",
                        message=f"{fid}: its hidden reliefs reach {_n(lobe)} mm beyond each end, but {t.id} has a "
                        f"{_n(min(shoulders))} mm shoulder: they will show",
                        part=f.part,
                        feature=fid,
                        features=[fid, t.id],
                    )
                )
    return problems, notes


_ = (Arc, dot)
