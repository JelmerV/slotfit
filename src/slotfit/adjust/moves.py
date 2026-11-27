"""Features → edge moves (SPEC §6.2–§6.7): every feature asks its segments to move along their normals."""

from __future__ import annotations

from dataclasses import dataclass, field

from slotfit.adjust.regen import left_normal
from slotfit.detect.shape import Ring, signed_offset
from slotfit.geom import Arc, Contour, Line, Pt, dot, mul, sub, unit
from slotfit.model import DEPTH_KINDS, WIDTH_KINDS, Feature, Part
from slotfit.settings import FeatureOverride, Group, Machine, Screw

MOVE_EPS = 1e-9  # [mm] two requests for one segment agree within this
NUT_SETBACK = 2.0  # [mm]


@dataclass
class Settings:
    """What a feature needs to know about its group and overrides."""

    group: Group
    process: str
    machine: Machine
    override: FeatureOverride | None = None
    tab_depth: float | None = None  # a tab entering blind housings: its depth (§6.6)
    hole_radius: float | None = None  # a clearance hole whose nut changes screw size: its new radius (§6.7)
    screw: Screw | None = None  # a captive nut's new screw size from the hardware table (§6.7)
    old_screw: Screw | None = None  # the size it was drawn for

    @property
    def target(self) -> float:
        return self.group.target_or_design()

    @property
    def delta(self) -> float:
        """Δ = target − design: how much thicker the sheet gets."""
        return self.target - self.group.design

    def clearance(self) -> float:
        o = self.override
        if o is not None and o.own_clearance:
            return o.clearance
        return self.group.clearance_for(self.process)

    def depth_anchor(self) -> str:
        o = self.override
        if o is not None and o.depth_anchor != "group":
            return o.depth_anchor
        return self.group.depth_anchor

    def width_anchor(self) -> str:
        o = self.override
        if o is not None and o.width_anchor != "group":
            return o.width_anchor
        return self.group.width_anchor


@dataclass
class Request:
    part: str
    contour: int
    seg: int
    disp: float = 0.0
    trans: Pt | None = None  # for rigid members
    rebuild: float | None = None  # round ends: extra shift along the walls
    feature: str = ""
    radius: float | None = None  # arcs of a re-cut round hole: the new radius about the (translated) centre


@dataclass
class Table:
    """All requests, keyed by segment; conflicting requests are collected."""

    items: dict[tuple[str, int, int], Request] = field(default_factory=dict)
    conflicts: list[tuple[str, str, tuple[str, int, int]]] = field(default_factory=list)

    def add(self, r: Request) -> None:
        key = (r.part, r.contour, r.seg)
        old = self.items.get(key)
        if old is None:
            self.items[key] = r
            return
        same = (
            abs(old.disp - r.disp) <= MOVE_EPS
            and _same_vec(old.trans, r.trans)
            and ((old.rebuild is None) == (r.rebuild is None))
            and (old.rebuild is None or r.rebuild is None or abs(old.rebuild - r.rebuild) <= MOVE_EPS)
            and ((old.radius is None) == (r.radius is None))
            and (old.radius is None or r.radius is None or abs(old.radius - r.radius) <= MOVE_EPS)
        )
        if not same and old.feature != r.feature:
            self.conflicts.append((old.feature, r.feature, key))

    def disp(self, part: str, contour: int, seg: int) -> float:
        r = self.items.get((part, contour, seg))
        return r.disp if r is not None else 0.0


def _same_vec(a: Pt | None, b: Pt | None) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(a[0] - b[0]) <= MOVE_EPS and abs(a[1] - b[1]) <= MOVE_EPS


def depth_moves(f: Feature, part: Part, s: Settings) -> list[Request]:
    """Finger edges, tabs, notches (§6.3): the inner line moves in (keep_outside) or the outer line out (keep_inside)."""
    d = s.target + s.group.depth_offset
    delta = d - f.measured.value
    out: list[Request] = []
    if s.depth_anchor() == "keep_inside":
        tip = s.tab_depth if s.tab_depth is not None else d
        out.extend(Request(f.part, f.contour, k, -(tip - f.measured.value), feature=f.id) for k in f.roles.outer)
    else:
        out.extend(Request(f.part, f.contour, k, delta, feature=f.id) for k in f.roles.inner)
        if s.tab_depth is not None:  # the shoulders sit where keep_outside puts them; the tips stop short of the floor
            out.extend(Request(f.part, f.contour, k, d - s.tab_depth, feature=f.id) for k in f.roles.outer)
    return out


def link_edge_move(f: Feature, s: Settings) -> Request | None:
    """With keep_inside a linked feature moves its edge outward by m × Δ (§6.4)."""
    p = f.position
    if p is None or not p.on or s.depth_anchor() != "keep_inside":
        return None
    m = p.k + 1 if p.reference == "near" else (p.k + 0.5 if p.reference == "centre" else p.k)
    return Request(f.part, 0, p.edge, -m * s.delta, feature=f.id)


def width_moves(f: Feature, part: Part, s: Settings, table: Table) -> list[Request]:
    """Slots, mortises, housings (§6.2) and round holes; a linked feature follows its link (§6.4)."""
    c = part.contours[f.contour]
    w = s.target + s.clearance()
    p = f.position
    out: list[Request] = []
    if f.kind == "hole":
        vec: Pt = (0.0, 0.0)
        if p is not None and p.on:
            edge = part.contours[0].segs[p.edge]
            arc = c.segs[0]
            assert isinstance(arc, Arc)
            e = table.disp(f.part, 0, p.edge)
            axial = e + p.k * s.target - signed_offset(edge, arc.c)
            vec = mul(left_normal(edge), axial)
        elif s.hole_radius is None:
            return []
        return [Request(f.part, f.contour, k, trans=vec, feature=f.id, radius=s.hole_radius) for k in range(len(c.segs))]
    a, b = f.roles.walls[0], f.roles.walls[-1]
    sa, sb = c.segs[a], c.segs[b]
    if p is not None and p.on:
        edge = part.contours[0].segs[p.edge]
        n_e = left_normal(edge)
        e = table.disp(f.part, 0, p.edge)
        da, db = signed_offset(edge, sa.midpoint()), signed_offset(edge, sb.midpoint())
        ref = e + p.k * s.target
        if p.reference == "near":
            near, far = ref, ref + w
        elif p.reference == "centre":
            near, far = ref - w / 2, ref + w / 2
        else:
            near, far = ref - w, ref
        (na, wa), (nb, wb) = ((near, a), (far, b)) if da <= db else ((far, a), (near, b))
        out.append(Request(f.part, f.contour, wa, (na - da) * dot(n_e, left_normal(sa)), feature=f.id))
        out.append(Request(f.part, f.contour, wb, (nb - db) * dot(n_e, left_normal(sb)), feature=f.id))
    else:
        dw = w - f.measured.value
        anchor = s.width_anchor()
        left, right = _left_right(f, part, a, b)
        if anchor == "centre":
            moves = {a: dw / 2, b: dw / 2}
        elif anchor == "left":
            moves = {left: 0.0, right: dw}
        else:
            moves = {left: dw, right: 0.0}
        out.extend(Request(f.part, f.contour, k, v, feature=f.id) for k, v in moves.items())
    # rigid members: lead-ins translate with their wall, round ends are rebuilt with radius w/2
    wall_vec = {r.seg: mul(left_normal(c.segs[r.seg]), r.disp) for r in out}
    extra = s.machine.slot_extra_depth if f.kind == "slot" else 0.0
    ring = Ring(c)
    for k in f.roles.rigid:
        seg = c.segs[k]
        if isinstance(seg, Arc):
            out.append(Request(f.part, f.contour, k, rebuild=extra, feature=f.id))
        else:
            owner = a if k in (ring.i(a - 1), ring.i(a + 1)) else b
            out.append(Request(f.part, f.contour, k, trans=wall_vec.get(owner, (0.0, 0.0)), feature=f.id))
    if f.kind == "slot" and extra and not any(isinstance(c.segs[k], Arc) for k in f.roles.bottom):
        out.extend(Request(f.part, f.contour, k, extra, feature=f.id) for k in f.roles.bottom)
    return out


def _left_right(f: Feature, part: Part, a: int, b: int) -> tuple[int, int]:
    """The left and right wall looking into a slot from its mouth; for a closed feature looking from its nearest
    outer edge (walls parallel to that edge: the near wall is 'left')."""
    if f.kind == "slot":
        return a, b
    c = part.contours[f.contour]
    outer = part.contours[0]
    centre = c.segs[a].midpoint()
    best = min(
        (k for k, s in enumerate(outer.segs) if isinstance(s, Line)),
        key=lambda k: abs(signed_offset(outer.segs[k], centre)),
        default=None,
    )
    if best is None:
        return a, b
    edge = outer.segs[best]
    view = left_normal(edge)  # from the edge into the part
    wall_dir = unit(sub(c.segs[a].b, c.segs[a].a))
    if abs(dot(view, wall_dir)) < 0.5:  # walls parallel to the edge: near and far
        da, db = signed_offset(edge, c.segs[a].midpoint()), signed_offset(edge, c.segs[b].midpoint())
        return (a, b) if da <= db else (b, a)
    side = view[0] * (c.segs[a].midpoint()[1] - c.segs[b].midpoint()[1]) - view[1] * (
        c.segs[a].midpoint()[0] - c.segs[b].midpoint()[0]
    )
    return (a, b) if side > 0 else (b, a)


def captive_nut_moves(f: Feature, part: Part, s: Settings, table: Table) -> list[Request]:
    """§6.7: with keep screw_length the nut and the slot end come Δ closer to the mouth (wherever the mouth moved); a
    new screw length moves them by the difference; a new screw size re-cuts the slot, the cross-cut and the nut
    pocket from the hardware table, keeping the play of the drawn ones and the slot end's distance from the nut."""
    c = part.contours[f.contour]
    axis = f.axis.direction
    e = table.disp(f.part, f.contour, f.roles.mouth[0]) if f.roles.mouth else 0.0
    keep = s.override.keep if s.override is not None else "screw_length"
    length_change = 0.0
    if s.override is not None and s.override.screw_length > 0:
        length_change = s.override.screw_length - f.measured.value
    axial = (e - s.delta + length_change) if keep == "screw_length" else length_change
    across = [k for k in f.roles.nut if abs(dot(unit(sub(c.segs[k].b, c.segs[k].a)), axis)) < 0.5]
    sides = [k for k in f.roles.nut if k not in across]
    origin = f.axis.origin
    pos = {k: dot(sub(c.segs[k].midpoint(), origin), axis) for k in across}
    centre = sum(pos.values()) / len(pos) if pos else 0.0
    grow_t = grow_l = grow_c = 0.0
    if s.screw is not None and s.old_screw is not None and s.screw.size != s.old_screw.size and len(f.roles.walls) == 4:
        from slotfit.detect.shape import line_distance

        w1, _w2, _w3, w4 = (c.segs[k] for k in f.roles.walls)
        near = [k for k in across if pos[k] < centre]
        far = [k for k in across if pos[k] >= centre]
        width_t = abs(pos[far[0]] - pos[near[0]]) if near and far else 0.0
        length_l = line_distance(c.segs[sides[0]], c.segs[sides[1]]) if len(sides) == 2 else 0.0
        clearance = line_distance(w1, w4)
        grow_t = (s.screw.nut_t + (width_t - s.old_screw.nut_t)) - width_t
        grow_l = (s.screw.nut_af + (length_l - s.old_screw.nut_af)) - length_l
        grow_c = s.screw.clearance - clearance
    out = []
    for k in across:
        x = axial + (grow_t / 2 if pos[k] >= centre else -grow_t / 2)
        out.append(Request(f.part, f.contour, k, x * dot(axis, left_normal(c.segs[k])), feature=f.id))
    for k in f.roles.bottom:
        out.append(Request(f.part, f.contour, k, axial * dot(axis, left_normal(c.segs[k])), feature=f.id))
    if grow_l:
        out.extend(Request(f.part, f.contour, k, grow_l / 2, feature=f.id) for k in sides)
    if grow_c:
        out.extend(Request(f.part, f.contour, k, grow_c / 2, feature=f.id) for k in f.roles.walls)
    return out


def feature_requests(f: Feature, part: Part, s: Settings, table: Table) -> list[Request]:
    if f.kind in DEPTH_KINDS:
        return depth_moves(f, part, s)
    if f.kind in WIDTH_KINDS or f.kind == "hole":
        return width_moves(f, part, s, table)
    if f.kind == "captive_nut":
        return captive_nut_moves(f, part, s, table)
    return []


def stay_requests(f: Feature, part: Part) -> list[Request]:
    """A withdrawn feature asks the segments it would move to stay where they are (§6.8)."""
    c: Contour = part.contours[f.contour]
    roles = f.roles
    if f.kind in DEPTH_KINDS:
        segs = roles.outer + roles.inner
    elif f.kind == "captive_nut":
        segs = roles.nut + roles.bottom
    elif f.kind == "hole":
        segs = list(range(len(c.segs)))
    else:
        segs = roles.walls + [k for k in roles.rigid if isinstance(c.segs[k], Line)]
    return [
        Request(f.part, f.contour, k, 0.0, trans=None if isinstance(c.segs[k], Line) else (0.0, 0.0), feature=f.id)
        for k in segs
    ]
