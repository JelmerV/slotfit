"""Detection (SPEC §5). — Detection, Samples, and detection in Messiness and Hand-drawn."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from slotfit.detect import detect
from slotfit.geom import Contour, Line, Segment, circle_arcs, rect_contour
from slotfit.importers import ImportOptions, apply_units, read_file
from slotfit.model import Drawing, Feature, Part
from slotfit.parts import build_parts
from slotfit.pipeline import analyse
from slotfit.repair import repair
from slotfit.settings import EggCrateSettings, FingerBoxSettings, Group, Project, Size, TabBoxSettings, Tolerances, TraySettings
from slotfit.templates import TEMPLATES
from slotfit.templates.build import TemplateResult
from tests.fixtures.messy import hand_drawn, messy_cases

SAMPLES = Path(__file__).resolve().parent.parent / "src" / "slotfit" / "samples"

TEMPLATE_CASES = [
    ("finger_box", FingerBoxSettings(size=Size.of("160x120x80"), thickness=3, finger_count=5)),
    ("finger_box", FingerBoxSettings(size=Size.of("200x150x100"), sizes="inside", thickness=4, top="open")),
    ("tray", TraySettings()),
    ("tray", TraySettings(size=Size.of("300x200x80"), thickness=5, rows=3, columns=2, finger_width=14)),
    ("egg_crate", EggCrateSettings()),
    ("egg_crate", EggCrateSettings(size=Size.of("400x300x80"), thickness=6, cells_l=3, cells_w=2, overhang=30)),
    ("tab_box", TabBoxSettings(fastening="M3")),
    ("tab_box", TabBoxSettings(size=Size.of("250x180x120"), sizes="inside", thickness=6, fastening="M4", tabs_per_edge=3)),
]


def kinds(features: list[Feature]) -> Counter[str]:
    return Counter(f.kind for f in features)


def links(features: list[Feature]) -> list[tuple[str, str, float, bool]]:
    return sorted((f.id, f.position.reference, f.position.k, f.position.on) for f in features if f.position is not None)


@pytest.mark.parametrize(("key", "settings"), TEMPLATE_CASES, ids=[f"{k}-{i}" for i, (k, _) in enumerate(TEMPLATE_CASES)])
def test_every_template_output_detects_design_t_with_every_feature_enabled(key: str, settings: object) -> None:
    res: TemplateResult = TEMPLATES.get(key).generate(settings)
    det = detect(res.drawing, Project())
    t = settings.thickness  # type: ignore[attr-defined]
    assert det.groups[0].design == pytest.approx(t) and det.groups[0].design_gap == pytest.approx(t)
    assert det.groups[0].name == f"{t:g} mm sheet"
    assert kinds(det.features) == kinds(res.features)
    assert all(f.enabled for f in det.features)
    assert links(det.features) == links(res.features)


def test_ids_follow_contour_order_and_keys_survive_a_move() -> None:
    res = TEMPLATES.get("tab_box").generate(TabBoxSettings(fastening="M3"))
    det = detect(res.drawing, Project())
    moved = Drawing(parts=[Part(p.label, [c.translated((100.0, 50.0)) for c in p.contours]) for p in res.drawing.parts])
    again = detect(moved, Project())
    assert [(f.id, f.key) for f in det.features] == [(f.id, f.key) for f in again.features]
    ids = [f.id for f in det.features]
    assert len(set(ids)) == len(ids)
    # identical parts share keys
    walls = [f for f in det.features if f.kind == "mortise"]
    by_part = Counter(f.key for f in walls)
    assert max(by_part.values()) >= 2


def test_built_in_fit_from_narrower_mortises() -> None:
    res = TEMPLATES.get("tab_box").generate(TabBoxSettings(thickness=3, tabs_per_edge=2))
    parts = []
    for p in res.drawing.parts:
        contours = [p.contours[0]]
        for c in p.contours[1:]:
            x0, y0, x1, y1 = c.bbox()
            contours.append(rect_contour(x0, y0 + 0.075, x1, y1 - 0.075).canonical(ccw=False))
        parts.append(Part(p.label, contours))
    det = detect(Drawing(parts=parts), Project())
    g = det.groups[0]
    assert g.design == pytest.approx(3.0)
    assert g.design_gap == pytest.approx(2.85)
    assert kinds(det.features)["mortise"] == 8
    assert any("0.15 mm narrower" in s for s in det.summary)


def test_two_thicknesses_give_two_groups_each_with_its_own_features() -> None:
    a = TEMPLATES.get("finger_box").generate(FingerBoxSettings(size=Size.of("160x120x80"), thickness=3, finger_count=5))
    b = TEMPLATES.get("finger_box").generate(FingerBoxSettings(size=Size.of("300x240x160"), thickness=6, finger_count=7))
    parts = list(a.drawing.parts)
    for p in b.drawing.parts:
        parts.append(Part("", [c.translated((0.0, 400.0)) for c in p.contours]))
    built, _, _ = build_parts([c for p in parts for c in p.contours[:1]], [])
    det = detect(Drawing(parts=built), Project())
    assert sorted(g.name for g in det.groups) == ["3 mm sheet", "6 mm sheet"]
    for f in det.features:
        part = next(p for p in built if p.label == f.part)
        is_big = part.bbox()[1] >= 400
        assert f.group == ("6 mm sheet" if is_big else "3 mm sheet")
    assert kinds(det.features)["finger_edge"] == 48


def outline(points: list[tuple[float, float]]) -> Contour:
    segs: list[Segment] = [Line(points[i], points[(i + 1) % len(points)]) for i in range(len(points))]
    return Contour(segs).canonical(ccw=True)


def slotted(w: float, h: float, x: float, slot_w: float, depth: float) -> Contour:
    return outline(
        [
            (0, 0),
            (w, 0),
            (w, h),
            (x + slot_w / 2, h),
            (x + slot_w / 2, h - depth),
            (x - slot_w / 2, h - depth),
            (x - slot_w / 2, h),
            (0, h),
        ]
    )


def test_a_slot_in_a_tiny_part_is_off() -> None:
    big = [Part("", [slotted(100, 40, 20 + 15 * i, 3, 20)]) for i in range(1)]
    big = [Part("", [slotted(100, 40, x, 3, 20).translated((0.0, 100.0 * k))]) for k, x in enumerate((20, 40, 60, 80))]
    tiny = Part("", [slotted(7, 20, 3.5, 3, 10).translated((300.0, 0.0))])
    parts, _, _ = build_parts([p.outer for p in [*big, tiny]], [])
    det = detect(Drawing(parts=parts), Project())
    tiny_part = next(p for p in parts if p.bbox()[0] >= 300)
    slots = {f.part: f for f in det.features if f.kind == "slot"}
    assert not slots[tiny_part.label].enabled
    assert sum(f.enabled for f in slots.values()) == 4


def test_typed_design_thickness_gives_one_group() -> None:
    res = TEMPLATES.get("egg_crate").generate(EggCrateSettings())
    project = Project()
    project.detect.design = 3.0
    det = detect(res.drawing, project)
    assert [(g.name, g.design, g.design_gap) for g in det.groups] == [("3 mm sheet", 3.0, 3.0)]


def test_project_groups_keep_their_settings_and_unmatched_ones_are_added() -> None:
    res = TEMPLATES.get("egg_crate").generate(EggCrateSettings())
    project = Project(
        groups=[
            Group(name="3 mm sheet", target=4.0, fit="slip"),
            Group(name="6 mm sheet", design=6.0, design_gap=6.0, target=6.2),
        ]
    )
    det = detect(res.drawing, project)
    g3 = next(g for g in det.groups if g.name == "3 mm sheet")
    assert (g3.design, g3.target, g3.fit) == (3.0, 4.0, "slip")
    assert any(g.name == "6 mm sheet" for g in det.groups)


def test_no_features_still_opens_and_says_so() -> None:
    parts, _, _ = build_parts([rect_contour(0, 0, 100, 50)], [])
    det = detect(Drawing(parts=parts), Project())
    assert det.features == [] and det.groups == []
    assert any("type the design thickness" in s for s in det.summary)


def test_stadium_mortise_round_bottom_slot_and_housing() -> None:
    from slotfit.geom import Arc

    stadium: list[Segment] = [
        Line((30, 10), (50, 10)),
        Arc((50, 10), (50, 13), (50, 11.5), True),
        Line((50, 13), (30, 13)),
        Arc((30, 13), (30, 10), (30, 11.5), True),
    ]
    plate = rect_contour(0, 0, 100, 60)
    round_slot: list[Segment] = [
        Line((0, 100), (100, 100)),
        Line((100, 100), (100, 160)),
        Line((100, 160), (51.5, 160)),
        Line((51.5, 160), (51.5, 140)),
        Arc((51.5, 140), (48.5, 140), (50, 140), False),
        Line((48.5, 140), (48.5, 160)),
        Line((48.5, 160), (0, 160)),
        Line((0, 160), (0, 100)),
    ]
    pocket = rect_contour(60, 30, 80, 33, kind="pocket", depth=4)
    extra = [rect_contour(10, 30 + 5 * k, 25, 33 + 5 * k) for k in range(3)]
    parts, _, _ = build_parts([plate, Contour(stadium), Contour(round_slot), *extra], [pocket])
    det = detect(Drawing(parts=parts), Project())
    got = kinds(det.features)
    assert got["mortise"] == 4 and got["slot"] == 1 and got["housing"] == 1
    stad = next(f for f in det.features if f.kind == "mortise" and f.roles.rigid)
    assert stad.measured.value == pytest.approx(3.0)
    slot = next(f for f in det.features if f.kind == "slot")
    assert slot.roles.rigid  # the round bottom moves with its walls


def test_captive_nut_is_found_with_its_size_and_position_links() -> None:
    res = TEMPLATES.get("tab_box").generate(TabBoxSettings(fastening="M3", tabs_per_edge=2))
    det = detect(res.drawing, Project())
    nuts = [f for f in det.features if f.kind == "captive_nut"]
    assert len(nuts) == 4 and {f.measured.screw for f in nuts} == {"M3"}
    assert all(f.measured.value == pytest.approx(16.0) for f in nuts)
    holes = [f for f in det.features if f.kind == "hole"]
    assert len(holes) == 4 and all(f.position is not None and f.position.k == 1.5 for f in holes)


def test_position_links_are_off_alone_and_on_when_shared() -> None:
    plate = rect_contour(0, 0, 200, 100)
    one = rect_contour(50, 3, 70, 6)
    parts, _, _ = build_parts([plate, one], [])
    det = detect(Drawing(parts=parts), Project(detect={"design": 3.0}))
    (m,) = [f for f in det.features if f.kind == "mortise"]
    assert m.position is not None and (m.position.reference, m.position.k) == ("near", 1.0)
    assert not m.position.on and m.position.confidence == pytest.approx(0.4)
    two = rect_contour(120, 3, 140, 6)
    parts, _, _ = build_parts([plate, one, two], [])
    det = detect(Drawing(parts=parts), Project(detect={"design": 3.0}))
    assert all(f.position is not None and f.position.on for f in det.features if f.kind == "mortise")


def test_unambiguous_cross_lap_slots_are_mates() -> None:
    a = slotted(100, 40, 50, 3, 20)
    b = slotted(80, 40, 30, 3, 20).translated((0.0, 100.0))
    parts, _, _ = build_parts([a, b], [])
    det = detect(Drawing(parts=parts), Project(detect={"design": 3.0}))
    s1, s2 = (f for f in det.features if f.kind == "slot")
    assert s1.mates == [s2.id] and s2.mates == [s1.id]
    assert s1.confidence > 0.9


def test_round_holes_without_a_link_are_not_features() -> None:
    plate = rect_contour(0, 0, 100, 60)
    parts, _, _ = build_parts([plate, Contour(circle_arcs((50, 30), 2, ccw=False))], [])
    det = detect(Drawing(parts=parts), Project(detect={"design": 3.0}))
    assert det.features == []


# --------------------------------------------------------------------------------------------------------------------
# Samples, messiness and hand-drawn


def sample_template(name: str) -> TemplateResult:
    from tests.make_samples import box_sample, egg_crate_sample

    return box_sample() if name.startswith("box") else egg_crate_sample()


@pytest.mark.parametrize("name", ["box-3mm.svg", "egg-crate-3mm.dxf"])
def test_samples_detect_design_3_with_the_template_features(name: str) -> None:
    a = analyse((SAMPLES / name).read_bytes(), name, Project())
    assert a.offers == []
    assert a.groups[0].design == pytest.approx(3.0)
    assert kinds(a.features) == kinds(sample_template(name).features)
    assert all(f.enabled for f in a.features)


CASES = messy_cases()


@pytest.mark.parametrize(("name", "res", "data", "project"), CASES, ids=[c[0] for c in CASES])
def test_messy_files_detect_the_template_features(name: str, res: TemplateResult, data: bytes, project: Project) -> None:
    raw = apply_units(read_file(data, f"{name}.dxf", ImportOptions()), project.units, project.scale)
    det = detect(repair(raw, project).drawing, project)
    want = kinds(res.features)
    if name.startswith("pockets"):  # the holes are pockets now: mortises become housings, round pockets are not features
        want = Counter({("housing" if k == "mortise" else k): v for k, v in want.items() if k != "hole"})
    assert kinds(det.features) == want
    assert all(f.enabled for f in det.features)


@pytest.mark.parametrize("quality", ["rough", "hand_drawn"])
def test_hand_drawn_files_detect_the_same_features(quality: str) -> None:
    res, _, data = hand_drawn(quality)
    project = Project(tolerances=Tolerances.model_validate({"quality": quality}))
    det = detect(repair(read_file(data, "h.dxf", ImportOptions()), project).drawing, project)
    assert kinds(det.features) == kinds(res.features)
    assert det.groups[0].design == pytest.approx(res.thickness, abs=2 * project.tolerances.resolved().straighten_tolerance)
    assert all(f.enabled for f in det.features)
