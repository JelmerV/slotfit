"""Adjustment (SPEC §6): anchors, position links, round ends, conflicts; render, report and export."""

from __future__ import annotations

from typing import Any

import pytest

from slotfit.adjust import adjust
from slotfit.adjust.regen import ContourMoves, RegenFailure, regenerate
from slotfit.cache import SessionCache
from slotfit.detect import detect
from slotfit.detect.shape import line_distance
from slotfit.geom import Arc, Contour, Line, Segment, rect_contour
from slotfit.importers import ImportOptions, read_file
from slotfit.importers import step as step_mod
from slotfit.model import Drawing, Feature
from slotfit.parts import build_parts
from slotfit.pipeline import analyse, apply, export
from slotfit.render import RenderOptions, render
from slotfit.settings import Group, Project, Tolerances
from tests.fixtures import hostile


def plate_with_mortises(k_near: float = 1.0, t: float = 3.0) -> Drawing:
    plate = rect_contour(0, 0, 200, 100)
    holes = [rect_contour(x, k_near * t, x + 20, k_near * t + t) for x in (40, 140)]
    parts, _, _ = build_parts([plate, *holes], [])
    return Drawing(parts=parts)


def project(target: float, anchor: str = "keep_outside", **group: Any) -> Project:
    return Project.model_validate(
        {
            "detect": {"design": 3.0},
            "machine": {"process": "none"},
            "groups": [{"name": "3 mm sheet", "target": target, "fit": 0.0, "depth_anchor": anchor, **group}],
        }
    )


def run(d: Drawing, p: Project) -> tuple[Drawing, list[Feature]]:
    det = detect(d, p)
    adj = adjust(d, det.features, det.groups, p)
    assert not [x for x in adj.problems if x.severity == "error"], [x.message for x in adj.problems]
    return adj.drawing, adj.features


def mortise_box(d: Drawing) -> tuple[float, float, float, float]:
    return d.parts[0].contours[1].bbox()


def test_linked_mortise_keep_outside_moves_in_and_grows() -> None:
    d, feats = run(plate_with_mortises(), project(4.0))
    assert all(f.position is not None and f.position.on for f in feats if f.kind == "mortise")
    x0, y0, x1, y1 = mortise_box(d)
    assert (y0, y1) == pytest.approx((4.0, 8.0))  # the wall still stands one (new) thickness in
    assert (x0, x1) == pytest.approx((40, 60))


def test_linked_mortise_keep_inside_moves_the_edge_out_by_2_delta() -> None:
    d, _ = run(plate_with_mortises(), project(4.0, "keep_inside"))
    _x0, y0, _x1, y1 = mortise_box(d)
    assert y1 == pytest.approx(6.0)  # the far face stays
    assert d.parts[0].bbox()[1] == pytest.approx(-2.0)  # the edge moves out by 2Δ
    assert y0 - d.parts[0].bbox()[1] == pytest.approx(4.0)


def slotted() -> Drawing:
    pts = [(0, 0), (100, 0), (100, 40), (51.5, 40), (51.5, 20), (48.5, 20), (48.5, 40), (0, 40)]
    segs: list[Segment] = [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    parts, _, _ = build_parts([Contour(segs)], [])
    return Drawing(parts=parts)


def slot_walls(d: Drawing, f: Feature) -> tuple[float, float]:
    c = d.parts[0].contours[0]
    xs = sorted(c.segs[k].a[0] for k in f.roles.walls)
    return xs[0], xs[1]


# looking into the slot from its mouth (downwards), the left wall is the one at x = 51.5
@pytest.mark.parametrize(("anchor", "walls"), [("centre", (48.0, 52.0)), ("left", (47.5, 51.5)), ("right", (48.5, 52.5))])
def test_width_anchors(anchor: str, walls: tuple[float, float]) -> None:
    d, feats = run(slotted(), project(4.0, width_anchor=anchor))
    (slot,) = [f for f in feats if f.kind == "slot"]
    assert slot_walls(d, slot) == pytest.approx(walls)


def test_slot_depth_unchanged_unless_extra_depth() -> None:
    d, _ = run(slotted(), project(4.0))
    assert min(s.a[1] for s in d.parts[0].outer.segs) == 0 and min(
        p for s in d.parts[0].outer.segs for p in (s.a[1],) if s.a[0] == 48.0
    ) == pytest.approx(20)
    p = project(4.0)
    p.machine.slot_extra_depth = 1.0
    d, _ = run(slotted(), p)
    bottom = [s for s in d.parts[0].outer.segs if isinstance(s, Line) and abs(s.a[1] - s.b[1]) < 1e-9 and 47 < s.a[0] < 53]
    assert bottom and bottom[0].a[1] == pytest.approx(19.0)


def test_stadium_ends_are_rebuilt_with_radius_half_the_width() -> None:
    stadium: list[Segment] = [
        Line((30, 10), (50, 10)),
        Arc((50, 10), (50, 13), (50, 11.5), True),
        Line((50, 13), (30, 13)),
        Arc((30, 13), (30, 10), (30, 11.5), True),
    ]
    parts, _, _ = build_parts(
        [rect_contour(0, 0, 100, 60), Contour(stadium), rect_contour(10, 40, 30, 43), rect_contour(60, 40, 80, 43)], []
    )
    d, _feats = run(Drawing(parts=parts), project(4.0))
    hole = next(c for c in d.parts[0].contours[1:] if any(isinstance(s, Arc) for s in c.segs))
    arcs = [s for s in hole.segs if isinstance(s, Arc)]
    assert all(a.radius == pytest.approx(2.0) for a in arcs)


def test_regeneration_fails_cleanly_when_a_web_would_flip() -> None:
    c = rect_contour(0, 0, 10, 10)
    with pytest.raises(RegenFailure):
        regenerate(c, ContourMoves(disp={0: 6.0, 2: 6.0}), 0.001)


def test_untouched_geometry_stays_exactly_as_drawn() -> None:
    d, _ = run(slotted(), project(3.0))
    assert d.parts[0].outer.segs == slotted().parts[0].outer.segs


def test_wall_squaring_makes_walls_parallel() -> None:
    pts = [(0, 0), (100, 0), (100, 40), (51.5, 40), (51.45, 20), (48.5, 20), (48.5, 40), (0, 40)]
    segs: list[Segment] = [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    parts, _, _ = build_parts([Contour(segs)], [])
    p = project(4.0)
    p.tolerances = Tolerances(quality="rough")
    det = detect(Drawing(parts=parts), p)
    adj = adjust(Drawing(parts=parts), det.features, det.groups, p)
    assert [r.message for r in adj.repairs] == ["squared 2 slot walls"]
    (slot,) = [f for f in adj.features if f.kind == "slot"]
    c = adj.drawing.parts[0].outer
    a, b = (c.segs[k] for k in slot.roles.walls)
    da = ((a.b[0] - a.a[0]) / a.length, (a.b[1] - a.a[1]) / a.length)
    db = ((b.b[0] - b.a[0]) / b.length, (b.b[1] - b.a[1]) / b.length)
    assert abs(da[0] * db[1] - da[1] * db[0]) < 1e-12
    assert line_distance(a, b) == pytest.approx(4.0)


def test_unmatched_override_keys_are_reported() -> None:
    from slotfit.settings import FeatureOverride

    p = project(4.0)
    p.features = [FeatureOverride(key="deadbeef", enabled=False)]
    det = detect(slotted(), p)
    adj = adjust(slotted(), det.features, det.groups, p)
    assert any(x.code == "override_unmatched" for x in adj.problems)


# --------------------------------------------------------------------------------------------------------------------
# render, report, compare, shared lines


def test_viewer_svg_has_ids_and_the_ghost() -> None:
    from pathlib import Path

    data = (Path(__file__).resolve().parent.parent / "src" / "slotfit" / "samples" / "box-3mm.svg").read_bytes()
    a = analyse(data, "box-3mm.svg", Project())
    r = apply(a, Project(groups=[Group(name="3 mm sheet", target=4.0)]))
    svg = render(r.drawing, r.features, r.problems, RenderOptions(original=a.drawing))
    assert 'class="original"' in svg and 'data-id="P1.finger_edge.1"' in svg and 'data-id="P1"' in svg
    files = export(r, "box-3mm")
    assert 'class="original"' in files["box-3mm-4mm.compare.svg"].decode()
    report = files["box-3mm-4mm.report.md"].decode()
    for heading in (
        "## Input",
        "## Repairs",
        "## Thickness groups and settings",
        "## Features",
        "## Layers and colours",
        "## Problems",
    ):
        assert heading in report
    assert "| `#ff0000` | CUT | outline (through) |" in report


@pytest.mark.parametrize(
    "data",
    [
        hostile.EXTERNAL_IMAGE,
        hostile.EXTERNAL_USE,
        hostile.CSS_URL,
        hostile.SCRIPT,
        hostile.FOREIGN_OBJECT,
        hostile.EVENT_ATTRIBUTE,
    ],
)
def test_viewer_svg_of_hostile_files_has_no_script_events_or_external_references(data: bytes) -> None:
    raw = read_file(data, "h.svg", ImportOptions())
    from slotfit.repair import repair

    out = repair(raw, Project())
    svg = render(out.drawing, [], [], RenderOptions())
    low = svg.lower().replace('xmlns="http://www.w3.org/2000/svg"', "")
    assert "<script" not in low and "foreignobject" not in low and " on" not in low.replace(" one", "")
    assert "http:" not in low and "file:" not in low and "href" not in low and "url(" not in low


def test_merge_shared_lines_writes_shared_edges_once() -> None:
    a = rect_contour(0, 0, 10, 10)
    b = rect_contour(10, 0, 20, 10)
    parts, _, _ = build_parts([a, b], [])
    from slotfit.pipeline import Analysis

    an = Analysis(name="x.dxf", drawing=Drawing(parts=parts), groups=[], features=[])
    p = Project()
    p.export.merge_shared_lines = True
    p.export.format = "svg"
    r = apply(an, p)
    svg = export(r, "x")["x-0mm.svg"].decode()
    assert svg.count("<path") == 7


def test_changing_quality_or_detection_tolerances_runs_no_second_topology_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_import_step import plate

    calls: list[int] = []

    def fake(*_args: Any) -> list[dict[str, Any]]:
        calls.append(1)
        return [plate().model_dump(), plate(120, 50).model_dump()]

    monkeypatch.setattr(step_mod, "TOPOLOGY", fake)
    monkeypatch.setattr(step_mod.StepImporter, "available", lambda self, o: (True, "test"))
    session = SessionCache()
    for quality, bw, mt in (("normal", 0, 0), ("rough", 0.3, 0.4), ("precise", 0.05, 0.2)):
        tol = Tolerances.model_validate({"quality": quality, "cluster_bandwidth": bw, "match_tolerance": mt})
        a = analyse(b"ISO-10303-21; plates", "plates.step", Project(tolerances=tol), cache=session)
        apply(a, Project(groups=[Group(name=g.name, target=7.0) for g in a.groups], machine={"process": "router"}))
    proj = Project()
    proj.import_.flat_angle = 1.0
    proj.import_.part_spacing = 20.0
    analyse(b"ISO-10303-21; plates", "plates.step", proj, cache=session)
    assert calls == [1]


def test_slot_walls_meeting_a_curved_edge_move_parallel() -> None:
    """A slot whose mouth sits on an arc: the walls translate and the arc is trimmed to them, not pivoted."""
    import math

    centre, r = (50.0, 200.0), 200.0

    def on_circle(x: float) -> tuple[float, float]:
        return (x, centre[1] - math.sqrt(r * r - (x - centre[0]) ** 2))

    p0, pa, pb, p1 = on_circle(0.0), on_circle(47.0), on_circle(53.0), on_circle(100.0)
    segs: list[Segment] = [
        Arc(p0, pa, centre, True),
        Line(pa, (47.0, 30.0)),
        Line((47.0, 30.0), (53.0, 30.0)),
        Line((53.0, 30.0), pb),
        Arc(pb, p1, centre, True),
        Line(p1, (100.0, 80.0)),
        Line((100.0, 80.0), (0.0, 80.0)),
        Line((0.0, 80.0), p0),
    ]
    out = regenerate(Contour(segs), ContourMoves(disp={1: 0.5, 3: 0.5}), 0.001)
    left, right = out.segs[1], out.segs[3]
    assert left.a[0] == pytest.approx(46.5) and left.b[0] == pytest.approx(46.5)
    assert right.a[0] == pytest.approx(53.5) and right.b[0] == pytest.approx(53.5)
    for arc, end in ((out.segs[0], left.a), (out.segs[4], right.b)):
        assert isinstance(arc, Arc)
        assert arc.c == centre
        assert math.dist(end, centre) == pytest.approx(r)
    assert out.segs[0].b == left.a and out.segs[4].a == right.b
    assert out.segs[0].a == p0 and out.segs[4].b == p1
