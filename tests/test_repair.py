"""Repair and part building (SPEC §4.2, §4.3). — Messiness and Hand-drawn (repair only)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from shapely.geometry import Polygon

from slotfit.geom import Arc, Line, Segment, circle_arcs, rect_contour
from slotfit.importers import ImportOptions, apply_units, read_file
from slotfit.importers.base import RawDrawing, RawSegment
from slotfit.repair import repair
from slotfit.settings import Project, Tolerances
from tests.fixtures.messy import HAND, hand_drawn, messy_cases
from tests.helpers import assert_same_segments, drawing_segments
from tests.make_samples import egg_crate_sample

SAMPLES = Path(__file__).resolve().parent.parent / "src" / "slotfit" / "samples"
CASES = messy_cases()


def raw_of(segs: list[Segment], layer: str = "CUT") -> RawDrawing:
    return RawDrawing(segments=[RawSegment(s, layer=layer) for s in segs])


def run(segs: list[Segment], project: Project | None = None):  # type: ignore[no-untyped-def]
    return repair(raw_of(segs), project or Project())


@pytest.mark.parametrize(("name", "res", "data", "project"), CASES, ids=[c[0] for c in CASES])
def test_messy_files_repair_to_the_clean_template(name: str, res: object, data: bytes, project: Project) -> None:
    raw = apply_units(read_file(data, f"{name}.dxf", ImportOptions()), project.units, project.scale)
    out = repair(raw, project)
    clean = res.drawing  # type: ignore[attr-defined]
    assert len(out.drawing.parts) == len(clean.parts)
    assert out.drawing.loose == []
    assert not out.problems
    if name.startswith("pockets"):
        got_pockets = [c for p in out.drawing.parts for c in p.contours if c.kind == "pocket"]
        want_holes = [c for p in clean.parts for c in p.contours[1:]]
        assert len(got_pockets) == len(want_holes) and all(c.depth == 6 for c in got_pockets)
    assert_same_segments(drawing_segments(clean), drawing_segments(out.drawing), 0.01)
    assert not [o for o in out.offers if o.kind == "hand_drawn"]


def test_gaps_above_the_join_tolerance_are_offered_not_closed() -> None:
    _, _res, data, _ = next(c for c in CASES if c[0] == "gaps-finger_box")
    out = repair(read_file(data, "gaps.dxf", ImportOptions()), Project())
    assert "gaps" in [o.kind for o in out.offers]
    assert out.drawing.loose  # the offered gaps stay open
    closed = Project()
    closed.repair.close_offered_gaps = True
    again = repair(read_file(data, "gaps.dxf", ImportOptions()), closed)
    assert not again.offers and not again.drawing.loose
    assert any(r.kind == "close_offered_gaps" for r in again.records)


@pytest.mark.parametrize(("name", "make"), [("egg-crate-3mm.dxf", egg_crate_sample)])
def test_samples_repair_without_offers(name: str, make: object) -> None:
    raw = read_file((SAMPLES / name).read_bytes(), name, ImportOptions())
    out = repair(raw, Project())
    assert out.offers == []
    assert_same_segments(drawing_segments(make().drawing), drawing_segments(out.drawing), 0.001)  # type: ignore[operator]
    kinds = {r.kind: r for r in out.records}
    assert kinds["dedupe"].count == 3
    assert kinds["join"].count == 2 and kinds["join"].max_distance == pytest.approx(0.04, abs=1e-6)
    assert kinds["join"].message == "2 gaps closed, largest 0.04 mm"


@pytest.mark.parametrize("quality", ["rough", "hand_drawn"])
def test_hand_drawn_fixtures_straighten_into_closed_parts(quality: str) -> None:
    res, outlines, data = hand_drawn(quality)
    raw = read_file(data, f"{quality}.dxf", ImportOptions())
    project = Project(tolerances=Tolerances.model_validate({"quality": quality}))
    out = repair(raw, project)
    assert len(out.drawing.parts) == len(res.drawing.parts)
    assert out.drawing.loose == []
    limit = 2 * project.tolerances.resolved().straighten_tolerance
    for outline in outlines:
        want = Polygon([s.a for s in outline])
        got = min(out.drawing.parts, key=lambda p: Polygon(p.outer.points()).centroid.distance(want.centroid))
        assert Polygon(got.outer.points()).exterior.hausdorff_distance(want.exterior) <= limit
        assert all(isinstance(s, Line) for s in got.outer.segs)
    assert not [o for o in out.offers if o.kind == "hand_drawn"]


@pytest.mark.parametrize("quality", ["rough", "hand_drawn"])
def test_hand_drawn_offer_appears_for_hand_drawn_files(quality: str) -> None:
    _, _, data = hand_drawn(quality)
    out = repair(read_file(data, "h.dxf", ImportOptions()), Project())
    assert any(o.kind == "hand_drawn" for o in out.offers)


@pytest.mark.parametrize(("name", "res", "data", "project"), CASES[:4], ids=[c[0] for c in CASES[:4]])
def test_no_hand_drawn_offer_for_clean_outputs(name: str, res: object, data: bytes, project: Project) -> None:
    clean = res.drawing  # type: ignore[attr-defined]
    out = run(drawing_segments(clean))
    assert out.offers == []
    assert out.hand_drawn_share == 0.0


def test_hand_drawn_tolerances_scale() -> None:
    assert HAND["rough"][2] <= Tolerances(quality="rough").resolved().join_tolerance
    assert HAND["hand_drawn"][2] <= Tolerances(quality="hand_drawn").resolved().join_tolerance


# --------------------------------------------------------------------------------------------------------------------
# single steps


def square(x0: float, y0: float, s: float) -> list[Segment]:
    return list(rect_contour(x0, y0, x0 + s, y0 + s).segs)


def test_dedupe_partial_and_reversed_overlaps() -> None:
    segs = [*square(0, 0, 10), Line((10, 0), (0, 0)), Line((2, 10), (8, 10)), Line((5, 0), (12, 0))]
    out = run(segs)
    assert len(out.drawing.parts) == 1
    assert {r.kind: r.count for r in out.records}["dedupe"] == 3
    assert len(out.drawing.loose) == 1  # the part of the last line beyond the square stays as loose geometry


def test_straighten_wobbly_polyline_but_keeps_corners() -> None:
    pts = [(0.0, 0.0)] + [(x, 0.004 * (-1) ** int(x)) for x in range(1, 10)] + [(10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    segs: list[Segment] = [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    out = run(segs)
    outer = out.drawing.parts[0].outer
    assert len(outer.segs) == 4
    r = {r.kind: r for r in out.records}["straighten"]
    assert r.count == 1 and r.max_distance <= 0.01


def test_refit_arcs_turns_a_polygon_into_two_half_arcs() -> None:
    n = 24
    pts = [(5 + 2 * math.cos(2 * math.pi * k / n), 5 + 2 * math.sin(2 * math.pi * k / n)) for k in range(n)]
    hole: list[Segment] = [Line(pts[k], pts[(k + 1) % n]) for k in range(n)]
    out = run([*square(0, 0, 10), *hole])
    part = out.drawing.parts[0]
    assert len(part.contours) == 2
    arcs = part.contours[1].segs
    assert len(arcs) == 2 and all(isinstance(a, Arc) for a in arcs)
    assert arcs[0].c == pytest.approx((5, 5), abs=1e-6)
    assert arcs[0].radius == pytest.approx(2, abs=1e-6)


def test_join_corner_overshoot_and_undershoot() -> None:
    segs: list[Segment] = [Line((0, 0), (10.03, 0)), Line((10, 0.02), (10, 10)), Line((10, 10), (0, 10)), Line((0, 10), (0, 0))]
    out = run(segs)
    assert len(out.drawing.parts) == 1
    assert sorted(s.a for s in out.drawing.parts[0].outer.segs) == [(0, 0), (0, 10), (10, 0), (10, 10)]


def test_endpoint_onto_segment_splits_it() -> None:
    segs = [
        *square(0, 0, 10),
        Line((5, 10.03), (5, 20)),
        Line((5, 20), (15, 20)),
        Line((15, 20), (15, 10)),
        Line((15, 10), (10, 10)),
    ]
    out = run(segs)
    assert len(out.drawing.parts) == 2
    kinds = {r.kind: r.count for r in out.records}
    assert kinds["split_shared"] == 1


def test_shared_edge_is_split_into_one_copy_per_part() -> None:
    segs = [*square(0, 0, 10), Line((10, 0), (20, 0)), Line((20, 0), (20, 10)), Line((20, 10), (10, 10))]
    out = run(segs)
    assert len(out.drawing.parts) == 2
    assert {r.kind: r.count for r in out.records}["split_shared"] == 1
    for p in out.drawing.parts:
        assert len(p.outer.segs) == 4


def test_nesting_parts_in_holes_are_parts_again() -> None:
    segs = [*square(0, 0, 100), *square(10, 10, 80), *square(20, 20, 60), *square(30, 30, 40)]
    out = run(segs)
    assert len(out.drawing.parts) == 2
    assert all(len(p.contours) == 2 for p in out.drawing.parts)
    for p in out.drawing.parts:
        assert p.outer.is_ccw() and not p.contours[1].is_ccw()


def test_pockets_belong_to_the_part_they_lie_in() -> None:
    raw = raw_of(square(0, 0, 50))
    raw.segments += [RawSegment(s, layer="POCKET_Z6") for s in square(10, 10, 5)]
    out = repair(raw, Project())
    part = out.drawing.parts[0]
    assert [c.kind for c in part.contours] == ["through", "pocket"]
    assert part.contours[1].depth == 6


def test_pocket_layer_without_depth_is_asked() -> None:
    raw = raw_of(square(0, 0, 50))
    raw.segments += [RawSegment(s, layer="POCKET") for s in square(10, 10, 5)]
    out = repair(raw, Project())
    assert [o.kind for o in out.offers] == ["pocket_depth"]


def test_self_intersecting_contour_is_an_error_with_location() -> None:
    segs: list[Segment] = [Line((0, 0), (10, 10)), Line((10, 10), (10, 0)), Line((10, 0), (0, 10)), Line((0, 10), (0, 0))]
    out = run(segs)
    assert out.problems and out.problems[0].severity == "error"
    assert out.problems[0].location == pytest.approx((5, 5))


def test_open_chains_stay_loose_and_engraving_passes_through() -> None:
    raw = raw_of([*square(0, 0, 10), Line((20, 0), (30, 0)), Line((30, 0), (30, 5))])
    raw.segments.append(RawSegment(Line((1, 1), (2, 2)), layer="ENGRAVE"))
    out = repair(raw, Project())
    assert len(out.drawing.parts) == 1
    assert len(out.drawing.loose) == 1 and len(out.drawing.loose[0].segs) == 2
    assert [p.kind for p in out.drawing.passthrough] == ["engrave"]


def test_circle_hole_and_numbering() -> None:
    segs = [*square(0, 0, 10), *circle_arcs((5, 5), 2), *square(0, 30, 10), *square(20, 30, 10)]
    out = run(segs)
    labels = [(p.label, p.bbox()[:2]) for p in out.drawing.parts]
    assert labels == [("P1", (0, 30)), ("P2", (20, 30)), ("P3", (0, 0))]


def test_repair_steps_can_be_switched_off() -> None:
    project = Project()
    project.repair.dedupe = False
    project.repair.join = False
    segs = [*square(0, 0, 10), Line((10, 0), (0, 0))]
    out = run(segs, project)
    assert "dedupe" not in {r.kind for r in out.records}


def test_snap_angles_squares_nearly_square_lines_of_a_rotated_part() -> None:
    a = math.radians(17)

    def rot(p: tuple[float, float], e: float = 0.0) -> tuple[float, float]:
        c, s = math.cos(a + e), math.sin(a + e)
        return (c * p[0] - s * p[1], s * p[0] + c * p[1])

    pts = [rot((0, 0)), rot((50, 0)), rot((50, 30)), rot((0, 30))]
    pts[2] = (pts[2][0] + 0.05, pts[2][1])  # one corner off by 0.05 mm: two lines a little out of square
    segs: list[Segment] = [Line(pts[i], pts[(i + 1) % 4]) for i in range(4)]
    project = Project(tolerances=Tolerances(quality="rough"))
    out = run(segs, project)
    outer = out.drawing.parts[0].outer
    dirs = [math.degrees(math.atan2(s.b[1] - s.a[1], s.b[0] - s.a[0])) % 90 for s in outer.segs]
    assert max(dirs) - min(dirs) < 1e-9
