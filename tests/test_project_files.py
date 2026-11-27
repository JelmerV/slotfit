"""Project files (SPEC §11.1, §5.5, §5.6): save and load, overrides, manual tags and corner overrides by key. —
Project files."""

from __future__ import annotations

import hashlib
from pathlib import Path

from slotfit.cli import main
from slotfit.corners import concave_corners, corner_key
from slotfit.detect.manual import edge_key
from slotfit.exporters import PRESETS, write
from slotfit.geom import Line
from slotfit.model import Drawing
from slotfit.pipeline import Analysis, Result, analyse, apply
from slotfit.settings import CornerOverride, FeatureOverride, ManualFeature, Project, dump_project, load_project
from tests.test_check import drawing, poly, rect

DESIGN = 12.0


def plate(dx: float = 0.0, dy: float = 0.0) -> Drawing:
    """A plate with a 12 mm slot from the top, a 12 × 40 mm mortise, and a 20 × 8 mm notch in the bottom edge (not a
    feature for a 12 mm design: detection leaves it, a manual tag makes it one)."""
    pts = [(0, 0), (40, 0), (40, 8), (60, 8), (60, 0), (140, 0), (140, 60), (56, 60), (56, 30), (44, 30), (44, 60), (0, 60)]
    contours = [poly(pts), rect(90, 10, 102, 50)]
    return drawing(*[c.translated((dx, dy)) for c in contours])


def file_of(d: Drawing) -> bytes:
    return write(d, "dxf", PRESETS["simple"])


def notch_edges(a: Analysis) -> list[str]:
    part = a.drawing.parts[0]
    x0, y0, _, _ = part.bbox()
    box = part.bbox()
    outer = part.outer.segs
    bottom = next(s for s in outer if isinstance(s, Line) and abs(s.a[1] - (y0 + 8)) < 1e-9 and abs(s.b[1] - (y0 + 8)) < 1e-9)
    edge = next(s for s in outer if isinstance(s, Line) and s.a[1] == y0 and s.b[1] == y0 and s.b[0] - x0 == 40.0)
    return [edge_key(box, bottom), edge_key(box, edge)]


def slot_corners(a: Analysis) -> list[str]:
    slot = next(f for f in a.features if f.kind == "slot")
    part = a.drawing.part(slot.part)
    c = part.contours[slot.contour]
    return [corner_key(part.bbox(), c.segs[k].b) for k in concave_corners(c) if k in slot.roles.own()]


def project_for(a: Analysis) -> Project:
    mortise = next(f for f in a.features if f.kind == "mortise")
    return Project.model_validate(
        {
            "groups": [{"name": a.groups[0].name, "target": 15.0}],
            "machine": {"process": "router", "tool_diameter": 6.0},
            "features": [FeatureOverride(key=mortise.key, enabled=False).model_dump()],
            "manual": [ManualFeature(kind="notch", edges=notch_edges(a)).model_dump()],
            "corners": [CornerOverride(key=slot_corners(a)[0], mode="none").model_dump()],
        }
    )


def summary(r: Result) -> dict[str, object]:
    kinds = sorted((f.kind, f.source, f.enabled) for f in r.features)
    slot = next(f for f in r.features if f.kind == "slot")
    reliefs = sorted(ap.feature for _, ap in r.reliefs)
    notch = next(f for f in r.features if f.kind == "notch")
    after = r.after[notch.id]
    return {
        "kinds": kinds,
        "slot reliefs": reliefs.count(slot.id),
        "notch depth": round(after.value, 9),  # type: ignore[attr-defined]
        "mortise": [r.after[f.id].status for f in r.features if f.kind == "mortise"],  # type: ignore[attr-defined]
        "problems": sorted(p.code for p in r.problems),
    }


def test_overrides_manual_tags_and_corner_overrides_apply_by_key_after_a_move() -> None:
    a = analyse(file_of(plate()), "plate.dxf", Project(detect={"design": DESIGN}))
    assert sorted(f.kind for f in a.features) == ["mortise", "slot"]
    project = project_for(a)
    first = apply(analyse(file_of(plate()), "plate.dxf", _with_design(project)), project)
    s = summary(first)
    assert s["kinds"] == [("mortise", "detected", False), ("notch", "manual", True), ("slot", "detected", True)]
    assert s["slot reliefs"] == 1  # the other corner was marked non-mating (mode: none)
    assert s["notch depth"] == 15.0  # the manual notch is adjusted like a detected one
    assert s["mortise"] == ["skipped"]  # switched off by its key
    moved = apply(analyse(file_of(plate(100.0, 50.0)), "plate.dxf", _with_design(project)), project)
    assert summary(moved) == s


def _with_design(p: Project) -> Project:
    q = p.model_copy(deep=True)
    q.detect.design = DESIGN
    return q


def test_keys_that_no_longer_match_are_reported() -> None:
    a = analyse(file_of(plate()), "plate.dxf", Project(detect={"design": DESIGN}))
    p = _with_design(project_for(a))
    p.features.append(FeatureOverride(key="deadbeef", enabled=False))
    p.manual.append(ManualFeature(kind="slot", edges=["00000000", "11111111"]))
    p.corners.append(CornerOverride(key="cafebabe", mode="fillet"))
    r = apply(analyse(file_of(plate()), "plate.dxf", p), p)
    codes = {x.code for x in r.problems if x.severity == "warning"}
    assert {"override_unmatched", "manual_unmatched", "corner_unmatched"} <= codes
    messages = " ".join(x.message for x in r.problems)
    assert "deadbeef" in messages and "cafebabe" in messages and "00000000" in messages


def test_a_saved_project_loads_back_equal() -> None:
    a = analyse(file_of(plate()), "plate.dxf", Project(detect={"design": DESIGN}))
    p = _with_design(project_for(a))
    p.source.file = "plate.dxf"
    p.source.sha256 = hashlib.sha256(file_of(plate())).hexdigest()
    text = dump_project(p)
    assert text.startswith("slotfit: 1\n")
    assert load_project(text, "plate.slotfit.yaml") == p


def test_another_source_file_warns(tmp_path: Path) -> None:
    data = file_of(plate())
    p = Project(detect={"design": DESIGN})
    p.source.file, p.source.sha256 = "plate.dxf", hashlib.sha256(data).hexdigest()
    assert "source_changed" not in {x.code for x in analyse(data, "plate.dxf", p).problems}
    other = file_of(plate(1.0, 0.0))
    warn = next(x for x in analyse(other, "plate.dxf", p).problems if x.code == "source_changed")
    assert warn.severity == "warning" and "matched by key" in warn.message
    # through the command line: fit writes the file's sha256, a later fit of another file warns
    src = tmp_path / "plate.dxf"
    src.write_bytes(data)
    out = tmp_path / "out"
    assert main(["fit", str(src), "--design", "12", "-o", str(out)]) == 0
    saved = load_project((out / "plate.slotfit.yaml").read_text(), "plate.slotfit.yaml")
    assert saved.source.sha256 == hashlib.sha256(data).hexdigest() and saved.source.file == "plate.dxf"
    src.write_bytes(other)
    assert main(["fit", str(src), "--project", str(out / "plate.slotfit.yaml"), "-o", str(tmp_path / "o2")]) == 0
    assert "saved for another file" in (tmp_path / "o2" / "plate-12mm.report.md").read_text()


def test_a_file_without_the_format_key_exits_2(tmp_path: Path) -> None:
    src = tmp_path / "plate.dxf"
    src.write_bytes(file_of(plate()))
    for text in ("machine: {process: router}\n", "slotfit: 2\nmachine: {process: router}\n"):
        proj = tmp_path / "p.slotfit.yaml"
        proj.write_text(text)
        assert main(["fit", str(src), "--project", str(proj), "-o", str(tmp_path / "out")]) == 2
        assert main(["inspect", str(src), "--project", str(proj), "-o", str(tmp_path)]) == 2


def test_a_manual_slot_replaces_what_detection_made_of_its_edges() -> None:
    # retag: the detected slot's two walls tagged as a slot by hand keep one feature, now manual
    a = analyse(file_of(plate()), "plate.dxf", Project(detect={"design": DESIGN}))
    slot = next(f for f in a.features if f.kind == "slot")
    part = a.drawing.part(slot.part)
    c = part.contours[slot.contour]
    keys = [edge_key(part.bbox(), c.segs[k]) for k in slot.roles.walls]
    p = Project(detect={"design": DESIGN}, manual=[ManualFeature(kind="slot", edges=keys)])
    b = analyse(file_of(plate()), "plate.dxf", p)
    slots = [f for f in b.features if f.kind == "slot"]
    assert len(slots) == 1 and slots[0].source == "manual" and slots[0].confidence == 1.0
    assert slots[0].measured.value == DESIGN and slots[0].roles.walls == slot.roles.walls
    assert slots[0].roles.bottom == slot.roles.bottom
    wrong = Project(detect={"design": DESIGN}, manual=[ManualFeature(kind="mortise", edges=keys)])
    bad = analyse(file_of(plate()), "plate.dxf", wrong)
    assert any(x.code == "manual_invalid" for x in bad.problems)
