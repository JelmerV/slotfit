"""Unit tests of ``geom``."""

from __future__ import annotations

import itertools
import math

import pytest

from slotfit.geom import (
    Arc,
    Contour,
    Line,
    Segment,
    arc_from_bulge,
    bulge_of,
    circle_arcs,
    closest_point,
    line_intersection,
    merge_collinear_lines,
    offset_segment,
    point_line_distance,
    rect_contour,
    segment_key,
    segments_intersect,
    transform_segment,
)


def test_line_basics() -> None:
    s = Line((0, 0), (3, 4))
    assert s.length == 5
    assert s.direction == pytest.approx((0.6, 0.8))
    assert s.normal == pytest.approx((-0.8, 0.6))
    assert s.reversed() == Line((3, 4), (0, 0))
    assert s.bbox() == (0, 0, 3, 4)
    assert s.translated((1, 1)).a == (1, 1)


def test_arc_sweep_and_length() -> None:
    quarter = Arc((1, 0), (0, 1), (0, 0), True)
    assert quarter.sweep == pytest.approx(math.pi / 2)
    assert quarter.length == pytest.approx(math.pi / 2)
    cw = Arc((1, 0), (0, 1), (0, 0), False)
    assert cw.sweep == pytest.approx(-3 * math.pi / 2)
    assert quarter.reversed().sweep == pytest.approx(-math.pi / 2)
    full = Arc((1, 0), (1, 0), (0, 0), True)
    assert full.sweep == pytest.approx(2 * math.pi)


def test_arc_bbox_includes_extremes() -> None:
    half = Arc((1, 0), (-1, 0), (0, 0), True)
    assert half.bbox() == pytest.approx((-1, 0, 1, 1))
    lower = Arc((1, 0), (-1, 0), (0, 0), False)
    assert lower.bbox() == pytest.approx((-1, -1, 1, 0))


def test_arc_points_respect_tolerance() -> None:
    a = Arc((10, 0), (-10, 0), (0, 0), True)
    pts = a.points(0.01)
    assert pts[0] == a.a and pts[-1] == a.b
    for p, q in itertools.pairwise(pts):
        mid = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        assert 10 - math.hypot(*mid) <= 0.01 + 1e-12


@pytest.mark.parametrize("bulge", [0.25, 1.0, -0.5, 2.5, -3.0])
def test_bulge_round_trip(bulge: float) -> None:
    seg = arc_from_bulge((1, 2), (5, 3), bulge)
    assert isinstance(seg, Arc)
    assert bulge_of(seg) == pytest.approx(bulge)
    assert seg.ccw == (bulge > 0)
    assert math.dist(seg.c, seg.a) == pytest.approx(math.dist(seg.c, seg.b))


def test_zero_bulge_is_a_line() -> None:
    assert arc_from_bulge((0, 0), (1, 0), 0.0) == Line((0, 0), (1, 0))


def test_line_intersection() -> None:
    assert line_intersection((0, 0), (1, 0), (2, -1), (0, 1)) == pytest.approx((2, 0))
    assert line_intersection((0, 0), (1, 0), (0, 1), (1, 0)) is None


def test_distances_and_closest_point() -> None:
    assert point_line_distance((0, 2), (-1, 0), (1, 0)) == 2
    assert closest_point((5, 5), Line((0, 0), (2, 0))) == (2, 0)
    assert closest_point((0, 5), Arc((1, 0), (-1, 0), (0, 0), True)) == pytest.approx((0, 1))


def test_offsets_keep_arcs_arcs() -> None:
    line = offset_segment(Line((0, 0), (10, 0)), 1.0)
    assert line == Line((0, 1), (10, 1))
    arc = offset_segment(Arc((5, 0), (0, 5), (0, 0), True), 1.0)
    assert isinstance(arc, Arc) and arc.radius == pytest.approx(4.0)
    arc_cw = offset_segment(Arc((5, 0), (0, -5), (0, 0), False), 1.0)
    assert isinstance(arc_cw, Arc) and arc_cw.radius == pytest.approx(6.0)


def test_mirror_flips_arc_direction() -> None:
    a = Arc((1, 0), (0, 1), (0, 0), True)
    m = (-1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    b = transform_segment(a, m)
    assert isinstance(b, Arc) and not b.ccw
    assert b.sweep == pytest.approx(-math.pi / 2)


def test_contour_area_orientation_and_circle() -> None:
    r = rect_contour(0, 0, 4, 2)
    assert r.signed_area() == 8 and r.is_ccw()
    assert r.reversed().signed_area() == -8
    c = Contour(circle_arcs((1, 1), 2))
    assert c.signed_area() == pytest.approx(math.pi * 4)
    assert c.is_closed()
    assert Contour(circle_arcs((0, 0), 1, ccw=False)).signed_area() == pytest.approx(-math.pi)


def test_canonical_start_is_nearest_lower_left_counter_clockwise() -> None:
    r = rect_contour(0, 0, 4, 2).reversed().rotated(2)
    c = r.canonical(ccw=True)
    assert c.is_ccw()
    assert c.segs[0].a == (0, 0)


def test_contains_point() -> None:
    r = rect_contour(0, 0, 4, 2)
    assert r.contains_point((1, 1))
    assert not r.contains_point((5, 1))


def test_merge_collinear_lines_unites_tags() -> None:
    segs: list[Segment] = [
        Line((0, 0), (1, 0)),
        Line((1, 0), (2, 0)),
        Line((2, 0), (2, 1)),
        Line((2, 1), (2, 1)),
        Line((2, 1), (0, 1)),
        Line((0, 1), (0, 0)),
    ]
    tags = [frozenset({str(i)}) for i in range(6)]
    merged, mtags = merge_collinear_lines(segs, tags)
    assert merged == [Line((0, 0), (2, 0)), Line((2, 0), (2, 1)), Line((2, 1), (0, 1)), Line((0, 1), (0, 0))]
    assert mtags[0] == frozenset({"0", "1"})


def test_segment_key_ignores_direction() -> None:
    assert segment_key(Line((0, 0), (1, 1))) == segment_key(Line((1, 1), (0, 0)))
    a = Arc((1, 0), (0, 1), (0, 0), True)
    assert segment_key(a) == segment_key(a.reversed())


def test_segments_intersect() -> None:
    assert segments_intersect(Line((0, 0), (2, 2)), Line((0, 2), (2, 0)))
    assert not segments_intersect(Line((0, 0), (1, 0)), Line((0, 1), (1, 1)))
