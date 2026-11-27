"""The unit guess (SPEC §4.1.7). — Unit guess."""

from __future__ import annotations

import io
from typing import Any

import ezdxf
import pytest

from slotfit.cache import SessionCache
from slotfit.geom import Line, Segment
from slotfit.importers import step as step_mod
from slotfit.pipeline import analyse
from slotfit.settings import FingerBoxSettings, Project, Size
from slotfit.templates import TEMPLATES
from tests.fixtures.messy import clean, inches
from tests.fixtures.writers import dxf_bytes, svg_bytes


def unit_offers(a: Any) -> list[Any]:
    return [o for o in a.offers if o.kind == "units"]


def test_inch_numbers_in_a_file_without_units_get_one_inch_offer() -> None:
    res = clean("tray")
    a = analyse(inches(res), "tray-in.dxf", Project())
    (offer,) = unit_offers(a)
    assert offer.choices == ["in"] and "inches" in offer.message and "×25.4" in offer.message
    accepted = analyse(inches(res), "tray-in.dxf", Project(units="in"))
    assert unit_offers(accepted) == [] and accepted.groups[0].design == pytest.approx(3.0)


# A 3 mm design at 96 dpi read as mm would also be plausible at 90 dpi (3.2 ≈ 1/8") and 72 dpi (4.0): the 96-dpi
# fixture uses 8 mm, where only one interpretation fits (DECISIONS.md).
@pytest.mark.parametrize(("dpi", "unit", "t"), [(72.0, "px72", 3.0), (90.0, "px90", 3.0), (96.0, "px96", 8.0)])
def test_svg_numbers_at_72_90_96_dpi_declared_as_mm_get_one_offer(dpi: float, unit: str, t: float) -> None:
    res = TEMPLATES.get("finger_box").generate(FingerBoxSettings(size=Size.of("160x120x80"), thickness=t, finger_count=5))
    data = svg_bytes(res.drawing, unit="px", dpi=dpi, declared="mm")
    a = analyse(data, f"box-{dpi:g}.svg", Project())
    (offer,) = unit_offers(a)
    assert offer.choices == [unit]
    fixed = analyse(data, f"box-{dpi:g}.svg", Project.model_validate({"units": unit}))
    assert fixed.groups[0].design == pytest.approx(t)


def test_a_mm_design_declared_as_inches_is_offered_back_to_mm() -> None:
    res = clean("egg_crate")
    a = analyse(dxf_bytes(res.drawing, units=1), "declared-in.dxf", Project())
    (offer,) = unit_offers(a)
    assert offer.choices == ["mm"] and "÷25.4" in offer.message


def slotted_plate(w: float, h: float, slot_w: float, n: int) -> list[Segment]:
    pts: list[tuple[float, float]] = [(0, 0), (w, 0), (w, h)]
    for k in range(n, 0, -1):
        x = w * k / (n + 1)
        pts += [(x + slot_w / 2, h), (x + slot_w / 2, h - 50), (x - slot_w / 2, h - 50), (x - slot_w / 2, h)]
    pts.append((0, h))
    return [Line(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]


def dxf_of(segs: list[Segment]) -> bytes:
    doc = ezdxf.new("R2010", units=4)
    msp = doc.modelspace()
    for s in segs:
        msp.add_line(s.a, s.b)
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


def test_no_inch_offer_for_a_large_design_with_1mm_slots() -> None:
    a = analyse(dxf_of(slotted_plate(600, 400, 1.0, 6)), "big.dxf", Project())
    assert unit_offers(a) == []
    assert any("1 mm matches no stock thickness" in w for w in a.warnings)


def test_a_thickness_between_3mm_and_an_eighth_inch_gets_no_offer_and_names_both() -> None:
    a = analyse(dxf_of(slotted_plate(300, 200, 3.09, 6)), "between.dxf", Project())
    assert unit_offers(a) == []
    assert a.groups[0].design == pytest.approx(3.09)
    assert any("3 mm or 3.175 mm" in s for s in a.summary)


def test_step_files_are_never_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.test_import_step import plate

    tiny = plate(100 / 25.4, 40 / 25.4, 6 / 25.4)  # a plate drawn in inches but declared in mm

    def fake(*_args: Any) -> list[dict[str, Any]]:
        return [tiny.model_dump()]

    monkeypatch.setattr(step_mod, "TOPOLOGY", fake)
    monkeypatch.setattr(step_mod.StepImporter, "available", lambda self, o: (True, "test"))
    a = analyse(b"ISO-10303-21; inches", "plate.step", Project(), cache=SessionCache())
    assert unit_offers(a) == []
