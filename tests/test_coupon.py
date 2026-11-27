"""The test coupon (SPEC §7.7) and `slotfit coupon`. — coupon golden files."""

from __future__ import annotations

import itertools
from pathlib import Path

import pytest

from slotfit.cli import main
from slotfit.coupon import coupon
from slotfit.detect.shape import line_distance
from slotfit.exporters import resolve_preset, write
from slotfit.geom import Arc, Line
from slotfit.settings import ExportSettings, Machine
from tests.test_exporters import golden

CASES = [
    ("coupon-laser-3", 3.0, {"process": "laser"}, "svg"),
    ("coupon-laser-3", 3.0, {"process": "laser"}, "dxf"),
    ("coupon-router-6", 6.0, {"process": "router", "tool_diameter": 3.0}, "svg"),
    ("coupon-router-6", 6.0, {"process": "router", "tool_diameter": 3.0}, "dxf"),
]


@pytest.mark.parametrize(("name", "t", "machine", "fmt"), CASES)
def test_coupon_golden_files(name: str, t: float, machine: dict[str, object], fmt: str) -> None:
    m = Machine.model_validate(machine)
    drawing, _ = coupon(t, m)
    golden(f"{name}.{fmt}", write(drawing, fmt, resolve_preset(ExportSettings(), m.process)))


def test_the_comb_has_exact_widths_at_the_pitch() -> None:
    t = 5.0
    drawing, problems = coupon(t, Machine(process="laser"))
    assert not problems and len(drawing.parts) == 2  # comb and test strip; no router strip for a laser
    comb, strip = drawing.parts
    pitch = max(12.0, 3 * t)
    x0, y0, x1, y1 = comb.bbox()
    assert (x1 - x0, y1 - y0) == pytest.approx((12 * pitch, 40.0))
    segs = comb.outer.segs
    walls = [s for s in segs if isinstance(s, Line) and abs(s.a[0] - s.b[0]) < 1e-12 and abs(s.length - 15) < 1e-9]
    assert len(walls) == 22
    pairs = sorted(zip(walls[1::2], walls[::2], strict=True), key=lambda p: p[0].a[0])
    widths = [round(line_distance(a, b), 9) for a, b in pairs]
    assert widths == [round(t - 0.10 + 0.05 * i, 9) for i in range(11)]
    centres = [(a.a[0] + b.a[0]) / 2 for a, b in pairs]
    assert centres == pytest.approx([x0 + pitch * (i + 1) for i in range(11)])
    sx0, sy0, sx1, sy1 = strip.bbox()
    assert (sx1 - sx0, sy1 - sy0) == pytest.approx((20.0, 80.0)) and sx0 == pytest.approx(x1 + 5.0)
    labels = drawing.passthrough[0]
    assert labels.kind == "engrave" and labels.segs
    assert max(s.bbox()[3] for s in labels.segs) <= 40 - 15  # labels below the slots


def test_the_router_strip_has_five_allowances_and_a_blind_housing() -> None:
    t = 6.0
    drawing, _ = coupon(t, Machine(process="router", tool_diameter=3.0))
    assert len(drawing.parts) == 3
    strip = drawing.parts[2]
    holes = [c for c in strip.contours[1:] if c.kind == "through"]
    pockets = [c for c in strip.contours[1:] if c.kind == "pocket"]
    assert len(holes) == 5 and len(pockets) == 1 and pockets[0].depth == pytest.approx(t / 2)
    for c in holes + pockets:
        x0, y0, x1, y1 = c.bbox()
        assert x1 - x0 >= t + 0.1 - 1e-9 and y1 - y0 >= 20 - 1e-9  # reliefs only add
    centres = sorted((c.bbox()[0] + c.bbox()[2]) / 2 for c in holes + pockets)
    assert [b - a for a, b in itertools.pairwise(centres)] == pytest.approx([30.0] * 5)
    # the larger the allowance, the smaller the relief: compare how far the T-bones reach beyond the 20 mm length
    reach = [c.bbox()[3] - c.bbox()[1] - 20 for c in sorted(holes, key=lambda c: c.bbox()[0])]
    assert all(a > b for a, b in itertools.pairwise(reach))
    assert all(any(isinstance(s, Arc) for s in c.segs) for c in holes + pockets)


def test_slotfit_coupon_command(tmp_path: Path) -> None:
    out = tmp_path / "coupon.svg"
    assert main(["coupon", "--thickness", "4", "--process", "router", "--tool", "6", "-o", str(out)]) == 0
    assert out.read_bytes().startswith(b"<?xml")
    dxf = tmp_path / "c.dxf"
    assert main(["coupon", "--thickness", "3", "-o", str(dxf)]) == 0
    assert b"SECTION" in dxf.read_bytes()[:200]
    again = tmp_path / "c2.dxf"
    assert main(["coupon", "--thickness", "3", "-o", str(again)]) == 0
    assert again.read_bytes() == dxf.read_bytes()
    assert main(["coupon", "-o", str(out)]) == 2  # --thickness is required
    assert main(["coupon", "--thickness", "0", "-o", str(out)]) == 2
    assert main(["coupon", "--thickness", "3", "--tool", "-1", "-o", str(out)]) == 2
