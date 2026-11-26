"""The construction rules of SPEC §4.5 and §4.6, one test per rule."""

from __future__ import annotations

import itertools

import pytest

from slotfit.geom import Arc, Line
from slotfit.model import Part
from slotfit.parts import number_parts
from slotfit.settings import EggCrateSettings, FingerBoxSettings, Size, TabBoxSettings, TraySettings
from slotfit.templates import TEMPLATES
from slotfit.templates.build import TemplateResult, finger_count
from slotfit.templates.tab_box import nut_position
from slotfit.templates.tray import divider_centres


def part(res: TemplateResult, name: str) -> Part:
    label = next(lbl for lbl, n in res.names.items() if n == name)
    return res.drawing.part(label)


def local(p: Part, pt: tuple[float, float]) -> tuple[float, float]:
    x0, y0, _, _ = p.bbox()
    return (x0 + pt[0], y0 + pt[1])


def solid(p: Part, pt: tuple[float, float]) -> bool:
    """Whether the part has material at a point given relative to its bounding box."""
    q = local(p, pt)
    return p.outer.contains_point(q) and not any(p.contours[i].contains_point(q) for i in p.holes())


def size(p: Part) -> tuple[float, float]:
    x0, y0, x1, y1 = p.bbox()
    return (round(x1 - x0, 9), round(y1 - y0, 9))


def fb(**kw: object) -> TemplateResult:
    return TEMPLATES.get("finger_box").generate(FingerBoxSettings.model_validate(kw))


def bottom_edge_boundaries(p: Part, t: float) -> list[float]:
    """x of the vertical steps along a panel's bottom edge, relative to the panel."""
    x0, y0, _, _ = p.bbox()
    xs = set()
    for s in p.outer.segs:
        if isinstance(s, Line) and abs(s.a[0] - s.b[0]) < 1e-9 and min(s.a[1], s.b[1]) - y0 < 1e-9 and abs(s.length - t) < 1e-9:
            xs.add(round(s.a[0] - x0, 9))
    return sorted(xs)


# --------------------------------------------------------------------------------------------------------------------
# finger_box


def test_finger_box_panels_and_sizes() -> None:
    res = fb(size="200x150x100", thickness=3)
    assert sorted(res.names.values()) == ["back", "bottom", "front", "left", "right", "top"]
    assert size(part(res, "front")) == (200, 100)
    assert size(part(res, "left")) == (150, 100)
    assert size(part(res, "bottom")) == (200, 150)
    open_box = fb(size="200x150x100", thickness=3, top="open")
    assert "top" not in open_box.names.values()


def test_finger_box_inside_sizes() -> None:
    closed = fb(size="200x150x100", sizes="inside", thickness=4)
    assert size(part(closed, "front")) == (208, 108)
    assert size(part(closed, "left")) == (158, 108)
    opened = fb(size="200x150x100", sizes="inside", thickness=4, top="open")
    assert size(part(opened, "front")) == (208, 104)


def test_finger_count_is_odd_and_at_least_three() -> None:
    assert finger_count(200, 7.5, 0) == 27
    assert finger_count(20, 7.5, 0) == 3
    assert finger_count(100, 10, 0) % 2 == 1
    assert finger_count(100, 10, 6) == 7
    assert finger_count(100, 10, 1) == 3


def test_finger_boundaries_outside_at_j_e_over_n_and_fixed_when_t_changes() -> None:
    for t in (3.0, 5.0):
        res = fb(size="200x150x100", thickness=t, finger_count=7)
        assert bottom_edge_boundaries(part(res, "front"), t) == [round(j * 200 / 7, 9) for j in range(1, 7)]


def test_finger_boundaries_inside_follow_the_inner_faces() -> None:
    for t in (3.0, 5.0):
        res = fb(size="200x150x100", sizes="inside", thickness=t, finger_count=5)
        rel = [round(x - t, 9) for x in bottom_edge_boundaries(part(res, "front"), t)]
        assert rel == [round(j * 200 / 5, 9) for j in range(1, 5)]


def test_rank_higher_panel_keeps_even_segments() -> None:
    t = 3.0
    res = fb(size="200x150x100", thickness=t, finger_count=5)
    front, bottom, left = part(res, "front"), part(res, "bottom"), part(res, "left")
    for j in range(5):
        x = (j + 0.5) * 40
        assert solid(front, (x, t / 2)) == (j % 2 == 0)  # front > bottom: front keeps the even segments
        assert solid(bottom, (x, t / 2)) == (j % 2 == 1)  # the bottom is the complement
    for j in range(5):
        y = (j + 0.5) * 20
        assert solid(front, (t / 2, y)) == (j % 2 == 0)  # front > left
        assert solid(left, (t / 2, y)) == (j % 2 == 1)


def test_corners_belong_to_front_and_back_only() -> None:
    t = 3.0
    res = fb(size="200x150x100", thickness=t, finger_count=5)
    for name in ("front", "back"):
        p = part(res, name)
        w, h = size(p)
        assert all(solid(p, c) for c in ((t / 2, t / 2), (w - t / 2, t / 2), (t / 2, h - t / 2), (w - t / 2, h - t / 2)))
    for name in ("left", "right", "bottom", "top"):
        p = part(res, name)
        w, h = size(p)
        assert not any(solid(p, c) for c in ((t / 2, t / 2), (w - t / 2, t / 2), (t / 2, h - t / 2), (w - t / 2, h - t / 2)))


def test_open_top_leaves_wall_tops_plain() -> None:
    t = 3.0
    res = fb(size="200x150x100", thickness=t, top="open", finger_count=5)
    front = part(res, "front")
    top_lines = [s for s in front.outer.segs if abs(s.a[1] - 100) < 1e-9 and abs(s.b[1] - 100) < 1e-9]
    assert len(top_lines) == 1 and top_lines[0].length == pytest.approx(200)


def test_finger_box_features_are_finger_edges_with_mates() -> None:
    res = fb(size="200x150x100", thickness=3, finger_count=5)
    assert {f.kind for f in res.features} == {"finger_edge"}
    assert len(res.features) == 24
    by_id = {f.id: f for f in res.features}
    for f in res.features:
        assert len(f.mates) == 1 and by_id[f.mates[0]].mates == [f.id]
        assert f.measured.value == 3 and f.confidence == 1 and f.source == "template"


# --------------------------------------------------------------------------------------------------------------------
# tray


def test_tray_parts_and_divider_positions() -> None:
    t = 3.0
    res = TEMPLATES.get("tray").generate(TraySettings(size=Size.of("240x160x60"), thickness=t, rows=2, columns=3))
    names = sorted(res.names.values())
    assert names == ["back", "bottom", "divider_l1", "divider_w1", "divider_w2", "front", "left", "right"]
    hd = 60 - t
    c = (240 - 2 * t - 2 * t) / 3
    assert divider_centres(t, 240 - 2 * t, 3, t) == pytest.approx([t + c + t / 2, t + 2 * c + 1.5 * t])
    front = part(res, "front")
    x0, y0, _, _ = front.bbox()
    holes = [front.contours[i].bbox() for i in front.holes()]
    assert len(holes) == 2
    for (hx0, hy0, hx1, hy1), xc in zip(sorted(holes), divider_centres(t, 240 - 2 * t, 3, t), strict=True):
        assert hx1 - hx0 == pytest.approx(t)
        assert hy1 - hy0 == pytest.approx(hd / 2)
        assert (hx0 + hx1) / 2 - x0 == pytest.approx(xc)
        assert (hy0 + hy1) / 2 - y0 == pytest.approx(t + hd / 2)
    divider = part(res, "divider_w1")
    assert size(divider)[0] == 160 and size(divider)[1] == pytest.approx(hd)
    # the divider's body sits between the inner faces: its ends are tabs t deep, hd/2 long
    assert not solid(divider, (t / 2, hd / 8)) and solid(divider, (t / 2, hd / 2))
    slots = [f for f in res.features if f.kind == "slot"]
    assert len(slots) == 4 and all(f.measured.length == pytest.approx(hd / 2) for f in slots)
    assert {f.kind for f in res.features} == {"finger_edge", "mortise", "tab", "slot"}


def test_tray_divider_height_override() -> None:
    res = TEMPLATES.get("tray").generate(TraySettings(divider_height=30, rows=2, columns=2))
    assert size(part(res, "divider_w1"))[1] == pytest.approx(30)


# --------------------------------------------------------------------------------------------------------------------
# egg_crate


def test_egg_crate_strips_and_slots() -> None:
    t = 3.0
    s = EggCrateSettings(size=Size.of("300x200x60"), thickness=t, cells_l=4, cells_w=3)
    res = TEMPLATES.get("egg_crate").generate(s)
    names = sorted(res.names.values())
    assert names.count("strip_l1") == 1 and len([n for n in names if n.startswith("strip_l")]) == 4
    assert len([n for n in names if n.startswith("strip_w")]) == 5
    strip_l = part(res, "strip_l1")
    assert size(strip_l) == (300, 60)
    for j in range(5):
        x = 10 + j * (300 - 20) / 4
        assert not solid(strip_l, (x, 60 - 1)) and solid(strip_l, (x, 60 / 2 - 1))  # slotted from the top, H/2 deep
        assert solid(strip_l, (x + t / 2 + 0.01, 59))
    strip_w = part(res, "strip_w1")
    for i in range(4):
        y = 10 + i * (200 - 20) / 3
        assert not solid(strip_w, (y, 1)) and solid(strip_w, (y, 60 / 2 + 1))  # slotted from the bottom
    assert len(res.features) == 40 and all(len(f.mates) == 1 for f in res.features)


# --------------------------------------------------------------------------------------------------------------------
# tab_box


def test_tab_box_tabs_mortises_and_links() -> None:
    t = 3.0
    res = TEMPLATES.get("tab_box").generate(TabBoxSettings(size=Size.of("200x150x100"), thickness=t))
    bottom = part(res, "bottom")
    assert size(bottom) == (200, 150)
    body = 200 - 2 * t
    tw = max(10.0, 3 * t)
    count = int(body // (3 * tw))
    front_tabs = next(f for f in res.features if f.kind == "tab" and f.part == bottom.label and f.measured.count == count)
    assert front_tabs.measured.length == tw
    # tabs are symmetric about the edge midpoint at pitch body / count
    pitch = body / count
    for i in range(count):
        c = 100 + (i - (count - 1) / 2) * pitch
        assert solid(bottom, (c, t / 2)) and not solid(bottom, (c + tw / 2 + 0.01, t / 2))
    front = part(res, "front")
    mortises = [f for f in res.features if f.kind == "mortise" and f.part == front.label]
    assert len(mortises) == count
    for m in mortises:
        assert m.position is not None and (m.position.reference, m.position.k) == ("near", 1.0)
        hole = front.contours[m.contour].bbox()
        assert hole[1] - front.bbox()[1] == pytest.approx(t)
        assert hole[3] - hole[1] == pytest.approx(t)
        assert hole[2] - hole[0] == pytest.approx(tw)
        assert front_tabs.id in m.mates


def test_tab_box_inside_sizes_raise_walls() -> None:
    t = 4.0
    res = TEMPLATES.get("tab_box").generate(TabBoxSettings(size=Size.of("200x150x100"), sizes="inside", thickness=t))
    assert size(part(res, "front")) == (208, 108)
    assert size(part(res, "bottom")) == (208, 158)


def test_tab_box_captive_nuts() -> None:
    t = 3.0
    s = TabBoxSettings(size=Size.of("200x150x100"), thickness=t, fastening="M3")
    res = TEMPLATES.get("tab_box").generate(s)
    nuts = [f for f in res.features if f.kind == "captive_nut"]
    holes = [f for f in res.features if f.kind == "hole"]
    assert len(nuts) == 4 and len(holes) == 4
    bottom = part(res, "bottom")
    for n in nuts:
        assert n.measured.screw == "M3" and n.measured.value == 16
        assert n.hole in {h.id for h in holes} and n.mates == [n.hole]
        assert n.measured.length == pytest.approx(16 - t - 2)
    # the front edge's nut cross-cut is centred screw_length − t − 2 from the body edge
    front_nut = next(n for n in nuts if min(bottom.outer.segs[i].a[1] for i in n.roles.nut) < bottom.bbox()[1] + 30)
    ys = [bottom.outer.segs[i].a[1] - bottom.bbox()[1] for i in front_nut.roles.nut]
    assert (min(ys) + max(ys)) / 2 == pytest.approx(t + 16 - t - 2)
    for h in holes:
        assert h.position is not None and (h.position.reference, h.position.k) == ("centre", 1.5)
        wall = res.drawing.part(h.part)
        arc = wall.contours[h.contour].segs[0]
        assert isinstance(arc, Arc) and arc.radius == pytest.approx(1.7)
        assert arc.c[1] - wall.bbox()[1] == pytest.approx(1.5 * t)
    m4 = TEMPLATES.get("tab_box").generate(TabBoxSettings(fastening="M4"))
    assert {f.measured.value for f in m4.features if f.kind == "captive_nut"} == {20}


def test_nut_position_rule() -> None:
    assert nut_position(0, 100, [20, 80], 10) == 50
    assert nut_position(0, 100, [50], 10) == pytest.approx(22.5)
    assert nut_position(0, 120, [20, 60, 100], 10) == pytest.approx(40)


# --------------------------------------------------------------------------------------------------------------------
# layout, numbering, labels, mates


@pytest.mark.parametrize("key", ["finger_box", "tray", "egg_crate", "tab_box"])
def test_layout_row_bottoms_at_zero_and_spacing(key: str) -> None:
    template = TEMPLATES.get(key)
    res = template.generate(template.Settings())
    boxes = sorted(p.bbox() for p in res.drawing.parts)
    assert all(b[1] == pytest.approx(0) for b in boxes)
    assert boxes[0][0] == pytest.approx(0)
    for a, b in itertools.pairwise(boxes):
        assert b[0] - a[2] == pytest.approx(5.0)


@pytest.mark.parametrize("key", ["finger_box", "tray", "egg_crate", "tab_box"])
def test_every_template_feature_has_symmetric_mates(key: str) -> None:
    template = TEMPLATES.get(key)
    settings = template.Settings()
    if key == "tab_box":
        settings = TabBoxSettings(fastening="M3")
    res = template.generate(settings)
    by_id = {f.id: f for f in res.features}
    assert len(by_id) == len(res.features)
    for f in res.features:
        assert f.mates, f.id
        for m in f.mates:
            assert f.id in by_id[m].mates
            assert by_id[m].part != f.part


def test_parts_are_numbered_top_to_bottom_then_left_to_right() -> None:
    res = fb(size="160x120x80", thickness=3, finger_count=5)
    labels = number_parts(res.drawing.parts)
    assert labels == [p.label for p in res.drawing.parts]
    # the 120 mm tall bottom and top come first (centre row 60), then the 80 mm walls left to right
    assert [res.names[p.label] for p in res.drawing.parts] == ["bottom", "top", "front", "back", "left", "right"]


def test_labels_are_engraved() -> None:
    res = fb(labels=True)
    assert len(res.drawing.passthrough) == 6
    assert all(pt.kind == "engrave" and pt.segs for pt in res.drawing.passthrough)
    assert fb().drawing.passthrough == []


def test_unknown_template_names_the_known_ones() -> None:
    from slotfit.registry import RegistryError

    with pytest.raises(RegistryError, match="unknown template 'boat'; known: egg_crate, finger_box, tab_box, tray"):
        TEMPLATES.get("boat")
