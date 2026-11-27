"""PDF/AI (SPEC §4.1.3) and LightBurn (§4.1.4) import. — Formats (PDF, LightBurn)."""

from __future__ import annotations

import pytest

from slotfit.geom import Arc
from slotfit.importers import ImportFailure, ImportOptions, find_importer, read_file
from slotfit.repair import repair
from slotfit.settings import Project, TabBoxSettings
from slotfit.templates import TEMPLATES
from tests.fixtures import hostile
from tests.fixtures.writers import lightburn_bytes, pdf_bytes
from tests.helpers import assert_same_geometry, assert_same_segments, drawing_segments

OPTS = ImportOptions()
KEYS = ["finger_box", "tray", "egg_crate", "tab_box"]


def template(key: str):  # type: ignore[no-untyped-def]
    t = TEMPLATES.get(key)
    return t.generate(TabBoxSettings(fastening="M3") if key == "tab_box" else t.Settings())


@pytest.mark.parametrize("key", KEYS)
def test_pdf_imports_template_parts_to_the_same_geometry(key: str) -> None:
    res = template(key)
    raw = read_file(pdf_bytes(res.drawing), f"{key}.pdf", OPTS)
    cut = [r.seg for r in raw.segments if r.kind_hint == ""]
    assert_same_geometry(drawing_segments(res.drawing), cut, 0.01)
    assert {r.layer for r in raw.segments} == {"Cut"}  # from the optional content group
    assert raw.counts["text items not imported"] == 1


def test_pdf_repairs_to_the_template_with_true_arcs() -> None:
    res = template("tab_box")
    out = repair(read_file(pdf_bytes(res.drawing), "t.pdf", OPTS), Project())
    assert len(out.drawing.parts) == len(res.drawing.parts)
    holes = [c for p in out.drawing.parts for c in p.contours[1:] if all(isinstance(s, Arc) for s in c.segs)]
    assert len(holes) == 4
    assert_same_geometry(drawing_segments(res.drawing), drawing_segments(out.drawing), 0.01)


def test_pdf_pages_and_page_choice() -> None:
    res = template("egg_crate")
    data = pdf_bytes(res.drawing, pages=3)
    raw = read_file(data, "multi.pdf", OPTS)
    assert raw.pages == 3 and any("3 pages" in w for w in raw.warnings)
    second = read_file(data, "multi.pdf", ImportOptions(page=2))
    assert len(second.segments) == 1
    with pytest.raises(ImportFailure, match="page 4 does not exist"):
        read_file(data, "multi.pdf", ImportOptions(page=4))


def test_pdf_layer_falls_back_to_the_stroke_colour() -> None:
    res = template("egg_crate")
    data = pdf_bytes(res.drawing).replace(b"/OC /oc1 BDC", b"").replace(b"EMC BT", b"BT")
    raw = read_file(data, "colour.pdf", OPTS)
    assert {r.layer for r in raw.segments} == {"#ff0000"}


def test_pdf_based_ai_is_read_as_pdf() -> None:
    res = template("egg_crate")
    data = pdf_bytes(res.drawing)
    assert find_importer("design.ai", data, OPTS).key == "pdf"
    assert read_file(data, "design.ai", OPTS).segments


def test_pdf_unreadable() -> None:
    with pytest.raises(ImportFailure, match=r"bad\.pdf"):
        read_file(b"%PDF-1.4 garbage", "bad.pdf", OPTS)


@pytest.mark.parametrize("key", KEYS)
def test_lightburn_imports_template_parts_to_the_same_geometry(key: str) -> None:
    res = template(key)
    raw = read_file(lightburn_bytes(res.drawing), f"{key}.lbrn2", OPTS)
    cut = [r.seg for r in raw.segments if r.kind_hint == ""]
    assert_same_geometry(drawing_segments(res.drawing), cut, 0.01)
    assert {r.layer for r in raw.segments if r.kind_hint == ""} == {"C00"}
    assert {(r.layer, r.colour) for r in raw.segments if r.kind_hint == "engrave"} == {("C01", "#0000ff")}  # a Scan layer
    assert raw.counts["text shapes not imported"] == 1


def test_lightburn_repairs_to_the_template() -> None:
    res = template("finger_box")
    out = repair(read_file(lightburn_bytes(res.drawing), "box.lbrn2", OPTS), Project())
    assert_same_segments(drawing_segments(res.drawing), drawing_segments(out.drawing), 0.01)


def test_lightburn_rounded_rect_ellipse_and_old_vertex_elements() -> None:
    data = b"""<?xml version="1.0"?>
<LightBurnProject AppVersion="0.9" FormatVersion="0">
  <CutSetting type="Cut"><index Value="3"/><name Value="C03"/></CutSetting>
  <Shape Type="Rect" CutIndex="3" W="20" H="10" Cr="2"><XForm>1 0 0 1 50 50</XForm></Shape>
  <Shape Type="Ellipse" CutIndex="3" Rx="4" Ry="4"><XForm>1 0 0 1 10 10</XForm></Shape>
  <Shape Type="Path" CutIndex="3"><XForm>1 0 0 1 0 0</XForm>
    <VertList><V vx="0" vy="0"/><V vx="5" vy="0"/><V vx="5" vy="5"/></VertList>
    <PrimList><P T="L" p0="0" p1="1"/><P T="L" p0="1" p1="2"/><P T="L" p0="2" p1="0"/></PrimList></Shape>
</LightBurnProject>"""
    raw = read_file(data, "old.lbrn", OPTS)
    arcs = [r.seg for r in raw.segments if isinstance(r.seg, Arc)]
    assert len(arcs) == 6  # four rounded corners and two half circles
    assert {r.layer for r in raw.segments} == {"C03"}
    assert sum(1 for r in raw.segments if r.entity == "Shape") == len(raw.segments)
    xs = sorted({round(p, 6) for r in raw.segments for p in (r.seg.a[0], r.seg.b[0])})
    assert xs[0] == 0 and xs[-1] == 60


def test_lightburn_entity_bomb_is_refused() -> None:
    with pytest.raises(ImportFailure, match="declares XML entities"):
        read_file(hostile.lightburn_bomb(), "bomb.lbrn2", OPTS)
