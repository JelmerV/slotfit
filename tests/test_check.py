"""Checks after regeneration (SPEC §7.8): each error and warning has a fixture that raises it. — Checks."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from slotfit.check import contour_checks, count_check
from slotfit.corners import concave_corners, corner_key
from slotfit.exporters import PRESETS, write
from slotfit.geom import Contour, Line, Segment, circle_arcs
from slotfit.model import Drawing, LooseChain
from slotfit.parts import build_parts
from slotfit.pipeline import Analysis, Result, analyse, analyse_template, apply
from slotfit.settings import FeatureOverride, Project

Pts = Sequence[tuple[float, float]]


def poly(pts: Pts, kind: str = "through", depth: float = 0.0) -> Contour:
    segs: list[Segment] = [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    return Contour(segs, kind=kind, depth=depth)  # type: ignore[arg-type]


def rect(x0: float, y0: float, x1: float, y1: float, kind: str = "through", depth: float = 0.0) -> Contour:
    return poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], kind, depth)


def drawing(*contours: Contour) -> Drawing:
    through = [c for c in contours if c.kind == "through"]
    pockets = [c for c in contours if c.kind != "through"]
    parts, problems, _ = build_parts(through, pockets)
    assert not problems
    return Drawing(parts=parts)


def analysed(d: Drawing, design: float) -> Analysis:
    return analyse(write(d, "dxf", PRESETS["simple"]), "fixture.dxf", Project(detect={"design": design}))


def fitted(a: Analysis, target: float | None = None, **project: object) -> Result:
    data: dict[str, object] = dict(project)
    if target is not None:
        data["groups"] = [{"name": a.groups[0].name, "target": target}]
    return apply(a, Project.model_validate(data))


def codes(r: Result) -> dict[str, str]:
    return {p.code: p.severity for p in r.problems}


def test_templates_with_process_none_raise_nothing() -> None:
    for key in ("finger_box", "tray", "egg_crate", "tab_box"):
        data: dict[str, object] = {"source": {"template": key}, "machine": {"process": "none"}}
        if key == "tab_box":
            data["templates"] = {"tab_box": {"fastening": "M3"}}
        p = Project.model_validate(data)
        r = apply(analyse_template(p), p)
        assert r.problems == [], key


# --------------------------------------------------------------------------------------------------------------------
# Errors


def test_an_invalid_contour_after_adjustment_and_overlapping_features_are_errors() -> None:
    # a slot from the top and one from the bottom, side by side with a 0.4 mm web: widened to 4 mm they cross
    pts = [(0, 0), (23.4, 0), (23.4, 40), (26.4, 40), (26.4, 0), (100, 0), (100, 60), (23, 60), (23, 20), (20, 20), (20, 60)]
    a = analysed(drawing(poly([*pts, (0, 60)])), 3.0)
    assert [f.kind for f in a.features] == ["slot", "slot"]
    r = fitted(a, 4.0, machine={"process": "none"})
    found = codes(r)
    assert found["contour_invalid"] == "error" and found["features_overlap"] == "error"
    assert r.errors


def test_an_open_contour_is_an_error() -> None:
    d = drawing(rect(0, 0, 50, 30))
    part = d.parts[0]
    segs = list(part.outer.segs)
    segs[1] = Line((50.0, 0.0), (50.0, 29.0))
    part.contours[0] = Contour(segs)
    assert [p.code for p in contour_checks(part, "P1")] == ["contour_open"]


def test_a_rolled_back_joint_is_an_error() -> None:
    from tests.test_joints import crate_bytes, linked_project

    a = analyse(crate_bytes(), "crate.dxf", Project())
    r = apply(a, linked_project(a))
    assert codes(r)["rolled_back"] == "error"


def test_router_widths_narrower_than_the_tool_are_errors() -> None:
    from tests.test_joints import cross_lap

    a = analysed(cross_lap(), 3.0)
    r = fitted(a, machine={"process": "router", "tool_diameter": 6.0})
    found = codes(r)
    assert found["narrower_than_tool"] == "error"
    assert found["relief_fallback"] == "warning"  # a 3 mm slot bottom cannot hold a 6.1 mm T-bone lobe
    p = Project.model_validate(
        {"source": {"template": "tab_box"}, "templates": {"tab_box": {"fastening": "M3"}}, "machine": {"process": "router"}}
    )
    r = apply(analyse_template(p), p)
    assert codes(r)["nut_narrower_than_tool"] == "error"


def test_a_housing_deeper_than_the_sheet_allows_is_an_error() -> None:
    d = drawing(rect(0, 0, 80, 50), rect(20, 20, 40, 23, "pocket", 2.5))
    a = analysed(d, 3.0)
    assert [f.kind for f in a.features] == ["housing"]
    r = fitted(a, machine={"process": "router", "tool_diameter": 2.0})
    assert codes(r)["housing_too_deep"] == "error"
    ok = analysed(drawing(rect(0, 0, 80, 50), rect(20, 20, 40, 23, "pocket", 1.5)), 3.0)
    assert "housing_too_deep" not in codes(fitted(ok, machine={"process": "router", "tool_diameter": 2.0}))


def test_a_nut_cross_cut_that_leaves_the_part_is_an_error() -> None:
    p = Project.model_validate(
        {"source": {"template": "tab_box"}, "templates": {"tab_box": {"fastening": "M3"}}, "machine": {"process": "none"}}
    )
    a = analyse_template(p)
    nut = next(f for f in a.features if f.kind == "captive_nut")
    q = p.model_copy(deep=True)
    q.features = [FeatureOverride(key=nut.key, screw_length=nut.measured.value + 150.0)]
    r = apply(a, q)
    assert codes(r)["nut_leaves_part"] == "error"


def test_a_result_with_other_counts_than_the_input_is_an_error() -> None:
    before = drawing(rect(0, 0, 50, 30), rect(10, 10, 20, 20))
    after = Drawing(parts=before.parts, loose=[LooseChain([Line((0, 0), (1, 1))])])
    assert [p.code for p in count_check(before, after)] == ["counts_changed"]
    assert count_check(before, before) == []


# --------------------------------------------------------------------------------------------------------------------
# Warnings


def test_thin_webs_and_features_near_the_edge_are_warnings() -> None:
    # mortise A is 0.8 mm from the left edge; mortise B is 1.0 mm from A (min_web at 3 mm is 1.5 mm)
    d = drawing(rect(0, 0, 60, 40), rect(0.8, 10, 3.8, 30), rect(4.8, 10, 7.8, 30))
    a = analysed(d, 3.0)
    assert [f.kind for f in a.features] == ["mortise", "mortise"]
    r = fitted(a, machine={"process": "none"})
    found = codes(r)
    assert found["thin_web"] == "warning" and found["near_edge"] == "warning"
    near = [p for p in r.problems if p.code == "near_edge"]
    assert [p.feature for p in near] == [a.features[0].id]


def test_parts_that_grow_into_each_other_are_a_warning() -> None:
    a = analysed(drawing(rect(0, 0, 50, 30), rect(50.1, 0, 100, 30)), 3.0)
    assert "parts_overlap" not in codes(fitted(a, machine={"process": "laser"}))
    r = fitted(a, machine={"process": "laser", "kerf": 0.15})
    assert codes(r)["parts_overlap"] == "warning"
    assert "--per-part" in next(p.message for p in r.problems if p.code == "parts_overlap")


def test_router_relief_warnings() -> None:
    from tests.test_joints import cross_lap

    a = analysed(cross_lap(), 3.0)
    r = fitted(a, machine={"process": "router", "tool_diameter": 2.0, "corners": "none"})
    unrelieved = [p for p in r.problems if p.code == "corner_unrelieved"]
    assert unrelieved and all(p.severity == "warning" for p in unrelieved)
    assert "will be round (r = 1.05 mm)" in unrelieved[0].message
    p = Project.model_validate({"source": {"template": "finger_box"}, "machine": {"process": "router", "tool_diameter": 6}})
    r = apply(analyse_template(p), p)
    assert codes(r)["relief_no_room"] == "warning"  # dogbones for 6 mm do not fit 3 mm fingers


def _tab_and_mortise(shoulder: float) -> Drawing:
    """An 8 mm panel with one 30 mm tab between shoulders of the given length, and a panel with the mortise."""
    w = 30 + 2 * shoulder
    tab = poly([(0, 8), (shoulder, 8), (shoulder, 0), (shoulder + 30, 0), (shoulder + 30, 8), (w, 8), (w, 58), (0, 58)])
    other = [c.translated((100.0, 0.0)) for c in (rect(0, 0, 80, 60), rect(25, 26, 55, 34))]
    return drawing(tab, *other)


def test_hidden_reliefs_the_mate_does_not_cover_are_a_warning() -> None:
    router = {"process": "router", "tool_diameter": 6.0}
    a = analysed(_tab_and_mortise(1.0), 8.0)
    tab = next(f for f in a.features if f.kind == "tab")
    mortise = next(f for f in a.features if f.kind == "mortise")
    assert tab.mates == [mortise.id]
    r = fitted(a, machine=router)
    hidden = [p for p in r.problems if p.code == "relief_not_hidden"]
    assert hidden and hidden[0].severity == "warning" and "reach 1.93 mm" in hidden[0].message
    assert "relief_not_hidden" not in codes(fitted(analysed(_tab_and_mortise(5.0), 8.0), machine=router))
    alone = analysed(drawing(rect(0, 0, 80, 60), rect(25, 26, 55, 34)), 8.0)
    r = fitted(alone, machine=router)
    assert "relief_not_hidden" not in codes(r)
    assert any("hidden if the entering part's shoulder covers 1.93 mm beyond each end" in n for n in r.notes)


def test_a_fillet_on_a_mating_corner_is_a_warning() -> None:
    from tests.test_joints import cross_lap

    a = analysed(cross_lap(), 3.0)
    slot = a.features[0]
    part = a.drawing.part(slot.part)
    c = part.contours[slot.contour]
    corner = next(k for k in concave_corners(c) if k in slot.roles.own())
    key = corner_key(part.bbox(), c.segs[corner].b)
    r = fitted(a, machine={"process": "router", "tool_diameter": 2.0}, corners=[{"key": key, "mode": "fillet"}])
    assert codes(r)["fillet_on_feature"] == "warning"


def test_skipped_features_missing_mates_and_links_off_are_warnings() -> None:
    from tests.test_joints import cross_lap

    a = analysed(cross_lap(), 3.0)
    s1, s2 = a.features
    r = fitted(a, 4.0, machine={"process": "none"}, features=[{"key": s1.key, "enabled": False}])
    skipped = next(p for p in r.problems if p.code == "skipped")
    assert skipped.severity == "warning" and set(skipped.features) == {s1.id, s2.id}
    r = fitted(a, 4.0, machine={"process": "none"}, features=[{"key": s1.key, "enabled": False, "mate": "none"}])
    assert codes(r)["no_mate"] == "warning"
    p = Project.model_validate({"source": {"template": "tab_box"}, "machine": {"process": "none"}})
    t = analyse_template(p)
    linked = next(f for f in t.features if f.position is not None)
    q = Project.model_validate({**p.model_dump(by_alias=True), "features": [{"key": linked.key, "position": {"mode": "off"}}]})
    r = apply(t, q)
    off = next(x for x in r.problems if x.code == "links_off")
    assert off.severity == "warning" and linked.id in off.features


def test_a_contour_smaller_than_the_kerf_is_left_as_drawn_with_a_warning() -> None:
    d = drawing(rect(0, 0, 50, 30), Contour(circle_arcs((25.0, 15.0), 0.05, ccw=False)))
    a = analysed(d, 3.0)
    r = fitted(a, machine={"process": "laser", "kerf": 0.15})
    assert codes(r)["kerf_too_small"] == "warning"
    assert r.drawing.parts[0].contours[1].segs == a.drawing.parts[0].contours[1].segs


@pytest.mark.parametrize("process", ["laser", "router", "none"])
def test_every_problem_has_a_known_severity(process: str) -> None:
    p = Project.model_validate({"source": {"template": "tray"}, "machine": {"process": process, "tool_diameter": 6}})
    r = apply(analyse_template(p), p)
    assert all(x.severity in ("error", "warning") for x in r.problems)
