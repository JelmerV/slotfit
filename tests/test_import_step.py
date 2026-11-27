"""STEP and IGES flat bodies (SPEC §4.1.5). — Formats (STEP/IGES) and the topology pass run once per file."""

from __future__ import annotations

import math
from typing import Any

import pytest

from slotfit.cache import SessionCache
from slotfit.geom import Arc, Line, Segment
from slotfit.importers import ImportFailure, ImportOptions, read_file
from slotfit.importers import step as step_mod
from slotfit.importers.step import BodyRecord, flatten_body, records_to_raw
from slotfit.model import Part
from slotfit.repair import repair
from slotfit.settings import Project, Tolerances
from tests.helpers import max_distance

# --------------------------------------------------------------------------------------------------------------------
# Synthetic records (no OpenCASCADE needed)


def rect_loop(x0: float, y0: float, x1: float, y1: float, z: float, outer: bool) -> dict[str, Any]:
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    edges = [{"kind": "line", "points": [[*pts[k], z], [*pts[(k + 1) % 4], z]]} for k in range(4)]
    return {"outer": outer, "edges": edges}


def circle_loop(cx: float, cy: float, r: float, z: float) -> dict[str, Any]:
    return {
        "outer": False,
        "edges": [
            {
                "kind": "circle",
                "points": [[cx + r, cy, z], [cx + r, cy, z]],
                "centre": [cx, cy, z],
                "radius": r,
                "normal": [0, 0, 1],
                "mid": [cx - r, cy, z],
            }
        ],
    }


def plane(normal: list[float], offset: float, area: float, loops: list[dict[str, Any]]) -> dict[str, Any]:
    return {"type": "plane", "normal": normal, "axis": [0, 0, 0], "offset": offset, "area": area, "loops": loops}


def plate(w: float = 100, h: float = 40, t: float = 6, chamfer: bool = False) -> BodyRecord:
    """A plate w × h × t with a round through hole and a 2 mm pocket from the top."""
    pocket = (60, 10, 80, 30)
    faces = [
        plane([0, 0, 1], t, w * h, [rect_loop(0, 0, w, h, t, True), circle_loop(20, 20, 5, t), rect_loop(*pocket, t, False)]),
        plane([0, 0, -1], 0, w * h, [rect_loop(0, 0, w, h, 0, True), circle_loop(20, 20, 5, 0)]),
        plane([0, 0, 1], t - 2, 400, [rect_loop(*pocket, t - 2, True)]),
        plane([1, 0, 0], w, h * t, [rect_loop(0, 0, 1, 1, 0, True)]),
        plane([-1, 0, 0], 0, h * t, [rect_loop(0, 0, 1, 1, 0, True)]),
        plane([0, 1, 0], h, w * t, [rect_loop(0, 0, 1, 1, 0, True)]),
        plane([0, -1, 0], 0, w * t, [rect_loop(0, 0, 1, 1, 0, True)]),
        {"type": "cylinder", "normal": [0, 0, 0], "axis": [0, 0, 1], "offset": 0, "area": 1, "loops": []},
    ]
    if chamfer:
        faces.append(plane([0, math.sqrt(0.5), math.sqrt(0.5)], 1, 10, [rect_loop(0, 0, 1, 1, 0, True)]))
    return BodyRecord.model_validate({"name": "plate", "faces": faces})


def test_flat_body_from_records() -> None:
    fl = flatten_body(plate(), 0.5, 0.01)
    assert fl.skipped == "" and fl.thickness == 6
    assert fl.segments is not None
    kinds = sorted({(k, d) for _, k, d in fl.segments})
    assert kinds == [("", 0.0), ("pocket", 2.0)]
    arcs = [s for s, k, _ in fl.segments if isinstance(s, Arc)]
    assert len(arcs) == 2 and arcs[0].radius == pytest.approx(5)


def test_not_flat_body_is_listed_with_the_reason() -> None:
    fl = flatten_body(plate(chamfer=True), 0.5, 0.01)
    assert "chamfered" in fl.skipped


def test_layout_turns_long_side_along_x_and_lines_bodies_up() -> None:
    tall = plate(40, 100)
    raw = records_to_raw([plate(), tall], ImportOptions(part_spacing=5.0))
    assert raw.units == "explicit"
    assert [b.thickness for b in raw.bodies] == [6, 6]
    out = repair(raw, Project())
    boxes = sorted(p.bbox() for p in out.drawing.parts)
    assert [round(b[2] - b[0], 6) for b in boxes] == [100, 100]  # both laid with the long side along X
    assert all(b[1] == pytest.approx(0) for b in boxes)
    assert boxes[1][0] - boxes[0][2] == pytest.approx(5.0)


def test_missing_extra_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib.util

    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "OCP" else real(name, *a))
    with pytest.raises(ImportFailure, match="step extra"):
        read_file(b"ISO-10303-21;", "part.step", ImportOptions())


def test_a_crash_in_the_worker_is_an_import_error_naming_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.fixtures.jobs import crashing_topology

    monkeypatch.setattr(step_mod, "TOPOLOGY", crashing_topology)
    monkeypatch.setattr(step_mod.StepImporter, "available", lambda self, o: (True, "test"))
    with pytest.raises(ImportFailure, match=r"part\.step: OpenCASCADE crashed"):
        read_file(b"ISO-10303-21; crash", "part.step", ImportOptions(cache=SessionCache()))


# --------------------------------------------------------------------------------------------------------------------
# Real STEP and IGES files built with OpenCASCADE


@pytest.fixture(scope="module")
def fx() -> Any:
    from tests.fixtures.step import build

    return build()


def normalised(segs: list[Segment], mode: int) -> list[Segment]:
    """Segments mirrored/turned (mode 0: as is, 1: turned 180°, 2: mirrored in X, 3: mirrored in Y) and moved to the
    origin."""
    m = [(1, 0, 0, 1), (-1, 0, 0, -1), (-1, 0, 0, 1), (1, 0, 0, -1)][mode]

    def p(q: tuple[float, float]) -> tuple[float, float]:
        return (m[0] * q[0] + m[1] * q[1], m[2] * q[0] + m[3] * q[1])

    out: list[Segment] = []
    for s in segs:
        if isinstance(s, Line):
            out.append(Line(p(s.a), p(s.b)))
        else:
            det = m[0] * m[3] - m[1] * m[2]
            out.append(Arc(p(s.a), p(s.b), p(s.c), s.ccw if det > 0 else not s.ccw))
    x0 = min(min(s.a[0], s.b[0]) for s in out)
    y0 = min(min(s.a[1], s.b[1]) for s in out)
    return [s.translated((-x0, -y0)) for s in out]


def through(p: Part) -> list[Segment]:
    return [s for c in p.contours if c.kind == "through" for s in c.segs]


def same_part(a: Part, b: Part) -> bool:
    want = normalised(through(b), 0)
    return any(
        max(max_distance(want, got), max_distance(got, want)) <= 0.01 for got in (normalised(through(a), m) for m in range(4))
    )


@pytest.mark.needs_step
@pytest.mark.parametrize("fmt", ["step", "iges"])
def test_step_and_iges_import_flat_bodies_as_the_template_parts(fx: Any, fmt: str) -> None:
    data = fx.step if fmt == "step" else fx.iges
    raw = read_file(data, f"box.{'step' if fmt == 'step' else 'igs'}", ImportOptions(cache=SessionCache()))
    assert len(raw.bodies) == 6
    skipped = [b for b in raw.bodies if b.skipped]
    assert len(skipped) == 1 and "chamfered" in skipped[0].skipped
    assert all(b.thickness == pytest.approx(fx.thickness) for b in raw.bodies if not b.skipped)
    if fmt == "step":
        assert skipped[0].name == "chamfered"
        assert {b.name for b in raw.bodies if not b.skipped} == set(fx.template.names.values())
    out = repair(raw, Project())
    assert len(out.drawing.parts) == 5
    for want in fx.template.drawing.parts:
        assert any(same_part(got, want) for got in out.drawing.parts), fx.template.names[want.label]
    pockets = sorted((c.kind, c.depth) for p in out.drawing.parts for c in p.contours if c.kind != "through")
    assert pockets == [("pocket", 1.5), ("pocket", 1.5), ("pocket", 1.5), ("pocket_back", 1.0)]
    assert any("turned over" in w for w in raw.warnings)


@pytest.mark.needs_step
def test_the_topology_pass_runs_once_per_file(fx: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    real = step_mod.TOPOLOGY

    def counting(*args: Any) -> Any:
        calls.append("pass")
        return real(*args)

    monkeypatch.setattr(step_mod, "TOPOLOGY", counting)
    session = SessionCache()
    raw = read_file(fx.step, "box.step", ImportOptions(cache=session))
    assert calls == ["pass"]
    for quality in ("rough", "precise"):
        repair(
            raw,
            Project(
                tolerances=Tolerances.model_validate({"quality": quality, "cluster_bandwidth": 0.3, "match_tolerance": 0.4})
            ),
        )
    read_file(fx.step, "box.step", ImportOptions(cache=session, flat_angle=1.0, part_spacing=12.0))
    read_file(fx.step, "again.step", ImportOptions(cache=session))  # re-opening the same bytes
    assert calls == ["pass"]
    read_file(fx.step, "box.step", ImportOptions(cache=session, curve_tolerance=0.02))
    assert calls == ["pass", "pass"]


@pytest.mark.needs_step
def test_progress_is_reported_per_body(fx: Any) -> None:
    seen: list[str] = []
    read_file(fx.step, "box.step", ImportOptions(cache=SessionCache(), progress=seen.append))
    assert seen[-1] == "reading STEP: body 6 of 6"
    assert len(seen) == 6
