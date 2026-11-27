"""Blind housings (SPEC §6.6) and captive nuts (§6.7). — Blind and nuts."""

from __future__ import annotations

from collections import Counter

import pytest

from slotfit.detect.shape import line_distance
from slotfit.geom import Arc, Segment, dot, sub, unit
from slotfit.pipeline import Result, analyse_template, apply
from slotfit.settings import FeatureOverride, Project
from tests.helpers import drawing_segments, unmatched


def _dir(s: Segment) -> tuple[float, float]:
    return unit(sub(s.b, s.a))


def tab_box(fastening: str = "none", **machine: object) -> Project:
    return Project.model_validate(
        {
            "source": {"template": "tab_box"},
            "templates": {"tab_box": {"fastening": fastening}},
            "machine": {"process": "router", "tool_diameter": 2.0, **machine},
        }
    )


def blind_all(p: Project, depth: float = 0.0) -> tuple[Project, Result]:
    a = analyse_template(p)
    q = p.model_copy(deep=True)
    q.features = [
        FeatureOverride(key=k, blind=True, depth=depth) for k in sorted({f.key for f in a.features if f.kind == "mortise"})
    ]
    return q, apply(a, q)


def tab_depths(r: Result) -> dict[str, set[float]]:
    assert r.adjusted is not None
    out = {}
    for f in r.features:
        if f.kind == "tab":
            c = r.adjusted.part(f.part).contours[f.contour]
            out[f.id] = {round(line_distance(c.segs[o], c.segs[i]), 9) for o in f.roles.outer for i in f.roles.inner}
    return out


@pytest.mark.parametrize("anchor", ["keep_outside", "keep_inside"])
def test_blind_wall_mortises_give_every_mated_tab_depth_minus_the_bottom_clearance(anchor: str) -> None:
    p = tab_box()
    p.groups = [g.model_copy(update={"depth_anchor": anchor}) for g in analyse_template(p).groups]
    _, r = blind_all(p)
    assert not r.errors
    assert len(r.blind) == 20 and set(r.blind.values()) == {1.5}  # half of the 3 mm own sheet
    assert Counter(f.kind for f in r.features)["housing"] == 20
    depths = tab_depths(r)
    assert len(depths) == 4 and all(d == {1.3} for d in depths.values())
    pockets = [c for part in r.drawing.parts for c in part.contours if c.kind == "pocket"]
    assert len(pockets) == 20 and all(c.depth == 1.5 for c in pockets)
    assert any("is shortened to 1.3 mm" in n for n in r.notes)
    # hidden reliefs: T-bones into the housings' short end walls
    feats = {f.id: f for f in r.features}
    styles = {ap.style for _, ap in r.reliefs if feats[ap.feature].kind == "housing"}
    assert styles == {"tbone"}


def test_a_blind_depth_can_be_set_and_is_limited_by_the_sheet() -> None:
    _, r = blind_all(tab_box(), depth=1.2)
    assert all(d == {1.0} for d in tab_depths(r).values())
    _, r = blind_all(tab_box(), depth=2.0)  # more than 3 − 1.5 mm
    assert {p.code for p in r.problems if p.severity == "error"} == {"housing_too_deep"}


def test_blind_is_for_routers_only() -> None:
    _, r = blind_all(tab_box(process="laser"))
    assert not r.blind and Counter(f.kind for f in r.features)["mortise"] == 20
    assert all(c.kind == "through" for part in r.drawing.parts for c in part.contours)


def test_a_blind_housing_without_a_mate_names_the_tab_to_shorten() -> None:
    from tests.test_check import analysed, drawing, rect

    a = analysed(drawing(rect(0, 0, 80, 60), rect(25, 26, 55, 29)), 3.0)
    mortise = a.features[0]
    p = Project.model_validate(
        {"machine": {"process": "router", "tool_diameter": 2.0}, "features": [{"key": mortise.key, "blind": True}]}
    )
    r = apply(a, p)
    warn = next(x for x in r.problems if x.code == "tab_not_shortened")
    assert warn.severity == "warning" and f"shorten the tab that enters {mortise.id} to 1.3 mm" in warn.message
    assert any(f"shorten the tab that enters {mortise.id} to 1.3 mm" in n for n in r.notes)
    assert r.drawing.parts[0].contours[1].kind == "pocket" and not r.errors


def test_a_blind_slot_becomes_a_stopped_housing_open_at_the_edge() -> None:
    from tests.test_check import analysed
    from tests.test_joints import cross_lap

    a = analysed(cross_lap(), 3.0)
    slot = a.features[0]
    p = Project.model_validate(
        {"machine": {"process": "router", "tool_diameter": 2.0}, "features": [{"key": slot.key, "blind": True}]}
    )
    r = apply(a, p)
    assert not r.errors
    part = r.drawing.part(slot.part)
    before = a.drawing.part(slot.part)
    assert [c.kind for c in part.contours] == ["through", "pocket"]
    assert len(part.outer.segs) < len(before.outer.segs)  # the outline runs straight across the old mouth
    housing = next(f for f in r.features if f.id == slot.id)
    assert housing.kind == "housing" and housing.contour == 1 and housing.depth == 1.5


@pytest.mark.parametrize("anchor", ["keep_outside", "keep_inside"])
def test_an_m3_nut_stays_screw_length_minus_2_from_its_walls_outer_face(anchor: str) -> None:
    p = tab_box("M3", process="none")
    a = analyse_template(p)
    q = p.model_copy(deep=True)
    q.groups = [g.model_copy(update={"target": 4.0, "depth_anchor": anchor}) for g in a.groups]
    r = apply(a, q)
    assert not r.problems and r.adjusted is not None
    nuts = [f for f in r.features if f.kind == "captive_nut"]
    assert len(nuts) == 4
    for f in nuts:
        c = r.adjusted.part(f.part).contours[f.contour]
        axis = f.axis.direction
        across = [k for k in f.roles.nut if abs(dot(_dir(c.segs[k]), axis)) < 0.5]
        centre = sum(dot(c.segs[k].midpoint(), axis) for k in across) / len(across)
        mouth = dot(c.segs[f.roles.mouth[0]].midpoint(), axis)
        outer_face = mouth - 4.0  # the screw passes through the 4 mm wall; its head rests on the wall's outer face
        assert centre - outer_face == pytest.approx(f.measured.value - 2.0, abs=1e-9), f.id


def test_a_new_screw_size_recuts_the_slot_the_cross_cut_and_the_hole() -> None:
    m3 = tab_box("M3", process="none")
    a = analyse_template(m3)
    q = m3.model_copy(deep=True)
    q.features = [FeatureOverride(key=k, screw="M4") for k in sorted({f.key for f in a.features if f.kind == "captive_nut"})]
    r = apply(a, q)
    m4 = tab_box("M4", process="none")
    m4.templates.tab_box.screw_length = 16.0  # the M3 default, kept by a change of size
    expected = apply(analyse_template(m4), m4)
    got, want = unmatched(drawing_segments(r.drawing), drawing_segments(expected.drawing), 1e-6)
    assert got == [] and want == []
    radii = {round(s.radius, 9) for part in r.drawing.parts for c in part.contours for s in c.segs if isinstance(s, Arc)}
    assert radii == {2.25}  # M4 clearance 4.5 mm


def test_keep_nut_position_and_a_new_screw_length() -> None:
    p = tab_box("M3", process="none")
    a = analyse_template(p)
    nut = next(f for f in a.features if f.kind == "captive_nut")
    thicker = p.model_copy(deep=True)
    thicker.groups = [g.model_copy(update={"target": 4.0, "depth_anchor": "keep_inside"}) for g in a.groups]

    def centre(r: Result) -> float:
        assert r.adjusted is not None
        f = next(x for x in r.features if x.id == nut.id)
        c = r.adjusted.part(f.part).contours[f.contour]
        across = [k for k in f.roles.nut if abs(dot(_dir(c.segs[k]), f.axis.direction)) < 0.5]
        return sum(dot(c.segs[k].midpoint(), f.axis.direction) for k in across) / len(across)

    original = centre(apply(a, p))
    kept = thicker.model_copy(deep=True)
    kept.features = [FeatureOverride(key=nut.key, keep="nut_position")]
    r = apply(a, kept)
    assert centre(r) == pytest.approx(original, abs=1e-9)  # the cut stays where it was
    assert any(f"{nut.id} keeps its nut where it was: it needs M3 × 17 mm screws" in n for n in r.notes)
    longer = p.model_copy(deep=True)
    longer.features = [FeatureOverride(key=nut.key, screw_length=20.0)]
    assert centre(apply(a, longer)) == pytest.approx(original + 4.0, abs=1e-9)  # moves by the difference
