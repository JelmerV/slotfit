"""SVG import (SPEC §4.1.2). — Formats (SVG), the SVG messiness fixtures and the box sample."""

from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from slotfit.geom import Arc, Line
from slotfit.importers import ImportFailure, ImportOptions, apply_units, read_file
from slotfit.repair import repair
from slotfit.settings import Project, TabBoxSettings
from slotfit.templates import TEMPLATES
from tests.fixtures.messy import clean
from tests.fixtures.writers import svg_bytes
from tests.helpers import assert_same_geometry, assert_same_segments, drawing_segments
from tests.make_samples import box_sample

OPTS = ImportOptions()
SAMPLES = Path(__file__).resolve().parent.parent / "src" / "slotfit" / "samples"


def svg(body: str, size: str = 'width="100mm" height="50mm" viewBox="0 0 100 50"') -> bytes:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
        f"{size}>{body}</svg>"
    ).encode()


@pytest.mark.parametrize("key", ["finger_box", "tray", "egg_crate", "tab_box"])
def test_template_parts_import_to_the_same_geometry(key: str) -> None:
    template = TEMPLATES.get(key)
    res = template.generate(TabBoxSettings(fastening="M3") if key == "tab_box" else template.Settings())
    raw = read_file(svg_bytes(res.drawing), f"{key}.svg", OPTS)
    assert raw.units == "mm"
    assert_same_geometry(drawing_segments(res.drawing), [r.seg for r in raw.segments], 0.01)


def test_mm_viewbox_and_y_flip() -> None:
    raw = read_file(svg('<path d="M 10 10 L 30 10" stroke="#ff0000" fill="none"/>'), "a.svg", OPTS)
    assert raw.segments[0].seg.a == pytest.approx((10, 40))
    assert raw.segments[0].seg.b == pytest.approx((30, 40))


def test_px_without_units_is_96_per_inch() -> None:
    raw = read_file(svg('<path d="M 0 0 L 96 0" stroke="#000"/>', 'width="200" height="100"'), "px.svg", OPTS)
    s = raw.segments[0].seg
    assert s.length == pytest.approx(25.4)
    assert raw.units == "px96"


def test_pt_and_inch_units() -> None:
    raw = read_file(
        svg('<path d="M 0 0 L 72 0" stroke="#000"/>', 'width="72pt" height="72pt" viewBox="0 0 72 72"'), "pt.svg", OPTS
    )
    assert raw.segments[0].seg.length == pytest.approx(25.4)
    assert raw.units == "mm"


def test_arcs_stay_arcs_with_direction() -> None:
    raw = read_file(svg('<path d="M 10 25 A 5 5 0 0 1 20 25" stroke="#f00" fill="none"/>'), "arc.svg", OPTS)
    a = raw.segments[0].seg
    assert isinstance(a, Arc) and a.c == pytest.approx((15, 25))
    assert not a.ccw  # sweep-flag 1 turns the positive way in Y-down: clockwise once Y points up
    assert a.point_at(0.5) == pytest.approx((15, 30))  # from the left point it goes up first (screen top = Y-up top)


def test_beziers_are_flattened_within_tolerance() -> None:
    raw = read_file(
        svg('<path d="M 10 10 C 20 0 30 20 40 10" stroke="#f00" fill="none"/>'), "b.svg", ImportOptions(curve_tolerance=0.01)
    )
    assert len(raw.segments) > 4 and all(r.curve and isinstance(r.seg, Line) for r in raw.segments)
    assert raw.segments[0].seg.a == pytest.approx((10, 40)) and raw.segments[-1].seg.b == pytest.approx((40, 40))


def test_layers_from_inkscape_labels_else_group_ids() -> None:
    body = (
        '<g inkscape:groupmode="layer" inkscape:label="Engrave text"><path d="M 0 0 L 1 0" stroke="#000"/></g>'
        '<g id="cuts"><path d="M 0 5 L 1 5" stroke="#000"/></g>'
    )
    raw = read_file(svg(body), "layers.svg", OPTS)
    assert [r.layer for r in raw.segments] == ["Engrave text", "cuts"]


def test_fill_only_is_an_engrave_hint_and_strokes_are_cut() -> None:
    body = (
        '<rect x="1" y="1" width="5" height="5" fill="#123456"/>'
        '<rect x="10" y="1" width="5" height="5" stroke="#00ff00" fill="none"/>'
    )
    raw = read_file(svg(body), "fill.svg", OPTS)
    hints = {(r.kind_hint, r.colour) for r in raw.segments}
    assert hints == {("engrave", "#123456"), ("", "#00ff00")}


def test_text_and_images_pass_through() -> None:
    body = (
        '<text x="5" y="40" font-size="4">A &lt;b&gt; label</text>'
        '<image x="1" y="2" width="10" height="5" href="data:image/png;base64,AAAA"/>'
    )
    raw = read_file(svg(body), "t.svg", OPTS)
    kinds = sorted((p.kind, p.text) for p in raw.passthrough)
    assert kinds == [("image", ""), ("text", "A <b> label")]
    text = next(p for p in raw.passthrough if p.kind == "text")
    assert text.position == pytest.approx((5, 10)) and text.height == pytest.approx(4)
    image = next(p for p in raw.passthrough if p.kind == "image")
    assert image.box == pytest.approx((1, 43, 11, 48))


def test_hidden_elements_are_ignored_with_a_warning() -> None:
    body = (
        '<path d="M 0 0 L 5 0" stroke="#000" style="display:none"/>'
        '<g visibility="hidden"><path d="M 0 1 L 5 1" stroke="#000"/></g>'
        '<path d="M 0 2 L 5 2" stroke="#000"/>'
    )
    raw = read_file(svg(body), "h.svg", OPTS)
    assert len(raw.segments) == 1
    assert raw.counts["hidden elements ignored"] == 2
    assert any("hidden" in w for w in raw.warnings)


def test_use_elements_are_resolved() -> None:
    body = (
        '<defs><rect id="r" x="0" y="0" width="5" height="5" stroke="#000" fill="none"/></defs><use href="#r" x="20" y="10"/>'
    )
    raw = read_file(svg(body), "use.svg", OPTS)
    xs = sorted({round(r.seg.a[0], 6) for r in raw.segments})
    assert xs == [20, 25]


def test_svgz_is_decompressed() -> None:
    data = gzip.compress(svg('<path d="M 0 0 L 5 0" stroke="#000"/>'))
    raw = read_file(data, "a.svgz", OPTS)
    assert len(raw.segments) == 1


def test_not_an_svg() -> None:
    with pytest.raises(ImportFailure, match=r"x\.svg"):
        read_file(b"<html></html>", "x.svg", OPTS)
    with pytest.raises(ImportFailure, match=r"y\.svg"):
        read_file(b"\x00\x01garbage", "y.svg", OPTS)


@pytest.mark.parametrize("dpi", [72.0, 90.0, 96.0])
@pytest.mark.parametrize("key", ["finger_box", "tab_box"])
def test_px_files_at_72_90_96_dpi_with_nested_transforms_repair_to_the_template(dpi: float, key: str) -> None:
    res = clean(key)
    data = svg_bytes(res.drawing, unit="px", dpi=dpi)
    units = {72.0: "px72", 90.0: "px90", 96.0: "px96"}[dpi]
    project = Project.model_validate({"units": units})
    raw = apply_units(read_file(data, "px.svg", OPTS), project.units, project.scale)
    out = repair(raw, project)
    assert len(out.drawing.parts) == len(res.drawing.parts)
    assert_same_segments(drawing_segments(res.drawing), drawing_segments(out.drawing), 0.01)


def test_box_sample_repairs_to_its_template_without_offers() -> None:
    raw = read_file((SAMPLES / "box-3mm.svg").read_bytes(), "box-3mm.svg", OPTS)
    out = repair(raw, Project())
    assert out.offers == []
    assert_same_segments(drawing_segments(box_sample().drawing), drawing_segments(out.drawing), 0.001)
    kinds = {r.kind: r for r in out.records}
    assert kinds["dedupe"].count == 3
    assert kinds["join"].message == "2 gaps closed, largest 0.04 mm"
