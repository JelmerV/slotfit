"""Corner styles, matchers, `corners: auto` and kerf (SPEC §4.4, §7.3–§7.6). — Reliefs and kerf."""

from __future__ import annotations

import math
from collections import Counter

import pytest

from slotfit.corners import CornerSettings, Plan, concave_corners, normalise, relieve
from slotfit.corners.styles import Corner, dogbone, fillet, tbone, tbone_depth, visible_gap
from slotfit.exporters import PRESETS, write
from slotfit.geom import Arc, Contour, Line, Pt, Segment, cross, dist, dot, sub
from slotfit.kerf import compensate, offset_contour
from slotfit.model import Drawing, Part
from slotfit.parts import build_parts, validity
from slotfit.pipeline import Result, analyse, analyse_template, apply
from slotfit.settings import Project
from tests.helpers import assert_same_segments

CHOICES_TABLE = {  # cutter: [(gap, tbone depth) for u = 0, 0.1, 0.2, 0.3] (CHOICES.md §8, relief_extra 0)
    3.0: [(0.44, 1.50), (0.37, 0.94), (0.30, 0.70), (0.23, 0.51)],
    6.0: [(0.88, 3.00), (0.81, 2.22), (0.74, 1.89), (0.67, 1.63)],
    6.35: [(0.93, 3.17), (0.86, 2.37), (0.79, 2.03), (0.72, 1.76)],
}
SQUARE = Corner((0.0, 0.0), (0.0, -1.0), (1.0, 0.0))  # arriving down x = 0, leaving along y = 0: opening x, y > 0


def test_relief_formulas_give_the_numbers_of_the_spec_and_the_choices_table() -> None:
    for cutter, row in CHOICES_TABLE.items():
        for u, (gap, depth) in zip((0.0, 0.1, 0.2, 0.3), row, strict=True):
            assert visible_gap(cutter / 2, u) == pytest.approx(gap, abs=0.005), (cutter, u)
            assert tbone_depth(cutter / 2, u) == pytest.approx(depth, abs=0.005), (cutter, u)
    assert visible_gap(1.5, 0.0) == pytest.approx(0.44, abs=0.005)  # §7.4 examples
    assert visible_gap(1.5, 0.3) == pytest.approx(0.23, abs=0.005)
    assert tbone_depth(3.0, 0.3) == pytest.approx(1.63, abs=0.005)
    assert visible_gap(3.0, 0.2) == pytest.approx(0.293 * 3 - 0.707 * 0.2, abs=0.005)


def _samples(a: Arc, n: int = 400) -> list[Pt]:
    return [a.point_at(i / n) for i in range(n + 1)]


def _nearest(a: Arc, p: Pt) -> float:
    """Exact distance from p to the arc when the arc passes p's direction from its centre."""
    assert a.contains_angle(math.atan2(p[1] - a.c[1], p[0] - a.c[0]))
    return dist(a.c, p) - a.radius


def test_relief_geometry_is_the_cutter_boundary_of_the_formulas() -> None:
    for r in (1.5, 3.0, 3.175):
        for u in (0.0, 0.1, 0.2, 0.3):
            d = dogbone(SQUARE, r, u)
            assert d is not None
            pts = _samples(d.arc)
            assert d.arc.radius == pytest.approx(r)
            assert _nearest(d.arc, SQUARE.v) == pytest.approx(u, abs=1e-12)  # stops u short of the corner
            assert max(-p[0] for p in pts) == pytest.approx(visible_gap(r, u), abs=1e-4)  # bite behind x = 0
            assert max(-p[1] for p in pts) == pytest.approx(visible_gap(r, u), abs=1e-4)  # and behind y = 0
            for cut in ("arrive", "leave"):
                t = tbone(SQUARE, r, u, cut)
                assert t is not None
                pts = _samples(t.arc)
                kept = [p[1] for p in pts] if cut == "arrive" else [p[0] for p in pts]
                bite = [p[0] for p in pts] if cut == "arrive" else [p[1] for p in pts]
                assert min(kept) >= -1e-9  # the kept wall stays a straight bearing face
                assert -min(bite) == pytest.approx(tbone_depth(r, u), abs=1e-4)  # reaches r − e into the cut wall
                assert _nearest(t.arc, SQUARE.v) == pytest.approx(u, abs=1e-12)
    assert dogbone(SQUARE, 1.5, 0.7) is None  # g ≤ 0: the cutter's own round corner is within the allowance
    assert tbone(SQUARE, 1.0, 0.5, "leave") is None  # e ≥ r
    f = fillet(SQUARE, 2.0)
    assert f is not None and f.d1 == pytest.approx(2.0) and f.arc.c == pytest.approx((2.0, 2.0))


def _arcs(drawing: Drawing) -> list[Arc]:
    return [s for p in drawing.parts for c in p.contours for s in c.segs if isinstance(s, Arc)]


def test_dogbones_for_a_quarter_inch_cutter_are_retargeted_for_6_mm() -> None:
    p = Project.model_validate(
        {
            "source": {"template": "finger_box"},
            "templates": {"finger_box": {"size": "216x180x144", "thickness": 6, "finger_width": 18}},
            "machine": {"process": "router", "tool_diameter": 6.35, "relief_extra": 0, "corners": "dogbone"},
        }
    )
    made = apply(analyse_template(p), p)
    assert not made.problems and made.reliefs
    assert {round(a.radius, 6) for a in _arcs(made.drawing)} == {3.175}
    data = write(made.drawing, "dxf", PRESETS["simple"])
    a = analyse(data, "box.dxf", Project())
    assert f"found reliefs for a 6.35 mm cutter on {len(made.reliefs)} corners" in a.summary
    assert not _arcs(a.drawing)  # every relief replaced by its sharp corner
    assert Counter(f.kind for f in a.features) == Counter(f.kind for f in made.features) and all(f.enabled for f in a.features)
    q = Project.model_validate(
        {"machine": {"process": "router", "tool_diameter": 6.0, "corners": "dogbone", "corner_allowance": 0.2}}
    )
    r = apply(a, q)
    radii = [arc.radius for arc in _arcs(r.drawing)]
    assert len(radii) == len(made.reliefs)
    assert all(x == pytest.approx(3.05, abs=1e-9) for x in radii)


def _router(template: str, **settings: object) -> tuple[Project, Result]:
    """A template routed with a 2.34 mm cutter: every relief has room (M4 nut cross-cuts have 1.35 mm ears; a
    dogbone with the 0.5 mm nut allowance reaches 1.31 mm along them)."""
    data: dict[str, object] = {
        "source": {"template": template},
        "machine": {"process": "router", "tool_diameter": 2.34, "corner_allowance": 0.2, **settings},
    }
    if template == "tab_box":
        data["templates"] = {"tab_box": {"fastening": "M4"}}
    p = Project.model_validate(data)
    return p, apply(analyse_template(p), p)


def _u_of(applied_segs: tuple[Segment, ...], at: Pt) -> float:
    arc = applied_segs[0]
    assert isinstance(arc, Arc)
    return _nearest(arc, at)


TABLE = {"slot": "tbone", "mortise": "tbone", "housing": "tbone", "finger_edge": "dogbone", "tab": "dogbone"}


def test_auto_puts_every_relief_where_the_table_says() -> None:
    seen: Counter[str] = Counter()
    for key in ("finger_box", "tray", "egg_crate", "tab_box"):
        _, r = _router(key)
        assert r.reliefs and not r.problems, key
        assert r.adjusted is not None
        feats = {f.id: f for f in r.features}
        parts = {p.label: p for p in r.adjusted.parts}
        for label, ap in r.reliefs:
            f = feats[ap.feature]
            seen[f.kind] += 1
            if f.kind == "captive_nut":
                assert ap.style == "dogbone" and ap.u == pytest.approx(0.5)  # nut_allowance
                assert _u_of(ap.segs, ap.at) == pytest.approx(0.5, abs=1e-9)
                continue
            assert ap.style == TABLE[f.kind], (key, f.id)
            assert ap.u == pytest.approx(0.2)
            if f.kind == "slot":
                assert ap.cut_wall in f.roles.bottom  # into the slot bottom
            elif f.kind in ("mortise", "housing"):
                assert ap.cut_wall in f.roles.connectors  # into the short end walls
                c = parts[label].contours[f.contour]
                walls = [c.segs[k].length for k in f.roles.walls]
                assert c.segs[ap.cut_wall].length < min(walls)
    assert {"slot", "mortise", "finger_edge", "tab", "captive_nut"} <= set(seen)


def test_corners_dogbone_or_tbone_use_one_style_everywhere() -> None:
    _, r = _router("tray", corners="dogbone")
    assert r.reliefs and {ap.style for _, ap in r.reliefs} == {"dogbone"}
    _, r = _router("tray", corners="tbone")
    assert r.adjusted is not None
    feats = {f.id: f for f in r.features}
    parts = {p.label: p for p in r.adjusted.parts}
    assert {ap.style for _, ap in r.reliefs} == {"tbone"}
    for label, ap in r.reliefs:
        f = feats[ap.feature]
        c = parts[label].contours[ap.contour]
        n = len(c.segs)
        vertex = next(k for k in range(n) if c.segs[k].b == ap.at)
        a, b = c.segs[vertex], c.segs[(vertex + 1) % n]
        if f.kind == "slot":
            assert ap.cut_wall in f.roles.bottom
        elif f.kind == "mortise":
            assert ap.cut_wall in f.roles.connectors
        else:  # where auto would choose a dogbone: the longer wall, on equal lengths the one after the corner
            longer = vertex if a.length > b.length + 1e-9 else (vertex + 1) % n
            assert ap.cut_wall == longer


def test_the_relief_on_setting_picks_the_corners() -> None:
    _, none = _router("tab_box", relief_on="none")
    assert not none.reliefs
    file = write(Drawing(parts=[_plate()]), "dxf", PRESETS["simple"])
    a = analyse(file, "plate.dxf", Project(detect={"design": 12.0}))
    router = {"process": "router", "tool_diameter": 6.0}
    feature = apply(a, Project(machine=router))
    assert sorted(ap.feature for _, ap in feature.reliefs) == ["P1.slot.1", "P1.slot.1"]
    every = apply(a, Project(machine={**router, "relief_on": "all_inside_corners"}))
    assert sorted(ap.feature for _, ap in every.reliefs) == ["", "", "P1.slot.1", "P1.slot.1"]
    assert {ap.style for _, ap in every.reliefs if not ap.feature} == {"dogbone"}  # auto off a feature: dogbone


# --------------------------------------------------------------------------------------------------------------------
# Matchers (§4.4)


def _plate() -> Part:
    """A plate with a 12 mm slot from the top (a feature for a 12 mm design) and a 20 × 8 mm notch in the bottom edge
    (not a feature: its depth is not the design)."""
    pts = [(0, 0), (40, 0), (40, 8), (60, 8), (60, 0), (100, 0), (100, 60), (56, 60), (56, 30), (44, 30), (44, 60), (0, 60)]
    c = Contour([Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]).canonical(ccw=True)
    parts, _, _ = build_parts([c], [])
    return parts[0]


CS = CornerSettings(3.05, 0.2, 0.5, "auto", "feature_corners", True, False, 0.001)


def _relieved(part: Part, style: str, u: float, cut: str = "leave") -> Part:
    plans = [Plan(0, k, style, cut if style == "tbone" else "", u) for k in concave_corners(part.outer)]  # type: ignore[arg-type]
    out = relieve(part, plans, CS, {})
    assert not out.problems and len(out.applied) == len(plans)
    assert validity(out.part.outer) is None
    return out.part


@pytest.mark.parametrize(
    ("style", "u", "cut"),
    [("dogbone", 0.0, ""), ("dogbone", 0.3, ""), ("tbone", 0.0, "leave"), ("tbone", 0.2, "arrive"), ("fillet", 0.0, "")],
)
def test_existing_reliefs_are_replaced_by_their_sharp_corners(style: str, u: float, cut: str) -> None:
    sharp = _plate()
    relieved = _relieved(sharp, style, u, cut)
    drawing, remembered, summary = normalise(Drawing(parts=[relieved]))
    assert len(remembered) == 4 and {r.style for r in remembered.values()} == {style}
    assert all(r.radius == pytest.approx(3.05) for r in remembered.values())
    if style != "fillet":
        assert all(r.allowance == pytest.approx(u, abs=1e-9) for r in remembered.values())
    assert summary == ["found reliefs for a 6.1 mm cutter on 4 corners"]
    assert_same_segments(drawing.parts[0].outer.segs, sharp.outer.segs, 1e-9)


def test_found_reliefs_come_back_where_no_new_relief_replaces_them() -> None:
    sharp = _plate()
    file = write(Drawing(parts=[_relieved(sharp, "fillet", 0.0)]), "dxf", PRESETS["simple"])
    a = analyse(file, "plate.dxf", Project(detect={"design": 12.0}))
    assert [f.kind for f in a.features] == ["slot"]
    laser = apply(a, Project(machine={"process": "laser"}))
    arcs = _arcs(laser.drawing)
    # the slot's corners are feature corners (sharp for a laser); the notch's fillets are put back exactly
    assert len(arcs) == 2 and all(arc.radius == pytest.approx(3.05) for arc in arcs)
    assert all(arc.c[1] < 10 for arc in arcs)
    kept = apply(a, Project(machine={"process": "laser"}, repair={"keep_existing_reliefs": True}))
    assert len(_arcs(kept.drawing)) == 4  # with keep_existing_reliefs every found relief stays


def test_keep_existing_reliefs_leaves_them_and_their_features() -> None:
    sharp = _plate()
    relieved = _relieved(sharp, "tbone", 0.2)
    file = write(Drawing(parts=[relieved]), "dxf", PRESETS["simple"])
    project = Project(detect={"design": 12.0}, repair={"keep_existing_reliefs": True})
    a = analyse(file, "plate.dxf", project)
    assert [f.status for f in a.features] == ["not_adjustable"]
    p = project.model_copy(deep=True)
    p.groups = [g.model_copy(update={"target": 15.0}) for g in a.groups]
    p.machine.process = "router"
    r = apply(a, p)
    assert_same_segments(r.drawing.parts[0].outer.segs, relieved.outer.segs, 1e-9)


# --------------------------------------------------------------------------------------------------------------------
# Kerf (§7.6)


def _side(s: Line, p: Pt) -> float:
    return cross(s.direction, sub(p, s.a))


def assert_offset(before: Contour, after: Contour, d: float) -> None:
    """Every segment of ``after`` is its counterpart moved d to the right (away from the material), arcs still arcs."""
    assert len(before.segs) == len(after.segs)
    for s, t in zip(before.segs, after.segs, strict=True):
        assert type(s) is type(t)
        if isinstance(s, Line):
            assert isinstance(t, Line)
            assert dot(s.direction, t.direction) == pytest.approx(1.0, abs=1e-12)
            for p in (t.a, t.b):
                assert _side(s, p) == pytest.approx(-d, abs=1e-6)
        else:
            assert isinstance(s, Arc) and isinstance(t, Arc)
            assert dist(s.c, t.c) <= 1e-6 and s.ccw == t.ccw
            assert t.radius - s.radius == pytest.approx(d if s.ccw else -d, abs=1e-6)


def test_kerf_offsets_outlines_out_and_holes_in_by_half_the_kerf() -> None:
    checked = Counter[str]()
    for key in ("finger_box", "tray", "egg_crate", "tab_box"):
        data: dict[str, object] = {"source": {"template": key}, "machine": {"process": "laser"}}
        if key == "tab_box":
            data["templates"] = {"tab_box": {"fastening": "M3"}}
        plain = Project.model_validate(data)
        a = analyse_template(plain)
        r0 = apply(a, plain)
        kerfed = plain.model_copy(deep=True)
        kerfed.machine.kerf = 0.15
        r1 = apply(a, kerfed)
        assert not r1.problems and not r1.notes
        for p0, p1 in zip(r0.drawing.parts, r1.drawing.parts, strict=True):
            for ci, (c0, c1) in enumerate(zip(p0.contours, p1.contours, strict=True)):
                assert_offset(c0, c1, 0.075)
                area0, area1 = abs(c0.signed_area()), abs(c1.signed_area())
                assert (area1 > area0) == (ci == 0)  # outlines grow, holes shrink
                checked["arc" if any(isinstance(s, Arc) for s in c0.segs) else "line"] += 1
    assert checked["arc"] > 0 and checked["line"] > 0


def test_kerf_falls_back_to_a_buffer_when_an_offset_crosses_itself() -> None:
    # a 0.1 mm notch: offset outward by 0.075 its walls cross
    pts = [(0, 0), (20, 0), (20, 10), (10.05, 10), (10.05, 5), (9.95, 5), (9.95, 10), (0, 10)]
    c = Contour([Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))])
    out, how = compensate(c, 0.15)
    assert how == "buffered"
    assert validity(out) is None and out.is_ccw()
    x0, y0, x1, y1 = out.bbox()
    assert (x0, y0, x1, y1) == pytest.approx((-0.075, -0.075, 20.075, 10.075), abs=1e-6)
    # arcs are fitted back after the buffer: a contour with a round end keeps its arc
    from slotfit.geom import circle_arcs

    hole = Contour(circle_arcs((5.0, 5.0), 0.05, ccw=False))  # smaller than the kerf: left as drawn
    kept, how = compensate(hole, 0.15)
    assert how == "kept" and kept is hole
    ring = Contour(circle_arcs((5.0, 5.0), 3.0, ccw=False))
    assert_offset(ring, offset_contour(ring, 0.075), 0.075)


def test_kerf_buffer_fits_arcs_again() -> None:
    from slotfit.kerf import buffered

    pts: list[Segment] = [Line((0, 0), (20, 0)), Line((20, 0), (20, 10))]
    pts.append(Arc((20, 10), (0, 10), (10, 10), True))
    pts.append(Line((0, 10), (0, 0)))
    c = Contour(pts)
    out = buffered(c, 0.075)
    arcs = [s for s in out.segs if isinstance(s, Arc)]
    assert len(arcs) == 1 and arcs[0].radius == pytest.approx(10.075, abs=0.003)
    assert math.isclose(abs(out.signed_area()), abs(offset_contour(c, 0.075).signed_area()), rel_tol=1e-4)
