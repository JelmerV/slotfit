"""Joints adjust together or roll back together (SPEC §6.8). — Joints."""

from __future__ import annotations

from pathlib import Path

import pytest

from slotfit.cli import main
from slotfit.exporters import PRESETS, write
from slotfit.geom import Contour, Line, Segment
from slotfit.model import Drawing
from slotfit.parts import build_parts
from slotfit.pipeline import analyse, apply
from slotfit.settings import EggCrateSettings, FeatureOverride, Group, Machine, Project, Size, dump_project
from slotfit.templates import TEMPLATES
from tests.helpers import assert_same_segments


def crate_bytes() -> bytes:
    """An egg-crate 23.3 mm long with one cell along L, overhang 10, t = 3: each strip along L has two slots 0.3 mm
    apart."""
    s = EggCrateSettings(size=Size.of("23.3x100x40"), thickness=3.0, cells_l=1, cells_w=2, overhang=10.0)
    return write(TEMPLATES.get("egg_crate").generate(s).drawing, "dxf", PRESETS["simple"])


def linked_project(a: object) -> Project:
    from slotfit.pipeline import Analysis

    assert isinstance(a, Analysis)
    strips = {p.label: p for p in a.drawing.parts}
    long_slots = [f for f in a.features if f.kind == "slot" and strips[f.part].bbox()[2] - strips[f.part].bbox()[0] < 30]
    cross = [f for f in a.features if f.kind == "slot" and f not in long_slots]
    assert long_slots and cross
    overrides = []
    for key in sorted({f.key for f in long_slots}):
        overrides.append(FeatureOverride(key=key, mate=cross[0].key))
    return Project(groups=[Group(name=a.groups[0].name, target=4.0)], machine=Machine(process="none"), features=overrides)


def test_a_joint_that_cannot_be_refitted_keeps_its_geometry_and_is_an_error(tmp_path: Path) -> None:
    data = crate_bytes()
    a = analyse(data, "crate.dxf", Project())
    assert a.groups[0].design == pytest.approx(3.0)
    project = linked_project(a)
    result = apply(a, project)
    rolled = [p for p in result.problems if p.code == "rolled_back"]
    assert rolled and all(p.severity == "error" for p in rolled)
    assert result.errors
    linked = {f.id for f in result.features if f.mates}
    listed = {fid for p in rolled for fid in p.features}
    assert linked <= listed  # every feature of the rolled-back joints is listed
    assert "kept their 3 mm geometry" in rolled[0].message and "will not fit 4 mm sheet" in rolled[0].message
    by_label = {p.label: p for p in a.drawing.parts}
    for part in result.drawing.parts:
        fids = [f for f in result.features if f.part == part.label and f.kind == "slot"]
        if all(f.id in listed for f in fids):
            assert_same_segments(by_label[part.label].outer.segs, part.outer.segs, 1e-9)
    # through the command line: the files are written and fit exits 1
    src = tmp_path / "crate.dxf"
    src.write_bytes(data)
    proj = tmp_path / "crate.slotfit.yaml"
    proj.write_text(dump_project(project))
    out = tmp_path / "out"
    assert main(["fit", str(src), "--project", str(proj), "--thickness", "4", "-o", str(out)]) == 1
    assert (out / "crate-4mm.dxf").exists()
    assert "This result has errors" in (out / "crate-4mm.report.md").read_text()
    assert main(["fit", str(src), "--project", str(proj), "--thickness", "4", "--force", "-o", str(out)]) == 0


def cross_lap() -> Drawing:
    def slotted(w: float, h: float, x: float) -> Contour:
        pts = [(0, 0), (w, 0), (w, h), (x + 1.5, h), (x + 1.5, h - 20), (x - 1.5, h - 20), (x - 1.5, h), (0, h)]
        segs: list[Segment] = [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
        return Contour(segs).canonical(ccw=True)

    parts, _, _ = build_parts([slotted(100, 40, 50), slotted(80, 40, 30).translated((0.0, 100.0))], [])
    return Drawing(parts=parts)


def slot_width(result: object, fid: str) -> float:
    from slotfit.detect.shape import line_distance
    from slotfit.pipeline import Result

    assert isinstance(result, Result)
    f = next(x for x in result.features if x.id == fid)
    c = result.drawing.part(f.part).contours[f.contour]
    return line_distance(c.segs[f.roles.walls[0]], c.segs[f.roles.walls[1]])


def test_switching_off_one_feature_keeps_its_mate_with_a_warning() -> None:
    from slotfit.exporters import write as w

    data = w(cross_lap(), "dxf", PRESETS["simple"])
    a = analyse(data, "lap.dxf", Project(detect={"design": 3.0}))
    s1, s2 = (f for f in a.features if f.kind == "slot")
    assert s1.mates == [s2.id]
    base = {"groups": [{"name": a.groups[0].name, "target": 4.0}], "machine": {"process": "none"}}
    off = Project.model_validate({**base, "features": [{"key": s1.key, "enabled": False}]})
    result = apply(a, off)
    assert slot_width(result, s2.id) == pytest.approx(3.0)
    assert slot_width(result, s1.id) == pytest.approx(3.0)
    warn = [p for p in result.problems if p.code == "skipped"]
    assert warn and warn[0].severity == "warning" and set(warn[0].features) == {s1.id, s2.id}
    alone = Project.model_validate({**base, "features": [{"key": s1.key, "enabled": False, "mate": "none"}]})
    result = apply(a, alone)
    assert slot_width(result, s2.id) == pytest.approx(4.05)  # snug for process none: +0.05
    assert slot_width(result, s1.id) == pytest.approx(3.0)
    assert any(p.code == "no_mate" and p.feature == s1.id for p in result.problems)


def test_every_template_feature_has_its_mates() -> None:
    for key in ("finger_box", "tray", "egg_crate", "tab_box"):
        t = TEMPLATES.get(key)
        res = t.generate(t.Settings())
        assert all(f.mates for f in res.features), key
