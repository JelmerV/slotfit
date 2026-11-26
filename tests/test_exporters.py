"""Exporters (SPEC §8.1) and the template golden files (SPEC §13)."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

from slotfit.exporters import PRESETS, collect_layers, layer_name, write
from slotfit.settings import TabBoxSettings
from slotfit.templates import TEMPLATES

GOLDEN = Path(__file__).parent / "golden"
UPDATE = os.environ.get("SLOTFIT_UPDATE_GOLDEN") == "1"


def golden(name: str, data: bytes) -> None:
    path = GOLDEN / name
    if UPDATE or not path.exists():
        path.write_bytes(data)
    assert data == path.read_bytes(), f"{name} differs from the golden file (SLOTFIT_UPDATE_GOLDEN=1 rewrites it)"


@pytest.mark.parametrize("key", ["finger_box", "tray", "egg_crate", "tab_box"])
@pytest.mark.parametrize("fmt", ["dxf", "svg"])
def test_template_golden_files(key: str, fmt: str) -> None:
    template = TEMPLATES.get(key)
    res = template.generate(template.Settings())
    data = write(res.drawing, fmt, PRESETS["simple"])
    assert data == write(res.drawing, fmt, PRESETS["simple"])  # deterministic
    golden(f"{key}.{fmt}", data)


def test_dxf_units_bulges_and_layers() -> None:
    res = TEMPLATES.get("tab_box").generate(TabBoxSettings(fastening="M3"))
    text = write(res.drawing, "dxf", PRESETS["cam"]).decode()
    assert re.search(r"\$INSUNITS\n 70\n4\n", text)
    assert "AC1024" in text  # R2010
    assert "LWPOLYLINE" in text and "OUTLINE" in text and "CUT_IN" in text
    assert re.search(r"\n 42\n1\.0\n", text) or re.search(r"\n 42\n0\.99999", text)  # the half-circle holes as bulges
    assert "{00000000-0000-0000-0000-000000000000}" in text


def test_svg_in_mm_with_layers_and_colours() -> None:
    res = TEMPLATES.get("tab_box").generate(TabBoxSettings(fastening="M3"))
    text = write(res.drawing, "svg", PRESETS["simple"]).decode()
    assert re.search(r'width="[0-9.]+mm" height="[0-9.]+mm" viewBox="0 0 ', text)
    assert 'inkscape:groupmode="layer" inkscape:label="CUT" id="CUT" stroke="#ff0000" stroke-width="0.1" fill="none"' in text
    numbers = [n for d in re.findall(r' d="([^"]+)"', text) for n in re.findall(r"-?\d+\.\d+", d)]
    assert numbers and all(len(n.split(".")[1]) == 4 for n in numbers)
    assert " A 1.7000 1.7000 0 0 1 " in text  # the holes run clockwise: SVG's positive sweep once Y points down


def test_layer_templates_and_presets() -> None:
    assert layer_name("POCKET_Z{depth}", 6.0) == "POCKET_Z6"
    assert layer_name("POCKET_{depth}MM", 6.5) == "POCKET_6.5MM"
    assert layer_name("{part}_CUT", part="P3") == "P3_CUT"
    res = TEMPLATES.get("tab_box").generate(TabBoxSettings())
    simple = [layer.name for layer in collect_layers(res.drawing, PRESETS["simple"])]
    cam = [layer.name for layer in collect_layers(res.drawing, PRESETS["cam"])]
    assert simple == ["CUT"]
    assert cam == ["OUTLINE", "CUT_IN"]
