"""DXF import (SPEC §4.1.1), layer rules and depth layers (§4.1.7). — Formats (DXF)."""

from __future__ import annotations

import io
import math

import ezdxf
import pytest

from slotfit.geom import Arc, Line
from slotfit.importers import ImportFailure, ImportOptions, apply_units, find_importer, read_file
from slotfit.importers.base import RawSegment
from slotfit.importers.layers import classify, pocket_depth
from slotfit.settings import LayerRule, TabBoxSettings
from slotfit.templates import TEMPLATES
from tests.fixtures.writers import dxf_bytes
from tests.helpers import assert_same_segments, drawing_segments

OPTS = ImportOptions()


def doc_bytes(doc: ezdxf.document.Drawing) -> bytes:
    stream = io.StringIO()
    doc.write(stream)
    return stream.getvalue().encode()


@pytest.mark.parametrize("key", ["finger_box", "tray", "egg_crate", "tab_box"])
def test_template_parts_import_to_the_same_geometry(key: str) -> None:
    template = TEMPLATES.get(key)
    settings = TabBoxSettings(fastening="M3") if key == "tab_box" else template.Settings()
    res = template.generate(settings)
    raw = read_file(dxf_bytes(res.drawing), f"{key}.dxf", OPTS)
    assert raw.units == "mm" and not raw.unitless
    assert_same_segments(drawing_segments(res.drawing), [r.seg for r in raw.segments], 0.01)


def test_inches_are_converted() -> None:
    res = TEMPLATES.get("egg_crate").generate(TEMPLATES.get("egg_crate").Settings())
    raw = read_file(dxf_bytes(res.drawing, units=1, scale=25.4), "inch.dxf", OPTS)
    assert raw.units == "in"
    assert_same_segments(drawing_segments(res.drawing), [r.seg for r in raw.segments], 0.01)


def test_unitless_is_read_as_mm_and_marked() -> None:
    res = TEMPLATES.get("egg_crate").generate(TEMPLATES.get("egg_crate").Settings())
    raw = read_file(dxf_bytes(res.drawing, units=0), "nounits.dxf", OPTS)
    assert raw.units == "mm" and raw.unitless


def test_unsupported_unit_is_an_error_naming_it() -> None:
    doc = ezdxf.new("R2010", units=3)
    with pytest.raises(ImportFailure, match=r"bad\.dxf: \$INSUNITS: unsupported unit miles"):
        read_file(doc_bytes(doc), "bad.dxf", OPTS)


def test_unit_choice_rescales() -> None:
    doc = ezdxf.new("R2010", units=4)
    doc.header["$INSUNITS"] = 4
    doc.modelspace().add_line((0, 0), (10, 0))
    raw = read_file(doc_bytes(doc), "a.dxf", OPTS)
    inch = apply_units(raw, "in", 1.0)
    assert inch.segments[0].seg == Line((0, 0), (254.0, 0))
    scaled = apply_units(raw, "scale", 0.5)
    assert scaled.segments[0].seg == Line((0, 0), (5.0, 0))


def test_blocks_nested_rotated_and_mirrored() -> None:
    doc = ezdxf.new("R2010", units=4)
    inner = doc.blocks.new("INNER")
    inner.add_arc((0, 0), 5, 0, 90)
    outer = doc.blocks.new("OUTER")
    outer.add_line((0, 0), (10, 0))
    outer.add_blockref("INNER", (20, 0))
    msp = doc.modelspace()
    msp.add_blockref("OUTER", (100, 100))
    msp.add_blockref("OUTER", (0, 0), dxfattribs={"xscale": -1})
    msp.add_blockref("OUTER", (0, 50), dxfattribs={"rotation": 90})
    raw = read_file(doc_bytes(doc), "blocks.dxf", OPTS)
    segs = [r.seg for r in raw.segments]
    assert Line((100, 100), (110, 100)) in segs
    arcs = [s for s in segs if isinstance(s, Arc)]
    assert len(arcs) == 3
    plain = next(a for a in arcs if a.c == pytest.approx((120, 100)))
    assert plain.ccw and plain.a == pytest.approx((125, 100)) and plain.b == pytest.approx((120, 105))
    mirrored = next(a for a in arcs if a.c == pytest.approx((-20, 0)))
    assert not mirrored.ccw  # a mirrored insert flips the arc direction
    assert mirrored.a == pytest.approx((-25, 0)) and mirrored.b == pytest.approx((-20, 5))
    rotated = next(a for a in arcs if a.c == pytest.approx((0, 70)))
    assert rotated.ccw and rotated.a == pytest.approx((0, 75))


def test_lwpolyline_bulges_and_closed_polyline() -> None:
    doc = ezdxf.new("R2010", units=4)
    doc.modelspace().add_lwpolyline([(0, 0, 0), (10, 0, 1), (10, 10, 0), (0, 10, 0)], format="xyb", close=True)
    raw = read_file(doc_bytes(doc), "poly.dxf", OPTS)
    segs = [r.seg for r in raw.segments]
    assert len(segs) == 4
    arc = segs[1]
    assert isinstance(arc, Arc) and arc.ccw and arc.c == pytest.approx((10, 5))
    assert segs[3] == Line((0, 10), (0, 0))


def test_spline_and_ellipse_are_flattened_within_tolerance() -> None:
    doc = ezdxf.new("R2010", units=4)
    msp = doc.modelspace()
    msp.add_spline([(0, 0), (10, 10), (20, 0), (30, 10)])
    msp.add_ellipse((50, 0), major_axis=(10, 0), ratio=1.0)
    raw = read_file(doc_bytes(doc), "curves.dxf", ImportOptions(curve_tolerance=0.01))
    assert all(isinstance(r.seg, Line) and r.curve for r in raw.segments)
    ellipse = [r.seg for r in raw.segments if r.entity.startswith("ELLIPSE")]
    assert len(ellipse) > 20
    for s in ellipse:
        assert math.dist(s.a, (50, 0)) == pytest.approx(10, abs=1e-9)
        mid = ((s.a[0] + s.b[0]) / 2, (s.a[1] + s.b[1]) / 2)
        assert 10 - math.dist(mid, (50, 0)) <= 0.01 + 1e-9
    assert ellipse[0].a == pytest.approx(ellipse[-1].b)


def test_passthrough_entities_and_ignored_points() -> None:
    doc = ezdxf.new("R2010", units=4)
    msp = doc.modelspace()
    msp.add_text("Hello", height=5, dxfattribs={"layer": "NOTES", "insert": (1, 2)})
    msp.add_mtext("Multi line", dxfattribs={"layer": "NOTES", "insert": (5, 5), "char_height": 3})
    msp.add_point((3, 3))
    hatch = msp.add_hatch()
    hatch.paths.add_polyline_path([(0, 0), (5, 0), (5, 5)], is_closed=True)
    msp.add_line((0, 0), (1, 0))
    raw = read_file(doc_bytes(doc), "pass.dxf", OPTS)
    assert len(raw.segments) == 1
    kinds = sorted(p.kind for p in raw.passthrough)
    assert kinds == ["entity", "text", "text"]
    text = next(p for p in raw.passthrough if p.dxftype == "TEXT")
    assert (text.text, text.position, text.height, text.layer) == ("Hello", (1, 2), 5, "NOTES")
    assert next(p for p in raw.passthrough if p.dxftype == "HATCH").segs


def test_paper_space_is_ignored_with_a_warning() -> None:
    doc = ezdxf.new("R2010", units=4)
    doc.modelspace().add_line((0, 0), (1, 0))
    doc.paperspace().add_line((0, 0), (5, 5))
    raw = read_file(doc_bytes(doc), "paper.dxf", OPTS)
    assert len(raw.segments) == 1
    assert any("paper-space" in w for w in raw.warnings)


def test_external_reference_is_not_followed() -> None:
    doc = ezdxf.new("R2010", units=4)
    doc.add_xref_def("other.dxf", "XR")
    doc.modelspace().add_blockref("XR", (0, 0))
    doc.modelspace().add_line((0, 0), (1, 0))
    raw = read_file(doc_bytes(doc), "xref.dxf", OPTS)
    assert len(raw.segments) == 1
    assert raw.counts["external references ignored"] == 1


def test_colours_true_colour_aci_and_bylayer() -> None:
    doc = ezdxf.new("R2010", units=4)
    doc.layers.add("BLUE", color=5)
    msp = doc.modelspace()
    msp.add_line((0, 0), (1, 0), dxfattribs={"layer": "BLUE"})
    msp.add_line((0, 1), (1, 1), dxfattribs={"color": 3})
    line = msp.add_line((0, 2), (1, 2))
    line.dxf.true_color = ezdxf.rgb2int((0, 255, 0))
    raw = read_file(doc_bytes(doc), "colours.dxf", OPTS)
    assert [(r.colour, r.aci) for r in raw.segments][:2] == [("#0000ff", 5), ("#00ff00", 3)]
    assert raw.segments[2].colour == "#00ff00"


def test_unreadable_files() -> None:
    with pytest.raises(ImportFailure, match=r"junk\.dxf"):
        read_file(b"\x00\x01 not a dxf", "junk.dxf", OPTS)
    with pytest.raises(ImportFailure, match="trace it to vectors first"):
        find_importer("photo.png", b"", OPTS)
    with pytest.raises(ImportFailure, match="unknown file type"):
        find_importer("design.xyz", b"", OPTS)


# --------------------------------------------------------------------------------------------------------------------
# Layer rules and pocket layers


def seg(layer: str = "0", colour: str = "", aci: int = -1, hint: str = "") -> RawSegment:
    return RawSegment(Line((0, 0), (1, 0)), layer=layer, colour=colour, aci=aci, kind_hint=hint)  # type: ignore[arg-type]


def test_default_rules() -> None:
    assert classify(seg("Engraving"), []).as_ == "engrave"
    assert classify(seg("my_etch"), []).as_ == "engrave"
    assert classify(seg("score lines"), []).as_ == "engrave"
    assert classify(seg("Text"), []).as_ == "engrave"
    assert classify(seg("DIMENSIONS"), []).as_ == "ignore"
    assert classify(seg("Defpoints"), []).as_ == "ignore"
    assert classify(seg("construction"), []).as_ == "ignore"
    assert classify(seg("HIDDEN_LINES"), []).as_ == "ignore"
    assert classify(seg("0", colour="#0000ff"), []).as_ == "engrave"
    fall = classify(seg("Layer 1"), [])
    assert (fall.as_, fall.rule) == ("cut", "fallthrough")


def test_user_rules_come_first_and_match_globs_colours_and_aci() -> None:
    rules = [
        LayerRule.model_validate({"match": "ENGRAVE*", "as": "cut"}),
        LayerRule.model_validate({"match": "#00ff00", "as": "pocket", "depth": 6}),
        LayerRule.model_validate({"match": "aci:3", "as": "ignore"}),
    ]
    assert classify(seg("engrave_me"), rules).as_ == "cut"
    green = classify(seg("x", colour="#00FF00"), rules)
    assert (green.as_, green.depth, green.rule) == ("pocket", 6, "rule 2")
    assert classify(seg("y", aci=3), rules).as_ == "ignore"


def test_format_hint_comes_after_user_rules() -> None:
    assert classify(seg("fills", hint="engrave"), []).as_ == "engrave"
    assert classify(seg("fills", hint="engrave"), [LayerRule.model_validate({"match": "fills", "as": "cut"})]).as_ == "cut"


@pytest.mark.parametrize(
    ("name", "depth"),
    [("POCKET_Z6", 6), ("pocket 6mm", 6), ("DADO_6", 6), ("Housing-6,5", 6.5), ("POCKET_Z6.5_2", 6.5), ("POCKET", 0)],
)
def test_pocket_depth_from_layer_names(name: str, depth: float) -> None:
    c = classify(seg(name), [])
    assert c.as_ == "pocket" and c.depth == depth
    assert pocket_depth(name) == depth


def test_back_pocket_layers() -> None:
    c = classify(seg("BACK_POCKET_Z4"), [])
    assert (c.as_, c.depth) == ("pocket_back", 4)
